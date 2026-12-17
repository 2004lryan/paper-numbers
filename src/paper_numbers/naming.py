"""Turn a number's name into a LaTeX macro name.

LaTeX control words consist of letters only, so ``rmsep_pls`` cannot be a macro as it is.
The mapping is:

1. The name may contain ASCII letters, digits, and the separators ``_``, ``-``, ``.`` and space.
2. It is split into words at separators and at every boundary between letters and digits.
   Each digit is its own word.
3. Digits are spelled out one by one: ``0`` -> ``Zero``, ``1`` -> ``One``, ... ``9`` -> ``Nine``,
   so ``fold10`` -> ``foldOneZero``.
4. A word written in a single case (``RMSEP``, ``pls``) is lowercased; a word in mixed case
   (``rmsepPls``) keeps its inner capitals.
5. The first word starts with a lowercase letter, every later word with an uppercase letter.

Examples: ``rmsep_pls`` -> ``rmsepPls``, ``RMSEP-PLS`` -> ``rmsepPls``, ``r2_test`` -> ``rTwoTest``.

Different names can map to the same macro (``rmse_pls`` and ``RMSE.PLS``); recording both is an
error. ``\\newcommand`` refuses names that start with ``end`` and names that are already defined,
so those are rejected here too, using ``data/latex_names.txt``. That list was built by
``tools/build_latex_names.py``: names collected from the files loaded by ``\\documentclass{article}``
with amsmath, amssymb, graphicx, booktabs, xcolor and hyperref, from the format sources and from the
engine primitives named in expl3, kept if pdflatex reported them defined. It may miss names, and
commands of other packages are not in it.
"""

from __future__ import annotations

import re
from functools import lru_cache
from importlib import resources

DIGIT_WORDS = ("Zero", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine")

_ALLOWED = re.compile(r"[A-Za-z0-9_\-. ]+")
_SEPARATORS = re.compile(r"[_\-. ]+")
_PIECE = re.compile(r"[A-Za-z]+|[0-9]")
_MACRO = re.compile(r"[A-Za-z]+")


@lru_cache(maxsize=1)
def latex_names() -> frozenset:
    """Control sequences already defined in a typical LaTeX document (see the module docstring)."""
    text = resources.files("paper_numbers").joinpath("data/latex_names.txt").read_text(encoding="utf-8")
    return frozenset(line.strip() for line in text.splitlines() if line.strip() and not line.startswith("#"))


def macro_name(name: str) -> str:
    """Return the macro name (without backslash) for ``name``; raise ValueError if impossible."""
    if not isinstance(name, str) or not _ALLOWED.fullmatch(name):
        raise ValueError(
            f"cannot make a LaTeX macro from the name {name!r}: use ASCII letters, digits, "
            "'_', '-', '.' or spaces, or pass macro= explicitly"
        )
    words = []
    for chunk in _SEPARATORS.split(name):
        for piece in _PIECE.findall(chunk):
            words.append(DIGIT_WORDS[int(piece)] if piece.isdigit() else piece)
    if not words:
        raise ValueError(f"cannot make a LaTeX macro from the name {name!r}: it has no letters or digits")
    out = []
    for i, word in enumerate(words):
        if word.isupper() or word.islower():
            word = word.lower()
        first = word[0].lower() if i == 0 else word[0].upper()
        out.append(first + word[1:])
    return check_macro("".join(out), name)


def check_macro(macro: str, name: str = "") -> str:
    """Validate an explicit macro name (a leading backslash is allowed) and return it without it."""
    if not isinstance(macro, str):
        raise ValueError(f"macro name must be a string, got {macro!r}")
    bare = macro[1:] if macro.startswith("\\") else macro
    if not _MACRO.fullmatch(bare):
        raise ValueError(
            f"invalid LaTeX macro name {macro!r}: it may contain letters A-Z and a-z only "
            "(no digits, underscores or other characters)"
        )
    if bare.startswith("end"):
        what = f" for {name!r}" if name else ""
        raise ValueError(
            f"macro name \\{bare}{what} starts with 'end', which \\newcommand does not allow; "
            "pass a different macro= name"
        )
    if bare in latex_names():
        what = f"{name!r} maps to" if name else "macro name"
        raise ValueError(
            f"{what} \\{bare}, which LaTeX already defines (with article, amsmath, amssymb, graphicx, "
            "booktabs, xcolor and hyperref), so \\newcommand would fail; pass a different macro= name"
        )
    return bare
