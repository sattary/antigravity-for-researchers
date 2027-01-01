---
name: verify-citation
description: Verify one paper by DOI, arXiv ID, or title with verify_refs.py (2-of-3 consensus + retraction check). Use before writing any new citation into .tex, .bib, or .md.
---

# verify-citation

Verify that a paper exists and that its metadata and retraction status check out
before writing it as a citation.

## When to use

Run before writing any new citation into a `.tex`, `.bib`, or `.md` file. Do not
write a citation until verification passes.

## Usage

```text
/verify-citation "Author, Title, Year"
/verify-citation "the paper we discussed about spectral geometry"
/verify-citation
```

## Steps

**Step 1: Extract the citation.**
If an argument is given, use it. Otherwise extract every paper reference from the
current draft or turn (titles, author-year pairs, DOIs, arXiv IDs).

**Step 2: Verify deterministically with `verify_refs.py`.**
Locate `<lit-root>/scripts/verify_refs.py` under `plugins/research-lit/` and run it
with the strongest available identifier:

```bash
python3 <lit-root>/scripts/verify_refs.py --doi 10.xxxx/... --title "..." \
  --year 2020 --author "First Author" --json --strict
python3 <lit-root>/scripts/verify_refs.py --arxiv 2101.00001 --json --strict
python3 <lit-root>/scripts/verify_refs.py --title "Exact Title" --json --strict
```

The verifier compares Crossref, OpenAlex, and Semantic Scholar using a 2-of-3
consensus and detects retractions. It caches per-URL responses under
`$PLUGIN_DATA/ref-cache` or `~/.cache/afr-ref-cache`; use `--offline` to read
the cache only, `--no-cache` to bypass it, and `--cache-dir <path>` to override
the cache location.

**Step 3: Report the deterministic verdict.**

| Status | Meaning | Action |
|---|---|---|
| `VERIFIED` | 2+ registries agree on metadata | write the citation |
| `YEAR_OFF_BY_ONE` | metadata matches except year differs by one | write only after confirming the year; accepted as an ok warning |
| `FIELD_MISMATCH` | identifier exists but title/author/year disagree | do NOT write; fix metadata or reject |
| `RETRACTED` | retraction detected in a registry | do NOT cite as valid work |
| `SINGLE_SOURCE` | only one registry matched | require independent confirmation before writing |
| `NOT_FOUND` | identifier not found | do NOT write the citation |
| `NETWORK_ERROR` | lookup failed or offline cache miss | retry online or confirm with the user |

For `NOT_FOUND`, `SINGLE_SOURCE`, or `FIELD_MISMATCH`, report the status and
detail. Never invent an alternative or reconstruct citation details from memory.

**Step 4: Write verified metadata.**
Copy exact title, exact authors, year, and DOI / arXiv ID from the verified records,
using bare DOI form `10.xxxx/...`.

## Anti-patterns to avoid

- Assuming a paper exists because the title sounds plausible.
- Mixing authors, years, or venues from different papers ("vibe citing").
- Marking a citation `VERIFIED` from a single partial search match.
- Overriding deterministic statuses with an LLM guess.
