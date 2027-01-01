# Antigravity for Researchers

A research workflow toolkit and plugin suite for Google Antigravity (`agy` CLI, IDE, and Antigravity 2.0), adapted from [Mexregkan/claude-for-researchers](https://github.com/Mexregkan/claude-for-researchers) under the [MIT License](LICENSE).

## Architecture

Instead of copying skills and hooks into every research repository, this port separates shared automation from per-project living records:

- **`plugins/research-core/`**: Shared Antigravity plugin containing lifecycle hooks
  (`hooks.json`), workflows (`workflows/`), `doctor.py`, shared publication style assets
  (`assets/publication-style/`), and 21 core research skills (`skills/`). Updates in one
  place propagate to every project that links it.
- **`plugins/research-experiments/`**: Opt-in companion plugin (automatically added to `include_only` by `bootstrap.sh` when numerical computation is enabled) with stdlib run provenance tracking (`run_logged.py`), LaTeX figure staleness checking (`check_figures.py`), and 3 experiment skills (`run-experiment`, `check-figures`, `experiment-gate`).
- **`plugins/research-lit/`**: Opt-in companion plugin (enabled by adding `"research-lit"` to `.agents/plugins.json` `include_only`) with hardened offline BibTeX and LaTeX consistency checking (`check_bib.py`: macros, `\includeonly`, recursive discovery, duplicate canonical DOI/arXiv detection, parse errors), deterministic citation and retraction verification (`verify_refs.py`), citation auditing (`workflows/audit_citations.py`), and 2 literature skills (`audit-citations`, `ingest-paper`).
- **`starter/`**: Lean per-project files (`AGENTS.md`, `workbook.tex`, `brief.tex`,
  `workbook.md`, `brief.md`, `next-session-prompts.md`, `BUGS.md`,
  `.agents/protected-paths.txt`, `.agents/plugins.json`, `Pipeline/README.md`,
  `audits/README.md`, `scripts/disk-sweep.sh`), plus optional large-project templates
  (`bigPicture.tex`, `strategy-map.md`, `CHANGELOG.md`), `handoff/`, and
  `scripts/git-push-both.sh`. The `starter/python-ml/` variant adds `pyproject.toml`,
  `src/project/__init__.py`, and `tests/test_smoke.py` for Markdown-based projects.

## Quick start

1. Clone this repository:

```bash
git clone https://github.com/sattary/antigravity-for-researchers.git
```

2. Run `scripts/bootstrap.sh` inside a new or existing research directory:

```bash
sh /path/to/antigravity-for-researchers/scripts/bootstrap.sh
```

Pass `--with-lit` during bootstrap to enable `research-lit` at setup time:

```bash
sh /path/to/antigravity-for-researchers/scripts/bootstrap.sh --with-lit
```

Use `--profile python-ml` for a Python or machine-learning project that does not
need LaTeX documents. It scaffolds Markdown working records (`workbook.md`,
`brief.md`), `pyproject.toml`, `src/project/`, and `tests/test_smoke.py` instead of
`workbook.tex` and `brief.tex`. The default profile is `latex`:

```bash
sh /path/to/antigravity-for-researchers/scripts/bootstrap.sh --profile python-ml
```

By default, `bootstrap.sh` registers the selected plugin packs in
`~/.gemini/config/plugins.json` with an `include_only` list (`research-core`, plus
`research-experiments` when numerics is enabled, plus `research-lit` with
`--with-lit`). Pass `--vendor` to copy the selected packs into `.agents/plugins/`
and write a workspace-local `.agents/plugins.json` instead. When run via
`curl | sh`, it clones into `~/.local/share/antigravity-for-researchers`
(overridable via `AFR_PLUGIN_DIR`).

`research-experiments` and `research-lit` are optional packs controlled by
`include_only` in `.agents/plugins.json` or `~/.gemini/config/plugins.json`, or by
a global disable entry in the Antigravity config. Do not add `"disabled": true` to
`plugins/research-experiments/plugin.json` or `plugins/research-lit/plugin.json`.
Keep those plugin manifests unchanged and select packs through config.

3. Launch `agy` in the project directory and paste the Session 1 initialization prompt
   printed by the script to replace bracketed stubs in `AGENTS.md`, `workbook.tex` or
   `workbook.md`, `brief.tex` or `brief.md`, `next-session-prompts.md`, and `BUGS.md`.

## Core workflow

- **`AGENTS.md`**: Project snapshot (goal, file map, conventions, current status, and research-claim rules), kept under Antigravity's 24 KB per-file rule cap.
- **`workbook.tex` and `brief.tex`**: Full derivation journal (`workbook.tex`, navigated via `grep` and targeted reads) paired with a short result reference (`brief.tex`, updated via the `sync-brief` skill). Both compile cleanly out of the box with `latexrun --latex-cmd=lualatex`.
- **`bigPicture.tex`, `strategy-map.md`, and `CHANGELOG.md`**: Optional templates for large multi-branch projects (5-minute overview, ordered research strategies with stop rules, and dated result log).
- **`next-session-prompts.md`**: Top section holds self-contained prompts for the next task; bottom section holds the dated DONE log.
- **`BUGS.md`**: Lean recurring-mistake checklist (`symptom -> cause -> guard`), read before writing or editing computation code.
- **`Pipeline/`**: Living code maps for large notebooks or multi-pass engines (`write-pipeline`, `check-pipeline`, and `apply-pipeline` skills), tracked per project in `.agents/pipeline-map.tsv` (`code<TAB>doc`).
- **`handoff/`**: Optional multi-agent mailbox (`hx.sh`, `INBOX.md`) supporting `antigravity`, `claude`, and `codex` identities.
- **`scripts/disk-sweep.sh` and `scripts/git-push-both.sh`**: Per-project cleanup for gitignored LaTeX/numerics artifacts (dry-run by default) and optional dual-remote push helper.
- **Publication workflow**: `statistical-audit` before empirical claims, `claim-audit`
  before prose, `publication-figures` and `publication-schematics` for styled artwork,
  `manuscript-writing` for section contracts and claim-evidence maps, `academic-prose`
  for AI-pattern removal without changing claims, and `peer-review-rebuttal` for
  referee reports and point-by-point response letters.
- **Python/ML profile**: `workbook.md` and `brief.md` replace the LaTeX working
  records for Markdown-based projects and ship with `pyproject.toml`, `src/project/`,
  and `tests/test_smoke.py`.

## Hooks and safety

`plugins/research-core/hooks.json` enforces five lifecycle hooks:

1. **`session-brief` (`SessionStart`)**: Injects one compact workspace brief (git branch and dirty count, next task heading from `next-session-prompts.md`, `OPEN` handoff rows for `antigravity`, pipeline map status, and `AGENTS.md` size warning) when starting in a research repo.
2. **`safety-guard` (`PreToolUse`)**: Parses shell commands with `shlex` (ignoring quoted commit messages and `echo` strings, while checking `$(...)`, backticks, and `sh -c`/`bash -c`) to prompt with `force_ask` on destructive or bulk commands (`rm`, `mv`, `rmdir`, `git reset --hard`, `git push --force`, `git add .`, `git add ./`) and returns `deny` on `write_file`, `edit_file`, or unquoted shell redirections targeting globs in `.agents/protected-paths.txt`.
3. **`pipeline-guard` (`PostToolUse` + `PreInvocation`)**: Records `write_file`/`edit_file` edits to `Pipeline/*.md` (excluding `Pipeline/README.md`) or watched code directories (`numerics/` by default, configurable via `.agents/pipeline-dirs.txt`) into scratch state on `PostToolUse`, then injects a `systemMessage` reminder on the next `PreInvocation`.
4. **`context-checkpoint` (`PreInvocation`)**: Fires a debounced `systemMessage` reminder every `AGY_CHECKPOINT_STEPS` steps (default `80`) to run the `session-checkpoint` skill before `/compact`.
5. **`promise-checker` (`Stop`)**: Reads `transcriptPath` JSONL for the latest turn, catches performative persistence phrases when no write tool or mutating shell command (including file redirections or file-writing Python one-liners) ran, checks `handoff/hx.sh lint` if present, and guards on `continuationActive` to prevent loops.

Hooks that inject a `systemMessage` (`session-brief`, `context-checkpoint`, and
`pipeline-guard`) also attach optional `metadata.user_markdown` for a concise
user-facing rendering. The model-facing `systemMessage` text is unchanged.

## Research skills and Antigravity integrations

- **Rigor and auditing**: `simple-case-gate`, `claim-audit`, `doc-audit`, `reality-check`, `cross-validate`, and `round-planner` skills. Load-bearing audits spawn isolated read-only Antigravity subagents (`EnableWriteTools: false`, `Model: "pro"`, or `research`) with zero session narrative, or fan out via `run_workflow` scripts (`plugins/research-core/workflows/audit_claim.py` and `plugins/research-core/workflows/audit_doc.py`).
- **LaTeX, Overleaf, and continuity**: `latex-compile` (prefers `latexrun --latex-cmd=lualatex` with fresh `pdflatex` fallback), `sync-brief`, `overleaf-sync` (optional `Overleaf/` git sync), `session-checkpoint` (run before `/compact`), and `safe-commit` (enforces explicit staging and branch protection).
- **Publication and statistics**: `publication-figures` builds matplotlib figures
  through `figure_style.py` with shared publication style and lints scripts with
  `check_figure_style.py`. `publication-schematics` authors TikZ or SVG diagrams
  against `afr-schematic.tex` and lints source and exported PDFs with
  `check_schematic_style.py`. `statistical-audit` audits design, uncertainty,
  multiplicity, and robustness and includes a preregistration template.
  `academic-prose` removes AI writing patterns (ideas adapted from MIT-licensed
  `conorbronsdon/avoid-ai-writing`) without changing claims. `manuscript-writing`
  turns verified claims into a submission package, and `peer-review-rebuttal`
  handles referee reports and point-by-point responses.
- **Shared publication style**: `plugins/research-core/assets/publication-style/afr-style.json`,
  `plugins/research-core/assets/publication-style/afr-schematic.tex`, and
  `plugins/research-core/skills/publication-figures/assets/afr-publication.mplstyle`
  define widths, palette, and typography. `tests/test_publication_style.py` checks
  style parity and WCAG contrast for every palette color.
- **Citations**: `verify_refs.py` verifies DOI, arXiv, and title metadata against Crossref, OpenAlex, and Semantic Scholar with 2-of-3 consensus, retraction detection, per-URL caching, and offline mode. `audit_citations.py` runs deterministic BibTeX and reference verification before LLM claim-grounding workers, which use `citation-checker`, `literature-search-openalex`, or `literature-search-arxiv` when available and otherwise `search_web` across two independent databases.
- **Built-in Antigravity commands**: Use `/plan` before multi-file changes, `/compact` after running `session-checkpoint`, and `/schedule` for recurring background tasks.

## Choosing the right skill

Skills are split by invocation mode to keep always-loaded context lean: **auto** skills stay discoverable so the agent or other skills can trigger them on demand, while **manual** skills set `disable-model-invocation: true` (zero per-turn context load; invoke explicitly with `/skill-name`).

| Cluster | Situation | Skill | Mode | Pack |
|---|---|---|---|---|
| Verification | Gate a new ansatz or identity on the simplest case | `simple-case-gate` | auto | `research-core` |
| Verification | Audit what a passing script actually proved | `claim-audit` | auto | `research-core` |
| Verification | Audit a paper, workbook, brief, or `AGENTS.md` | `doc-audit` | auto | `research-core` |
| Verification | Re-derive a result that shifted after pushback | `reality-check` | auto | `research-core` |
| Verification | Format a claim for a second model CLI or subagent | `cross-validate` | manual | `research-core` |
| Verification | Check whether recent rounds made progress | `round-planner` | manual | `research-core` |
| Pipeline | Create or rewrite a `Pipeline/` code map | `write-pipeline` | manual | `research-core` |
| Pipeline | Check a `Pipeline/` doc against code (read-only) | `check-pipeline` | auto | `research-core` |
| Pipeline | Edit source code from a `Pipeline/` doc or audit | `apply-pipeline` | manual | `research-core` |
| Citations | Verify one paper before adding a citation | `verify-citation` | auto | `research-core` |
| Citations | Verify one paper, append BibTeX, and distill notes | `ingest-paper` | manual | `research-lit` |
| Citations | Audit all LaTeX citations and claims in parallel | `audit-citations` | auto | `research-lit` |
| Experiments | Run code and log SHA, seed, diff, and outputs | `run-experiment` | auto | `research-experiments` |
| Experiments | Check physical, mathematical, or convergence gates | `experiment-gate` | auto | `research-experiments` |
| Experiments | Check LaTeX figures for staleness or hash mismatch | `check-figures` | auto | `research-experiments` |
| LaTeX & Sync | Compile `.tex` and fix errors and layout warnings | `latex-compile` | auto | `research-core` |
| LaTeX & Sync | Sync settled results from `workbook.tex` to `brief.tex` | `sync-brief` | auto | `research-core` |
| LaTeX & Sync | Sync a local `Overleaf/` git clone safely | `overleaf-sync` | manual | `research-core` |
| Continuity | Snapshot session state before `/compact` or ending | `session-checkpoint` | auto | `research-core` |
| Continuity | Stage explicit files and commit on a research branch | `safe-commit` | manual | `research-core` |
| Publication | Draft a manuscript from verified claims | `manuscript-writing` | manual | `research-core` |
| Publication | Remove AI tells and polish academic prose | `academic-prose` | auto | `research-core` |
| Publication | Build and lint styled matplotlib figures | `publication-figures` | auto | `research-core` |
| Publication | Draw and lint TikZ or SVG schematics | `publication-schematics` | auto | `research-core` |
| Review | Write referee reports and response letters | `peer-review-rebuttal` | manual | `research-core` |
| Statistics | Audit design, uncertainty, and robustness | `statistical-audit` | auto | `research-core` |

## Recommended companion plugins and skills

These external projects are not vendored here and are not required. They
complement the built-in packs when a project needs deeper domain coverage:

| Project | Focus |
|---|---|
| [science-skills](https://github.com/google-deepmind/science-skills) | Science workflows |
| [opentikz](https://github.com/opentikz/opentikz) | TikZ drawing and review |
| [Icarus-Figures](https://github.com/TAO-QKV/Icarus-Figures) | Publication figure checks |
| [drawio-skills](https://github.com/bahayonghang/drawio-skills) | Drawio diagrams and review |
| [RigorPilot-Skills](https://github.com/lllllllama/RigorPilot-Skills) | Rigor checklist skills |
| [rseng-agent-skills](https://github.com/fdiblen/rseng-agent-skills) | Research software skills |

## Running helper linters manually

From your project root, run the plugin helpers using the clone path recorded in `.agents/plugins.json`:

```bash
python3 /path/to/antigravity-for-researchers/plugins/research-core/scripts/doctor.py
python3 /path/to/antigravity-for-researchers/plugins/research-core/scripts/doctor.py --enable-pack research-lit
python3 /path/to/antigravity-for-researchers/plugins/research-core/scripts/doctor.py --disable-pack research-lit
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/run_logged.py --tail 10
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/run_logged.py --find figures/generated/fig1.pdf
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/check_figures.py .
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/check_figures.py . --allow-empty
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/claim_manifest.py --verify
python3 /path/to/antigravity-for-researchers/plugins/research-lit/scripts/check_bib.py .
python3 /path/to/antigravity-for-researchers/plugins/research-lit/scripts/verify_refs.py --bib refs.bib --json --strict
python3 /path/to/antigravity-for-researchers/plugins/research-lit/scripts/verify_refs.py --doi 10.xxxx/... --json --offline
bash /path/to/antigravity-for-researchers/plugins/research-core/skills/doc-audit/doc_lint.sh <file>
bash /path/to/antigravity-for-researchers/plugins/research-core/skills/doc-audit/doc_lint.sh <file> --manifest audits/claim-manifest.json
bash /path/to/antigravity-for-researchers/plugins/research-core/skills/claim-audit/gate_audit.sh <script>
bash /path/to/antigravity-for-researchers/plugins/research-core/hooks/pipeline-coverage.sh
CORE=/path/to/antigravity-for-researchers/plugins/research-core
python3 "$CORE/skills/publication-figures/scripts/check_figure_style.py" --json fig.py
python3 "$CORE/skills/publication-schematics/scripts/check_schematic_style.py" --json fig.tex
python3 "$CORE/skills/publication-schematics/scripts/check_schematic_style.py" \
  --pdf fig.pdf fig.tex --json
```

## Verification

Run the test suite and mechanical self-tests from the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -B -m unittest discover -s tests -v
bash plugins/research-core/skills/claim-audit/selftest.sh
bash plugins/research-core/skills/doc-audit/selftest.sh
find . -name '*.sh' -not -path './.git/*' -exec bash -n {} +
```

- `tests/test_hooks.py` covers plugin schemas, hooks, workflows, skills, and the existing
  experiment hooks. `tests/test_citations.py` adds offline mocked coverage for
  `verify_refs.py` (consensus, mismatches, retractions, year drift, caching, offline mode,
  CLI), hardened `check_bib.py`, and `audit_citations.py` deterministic-before-LLM
  validation and strict `ok` rules. `tests/test_provenance.py` adds offline fixture coverage
  for Wave 2 provenance in `run_logged.py` (pre/post git state, untracked content hashing,
  `--max-hash-bytes`, environment/scheduler metadata, seed injection, `--in` inputs, tee
  logs, directory manifests, strict `--find` exit codes), `check_figures.py` (recursive
  discovery, `--allow-empty`, include macros, per-document `\graphicspath`,
  `UNRESOLVED_MACRO`, wrapper unwrapping, map and ledger input checks), and
  `claim_manifest.py` (`--add`, `--verify`, `--check`, untracked files, SHA mismatches).
  `tests/test_publication_style.py` adds publication style JSON/mplstyle/TeX parity and
  WCAG contrast tests, figure helper and AST linter coverage, schematic TeX/SVG/PDF linter
  coverage with injectable fakes, `bootstrap.sh --profile` tests, optional
  `metadata.user_markdown` hook tests, and a dynamic leak scan for banned workspace
  identifiers.
- `doc_lint.sh --manifest audits/claim-manifest.json` verifies claim-to-artifact SHA-256 bindings and exits non-zero on a missing manifest, missing artifact, or hash mismatch.
- `.github/workflows/ci.yml` runs the same test suite and selftests on Linux and macOS with no network dependencies.
- Remove `__pycache__` directories and temporary files before committing. All
  verification commands run offline with the standard library and core Perl modules
  only.
