#!/usr/bin/env python3
# Copyright (C) 2026 The Tún authors (see AUTHORS.md)
# This file is part of Tún, and part of its Artefact Runtime. Licence: GNU AGPL v3
# or later (see LICENSE), with the Tún Artefact Exception v1.1 (see
# COPYING.ARTEFACT-EXCEPTION): documents generated with this file may be conveyed
# under terms of your choice, provided the Origin Notice is preserved.
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Build a self-contained "What if?" scenario calculator in one HTML file.

Every assumption is an explicit interactive input (slider + numeric box) and every
output displays both its exact symbolic formula and its live substituted calculation
right beside the computed number. Formulas are parsed and validated once in Python
into a compact pre-validated AST and token list embedded in the HTML; the browser
runs only a small AST evaluator with zero eval() and zero new Function().

  python3 tools/build_calculator.py \\
    --data examples/58-scenario-calculator/modell.json \\
    --title "Hva hvis? Pris- og volumkalkulator" \\
    --source "Syntetisk eksempelmodell (modell.json)" \\
    --requested-by "Prosjekteier" \\
    --out examples/58-scenario-calculator/kalkulator.html

Refuses missing or empty inputs/outputs, invalid ranges (min >= max, default outside
[min, max], step <= 0), duplicate or reserved IDs, unknown variables, disallowed
syntax or functions, cyclic formula dependencies, and non-finite baseline results
(such as division by zero). Stdlib only.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import html
import json
import math
import pathlib
import re
import sys
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import build_stamp  # noqa: E402
import feedback_link  # noqa: E402
import i18n  # noqa: E402
import tun_brand  # noqa: E402
import tun_core  # noqa: E402
import tun_page  # noqa: E402
from tun_core import NOT_STATED, as_script_json, die  # noqa: E402

TEMPLATE = ROOT / "templates" / "calculator.html"
STRINGS = "calculator"

ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]*$")
ALLOWED_FUNCS: dict[str, tuple[int, int]] = {
    "min": (2, 32),
    "max": (2, 32),
    "abs": (1, 1),
    "round": (1, 2),
    "clamp": (3, 3),
}
RESERVED_IDS = frozenset(ALLOWED_FUNCS) | frozenset({
    "constructor", "prototype", "__proto__", "toString", "valueOf",
    "window", "document", "globalThis", "eval", "Function", "NaN", "Infinity",
})
MAX_DEPTH = 64
MAX_TOKENS = 256
MAX_INPUTS = 24
MAX_OUTPUTS = 24
MAX_SENS_STEPS = 12


class ExprError(ValueError):
    """Raised on invalid syntax, unknown variables, disallowed calls, or math errors."""


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_ascii_digit(ch: str) -> bool:
    return "0" <= ch <= "9"


def _is_ascii_ident_start(ch: str) -> bool:
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch == "_"


def _is_ascii_ident_char(ch: str) -> bool:
    return _is_ascii_ident_start(ch) or _is_ascii_digit(ch)


def _fmt_attr(value: float) -> str:
    """Format a finite float as an exact plain decimal string without scientific notation."""
    if value == 0.0:
        return "0"
    if value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    text = format(Decimal(str(value)).normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _round_val(x: float, digits: float = 0.0) -> float:
    if not math.isfinite(x) or not math.isfinite(digits):
        raise ExprError("non-finite argument to round()")
    d = int(math.trunc(digits))
    if d < 0 or d > 10:
        raise ExprError("round() digits must be between 0 and 10")
    factor = 10.0 ** d
    res = math.copysign(math.floor(abs(x) * factor + 0.5 + 1e-12), x) / factor
    return 0.0 if res == 0.0 else res


def _decimals_from_step(step: float) -> int:
    text = f"{step:.6f}".rstrip("0").rstrip(".")
    return len(text.split(".")[1]) if "." in text else 0


def fmt_num(value: float, lang: str, decimals: int = 0) -> str:
    rounded = _round_val(float(value), decimals)
    if rounded == 0.0:
        rounded = 0.0
    neg = rounded < 0
    raw = f"{abs(rounded):,.{decimals}f}"
    if lang == "nb":
        raw = raw.replace(",", " ").replace(".", ",")
    return ("\u2212" if neg else "") + raw


def fmt_with_unit(value: float, lang: str, decimals: int = 0, unit: str = "") -> str:
    base = fmt_num(value, lang, decimals)
    return f"{base} {unit}" if unit else base


def esc_comment(text: str) -> str:
    return html.escape(text, quote=True).replace("--", "- -")


# ---------------------------------------------------------------------------
# Safe recursive-descent arithmetic parser & evaluator (zero eval)
# ---------------------------------------------------------------------------

def tokenize(expr: str) -> list[tuple[str, str, float | None]]:
    """Tokenize an arithmetic expression using strict ASCII classes and a token cap."""
    if not isinstance(expr, str) or not expr.strip():
        raise ExprError("empty expression")
    tokens: list[tuple[str, str, float | None]] = []
    i, n = 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in " \t\r\n":
            i += 1
            continue
        if _is_ascii_digit(ch) or ch == ".":
            start = i
            dots = 0
            while i < n and (_is_ascii_digit(expr[i]) or expr[i] == "."):
                if expr[i] == ".":
                    dots += 1
                i += 1
            text = expr[start:i]
            if dots > 1 or text == "." or (i < n and _is_ascii_ident_start(expr[i])):
                raise ExprError(f"invalid number literal {text!r}")
            try:
                val = float(text)
            except ValueError as exc:
                raise ExprError(f"invalid number literal {text!r}") from exc
            if not math.isfinite(val):
                raise ExprError(f"non-finite number {text!r}")
            tokens.append(("NUM", text, val))
        elif _is_ascii_ident_start(ch):
            start = i
            while i < n and _is_ascii_ident_char(expr[i]):
                i += 1
            tokens.append(("IDENT", expr[start:i], None))
        elif ch in "+-*/(),":
            tokens.append(("OP", ch, None))
            i += 1
        else:
            raise ExprError(f"disallowed character {ch!r}")
        if len(tokens) > MAX_TOKENS:
            raise ExprError(f"expression exceeds limit of {MAX_TOKENS} tokens")
    if not tokens:
        raise ExprError("empty expression")
    return tokens


def parse_tokens(tokens: list[tuple[str, str, float | None]]) -> dict[str, Any]:
    """Parse tokens into a safe AST; reject disallowed functions and trailing tokens."""
    pos = 0

    def peek() -> tuple[str, str, float | None] | None:
        return tokens[pos] if pos < len(tokens) else None

    def take() -> tuple[str, str, float | None]:
        nonlocal pos
        tok = tokens[pos]
        pos += 1
        return tok

    def parse_expr(depth: int) -> dict[str, Any]:
        if depth > MAX_DEPTH:
            raise ExprError("expression nesting exceeds depth limit")
        left = parse_term(depth + 1)
        while (tok := peek()) is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = take()[1]
            left = {"t": "bin", "op": op, "a": left, "b": parse_term(depth + 1)}
        return left

    def parse_term(depth: int) -> dict[str, Any]:
        if depth > MAX_DEPTH:
            raise ExprError("expression nesting exceeds depth limit")
        left = parse_unary(depth + 1)
        while (tok := peek()) is not None and tok[0] == "OP" and tok[1] in ("*", "/"):
            op = take()[1]
            left = {"t": "bin", "op": op, "a": left, "b": parse_unary(depth + 1)}
        return left

    def parse_unary(depth: int) -> dict[str, Any]:
        if depth > MAX_DEPTH:
            raise ExprError("expression nesting exceeds depth limit")
        if (tok := peek()) is not None and tok[0] == "OP" and tok[1] in ("+", "-"):
            op = take()[1]
            return {"t": "un", "op": op, "x": parse_unary(depth + 1)}
        return parse_primary(depth + 1)

    def parse_primary(depth: int) -> dict[str, Any]:
        if depth > MAX_DEPTH:
            raise ExprError("expression nesting exceeds depth limit")
        tok = peek()
        if tok is None:
            raise ExprError("unexpected end of expression")
        if tok[0] == "NUM":
            take()
            return {"t": "num", "v": float(tok[2])}
        if tok[0] == "IDENT":
            name = take()[1]
            nxt = peek()
            if nxt is not None and nxt[0] == "OP" and nxt[1] == "(":
                if name not in ALLOWED_FUNCS:
                    allowed = ", ".join(sorted(ALLOWED_FUNCS))
                    raise ExprError(f"disallowed function {name!r} (allowed: {allowed})")
                take()
                if peek() is None or peek()[1] == ")":
                    raise ExprError(f"function {name}() requires arguments")
                args = [parse_expr(depth + 1)]
                while (sep := peek()) is not None and sep[0] == "OP" and sep[1] == ",":
                    take()
                    args.append(parse_expr(depth + 1))
                if (end := peek()) is None or end[1] != ")":
                    raise ExprError(f"missing ')' in call to {name}()")
                take()
                lo_arity, hi_arity = ALLOWED_FUNCS[name]
                if not (lo_arity <= len(args) <= hi_arity):
                    raise ExprError(f"{name}() takes {lo_arity}..{hi_arity} argument(s), got {len(args)}")
                return {"t": "call", "fn": name, "args": args}
            return {"t": "var", "n": name}
        if tok[0] == "OP" and tok[1] == "(":
            take()
            inner = parse_expr(depth + 1)
            if (end := peek()) is None or end[1] != ")":
                raise ExprError("missing closing ')'")
            take()
            return inner
        raise ExprError(f"unexpected token {tok[1]!r}")

    ast = parse_expr(0)
    if pos != len(tokens):
        raise ExprError(f"unexpected trailing token {tokens[pos][1]!r}")
    return ast


def extract_vars(node: dict[str, Any]) -> set[str]:
    kind = node["t"]
    if kind == "var":
        return {node["n"]}
    if kind == "un":
        return extract_vars(node["x"])
    if kind == "bin":
        return extract_vars(node["a"]) | extract_vars(node["b"])
    if kind == "call":
        out: set[str] = set()
        for arg in node["args"]:
            out |= extract_vars(arg)
        return out
    return set()


def eval_ast(node: dict[str, Any], env: dict[str, float]) -> float:
    kind = node["t"]
    if kind == "num":
        return float(node["v"])
    if kind == "var":
        name = node["n"]
        if name not in env:
            raise ExprError(f"unknown variable {name!r}")
        return float(env[name])
    if kind == "un":
        val = eval_ast(node["x"], env)
        res = -val if node["op"] == "-" else val
        return 0.0 if res == 0.0 else res
    if kind == "bin":
        a = eval_ast(node["a"], env)
        b = eval_ast(node["b"], env)
        op = node["op"]
        if op == "+":
            val = a + b
        elif op == "-":
            val = a - b
        elif op == "*":
            val = a * b
        else:
            if b == 0.0:
                raise ExprError("division by zero")
            val = a / b
    elif kind == "call":
        vals = [eval_ast(arg, env) for arg in node["args"]]
        fn = node["fn"]
        if fn == "min":
            val = min(vals)
        elif fn == "max":
            val = max(vals)
        elif fn == "abs":
            val = abs(vals[0])
        elif fn == "round":
            val = _round_val(vals[0], vals[1] if len(vals) > 1 else 0.0)
        elif fn == "clamp":
            lo, hi = min(vals[1], vals[2]), max(vals[1], vals[2])
            val = min(max(vals[0], lo), hi)
        else:
            raise ExprError(f"disallowed function {fn!r}")
    else:
        raise ExprError(f"unknown AST node {kind!r}")
    if not math.isfinite(val):
        raise ExprError("non-finite result")
    return 0.0 if val == 0.0 else val


def serialize_ast(node: dict[str, Any]) -> list[Any]:
    """Encode a validated AST node as a compact array for the JS evaluator."""
    kind = node["t"]
    if kind == "num":
        return ["n", node["v"]]
    if kind == "var":
        return ["v", node["n"]]
    if kind == "un":
        return ["u", node["op"], serialize_ast(node["x"])]
    if kind == "bin":
        return ["b", node["op"], serialize_ast(node["a"]), serialize_ast(node["b"])]
    if kind == "call":
        return ["f", node["fn"], [serialize_ast(arg) for arg in node["args"]]]
    raise ExprError(f"unknown AST node {kind!r}")


def serialize_tokens(tokens: list[tuple[str, str, float | None]]) -> list[list[str]]:
    """Encode validated tokens as compact [kind, text] pairs ('n'/'i'/'o') for live Utregning."""
    kind_map = {"NUM": "n", "IDENT": "i", "OP": "o"}
    return [[kind_map[k], text] for k, text, _ in tokens]


def format_substituted(
    tokens: list[tuple[str, str, float | None]],
    env: dict[str, float],
    decimals_map: dict[str, int],
    lang: str,
    result_text: str,
) -> str:
    """Substitute current variable values into a tokenized formula identically to JS."""
    parts: list[str] = []
    prev: tuple[str, str, float | None] | None = None
    prev_unary = False
    for i, tok in enumerate(tokens):
        nxt = tokens[i + 1] if i + 1 < len(tokens) else None
        is_call = tok[0] == "IDENT" and nxt is not None and nxt[0] == "OP" and nxt[1] == "("
        is_unary = (
            tok[0] == "OP"
            and tok[1] in ("+", "-")
            and (prev is None or (prev[0] == "OP" and prev[1] in "(,+-*/"))
        )
        display = tok[1]
        if tok[0] == "IDENT" and not is_call and tok[1] in env:
            raw_val = env[tok[1]]
            dec = decimals_map.get(tok[1], 0)
            formatted = fmt_num(raw_val, lang, dec)
            if raw_val < 0 and prev is not None and prev[0] == "OP" and prev[1] in "+-*/":
                display = f"({formatted})"
            else:
                display = formatted
        sep = ""
        if i > 0 and prev is not None:
            if tok[0] == "OP" and tok[1] in (")", ","):
                sep = ""
            elif tok[0] == "OP" and tok[1] == "(" and prev[0] == "IDENT":
                sep = ""
            elif prev[0] == "OP" and prev[1] == "(":
                sep = ""
            elif prev[0] == "OP" and prev[1] == ",":
                sep = " "
            elif prev[0] == "OP" and prev[1] in ("+", "-") and prev_unary:
                sep = " " if (tok[0] == "OP" and tok[1] in ("+", "-")) else ""
            elif prev[0] == "OP" and prev[1] in "+-*/" and not prev_unary:
                sep = " "
            elif tok[0] == "OP" and tok[1] in "+-*/":
                sep = "" if is_unary else " "
        parts.append(sep + display)
        prev = tok
        prev_unary = is_unary
    return "".join(parts) + " = " + result_text


def toposort_outputs(order: list[str], deps: dict[str, set[str]], src_name: str) -> list[str]:
    """Return a deterministic topological evaluation order, or die() naming any cycle."""
    color: dict[str, int] = {oid: 0 for oid in order}  # 0=unvisited, 1=visiting, 2=done
    stack: list[str] = []
    result: list[str] = []

    def visit(node: str) -> None:
        color[node] = 1
        stack.append(node)
        for dep in sorted(deps[node], key=order.index):
            if color[dep] == 1:
                idx = stack.index(dep)
                cycle = stack[idx:] + [dep]
                die(f"{src_name}: cyclic dependency in formulas: {' -> '.join(cycle)}. "
                    "Break the cycle so each output depends only on inputs or earlier outputs.")
            if color[dep] == 0:
                visit(dep)
        stack.pop()
        color[node] = 2
        result.append(node)

    for oid in order:
        if color[oid] == 0:
            visit(oid)
    return result


# ---------------------------------------------------------------------------
# Model loading & validation
# ---------------------------------------------------------------------------

def _require_str(obj: dict[str, Any], key: str, what: str, src_name: str) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or not val.strip():
        die(f"{src_name}: {what} needs a non-empty string {key!r}")
    return val.strip()


def _optional_str(obj: dict[str, Any], key: str, what: str, src_name: str) -> str:
    if key not in obj:
        return ""
    val = obj[key]
    if not isinstance(val, str):
        die(f"{src_name}: {what} {key!r} must be a string")
    return val.strip()


def _validate_id(raw_id: Any, kind: str, seen: set[str], src_name: str) -> str:
    if not isinstance(raw_id, str) or not ID_RE.fullmatch(raw_id):
        die(f"{src_name}: {kind} id {raw_id!r} must match [a-zA-Z][a-zA-Z0-9_]*")
    if raw_id in RESERVED_IDS:
        die(f"{src_name}: {kind} id {raw_id!r} is reserved; pick a different variable name")
    if raw_id in seen:
        die(f"{src_name}: duplicate id {raw_id!r}; input and output ids must all be unique")
    seen.add(raw_id)
    return raw_id


def _default_steps(inp: dict[str, Any]) -> list[float]:
    lo, hi, step = inp["min"], inp["max"], inp["step"]
    raw_steps = []
    for i in range(5):
        v = lo + (hi - lo) * i / 4.0
        snapped = lo + round((v - lo) / step) * step
        snapped = min(max(snapped, lo), hi)
        snapped = _round_val(snapped, inp["decimals"])
        if not raw_steps or abs(snapped - raw_steps[-1]) > 1e-9:
            raw_steps.append(snapped)
    if all(abs(s - inp["default"]) > 1e-9 for s in raw_steps):
        raw_steps.append(inp["default"])
        raw_steps.sort()
    return raw_steps[:MAX_SENS_STEPS]


def load_model(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file():
        die(f"{path}: no such file")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        die(f"{path.name}: invalid JSON ({exc})")
    if not isinstance(raw, dict):
        die(f"{path.name}: model must be a JSON object with 'inputs' and 'outputs'")

    raw_inputs = raw.get("inputs")
    raw_outputs = raw.get("outputs")
    if not isinstance(raw_inputs, list) or not raw_inputs:
        die(f"{path.name}: 'inputs' must be a non-empty list of assumptions")
    if not isinstance(raw_outputs, list) or not raw_outputs:
        die(f"{path.name}: 'outputs' must be a non-empty list of calculated outputs")
    if len(raw_inputs) > MAX_INPUTS:
        die(f"{path.name}: {len(raw_inputs)} inputs exceeds ceiling of {MAX_INPUTS}")
    if len(raw_outputs) > MAX_OUTPUTS:
        die(f"{path.name}: {len(raw_outputs)} outputs exceeds ceiling of {MAX_OUTPUTS}")

    seen_ids: set[str] = set()
    inputs: list[dict[str, Any]] = []
    input_map: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(raw_inputs, 1):
        if not isinstance(item, dict):
            die(f"{path.name}: input #{idx} must be a JSON object")
        iid = _validate_id(item.get("id"), "input", seen_ids, path.name)
        label = _require_str(item, "label", f"input {iid!r}", path.name)
        for field in ("min", "max", "default"):
            if field not in item or not _is_num(item[field]):
                die(f"{path.name}: input {iid!r} needs a finite numeric {field!r}")
        lo, hi, default = float(item["min"]), float(item["max"]), float(item["default"])
        step_raw = item.get("step", 1)
        if not _is_num(step_raw) or float(step_raw) <= 0:
            die(f"{path.name}: input {iid!r} step {step_raw!r} must be a finite number > 0")
        step = float(step_raw)
        if lo > hi:
            die(f"{path.name}: input {iid!r} min ({_fmt_attr(lo)}) is greater than max ({_fmt_attr(hi)}); "
                "swap or widen the range")
        if lo == hi:
            die(f"{path.name}: input {iid!r} min equals max ({_fmt_attr(lo)}); widen the range or use a constant")
        if default < lo or default > hi:
            die(f"{path.name}: input {iid!r} default ({_fmt_attr(default)}) is outside "
                f"[{_fmt_attr(lo)}, {_fmt_attr(hi)}]; adjust default, min or max")
        unit = _optional_str(item, "unit", f"input {iid!r}", path.name)
        decimals = _decimals_from_step(step)
        if "decimals" in item:
            dec_raw = item["decimals"]
            if isinstance(dec_raw, bool) or not isinstance(dec_raw, int) or not (0 <= dec_raw <= 6):
                die(f"{path.name}: input {iid!r} decimals must be an integer 0..6")
            decimals = dec_raw
        norm = {
            "id": iid, "label": label, "default": default, "min": lo, "max": hi,
            "step": step, "unit": unit, "decimals": decimals,
        }
        inputs.append(norm)
        input_map[iid] = norm

    outputs: list[dict[str, Any]] = []
    output_map: dict[str, dict[str, Any]] = {}
    parsed_outputs: dict[str, tuple[list[tuple[str, str, float | None]], dict[str, Any], set[str]]] = {}
    for idx, item in enumerate(raw_outputs, 1):
        if not isinstance(item, dict):
            die(f"{path.name}: output #{idx} must be a JSON object")
        oid = _validate_id(item.get("id"), "output", seen_ids, path.name)
        label = _require_str(item, "label", f"output {oid!r}", path.name)
        formula = _require_str(item, "formula", f"output {oid!r}", path.name)
        try:
            tokens = tokenize(formula)
            ast = parse_tokens(tokens)
        except ExprError as exc:
            die(f"{path.name}: output {oid!r} has invalid formula {formula!r}: {exc}")
        refs = extract_vars(ast)
        unit = _optional_str(item, "unit", f"output {oid!r}", path.name)
        if "decimals" in item:
            dec_raw = item["decimals"]
            if isinstance(dec_raw, bool) or not isinstance(dec_raw, int) or not (0 <= dec_raw <= 6):
                die(f"{path.name}: output {oid!r} decimals must be an integer 0..6")
            decimals = dec_raw
        else:
            decimals = 1 if unit == "%" else 0
        norm_out = {
            "id": oid, "label": label, "formula": formula, "unit": unit,
            "decimals": decimals, "highlight": bool(item.get("highlight", False)),
        }
        outputs.append(norm_out)
        output_map[oid] = norm_out
        parsed_outputs[oid] = (tokens, ast, refs)

    all_vars = set(input_map) | set(output_map)
    output_deps: dict[str, set[str]] = {}
    for out in outputs:
        oid = out["id"]
        refs = parsed_outputs[oid][2]
        unknown = sorted(refs - all_vars)
        if unknown:
            die(f"{path.name}: output {oid!r} references unknown variable(s) {', '.join(unknown)} "
                f"(available: {', '.join(sorted(all_vars))})")
        output_deps[oid] = refs & set(output_map)

    eval_order = toposort_outputs([o["id"] for o in outputs], output_deps, path.name)

    def evaluate_scenario(values: dict[str, float], where: str) -> dict[str, float]:
        env: dict[str, float] = {iid: float(values[iid]) for iid in input_map}
        for oid in eval_order:
            ast = parsed_outputs[oid][1]
            try:
                env[oid] = eval_ast(ast, env)
            except ExprError as exc:
                die(f"{path.name}: output {oid!r} failed on {where}: {exc}")
        return env

    baseline_inputs = {inp["id"]: inp["default"] for inp in inputs}
    baseline_env = evaluate_scenario(baseline_inputs, "baseline defaults")
    for out in outputs:
        out["baseline"] = baseline_env[out["id"]]

    presets: list[dict[str, Any]] = []
    raw_presets = raw.get("presets", [])
    if raw_presets is not None:
        if not isinstance(raw_presets, list):
            die(f"{path.name}: 'presets' must be a list")
        preset_ids: set[str] = set()
        for idx, item in enumerate(raw_presets, 1):
            if not isinstance(item, dict):
                die(f"{path.name}: preset #{idx} must be a JSON object")
            plabel = _require_str(item, "label", f"preset #{idx}", path.name)
            if "id" in item:
                pid = _require_str(item, "id", f"preset {plabel!r}", path.name)
            else:
                pid = f"preset_{idx}"
            if pid in preset_ids:
                die(f"{path.name}: duplicate preset id {pid!r}")
            preset_ids.add(pid)
            pvals = item.get("values")
            if not isinstance(pvals, dict) or not pvals:
                die(f"{path.name}: preset {plabel!r} needs a non-empty 'values' object")
            clean_vals: dict[str, float] = {}
            for k, v in pvals.items():
                if k not in input_map:
                    die(f"{path.name}: preset {plabel!r} sets unknown variable {k!r} "
                        f"(inputs: {', '.join(input_map)})")
                if not _is_num(v):
                    die(f"{path.name}: preset {plabel!r} value for {k!r} must be a finite number")
                fv = float(v)
                inp = input_map[k]
                if fv < inp["min"] or fv > inp["max"]:
                    die(f"{path.name}: preset {plabel!r} sets {k}={_fmt_attr(fv)}, outside "
                        f"[{_fmt_attr(inp['min'])}, {_fmt_attr(inp['max'])}]")
                clean_vals[k] = fv
            merged = dict(baseline_inputs)
            merged.update(clean_vals)
            evaluate_scenario(merged, f"preset {plabel!r}")
            presets.append({"id": pid, "label": plabel, "values": merged})

    raw_sens = raw.get("sensitivity")
    if raw_sens is None:
        driver_id = inputs[0]["id"]
        sens_steps = _default_steps(inputs[0])
        sens_outputs = [o["id"] for o in outputs[:3]]
    else:
        if not isinstance(raw_sens, dict):
            die(f"{path.name}: 'sensitivity' must be a JSON object")
        if "driver" in raw_sens:
            driver_id = _require_str(raw_sens, "driver", "sensitivity", path.name)
        else:
            driver_id = inputs[0]["id"]
        if driver_id not in input_map:
            die(f"{path.name}: sensitivity driver {driver_id!r} is not a declared input "
                f"(inputs: {', '.join(input_map)})")
        driver_inp = input_map[driver_id]
        if "steps" in raw_sens and raw_sens["steps"] is not None:
            steps_raw = raw_sens["steps"]
            if not isinstance(steps_raw, list) or not (2 <= len(steps_raw) <= MAX_SENS_STEPS):
                die(f"{path.name}: sensitivity 'steps' must contain 2..{MAX_SENS_STEPS} numbers")
            sens_steps = []
            for sv in steps_raw:
                if not _is_num(sv):
                    die(f"{path.name}: sensitivity step {sv!r} must be a finite number")
                fsv = float(sv)
                if fsv < driver_inp["min"] or fsv > driver_inp["max"]:
                    die(f"{path.name}: sensitivity step {_fmt_attr(fsv)} for {driver_id!r} is outside "
                        f"[{_fmt_attr(driver_inp['min'])}, {_fmt_attr(driver_inp['max'])}]")
                sens_steps.append(fsv)
        else:
            sens_steps = _default_steps(driver_inp)
        if "outputs" in raw_sens and raw_sens["outputs"] is not None:
            outs_raw = raw_sens["outputs"]
            if not isinstance(outs_raw, list) or not outs_raw:
                die(f"{path.name}: sensitivity 'outputs' must be a non-empty list of output ids")
            sens_outputs = []
            for oid in outs_raw:
                if not isinstance(oid, str) or oid not in output_map:
                    die(f"{path.name}: sensitivity output {oid!r} is not a declared output "
                        f"(outputs: {', '.join(output_map)})")
                if oid not in sens_outputs:
                    sens_outputs.append(oid)
        else:
            sens_outputs = [o["id"] for o in outputs[:3]]

    sens_rows: list[tuple[float, dict[str, float]]] = []
    for step_val in sens_steps:
        step_inputs = dict(baseline_inputs)
        step_inputs[driver_id] = step_val
        sens_rows.append((step_val, evaluate_scenario(step_inputs, f"sensitivity {driver_id}={_fmt_attr(step_val)}")))

    description = _optional_str(raw, "description", "model", path.name)
    return {
        "description": description,
        "inputs": inputs,
        "outputs": outputs,
        "eval_order": eval_order,
        "presets": presets,
        "sensitivity": {
            "driver": driver_id,
            "steps": sens_steps,
            "outputs": sens_outputs,
        },
        "baseline_env": baseline_env,
        "sens_rows": sens_rows,
        "parsed_outputs": parsed_outputs,
    }


# ---------------------------------------------------------------------------
# Static HTML rendering (baseline + no-JS view)
# ---------------------------------------------------------------------------

def render_presets(presets: list[dict[str, Any]], baseline_inputs: dict[str, float]) -> str:
    parts = []
    for preset in presets:
        matched = all(abs(baseline_inputs[k] - v) <= 1e-9 for k, v in preset["values"].items())
        cls = "preset-btn active" if matched else "preset-btn"
        pressed = "true" if matched else "false"
        parts.append(
            f'<button type="button" class="{cls}" data-preset="{html.escape(preset["id"], quote=True)}" '
            f'aria-pressed="{pressed}">{html.escape(preset["label"])}</button>'
        )
    return "\n      ".join(parts)


def render_inputs(inputs: list[dict[str, Any]], lang: str, t: dict[str, str]) -> str:
    parts = []
    for inp in inputs:
        iid = html.escape(inp["id"], quote=True)
        lbl = html.escape(inp["label"])
        unit = html.escape(inp["unit"])
        dec = inp["decimals"]
        lo_str = html.escape(fmt_with_unit(inp["min"], lang, dec, inp["unit"]))
        hi_str = html.escape(fmt_with_unit(inp["max"], lang, dec, inp["unit"]))
        base_str = html.escape(fmt_with_unit(inp["default"], lang, dec, inp["unit"]))
        slider_aria = html.escape(f"{inp['label']} ({t['slider_suffix']})", quote=True)
        num_aria = html.escape(f"{inp['label']} ({t['number_suffix']})", quote=True)
        val_attr = _fmt_attr(inp["default"])
        min_attr = _fmt_attr(inp["min"])
        max_attr = _fmt_attr(inp["max"])
        step_attr = _fmt_attr(inp["step"])
        unit_span = f'<span class="unit">{unit}</span>' if unit else ""
        parts.append(
            f'<div class="input-row" data-row="{iid}">'
            f'<div class="input-head"><label for="num-{iid}">{lbl}</label>'
            f'<code class="var-id">{iid}</code></div>'
            f'<div class="input-controls">'
            f'<input type="range" id="rng-{iid}" data-input="{iid}" min="{min_attr}" max="{max_attr}" '
            f'step="{step_attr}" value="{val_attr}" aria-label="{slider_aria}">'
            f'<span class="num-wrap">'
            f'<input type="number" id="num-{iid}" data-input="{iid}" min="{min_attr}" max="{max_attr}" '
            f'step="{step_attr}" value="{val_attr}" aria-label="{num_aria}">'
            f'{unit_span}</span></div>'
            f'<div class="bounds"><span>{lo_str}</span>'
            f'<span>{html.escape(t["baseline_short"])}: {base_str}</span>'
            f'<span>{hi_str}</span></div></div>'
        )
    return "\n        ".join(parts)


def render_outputs(
    outputs: list[dict[str, Any]],
    baseline_env: dict[str, float],
    parsed_outputs: dict[str, tuple[list[tuple[str, str, float | None]], dict[str, Any], set[str]]],
    decimals_map: dict[str, int],
    lang: str,
    t: dict[str, str],
) -> str:
    parts = []
    for out in outputs:
        oid = out["id"]
        oid_esc = html.escape(oid, quote=True)
        lbl = html.escape(out["label"])
        val = baseline_env[oid]
        val_txt = fmt_with_unit(val, lang, out["decimals"], out["unit"])
        tokens = parsed_outputs[oid][0]
        calc_txt = format_substituted(tokens, baseline_env, decimals_map, lang, val_txt)
        card_cls = "kpi-card kpi-highlight" if out["highlight"] else "kpi-card"
        val_cls = "kpi-val"
        if val < -1e-9:
            val_cls += " is-neg"
        elif out["highlight"] and val > 1e-9:
            val_cls += " is-pos"
        parts.append(
            f'<li class="{card_cls}" data-output="{oid_esc}">'
            f'<div class="kpi-top">'
            f'<div class="kpi-title"><span class="kpi-label">{lbl}</span>'
            f'<code class="var-id">{oid_esc}</code></div>'
            f'<span class="{val_cls}" data-val="{oid_esc}">{html.escape(val_txt)}</span>'
            f'</div>'
            f'<div class="kpi-formula-row">'
            f'<div class="formula-line"><span class="formula-tag">{html.escape(t["formula_label"])}:</span>'
            f'<code class="formula-expr" data-formula="{oid_esc}">{html.escape(out["formula"])}</code></div>'
            f'<div class="formula-line"><span class="formula-tag">{html.escape(t["calc_label"])}:</span>'
            f'<span class="formula-calc" data-calc="{oid_esc}">{html.escape(calc_txt)}</span></div>'
            f'</div>'
            f'<span class="delta-badge" data-delta="{oid_esc}">{html.escape(t["at_baseline"])}</span>'
            f'</li>'
        )
    return "\n        ".join(parts)


def render_sensitivity(
    model: dict[str, Any],
    lang: str,
    t: dict[str, str],
) -> tuple[str, str]:
    sens = model["sensitivity"]
    driver = next(i for i in model["inputs"] if i["id"] == sens["driver"])
    output_map = {o["id"]: o for o in model["outputs"]}
    driver_head = f"{driver['label']} ({driver['unit']})" if driver["unit"] else driver["label"]
    headers = [f'<th scope="col">{html.escape(driver_head)}</th>']
    col_labels = [driver_head]
    for oid in sens["outputs"]:
        out = output_map[oid]
        lbl = f"{out['label']} ({out['unit']})" if out["unit"] else out["label"]
        col_labels.append(lbl)
        headers.append(f'<th scope="col" class="num">{html.escape(lbl)}</th>')

    rows_html = []
    for step_val, env in model["sens_rows"]:
        is_current = abs(step_val - driver["default"]) <= 1e-9
        tr_cls = ' class="is-current"' if is_current else ""
        step_txt = html.escape(fmt_with_unit(step_val, lang, driver["decimals"], driver["unit"]))
        tag_html = f' <span class="row-tag">({html.escape(t["active_row"])})</span>' if is_current else ""
        cells = [f'<td data-label="{html.escape(col_labels[0], quote=True)}"><span>{step_txt}{tag_html}</span></td>']
        for idx, oid in enumerate(sens["outputs"], 1):
            out = output_map[oid]
            val = env[oid]
            cls = "num"
            if not is_current:
                if val < -1e-9:
                    cls += " is-neg"
                elif out["highlight"] and val > 1e-9:
                    cls += " is-pos"
            val_txt = html.escape(fmt_with_unit(val, lang, out["decimals"], out["unit"]))
            cells.append(f'<td class="{cls}" data-label="{html.escape(col_labels[idx], quote=True)}">{val_txt}</td>')
        rows_html.append(f'<tr{tr_cls} data-step="{_fmt_attr(step_val)}">{"".join(cells)}</tr>')
    return "".join(headers), "\n          ".join(rows_html)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=pathlib.Path, required=True, help="path to JSON scenario model")
    ap.add_argument("--title", required=True, help="title shown in the header and <title>")
    ap.add_argument("--out", type=pathlib.Path, required=True, help="output HTML file path")
    ap.add_argument("--source", default="", help="source description for provenance and footer")
    ap.add_argument("--requested-by", default="", help="requester role (never a personal name)")
    ap.add_argument("--feedback-to", default="", metavar="ADDRESS_OR_ISSUE_URL", help=feedback_link.FLAG_HELP)
    ap.add_argument("--theme", default="", metavar="BRAND_JSON",
                    help="optional path to brand.json applied via tools/theme.py")
    i18n.add_lang_argument(ap)
    tun_brand.add_arguments(ap)
    args = ap.parse_args(argv)

    lang = args.lang
    t = i18n.load(STRINGS, lang)
    model = load_model(args.data)

    source = args.source.strip() or args.data.name
    requested_by = args.requested_by.strip() or NOT_STATED
    built = build_stamp.naive()
    extracted = build_stamp.from_mtime(args.data, "%Y-%m-%d %H:%M", aware=False)
    feedback = tun_page.make_feedback(args, title=args.title, built=built, source=source)

    inputs = model["inputs"]
    outputs = model["outputs"]
    baseline_inputs = {inp["id"]: inp["default"] for inp in inputs}
    decimals_map = {inp["id"]: inp["decimals"] for inp in inputs}
    decimals_map.update({out["id"]: out["decimals"] for out in outputs})

    driver = next(i for i in inputs if i["id"] == model["sensitivity"]["driver"])
    subtitle = model["description"] or i18n.fill(t["sub_default"], inputs=len(inputs), outputs=len(outputs))
    sens_desc = i18n.fill(t["sens_desc"], driver=driver["label"], driverid=driver["id"])
    sens_caption = i18n.fill(t["sens_caption"], driver=driver["label"])
    source_line = i18n.fill(t["source_line"], name=source, inputs=len(inputs), outputs=len(outputs))
    sens_headers, sens_rows = render_sensitivity(model, lang, t)

    payload_outputs = [
        {
            **out,
            "ast": serialize_ast(model["parsed_outputs"][out["id"]][1]),
            "tokens": serialize_tokens(model["parsed_outputs"][out["id"]][0]),
        }
        for out in outputs
    ]
    payload = {
        "lang": lang,
        "inputs": inputs,
        "outputs": payload_outputs,
        "eval_order": model["eval_order"],
        "presets": model["presets"],
        "sensitivity": model["sensitivity"],
        "strings": {
            "at_baseline": t["at_baseline"],
            "vs_baseline": t["vs_baseline"],
            "active_row": t["active_row"],
            "calc_error": t["calc_error"],
        },
    }

    template, token_css = tun_page.prepare_template(TEMPLATE, args, t)
    page = tun_core.fill_template(template, {
        "TOKEN_CSS": token_css,
        "TITLE": html.escape(args.title),
        "TITLE_COMMENT": esc_comment(args.title),
        "SUBTITLE": html.escape(subtitle),
        "SOURCE_COMMENT": esc_comment(source),
        "EXTRACT_TIMESTAMP": html.escape(extracted),
        "BUILD_TIMESTAMP": html.escape(built),
        "REQUESTED_BY_COMMENT": esc_comment(requested_by),
        "MODEL_SUMMARY": f"{len(inputs)} inputs, {len(outputs)} outputs, {len(model['presets'])} presets",
        "PRESET_BUTTONS": render_presets(model["presets"], baseline_inputs),
        "INPUT_CONTROLS": render_inputs(inputs, lang, t),
        "OUTPUT_CARDS": render_outputs(
            outputs, model["baseline_env"], model["parsed_outputs"], decimals_map, lang, t
        ),
        "SENSITIVITY_DESC": html.escape(sens_desc),
        "SENSITIVITY_CAPTION": html.escape(sens_caption),
        "SENSITIVITY_HEADERS": sens_headers,
        "SENSITIVITY_ROWS": sens_rows,
        "SOURCE_LINE": html.escape(source_line),
        "FEEDBACK_BLOCK": feedback,
        "MODEL_JSON": as_script_json(payload),
    }, check_leftover=True)

    if args.theme:
        try:
            import theme  # noqa: E402
        except ImportError as exc:
            die(f"--theme requires tools/theme.py: {exc}")
        try:
            page = theme.apply_theme_to_html(page, theme.load_theme(args.theme))
        except ValueError as exc:
            die(f"--theme: {exc}")

    size_mb = tun_page.write_page(args.out, page)
    print(f"inputs/outputs: {len(inputs)} inputs, {len(outputs)} outputs, {len(model['presets'])} presets")
    print(f"wrote         : {args.out} ({size_mb * 1024:.1f} KB)")
    print(f"  next: python3 {ROOT / 'tools' / 'verify_a11y.py'} {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
