#!/bin/sh
# bootstrap.sh -- interactive setup for the Antigravity research workflow.
#
# Usage (run from the folder you want to set up):
#   sh /path/to/antigravity-for-researchers/scripts/bootstrap.sh
# or without cloning first:
#   curl -fsSL https://raw.githubusercontent.com/sattary/antigravity-for-researchers/main/scripts/bootstrap.sh | sh
#
# Scaffolds lean per-project files (AGENTS.md, workbook.md, brief.md, or the
# LaTeX workbook.tex and brief.tex, next-session-prompts.md, BUGS.md,
# .agents/protected-paths.txt, audits/, scripts/) and connects the Antigravity
# plugins (research-core, optional research-experiments and research-lit). By
# default the shared plugin path is merged into ~/.gemini/config/plugins.json.
# --vendor copies selected packs into .agents/plugins/ and writes a
# workspace-relative .agents/plugins.json. Existing files are never overwritten.

REPO_RAW="https://raw.githubusercontent.com/sattary/antigravity-for-researchers/main"

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

WITH_LIT=0
VENDOR=0
PROFILE="latex"
while [ $# -gt 0 ]; do
    case "$1" in
        --with-lit)
            WITH_LIT=1
            ;;
        --vendor)
            VENDOR=1
            ;;
        --profile)
            [ $# -ge 2 ] || die "--profile requires a value (latex or python-ml)"
            PROFILE=$2
            shift
            ;;
        --profile=*)
            PROFILE=${1#--profile=}
            ;;
        -h|--help)
            say "Usage: bootstrap.sh [--profile latex|python-ml] [--with-lit] [--vendor] [--help]"
            say "  --profile <name>  Project profile: latex (default) or python-ml"
            say "  --with-lit        Enable research-lit alongside research-core"
            say "  --vendor          Copy plugins into .agents/plugins/ and write"
            say "                    .agents/plugins.json"
            say "  (default)         Register plugins in ~/.gemini/config/plugins.json"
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

case "$PROFILE" in
    latex|python-ml)
        ;;
    *)
        die "unknown profile: $PROFILE (use latex or python-ml)"
        ;;
esac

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

TMP_PATH=""
TMP_FILES=""
cleanup() {
    if [ -n "$TMP_FILES" ]; then
        printf '%s' "$TMP_FILES" | while IFS= read -r tmp_file; do
            [ -n "$tmp_file" ] && rm -f "$tmp_file"
        done
    fi
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

new_tmp() {
    TMP_PATH=$(mktemp "${TMPDIR:-/tmp}/afr.XXXXXX") || die "cannot create temporary file"
    TMP_FILES="${TMP_FILES}${TMP_PATH}
"
}

fetch() { # $1 = path relative to repo root, $2 = destination
    if [ -n "$REPO_LOCAL" ]; then
        cp "$REPO_LOCAL/$1" "$2" || die "cannot copy $1"
    else
        new_tmp
        curl -fsSL "$REPO_RAW/$1" -o "$TMP_PATH" || die "cannot fetch $1 from GitHub"
        [ -s "$TMP_PATH" ] || die "empty download for $1 from GitHub"
        mv -f "$TMP_PATH" "$2" || die "cannot install $1"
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
AUTHOR_PROMPT="Author name (for the LaTeX documents):"
BIG_PROMPT="Large / multi-branch project? (adds bigPicture.tex, strategy-map.md, CHANGELOG.md)"
if [ "$PROFILE" = "python-ml" ]; then
    AUTHOR_PROMPT="Author name:"
    BIG_PROMPT="Large / multi-branch project? (adds strategy-map.md, CHANGELOG.md)"
fi
ask "Project title:";                       TITLE=$ANS
ask "$AUTHOR_PROMPT";                       AUTHOR=$ANS
yesno "Does this project run numerical computations (Python/Julia/etc.)?" y && NUMERICS=1 || NUMERICS=0
yesno "Do you push to TWO git remotes (e.g. GitHub + institution GitLab)?" n && DUALREMOTE=1 || DUALREMOTE=0
yesno "$BIG_PROMPT" n && BIGPROJECT=1 || BIGPROJECT=0
yesno "Will a SECOND agent (e.g. Claude Code or Codex) also work in this repo? (adds handoff/)" n && TWOAGENTS=1 || TWOAGENTS=0

say ""
say "Core project files:"
mkdir -p .agents audits scripts
NEW_AGENTS=0
NEW_BUGS=0
NEW_TEX=""
NEW_MD=""
if [ "$PROFILE" = "python-ml" ]; then
    mkdir -p src/project tests
    core starter/python-ml/AGENTS.md AGENTS.md && NEW_AGENTS=1
    for t in workbook.md brief.md; do
        core "starter/python-ml/$t" "$t" && NEW_MD="$NEW_MD $t"
    done
    core starter/python-ml/next-session-prompts.md next-session-prompts.md \
        && NEW_MD="$NEW_MD next-session-prompts.md"
    core starter/python-ml/pyproject.toml pyproject.toml
    core starter/python-ml/src/project/__init__.py src/project/__init__.py
    core starter/python-ml/tests/test_smoke.py tests/test_smoke.py
else
    core starter/AGENTS.md AGENTS.md && NEW_AGENTS=1
    for t in workbook.tex brief.tex; do
        core "starter/$t" "$t" && NEW_TEX="$NEW_TEX $t"
    done
    core starter/next-session-prompts.md      next-session-prompts.md
fi
core starter/BUGS.md BUGS.md && NEW_BUGS=1
core starter/.gitignore                   .gitignore
core starter/.agents/protected-paths.txt  .agents/protected-paths.txt
core starter/audits/README.md             audits/README.md
core starter/scripts/disk-sweep.sh        scripts/disk-sweep.sh
chmod +x scripts/disk-sweep.sh 2>/dev/null

if [ "$BIGPROJECT" -eq 1 ]; then
    if [ "$PROFILE" = "latex" ]; then
        core starter/bigPicture.tex bigPicture.tex && NEW_TEX="$NEW_TEX bigPicture.tex"
    fi
    if core starter/strategy-map.md strategy-map.md; then
        if [ "$PROFILE" = "python-ml" ]; then
            NEW_MD="$NEW_MD strategy-map.md"
        fi
    fi
    if core starter/CHANGELOG.md CHANGELOG.md; then
        if [ "$PROFILE" = "python-ml" ]; then
            NEW_MD="$NEW_MD CHANGELOG.md"
        fi
    fi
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

for f in $NEW_MD; do
    [ -f "$f" ] || continue
    if [ -n "$TITLE" ]; then
        sed -i.bak "s|\[Project Title\]|$TITLE_MD|g" "$f" && rm -f "$f.bak"
        sed -i.bak "s|\[Project Name\]|$TITLE_MD|g" "$f" && rm -f "$f.bak"
    fi
    [ -n "$AUTHOR" ] && sed -i.bak "s|\[Author Name\]|$AUTHOR_MD|g" "$f" && rm -f "$f.bak"
done

if [ "$NEW_AGENTS" -eq 1 ] && [ -f AGENTS.md ]; then
    [ -n "$TITLE" ]  && sed -i.bak "s|\[Project Name\]|$TITLE_MD|g" AGENTS.md && rm -f AGENTS.md.bak
    [ -n "$AUTHOR" ] && sed -i.bak "s|\[Author Name\]|$AUTHOR_MD|g" AGENTS.md && rm -f AGENTS.md.bak
    new_tmp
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
        big == 0 && /^- \*\*strategy-map\.md/ { skip_file = 1; next }
        big == 0 && /^- \*\*CHANGELOG\.md/ { skip_file = 1; next }
        num == 0 && /^- \*\*numerics\/\*\*/ { skip_file = 1; next }
        skip_file && /^  / { next }
        { skip_file = 0; if (big == 0) gsub(/ \/ `CHANGELOG\.md`/, ""); print }
    ' AGENTS.md > "$TMP_PATH" && mv "$TMP_PATH" AGENTS.md
fi

if [ "$NEW_BUGS" -eq 1 ] && [ -f BUGS.md ]; then
    [ -n "$AUTHOR" ] && sed -i.bak "s|\[Author Name\]|$AUTHOR_MD|g" BUGS.md && rm -f BUGS.md.bak
    sed -i.bak "s|\[DATE\]|$TODAY|g" BUGS.md && rm -f BUGS.md.bak
fi

# Optional numerics and Pipeline scaffolding.
if [ "$NUMERICS" -eq 1 ]; then
    mkdir -p numerics/generated figures/generated Pipeline
    core starter/numerics/README.md numerics/README.md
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

# Wire Antigravity plugins globally by default, or vendor them into the workspace.
register_global_plugin() { # $1 = plugins path, $2 = comma-separated packs
    [ -n "${HOME:-}" ] || die "HOME must be set to register plugins globally"
    config_dir="$HOME/.gemini/config"
    config_path="$config_dir/plugins.json"
    mkdir -p "$config_dir" || die "cannot create $config_dir"
    command -v python3 >/dev/null 2>&1 || die "python3 is required to update $config_path"
    python3 - "$config_path" "$1" "$2" <<'PY' || die "failed to update $config_path"
import json
import os
from pathlib import Path
import sys
import tempfile

config_path = Path(sys.argv[1])
plugin_path = sys.argv[2]
packs = [p.strip() for p in sys.argv[3].split(",") if p.strip()]
if config_path.exists():
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise SystemExit(f"invalid JSON in {config_path}: {exc}")
else:
    data = {}
if not isinstance(data, dict):
    raise SystemExit(f"invalid config in {config_path}: expected a JSON object")
entries = data.get("entries", [])
if not isinstance(entries, list):
    raise SystemExit(f"invalid config in {config_path}: entries must be a list")
norm_plugin = os.path.normpath(os.path.expanduser(plugin_path))
matched = False
for entry in entries:
    if not isinstance(entry, dict):
        continue
    raw = entry.get("path")
    if isinstance(raw, str) and os.path.normpath(os.path.expanduser(raw)) == norm_plugin:
        entry["include_only"] = packs
        matched = True
        break
if not matched:
    entries.append({"path": plugin_path, "include_only": packs})
data["entries"] = entries
config_path.parent.mkdir(parents=True, exist_ok=True)
fd, tmp_name = tempfile.mkstemp(
    prefix=f".{config_path.name}.",
    suffix=".tmp",
    dir=str(config_path.parent),
)
try:
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    if config_path.exists():
        os.chmod(tmp_name, config_path.stat().st_mode & 0o777)
    else:
        os.chmod(tmp_name, 0o600)
    os.replace(tmp_name, config_path)
except Exception:
    if os.path.exists(tmp_name):
        os.unlink(tmp_name)
    raise
PY
}

copy_selected_plugins() { # $1 = plugins path, $2 = comma-separated packs
    mkdir -p .agents/plugins || die "cannot create .agents/plugins"
    for pack in $(printf '%s' "$2" | tr ',' ' '); do
        src="$1/$pack"
        dest=".agents/plugins/$pack"
        [ -d "$src" ] || die "plugin pack not found: $src"
        if [ -e "$dest" ] || [ -L "$dest" ]; then
            say "  skip $dest (already exists -- not overwriting)"
            continue
        fi
        cp -R "$src" "$dest" || die "cannot copy $src"
        say "  ok   $dest"
    done
}

write_vendor_plugin_config() { # $1 = comma-separated packs
    if [ -e ".agents/plugins.json" ] || [ -L ".agents/plugins.json" ]; then
        say "  skip .agents/plugins.json (already exists -- not overwriting)"
        return 0
    fi
    include_json=""
    for pack in $(printf '%s' "$1" | tr ',' ' '); do
        if [ -n "$include_json" ]; then
            include_json="$include_json, \"$pack\""
        else
            include_json="\"$pack\""
        fi
    done
    cat > .agents/plugins.json <<EOF
{
  "entries": [
    {
      "path": ".agents/plugins",
      "include_only": [$include_json]
    }
  ]
}
EOF
}

say ""
say "Antigravity plugin wiring:"
PLUGIN_ROOT=""
if [ -n "$REPO_LOCAL" ]; then
    PLUGIN_ROOT="$REPO_LOCAL/plugins"
fi
if [ -z "$PLUGIN_ROOT" ] && command -v git >/dev/null 2>&1; then
    PLUGIN_CLONE="${AFR_PLUGIN_DIR:-$HOME/.local/share/antigravity-for-researchers}"
    if [ -d "$PLUGIN_CLONE/plugins/research-core" ]; then
        PLUGIN_ROOT="$PLUGIN_CLONE/plugins"
    else
        mkdir -p "$(dirname "$PLUGIN_CLONE")"
        if git clone --depth 1 \
            https://github.com/sattary/antigravity-for-researchers.git \
            "$PLUGIN_CLONE" >/dev/null 2>&1; then
            PLUGIN_ROOT="$PLUGIN_CLONE/plugins"
        fi
    fi
fi

INCLUDE_CSV="research-core"
PACK_LABEL="research-core"
if [ "$NUMERICS" -eq 1 ]; then
    INCLUDE_CSV="$INCLUDE_CSV,research-experiments"
    PACK_LABEL="$PACK_LABEL, research-experiments"
fi
if [ "$WITH_LIT" -eq 1 ]; then
    INCLUDE_CSV="$INCLUDE_CSV,research-lit"
    PACK_LABEL="$PACK_LABEL, research-lit"
fi

if [ "$VENDOR" -eq 1 ]; then
    if [ -e ".agents/plugins.json" ] || [ -L ".agents/plugins.json" ]; then
        say "  skip .agents/plugins.json (already exists -- not overwriting)"
    elif [ -z "$PLUGIN_ROOT" ]; then
        say "  ERROR: cannot locate plugins to vendor" >&2
        say "         set AFR_PLUGIN_DIR or clone the repository" >&2
    else
        copy_selected_plugins "$PLUGIN_ROOT" "$INCLUDE_CSV"
        write_vendor_plugin_config "$INCLUDE_CSV"
        say "  ok   .agents/plugins.json -> .agents/plugins ($PACK_LABEL)"
    fi
else
    if [ -n "$PLUGIN_ROOT" ]; then
        register_global_plugin "$PLUGIN_ROOT" "$INCLUDE_CSV"
        say "  ok   ~/.gemini/config/plugins.json -> $PLUGIN_ROOT ($PACK_LABEL)"
        if [ -e ".agents/plugins.json" ] || [ -L ".agents/plugins.json" ]; then
            say "  note existing .agents/plugins.json left unchanged"
            say "       (use --vendor for a workspace-local config)"
        fi
    else
        say "  WARNING: could not locate or clone the plugins directory." >&2
        say "  Clone https://github.com/sattary/antigravity-for-researchers and re-run with" >&2
        say "  AFR_PLUGIN_DIR set, or use --vendor after cloning." >&2
    fi
fi

if [ ! -d .git ]; then
    say ""
    yesno "This folder is not a git repository -- run git init?" y && git init -q && say "  ok   git init"
fi

if [ "$PROFILE" = "python-ml" ]; then
    WORKBOOK_FILE="workbook.md"
    BRIEF_FILE="brief.md"
    EXTRA_FILES=""
    [ "$BIGPROJECT" -eq 1 ] && EXTRA_FILES="strategy-map.md, CHANGELOG.md, "
else
    WORKBOOK_FILE="workbook.tex"
    BRIEF_FILE="brief.tex"
    EXTRA_FILES=""
    [ "$BIGPROJECT" -eq 1 ] && EXTRA_FILES="bigPicture.tex, strategy-map.md, "
fi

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
say "the template files and plugins are in place. Read AGENTS.md, ${WORKBOOK_FILE},"
say "${BRIEF_FILE}, ${EXTRA_FILES}next-session-prompts.md, and BUGS.md. Replace every remaining"
say "bracketed stub with real content from the description below (goal, file map,"
say "conventions, introduction, and a real first task in next-session-prompts.md)."
say "Ask rather than inventing anything you do not know."
say ""
say "Project description:"
say "--------------------------------------------------------------------------"
