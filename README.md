# Antigravity for Researchers

A research workflow toolkit and plugin suite for Google Antigravity (`agy` CLI, IDE, and Antigravity 2.0), adapted from [Mexregkan/claude-for-researchers](https://github.com/Mexregkan/claude-for-researchers) under the [MIT License](LICENSE).

## Architecture

Instead of copying skills and hooks into every research repository, this port separates shared automation from per-project living records:

- **`plugins/research-core/`**: Shared Antigravity plugin containing lifecycle hooks (`hooks.json`) and 15 core research skills (`skills/`). Updates in one place propagate to every project that links it.
- **`starter/`**: Lean per-project files (`AGENTS.md`, `workbook.tex`, `brief.tex`, `next-session-prompts.md`, `BUGS.md`, `.agents/protected-paths.txt`, `.agents/plugins.json`, `Pipeline/README.md`, `audits/README.md`, `handoff/`).

## Quick start

1. Clone this repository:

```bash
git clone https://github.com/sattary/antigravity-for-researchers.git
```

2. Run `scripts/bootstrap.sh` inside a new or existing research directory:

```bash
sh /path/to/antigravity-for-researchers/scripts/bootstrap.sh
```

The script scaffolds the lean project files and writes `.agents/plugins.json` pointing at the cloned `plugins/` directory with `research-core` enabled.

3. Launch `agy` in the project directory and paste the Session 1 initialization prompt printed by the script to replace bracketed stubs in `AGENTS.md`, `workbook.tex`, `brief.tex`, `next-session-prompts.md`, and `BUGS.md`.

## Core workflow

- **`AGENTS.md`**: Project snapshot (goal, file map, conventions, current status, and research-claim rules), kept under Antigravity's 24 KB per-file rule cap.
- **`workbook.tex` and `brief.tex`**: Full derivation journal (`workbook.tex`, navigated via `grep` and targeted reads) paired with a short result reference (`brief.tex`, updated via `sync-brief`). Both compile cleanly out of the box with `latexrun --latex-cmd=lualatex`.
- **`next-session-prompts.md`**: Top section holds self-contained prompts for the next task; bottom section holds the dated DONE log.
- **`BUGS.md`**: Lean recurring-mistake checklist (`symptom -> cause -> guard`), read before writing or editing computation code.
- **`Pipeline/`**: Living code maps for large notebooks or multi-pass engines (`write-pipeline`, `check-pipeline`, `apply-pipeline`), tracked per project in `.agents/pipeline-map.tsv` (`code<TAB>doc`).
- **`handoff/`**: Optional multi-agent mailbox (`hx.sh`, `INBOX.md`) supporting `antigravity`, `claude`, and `codex` identities.

## Hooks and safety

`plugins/research-core/hooks.json` enforces four lifecycle guards:

1. **`safety-guard` (`PreToolUse`)**: Parses shell commands with `shlex` (ignoring quoted commit messages and `echo` strings) to prompt with `force_ask` on destructive or bulk commands (`rm`, `mv`, `rmdir`, `git reset --hard`, `git push --force`, `git add .`) and returns `deny` on `write_file` or `edit_file` targeting globs in `.agents/protected-paths.txt`.
2. **`pipeline-guard` (`PostToolUse` + `PreInvocation`)**: Records edits to `Pipeline/*.md` (excluding `Pipeline/README.md`) or watched code directories (`numerics/` by default, configurable via `.agents/pipeline-dirs.txt`) into scratch state on `PostToolUse`, then injects a `systemMessage` reminder on the next `PreInvocation`.
3. **`context-checkpoint` (`PreInvocation`)**: Fires a debounced `systemMessage` reminder every `AGY_CHECKPOINT_STEPS` steps (default `80`) to run `session-checkpoint` before `/compact`.
4. **`promise-checker` (`Stop`)**: Reads `transcriptPath` JSONL for the latest turn, catches performative persistence phrases when no write tool or mutating `run_command` ran, checks `handoff/hx.sh lint` if present, and guards on `continuationActive` to prevent loops.

## Research skills and Antigravity integrations

- **Rigor and auditing**: `simple-case-gate`, `claim-audit`, `doc-audit`, `reality-check`, `cross-validate`, and `round-planner`. Load-bearing audits spawn isolated read-only Antigravity subagents (`EnableWriteTools: false`, `Model: "pro"`, or `research`) with zero session narrative, or fan out via `run_workflow`.
- **LaTeX, Overleaf, and continuity**: `latex-compile` (prefers `latexrun --latex-cmd=lualatex` with fresh `pdflatex` fallback), `sync-brief`, `overleaf-sync` (optional `Overleaf/` git sync), `session-checkpoint` (run before `/compact`), and `safe-commit` (enforces explicit staging and branch protection).
- **Citations**: `verify-citation` delegates to Antigravity's built-in `scientific-literature` skills (`citation-checker`, `literature-search-openalex`, `literature-search-arxiv`) when installed, falling back to `search_web` across two independent databases.
- **Built-in Antigravity commands**: Use `/plan` before multi-file changes, `/compact` after `session-checkpoint`, and `/schedule` for recurring background tasks.

## Running helper linters manually

From your project root, run the plugin helpers using the clone path recorded in `.agents/plugins.json`:

```bash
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
