#!/usr/bin/env bash
# disk-sweep.sh — reclaim disk from regenerable caches and run artifacts.
#
# WHY A RESEARCH PROJECT NEEDS THIS. Symbolic computation generates enormous intermediate
# files, and the ones that matter look exactly like the ones that don't: a 2 GB `.m` proof
# object you must keep sits next to a 2 GB `.m` scratch dump you must not. Deleting by
# extension, size or age will eventually delete a result. So this script does not decide
# what is precious — it asks git.
#
# ── THE SAFETY CONTRACT ───────────────────────────────────────────────────────────────
#
#   1. DRY RUN BY DEFAULT. Nothing is deleted without --apply.
#   2. Inside a git repo it only ever considers files git itself calls disposable:
#          git ls-files --others --ignored --exclude-standard
#      (untracked AND ignored). A TRACKED FILE CAN NEVER BE SELECTED, so anything you
#      committed is structurally safe — not safe by a rule someone remembered to write,
#      safe because it cannot reach the candidate list.
#   3. But being ignored is a NECESSARY condition for disposable, NOT A SUFFICIENT ONE.
#      See SWEEP_KEEP_RE below — this is the part that will bite you.
#   4. Research data is REPORTED, never deleted. See the `dupes` section, which only ever
#      prints and tells you how to confirm before you act yourself.
#
#   So the corollary is narrower than it first looks: `.gitignore` decides what is a
#   CANDIDATE, and the keep-list decides what survives being one. If a heavy generated file
#   is precious and small, commit it and the question disappears. If committing it is
#   impractical, name it in SWEEP_KEEP_RE.
#
# ── SETUP: point it at your projects ─────────────────────────────────────────────────
#
# Inside a git repo it sweeps that repo's git toplevel. To sweep other repos, set
# DISK_SWEEP_PROJECTS to a colon-separated list. List each git repo separately, including
# nested ones — a nested repo is invisible to its parent's `git ls-files`, so an unlisted
# nested repo is simply never swept. Outside a git repo, set DISK_SWEEP_PROJECTS or
# DISK_SWEEP_DUPES_ROOT (dupes report only); the script refuses to guess with `pwd`.
#
# ── USAGE ────────────────────────────────────────────────────────────────────────────
#
#   disk-sweep.sh                                  # dry run: show what would go
#   disk-sweep.sh --apply                          # delete it
#   disk-sweep.sh --days 30 --only run-logs        # one section, older than 30 days
#   disk-sweep.sh --only dupes                     # report big duplicates, delete nothing
#
# Set up a weekly cron or timer if desired, and rotate logs so cleanup does not grow disk.

set -uo pipefail

# ── THE KEEP-LIST: gitignored, but NOT disposable ────────────────────────────────────
#
# An extended regex matched against the repo-relative path. Anything matching is counted and
# skipped, however well it matches a scratch glob.
#
# WHY THIS EXISTS, and why it is not an edge case. A `generated/` tree gets ignored
# WHOLESALE, because most of what lands in it is scratch. Then some of it becomes the
# evidence behind a published claim — and it keeps the same extension as the scratch beside
# it. Three real collisions, all found on one project's first dry run, all gitignored and so
# all called disposable by git:
#
#   *.out  in the latex-aux glob this means hyperref bookmark files; in a numerics tree it
#          can also be the stdout log behind a published section.
#   *.log  in the run-logs glob this means noise. One such file carried the rank line that
#          was the consistency evidence a published claim cites.
#   *.npy  in the engine-scratch glob this means scratch. Some were frozen reference arrays
#          used as regression gates.
#
# Same extension as the scratch beside them, opposite value. No rule about file shape can
# tell those apart, which is exactly why this list is a list and not a cleverer glob.
#
# The default protects the `generated/` convention this toolkit teaches (research outputs go
# in `numerics/generated/` and `figures/generated/`). Widen it for your project. Set
# DISK_SWEEP_KEEP_RE='' to sweep everything git calls disposable — deliberately.
# NOTE the `-` and not `:-` : with `:-` an explicitly EMPTY DISK_SWEEP_KEEP_RE would fall
# back to the default, silently making the documented escape hatch inert.
SWEEP_KEEP_RE="${DISK_SWEEP_KEEP_RE-(^|/)generated/}"
KEPT=0

# Where the `dupes` report looks for big files. Defaults to your PROJECTS, NOT to $HOME:
# at $HOME the report is dominated by personal media — caches, films, audiobooks — which a
# project tool has no business listing, and that noise buries the hits that matter. Widen it
# deliberately (DISK_SWEEP_DUPES_ROOT="$HOME/Research") when you want a broader pass.
DUPES_ROOT="${DISK_SWEEP_DUPES_ROOT:-}"

APPLY=0
DAYS=14
declare -a ONLY=()

usage() {
  cat <<'EOF'
disk-sweep.sh [--apply] [--days N] [--only sect,sect]

  --apply       actually delete (default: dry run, prints what it would do)
  --days N      age threshold for logs/temp files (default 14)
  --only LIST   run only these sections (comma-separated)

Sections:
  latex-aux         gitignored LaTeX aux files (.aux .out .toc .bbl .blg .synctex.gz)
  run-logs          gitignored *.log run artifacts older than --days
  engine-scratch    gitignored generated data (*.npy *.npz *.h5 *.pkl) older than --days
  dupes             REPORT ONLY: large duplicate-sized files (never deletes)

Env: DISK_SWEEP_PROJECTS (colon-separated repos) · DISK_SWEEP_KEEP_RE (paths that are
     gitignored but NOT disposable; '' to disable) · DISK_SWEEP_DUPES_ROOT (dupes scan root)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --apply) APPLY=1; shift ;;
    --days)  DAYS="${2:?--days needs a number}"; shift 2 ;;
    --only)  IFS=',' read -ra ONLY <<< "${2:?--only needs a list}"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage; exit 2 ;;
  esac
done

# Resolve repos after option parsing so --help works outside a git repo.
# Override without editing the file: DISK_SWEEP_PROJECTS="/a:/b" disk-sweep.sh
PROJECTS=()
if [ -n "${DISK_SWEEP_PROJECTS:-}" ]; then
  IFS=':' read -ra PROJECTS <<< "$DISK_SWEEP_PROJECTS"
else
  git_root=$(git rev-parse --show-toplevel 2>/dev/null || true)
  if [ -n "$git_root" ]; then
    PROJECTS=("$git_root")
  elif [ -z "$DUPES_ROOT" ]; then
    echo "disk-sweep.sh: not inside a git repository; set DISK_SWEEP_PROJECTS (colon-separated repos) or DISK_SWEEP_DUPES_ROOT (dupes report only)." >&2
    exit 2
  fi
fi

want() {
  local s="$1"
  if [ ${#ONLY[@]} -gt 0 ]; then
    for o in "${ONLY[@]}"; do [ "$o" = "$s" ] && return 0; done
    return 1
  fi
  return 0
}

TOTAL=0
human()   { awk -v b="$1" 'BEGIN{split("B KB MB GB TB",u," ");i=1;while(b>=1024&&i<5){b/=1024;i++}printf "%.1f %s",b,u[i]}'; }
size_of() { [ -e "$1" ] && du -sk "$1" 2>/dev/null | cut -f1 | awk '{print $1*1024}' || echo 0; }
section() { printf "\n== %s ==\n" "$1"; }

remove() {
  local p="$1" label="${2:-}" sz
  [ -e "$p" ] || return 0
  sz=$(size_of "$p")
  if [ "$APPLY" = 1 ]; then
    if rm -rf -- "$p"; then
      TOTAL=$((TOTAL + sz))
      printf "  deleted  %10s  %s %s\n" "$(human "$sz")" "$p" "$label"
    else
      echo "  FAILED to delete: $p" >&2
      return 1
    fi
  else
    TOTAL=$((TOTAL + sz))
    printf "  would rm %10s  %s %s\n" "$(human "$sz")" "$p" "$label"
  fi
  return 0
}

# sweep_repo <repo> <glob> [find-args...] — ONLY files git calls disposable.
# Sets SWEPT to the number of files acted on (a count, not an exit status: a return value
# above 255 would wrap, and these globs can match thousands of files).
SWEPT=0
sweep_repo() {
  local repo="$1" glob="$2"; shift 2
  SWEPT=0
  git -C "$repo" rev-parse --git-dir >/dev/null 2>&1 || return 0
  while IFS= read -r -d '' rel; do
    local f="$repo/$rel"
    [ -f "$f" ] || continue
    # Age filter FIRST, keep-list second: a protected file that was never a candidate
    # (too new) must not be counted as "protected", or the tool overstates what it saved.
    if [ $# -gt 0 ] && ! find "$f" "$@" -print -quit 2>/dev/null | grep -q .; then
      continue
    fi
    if [ -n "$SWEEP_KEEP_RE" ] && printf '%s' "$rel" | grep -qE "$SWEEP_KEEP_RE"; then
      KEPT=$((KEPT+1)); continue
    fi
    if remove "$f"; then
      SWEPT=$((SWEPT+1))
    fi
  done < <(git -C "$repo" ls-files -z --others --ignored --exclude-standard -- "$glob" 2>/dev/null)
}

# sweep_all <days-filter:0|1> <glob>... — sets HIT=1 if anything was acted on.
# NOT called in a command substitution: that would run it in a subshell, where both the
# "would rm" lines and the running byte TOTAL are silently lost.
HIT=0
sweep_all() {
  local mt=$1; shift
  HIT=0
  for repo in "${PROJECTS[@]}"; do
    if [ ! -d "$repo" ]; then
      echo "  WARNING: skipping missing repo path: $repo" >&2
      continue
    fi
    for g in "$@"; do
      if [ "$mt" = 1 ]; then sweep_repo "$repo" "$g" -mtime "+$DAYS"; else sweep_repo "$repo" "$g"; fi
      [ "$SWEPT" -gt 0 ] && HIT=1
    done
  done
}

if want latex-aux; then
  section "latex-aux — gitignored LaTeX aux files (regenerated by recompiling)"
  sweep_all 0 '*.aux' '*.out' '*.toc' '*.bbl' '*.blg' '*.synctex.gz'
  [ "$HIT" = 0 ] && echo "  nothing to remove"
fi

if want run-logs; then
  section "run-logs — gitignored *.log run artifacts older than ${DAYS}d"
  sweep_all 1 '*.log'
  [ "$HIT" = 0 ] && echo "  nothing older than ${DAYS}d"
fi

if want engine-scratch; then
  section "engine-scratch — gitignored generated data older than ${DAYS}d"
  echo "  (only files your .gitignore already marks disposable — commit anything precious)"
  sweep_all 1 '*.npy' '*.npz' '*.h5' '*.pkl'
  [ "$HIT" = 0 ] && echo "  nothing older than ${DAYS}d"
fi

if want dupes; then
  section "dupes — REPORT ONLY (nothing here is ever deleted)"
  DUPES_DIRS=("${PROJECTS[@]}")
  [ -n "$DUPES_ROOT" ] && DUPES_DIRS=("$DUPES_ROOT")
  echo "  scanning for files >1GB with an identical-size twin in:"
  printf '    %s\n' "${DUPES_DIRS[@]}"
  find "${DUPES_DIRS[@]}" -type f -size +1G 2>/dev/null \
    | while IFS= read -r f; do printf "%s\t%s\n" "$(wc -c < "$f" | tr -d ' ')" "$f"; done \
    | sort -rn | awk -F'\t' '
        { if ($1 == prev) { if (!shown[$1]++) print "\n  size " $1 ":\n    " prevf; print "    " $2 }
          prev=$1; prevf=$2 }
        END { if (!NR) print "  none" }'
  echo
  echo "  Identical size is only a HINT — never evidence. Confirm before acting:"
  echo "    cmp <a> <b> && echo IDENTICAL"
fi

if [ "$KEPT" -gt 0 ]; then
  echo
  echo "  protected: $KEPT gitignored file(s) matched SWEEP_KEEP_RE and were NOT swept"
  echo "             (research output whose extension collides with a scratch glob)"
fi
printf "\nTotal: %s" "$(human "$TOTAL")"
if [ "$APPLY" = 1 ]; then echo " reclaimed."; else echo " reclaimable — re-run with --apply to delete."; fi
