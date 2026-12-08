---
name: safe-commit
description: Stage and commit changes safely on a research branch without touching main/master, protected artifacts, or bulk-staging with git add . Enforce explicit file staging and concise imperative commit messages.
---

# safe-commit

Commit and optionally push verified changes without bulk-staging (`git add .`) or
committing directly to a protected release branch.

## Pre-flight checks

1. **Branch gate:** Run `git branch --show-current`.
   - Refuse to commit directly to `main` or `master` unless the user explicitly instructed
     a direct commit there. Work on a `feature/...` or `research/...` branch.
2. **Working tree inspection:** Run `git status -sb` and `git diff --stat`.
   - Check `.agents/protected-paths.txt` (if present) and verify no protected data or
     generated staging artifacts (`numerics/generated/`, `figures/generated/`) are about to be staged unintentionally.
3. **Claim hygiene:** If committing new numerical or mathematical results, confirm `claim-audit`
   passed before drafting the commit message.
4. **LaTeX check:** If any `.tex` file changed, confirm `latex-compile` succeeded with zero undefined refs.

## Staging and committing

- **Never run `git add .` or `git add -A`.** Stage explicit file paths:
  `git add <file1> <file2> ...`
- Write a concise commit message:
  - Subject line <= 50 characters, imperative mood, capitalized, no trailing punctuation, no emojis.
  - Blank line followed by a short body (wrapped at 72 chars) only when needed to explain *why*.
- Only push when the user explicitly asks to push.
