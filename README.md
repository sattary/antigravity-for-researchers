# Antigravity for Researchers

A research workflow toolkit and plugin suite for Google Antigravity (`agy` CLI, IDE, and Antigravity 2.0), adapted from [Mexregkan/claude-for-researchers](https://github.com/Mexregkan/claude-for-researchers) under the [MIT License](LICENSE).

## Architecture

Instead of copying skills and hooks into every research repository, this port separates shared automation from per-project living records:

- **`plugins/research-core/`**: Shared Antigravity plugin containing lifecycle hooks (`hooks.json`), workflows (`workflows/`), `doctor.py`, and 15 core research skills (`skills/`). Updates in one place propagate to every project that links it.
- **`plugins/research-experiments/`**: Opt-in companion plugin (automatically added to `include_only` by `bootstrap.sh` when numerical computation is enabled) with stdlib run provenance tracking (`run_logged.py`), LaTeX figure staleness checking (`check_figures.py`), and 3 experiment skills (`run-experiment`, `check-figures`, `experiment-gate`).
- **`plugins/research-lit/`**: Opt-in companion plugin (enabled by adding `"research-lit"` to `.agents/plugins.json` `include_only`) with offline BibTeX and LaTeX consistency checking (`check_bib.py`), parallel citation auditing (`workflows/audit_citations.py`), and 2 literature skills (`audit-citations`, `ingest-paper`).
- **`starter/`**: Lean per-project files (`AGENTS.md`, `workbook.tex`, `brief.tex`, `next-session-prompts.md`, `BUGS.md`, `.agents/protected-paths.txt`, `.agents/plugins.json`, `Pipeline/README.md`, `audits/README.md`, `scripts/disk-sweep.sh`), plus optional large-project templates (`bigPicture.tex`, `strategy-map.md`, `CHANGELOG.md`), `handoff/`, and `scripts/git-push-both.sh`.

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

When run from a local clone, `bootstrap.sh` scaffolds the selected project files and writes `.agents/plugins.json` pointing at the cloned `plugins/` directory with `research-core` (plus `research-experiments` when numerics is enabled) active. When run via `curl | sh`, it clones into `~/.local/share/antigravity-for-researchers` (overridable via `AFR_PLUGIN_DIR`) and writes `.agents/plugins.json` automatically.

3. Launch `agy` in the project directory and paste the Session 1 initialization prompt printed by the script to replace bracketed stubs in `AGENTS.md`, `workbook.tex`, `brief.tex`, `next-session-prompts.md`, and `BUGS.md`.

## Core workflow

- **`AGENTS.md`**: Project snapshot (goal, file map, conventions, current status, and research-claim rules), kept under Antigravity's 24 KB per-file rule cap.
- **`workbook.tex` and `brief.tex`**: Full derivation journal (`workbook.tex`, navigated via `grep` and targeted reads) paired with a short result reference (`brief.tex`, updated via the `sync-brief` skill). Both compile cleanly out of the box with `latexrun --latex-cmd=lualatex`.
- **`bigPicture.tex`, `strategy-map.md`, and `CHANGELOG.md`**: Optional templates for large multi-branch projects (5-minute overview, ordered research strategies with stop rules, and dated result log).
- **`next-session-prompts.md`**: Top section holds self-contained prompts for the next task; bottom section holds the dated DONE log.
- **`BUGS.md`**: Lean recurring-mistake checklist (`symptom -> cause -> guard`), read before writing or editing computation code.
- **`Pipeline/`**: Living code maps for large notebooks or multi-pass engines (`write-pipeline`, `check-pipeline`, and `apply-pipeline` skills), tracked per project in `.agents/pipeline-map.tsv` (`code<TAB>doc`).
- **`handoff/`**: Optional multi-agent mailbox (`hx.sh`, `INBOX.md`) supporting `antigravity`, `claude`, and `codex` identities.
- **`scripts/disk-sweep.sh` and `scripts/git-push-both.sh`**: Per-project cleanup for gitignored LaTeX/numerics artifacts (dry-run by default) and optional dual-remote push helper.

## Hooks and safety

`plugins/research-core/hooks.json` enforces five lifecycle hooks:

1. **`session-brief` (`SessionStart`)**: Injects one compact workspace brief (git branch and dirty count, next task heading from `next-session-prompts.md`, `OPEN` handoff rows for `antigravity`, pipeline map status, and `AGENTS.md` size warning) when starting in a research repo.
2. **`safety-guard` (`PreToolUse`)**: Parses shell commands with `shlex` (ignoring quoted commit messages and `echo` strings, while checking `$(...)`, backticks, and `sh -c`/`bash -c`) to prompt with `force_ask` on destructive or bulk commands (`rm`, `mv`, `rmdir`, `git reset --hard`, `git push --force`, `git add .`, `git add ./`) and returns `deny` on `write_file`, `edit_file`, or unquoted shell redirections targeting globs in `.agents/protected-paths.txt`.
3. **`pipeline-guard` (`PostToolUse` + `PreInvocation`)**: Records `write_file`/`edit_file` edits to `Pipeline/*.md` (excluding `Pipeline/README.md`) or watched code directories (`numerics/` by default, configurable via `.agents/pipeline-dirs.txt`) into scratch state on `PostToolUse`, then injects a `systemMessage` reminder on the next `PreInvocation`.
4. **`context-checkpoint` (`PreInvocation`)**: Fires a debounced `systemMessage` reminder every `AGY_CHECKPOINT_STEPS` steps (default `80`) to run the `session-checkpoint` skill before `/compact`.
5. **`promise-checker` (`Stop`)**: Reads `transcriptPath` JSONL for the latest turn, catches performative persistence phrases when no write tool or mutating shell command (including file redirections or file-writing Python one-liners) ran, checks `handoff/hx.sh lint` if present, and guards on `continuationActive` to prevent loops.

## Research skills and Antigravity integrations

- **Rigor and auditing**: `simple-case-gate`, `claim-audit`, `doc-audit`, `reality-check`, `cross-validate`, and `round-planner` skills. Load-bearing audits spawn isolated read-only Antigravity subagents (`EnableWriteTools: false`, `Model: "pro"`, or `research`) with zero session narrative, or fan out via `run_workflow` scripts (`plugins/research-core/workflows/audit_claim.py` and `plugins/research-core/workflows/audit_doc.py`).
- **LaTeX, Overleaf, and continuity**: `latex-compile` (prefers `latexrun --latex-cmd=lualatex` with fresh `pdflatex` fallback), `sync-brief`, `overleaf-sync` (optional `Overleaf/` git sync), `session-checkpoint` (run before `/compact`), and `safe-commit` (enforces explicit staging and branch protection).
- **Citations**: `verify-citation` and the opt-in `research-lit` workflow (`plugins/research-lit/workflows/audit_citations.py`) compose Antigravity's built-in `scientific-literature` skills (`citation-checker`, `literature-search-openalex`, `literature-search-arxiv`) when installed, falling back to `search_web` across two independent databases.
- **Built-in Antigravity commands**: Use `/plan` before multi-file changes, `/compact` after running `session-checkpoint`, and `/schedule` for recurring background tasks.

## Choosing the right skill

| Cluster | Situation | Skill | Pack |
|---|---|---|---|
| Verification | Gate a new ansatz or identity on the simplest case | `simple-case-gate` | `research-core` |
| Verification | Audit what a passing script actually proved | `claim-audit` | `research-core` |
| Verification | Audit a paper, workbook, brief, or `AGENTS.md` | `doc-audit` | `research-core` |
| Verification | Re-derive a result that shifted after pushback | `reality-check` | `research-core` |
| Verification | Format a claim for a second model CLI or subagent | `cross-validate` | `research-core` |
| Verification | Check whether recent rounds made progress | `round-planner` | `research-core` |
| Pipeline | Create or rewrite a `Pipeline/` code map | `write-pipeline` | `research-core` |
| Pipeline | Check a `Pipeline/` doc against code (read-only) | `check-pipeline` | `research-core` |
| Pipeline | Edit source code from a `Pipeline/` doc or audit | `apply-pipeline` | `research-core` |
| Citations | Verify one paper before adding a citation | `verify-citation` | `research-core` |
| Citations | Verify one paper, append BibTeX, and distill notes | `ingest-paper` | `research-lit` |
| Citations | Audit all LaTeX citations and claims in parallel | `audit-citations` | `research-lit` |
| Experiments | Run code and log SHA, seed, diff, and outputs | `run-experiment` | `research-experiments` |
| Experiments | Check physical, mathematical, or convergence gates | `experiment-gate` | `research-experiments` |
| Experiments | Check LaTeX figures for staleness or hash mismatch | `check-figures` | `research-experiments` |
| LaTeX & Sync | Compile `.tex` and fix errors and layout warnings | `latex-compile` | `research-core` |
| LaTeX & Sync | Sync settled results from `workbook.tex` to `brief.tex` | `sync-brief` | `research-core` |
| LaTeX & Sync | Sync a local `Overleaf/` git clone safely | `overleaf-sync` | `research-core` |
| Continuity | Snapshot session state before `/compact` or ending | `session-checkpoint` | `research-core` |
| Continuity | Stage explicit files and commit on a research branch | `safe-commit` | `research-core` |

## Running helper linters manually

From your project root, run the plugin helpers using the clone path recorded in `.agents/plugins.json`:

```bash
python3 /path/to/antigravity-for-researchers/plugins/research-core/scripts/doctor.py
python3 /path/to/antigravity-for-researchers/plugins/research-core/scripts/doctor.py --enable-pack research-lit
python3 /path/to/antigravity-for-researchers/plugins/research-core/scripts/doctor.py --disable-pack research-lit
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/run_logged.py --tail 10
python3 /path/to/antigravity-for-researchers/plugins/research-experiments/scripts/check_figures.py .
python3 /path/to/antigravity-for-researchers/plugins/research-lit/scripts/check_bib.py .
bash /path/to/antigravity-for-researchers/plugins/research-core/skills/doc-audit/doc_lint.sh <file>
bash /path/to/antigravity-for-researchers/plugins/research-core/skills/claim-audit/gate_audit.sh <script>
bash /path/to/antigravity-for-researchers/plugins/research-core/hooks/pipeline-coverage.sh
```

## Verification

Run the test suite and mechanical self-tests from the repository root:

```bash
python3 -m unittest discover -s tests -v
bash plugins/research-core/skills/claim-audit/selftest.sh
bash plugins/research-core/skills/doc-audit/selftest.sh
```
