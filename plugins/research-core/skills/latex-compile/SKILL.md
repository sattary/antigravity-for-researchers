---
name: latex-compile
description: Compile a LaTeX document and fix every error plus aesthetic issue (overfull/underfull boxes, widows, alignment, fonts) for a clean PDF and log. Uses latexrun when installed (with a fresh pdflatex fallback) so stale logs never hide warnings, and reformats layout rather than rewording content.
---

# latex-compile

Compile a LaTeX document, fix all errors **and** all aesthetic issues so the PDF is clean
and warnings are resolved, without ever altering mathematical or prose content to make things fit.

## When to invoke

After any edit to a `.tex` file, and before committing.

## Input

One or more files, e.g. `brief.tex workbook.tex`. Default: `workbook.tex`.
Work from the project root (where `AGENTS.md` lives).

## 1. Compile cleanly (never trust a stale log)

Prefer `latexrun` when available (handles multi-pass cross-references cleanly without stale logs):

```bash
latexrun --latex-cmd=lualatex <file.tex> > /tmp/tex.txt 2>&1
```

If `latexrun` is unavailable or the project requires `pdflatex`, force a fresh `pdflatex` pass and capture stdout (never trust an old `latexmk` `.log` that skipped compilation):

```bash
pdflatex -interaction=nonstopmode <file.tex> > /tmp/tex.txt 2>&1
```

Run `pdflatex` **twice** when cross-references, TOC, or forward `\ref`s changed.
Always pass `-a` to `grep` (`pdflatex` embeds binary font-path bytes in output).

## 2. Collect ALL issues from the fresh stdout

```bash
grep -anE "^! |LaTeX Error|[Uu]ndefined|Overfull|Underfull|multiply defined|Font (shape|Warning)|File .*not found" /tmp/tex.txt
```

Case matters: `Undefined control sequence` is uppercase, while `Reference 'x' ... undefined` and
`Citation 'x' ... undefined` are lowercase. `[Uu]ndefined` catches both so `??` and `[?]` never ship.

| Category | Marker | Threshold to fix |
|---|---|---|
| Fatal errors | `! `, `LaTeX Error`, `Runaway argument`, `Emergency stop` | Always |
| Undefined refs/cites | `Reference ... undefined`, `Citation ... undefined` | Always |
| Overfull hbox | `Overfull \hbox ... too wide by Xpt` | Fix if X > 5pt |
| Underfull hbox | `Underfull \hbox ... badness N` | Fix if N >= 1000 |
| Over/underfull vbox | `Overfull \vbox`, `Underfull \vbox ... badness N` | vbox: always; underfull vbox: N >= 10000 |
| Font warnings | `Font shape ... not found`, `LaTeX Font Warning` | Fix unless harmless CM typewriter fallback |
| Missing packages | `File ... not found` | Always |
| Multiply-defined labels | `multiply defined` | Always |

## 3. Fix fatal errors first

The `! ...` and `l.<N>` lines locate the fault:
- **Undefined control sequence**: check macro spelling / `\newcommand`.
- **Missing `{`/`}`**: count braces around the line.
- **Missing `$`**: stray math char, or fragile macro in a section title (use `\DeclareRobustCommand` or `\texorpdfstring`).
- **`\begin{X}` without `\end{X}`**: close the environment.
- **`File not found`**: add `\usepackage` or report the missing dependency.

Recompile and repeat until the fatal grep is empty.

## 4. Undefined references and citations

Resolve every `[Uu]ndefined` warning:
- Label/cite exists in the file: re-run to settle references.
- Key mismatch: grep `\cite{...}` against `\bibitem{...}` or `.bib` keys and fix the key.
- Label exists only in another standalone `.tex` file (cross-file `\ref`): replace `\ref{label}` with the literal section or theorem title (`\S\,``Title''`) so `??` never renders.

## 5. Overfull hboxes: triage, then reformat (never reword)

- **> 10pt**: runs off the page; fix.
- **5-10pt**: noticeable; fix if straightforward.
- **< 5pt**: below threshold; `\hfuzz=1pt` / `\emergencystretch=3em` absorbs it.

**Hard rule: never change mathematical content, wording, or table data to make things fit.** Fix overflow only by layout:
- Wide inline `$...$` -> promote to `\[ ... \]` display.
- Long single-line display -> break before `=`, `\le`, `\to` using `align` (`\notag\\` then `&\quad`, keeping `\label` on the numbered line).
- Long boxed equation -> `\boxed{\begin{aligned} ... \end{aligned}}`.
- Wide table -> `\small` / `\footnotesize` / `\resizebox{\textwidth}{!}{...}`.
- Overflowing prose -> `\begin{sloppypar}...\end{sloppypar}` or split long `\texttt` tokens.

## 6. Other aesthetic and hyperref issues

- **Widows/orphans**: `\widowpenalty=10000 \clubpenalty=10000` in preamble, or `\needspace{3\baselineskip}`.
- **Alignment**: equal `&` count in every `align` row; no blank lines or stray trailing `\\`.
- **Fonts**: `\usepackage[T1]{fontenc}`, `\bfseries`/`\itshape` instead of `\bf`/`\it`.
- **hyperref bookmarks**: wrap macros/math in headings with `\texorpdfstring{<TeX>}{<plain text>}`.
- **Unicode under pdflatex**: prefer `lualatex` via `latexrun`, or add `\DeclareUnicodeCharacter` declarations.

## 7. Verify (mandatory broken-ref gate)

Recompile, re-run the issue grep, and confirm this count is `0`:

```bash
grep -acE "Reference .* undefined|Citation .* undefined|There were undefined" /tmp/tex.txt
```

## 8. Report

```text
Compiled <file>: N pages.
Errors fixed: <list or "none">
Aesthetic fixes: <list with layout rule used, or "none">
Remaining warnings: <list or "none -- log is clean">
```
