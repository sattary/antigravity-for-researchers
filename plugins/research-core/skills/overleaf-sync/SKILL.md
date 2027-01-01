---
name: overleaf-sync
description: Sync a local Overleaf/ git clone (status, pull, diff, guarded publish) without overwriting collaborators.
disable-model-invocation: true
---

# overleaf-sync

Sync a local `Overleaf/` git clone (`master` = clean Overleaf mirror; `local-edits` = offline editing branch; `remote.origin.pushurl = no_push` by default).

Usage: `/overleaf-sync [status|pull|diff|publish]` (default: `status`).

## Preconditions (every run)

1. Verify `Overleaf/` is a git repo: `git -C Overleaf rev-parse --git-dir`. If missing, stop and point the user to [references/setup.md](./references/setup.md).
2. Run every command with `git -C Overleaf`. If a pull fails with an auth error, point the user to the credential-refresh command in [references/setup.md](./references/setup.md).

## Actions

### `status` (default, read-only)

1. `git -C Overleaf fetch origin`
2. `git -C Overleaf rev-list --left-right --count master...origin/master`
3. When `origin/master` is ahead, list commits (`git -C Overleaf log --oneline master..origin/master`) and stats (`git -C Overleaf diff --stat master origin/master`).
4. Report current branch and clean/dirty state without editing any files.

### `pull` (read-only on Overleaf)

1. `git -C Overleaf fetch origin`
2. Fast-forward `master` only: `git -C Overleaf fetch origin master:master` (when on `local-edits`) or `git -C Overleaf pull --ff-only` (when on `master`). Stop if non-fast-forward.
3. Summarize new commits and `diff --stat`.
4. If on `local-edits` and `master` advanced, offer `rebase master` or `merge master` and wait for user choice.

### `diff` (read-only)

- Unpublished local edits (default): `git -C Overleaf diff master..local-edits -- <file>`
- Mirror vs Overleaf: run `status`, then `git -C Overleaf diff master origin/master`.

### `publish` (writes to shared Overleaf; requires explicit confirmation)

Hard guards: require explicit in-turn "yes, publish" before mutating `master` or pushing; use normal fast-forward/merge pushes only (never `--force`); leave conflicts for the user; always restore `pushurl=no_push` before finishing.

1. Restate exact branch, files, and commit summaries to push; get explicit confirmation.
2. If `local-edits` is dirty, show `git -C Overleaf status` and commit with the user's message (user author, no `Co-Authored-By` trailer).
3. `git -C Overleaf checkout master && git -C Overleaf pull --ff-only` (stop if mirror diverged).
4. `git -C Overleaf merge --no-ff local-edits` (stop on any conflict and hand back to the user).
5. Show `git -C Overleaf diff origin/master..master --stat` and key hunks; get final go-ahead.
6. Re-enable push, push, and immediately re-lock push:
   ```bash
   git -C Overleaf remote set-url --push origin "$(git -C Overleaf remote get-url origin)"
   git -C Overleaf push origin master
   git -C Overleaf remote set-url --push origin no_push
   ```
7. `git -C Overleaf checkout local-edits` and verify `git -C Overleaf remote get-url --push origin` prints `no_push`.

## Report shape

```text
overleaf-sync [action]: <one-line result>
  branch: <current> (clean|dirty)
  mirror vs Overleaf: <N ahead / M behind>
  push lock: no_push
  next: <changed files or next suggested action>
```
