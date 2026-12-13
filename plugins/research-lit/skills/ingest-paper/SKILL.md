---
name: ingest-paper
description: Verify a paper by DOI, arXiv ID, or local PDF, append a deduplicated BibTeX entry, and distill assumptions, key equations, and notation translated to AGENTS.md Conventions without pasting raw prose into workbook.tex.
---

# ingest-paper: verify metadata and record convention-matched notes

Bring external papers into the workspace only after verifying metadata and translating notation into the project's local conventions.

## Steps

1. **Resolve and verify metadata**
   - Use Antigravity's built-in `scientific-literature` skills (`literature-search-arxiv`, `literature-search-openalex`, `literature-search-europepmc`, `paper-finder`) or `verify-citation` (`search_web` across 2+ scholarly sources).
   - For local PDFs, verify title, authors, year, and DOI/arXiv ID against external metadata before creating a BibTeX key; read with `paper-processing` or `read_file`.
2. **Check for duplicates before editing `.bib`**
   - Run `python3 <lit-root>/scripts/check_bib.py . --json` or inspect existing `.bib` keys and DOIs. Never append a duplicate key or duplicate DOI.
3. **Append clean BibTeX entry**
   - Record exact verified fields (`author`, `title`, `year`, journal/eprint, normalized bare DOI `10.xxxx/...` without URL prefix).
4. **Write a concise convention-matched digest**
   - Summarize only concrete technical content (into reading notes or a targeted section):
     - **Domain and assumptions**: hypotheses, approximations, dimension/parameter regimes.
     - **Key equations or results**: exact formulas with status/scope limits.
     - **Notation translation**: explicit mapping between the paper's symbols and `AGENTS.md § Conventions` (flagging every sign or normalization difference).
     - **Explicit scope limits**: what the paper does NOT prove or cover.
5. **Re-run hygiene checks**
   - Run `check_bib.py .` to confirm valid BibTeX syntax and clean DOI formatting.
