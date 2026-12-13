---
name: audit-citations
description: Check LaTeX and BibTeX consistency offline with check_bib.py, then run audit_citations.py via run_workflow to verify metadata and attributed claims across Antigravity's scientific-literature skills or web search. Run before submitting a paper, brief, or workbook chapter.
---

# audit-citations: offline BibTeX checks and claim grounding

Check every `\cite` key against `.bib`, then verify metadata and attributed claims against external scholarly records before relying on cited literature.

## Step 1: Mechanical BibTeX pre-filter

Locate `<lit-root>` (the `research-lit/` folder under the plugins path in `.agents/plugins.json`) and run:

```bash
python3 <lit-root>/scripts/check_bib.py . --json
```

Fix all `FAIL` findings before proceeding (`MISSING_BIB_FILE`, `DUPLICATE_KEY`, `MISSING_KEY`) and review `WARN` findings (`MALFORMED_DOI`, `INCOMPLETE_ENTRY`, `UNUSED_KEY`).

## Step 2: Parallel metadata and claim-grounding audit

Invoke [audit_citations.py](../../workflows/audit_citations.py) via `run_workflow`:

```python
run_workflow(
    ScriptPath="<lit-root>/workflows/audit_citations.py",
    Args={
        "project_dir": ".",
        "report_path": "audits/YYYY-MM-DD-citations.md",
    },
    Description="Parallel BibTeX and attributed-claim audit",
)
```

Each parallel worker inspects one cited key with its surrounding LaTeX claim contexts and BibTeX entry, verifying existence via Antigravity's `scientific-literature` skills (`citation-checker`, `literature-search-openalex`, `literature-search-arxiv`) when available or `search_web` across at least two scholarly databases.

## Rules

- Never overwrite the source `.tex`, `.bib`, or `AGENTS.md` file with `report_path`.
- Mark unconfirmed references `UNVERIFIED` rather than guessing DOIs or publication years.
- Present `UNSUPPORTED` or `CONTRADICTED` attributed claims explicitly with quoted evidence gaps.
