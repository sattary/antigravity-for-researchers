#!/bin/bash
# pipeline-coverage.sh -- on-demand coverage check for the Pipeline workflow.
#
# Reads tab-separated `code<TAB>doc` entries from `.agents/pipeline-map.tsv` in the
# project root (ignoring blank lines and `#` comments) and compares against Pipeline/.
# Run from the project root:
#     bash /path/to/plugins/research-core/hooks/pipeline-coverage.sh

set -uo pipefail
if [ -n "${PIPELINE_ROOT:-}" ]; then
  if ! cd "$PIPELINE_ROOT"; then
    echo "pipeline-coverage: cannot cd to PIPELINE_ROOT: $PIPELINE_ROOT" >&2
    exit 2
  fi
elif [ ! -f ".agents/pipeline-map.tsv" ] && [ ! -d "Pipeline" ]; then
  if ! cd "$(git rev-parse --show-toplevel 2>/dev/null || echo .)"; then
    echo "pipeline-coverage: cannot cd to project root" >&2
    exit 2
  fi
fi

MAP_FILE=".agents/pipeline-map.tsv"
MAP=""
if [ -f "$MAP_FILE" ]; then
  MAP=$(tr -d '\r' < "$MAP_FILE" | grep -vE '^[[:space:]]*(#|$)' || true)
fi

trim_field() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

REAL_DOCS=$(find Pipeline -name '*.md' -type f ! -path 'Pipeline/README.md' 2>/dev/null | sort || true)

if [ -z "$(printf '%s' "$MAP" | tr -d '[:space:]')" ] && [ -z "$REAL_DOCS" ]; then
  echo "No pipeline docs yet, and .agents/pipeline-map.tsv is empty or absent."
  echo "Adopt the workflow when a code grows too big to hold in context: write-pipeline it,"
  echo "then add a 'code<TAB>doc' line to .agents/pipeline-map.tsv."
  exit 0
fi

echo "=== Pipeline coverage (invariant: every main code has a pipeline) ==="
missing=0
while IFS=$'\t' read -r code doc _rest; do
  code=$(trim_field "$code")
  doc=$(trim_field "$doc")
  [ -z "$code" ] && continue
  cstat="  "; dstat="OK    "
  [ -e "$code" ] || cstat="?!"      # code file missing (map stale)
  [ -e "$doc" ]  || { dstat="MISSING"; missing=$((missing+1)); }
  printf "  [%s] %-40s -> %-40s %s\n" "$cstat" "$code" "$doc" "$dstat"
done <<< "$MAP"

echo ""
echo "=== Orphan pipeline docs (doc present, code not in .agents/pipeline-map.tsv) ==="
comm -23 \
  <(printf '%s\n' "$REAL_DOCS" | sed '/^$/d') \
  <(printf '%s\n' "$MAP" | awk -F'\t' '{gsub(/^[ \t]+|[ \t]+$/, "", $2); if ($2 != "") print $2}' | sort -u) \
  | sed 's/^/  (unmapped) /' || true

echo ""
if [ "$missing" -gt 0 ]; then
  echo "RESULT: $missing main code(s) WITHOUT a pipeline -- run write-pipeline for each."
  exit 1
else
  echo "RESULT: all mapped main codes have a pipeline."
fi
