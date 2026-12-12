#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún. Licence: GNU AGPL v3 or later, see LICENSE.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tests for automatic refresh watcher and OS schedule generator (`tools/tun_schedule.py`)."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import pathlib
import plistlib
import shlex
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _harness  # noqa: E402

ROOT = _harness.ROOT
TOOLS = _harness.TOOLS
TUN = TOOLS / "tun.py"
SCHED = TOOLS / "tun_schedule.py"
WIN_TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

import tun_artefact  # noqa: E402
import tun_refresh  # noqa: E402
import tun_schedule  # noqa: E402
import tun_split  # noqa: E402


def _run_tun(*args: str) -> subprocess.CompletedProcess[str]:
    return _harness.run_script_inproc(TUN, list(args), cwd=ROOT, patch_tools=True)


def _run_sched(*args: str) -> subprocess.CompletedProcess[str]:
    return _harness.run_script_inproc(SCHED, list(args), cwd=ROOT, patch_tools=True)


def _sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _dashboard_rows(html_path: pathlib.Path) -> list[dict[str, object]]:
    text = html_path.read_text(encoding="utf-8")
    rows = tun_artefact.extract_from_html_scripts(text, r"^\s*window\.DASHBOARD_DATA\s*=")
    assert isinstance(rows, list)
    return rows


def _sum_belop(html_path: pathlib.Path) -> float:
    return sum(float(r["Belop"]) for r in _dashboard_rows(html_path))


def _cron_entry_line(snippet: str) -> str:
    lines = [ln.strip() for ln in snippet.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    assert len(lines) == 1, f"expected 1 cron line, got {len(lines)}: {lines!r}"
    return lines[0]


def _win_tag(name: str) -> str:
    return f"{{{WIN_TASK_NS}}}{name}"


def _parse_win_argv(cmdline: str) -> list[str]:
    """Faithful Python decoder for Windows CommandLineToArgvW rules (used to verify `<Arguments>`)."""
    args: list[str] = []
    i = 0
    n = len(cmdline)
    while i < n:
        while i < n and cmdline[i] in (" ", "\t"):
            i += 1
        if i >= n:
            break
        buf: list[str] = []
        in_quotes = False
        while i < n:
            ch = cmdline[i]
            if not in_quotes and ch in (" ", "\t"):
                break
            if ch == "\\":
                bs = 0
                while i < n and cmdline[i] == "\\":
                    bs += 1
                    i += 1
                if i < n and cmdline[i] == '"':
                    buf.append("\\" * (bs // 2))
                    if bs % 2 == 1:
                        buf.append('"')
                    else:
                        in_quotes = not in_quotes
                    i += 1
                else:
                    buf.append("\\" * bs)
            elif ch == '"':
                in_quotes = not in_quotes
                i += 1
            else:
                buf.append(ch)
                i += 1
        args.append("".join(buf))
    return args


def main() -> int:
    s = _harness.Suite()

    with tempfile.TemporaryDirectory(prefix="tun-schedule-test-") as td:
        work = pathlib.Path(td)

        # Build a real baseline dashboard HTML from v1 CSV.
        csv_live = work / "salg.csv"
        csv_v1 = (
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Bolig,1000\n"
            "2026-01,Bergen,Kort,500\n"
        )
        csv_v2 = (
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Bolig,1200\n"
            "2026-02,Bergen,Kort,600\n"
            "2026-02,Oslo,Fond,900\n"
        )
        csv_v3 = (
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Bolig,2200\n"
            "2026-02,Bergen,Kort,600\n"
            "2026-02,Oslo,Fond,900\n"
        )
        csv_v4 = (
            "Maaned,Region,Produkt,Belop\n"
            "2026-01,Oslo,Bolig,2400\n"
            "2026-02,Bergen,Kort,1000\n"
            "2026-03,Oslo,Pensjon,2000\n"
        )
        csv_live.write_text(csv_v1, encoding="utf-8")
        dash_html = work / "salg.html"
        r_init = _run_tun(
            "build", "dashboard",
            "--data", str(csv_live),
            "--title", "Salgsrapport",
            "--dimension", "Produkt",
            "--measure", "Belop",
            "--time", "Maaned",
            "--filters", "Region,Produkt",
            "--source", "ERP eksport",
            "--requested-by", "Analyseteamet",
            "--out", str(dash_html),
        )
        s.chk(r_init.returncode == 0 and dash_html.is_file(), "baseline dashboard builds", r_init.stderr.strip())
        s.eq("baseline dashboard total is 1500.0", _sum_belop(dash_html), 1500.0)

        # ------------------------------------------------------------------
        print("\n1. Watcher initial run + unchanged-cycle dedup (zero real sleeping)")
        csv_live.write_text(csv_v2, encoding="utf-8")
        v2_digest = _sha256(csv_live)
        cfg = tun_refresh.RefreshConfig(target=dash_html, data_path=csv_live)
        events: list[str] = []
        sleeps: list[float] = []

        with _harness.patch_subprocess_for_tools():
            summary1 = tun_schedule.watch_refresh(
                cfg,
                interval=2.5,
                max_cycles=3,
                run_initial=True,
                on_event=events.append,
                sleep_fn=sleeps.append,
            )

        s.eq("initial watch runs 3 cycles", summary1.cycles, 3)
        s.eq("initial watch triggers exactly 1 refresh (0 on unchanged cycles 2 & 3)", summary1.refreshes, 1)
        s.eq("initial watch has 0 failures", summary1.failures, 0)
        s.eq("initial watch records content SHA-256 digest", summary1.last_digest, v2_digest)
        s.eq("sleep_fn called twice between 3 cycles with configured interval", sleeps, [2.5, 2.5])
        s.eq("target HTML KPI total updated to 2700.0", _sum_belop(dash_html), 2700.0)
        s.chk("Fond" in dash_html.read_text(encoding="utf-8"), "target HTML includes newly added category Fond")
        s.chk(
            any("refreshed dashboard" in ev and "2,700.00" in ev for ev in events),
            "watch event logs timestamped refresh summary with new total",
            str(events),
        )

        # ------------------------------------------------------------------
        print("\n2. SHA-256 mtime-touch dedup, same-size overwrite, and live CSV modification")
        old_ts = time.time() - 60.0
        os.utime(csv_live, (old_ts, old_ts))
        events2: list[str] = []
        step2 = {"n": 0}

        def _hook_step2(_dt: float) -> None:
            step2["n"] += 1
            if step2["n"] == 1:
                newer = time.time() + 10.0
                os.utime(csv_live, (newer, newer))
            elif step2["n"] == 2:
                assert len(csv_v3.encode("utf-8")) == len(csv_v2.encode("utf-8"))
                csv_live.write_text(csv_v3, encoding="utf-8")
            elif step2["n"] == 3:
                csv_live.write_text(csv_v4, encoding="utf-8")

        with _harness.patch_subprocess_for_tools():
            summary2 = tun_schedule.watch_refresh(
                cfg,
                interval=0.01,
                max_cycles=4,
                run_initial=False,
                on_event=events2.append,
                sleep_fn=_hook_step2,
            )

        s.eq("mtime-touch + 2 real edits ran 4 cycles", summary2.cycles, 4)
        s.eq("touching mtime with identical bytes triggered 0 extra refreshes (2 edits -> 2 refreshes)", summary2.refreshes, 2)
        s.eq("no failures during dedup + edit run", summary2.failures, 0)
        s.eq("digest matches final CSV v4", summary2.last_digest, _sha256(csv_live))
        s.eq("target HTML total updated to 5400.0 after v4", _sum_belop(dash_html), 5400.0)
        s.chk("Pensjon" in dash_html.read_text(encoding="utf-8"), "target HTML includes Pensjon after v4 refresh")

        # ------------------------------------------------------------------
        print("\n3. Corrupt & transiently missing CSV resilience, failure dedup, and automatic recovery")
        live_before_corrupt = dash_html.read_bytes()
        csv_v5 = (
            "Maaned,Region,Produkt,Belop\n"
            "2026-03,Oslo,Forsikring,8800\n"
        )
        events3: list[str] = []
        step3 = {"n": 0}
        intact_during_corrupt = True
        intact_during_missing = True

        def _hook_step3(_dt: float) -> None:
            nonlocal intact_during_corrupt, intact_during_missing
            step3["n"] += 1
            if step3["n"] == 1:
                csv_live.write_text("WrongCol1,WrongCol2\nX,1\n", encoding="utf-8")
            elif step3["n"] == 2:
                intact_during_corrupt = (dash_html.read_bytes() == live_before_corrupt)
            elif step3["n"] == 3:
                csv_live.unlink()
            elif step3["n"] == 4:
                intact_during_missing = (dash_html.read_bytes() == live_before_corrupt)
            elif step3["n"] == 5:
                csv_live.write_text(csv_v5, encoding="utf-8")

        with _harness.patch_subprocess_for_tools():
            summary3 = tun_schedule.watch_refresh(
                cfg,
                interval=0.01,
                max_cycles=6,
                run_initial=False,
                on_event=events3.append,
                sleep_fn=_hook_step3,
            )

        s.eq("corrupt/missing/recovery test completed all 6 cycles without crashing", summary3.cycles, 6)
        s.eq("exact failure count is 2 (1 corrupt + 1 missing; zero duplicate spam)", summary3.failures, 2)
        s.eq("recovered cleanly with 1 refresh when valid CSV returned", summary3.refreshes, 1)
        s.chk(intact_during_corrupt, "live target HTML remained byte-identical during corrupt CSV cycle")
        s.chk(intact_during_missing, "live target HTML remained byte-identical during missing CSV cycle")
        s.eq("recovered target HTML KPI total updated to 8800.0", _sum_belop(dash_html), 8800.0)
        s.chk("Forsikring" in dash_html.read_text(encoding="utf-8"), "recovered target HTML contains Forsikring")
        s.eq("last_digest advanced to recovered v5 digest", summary3.last_digest, _sha256(csv_live))
        s.chk(any("ERROR:" in ev for ev in events3), "corrupt/missing errors logged via on_event", str(events3))

        v5_digest = _sha256(csv_live)
        v5_html_bytes = dash_html.read_bytes()
        events3b: list[str] = []
        step3b = {"n": 0}

        def _hook_revert(_dt: float) -> None:
            step3b["n"] += 1
            if step3b["n"] == 1:
                csv_live.write_text("", encoding="utf-8")
            elif step3b["n"] == 2:
                csv_live.write_text(csv_v5, encoding="utf-8")

        with _harness.patch_subprocess_for_tools():
            summary3b = tun_schedule.watch_refresh(
                cfg,
                interval=0.01,
                max_cycles=3,
                run_initial=False,
                on_event=events3b.append,
                sleep_fn=_hook_revert,
            )
        s.eq("revert-to-good test logged 1 failure and 0 redundant rebuilds", (summary3b.failures, summary3b.refreshes), (1, 0))
        s.eq("revert-to-good kept last_digest at v5 and preserved HTML", (summary3b.last_digest, dash_html.read_bytes() == v5_html_bytes), (v5_digest, True))
        s.chk(any("recovered:" in ev for ev in events3b), "revert-to-good emitted recovery event", str(events3b))

        # ------------------------------------------------------------------
        print("\n4. Rule-1 tun split directory watching (isolation, corrupt protection, mtime dedup)")
        sp_csv = work / "split-live.csv"
        sp_v1 = (
            "Region,Produkt,Maaned,Belop\n"
            "Oslo,Bolig,2026-01,100\n"
            "Bergen,Kort,2026-01,200\n"
            "Stavanger,Fond,2026-01,300\n"
        )
        sp_v2 = (
            "Region,Produkt,Maaned,Belop\n"
            "Oslo,Bolig,2026-02,150\n"
            "Oslo,Kort,2026-02,250\n"
            "Bergen,Kort,2026-02,220\n"
            "Tromsø,Fond,2026-02,400\n"
        )
        sp_csv.write_text(sp_v1, encoding="utf-8")
        sp_dir = work / "split-root"
        r_sp = _run_tun(
            "split", "--data", str(sp_csv), "--by", "Region", "--mode", "paired",
            "--title", "Regionsrapport", "--source", "Månedsuttrekk",
            "--requested-by", "Ledelsen", "--out", str(sp_dir),
        )
        s.chk(r_sp.returncode == 0 and (sp_dir / "SPLIT-MANIFEST.txt").is_file(), "initial Rule-1 split directory builds", r_sp.stderr.strip())
        oslo_inode_before = (sp_dir / "oslo").stat().st_ino
        manifest_before_bad = (sp_dir / "SPLIT-MANIFEST.txt").read_bytes()

        sp_cfg = tun_refresh.RefreshConfig(target=sp_dir, data_path=sp_csv)
        sp_events: list[str] = []
        sp_step = {"n": 0}
        split_intact_on_bad = True

        def _hook_split(_dt: float) -> None:
            nonlocal split_intact_on_bad
            sp_step["n"] += 1
            if sp_step["n"] == 1:
                sp_csv.write_text("WrongCol,Belop\nA,10\n", encoding="utf-8")
            elif sp_step["n"] == 2:
                split_intact_on_bad = (sp_dir / "SPLIT-MANIFEST.txt").read_bytes() == manifest_before_bad
                sp_csv.write_text(sp_v2, encoding="utf-8")
            elif sp_step["n"] == 3:
                later = time.time() + 20.0
                os.utime(sp_csv, (later, later))

        with _harness.patch_subprocess_for_tools():
            sp_sum = tun_schedule.watch_refresh(
                sp_cfg,
                interval=0.01,
                max_cycles=4,
                run_initial=False,
                on_event=sp_events.append,
                sleep_fn=_hook_split,
            )

        s.eq("split watcher ran 4 cycles", sp_sum.cycles, 4)
        s.eq("split watcher recorded 1 failure (corrupt) and 1 refresh (v2; 0 on mtime touch)", (sp_sum.failures, sp_sum.refreshes), (1, 1))
        s.chk(split_intact_on_bad, "split directory manifest stayed untouched during corrupt CSV cycle")
        s.chk((sp_dir / "tromso" / "regionsrapport.html").is_file() and not (sp_dir / "stavanger").exists(),
              "split watcher added tromso/ and cleared retired stavanger/")
        s.eq("split watcher preserved oslo/ folder inode (SharePoint permissions)", (sp_dir / "oslo").stat().st_ino, oslo_inode_before)
        tun_split.verify_folder_isolation(
            sp_dir / "oslo" / "regionsrapport.html",
            shape="dashboard",
            mode="paired",
            by_col="Region",
            expected_audience="Oslo",
            expected_count=2,
        )
        s.chk(True, "refreshed split folder passes Rule-1 verify_folder_isolation")

        # ------------------------------------------------------------------
        print("\n5. Watcher validation refusals and clean KeyboardInterrupt handling")
        for bad_iv in (0, -1.0, float("nan"), float("inf"), True):
            raised = False
            try:
                tun_schedule.watch_refresh(cfg, interval=bad_iv, max_cycles=1, sleep_fn=lambda _: None)
            except ValueError:
                raised = True
            s.chk(raised, f"refuses invalid interval={bad_iv!r} with ValueError")

        raised_fast_live = False
        try:
            tun_schedule.watch_refresh(cfg, interval=0.01, max_cycles=1)
        except ValueError:
            raised_fast_live = True
        s.chk(raised_fast_live, "refuses interval < 0.05s when using real time.sleep")

        raised_missing_target = False
        try:
            tun_schedule.watch_refresh(
                tun_refresh.RefreshConfig(target=work / "does-not-exist.html", data_path=csv_live),
                interval=1.0,
                max_cycles=1,
                sleep_fn=lambda _: None,
            )
        except FileNotFoundError:
            raised_missing_target = True
        s.chk(raised_missing_target, "refuses nonexistent target artefact upfront with FileNotFoundError")

        ki_events: list[str] = []

        def _interrupt_sleep(_dt: float) -> None:
            raise KeyboardInterrupt()

        with _harness.patch_subprocess_for_tools():
            ki_sum = tun_schedule.watch_refresh(
                cfg,
                interval=1.0,
                max_cycles=0,
                run_initial=True,
                on_event=ki_events.append,
                sleep_fn=_interrupt_sleep,
            )
        s.eq("KeyboardInterrupt returns WatchSummary cleanly after 1 cycle", (ki_sum.cycles, ki_sum.refreshes, ki_sum.failures), (1, 1, 0))
        s.chk(any("watch stopped" in ev for ev in ki_events), "KeyboardInterrupt logs clean stop message", str(ki_events))

        real_watch = tun_schedule.watch_refresh
        r_ki_cli = _harness.run_script_inproc(
            SCHED,
            [str(dash_html), "--data", str(csv_live), "--watch", "--interval", "1.0", "--no-initial", "--json"],
            cwd=ROOT,
            patch_tools=True,
            module_overrides={"watch_refresh": lambda c, **kw: real_watch(c, sleep_fn=_interrupt_sleep, **{k: v for k, v in kw.items() if k != "sleep_fn"})},
        )
        s.eq("CLI --watch exits 0 on KeyboardInterrupt", r_ki_cli.returncode, 0)
        s.chk(json.loads(r_ki_cli.stdout)["cycles"] == 1, "CLI --watch --json outputs WatchSummary on Ctrl-C", r_ki_cli.stdout)

        # ------------------------------------------------------------------
        print("\n6. OS schedule generator matrix: 4 targets x 5 cadences x default & --at 08:30")
        alt_out = work / "out-copy.html"
        theme_file = work / "brand.json"
        theme_file.write_text('{"name": "Brand", "accent": "#115588"}', encoding="utf-8")
        full_cfg = tun_refresh.RefreshConfig(
            target=dash_html,
            data_path=csv_live,
            out_path=alt_out,
            source="ERP eksport",
            requested_by="Analyseteamet",
            sheet="Salg",
            theme_path=theme_file,
            verify=True,
        )

        expected_cron = {
            ("hourly", "07:00"): ["0", "*", "*", "*", "*"],
            ("daily", "07:00"): ["0", "7", "*", "*", "*"],
            ("weekdays", "07:00"): ["0", "7", "*", "*", "1-5"],
            ("weekly", "07:00"): ["0", "7", "*", "*", "1"],
            ("every-15m", "07:00"): ["*/15", "*", "*", "*", "*"],
            ("hourly", "08:30"): ["30", "*", "*", "*", "*"],
            ("daily", "08:30"): ["30", "8", "*", "*", "*"],
            ("weekdays", "08:30"): ["30", "8", "*", "*", "1-5"],
            ("weekly", "08:30"): ["30", "8", "*", "*", "1"],
            ("every-15m", "08:30"): ["*/15", "*", "*", "*", "*"],
        }
        expected_systemd_cal = {
            ("hourly", "07:00"): "OnCalendar=*-*-* *:00:00",
            ("daily", "07:00"): "OnCalendar=*-*-* 07:00:00",
            ("weekdays", "07:00"): "OnCalendar=Mon..Fri *-*-* 07:00:00",
            ("weekly", "07:00"): "OnCalendar=Mon *-*-* 07:00:00",
            ("every-15m", "07:00"): "OnCalendar=*:0/15:00",
            ("hourly", "08:30"): "OnCalendar=*-*-* *:30:00",
            ("daily", "08:30"): "OnCalendar=*-*-* 08:30:00",
            ("weekdays", "08:30"): "OnCalendar=Mon..Fri *-*-* 08:30:00",
            ("weekly", "08:30"): "OnCalendar=Mon *-*-* 08:30:00",
            ("every-15m", "08:30"): "OnCalendar=*:0/15:00",
        }

        for at_t in ("07:00", "08:30"):
            hh, mm = map(int, at_t.split(":"))
            want_boundary = f"2026-01-01T{hh:02d}:{mm:02d}:00"
            for cad in tun_schedule.CADENCES:
                # cron
                c_out = tun_schedule.emit_schedule(full_cfg, "cron", cadence=cad, at_time=at_t)
                c_line = _cron_entry_line(c_out)
                c_tokens = shlex.split(c_line)
                s.chk(
                    c_tokens[:5] == expected_cron[(cad, at_t)]
                    and "crontab -e" in c_out
                    and str(dash_html.resolve()) in c_tokens
                    and str(csv_live.resolve()) in c_tokens
                    and "--verify" in c_tokens
                    and "--sheet" in c_tokens and "Salg" in c_tokens
                    and "--out" in c_tokens and str(alt_out.resolve()) in c_tokens,
                    f"cron {cad}@{at_t} parses with shlex.split and carries exact schedule + flags",
                    c_line,
                )

                # systemd
                sy_out = tun_schedule.emit_schedule(full_cfg, "systemd", cadence=cad, at_time=at_t)
                s.chk(
                    "[Unit]" in sy_out
                    and "[Service]" in sy_out
                    and "Type=oneshot" in sy_out
                    and "ExecStart=" in sy_out
                    and "[Timer]" in sy_out
                    and expected_systemd_cal[(cad, at_t)] in sy_out
                    and "Persistent=true" in sy_out
                    and "systemctl --user enable --now tun-refresh-salg.timer" in sy_out,
                    f"systemd {cad}@{at_t} emits paired service/timer with {expected_systemd_cal[(cad, at_t)]}",
                )

                # launchd
                ld_out = tun_schedule.emit_schedule(full_cfg, "launchd", cadence=cad, at_time=at_t)
                pl = plistlib.loads(ld_out.encode("utf-8"))
                sched_ok = (
                    (cad == "every-15m" and pl.get("StartInterval") == 900)
                    or (cad == "hourly" and pl.get("StartCalendarInterval") == {"Minute": mm})
                    or (cad == "daily" and pl.get("StartCalendarInterval") == {"Hour": hh, "Minute": mm})
                    or (cad == "weekly" and pl.get("StartCalendarInterval") == {"Weekday": 1, "Hour": hh, "Minute": mm})
                    or (
                        cad == "weekdays"
                        and pl.get("StartCalendarInterval") == [
                            {"Weekday": d, "Hour": hh, "Minute": mm} for d in (1, 2, 3, 4, 5)
                        ]
                    )
                )
                s.chk(
                    sched_ok
                    and pl.get("Label") == "com.tun.refresh.salg"
                    and pl.get("RunAtLoad") is False
                    and "launchctl bootstrap" in ld_out
                    and str(dash_html.resolve()) in pl.get("ProgramArguments", [])
                    and "--verify" in pl.get("ProgramArguments", []),
                    f"launchd {cad}@{at_t} parses via plistlib.loads with exact schedule & ProgramArguments",
                    str(pl),
                )

                # schtasks (Windows Task Scheduler 1.2 XML)
                sc_out = tun_schedule.emit_schedule(full_cfg, "schtasks", cadence=cad, at_time=at_t)
                root = ET.fromstring(sc_out)
                cal_el = root.find(f"{_win_tag('Triggers')}/{_win_tag('CalendarTrigger')}")
                cmd_el = root.find(f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Command')}")
                args_el = root.find(f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Arguments')}")
                prin_el = root.find(f"{_win_tag('Principals')}/{_win_tag('Principal')}")
                set_el = root.find(_win_tag("Settings"))
                rep_el = cal_el.find(_win_tag("Repetition")) if cal_el is not None else None
                sb_el = cal_el.find(_win_tag("StartBoundary")) if cal_el is not None else None
                day_el = cal_el.find(f"{_win_tag('ScheduleByDay')}/{_win_tag('DaysInterval')}") if cal_el is not None else None
                dow_el = cal_el.find(f"{_win_tag('ScheduleByWeek')}/{_win_tag('DaysOfWeek')}") if cal_el is not None else None
                dow_names = [child.tag.split("}", 1)[-1] for child in dow_el] if dow_el is not None else []
                trig_ok = (
                    sb_el is not None and sb_el.text == want_boundary
                    and (
                        (cad == "daily" and rep_el is None and day_el is not None and day_el.text == "1")
                        or (cad == "hourly" and rep_el is not None and rep_el.findtext(_win_tag("Interval")) == "PT1H" and rep_el.findtext(_win_tag("Duration")) == "P1D")
                        or (cad == "every-15m" and rep_el is not None and rep_el.findtext(_win_tag("Interval")) == "PT15M" and rep_el.findtext(_win_tag("Duration")) == "P1D")
                        or (cad == "weekdays" and dow_names == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"])
                        or (cad == "weekly" and dow_names == ["Monday"])
                    )
                )
                parsed_win_args = _parse_win_argv(args_el.text or "") if args_el is not None else []
                s.chk(
                    root.tag == _win_tag("Task")
                    and root.attrib.get("version") == "1.2"
                    and trig_ok
                    and prin_el is not None
                    and prin_el.findtext(_win_tag("LogonType")) == "InteractiveToken"
                    and prin_el.findtext(_win_tag("RunLevel")) == "LeastPrivilege"
                    and set_el is not None
                    and set_el.findtext(_win_tag("MultipleInstancesPolicy")) == "IgnoreNew"
                    and set_el.findtext(_win_tag("StartWhenAvailable")) == "true"
                    and set_el.findtext(_win_tag("ExecutionTimeLimit")) == "PT1H"
                    and cmd_el is not None and cmd_el.text == "py.exe"
                    and parsed_win_args[:1] == ["-3"]
                    and str(dash_html.resolve()) in parsed_win_args
                    and str(csv_live.resolve()) in parsed_win_args
                    and "--verify" in parsed_win_args
                    and 'schtasks /Create /TN "TunRefresh-salg" /XML "TunRefresh-salg.xml" /F' in sc_out
                    and " /TR " not in sc_out,
                    f"schtasks {cad}@{at_t} emits valid Task Scheduler 1.2 XML (zero /TR cmd.exe)",
                    sc_out[:260],
                )

        # ------------------------------------------------------------------
        print("\n7. Adversarial paths & special characters (spaces, &, <, >, quotes, $, %, %USERNAME%, æøå)")
        tricky_dir = work / "OneDrive - R&D & <Q1> '26'"
        tricky_dir.mkdir()
        tricky_html = tricky_dir / 'Salg "Øst" & <Nord>.html'
        tricky_csv = tricky_dir / "Data 100% $HOME %USERNAME% & <raw>.csv"
        tricky_cfg = tun_refresh.RefreshConfig(
            target=tricky_html,
            data_path=tricky_csv,
            source='ERP & calc.exe <BI> %USERNAME% "100%" $USD',
            requested_by="Økonomi & Analyse",
        )

        # launchd MUST parse via plistlib.loads and preserve EVERY character unmangled
        ld_tricky = tun_schedule.emit_schedule(tricky_cfg, "launchd", cadence="daily", at_time="08:30")
        pl_tricky = plistlib.loads(ld_tricky.encode("utf-8"))
        prog_args = pl_tricky["ProgramArguments"]
        s.chk(
            str(tricky_html.resolve()) in prog_args
            and str(tricky_csv.resolve()) in prog_args
            and 'ERP & calc.exe <BI> %USERNAME% "100%" $USD' in prog_args
            and "Økonomi & Analyse" in prog_args,
            "launchd plist parses via plistlib.loads and preserves spaces, &, <, >, quotes, $, %, æøå verbatim",
            str(prog_args),
        )
        s.chk(
            pl_tricky["Label"].startswith("com.tun.refresh.salg-ost-nord"),
            f"launchd label safely slugifies Norwegian/special filename ({pl_tricky['Label']})",
        )

        # cron MUST parse with shlex.split and escape % as \%
        cr_tricky = tun_schedule.emit_schedule(tricky_cfg, "cron", cadence="daily", at_time="08:30")
        cr_line = _cron_entry_line(cr_tricky)
        cr_tokens = shlex.split(cr_line)
        s.chk(
            len(cr_tokens) >= 12
            and r"100\%" in cr_line
            and str(tricky_html.resolve()) in cr_tokens,
            "cron escapes spaces, quotes, &, <, > cleanly for shlex.split and escapes % as \\%",
            cr_line,
        )

        # systemd MUST escape % -> %%, $ -> $$, " -> \" in ExecStart=
        sy_tricky = tun_schedule.emit_schedule(tricky_cfg, "systemd", cadence="daily", at_time="08:30")
        exec_lines = [ln for ln in sy_tricky.splitlines() if ln.startswith("ExecStart=")]
        s.chk(
            len(exec_lines) == 1
            and "100%%" in exec_lines[0]
            and "$$HOME" in exec_lines[0]
            and "$$USD" in exec_lines[0]
            and r'\"100%%\"' in exec_lines[0],
            "systemd ExecStart= escapes double quotes, %, and $ safely on a single line",
            str(exec_lines),
        )

        # systemd MUST resolve relative --python paths containing '/' to absolute paths
        sy_rel_py = tun_schedule.emit_schedule(
            cfg, "systemd", cadence="daily", at_time="08:30", python_exe="./venv/bin/python3",
        )
        sy_rel_exec = [ln for ln in sy_rel_py.splitlines() if ln.startswith("ExecStart=")][0]
        want_abs_py = os.path.abspath("./venv/bin/python3")
        s.chk(
            sy_rel_exec.startswith(f'ExecStart="{want_abs_py}"')
            and '"./venv/bin/python3"' not in sy_rel_exec,
            f"systemd resolves relative --python ./venv/bin/python3 to absolute path ({want_abs_py})",
            sy_rel_exec,
        )

        # schtasks XML MUST parse via ET.fromstring and round-trip ALL adversarial args via CommandLineToArgvW
        sc_tricky = tun_schedule.emit_schedule(tricky_cfg, "schtasks", cadence="daily", at_time="08:30")
        sc_root = ET.fromstring(sc_tricky)
        sc_cmd = sc_root.findtext(f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Command')}")
        sc_args_raw = sc_root.findtext(f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Arguments')}") or ""
        sc_args_decoded = _parse_win_argv(sc_args_raw)
        s.chk(
            sc_cmd == "py.exe"
            and sc_args_decoded[0] == "-3"
            and str(tricky_html.resolve()) in sc_args_decoded
            and str(tricky_csv.resolve()) in sc_args_decoded
            and 'ERP & calc.exe <BI> %USERNAME% "100%" $USD' in sc_args_decoded
            and "Økonomi & Analyse" in sc_args_decoded
            and " /TR " not in sc_tricky
            and not sc_args_raw.startswith('"py'),
            "schtasks XML round-trips OneDrive R&D, calc.exe, %USERNAME%, quotes, <, > with zero cmd.exe /TR inversion",
            str(sc_args_decoded),
        )
        # Also verify explicit custom --python in schtasks puts it in <Command> without injecting -3
        sc_custom_py = tun_schedule.emit_schedule(
            cfg, "schtasks", cadence="daily", python_exe=r"C:\Program Files\Python312\python.exe",
        )
        sc_cp_root = ET.fromstring(sc_custom_py)
        s.eq(
            "schtasks with explicit --python puts executable in <Command>",
            sc_cp_root.findtext(f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Command')}"),
            r"C:\Program Files\Python312\python.exe",
        )
        s.chk(
            "-3" not in _parse_win_argv(sc_cp_root.findtext(f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Arguments')}") or ""),
            "schtasks with explicit --python omits py.exe -3 flag",
        )

        # ------------------------------------------------------------------
        print("\n8. Shared CLI helpers (add_schedule_arguments & run_schedule_or_watch) + safety refusals")
        ap_shared = argparse.ArgumentParser(prog="test-refresh")
        tun_schedule.add_schedule_arguments(ap_shared)
        ns_none = ap_shared.parse_args([])
        s.eq(
            "run_schedule_or_watch returns None when neither --watch nor --emit-schedule is set",
            tun_schedule.run_schedule_or_watch(ns_none, cfg),
            None,
        )
        ap_no_json = argparse.ArgumentParser(prog="test-refresh-nojson")
        tun_schedule.add_schedule_arguments(ap_no_json, include_json=False)
        ns_nj = ap_no_json.parse_args(["--emit-schedule", "cron", "--cadence", "weekly", "--at", "09:15"])
        s.eq(
            "add_schedule_arguments(include_json=False) registers all schedule flags cleanly",
            (ns_nj.emit_schedule, ns_nj.cadence, ns_nj.at, hasattr(ns_nj, "as_json")),
            ("cron", "weekly", "09:15", False),
        )

        # --emit-schedule + --json returns structured JSON payload with parseable schedule
        r_json_sched = _run_sched(
            str(dash_html), "--data", str(csv_live),
            "--emit-schedule", "schtasks", "--cadence", "weekdays", "--at", "08:30", "--json",
        )
        s.eq("CLI --emit-schedule schtasks --json exits 0", r_json_sched.returncode, 0)
        js_payload = json.loads(r_json_sched.stdout)
        s.chk(
            js_payload.get("target") == "schtasks"
            and js_payload.get("cadence") == "weekdays"
            and js_payload.get("at") == "08:30"
            and ET.fromstring(js_payload["schedule"]).tag == _win_tag("Task"),
            "CLI --emit-schedule --json returns structured {target, cadence, at, schedule} with valid XML",
            str(list(js_payload.keys())),
        )

        for bad_target in ("at", "", "cron\n", "crontab"):
            ok_refused = False
            try:
                tun_schedule.emit_schedule(cfg, bad_target)
            except ValueError:
                ok_refused = True
            s.chk(ok_refused, f"refuses invalid schedule target {bad_target!r}")

        for bad_cad in ("minutely", "every-5m", "", "daily\n"):
            ok_refused = False
            try:
                tun_schedule.emit_schedule(cfg, "cron", cadence=bad_cad)
            except ValueError:
                ok_refused = True
            s.chk(ok_refused, f"refuses invalid cadence {bad_cad!r}")

        for bad_at in ("25:99", "24:00", "7:00", "bad", "07:00\n", "-1:00", "12:60"):
            ok_refused = False
            try:
                tun_schedule.emit_schedule(cfg, "cron", at_time=bad_at)
            except ValueError:
                ok_refused = True
            s.chk(ok_refused, f"refuses invalid at_time {bad_at!r}")

        injection_cases: list[tuple[str, tun_refresh.RefreshConfig, dict[str, str]]] = [
            ("newline in target path", tun_refresh.RefreshConfig(target=work / "a\nb.html", data_path=csv_live), {}),
            ("CR in data_path", tun_refresh.RefreshConfig(target=dash_html, data_path=work / "a\rb.csv"), {}),
            ("NUL in target path", tun_refresh.RefreshConfig(target=pathlib.Path("a\x00b.html"), data_path=csv_live), {}),
            ("newline in --source", tun_refresh.RefreshConfig(target=dash_html, data_path=csv_live, source="ok\n* * * * * evil"), {}),
            ("CR in --sheet", tun_refresh.RefreshConfig(target=dash_html, data_path=csv_live, sheet="S1\rbad"), {}),
            ("NUL in --requested-by", tun_refresh.RefreshConfig(target=dash_html, data_path=csv_live, requested_by="Team\x00X"), {}),
            ("newline in job_name", cfg, {"job_name": "ok\nevil"}),
            ("newline in python_exe", cfg, {"python_exe": "/usr/bin/python3\nevil"}),
        ]
        for label, bad_cfg, kw in injection_cases:
            for sched_tgt in tun_schedule.SCHEDULE_TARGETS:
                refused = False
                try:
                    tun_schedule.emit_schedule(bad_cfg, sched_tgt, **kw)
                except ValueError:
                    refused = True
                if not refused:
                    s.chk(False, f"refuses {label} across all 4 targets (leaked on {sched_tgt})")
                    break
            else:
                s.chk(True, f"refuses {label} cleanly across all 4 targets")

        r_both = _run_sched(str(dash_html), "--data", str(csv_live), "--watch", "--emit-schedule", "cron")
        s.chk(r_both.returncode == 2 and "Traceback" not in r_both.stderr, "CLI refuses --watch + --emit-schedule cleanly")
        r_neither = _run_sched(str(dash_html), "--data", str(csv_live))
        s.chk(r_neither.returncode == 2 and "Traceback" not in r_neither.stderr, "CLI refuses neither --watch nor --emit-schedule cleanly")
        r_cli_cron = _run_sched(str(dash_html), "--data", str(csv_live), "--emit-schedule", "cron", "--cadence", "weekdays", "--at", "08:30")
        s.chk(r_cli_cron.returncode == 0 and "30 8 * * 1-5" in r_cli_cron.stdout, "CLI --emit-schedule cron works end-to-end")

        # ------------------------------------------------------------------
        print("\n9. Acyclic module DAG check (tun_schedule does not import tun)")
        tree = ast.parse(SCHED.read_text(encoding="utf-8"))
        sched_imps: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                sched_imps.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                sched_imps.add(node.module.split(".")[0])
        s.chk("tun" not in sched_imps, f"tun_schedule.py does not import tun (imports={sorted(sched_imps)})")

        # ------------------------------------------------------------------
        print("\n10. Mutation controls via _harness.call_mutated('tun_schedule.py', ...)")
        csv_live.write_text(csv_v5, encoding="utf-8")
        corrupt_csv = work / "corrupt-mut.csv"
        corrupt_csv.write_text("BadCol1,BadCol2\n1,2\n", encoding="utf-8")

        with _harness.patch_subprocess_for_tools():
            # Control 1: SHA-256 content dedup
            healthy_dedup = _run_sched(
                str(dash_html), "--data", str(csv_live),
                "--watch", "--interval", "0.05", "--max-cycles", "2", "--json",
            )
            mut_dedup = _harness.call_mutated(
                "tun_schedule.py",
                [("elif fp.sha256 == last_ok_digest:", "elif False:")],
                [str(dash_html), "--data", str(csv_live),
                 "--watch", "--interval", "0.05", "--max-cycles", "2", "--json"],
            )
            s.chk(
                healthy_dedup.returncode == 0 and json.loads(healthy_dedup.stdout)["refreshes"] == 1
                and mut_dedup.returncode == 0 and json.loads(mut_dedup.stdout)["refreshes"] == 2,
                "mutation control 1: breaking SHA-256 dedup flips unchanged 2-cycle refreshes from 1 to 2",
                f"healthy={healthy_dedup.stdout!r}, mutated={mut_dedup.stdout!r}",
            )

            # Control 2: corrupt-file watcher resilience
            healthy_resil = _run_sched(
                str(dash_html), "--data", str(corrupt_csv),
                "--watch", "--max-cycles", "1", "--json",
            )
            mut_crashed = False
            mut_detail = ""
            try:
                mut_resil = _harness.call_mutated(
                    "tun_schedule.py",
                    [("except (RuntimeError, OSError, ValueError, csv.Error) as exc:", "except KeyError as exc:")],
                    [str(dash_html), "--data", str(corrupt_csv),
                     "--watch", "--max-cycles", "1", "--json"],
                )
                mut_crashed = mut_resil.returncode != 0
                mut_detail = f"rc={mut_resil.returncode}"
            except RuntimeError as exc:
                mut_crashed = True
                mut_detail = f"RuntimeError: {exc}"
            s.chk(
                healthy_resil.returncode == 0 and json.loads(healthy_resil.stdout)["failures"] == 1
                and mut_crashed,
                "mutation control 2: breaking corrupt-file catch crashes watcher instead of logging failures=1",
                f"healthy_rc={healthy_resil.returncode}, mut={mut_detail}",
            )

            # Control 3: newline / control-char injection refusal
            inj_argv = [
                str(dash_html), "--data", str(csv_live),
                "--emit-schedule", "cron", "--source", "ok\n* * * * * evil",
            ]
            healthy_inj = _run_sched(*inj_argv)
            mut_inj = _harness.call_mutated(
                "tun_schedule.py",
                [('if ch in ("\\r", "\\n", "\\x00") or code < 0x20 or code == 0x7F:', "if False:")],
                inj_argv,
            )
            s.chk(
                healthy_inj.returncode == 2 and mut_inj.returncode == 0 and "* * * * * evil" in mut_inj.stdout,
                "mutation control 3: removing newline guard allows crontab injection instead of exit 2 refusal",
                f"healthy_rc={healthy_inj.returncode}, mut_rc={mut_inj.returncode}",
            )

            # Control 4: launchd XML escaping verified by plistlib.loads
            xml_argv = [
                str(dash_html), "--data", str(csv_live),
                "--emit-schedule", "launchd", "--source", "R&D <Q1>",
            ]
            healthy_xml = _run_sched(*xml_argv)
            mut_xml = _harness.call_mutated(
                "tun_schedule.py",
                [('plist_xml = ET.tostring(plist, encoding="unicode")',
                  'plist_xml = ET.tostring(plist, encoding="unicode").replace("&amp;", "&")')],
                xml_argv,
            )
            healthy_pl = plistlib.loads(healthy_xml.stdout.encode("utf-8"))
            mut_xml_failed = False
            try:
                plistlib.loads(mut_xml.stdout.encode("utf-8"))
            except Exception:
                mut_xml_failed = True
            s.chk(
                healthy_xml.returncode == 0 and "R&D <Q1>" in healthy_pl["ProgramArguments"] and mut_xml_failed,
                "mutation control 4: breaking plist XML escaping causes plistlib.loads to reject output",
            )

            # Control 5: Windows Task Scheduler XML escaping verified by ET.fromstring
            win_argv = [
                str(dash_html), "--data", str(csv_live),
                "--emit-schedule", "schtasks", "--source", "R&D <Q1>",
            ]
            healthy_win = _run_sched(*win_argv)
            mut_win = _harness.call_mutated(
                "tun_schedule.py",
                [('task_xml = ET.tostring(task, encoding="unicode")',
                  'task_xml = ET.tostring(task, encoding="unicode").replace("&amp;", "&")')],
                win_argv,
            )
            healthy_win_args = _parse_win_argv(
                ET.fromstring(healthy_win.stdout).findtext(
                    f"{_win_tag('Actions')}/{_win_tag('Exec')}/{_win_tag('Arguments')}"
                ) or ""
            )
            mut_win_failed = False
            try:
                ET.fromstring(mut_win.stdout)
            except ET.ParseError:
                mut_win_failed = True
            s.chk(
                healthy_win.returncode == 0 and "R&D <Q1>" in healthy_win_args and mut_win_failed,
                "mutation control 5: breaking Windows Task XML escaping causes ET.fromstring to reject output",
            )

    return s.finish()


if __name__ == "__main__":
    raise SystemExit(main())
