# Changelog

## 0.1.1 (2026-12-31)

- `paper-numbers check` now finds hand-typed numbers that directly follow a command named like a cross-reference word, such as `\item 0.412`, `\footnote{87.7\% ...}`, `\section{0.412 ...}` and `\exp(0.412)`. They were skipped as if they were references like `Section 3.2`, so a manuscript could pass with such numbers in it.

## 0.1.0 (2026-12-18)

- First release: `record()` and `write()` produce `numbers.tex` (one `\newcommand` per number, with its source file and SHA-256 in a comment) and `numbers.json`, with a documented mapping from names to macro names and collision checks.
- Names whose macro LaTeX already defines (`max`, `big`, `log`, ...) are rejected when recorded or written, using a bundled list of control sequences defined with article, amsmath, amssymb, graphicx, booktabs, xcolor and hyperref; `tools/build_latex_names.py` rebuilds it.
- `paper-numbers check`: numbers whose source file changed (with old and new value when a JSON key was recorded), hand-typed numbers that equal a recorded number or its rounding, where each macro is used, and macros that are recorded but unused or used after they were dropped.
- Text and JSON output, a composite GitHub Action and a pre-commit hook.
