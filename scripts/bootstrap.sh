#!/bin/sh
# bootstrap.sh -- interactive setup for the Antigravity research workflow.
#
# Usage (run from the folder you want to set up):
#   sh /path/to/antigravity-for-researchers/scripts/bootstrap.sh
# or without cloning first:
#   curl -fsSL https://raw.githubusercontent.com/sattary/antigravity-for-researchers/main/scripts/bootstrap.sh | sh
#
# Scaffolds lean per-project files (AGENTS.md, workbook.tex, brief.tex,
# next-session-prompts.md, BUGS.md, .agents/protected-paths.txt, audits/, scripts/)
# and connects the Antigravity plugin (research-core) via .agents/plugins.json
# without copying skill trees into every repo. Existing files are never overwritten.

REPO_RAW="https://raw.githubusercontent.com/sattary/antigravity-for-researchers/main"

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

WITH_LIT=0
while [ $# -gt 0 ]; do
    case "$1" in
        --with-lit)
            WITH_LIT=1
            ;;
        -h|--help)
            say "Usage: sh bootstrap.sh [--with-lit] [--help]"
            say "  --with-lit        Enable research-lit alongside research-core in .agents/plugins.json"
            say "  AFR_PLUGIN_DIR    Clone path override when running via curl | sh"
            say "  BOOTSTRAP_STDIN=1 Read prompt answers from stdin for automated runs"
            exit 0
            ;;
        *)
            die "unknown option: $1 (use --help)"
            ;;
    esac
    shift
done

# Prefer the local clone next to this script; fall back to fetching from GitHub.
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" 2>/dev/null && pwd) || SCRIPT_DIR=""
REPO_LOCAL=""
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/../starter/AGENTS.md" ] && [ -f "$SCRIPT_DIR/../plugins/research-core/plugin.json" ]; then
    REPO_LOCAL=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)
fi

# Read from stdin when BOOTSTRAP_STDIN=1 (for automated tests), else /dev/tty when available.
if [ "${BOOTSTRAP_STDIN:-0}" = "1" ]; then
    IN=""
elif ( : </dev/tty ) 2>/dev/null; then
    IN=/dev/tty
else
    IN=""
fi

ask() { # $1 = prompt -> sets ANS
    if [ -n "$IN" ]; then
        printf '%s ' "$1" >/dev/tty
        IFS= read -r ANS <"$IN"
    else
        printf '%s ' "$1"
        IFS= read -r ANS || ANS=""
    fi
}

yesno() { # $1 = prompt, $2 = default y|n -> return 0 for yes
    while :; do
        ask "$1 [$2]"
        [ -z "$ANS" ] && ANS=$2
        case $ANS in [Yy]*) return 0 ;; [Nn]*) return 1 ;; esac
    done
}

fetch() { # $1 = path relative to repo root, $2 = destination
    if [ -n "$REPO_LOCAL" ]; then
        cp "$REPO_LOCAL/$1" "$2" || die "cannot copy $1"
    else
        curl -fsSL "$REPO_RAW/$1" -o "$2" || die "cannot fetch $1 from GitHub"
    fi
}

core() { # $1 = source rel path, $2 = destination -- never overwrite; returns 0 if created, 1 if skipped
    if [ -e "$2" ]; then
        say "  skip $2 (already exists -- not overwriting)"
        return 1
    fi
    fetch "$1" "$2" && say "  ok   $2"
}

say "== Antigravity research workspace bootstrap =="
say "A few questions; only the relevant project files are scaffolded."
say ""
ask "Project title:";                       TITLE=$ANS
ask "Author name (for the LaTeX documents):"; AUTHOR=$ANS
yesno "Does this project run numerical computations (Python/Julia/etc.)?" y && NUMERICS=1 || NUMERICS=0
yesno "Do you push to TWO git remotes (e.g. GitHub + institution GitLab)?" n && DUALREMOTE=1 || DUALREMOTE=0
yesno "Large / multi-branch project? (adds bigPicture.tex, strategy-map.md, CHANGELOG.md)" n && BIGPROJECT=1 || BIGPROJECT=0
yesno "Will a SECOND agent (e.g. Claude Code or Codex) also work in this repo? (adds handoff/)" n && TWOAGENTS=1 || TWOAGENTS=0

say ""
say "Core project files:"
mkdir -p .agents audits scripts
NEW_AGENTS=0
NEW_BUGS=0
NEW_TEX=""
core starter/AGENTS.md AGENTS.md && NEW_AGENTS=1
for t in workbook.tex brief.tex; do
    core "starter/$t" "$t" && NEW_TEX="$NEW_TEX $t"
done
core starter/next-session-prompts.md      next-session-prompts.md
core starter/BUGS.md BUGS.md && NEW_BUGS=1
core starter/.gitignore                   .gitignore
core starter/.agents/protected-paths.txt  .agents/protected-paths.txt
core starter/audits/README.md             audits/README.md
core starter/scripts/disk-sweep.sh        scripts/disk-sweep.sh
chmod +x scripts/disk-sweep.sh 2>/dev/null

if [ "$BIGPROJECT" -eq 1 ]; then
    core starter/bigPicture.tex bigPicture.tex && NEW_TEX="$NEW_TEX bigPicture.tex"
    core starter/strategy-map.md strategy-map.md
    core starter/CHANGELOG.md    CHANGELOG.md
fi

# Escape LaTeX special chars in one pass (via ENVIRON so backslashes are never C-unescaped),
# then sed replacement metacharacters (&, \, |).
sed_esc() { printf '%s' "$1" | sed 's/[&\\|]/\\&/g'; }
tex_esc() {
    S="$1" awk 'BEGIN {
        s = ENVIRON["S"]
        out = ""
        for (i = 1; i <= length(s); i++) {
            c = substr(s, i, 1)
            if (c == "\\") out = out "\\textbackslash{}"
            else if (c ~ /[&%_#${}]/) out = out "\\" c
            else if (c == "^") out = out "\\textasciicircum{}"
            else if (c == "~") out = out "\\textasciitilde{}"
            else out = out c
        }
        printf "%s", out
    }'
}
json_esc() {
    S="$1" awk 'BEGIN {
        s = ENVIRON["S"]
        gsub(/\\/, "\\\\", s)
        gsub(/"/, "\\\"", s)
        printf "%s", s
    }'
}

TITLE_TEX=$(sed_esc "$(tex_esc "$TITLE")")
AUTHOR_TEX=$(sed_esc "$(tex_esc "$AUTHOR")")
TITLE_MD=$(sed_esc "$TITLE")
AUTHOR_MD=$(sed_esc "$AUTHOR")
TODAY=$(date +%Y-%m-%d)

for f in $NEW_TEX; do
    [ -f "$f" ] || continue
    [ -n "$TITLE" ]  && sed -i.bak "s|\[Project Title\]|$TITLE_TEX|g" "$f"   && rm -f "$f.bak"
    [ -n "$AUTHOR" ] && sed -i.bak "s|\[Author Name\]|$AUTHOR_TEX|g" "$f"   && rm -f "$f.bak"
done

if [ "$NEW_AGENTS" -eq 1 ] && [ -f AGENTS.md ]; then
    [ -n "$TITLE" ]  && sed -i.bak "s|\[Project Name\]|$TITLE_MD|g" AGENTS.md && rm -f AGENTS.md.bak
    [ -n "$AUTHOR" ] && sed -i.bak "s|\[Author Name\]|$AUTHOR_MD|g" AGENTS.md && rm -f AGENTS.md.bak
    tmp_agents=$(mktemp)
    NUMERICS="$NUMERICS" BIGPROJECT="$BIGPROJECT" TWOAGENTS="$TWOAGENTS" awk '
        BEGIN { skip = 0; num = ENVIRON["NUMERICS"] + 0; big = ENVIRON["BIGPROJECT"] + 0; two = ENVIRON["TWOAGENTS"] + 0 }
        /^## / {
            skip = 0
            if (two == 0 && $0 ~ /^## Handover to the other agent/) skip = 1
            if (num == 0 && ($0 ~ /^## Numerics/ || $0 ~ /^## Pipeline workflow/)) skip = 1
        }
        skip { next }
        two == 0 && /^- \*\*handoff\/\*\*/ { skip_file = 1; next }
        big == 0 && /^- \*\*bigPicture\.tex/ { skip_file = 1; next }
        num == 0 && /^- \*\*numerics\/\*\*/ { skip_file = 1; next }
        skip_file && /^  / { next }
        { skip_file = 0; if (big == 0) gsub(/ \/ `CHANGELOG\.md`/, ""); print }
    ' AGENTS.md > "$tmp_agents" && mv "$tmp_agents" AGENTS.md
fi

if [ "$NEW_BUGS" -eq 1 ] && [ -f BUGS.md ]; then
    [ -n "$AUTHOR" ] && sed -i.bak "s|\[Author Name\]|$AUTHOR_MD|g" BUGS.md && rm -f BUGS.md.bak
    sed -i.bak "s|\[DATE\]|$TODAY|g" BUGS.md && rm -f BUGS.md.bak
fi

# Optional numerics and Pipeline scaffolding.
if [ "$NUMERICS" -eq 1 ]; then
    mkdir -p numerics/generated figures/generated Pipeline
    core starter/Pipeline/README.md Pipeline/README.md
    say "  ok   numerics/generated/ and figures/generated/"
fi

if [ "$DUALREMOTE" -eq 1 ]; then
    mkdir -p scripts
    core starter/scripts/git-push-both.sh scripts/git-push-both.sh
    chmod +x scripts/git-push-both.sh 2>/dev/null
fi

if [ "$TWOAGENTS" -eq 1 ]; then
    mkdir -p handoff/msgs handoff/archive
    [ -e handoff/msgs/.gitkeep ]    || : > handoff/msgs/.gitkeep
    [ -e handoff/archive/.gitkeep ] || : > handoff/archive/.gitkeep
    core starter/handoff/README.md handoff/README.md
    core starter/handoff/INBOX.md  handoff/INBOX.md
    core starter/handoff/hx.sh     handoff/hx.sh
    chmod +x handoff/hx.sh 2>/dev/null
fi

# Wire Antigravity research-core plugin via .agents/plugins.json.
say ""
say "Antigravity plugin wiring:"
PLUGIN_ROOT=""
if [ -n "$REPO_LOCAL" ]; then
    PLUGIN_ROOT="$REPO_LOCAL/plugins"
fi
if [ -e ".agents/plugins.json" ]; then
    say "  skip .agents/plugins.json (already exists -- not overwriting)"
else
    if [ -z "$PLUGIN_ROOT" ] && command -v git >/dev/null 2>&1; then
        PLUGIN_CLONE="${AFR_PLUGIN_DIR:-$HOME/.local/share/antigravity-for-researchers}"
        if [ -d "$PLUGIN_CLONE/plugins/research-core" ]; then
            PLUGIN_ROOT="$PLUGIN_CLONE/plugins"
        else
            mkdir -p "$(dirname "$PLUGIN_CLONE")"
            if git clone --depth 1 https://github.com/sattary/antigravity-for-researchers.git "$PLUGIN_CLONE" >/dev/null 2>&1; then
                PLUGIN_ROOT="$PLUGIN_CLONE/plugins"
            fi
        fi
    fi

    INCLUDE_ONLY='"research-core"'
    PACK_LABEL='research-core'
    if [ "$NUMERICS" -eq 1 ]; then
        INCLUDE_ONLY="$INCLUDE_ONLY, \"research-experiments\""
        PACK_LABEL="$PACK_LABEL, research-experiments"
    fi
    if [ "$WITH_LIT" -eq 1 ]; then
        INCLUDE_ONLY="$INCLUDE_ONLY, \"research-lit\""
        PACK_LABEL="$PACK_LABEL, research-lit"
    fi

    if [ -n "$PLUGIN_ROOT" ]; then
        PLUGIN_ROOT_JSON=$(json_esc "$PLUGIN_ROOT")
        cat > .agents/plugins.json <<EOF
{
  "entries": [
    {
      "path": "$PLUGIN_ROOT_JSON",
      "include_only": [$INCLUDE_ONLY]
    }
  ]
}
EOF
        say "  ok   .agents/plugins.json -> $PLUGIN_ROOT ($PACK_LABEL)"
    else
        cat > .agents/plugins.json <<EOF
{
  "entries": [
    {
      "path": "/path/to/antigravity-for-researchers/plugins",
      "include_only": [$INCLUDE_ONLY]
    }
  ]
}
EOF
        say "  ok   .agents/plugins.json ($PACK_LABEL)"
        say "  note: update the path in .agents/plugins.json to your local clone of"
        say "        https://github.com/sattary/antigravity-for-researchers (plugins/),"
        say "        or install research-core globally into ~/.gemini/config/plugins/."
    fi
fi

if [ ! -d .git ]; then
    say ""
    yesno "This folder is not a git repository -- run git init?" y && git init -q && say "  ok   git init"
fi

EXTRA_FILES=""
[ "$BIGPROJECT" -eq 1 ] && EXTRA_FILES="bigPicture.tex, strategy-map.md, "

if [ "$WITH_LIT" -eq 0 ]; then
    say ""
    say "Tip: enable literature and citation audits later with:"
    say "  python3 ${PLUGIN_ROOT:-/path/to/antigravity-for-researchers/plugins}/research-core/scripts/doctor.py --enable-pack research-lit"
fi

say ""
say "Structure is in place. Start an Antigravity session (agy) in this folder"
say "and paste the prompt below with your project description:"
say "--------------------------------------------------------------------------"
say "I set this project up with the Antigravity research bootstrap script, so"
say "the template files and plugins are in place. Read AGENTS.md, workbook.tex,"
say "brief.tex, ${EXTRA_FILES}next-session-prompts.md, and BUGS.md. Replace every remaining"
say "bracketed stub with real content from the description below (goal, file map,"
say "conventions, introduction, and a real first task in next-session-prompts.md)."
say "Ask rather than inventing anything you do not know."
say ""
say "Project description:"
say "--------------------------------------------------------------------------"
