#!/usr/bin/env bash
# reap-wolfram-hook.sh -- Antigravity Stop hook wrapper for wolfram-reap.
# Always emits valid empty protojson `{}` on stdout and routes warnings to stderr.

set -u

INPUT=$(cat 2>/dev/null || true)

CWD=$(printf '%s' "$INPUT" | python3 -c "
import json, os, sys
try:
    d = json.load(sys.stdin)
    cwd = d.get('cwd') or (d.get('workspacePaths') or [''])[0] or os.getcwd()
    print(cwd)
except Exception:
    print(os.getcwd())
" 2>/dev/null || pwd)

REAP="${HOME}/.local/bin/wolfram-reap"
if [ ! -x "$REAP" ]; then
  REAP=$(command -v wolfram-reap 2>/dev/null || true)
fi
if [ -z "$REAP" ] || [ ! -x "$REAP" ]; then
  if [ -n "$CWD" ] && [ -x "$CWD/scripts/wolfram-reap.sh" ]; then
    REAP="$CWD/scripts/wolfram-reap.sh"
  fi
fi

if [ -z "$REAP" ] || [ ! -x "$REAP" ]; then
  echo "reap-wolfram: wolfram-reap not found; orphaned kernels are not being reaped." >&2
  printf '{}\n'
  exit 0
fi

"$REAP" --apply --quiet >&2 || true
printf '{}\n'
exit 0
