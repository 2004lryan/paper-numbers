"""Read LaTeX source: blank out what is not prose, find numbers and macro uses.

Everything works on a "masked" copy of the file that has the same length and the same line
breaks as the original, with the parts that should not be searched replaced by spaces. Positions
found in the masked text therefore map straight back to lines in the file.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Iterable, Iterator, Optional

# Environments whose body is not LaTeX prose (masked before comments are looked at).
VERBATIM_ENVS = (
    "verbatim", "verbatim*", "Verbatim", "Verbatim*", "BVerbatim", "LVerbatim",
    "lstlisting", "minted", "comment", "filecontents", "filecontents*",
)
# Environments whose whole body is masked: drawing coordinates and reference lists.
SKIP_ENVS = (
    "tikzpicture", "pgfpicture", "picture", "axis", "semilogxaxis", "semilogyaxis", "loglogaxis",
    "groupplot", "thebibliography",
)
# Commands whose first N mandatory arguments (and any optional [...] arguments) are masked.
MASK_ARGS = {
    # definitions, lengths, counters
    "newcommand": 2, "renewcommand": 2, "providecommand": 2, "DeclareRobustCommand": 2,
    "NewDocumentCommand": 3, "RenewDocumentCommand": 3, "ProvideDocumentCommand": 3,
    "DeclareMathOperator": 2, "newenvironment": 3, "renewenvironment": 3, "newtheorem": 2,
    "newcolumntype": 2, "newlength": 1, "setlength": 2, "addtolength": 2, "settowidth": 2,
    "settoheight": 2, "newcounter": 1, "setcounter": 2, "addtocounter": 2, "stepcounter": 1,
    "numberwithin": 2,
    # labels, references, citations, equation tags
    "label": 1, "ref": 1, "eqref": 1, "pageref": 1, "cref": 1, "Cref": 1, "crefrange": 2,
    "Crefrange": 2, "autoref": 1, "nameref": 1, "vref": 1, "tag": 1,
    "cite": 1, "citep": 1, "citet": 1, "Citep": 1, "Citet": 1, "citealp": 1, "citealt": 1,
    "citeauthor": 1, "citeyear": 1, "citeyearpar": 1, "parencite": 1, "Parencite": 1,
    "textcite": 1, "Textcite": 1, "autocite": 1, "Autocite": 1, "footcite": 1, "fullcite": 1,
    "supercite": 1, "smartcite": 1, "nocite": 1,
    # files, packages, links, settings
    "documentclass": 1, "usepackage": 1, "RequirePackage": 1, "input": 1, "include": 1,
    "includeonly": 1, "subfile": 1, "import": 2, "subimport": 2, "includegraphics": 1,
    "graphicspath": 1, "bibliography": 1, "bibliographystyle": 1, "addbibresource": 1,
    "lstinputlisting": 1, "inputminted": 2, "url": 1, "path": 1, "href": 1, "doi": 1,
    "hypersetup": 1, "pdfinfo": 1, "PassOptionsToPackage": 2, "geometry": 1, "captionsetup": 1, "setlist": 1, "sisetup": 1,
    "pgfplotsset": 1, "tikzset": 1, "usetikzlibrary": 1, "usepgfplotslibrary": 1,
    "pagestyle": 1, "thispagestyle": 1, "pagenumbering": 1,
    # spacing, boxes, fonts, colours
    "vspace": 1, "hspace": 1, "addvspace": 1, "enlargethispage": 1, "linespread": 1,
    "setstretch": 1, "fontsize": 2, "rule": 2, "scalebox": 1, "resizebox": 2, "rotatebox": 1,
    "raisebox": 1, "parbox": 1, "makebox": 0, "framebox": 0, "adjustbox": 1,
    "color": 1, "textcolor": 1, "colorbox": 1, "fcolorbox": 2, "pagecolor": 1, "definecolor": 3,
    "cellcolor": 1, "rowcolor": 1, "columncolor": 1, "arrayrulecolor": 1,
    # tables
    "multicolumn": 2, "multirow": 2, "cline": 1, "cmidrule": 1, "hhline": 1, "specialrule": 3,
    # front matter
    "author": 1, "affil": 1, "affiliation": 1, "address": 1, "institute": 1, "email": 1,
    "thanks": 1, "date": 1, "orcid": 1, "orcidlink": 1,
    # list labels: \item[(12)]
    "item": 0, "bibitem": 1,
}
PAREN_ARGS = {"cmidrule"}
# \begin{env}: extra mandatory arguments that are layout, not prose (column specs, widths).
BEGIN_ARGS = {
    "tabular": 1, "tabular*": 2, "tabularx": 2, "tabulary": 2, "xltabular": 2, "array": 1,
    "longtable": 1, "NiceTabular": 1, "tblr": 1, "tabu": 1, "minipage": 1, "wrapfigure": 2,
    "wraptable": 2, "multicols": 1, "multicols*": 1, "subfigure": 1, "subtable": 1, "adjustbox": 1,
}
DEFINERS = ("newcommand", "renewcommand", "providecommand", "DeclareRobustCommand", "def")

# Words after which a number is a cross-reference, not a result ("Section 3.2", "Eq. (4)").
REF_WORDS = (
    "section", "sections", "sec", "secs", "sect", "chapter", "chapters", "chap", "ch", "part",
    "table", "tables", "tab", "figure", "figures", "fig", "figs", "equation", "equations",
    "eq", "eqs", "eqn", "eqns", "appendix", "appendices", "app", "theorem", "thm", "lemma",
    "lem", "corollary", "cor", "proposition", "prop", "definition", "def", "remark", "example",
    "assumption", "claim", "conjecture", "condition", "hypothesis", "algorithm", "alg",
    "listing", "line", "lines", "step", "steps", "stage", "phase", "round", "page", "pages",
    "footnote", "volume", "vol", "ref", "refs", "exercise", "problem", "question", "experiment",
    "exp", "model", "case", "scenario", "version", "ver", "item", "panel", "row", "rows",
    "column", "columns", "col",
)
# The word must not be a command name (\item, \footnote, \section), but may follow a \\ line break.
_REF_BEFORE = re.compile(
    r"(?:(?<![A-Za-z\\])|(?<=(?<!\\)\\\\))(?:(?:%s)\.?|p\.|pp\.|no\.|§|\\S)$" % "|".join(REF_WORDS),
    re.IGNORECASE,
)
_TRAILING_GLUE = re.compile(r"(?:\s|~|\(|\{|\\[ ,;:]|\\nobreakspace)+$")

NUMBER = re.compile(
    r"(?:(?<![\w.\-\u2212])(?P<sign>[-+\u2212]))?(?<![\w.])"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
)
_LENGTH_AFTER = re.compile(
    r"\s*\\(?:[A-Za-z]*(?:width|height|depth|skip|sep|size|indent|unit)|fill|stretch)(?![A-Za-z])"
)
_PERCENT_AFTER = re.compile(
    r"(?:\s|~|\\[ ,;:]|\\nobreakspace)*(?:\\%|\\percent(?![A-Za-z]))"
    r"|(?P<unit>\s*\}\s*\{\s*\\percent\s*\})"
)
_UNIT_COMMAND_BEFORE = re.compile(r"\\(?:SI|qty)\s*(?:\[[^\]]*\])?\s*\{\s*$")
_CITE_LIKE = re.compile(r"[A-Za-z]*[Cc]ite[A-Za-z]*")
_CMD = re.compile(r"\\([A-Za-z]+)(\*?)")
_IGNORE = re.compile(r"(?<!\\)%.*paper-numbers:\s*ignore")


def mask(chars: list, start: int, end: int) -> None:
    for i in range(start, min(end, len(chars))):
        if chars[i] != "\n":
            chars[i] = " "


def mask_comments(text: str) -> str:
    """Blank out comments, verbatim environments and ``\\verb`` / ``\\lstinline`` arguments."""
    chars = list(text)
    i, n = 0, len(text)
    verb_begin = re.compile(r"\\begin\{(%s)\}" % "|".join(re.escape(e) for e in VERBATIM_ENVS))
    while i < n:
        c = text[i]
        if c == "\\":
            m = verb_begin.match(text, i)
            if m:
                end = text.find("\\end{%s}" % m.group(1), m.end())
                end = n if end < 0 else end + len("\\end{%s}" % m.group(1))
                mask(chars, i, end)
                i = end
                continue
            m = re.compile(r"\\(verb\*?|lstinline)(?![A-Za-z])").match(text, i)
            if m and m.end() < n:
                j = m.end()
                if text[j] == "[":  # \lstinline[style]{...}
                    close = text.find("]", j)
                    j = close + 1 if close >= 0 else j
                if j < n:
                    delim = "}" if text[j] == "{" else text[j]
                    close = text.find(delim, j + 1)
                    nl = text.find("\n", j + 1)
                    if close < 0 or (0 <= nl < close):
                        close = nl if nl >= 0 else n - 1
                    mask(chars, i, close + 1)
                    i = close + 1
                    continue
            i += 2
            continue
        if c == "%":
            end = text.find("\n", i)
            end = n if end < 0 else end
            mask(chars, i, end)
            i = end
            continue
        i += 1
    return "".join(chars)


def _match_group(s: str, i: int, open_: str, close: str) -> int:
    """Index just past the group that opens at s[i]; brace-aware for [...] and (...)."""
    depth = 0
    brace = 0
    j = i
    n = len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if open_ == "{":
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return j + 1
        else:
            if c == "{":
                brace += 1
            elif c == "}":
                brace -= 1
            elif brace == 0 and c == open_:
                depth += 1
            elif brace == 0 and c == close:
                depth -= 1
                if depth == 0:
                    return j + 1
        j += 1
    return n


def _mask_args(s: str, chars: list, j: int, mandatory: int, parens: bool) -> int:
    """Mask optional and the next ``mandatory`` brace arguments starting at s[j]; return the end."""
    n = len(s)
    while True:
        k = j
        while k < n and s[k] in " \t\n":
            k += 1
        if k < n and s[k] == "[":
            end = _match_group(s, k, "[", "]")
        elif k < n and parens and s[k] == "(":
            end = _match_group(s, k, "(", ")")
        elif k < n and s[k] == "{" and mandatory > 0:
            end = _match_group(s, k, "{", "}")
            mandatory -= 1
        else:
            return j
        mask(chars, k, end)
        j = end


def mask_tex(text: str) -> str:
    """Masked copy of ``text`` in which only prose, captions, tables and math remain."""
    s = mask_comments(text)
    chars = list(s)
    env_re = re.compile(r"\\begin\{(%s)\}" % "|".join(re.escape(e) for e in SKIP_ENVS))
    for m in env_re.finditer(s):
        end = s.find("\\end{%s}" % m.group(1), m.end())
        mask(chars, m.start(), len(s) if end < 0 else end)
    s = "".join(chars)
    skip_until = 0
    for m in _CMD.finditer(s):
        if m.start() < skip_until:
            continue
        name = m.group(1)
        if name == "def":  # \def\name#1#2{body}
            brace = s.find("{", m.end())
            if brace >= 0:
                end = _match_group(s, brace, "{", "}")
                mask(chars, m.end(), end)
                skip_until = end
            continue
        if name == "begin":
            k = m.end()
            if k < len(s) and s[k] == "{":
                end = _match_group(s, k, "{", "}")
                env = s[k + 1 : end - 1].strip()
                mask(chars, k, end)
                skip_until = _mask_args(s, chars, end, BEGIN_ARGS.get(env, 0), False)
            continue
        if name == "end":
            skip_until = _mask_args(s, chars, m.end(), 1, False)
            continue
        if name in MASK_ARGS:
            skip_until = _mask_args(s, chars, m.end(), MASK_ARGS[name], name in PAREN_ARGS)
        elif _CITE_LIKE.fullmatch(name):  # other citation commands: \citeposs, \footfullcite
            skip_until = _mask_args(s, chars, m.end(), 1, False)
    return "".join(chars)


class LineIndex:
    def __init__(self, text: str) -> None:
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]

    def line(self, pos: int) -> int:
        return bisect.bisect_right(self.starts, pos)

    def col(self, pos: int) -> int:
        return pos - self.starts[self.line(pos) - 1] + 1


@dataclass
class Token:
    """A number as typed in the source."""

    pos: int
    text: str  # including the sign, as typed
    value: Decimal
    decimals: int
    digits: int  # significant digits
    percent: bool
    percent_end: int  # end of the typed text including a following \% or {\percent} (when percent)
    typed_start: int  # start of the typed text: pos, or the \SI / \qty command around a percentage


def _significant(num: str) -> int:
    digits = re.sub(r"[^0-9]", "", num).lstrip("0")
    return len(digits)


def find_numbers(masked: str) -> Iterator[Token]:
    """Numbers in masked LaTeX that look like hand-typed values (see README for the rules)."""
    for m in NUMBER.finditer(masked):
        num = m.group("num")
        start, end = m.start(), m.end()
        after = masked[end : end + 40]
        if after[:1].isalpha():  # 2pt, 0.5em, 3D, 2nd
            continue
        if re.match(r"-[A-Za-z]|\s*\^", after):  # 10-fold, 3-layer; the base of 10^{-3}
            continue
        if re.match(r"\.\d", after):  # 3.2.1 (section or version numbers)
            continue
        if _LENGTH_AFTER.match(after):  # 0.5\textwidth
            continue
        before = masked[max(0, start - 60) : start]
        if re.search(r"[A-Za-z]-$", before):  # ResNet-50, COVID-19
            continue
        stripped = before.rstrip(" {")
        if stripped.endswith(("^", "_")):  # exponents, subscripts
            continue
        word_end = start - len(before) + len(_TRAILING_GLUE.sub("", before))
        if _REF_BEFORE.search(masked, start - len(before), word_end):
            continue
        plain = num.replace(",", "")
        if m.group("sign") is None and "." not in plain and len(plain) == 4 and 1900 <= int(plain) <= 2099:
            continue  # years
        sign = m.group("sign") or ""
        value = Decimal(plain)
        if sign in ("-", "\u2212"):
            value = -value
        decimals = len(plain.split(".")[1]) if "." in plain else 0
        pm = _PERCENT_AFTER.match(after)
        typed_start, typed_end = start, end + (pm.end() if pm else 0)
        if pm and pm.group("unit"):  # \SI{87.7}{\percent}: the whole command is the typed text
            window = masked[max(0, start - 200) : start]
            cm = _UNIT_COMMAND_BEFORE.search(window)
            if cm:
                typed_start = start - len(window) + cm.start()
            else:
                typed_end = end
        yield Token(
            pos=start,
            text=sign + num,
            value=value,
            decimals=decimals,
            digits=_significant(num),
            percent=pm is not None,
            percent_end=typed_end,
            typed_start=typed_start,
        )


def as_decimal(value) -> Decimal:
    return Decimal(value) if isinstance(value, int) else Decimal(repr(float(value)))


def match(token: Token, value: Decimal, min_digits: int = 2) -> Optional[str]:
    """How ``token`` matches ``value``: "exact", "rounded" or None.

    A token matches when it equals the value, or equals the value rounded (half up or half even)
    to the decimals shown. Tokens with fewer than ``min_digits`` significant digits never match;
    an integer token that would match only by rounding needs at least three.
    """
    if token.digits < min_digits:
        return None
    if token.value == value:
        return "exact"
    if token.decimals == 0 and token.digits < 3:
        return None
    with localcontext() as ctx:
        ctx.prec = 80
        q = Decimal(1).scaleb(-token.decimals)
        for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN):
            try:
                if value.quantize(q, rounding=mode) == token.value:
                    return "rounded"
            except InvalidOperation:
                return None
    return None


def ignored_lines(text: str) -> set:
    """Lines that carry a ``% paper-numbers: ignore`` comment."""
    return {i for i, line in enumerate(text.splitlines(), 1) if _IGNORE.search(line)}


def macro_uses(text_no_comments: str, macros: Iterable[str]) -> Iterator[tuple]:
    """(macro, position) for every use of one of ``macros``; definitions are not uses."""
    wanted = set(macros)
    if not wanted:
        return
    definer = re.compile(r"\\(?:%s)\*?\s*\{?\s*$" % "|".join(DEFINERS))
    for m in re.finditer(r"\\([A-Za-z]+)", text_no_comments):
        if m.group(1) in wanted and not definer.search(text_no_comments[max(0, m.start() - 40) : m.start()]):
            yield m.group(1), m.start()


def defined_macros(text_no_comments: str) -> set:
    """Macros defined in this file with \\newcommand and friends or \\def."""
    pat = re.compile(r"\\(?:%s)\*?\s*\{?\s*\\([A-Za-z]+)" % "|".join(DEFINERS))
    return {m.group(1) for m in pat.finditer(text_no_comments)}
