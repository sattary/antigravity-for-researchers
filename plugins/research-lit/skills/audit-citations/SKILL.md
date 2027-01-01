---
name: audit-citations
description: Audit an entire LaTeX/BibTeX manuscript offline with check_bib.py, verify metadata and retractions deterministically with verify_refs.py, then audit claim grounding via audit_citations.py.
---

# audit-citations: deterministic metadata checks and claim grounding

Check every citation key against BibTeX, verify reference metadata and retractions
deterministically, then assess attributed claims before relying on cited literature.

## Step 1: Mechanical BibTeX pre-filter

Locate `<lit-root>` (the `research-lit/` folder under the plugins path in
`.agents/plugins.json`) and run:

```bash
python3 <lit-root>/scripts/check_bib.py . --json
```

Fix all `FAIL` findings before proceeding (`MISSING_BIB_FILE`, `PARSE_ERROR`,
`DUPLICATE_KEY`, `DUPLICATE_DOI`, `DUPLICATE_ARXIV`, `MISSING_KEY`,
`NO_TEX_FOUND`) and review `WARN` findings (`MALFORMED_DOI`,
`INCOMPLETE_ENTRY`, `UNUSED_KEY`). Add `--strict-warnings` to make those
warnings fail, `--bib` to augment discovery with explicit `.bib` files,
`--bib-only` to check only explicit files, and `--allow-empty` to permit a
workspace without `.tex` files.

## Step 2: Deterministic reference verification

Verify every BibTeX entry without an LLM:

```bash
python3 <lit-root>/scripts/verify_refs.py --bib refs.bib --json --strict
```

Deterministic statuses are `VERIFIED`, `YEAR_OFF_BY_ONE`, `FIELD_MISMATCH`,
`RETRACTED`, `SINGLE_SOURCE`, `NOT_FOUND`, and `NETWORK_ERROR`. Only
`VERIFIED` and `YEAR_OFF_BY_ONE` pass `--strict`. Use `--offline` to read the
cache only, `--no-cache` to bypass it, and `--cache-dir <path>` or
`PLUGIN_DATA` to locate the URL-keyed JSON cache.

## Step 3: Parallel claim-grounding audit

Invoke [audit_citations.py](../../workflows/audit_citations.py) via
`run_workflow`:

```python
run_workflow(
    ScriptPath="<lit-root>/workflows/audit_citations.py",
    Args={
        "project_dir": ".",
        "report_path": "audits/YYYY-MM-DD-citations.md",
        "offline": True,
    },
    Description="Deterministic reference verification and attributed-claim audit",
)
```

The workflow runs `check_bib.py` and `verify_refs.py` before any LLM worker.
Deterministic evidence is authoritative for existence, metadata agreement,
consensus, and retraction status. Workers only assess claim entailment for each
cited or `\nocite` key and return `key`, `claim_support`
(`SUPPORTED`, `PARTIALLY_SUPPORTED`, `UNSUPPORTED`, `UNCERTAIN`, `UNVERIFIED`),
`evidence_source` (non-empty), `discrepancies`, and `notes`. Legacy
`metadata_status` and `verified_source` fields from LLM verdicts are rejected.
The result `ok` is false on omitted keys, invalid verdicts, `RETRACTED` or
`FIELD_MISMATCH` references, non-OK deterministic statuses, `UNSUPPORTED`, and
`UNVERIFIED` claims.

## Rules

- Never overwrite `.tex`, `.bib`, or `AGENTS.md`; reports must be new files
  under `<workspace>/audits/`.
- Never guess DOIs, authors, years, or theorems when verification fails.
- Present `UNSUPPORTED` and `UNVERIFIED` claims explicitly with their evidence
  gaps.
