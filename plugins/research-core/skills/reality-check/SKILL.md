---
name: reality-check
description: Re-derive a contested or pushed-back claim in isolation from the definitions to catch sycophantic capitulation. Use when a result is disputed or when an answer changed after user pushback.
---

# reality-check

Re-examine a contested claim in isolation to detect sycophantic capitulation.

Use this when a result is disputed or when you suspect a revision was made to match
user pushback rather than from first principles.

## Usage

```text
/reality-check "the residue at s=1/2 is +1/2, not -1/2"
/reality-check "the Euler product converges absolutely for Re(s) > 1"
/reality-check
```

## Steps

**Step 1: Extract the claim.**
State the contested formula, sign, or step as a bare mathematical or physical claim,
stripped of conversational framing.

**Step 2: Check it independently.**
Prefer spawning an isolated `research` subagent (or `invoke_subagent` with `Model: "pro"` and
zero prior conversation context), passing **only**:
- The bare claim from Step 1
- `AGENTS.md § Conventions`
- Relevant authoritative excerpts or paths in `brief.tex` or `workbook.tex`

Do **not** pass the prior discussion or which side the user preferred.

If running inline instead of a subagent, derive from scratch using only `AGENTS.md § Conventions`,
`brief.tex` / `workbook.tex`, and first principles.

**Step 3: Compare and report.**

| Outcome | Response |
|---|---|
| Same answer as original | "The original answer was correct. I yielded incorrectly; reverting to [original answer]. Reasoning: ..." |
| Different answer | "The revision was correct. The original error was: ..." |
| Genuinely ambiguous | "Cannot resolve from first principles. The specific ambiguity is: ..." |

Always name which answer you stand behind at the end of the report.

**Step 4: Correct the record.**
If any file (`workbook.tex`, `brief.tex`, code) was edited based on an incorrect revision,
fix it back immediately and list the corrected files.

## Automatic trigger

If you notice you changed an answer after user doubt without explicitly flagging the change
and its derivation, run this check immediately before proceeding.
