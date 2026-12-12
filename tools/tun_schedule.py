#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live file watcher and cross-platform OS scheduler generator for `tun refresh`.

Extends Tún's atomic refresh engine (`tools/tun_refresh.py`) with:
  1. `watch_refresh(...)`: polls a source data file using `(size, mtime_ns, ino)`
     plus SHA-256 content deduplication so OneDrive/SharePoint metadata touches
     never trigger spurious rebuilds, while in-progress/corrupt saves leave the
     live artefact intact, report once per broken digest, and recover cleanly.
  2. `emit_schedule(...)`: generates safely escaped, ready-to-install OS schedule
     snippets for `cron`, `systemd`, `launchd`, and Windows Task Scheduler XML
     (`schtasks /Create /XML`).
  3. Shared CLI helpers (`add_schedule_arguments`, `run_schedule_or_watch`) used
     by both `tools/tun.py refresh` and this standalone CLI.

Stdlib only. Cross-platform (Linux, macOS, Windows). Python 3.9+.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import pathlib
import re
import shlex
import stat
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

TOOLS_DIR = pathlib.Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tun_core  # noqa: E402
import tun_refresh  # noqa: E402

SCHEDULE_TARGETS: tuple[str, ...] = ("cron", "systemd", "launchd", "schtasks")
CADENCES: tuple[str, ...] = ("hourly", "daily", "weekdays", "weekly", "every-15m")
DEFAULT_AT_TIME = "07:00"
DEFAULT_INTERVAL = 5.0
MIN_LIVE_INTERVAL = 0.05

# 2-second racy-mtime window covers FAT/OneDrive coarse timestamp granularity and
# sub-tick same-size overwrites on Linux/macOS/Windows.
_RACY_WINDOW_NS = 2_000_000_000
_AT_TIME_RE = re.compile(r"\A([01]\d|2[0-3]):([0-5]\d)\Z")
_WIN_TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
_PLAIN_SYSTEMD_FLAGS = frozenset({
    "refresh", "--data", "--out", "--sheet",
    "--source", "--requested-by", "--theme", "--verify",
})
_TRANSLIT = str.maketrans({
    "æ": "ae", "ø": "o", "å": "a",
    "Æ": "ae", "Ø": "o", "Å": "a",
    "ä": "a", "ö": "o", "ü": "u",
    "Ä": "a", "Ö": "o", "Ü": "u",
    "é": "e", "è": "e", "ê": "e",
    "É": "e", "È": "e", "Ê": "e",
})


@dataclass(frozen=True)
class WatchSummary:
    """Summary counters returned when `watch_refresh` finishes or stops."""

    cycles: int
    refreshes: int
    failures: int
    last_digest: str


@dataclass(frozen=True)
class _FileFingerprint:
    size: int
    mtime_ns: int
    ino: int
    sha256: str


def _timestamp() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _emit_event(
    on_event: Callable[[str], None] | None,
    message: str,
    *,
    is_error: bool = False,
) -> None:
    line = f"[{_timestamp()}] {message}"
    if on_event is not None:
        on_event(line)
        return
    stream = sys.stderr if is_error else sys.stdout
    print(line, file=stream, flush=True)


def _slugify_job(text: str) -> str:
    norm = unicodedata.normalize("NFC", text).strip().translate(_TRANSLIT).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    slug = slug[:48].rstrip("-")
    return slug or "artefact"


def _validate_safe_text(label: str, value: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    for ch in value:
        code = ord(ch)
        if ch in ("\r", "\n", "\x00") or code < 0x20 or code == 0x7F:
            raise ValueError(
                f"{label} contains forbidden control character ({ch!r}); "
                "newlines, NUL bytes, and ASCII control characters are refused"
            )
    return value


def _parse_at_time(at_time: str) -> tuple[int, int]:
    _validate_safe_text("at_time", at_time)
    m = _AT_TIME_RE.match(at_time.strip())
    if not m:
        raise ValueError(f"invalid --at time {at_time!r}; expected 24-hour HH:MM (00:00 to 23:59)")
    return int(m.group(1)), int(m.group(2))


def format_refresh_summary(report: dict[str, Any]) -> str:
    """Format a compact single-line summary of a `tun_refresh.run_refresh` report."""
    kind = report.get("kind", "artefact")
    mode = report.get("mode", "")
    target = pathlib.Path(str(report.get("target", ""))).name or str(report.get("target", ""))
    old_r = report.get("old_rows", 0)
    new_r = report.get("new_rows", 0)
    delta_r = report.get("row_delta", 0)
    parts = [f"refreshed {kind}" + (f" ({mode})" if mode else "") + f" -> {target}"]
    parts.append(f"rows {old_r}->{new_r} ({delta_r:+d})")
    if kind == "dashboard" and "measure" in report:
        parts.append(
            f"{report['measure']} {report['old_total']:,.2f}->{report['new_total']:,.2f} "
            f"({report['total_delta']:+,.2f})"
        )
    elif kind == "split_dir":
        parts.append(f"audiences {report.get('old_audiences', 0)}->{report.get('new_audiences', 0)}")
    return " | ".join(parts)


def _fingerprint_file(
    path: pathlib.Path,
    prev: _FileFingerprint | None = None,
) -> _FileFingerprint:
    """Fingerprint `path` via `(size, mtime_ns, ino)` plus SHA-256 content hash."""
    st = path.stat()
    if stat.S_ISDIR(st.st_mode):
        raise IsADirectoryError(f"{path}: expected a data file, got a directory")
    if (
        prev is not None
        and st.st_size == prev.size
        and st.st_mtime_ns == prev.mtime_ns
        and st.st_ino == prev.ino
        and (time.time_ns() - st.st_mtime_ns) > _RACY_WINDOW_NS
    ):
        return prev

    hasher = hashlib.sha256()
    with path.open("rb") as fh:
        fst = os.fstat(fh.fileno())
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
    return _FileFingerprint(
        size=fst.st_size,
        mtime_ns=fst.st_mtime_ns,
        ino=fst.st_ino,
        sha256=hasher.hexdigest(),
    )


def _run_refresh_captured(cfg: tun_refresh.RefreshConfig) -> dict[str, Any]:
    """Run `tun_refresh.run_refresh(cfg)`, capturing stderr for clean watch error reporting."""
    err_buf = io.StringIO()
    with contextlib.redirect_stderr(err_buf):
        try:
            return tun_refresh.run_refresh(cfg)
        except SystemExit as exc:
            code = exc.code
            if code in (None, 0):
                return {}
            detail = err_buf.getvalue().strip()
            if not detail and not isinstance(code, int):
                detail = str(code)
            raise RuntimeError(detail or f"refresh exited with status {code}") from exc


def watch_refresh(
    cfg: tun_refresh.RefreshConfig,
    *,
    interval: float = DEFAULT_INTERVAL,
    max_cycles: int = 0,
    run_initial: bool = True,
    on_event: Callable[[str], None] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> WatchSummary:
    """Watch `cfg.data_path` and run atomic `tun_refresh.run_refresh(cfg)` on content changes.

    Uses `(size, mtime_ns, ino)` + SHA-256 content deduplication so metadata-only
    touches (e.g. OneDrive sync icon refreshes) trigger zero rebuilds. Transiently
    missing or corrupt data files log once per broken digest/error state, leave the
    live target intact, and recover automatically when valid data is saved.
    """
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not math.isfinite(interval) or interval <= 0:
        raise ValueError(f"interval must be a finite number > 0 (got {interval!r})")
    if sleep_fn is time.sleep and interval < MIN_LIVE_INTERVAL:
        raise ValueError(
            f"interval must be >= {MIN_LIVE_INTERVAL}s when watching live (got {interval!r})"
        )
    if isinstance(max_cycles, bool) or not isinstance(max_cycles, int) or max_cycles < 0:
        raise ValueError(f"max_cycles must be an integer >= 0 (got {max_cycles!r})")
    if not cfg.target.exists():
        raise FileNotFoundError(f"{cfg.target}: target artefact or split directory not found")
    if cfg.theme_path is not None and not cfg.theme_path.is_file():
        raise FileNotFoundError(f"{cfg.theme_path}: theme file not found")

    cycles = 0
    refreshes = 0
    failures = 0
    prev_fp: _FileFingerprint | None = None
    last_ok_digest = ""
    last_failed_key = ""
    baseline_pending = not run_initial

    try:
        while max_cycles == 0 or cycles < max_cycles:
            cycles += 1
            try:
                fp = _fingerprint_file(cfg.data_path, prev_fp)
            except OSError as exc:
                prev_fp = None
                err_key = f"<oserror:{type(exc).__name__}>"
                if err_key != last_failed_key:
                    failures += 1
                    last_failed_key = err_key
                    _emit_event(
                        on_event,
                        f"ERROR: cannot read {cfg.data_path} ({type(exc).__name__}: {exc}) "
                        "— keeping existing target intact",
                        is_error=True,
                    )
                if baseline_pending:
                    baseline_pending = False
            else:
                prev_fp = fp
                if baseline_pending:
                    last_ok_digest = fp.sha256
                    last_failed_key = ""
                    baseline_pending = False
                    _emit_event(
                        on_event,
                        f"watching {cfg.data_path} -> {cfg.target} "
                        f"(baseline sha256={fp.sha256[:12]})",
                    )
                elif fp.sha256 == last_ok_digest:
                    if last_failed_key:
                        last_failed_key = ""
                        _emit_event(
                            on_event,
                            f"recovered: {cfg.data_path.name} matches last good digest "
                            f"(sha256={fp.sha256[:12]})",
                        )
                elif fp.sha256 == last_failed_key:
                    # Same broken bytes already reported; wait until content changes.
                    pass
                else:
                    try:
                        report = _run_refresh_captured(cfg)
                    except (RuntimeError, OSError, ValueError, csv.Error) as exc:
                        failures += 1
                        last_failed_key = fp.sha256
                        _emit_event(
                            on_event,
                            f"ERROR: refresh failed for {cfg.data_path.name} "
                            f"(sha256={fp.sha256[:12]}): {exc} "
                            "— existing target left untouched",
                            is_error=True,
                        )
                    else:
                        refreshes += 1
                        last_ok_digest = fp.sha256
                        last_failed_key = ""
                        _emit_event(on_event, format_refresh_summary(report))
                        for warn in report.get("warnings") or ():
                            _emit_event(on_event, f"WARNING: {warn}", is_error=True)

            if max_cycles == 0 or cycles < max_cycles:
                sleep_fn(interval)
    except KeyboardInterrupt:
        _emit_event(
            on_event,
            f"watch stopped (cycles={cycles}, refreshes={refreshes}, failures={failures})",
        )

    return WatchSummary(
        cycles=cycles,
        refreshes=refreshes,
        failures=failures,
        last_digest=last_ok_digest,
    )


def _build_refresh_args(
    cfg: tun_refresh.RefreshConfig,
    *,
    tun_script: pathlib.Path | None = None,
) -> list[str]:
    """Validate and assemble absolute-path `tools/tun.py refresh ...` arguments."""
    raw_target = _validate_safe_text("target", str(cfg.target))
    raw_data = _validate_safe_text("data_path", str(cfg.data_path))
    tun_path = (tun_script if tun_script is not None else (TOOLS_DIR / "tun.py")).resolve()
    resolved_tun = _validate_safe_text("tun_script", str(tun_path))
    resolved_target = _validate_safe_text("target", str(pathlib.Path(raw_target).resolve()))
    resolved_data = _validate_safe_text("data_path", str(pathlib.Path(raw_data).resolve()))

    args: list[str] = [
        resolved_tun,
        "refresh",
        resolved_target,
        "--data",
        resolved_data,
    ]
    if cfg.out_path is not None:
        raw_out = _validate_safe_text("out_path", str(cfg.out_path))
        args.extend(["--out", _validate_safe_text("out_path", str(pathlib.Path(raw_out).resolve()))])
    if cfg.sheet:
        args.extend(["--sheet", _validate_safe_text("sheet", cfg.sheet)])
    if cfg.source:
        args.extend(["--source", _validate_safe_text("source", cfg.source)])
    if cfg.requested_by:
        args.extend(["--requested-by", _validate_safe_text("requested_by", cfg.requested_by)])
    if cfg.theme_path is not None:
        raw_theme = _validate_safe_text("theme_path", str(cfg.theme_path))
        args.extend(["--theme", _validate_safe_text("theme_path", str(pathlib.Path(raw_theme).resolve()))])
    if cfg.verify:
        args.append("--verify")
    return args


def _cron_quote(arg: str) -> str:
    """Shell-quote an argument for crontab, escaping `%` so cron does not turn it into a newline."""
    return shlex.quote(arg).replace("%", r"\%")


def _systemd_quote(arg: str) -> str:
    """Double-quote one ExecStart argument using systemd escaping (\\, \", %%, $$)."""
    escaped = (
        arg.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("%", "%%")
        .replace("$", "$$")
    )
    return f'"{escaped}"'


def _win_quote_arg(arg: str) -> str:
    """Quote one argument using pure Windows CommandLineToArgvW rules (no cmd.exe)."""
    if arg and not any(ch in arg for ch in ' \t"'):
        return arg
    out = ['"']
    bs_count = 0
    for ch in arg:
        if ch == "\\":
            bs_count += 1
        elif ch == '"':
            out.append("\\" * (bs_count * 2 + 1))
            out.append('"')
            bs_count = 0
        else:
            if bs_count:
                out.append("\\" * bs_count)
                bs_count = 0
            out.append(ch)
    if bs_count:
        out.append("\\" * (bs_count * 2))
    out.append('"')
    return "".join(out)


def _cadence_note(cadence: str, hour: int, minute: int) -> str:
    hhmm = f"{hour:02d}:{minute:02d}"
    if cadence == "every-15m":
        return "every 15 minutes"
    if cadence == "hourly":
        return f"hourly at :{minute:02d} past the hour"
    if cadence == "daily":
        return f"daily at {hhmm} local time"
    if cadence == "weekdays":
        return f"weekdays (Mon-Fri) at {hhmm} local time"
    return f"weekly (Monday) at {hhmm} local time"


def _emit_cron(cmd_args: list[str], cadence: str, hour: int, minute: int) -> str:
    expr_map = {
        "every-15m": "*/15 * * * *",
        "hourly": f"{minute} * * * *",
        "daily": f"{minute} {hour} * * *",
        "weekdays": f"{minute} {hour} * * 1-5",
        "weekly": f"{minute} {hour} * * 1",
    }
    cron_expr = expr_map[cadence]
    cron_cmd = " ".join(_cron_quote(a) for a in cmd_args)
    return "\n".join([
        "# Tún automatic refresh — crontab entry",
        f"# Cadence: {_cadence_note(cadence, hour, minute)}",
        "# Install:",
        "#   crontab -e",
        "#   (paste the line below, save, and exit)",
        "",
        f"{cron_expr} {cron_cmd}",
        "",
    ])


def _emit_systemd(cmd_args: list[str], slug: str, cadence: str, hour: int, minute: int) -> str:
    cal_map = {
        "every-15m": "*:0/15:00",
        "hourly": f"*-*-* *:{minute:02d}:00",
        "daily": f"*-*-* {hour:02d}:{minute:02d}:00",
        "weekdays": f"Mon..Fri *-*-* {hour:02d}:{minute:02d}:00",
        "weekly": f"Mon *-*-* {hour:02d}:{minute:02d}:00",
    }
    unit = f"tun-refresh-{slug}"
    exec_start = " ".join(
        a if a in _PLAIN_SYSTEMD_FLAGS else _systemd_quote(a)
        for a in cmd_args
    )
    return "\n".join([
        "# Tún automatic refresh — systemd user service + timer",
        f"# Cadence: {_cadence_note(cadence, hour, minute)}",
        "# Install:",
        "#   mkdir -p ~/.config/systemd/user",
        f"#   # Save the two blocks below as {unit}.service and {unit}.timer",
        "#   systemctl --user daemon-reload",
        f"#   systemctl --user enable --now {unit}.timer",
        "",
        f"# --- ~/.config/systemd/user/{unit}.service ---",
        "[Unit]",
        f"Description=Tún automatic refresh ({slug})",
        "",
        "[Service]",
        "Type=oneshot",
        f"ExecStart={exec_start}",
        "",
        f"# --- ~/.config/systemd/user/{unit}.timer ---",
        "[Unit]",
        f"Description=Tún automatic refresh timer ({slug})",
        "",
        "[Timer]",
        f"OnCalendar={cal_map[cadence]}",
        "Persistent=true",
        "",
        "[Install]",
        "WantedBy=timers.target",
        "",
    ])


def _emit_launchd(cmd_args: list[str], slug: str, cadence: str, hour: int, minute: int) -> str:
    label = f"com.tun.refresh.{slug}"
    plist = ET.Element("plist", {"version": "1.0"})
    root_dict = ET.SubElement(plist, "dict")

    ET.SubElement(root_dict, "key").text = "Label"
    ET.SubElement(root_dict, "string").text = label

    ET.SubElement(root_dict, "key").text = "ProgramArguments"
    prog_arr = ET.SubElement(root_dict, "array")
    for arg in cmd_args:
        ET.SubElement(prog_arr, "string").text = arg

    if cadence == "every-15m":
        ET.SubElement(root_dict, "key").text = "StartInterval"
        ET.SubElement(root_dict, "integer").text = "900"
    elif cadence == "weekdays":
        ET.SubElement(root_dict, "key").text = "StartCalendarInterval"
        cal_arr = ET.SubElement(root_dict, "array")
        for weekday in (1, 2, 3, 4, 5):
            entry = ET.SubElement(cal_arr, "dict")
            ET.SubElement(entry, "key").text = "Weekday"
            ET.SubElement(entry, "integer").text = str(weekday)
            ET.SubElement(entry, "key").text = "Hour"
            ET.SubElement(entry, "integer").text = str(hour)
            ET.SubElement(entry, "key").text = "Minute"
            ET.SubElement(entry, "integer").text = str(minute)
    else:
        ET.SubElement(root_dict, "key").text = "StartCalendarInterval"
        cal_dict = ET.SubElement(root_dict, "dict")
        if cadence == "weekly":
            ET.SubElement(cal_dict, "key").text = "Weekday"
            ET.SubElement(cal_dict, "integer").text = "1"
        if cadence in ("daily", "weekly"):
            ET.SubElement(cal_dict, "key").text = "Hour"
            ET.SubElement(cal_dict, "integer").text = str(hour)
        ET.SubElement(cal_dict, "key").text = "Minute"
        ET.SubElement(cal_dict, "integer").text = str(minute)

    ET.SubElement(root_dict, "key").text = "RunAtLoad"
    ET.SubElement(root_dict, "false")

    ET.indent(plist, space="  ")
    plist_xml = ET.tostring(plist, encoding="unicode")
    plist_path = f"~/Library/LaunchAgents/{label}.plist"
    note = _cadence_note(cadence, hour, minute).replace("--", "-")
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
        "<!--",
        f"  Tún automatic refresh (macOS launchd LaunchAgent, {note})",
        f"  Save to: {plist_path}",
        "  Install:",
        f"    launchctl bootstrap gui/$(id -u) {plist_path}",
        "  Remove:",
        f"    launchctl bootout gui/$(id -u) {plist_path}",
        "-->",
        plist_xml,
        "",
    ])


def _emit_schtasks(cmd_args: list[str], slug: str, cadence: str, hour: int, minute: int) -> str:
    """Emit a Windows Task Scheduler 1.2 XML task (imported via `schtasks /Create /XML`).

    Using XML `<Exec><Command>` + `<Arguments>` invokes CreateProcessW directly with
    zero `cmd.exe` quote-state inversion, zero `%VAR%` expansion, and no 261-char `/TR` cliff.
    """
    task_name = f"TunRefresh-{slug}"
    xml_filename = f"{task_name}.xml"
    start_boundary = f"2026-01-01T{hour:02d}:{minute:02d}:00"

    task = ET.Element("Task", {"version": "1.2", "xmlns": _WIN_TASK_NS})

    reg_info = ET.SubElement(task, "RegistrationInfo")
    ET.SubElement(reg_info, "Description").text = f"Tún automatic refresh ({slug})"

    triggers = ET.SubElement(task, "Triggers")
    cal = ET.SubElement(triggers, "CalendarTrigger")
    if cadence in ("hourly", "every-15m"):
        rep = ET.SubElement(cal, "Repetition")
        ET.SubElement(rep, "Interval").text = "PT1H" if cadence == "hourly" else "PT15M"
        ET.SubElement(rep, "Duration").text = "P1D"
        ET.SubElement(rep, "StopAtDurationEnd").text = "false"
    ET.SubElement(cal, "StartBoundary").text = start_boundary
    ET.SubElement(cal, "Enabled").text = "true"
    if cadence in ("daily", "hourly", "every-15m"):
        sched = ET.SubElement(cal, "ScheduleByDay")
        ET.SubElement(sched, "DaysInterval").text = "1"
    else:
        sched = ET.SubElement(cal, "ScheduleByWeek")
        days = ET.SubElement(sched, "DaysOfWeek")
        day_tags = (
            ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
            if cadence == "weekdays"
            else ("Monday",)
        )
        for day_tag in day_tags:
            ET.SubElement(days, day_tag)
        ET.SubElement(sched, "WeeksInterval").text = "1"

    principals = ET.SubElement(task, "Principals")
    principal = ET.SubElement(principals, "Principal", {"id": "Author"})
    ET.SubElement(principal, "LogonType").text = "InteractiveToken"
    ET.SubElement(principal, "RunLevel").text = "LeastPrivilege"

    settings = ET.SubElement(task, "Settings")
    ET.SubElement(settings, "MultipleInstancesPolicy").text = "IgnoreNew"
    ET.SubElement(settings, "StartWhenAvailable").text = "true"
    ET.SubElement(settings, "ExecutionTimeLimit").text = "PT1H"

    actions = ET.SubElement(task, "Actions", {"Context": "Author"})
    exec_el = ET.SubElement(actions, "Exec")
    ET.SubElement(exec_el, "Command").text = cmd_args[0]
    ET.SubElement(exec_el, "Arguments").text = " ".join(_win_quote_arg(a) for a in cmd_args[1:])

    ET.indent(task, space="  ")
    task_xml = ET.tostring(task, encoding="unicode")
    note = _cadence_note(cadence, hour, minute).replace("--", "-")
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!--",
        f"  Tún automatic refresh (Windows Task Scheduler XML, {note})",
        f"  Save as: {xml_filename}",
        "  Install (Command Prompt or PowerShell):",
        f'    schtasks /Create /TN "{task_name}" /XML "{xml_filename}" /F',
        "  Inspect:",
        f'    schtasks /Query /TN "{task_name}"',
        "  Remove:",
        f'    schtasks /Delete /TN "{task_name}" /F',
        "-->",
        task_xml,
        "",
    ])


def emit_schedule(
    cfg: tun_refresh.RefreshConfig,
    target: str,
    *,
    cadence: str = "daily",
    at_time: str = DEFAULT_AT_TIME,
    python_exe: str | None = None,
    job_name: str | None = None,
) -> str:
    """Generate a safely escaped OS scheduler snippet for `tun refresh`.

    Supported targets: `cron`, `systemd`, `launchd`, `schtasks`.
    Supported cadences: `hourly`, `daily`, `weekdays`, `weekly`, `every-15m`.
    """
    _validate_safe_text("target", target)
    _validate_safe_text("cadence", cadence)
    norm_target = target.strip().lower()
    if norm_target not in SCHEDULE_TARGETS:
        allowed = ", ".join(SCHEDULE_TARGETS)
        raise ValueError(f"unsupported schedule target {target!r}; choose one of: {allowed}")
    norm_cadence = cadence.strip().lower()
    if norm_cadence not in CADENCES:
        allowed = ", ".join(CADENCES)
        raise ValueError(f"unsupported cadence {cadence!r}; choose one of: {allowed}")

    hour, minute = _parse_at_time(at_time)
    refresh_args = _build_refresh_args(cfg)

    if python_exe is not None:
        _validate_safe_text("python_exe", python_exe)
        if not python_exe.strip():
            raise ValueError("python_exe must not be empty")
        eff_py = python_exe
        if (
            norm_target == "systemd"
            and ("/" in eff_py or os.sep in eff_py)
            and not pathlib.Path(eff_py).is_absolute()
        ):
            eff_py = _validate_safe_text("python_exe", os.path.abspath(eff_py))
        py_prefix = [eff_py]
    elif norm_target == "schtasks":
        py_prefix = ["py.exe", "-3"]
    else:
        py_prefix = [_validate_safe_text("sys.executable", sys.executable)]

    cmd_args = py_prefix + refresh_args

    if job_name is not None:
        _validate_safe_text("job_name", job_name)
        slug = _slugify_job(job_name)
    else:
        resolved_target = pathlib.Path(refresh_args[2])
        raw_stem = resolved_target.name if resolved_target.is_dir() else (resolved_target.stem or resolved_target.name)
        slug = _slugify_job(raw_stem)

    if norm_target == "cron":
        return _emit_cron(cmd_args, norm_cadence, hour, minute)
    if norm_target == "systemd":
        return _emit_systemd(cmd_args, slug, norm_cadence, hour, minute)
    if norm_target == "launchd":
        return _emit_launchd(cmd_args, slug, norm_cadence, hour, minute)
    return _emit_schtasks(cmd_args, slug, norm_cadence, hour, minute)


def add_schedule_arguments(ap: argparse.ArgumentParser, *, include_json: bool = True) -> None:
    """Register shared `--watch` and `--emit-schedule` CLI flags on an ArgumentParser."""
    ap.add_argument("--watch", action="store_true", help="Watch --data and refresh atomically whenever content changes")
    ap.add_argument(
        "--interval",
        type=float,
        default=DEFAULT_INTERVAL,
        help="Polling interval in seconds for --watch (default: 5.0)",
    )
    ap.add_argument("--max-cycles", type=int, default=0, help="Stop --watch after N poll cycles (0 = run until Ctrl-C)")
    ap.add_argument("--no-initial", action="store_true", help="Skip the immediate refresh on --watch startup")
    ap.add_argument("--emit-schedule", default="", help="Emit OS schedule snippet (cron, systemd, launchd, schtasks)")
    ap.add_argument("--cadence", default="daily", help="Schedule cadence (hourly, daily, weekdays, weekly, every-15m)")
    ap.add_argument(
        "--at",
        default=DEFAULT_AT_TIME,
        help="Local 24-hour HH:MM start time for --emit-schedule (default: 07:00)",
    )
    ap.add_argument("--job-name", default="", help="Optional custom job slug for systemd/launchd/schtasks")
    ap.add_argument("--python", default="", help="Override Python executable in generated schedule")
    if include_json:
        ap.add_argument(
            "--json",
            dest="as_json",
            action="store_true",
            help="Emit machine-readable JSON output (delta, watch summary, or schedule)",
        )


def run_schedule_or_watch(args: argparse.Namespace, cfg: tun_refresh.RefreshConfig) -> int | None:
    """Execute `--emit-schedule` or `--watch` if requested; return `None` for one-shot refresh."""
    watch = bool(getattr(args, "watch", False))
    emit_target = str(getattr(args, "emit_schedule", "") or "")
    as_json = bool(getattr(args, "as_json", False))

    if watch and emit_target:
        tun_core.die("cannot combine --watch and --emit-schedule")
    if not watch and not emit_target:
        return None

    try:
        if emit_target:
            cadence = str(getattr(args, "cadence", "daily") or "daily")
            at_time = str(getattr(args, "at", DEFAULT_AT_TIME) or DEFAULT_AT_TIME)
            python_exe = str(getattr(args, "python", "") or "") or None
            job_name = str(getattr(args, "job_name", "") or "") or None
            snippet = emit_schedule(
                cfg,
                emit_target,
                cadence=cadence,
                at_time=at_time,
                python_exe=python_exe,
                job_name=job_name,
            )
            if as_json:
                print(json.dumps({
                    "target": emit_target.strip().lower(),
                    "cadence": cadence.strip().lower(),
                    "at": at_time.strip(),
                    "schedule": snippet,
                }, ensure_ascii=False, indent=2))
            else:
                sys.stdout.write(snippet)
            return 0

        json_log = (lambda msg: print(msg, file=sys.stderr, flush=True)) if as_json else None
        summary = watch_refresh(
            cfg,
            interval=getattr(args, "interval", DEFAULT_INTERVAL),
            max_cycles=getattr(args, "max_cycles", 0),
            run_initial=not bool(getattr(args, "no_initial", False)),
            on_event=json_log,
        )
    except (ValueError, FileNotFoundError) as exc:
        tun_core.die(str(exc))

    if as_json:
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    """Standalone CLI for watching a source file or emitting an OS schedule snippet."""
    ap = argparse.ArgumentParser(
        prog="tun_schedule.py",
        description="Watch a source data file for live `tun refresh` or emit an OS scheduler snippet.",
    )
    ap.add_argument("target", type=pathlib.Path, help="Existing dashboard/register .html or tun split directory")
    ap.add_argument("--data", required=True, type=pathlib.Path, help="Source .csv, .tsv, .json, or .xlsx data file")
    ap.add_argument("--out", default="", help="Optional alternate output path/directory")
    ap.add_argument("--source", default="", help="Override provenance source description")
    ap.add_argument("--requested-by", default="", help="Override requester role (not a personal name)")
    ap.add_argument("--sheet", default="", help="Sheet name for .xlsx workbooks")
    ap.add_argument("--theme", default="", help="Override brand JSON theme")
    ap.add_argument("--verify", action="store_true", help="Run browser + a11y verifier before swapping")
    add_schedule_arguments(ap)
    args = ap.parse_args(argv)

    cfg = tun_refresh.RefreshConfig(
        target=args.target,
        data_path=args.data,
        out_path=pathlib.Path(args.out) if args.out else None,
        source=args.source,
        requested_by=args.requested_by,
        sheet=args.sheet,
        theme_path=pathlib.Path(args.theme) if args.theme else None,
        verify=args.verify,
    )

    rc = run_schedule_or_watch(args, cfg)
    if rc is None:
        tun_core.die("pass either --watch or --emit-schedule <cron|systemd|launchd|schtasks>")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
