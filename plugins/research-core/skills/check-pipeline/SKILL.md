---
name: check-pipeline
description: Check that a code and its Pipeline/ markdown doc stay synchronized (symbols, cell numbers, data files, and copied-layer coupling). Run after editing documented code or before relying on a pipeline doc.
---

# check-pipeline: verify a code matches its pipeline doc

Compares `Pipeline/*.md` against current source code and reports drift so the map stays
trustworthy. Remember: **the code is ground truth; the doc follows it.**

## When to use

- After editing a documented code (also prompted by the `pipeline-guard` hook).
- Before relying on a pipeline doc you did not just write.
- Across all `Pipeline/*.md` files when invoked with no argument.

## Method

1. **Pair each pipeline doc with its code** from the doc's `Code:` header line.
2. **Dump notebooks to readable text** if needed using `write-pipeline`'s `dump_code.py`:
   ```bash
   python3 <write-pipeline-dir>/dump_code.py "$SCRATCH" "path/to/<file>"
   ```
3. **Verify checkable claims against the source:**
   - **Symbols**: confirm every name in "Key symbols" and code spans still exists in source.
   - **Cell numbers / lines**: confirm cell indices in `.outline.txt` (allow +/-2; flag larger shifts).
   - **Data files**: confirm every listed input/output is still read/written and exists on disk.
   - **Upstream/downstream links**: spot-check producer/consumer symbols.
   - **Copied-layer coupling**: diff any section marked as copied verbatim against its source.
4. **Optional read-only bug/optimization audit:**
   Spawn an isolated read-only subagent (`define_subagent` with `EnableWriteTools: false` and
   `Model: "pro"`, or `research`) using the rubric in
   [references/pipeline-auditor.md](./references/pipeline-auditor.md).
5. **Report (`BROKEN` before `STALE`):**
   ```text
   Pipeline/<doc>.md  vs  <code>
     OK: 24/27 symbols present, cell numbers within +/-1, all data files load.
     DRIFT:
       - [BROKEN] symbol `oldName` (cell 42) NOT FOUND
       - [STALE] cell numbers off by +3 from cell 130 onward
   ```
6. **Offer to fix the doc** via `edit_file` (or hand off to `write-pipeline` for a full rewrite).
   Never modify the code unless the code change itself removed a documented guardrail.
