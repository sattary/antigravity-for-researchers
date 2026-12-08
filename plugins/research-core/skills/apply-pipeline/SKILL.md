---
name: apply-pipeline
description: Reconcile code against a Pipeline/ doc or pipeline-auditor report with risk classification, live-editor awareness, protected-path safety, and control re-runs. Use only when the user explicitly wants code updated from a pipeline doc or audit.
---

# apply-pipeline: turn a pipeline or audit into code edits

Closes the loop with `write-pipeline`, `check-pipeline`, and `pipeline-auditor`.

## Source-of-truth rule (read first)

In research projects, **code and committed data are usually ground truth**, and the pipeline
is a map of intent. Only edit code when:
1. The user explicitly asks for the code change ("apply this optimization", "make the code do X"), or
2. The pipeline and the authoritative notes (`workbook.tex` / paper) together show a genuine bug
   and the user confirms fixing it.

Otherwise stop and recommend `check-pipeline` instead.

## Method

1. **Read inputs:** the `Pipeline/*.md` doc, cited `workbook.tex` labels, and any audit report.
   Dump notebooks via `write-pipeline`'s `dump_code.py` if needed.
2. **Pin the exact change:** state target cells/functions, cited authority, and whether output
   should remain identical or change to fix a bug.
3. **Classify risk and gate:**
   - **LOW** (apply, then validate): comments, dead code, pure refactor or identical-output optimization.
   - **HIGH** (preview diff and get explicit user approval first): core math, conventions/truncations,
     or shared definitions. Never overwrite `.agents/protected-paths.txt` artifacts or cached truth tables.
4. **Apply with the right tool:**
   - If open in a live-kernel editor via MCP (e.g. Wolfbook MCP), use that MCP's edit tools rather than
     raw `write_file`/`edit_file`. Otherwise use `edit_file` or `write_file`.
   - Keep mirrored pairs (e.g. `.wb` and `.nb`) in sync.
5. **Validate (`run_command`):**
   - Re-run edited functions/cells and read any error banner.
   - Re-run a known-good control case; revert immediately if it breaks.
   - For identical-output optimizations, verify exact equality (`old - new == 0`) on test cases.
6. **Reconcile doc and report:** update the `Pipeline/*.md` doc if line/cell numbers or symbols
   changed, and report changes, validation checks, and anything deferred.

## Forbidden without explicit user instruction

- Regenerating or overwriting committed results or cached numeric tables.
- Redefining mathematical conventions on existing cached outputs.
- Editing `workbook.tex` or committing/pushing automatically.
