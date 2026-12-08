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
# and connects the Antigravity plugins (research-core, optional wolfram-overleaf)
# via .agents/plugins.json without copying skill trees into every repo.
# Existing files are never overwritten.

REPO_RAW="https://raw.githubusercontent.com/sattary/antigravity-for-researchers/main"

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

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

core() { # $1 = source rel path, $2 = destination -- never overwrite
    if [ -e "$2" ]; then
        say "  skip $2 (already exists -- not overwriting)"
    else
        fetch "$1" "$2" && say "  ok   $2"
    fi
}

say "== Antigravity research workspace bootstrap =="
say "A few questions; only the relevant project files are scaffolded."
say ""
ask "Project title:";                       TITLE=$ANS
ask "Author name (for the LaTeX documents):"; AUTHOR=$ANS
ask "Numerics engine -- (m)athematica, (p)ython, (b)oth, (n)one:"
case $ANS in
    [Mm]*) NUMERICS=mathematica ;;
    [Pp]*) NUMERICS=python ;;
    [Bb]*) NUMERICS=both ;;
    *)     NUMERICS=none ;;
esac
yesno "Is this paired with a SHARED Overleaf project?" n    && OVERLEAF=1 || OVERLEAF=0
yesno "Do you push to TWO git remotes (e.g. GitHub + institution GitLab)?" n \
                                                            && DUALREMOTE=1 || DUALREMOTE=0
yesno "Large / multi-branch project? (adds bigPicture.tex, strategy-map.md, CHANGELOG.md)" n \
                                                            && BIGPROJECT=1 || BIGPROJECT=0
yesno "Will a SECOND agent (e.g. Claude Code or Codex) also work in this repo? (adds handoff/)" n \
                                                            && TWOAGENTS=1 || TWOAGENTS=0

say ""
say "Core project files:"
mkdir -p .agents audits scripts
core starter/AGENTS.md                    AGENTS.md
core starter/workbook.tex                 workbook.tex
core starter/brief.tex                    brief.tex
core starter/next-session-prompts.md      next-session-prompts.md
core starter/BUGS.md                      BUGS.md
core starter/.gitignore                   .gitignore
core starter/.agents/protected-paths.txt  .agents/protected-paths.txt
core starter/audits/README.md             audits/README.md
core starter/scripts/disk-sweep.sh        scripts/disk-sweep.sh
chmod +x scripts/disk-sweep.sh 2>/dev/null

if [ "$BIGPROJECT" -eq 1 ]; then
    core starter/bigPicture.tex  bigPicture.tex
    core starter/strategy-map.md strategy-map.md
    core starter/CHANGELOG.md    CHANGELOG.md
fi

# Fill placeholders in starter templates.
esc() { printf '%s' "$1" | sed 's/[&\\|]/\\&/g'; }
TITLE_ESC=$(esc "$TITLE")
AUTHOR_ESC=$(esc "$AUTHOR")
for f in workbook.tex brief.tex bigPicture.tex; do
    [ -f "$f" ] || continue
    sed -i.bak "s|\[Project Title\]|$TITLE_ESC|g; s|\[Author Name\]|$AUTHOR_ESC|g" "$f" \
        && rm -f "$f.bak"
done
if [ -f AGENTS.md ] && [ -n "$TITLE" ]; then
    sed -i.bak "s|\[Project Name\]|$TITLE_ESC|g" AGENTS.md && rm -f AGENTS.md.bak
fi

# Optional numerics and Pipeline scaffolding.
if [ "$NUMERICS" != "none" ]; then
    mkdir -p numerics/generated figures/generated Pipeline
    core starter/Pipeline/README.md Pipeline/README.md
    say "  ok   numerics/generated/ and figures/generated/"
fi

case $NUMERICS in mathematica|both)
    mkdir -p .vscode scripts
    core starter/.vscode/settings.json  .vscode/settings.json
    core starter/scripts/wolfram-reap.sh scripts/wolfram-reap.sh
    chmod +x scripts/wolfram-reap.sh 2>/dev/null ;;
esac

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

# Wire Antigravity plugins via .agents/plugins.json.
NEED_WOLFRAM=0
case $NUMERICS in mathematica|both) NEED_WOLFRAM=1 ;; esac
[ "$OVERLEAF" -eq 1 ] && NEED_WOLFRAM=1

if [ "$NEED_WOLFRAM" -eq 1 ]; then
    PLUGINS_LIST='"research-core", "wolfram-overleaf"'
else
    PLUGINS_LIST='"research-core"'
fi

say ""
say "Antigravity plugin wiring:"
if [ -e ".agents/plugins.json" ]; then
    say "  skip .agents/plugins.json (already exists -- not overwriting)"
elif [ -n "$REPO_LOCAL" ]; then
    cat > .agents/plugins.json <<EOF
{
  "entries": [
    {
      "path": "$REPO_LOCAL/plugins",
      "include_only": [$PLUGINS_LIST]
    }
  ]
}
EOF
    say "  ok   .agents/plugins.json -> $REPO_LOCAL/plugins ($PLUGINS_LIST)"
else
    core starter/.agents/plugins.json .agents/plugins.json
    say "  note: update the path in .agents/plugins.json to your local clone of"
    say "        https://github.com/sattary/antigravity-for-researchers (plugins/),"
    say "        or install research-core globally into ~/.gemini/config/plugins/."
fi

if [ ! -d .git ]; then
    say ""
    yesno "This folder is not a git repository -- run git init?" y && git init -q && say "  ok   git init"
fi

say ""
say "Structure is in place. Start an Antigravity session (agy) in this folder"
say "and paste the prompt below with your project description:"
say "--------------------------------------------------------------------------"
say "I set this project up with the Antigravity research bootstrap script, so"
say "the template files and plugins are in place. Read AGENTS.md, workbook.tex,"
say "brief.tex, next-session-prompts.md, and BUGS.md. Replace every bracketed"
say "stub in them with real content from the description below (goal, file map,"
say "conventions, introduction, a real first task in next-session-prompts.md, and"
say "my name plus today's date in the BUGS.md standing rule). Ask rather than"
say "inventing anything you do not know."
say ""
say "Project description:"
say "--------------------------------------------------------------------------"
