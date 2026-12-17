"""Command line: ``paper-numbers check paper/``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional, Sequence

from . import __version__
from .check import CATEGORIES, DEFAULT_FAIL_ON, Result, run_check, short


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="paper-numbers",
        description="Keep the numbers in a LaTeX paper tied to the result files they came from.",
    )
    p.add_argument("--version", action="version", version=f"paper-numbers {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser(
        "check",
        help="report stale numbers, hand-typed copies of recorded numbers, and where each macro is used",
        description="Report numbers whose source file changed, numbers typed by hand that equal a recorded "
        "number, and where each macro is used. Exit 1 when there are findings, 2 on errors.",
    )
    c.add_argument("paths", nargs="+", help=".tex files or directories (searched for .tex files)")
    c.add_argument("--numbers", metavar="PATH", help="numbers.json to use (default: ./numbers.json, "
                   "or the only numbers.json below the given directories)")
    c.add_argument("--format", choices=("text", "json"), default="text", help="output format (default text)")
    c.add_argument(
        "--fail-on",
        default=",".join(DEFAULT_FAIL_ON),
        metavar="LIST",
        help="comma-separated findings that make the exit code 1: "
        + ", ".join(CATEGORIES)
        + ", or 'none' (default: " + ",".join(DEFAULT_FAIL_ON) + ")",
    )
    c.add_argument(
        "--min-digits",
        type=int,
        default=2,
        metavar="N",
        help="ignore typed numbers with fewer significant digits than N (default 2)",
    )
    return p


def _fail_on(value: str, parser: argparse.ArgumentParser) -> tuple:
    items = tuple(x.strip() for x in value.split(",") if x.strip())
    if items == ("none",):
        return ()
    bad = [x for x in items if x not in CATEGORIES]
    if bad or not items:
        parser.error(f"--fail-on: unknown value(s) {', '.join(bad) or value!r}; choose from {', '.join(CATEGORIES)} or none")
    return items


def render_text(r: Result, fail_on: Sequence[str]) -> str:
    out = [f"numbers: {r.numbers_file}; {len(r.files)} .tex file(s) checked"]
    for s in r.stale:
        line = f"STALE      {s['macro']}  {s['source']}: {s['reason']}"
        if s["new_sha256"]:
            line += f" (sha256 {short(s['old_sha256'])} -> {short(s['new_sha256'])})"
        out.append(line)
        if s["new_text"] is not None:
            same = "  (printed text unchanged)" if s["new_text"] == s["old_text"] else ""
            out.append(f"           {s['key']}: {s['old_text']} -> {s['new_text']}"
                       f"  (raw {s['old_value']!r} -> {s['new_value']!r}){same}")
    for h in r.hand_typed:
        out.append(f"HAND-TYPED {h['file']}:{h['line']}:{h['col']}  \"{h['text']}\"  in: {h['context']}")
        for m in h["matches"]:
            out.append(f"           {m['match']}: {m['suggestion']}")
    for u in r.undefined:
        out.append(f"UNDEFINED  {u['where']}  {u['macro']} is used but {u['reason']}")
    for u in r.unused:
        out.append(f"UNUSED     {u['macro']} ({u['name']}) is recorded but not used in the checked files")
    out.append("uses:")
    if not r.uses:
        out.append("  (no numbers recorded)")
    width = max((len(m) for m in r.uses), default=0)
    for macro, places in r.uses.items():
        out.append(f"  {macro.ljust(width)}  " + (", ".join(places) if places else "(not used)"))
    counts = r.counts()
    summary = ", ".join(f"{v} {k}" for k, v in counts.items())
    code = 1 if r.failed(fail_on) else 0
    out.append(f"summary: {summary}; exit {code}")
    return "\n".join(out)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    fail_on = _fail_on(args.fail_on, parser)
    try:
        result = run_check(args.paths, args.numbers, min_digits=args.min_digits)
    except (FileNotFoundError, ValueError, OSError) as e:
        print(f"paper-numbers: error: {e}", file=sys.stderr)
        return 2
    code = 1 if result.failed(fail_on) else 0
    if args.format == "json":
        payload = result.as_dict()
        payload["fail_on"] = list(fail_on)
        payload["exit_code"] = code
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(render_text(result, fail_on))
    return code
