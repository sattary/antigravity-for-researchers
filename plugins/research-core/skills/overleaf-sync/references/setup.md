# Overleaf git setup and token refresh

Read this reference only when `Overleaf/` does not exist yet or when Overleaf git authentication fails.

## Assumed layout

Overleaf exposes each project as a git remote (Overleaf menu -> Sync -> Git; paid feature). Clone it into a subfolder named `Overleaf/` inside the project root. It stays its own git repository, gitignored by the parent repo.

- Remote `origin`: `https://git.overleaf.com/<project-id>`
- Auth: Overleaf git token (`olp_...`) stored in the OS keychain via `git credential` (`username=git`, never placed in a remote URL or committed)
- Branches inside `Overleaf/`:
  - `master`: clean Overleaf mirror, updated only by fast-forward pulls
  - `local-edits`: offline editing branch
- Safety lock: `remote.origin.pushurl` set to `no_push` so accidental pushes fail until `publish` temporarily unlocks it.

## One-time setup (run from project root)

Replace `<project-id>` and `<token>` with your own values:

```bash
# 1. Store Overleaf git token in OS keychain for non-interactive pulls:
printf "protocol=https\nhost=git.overleaf.com\nusername=git\npassword=<token>\n\n" \
  | git credential approve

# 2. Clone into Overleaf/ (separate repo, not a submodule):
git clone https://git@git.overleaf.com/<project-id> Overleaf

# 3. Create editing branch and disable accidental pushes:
git -C Overleaf branch local-edits
git -C Overleaf remote set-url --push origin no_push

# 4. Keep shared Overleaf clone out of the parent repo:
echo "/Overleaf/" >> .gitignore
```

## Refreshing a rotated token

If a pull fails with an auth error after rotating the token, re-store it in the keychain (never put the token in a URL or committed file):

```bash
printf "protocol=https\nhost=git.overleaf.com\nusername=git\npassword=<token>\n\n" \
  | git credential approve
```
