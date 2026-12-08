---
name: session-checkpoint
description: Snapshot session state before running /compact or ending a long Antigravity session. Updates AGENTS.md Current status, updates next-session-prompts.md, saves a timestamped snapshot under .agents/snapshots/, and lints handoff messages if present.
---

# session-checkpoint

Preserve continuity before running `/compact` or ending a working session.
Because Antigravity does not expose a `PreCompact` hook event, run this skill before
compacting context or whenever the `context-checkpoint` PreInvocation reminder fires.

## Steps

1. **Refresh `AGENTS.md § Current status`** (`edit_file`):
   - Keep it a current-state snapshot (one screenful), not a dated logbook.
   - Update `Last result`, `Established`, `Open`, and `Next step`.
   - Move finished dated items out of `AGENTS.md` into `next-session-prompts.md` (DONE log)
     or `CHANGELOG.md` if the DONE log is long.

2. **Update `next-session-prompts.md`** (`edit_file`):
   - Put the single highest-priority next task at the top with exact file paths,
     conventions, pass criteria, and stop rule.
   - Append completed work from this session to the DONE log at the bottom with dates,
     claim statuses, and artifact pointers.

3. **Create a timestamped snapshot** (`run_command`):
   ```bash
   mkdir -p .agents/snapshots
   ts="$(date +%Y%m%d-%H%M)"
   [ -f next-session-prompts.md ] && cp next-session-prompts.md ".agents/snapshots/next-session-prompts-${ts}.md"
   [ -f AGENTS.md ] && cp AGENTS.md ".agents/snapshots/AGENTS-${ts}.md"
   ```
   (`.agents/snapshots/` is gitignored by `starter/.gitignore`.)

4. **Check `handoff/` mailbox (if present):**
   If `handoff/hx.sh` exists, run `bash handoff/hx.sh lint` and fix any failing stub or
   header before finishing.

5. **Report:**
   State which files were updated, the snapshot path created, and whether `handoff/hx.sh lint`
   passed (or was N/A). Confirm the workspace is ready for `/compact` or a new session.
