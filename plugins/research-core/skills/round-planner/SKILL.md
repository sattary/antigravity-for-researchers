---
name: round-planner
description: Decide whether the last round of work actually advanced the project or entered a loop, and specify the single next task if it did not. Use when a thread has run several rounds, feels busy without progressing, or before starting another long calculation.
---

# round-planner

Decide whether a round moved the project, and if it did not, specify what to do instead.
The objective is to move, falsify, or deliberately stop a named question, not to stay busy.

## How to run

Spawn a read-only subagent (`research` or `define_subagent` with `EnableWriteTools: false`
and `Model: "pro"`) given:
- The last round's result and its audit (if one exists)
- Recent history (`next-session-prompts.md`, `CHANGELOG.md`, `strategy-map.md`)

If previous rounds are missing, stop and say loop detection is impossible without history.

## Evaluation procedure

### Step 1: Did the previous instruction get carried out?
Mark each requested item as **DONE**, **PARTIAL**, **NOT RUN**, or **DIFFERENT TASK**.
Quietly substituting an easier task is the most common way a thread stalls while looking busy.

### Step 2: Classify the round
- **ADVANCE**: constructs something new, proves a new step, or strictly narrows the exact residual.
- **USEFUL NEGATIVE**: kills a declared strategy on a test sensitive enough to kill it.
- **LOOP / REROUTE**: renames the same residual, repeats a weaker check, or pursues unrelated work.
- **UNRESOLVED**: insufficient evidence to decide.

### Step 3: Check loop signals
Any of these classifies a continuation as a loop:
- Escalating order, weight, depth, rank, or resolution after the simplest case failed.
- Replacing an exact failure with a looser test (numerics for symbolic identity, projection, wider fit).
- Reopening a parked branch without resolving its recorded blocker.
- Renaming the same residual without shrinking it.
- Proposing a calculation where neither pass nor fail changes strategy.

Compare the tuple `(target, simplest case in play, exact residual, step being established)`
against the previous round. If unchanged with no strengthened quantifier or narrowed residual, it is a loop.

### Step 4: Specify one next task (not a menu)
- **The single object or identity** targeted, frozen.
- **The simplest nondegenerate case** sensitive to it.
- **Allowed and forbidden inputs** (a known target answer is forbidden as an input).
- **Exact pass criterion**, written before the run.
- **At least one non-vacuous control** that could fail, and what it detects.
- **A stop rule**: when to abandon or narrow rather than widen, preserving the first exact residual.
- **What a pass licenses, and what it does not establish.**

## Output format

Return: verdict with reason, Step 1 deliverable audit, loop signal and unchanged tuple (if looping),
Step 4 single task specification, and one sentence explaining why that task is not a repeat.
