---
name: ingest-paper
description: Verify one paper by DOI, arXiv ID, or PDF, append a deduplicated BibTeX entry, and distill notation and equations into workbook.tex.
---

# ingest-paper: verify metadata and record convention-matched notes

Bring external papers into the workspace only after verifying metadata and
translating notation into the project's local conventions.

## Steps

1. **Resolve and verify metadata**
   - Prefer the deterministic offline-friendly verifier:
     `python3 <lit-root>/scripts/verify_refs.py --doi 10.xxxx/... --json --strict`
     (or `--arxiv <id>`, `--title "<title>"`). It checks Crossref, OpenAlex, and
     Semantic Scholar with 2-of-3 consensus, flags year drift, detects
     retractions, and caches responses per URL (`--offline`, `--no-cache`,
     `--cache-dir`). Only `VERIFIED` and `YEAR_OFF_BY_ONE` pass strict mode.
   - For claim grounding or when deterministic checks are inconclusive, use
     Antigravity's built-in `scientific-literature` skills
     (`literature-search-arxiv`, `literature-search-openalex`,
     `literature-search-europepmc`, `paper-finder`) or `verify-citation`
     (`search_web` across 2+ scholarly sources).
   - For local PDFs, verify title, authors, year, and DOI/arXiv ID against
     external metadata before creating a BibTeX key; read with
     `paper-processing` or `read_file`.
2. **Check for duplicates before editing `.bib`**
   - Run `python3 <lit-root>/scripts/check_bib.py . --json` or inspect existing
     `.bib` keys and DOIs. Never append a duplicate key or duplicate DOI or
     arXiv ID; `check_bib.py` reports `DUPLICATE_KEY`, `DUPLICATE_DOI`, and
     `DUPLICATE_ARXIV`.
3. **Append clean BibTeX entry**
   - Record exact verified fields (`author`, `title`, `year`, journal/eprint,
     normalized bare DOI `10.xxxx/...` without URL prefix). Keep braces balanced
     and fields comma-separated; malformed entries and `@string` definitions are
     reported as `PARSE_ERROR`.
   - After editing, run `verify_refs.py --bib refs.bib --json` to confirm the new
     entry verifies and is not retracted.
4. **Write a concise convention-matched digest**
   - Summarize only concrete technical content (into reading notes or a targeted section):
     - **Domain and assumptions**: hypotheses, approximations, dimension/parameter regimes.
     - **Key equations or results**: exact formulas with status/scope limits.
     - **Notation translation**: explicit mapping between the paper's symbols and `AGENTS.md § Conventions` (flagging every sign or normalization difference).
     - **Explicit scope limits**: what the paper does NOT prove or cover.
5. **Re-run hygiene checks**
   - Run `check_bib.py .` as an offline hygiene check for duplicate keys, duplicate
     DOIs/arXiv IDs, missing cited keys, malformed DOIs, incomplete entries (missing
     title/year/author-or-editor), parse errors, and unused keys. It handles
     `@string` macros, `\includeonly`, nested layouts, `\nocite`, and
     `\citefield`/`\citename` selector arguments.
   - It is a hygiene checker, not a full BibTeX syntax validator; verify the appended
     entry's syntax separately (for example by compiling or inspecting it).
   - Use `--strict-warnings` to fail on malformed DOI, incomplete entry, and unused
     key warnings.
