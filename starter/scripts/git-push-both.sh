#!/usr/bin/env bash
# git-push-both.sh
#
# Push to both a primary GitHub remote and a secondary GitLab remote,
# using different git identities for each.
#
# Usage: ./scripts/git-push-both.sh [branch]
#        Default branch: main
#
# Prerequisites:
#   - Two remotes configured: `github` and `gitlab`
#   - For gitlab: SSH key configured for your institution account
#   - Your institution email set in the environment or hardcoded below
#
# Setup (run once):
#   git remote add github  https://github.com/YOUR_GITHUB_USER/your-repo.git
#   git remote add gitlab  git@git.YOUR_INSTITUTION.ac.uk:YOUR_ID/your-repo.git

set -euo pipefail

BRANCH="${1:-main}"
GITHUB_REMOTE="github"
GITLAB_REMOTE="gitlab"

# --- Configure these for your setup ---
GITHUB_EMAIL="YOUR_NOREPLY@users.noreply.github.com"  # GitHub no-reply email
GITLAB_EMAIL="YOUR_ID@YOUR_INSTITUTION.ac.uk"          # Institution email
GITLAB_NAME="Your Full Name"
# --------------------------------------

echo "=== Pushing to $GITHUB_REMOTE/$BRANCH ==="
git push "$GITHUB_REMOTE" "$BRANCH"
echo "Done."

echo ""
echo "=== Pushing to $GITLAB_REMOTE/$BRANCH (as $GITLAB_NAME <$GITLAB_EMAIL>) ==="

# GitLab protected branches are often append-only: we use a sync branch.
# If your GitLab allows direct pushes to main, replace the block below with:
#   git -c user.email="$GITLAB_EMAIL" -c user.name="$GITLAB_NAME" \
#       push "$GITLAB_REMOTE" "$BRANCH"

# Create an institutional sync commit directly on top of gitlab/$BRANCH from
# $BRANCH's tree so history never self-conflicts and the working tree stays clean.
# shortcut: one-way mirror from $BRANCH to $GITLAB_REMOTE/$BRANCH; merge GitLab-only commits manually if two-way edits occur.
git fetch "$GITLAB_REMOTE" "$BRANCH" 2>/dev/null || true
SRC_TREE=$(git rev-parse "refs/heads/${BRANCH}^{tree}")
SRC_SHA=$(git rev-parse --short "refs/heads/$BRANCH")
PARENT_SHA=$(git rev-parse --verify --quiet "refs/remotes/$GITLAB_REMOTE/$BRANCH" || true)

if [ -n "$PARENT_SHA" ]; then
    PARENT_TREE=$(git rev-parse "${PARENT_SHA}^{tree}")
    if [ "$SRC_TREE" = "$PARENT_TREE" ]; then
        echo "Already up to date with $GITLAB_REMOTE/$BRANCH."
        exit 0
    fi
    SYNC_SHA=$(GIT_AUTHOR_NAME="$GITLAB_NAME" GIT_AUTHOR_EMAIL="$GITLAB_EMAIL" \
        GIT_COMMITTER_NAME="$GITLAB_NAME" GIT_COMMITTER_EMAIL="$GITLAB_EMAIL" \
        git commit-tree "$SRC_TREE" -p "$PARENT_SHA" -m "Sync $BRANCH ($SRC_SHA) from $GITHUB_REMOTE")
else
    SYNC_SHA=$(GIT_AUTHOR_NAME="$GITLAB_NAME" GIT_AUTHOR_EMAIL="$GITLAB_EMAIL" \
        GIT_COMMITTER_NAME="$GITLAB_NAME" GIT_COMMITTER_EMAIL="$GITLAB_EMAIL" \
        git commit-tree "$SRC_TREE" -m "Sync $BRANCH ($SRC_SHA) from $GITHUB_REMOTE")
fi

git push "$GITLAB_REMOTE" "$SYNC_SHA:refs/heads/$BRANCH"
echo "Done."
