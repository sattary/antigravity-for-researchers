---
name: verify-citation
description: Confirm a paper actually exists (via Antigravity's scientific-literature skills or web search on arXiv, Semantic Scholar, and OpenAlex) before citing it. Run before writing any new citation into .tex, .bib, or .md files.
---

# verify-citation

Verify that a paper exists before writing it as a citation.

## When to use

Run before writing any new citation into a `.tex`, `.bib`, or `.md` file. Do not write
a citation until verification passes.

## Usage

```text
/verify-citation "Author, Title, Year"
/verify-citation "the paper we discussed about spectral geometry"
/verify-citation
```

## Steps

**Step 1: Extract the citation.**
If an argument is given, use it. Otherwise extract every paper reference from the current
draft or turn (titles, author-year pairs, DOIs, arXiv IDs).

**Step 2: Verify using Antigravity's `scientific-literature` skills when available.**
- If the `scientific-literature` plugin skills are loaded (`citation-checker`,
  `literature-search-openalex`, `literature-search-arxiv`), use them first for authoritative
  metadata lookup and claim-grounding verification.
- Otherwise, use `search_web` to query at least **two** independent scholarly sources:
  - arXiv (`arxiv.org`)
  - OpenAlex (`api.openalex.org/works?search=...` or web record)
  - Semantic Scholar (`api.semanticscholar.org/graph/v1/paper/search?query=...`)
  - CrossRef / DOI resolver (`doi.org`)

**Step 3: Report verdict.**

| Result | Action |
|---|---|
| Found on 2+ sources; title, authors, year match | **VERIFIED** -- write the citation |
| Found on 1 source with minor title variation | **LIKELY** -- state discrepancy, confirm with user before writing |
| Found on 0 sources, or title/author mismatch | **UNVERIFIED** -- do NOT write the citation |

For **UNVERIFIED**, report: "I cannot confirm this paper exists. Please provide a DOI or
arXiv ID." Never invent an alternative or reconstruct citation details from memory.

**Step 4: Write verified metadata.**
Copy exact title, exact authors, year, and DOI / arXiv ID from the verified source.

## Anti-patterns to avoid

- Assuming a paper exists because the title sounds plausible.
- Mixing authors, years, or venues from different papers ("vibe citing").
- Marking a citation `VERIFIED` from a single partial search match.
