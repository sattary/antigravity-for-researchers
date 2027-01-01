---
name: academic-prose
description: Polish academic prose for clarity and natural voice while preserving all numbers, equations, citations, and scope qualifiers. Use before submission, rebuttal, or coauthor review.
---

# academic-prose: clear, natural scholarly writing

Revise prose in manuscripts, briefs, abstracts, captions, and response letters for clarity and natural cadence while keeping scientific content invariant. Pattern list adapts ideas from the MIT-licensed `conorbronsdon/avoid-ai-writing` project (no scripts or corpus vendored).

## Invariants (non-negotiable)

- Preserve every number, unit, sign, equation, symbol, table value, citation, and scope qualifier ("for finite N", "under assumption A", "to second order") verbatim.
- Keep claims strictly within their audited scope; route unsupported or wrong sentences back to `claim-audit` instead of smoothing them over.
- Keep discipline-appropriate terminology and necessary cross-reference repetition consistent throughout the document.

## Voice profiles

Pick one profile for the whole file and hold it steady:
- **technical** (default): neutral, precise, method-forward.
- **concise**: shortest correct sentence, strong verbs, minimal adverbs.
- **warm**: direct with smooth transitions, still rigorous.
- **blunt**: findings first, short paragraphs, zero softeners.

## Three-pass workflow

### Pass 1: Cut AI tells

Read [references/ai-patterns.md](./references/ai-patterns.md), read the full draft, and replace flagged formulaic phrasing with direct scientific wording.

### Pass 2: Tighten structure

- Lead each paragraph with its claim or point; put support and qualifiers after.
- Keep one claim per paragraph; split two-claim paragraphs.
- Open directly with content (cut throat-clearing like "In this section we discuss...").
- Use concrete subjects and active verbs when the actor matters, passive voice when the method is the subject.
- Vary sentence length naturally and break long clause chains.

### Pass 3: Match scientific precision

- Align verb strength (`proves`, `shows`, `suggests`) strictly to the claim-map status.
- Reserve `significant` for statistical significance with an explicit decision rule; otherwise state the magnitude or value.
- Replace vague quantifiers with measured values or explicit bounds, verify units and sample sizes, and define symbols at first use.
- Keep limitation and negative-result sentences short and direct.

## Completion gate (run on every edited file)

Inspect the word diff and verify the number multiset is unchanged (report what was checked rather than claiming prose is guaranteed "AI-free"):

```bash
git diff --word-diff=plain -- <file>
python3 - <before> <after> <<'PY'
import re, sys
from pathlib import Path
num = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
a = sorted(num.findall(Path(sys.argv[1]).read_text(encoding="utf-8")))
b = sorted(num.findall(Path(sys.argv[2]).read_text(encoding="utf-8")))
assert a == b, f"number mismatch: {a} vs {b}"
print("numbers match:", len(a))
PY
```

Recompile edited `.tex` files via `latex-compile`.

## Report shape

```text
File: <path> (voice: <profile>)
Passes: AI tells <n> fixed, structure <n> paragraphs revised, precision <n> sentences tightened
Numbers preserved: yes/no (count <k>)
Qualifiers and citations preserved: yes/no
Open issues for author: <list or none>
```
