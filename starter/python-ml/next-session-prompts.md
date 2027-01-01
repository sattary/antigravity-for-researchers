# next-session-prompts.md

Project: [Project Title]

<!--
PURPOSE: Session continuity across Antigravity conversations.

HOW TO USE:
- TOP SECTION: Keep the 1-3 most important upcoming tasks here, written as
  self-contained prompts you can paste into a new Antigravity session.
  Good prompts include: the goal, why it matters, what is already known,
  what success looks like, and which files or sections to edit.

- DONE LOG: Move completed tasks here with a date and a one-line result.
  This is the durable project record. AGENTS.md is the current-state snapshot.

DISCIPLINE: Before ending each session, update the top section. Five minutes
of writing now saves 30 minutes of re-orientation next session.
-->

---

## Prompt A - [SHORT DESCRIPTIVE NAME] (NEXT)

**Context:**
[One paragraph. What is the scientific or technical situation? What was the
last result? Why is this the next thing to do?]

**What to do:**
[Precise instruction. Name the file, section, function, or test. Do not say
"work on the model". Say "add the split-by-session baseline in
src/project/data.py, record seeds in workbook.md section 5, and compare with the
existing run tag baseline-001".]

**Success criterion:**
[What does done look like? A passing test, a recorded metric with uncertainty,
a written claim with its status?]

**Files involved:** `workbook.md`, `brief.md`, `src/project/`, `tests/`

---

## Prompt B - [NEXT AFTER A]

[Same structure as Prompt A]

---

## Tooling reminders

- Create and use an isolated environment: `.venv/bin/python -m pytest`
- Run the package tests: `python3 -B -m unittest discover -s tests`
- Record run commands, seeds, and outputs with `run-experiment` when available.

---
---

# DONE

<!-- Completed tasks, most recent first. -->

### [DATE] - [Task name]

[One-line result, run tag, and where the evidence lives.]
