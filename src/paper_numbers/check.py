"""Compare LaTeX sources with ``numbers.json``: stale numbers, hand-typed copies, macro uses."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional, Sequence

from .record import SHORT_HASH, TEX_HEADER, Number, NumberSet, file_sha256, format_value, latex_text, load, read_key
from .scan import (
    LineIndex,
    as_decimal,
    defined_macros,
    find_numbers,
    ignored_lines,
    macro_uses,
    mask_comments,
    mask_tex,
    match,
)

CATEGORIES = ("stale", "hand-typed", "undefined", "unused")
DEFAULT_FAIL_ON = ("stale", "hand-typed", "undefined")
SKIP_DIRS = {"node_modules", "__pycache__"}


@dataclass
class Result:
    numbers_file: str
    files: list = field(default_factory=list)
    stale: list = field(default_factory=list)
    hand_typed: list = field(default_factory=list)
    undefined: list = field(default_factory=list)
    unused: list = field(default_factory=list)
    uses: dict = field(default_factory=dict)

    def counts(self) -> dict:
        return {
            "stale": len(self.stale),
            "hand-typed": len(self.hand_typed),
            "undefined": len(self.undefined),
            "unused": len(self.unused),
        }

    def failed(self, fail_on: Iterable[str] = DEFAULT_FAIL_ON) -> bool:
        counts = self.counts()
        return any(counts[c] for c in fail_on)

    def as_dict(self) -> dict:
        return {
            "numbers_file": self.numbers_file,
            "files": self.files,
            "stale": self.stale,
            "hand_typed": self.hand_typed,
            "undefined": self.undefined,
            "unused": self.unused,
            "uses": self.uses,
            "counts": self.counts(),
        }


def display(path: Path) -> str:
    """Path relative to the current directory when it is below it, with forward slashes."""
    try:
        rel = os.path.relpath(path)
    except ValueError:  # another drive on Windows
        return Path(path).as_posix()
    return Path(path).as_posix() if rel.startswith("..") else Path(rel).as_posix()


def tex_files(paths: Sequence[str]) -> list:
    """Expand directories into the .tex files below them (hidden directories are skipped)."""
    out: list = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            for f in sorted(path.rglob("*.tex")):
                rel = f.relative_to(path).parts[:-1]
                if any(part.startswith(".") or part in SKIP_DIRS for part in rel):
                    continue
                out.append(f)
        elif path.is_file():
            out.append(path)
        else:
            raise FileNotFoundError(f"no such file or directory: {p}")
    seen = set()
    unique = []
    for f in out:
        key = f.resolve()
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return unique


def find_numbers_file(paths: Sequence[str], given: Optional[str]) -> Path:
    if given:
        path = Path(given)
        if not path.is_file():
            raise FileNotFoundError(f"numbers file not found: {given}")
        return path
    if Path("numbers.json").is_file():
        return Path("numbers.json")
    found = []
    for p in paths:
        if Path(p).is_dir():
            found += [
                f
                for f in Path(p).rglob("numbers.json")
                if not any(x.startswith(".") or x in SKIP_DIRS for x in f.relative_to(p).parts[:-1])
            ]
        elif Path(p).parent.joinpath("numbers.json").is_file():
            found.append(Path(p).parent / "numbers.json")
    found = sorted({f.resolve(): f for f in found}.values())
    if len(found) == 1:
        return found[0]
    if not found:
        raise FileNotFoundError("no numbers.json found; pass --numbers PATH")
    raise FileNotFoundError(
        "several numbers.json files found (" + ", ".join(display(f) for f in found) + "); pass --numbers PATH"
    )


def stale_entries(numbers: NumberSet, base: Path) -> list:
    out = []
    for n in numbers:
        if not n.source:
            continue
        path = base / n.source
        entry = {"name": n.name, "macro": "\\" + n.macro, "source": n.source, "key": n.key,
                 "old_sha256": n.sha256, "new_sha256": None, "old_value": n.value, "new_value": None,
                 "old_text": n.text, "new_text": None}
        if not path.is_file():
            out.append({**entry, "reason": "source file is missing"})
            continue
        sha = file_sha256(path)
        if sha == n.sha256:
            continue
        entry["new_sha256"] = sha
        entry["reason"] = "source file changed"
        if n.key:
            try:
                new = read_key(path, n.key)
            except (KeyError, ValueError) as e:
                entry["reason"] = f"source file changed; {e.args[0] if e.args else e}"
            else:
                entry["new_value"] = new
                entry["new_text"] = format_value(new, n.fmt)
        out.append(entry)
    return out


def _hand_typed(path: Path, text: str, numbers: list, min_digits: int) -> list:
    masked = mask_tex(text)
    lines = LineIndex(text)
    skip = ignored_lines(text)
    raw_lines = text.splitlines()
    values = [(n, as_decimal(n.value), [as_decimal(v) for v in n.previous]) for n in numbers]
    out = []
    for tok in find_numbers(masked):
        line = lines.line(tok.pos)
        if line in skip:
            continue
        candidates = []
        for n, val, previous in values:
            kind = _match(tok, val, min_digits)
            if kind:
                candidates.append((n, kind, None))
                continue
            for i, old in enumerate(previous):
                kind = _match(tok, old, min_digits)
                if kind:
                    candidates.append((n, kind, n.previous[i]))
                    break
        if not candidates:
            continue
        typed = text[tok.typed_start : tok.percent_end] if tok.percent else tok.text
        out.append({
            "file": display(path),
            "line": line,
            "col": lines.col(tok.pos),
            "text": typed,
            "context": raw_lines[line - 1].strip() if line - 1 < len(raw_lines) else "",
            "matches": [_suggest(n, kind, typed, old) for n, kind, old in candidates],
        })
    return out


def _match(tok, value, min_digits: int) -> Optional[str]:
    kind = match(tok, value, min_digits)
    if kind is None and tok.percent and match(tok, value * 100, min_digits):
        kind = "percent"
    return kind


def _suggest(n: Number, kind: str, typed: str, previous=None) -> dict:
    prints = latex_text(n.text)
    fmt_percent = bool(n.fmt and "%" in n.fmt)
    if kind == "percent" and not fmt_percent:
        hint = (f"equals \\{n.macro} ({n.value!r}) as a percentage; record it with a percent format "
                f"(for example fmt=\".1%\") and use that macro")
    else:
        hint = f"replace \"{typed}\" with \\{n.macro}{{}} (prints {prints})"
    if previous is not None:
        hint = f"outdated: matches an earlier value of \\{n.macro} ({previous!r}, now {n.value!r}); " + hint
    out = {"name": n.name, "macro": "\\" + n.macro, "match": kind, "prints": prints, "suggestion": hint}
    out["previous_value"] = previous
    return out


def run_check(paths: Sequence[str], numbers_file: Optional[str] = None, min_digits: int = 2) -> Result:
    """Check LaTeX files (or directories of them) against a ``numbers.json``."""
    nfile = find_numbers_file(paths, numbers_file)
    numbers = load(nfile)
    base = nfile.resolve().parent
    result = Result(numbers_file=display(nfile))
    result.stale = stale_entries(numbers, base)

    macros = {n.macro: n for n in numbers}
    retired = {r["macro"]: r for r in numbers.retired}
    uses: dict = {m: [] for m in sorted(macros)}
    retired_uses: dict = {}
    user_defined: set = set()
    number_list = list(numbers)
    for path in tex_files(paths):
        text = path.read_text(encoding="utf-8", errors="replace")
        if text.startswith(TEX_HEADER):
            continue
        result.files.append(display(path))
        no_comments = mask_comments(text)
        lines = LineIndex(text)
        user_defined |= defined_macros(no_comments)
        for macro, pos in macro_uses(no_comments, set(macros) | set(retired)):
            where = f"{display(path)}:{lines.line(pos)}"
            (uses[macro] if macro in macros else retired_uses.setdefault(macro, [])).append(where)
        result.hand_typed += _hand_typed(path, text, number_list, min_digits)

    result.uses = {"\\" + m: places for m, places in uses.items()}
    result.unused = [{"name": macros[m].name, "macro": "\\" + m} for m, places in uses.items() if not places]
    for macro, places in sorted(retired_uses.items()):
        if macro in user_defined:
            continue
        for where in places:
            result.undefined.append({
                "macro": "\\" + macro,
                "name": retired[macro].get("name"),
                "where": where,
                "reason": f"no longer recorded in {result.numbers_file}",
            })
    return result


def short(sha: Optional[str]) -> str:
    return (sha or "")[:SHORT_HASH] or "-"
