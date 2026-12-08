---
name: cross-validate
description: Format a result, derivation, or numerical value for independent verification by a second AI model or an isolated fresh subagent. Use when you want a cross-check on an important or contested result.
---

# cross-validate

Format a physics or mathematics claim for cross-model or fresh-context validation.

Different models fail in different ways on the same mathematics, so agreement between
models is meaningful evidence and disagreement pinpoints where to inspect harder.

## Usage

```text
/cross-validate "the Gaussian integral sqrt(pi) follows from squaring and polar coordinates"
/cross-validate
```

## Steps

**Step 1: State the claim precisely.**
Write a self-contained statement including:
- The exact formula or result
- All notation and conventions needed to read it (do not assume shared conventions)
- The domain of validity or specific input values

**Step 2: List specific checkpoints.**
Target known LLM failure modes:
- **Dimensional analysis**: are all quantities dimensionally consistent?
- **Sign conventions**: which sign convention is used and is it applied consistently?
- **Formula provenance**: does the formula match a named reference under the same normalization?
- **Special-case check**: does the result reduce properly at a known special value?
- **Compressed steps**: expand any step summarized as "one computes" or "it follows that".

**Step 3: Produce the validation prompt (and optionally run an isolated check).**

```text
I want to verify a specific mathematical claim. Please check it independently;
do not try to agree with me, derive it from scratch.

[Exact statement from Step 1]

Please check:
1. [Checkpoint from Step 2]
2. [Checkpoint from Step 2]

If you reach a different answer, say so and explain where the derivations diverge.
```

You can also run an isolated check via a fresh Antigravity `research` subagent (zero session
history), or write the prompt to `/tmp/validation_prompt.txt` for an external model CLI
(for example `claude -p`, `codex`, or `gemini -p`).

**Step 4: Reconcile after receiving the second reading.**

| Outcome | Interpretation |
|---|---|
| Both agree | Higher confidence; still respect claim-audit scope |
| Disagree on sign or factor | Check normalization conventions in `AGENTS.md § Conventions` |
| Disagree on method | Trace the step where the two derivations diverge |
| Second reading is vague | Escalate to a fresh `pro` subagent with narrower checkpoints |
