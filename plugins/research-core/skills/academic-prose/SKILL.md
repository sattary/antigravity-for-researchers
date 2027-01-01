---
name: academic-prose
description: Edit academic prose for clarity and natural voice without changing claims or numbers.
---

# academic-prose: clear, natural scholarly writing

Use this skill to revise prose in manuscripts, briefs, abstracts, captions,
and response letters. It improves readability and removes formulaic AI
patterns without changing scientific content.

The pattern list adapts ideas from the MIT-licensed
`conorbronsdon/avoid-ai-writing` project. This skill does not vendor that
project's scripts, corpus, or detectors.

## When to invoke

- Before a draft goes to coauthors, reviewers, or a preprint server.
- When text reads as generic, inflated, or repetitive.
- When a section needs tighter paragraphs and clearer topic sentences.
- Before creating a rebuttal letter or cover letter.

## Editing contract

These boundaries are non-negotiable:

- Do not change a number, unit, sign, equation, symbol, or table value.
- Do not delete a scope qualifier such as "for finite N", "under
  assumption A", or "to second order".
- Do not add a claim, citation, benchmark, or comparison.
- Do not replace technical precision with popular science.
- Do not remove legitimate repetition needed for cross-referencing.
- Keep the author's discipline voice. Plain does not mean casual.

When a sentence is scientifically wrong or unsupported, stop editing and
send it back to `claim-audit` or the author. Prose editing is not a
substitute for evidence review.

## Pass 1: Remove AI tells

Read the whole draft and flag these patterns before editing:

- **Binary contrast**: "It is not X, but Y" or "This is not merely X. It is
  Y." State Y directly when X needs no contrast.
- **Forced triads**: three adjectives or three clauses used only for
  rhythm. Keep the one that carries information.
- **Inflated significance**: "pivotal", "groundbreaking", "unprecedented",
  "seamless", "robust", "powerful", "paradigm shift". Replace with the
  measured result.
- **Stock verbs and nouns**: "delve", "leverage", "harness", "unlock",
  "navigate the landscape", "shed light", "pave the way", "realm",
  "tapestry", "testament to".
- **Stage directions**: "It is important to note", "It is worth noting",
  "Notably", "Importantly", "Interestingly". Delete unless the reader
  truly needs a warning.
- **Mechanical connectors**: "Moreover", "Furthermore", "Additionally" at
  the start of most paragraphs. Use logical flow or one precise
  connective.
- **Dramatic closers**: a one-line paragraph that restates the paragraph
  as a slogan. End on the evidence instead.
- **Punctuation pileup**: long runs of dashes, bold labels, or rhetorical
  questions in headings.
- **Generic summary endings**: "In conclusion, this work demonstrates the
  importance of..." Replace with the specific finding.

## Pass 2: Fix structure

- Start each paragraph with the point the reader needs. Put evidence and
  qualifications after it.
- Give each paragraph one job. Split paragraphs that carry two claims.
- Cut throat-clearing openings such as "In this section, we will now
  discuss". Start with the content.
- Prefer concrete subjects and active verbs where the actor is known.
  Use passive voice when the method is the relevant subject.
- Vary sentence length naturally. Break long chains of clauses.
- Keep terminology consistent. Do not rotate synonyms for the same
  object just to avoid repetition.

## Pass 3: Tighten scientific precision

- Match the verb strength to the claim status. Use "shows", "proves", or
  "suggests" only at the strength recorded in the claim map.
- Reserve "significant" for statistical significance or state the exact
  decision rule. Otherwise use "large", "sizable", or the number.
- Replace vague quantifiers with measured values or explicit bounds.
- Define a symbol or term at first use and use it consistently after.
- Check units, normalization, and sample size in every empirical sentence.
- Prefer shorter sentences for limitations and negative results so they
  cannot be skimmed past.

## Voice profiles

Pick one profile for the whole document and stay in it:

- **technical** (default): neutral, precise, method-forward.
- **concise**: shortest correct sentence, strong verbs, minimal adverbs.
- **warm**: plain and direct with reader-friendly transitions, still
  rigorous.
- **blunt**: direct findings early, short paragraphs, no softeners.

## Hard checks after editing

Run these checks on the edited file:

```bash
git diff --word-diff=plain -- <file>
python3 - <<'PY'
import re
from pathlib import Path
import sys
before = Path(sys.argv[1])
after = Path(sys.argv[2])
num = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
a = sorted(num.findall(before.read_text(encoding="utf-8")))
b = sorted(num.findall(after.read_text(encoding="utf-8")))
print("numbers match:", a == b)
PY
```

Compare the number multiset before and after. Inspect the word diff for
deleted qualifiers, citations, and symbols. Recompile with `latex-compile`
after edits to `.tex` files.

## Forbidden

- Altering numbers, equations, citations, or claim strength.
- Introducing a new claim or citation to make a sentence flow.
- Replacing a precise technical term with a vague synonym.
- Flattening all sentence lengths or removing necessary signposting.
- Reporting that prose is "AI-free" as a guarantee. Report what was
  checked and what remains subjective.

## Report shape

```text
File: <path>
Passes: AI tells <n> fixed, structure <n> paragraphs revised,
  precision <n> sentences tightened
Numbers preserved: yes/no
Qualifiers preserved: yes/no
Open issues for author: <list>
```
