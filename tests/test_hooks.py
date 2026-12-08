"""Verification suite for Antigravity research plugins, hooks, skills, and bootstrap."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RESEARCH_CORE = REPO_ROOT / "plugins" / "research-core"


def run_hook(
    cmd: list[str],
    payload: dict[str, Any],
    cwd: Path,
    env: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], str]:
    """Run a hook script from its plugin directory with JSON on stdin."""
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    proc = subprocess.run(
        cmd,
        input=json.dumps(payload),
        text=True,
        cwd=str(cwd),
        env=merged_env,
        capture_output=True,
        timeout=15,
        check=False,
    )
    parsed = json.loads(proc.stdout) if proc.stdout.strip() else {}
    return proc.returncode, parsed, proc.stderr


class PluginSchemaTests(unittest.TestCase):
    """Validate plugin.json, hooks.json, SKILL.md frontmatter, and rule caps."""

    def test_plugin_manifests_and_hooks_schema(self) -> None:
        self.assertFalse((REPO_ROOT / "plugins" / "wolfram-overleaf").exists())
        self.assertTrue((RESEARCH_CORE / "skills" / "overleaf-sync" / "SKILL.md").is_file())

        manifest = json.loads((RESEARCH_CORE / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("name"), "research-core")

        hooks_cfg = json.loads((RESEARCH_CORE / "hooks.json").read_text(encoding="utf-8"))
        self.assertIsInstance(hooks_cfg, dict)

        for hook_name, spec in hooks_cfg.items():
            self.assertIsInstance(spec, dict, hook_name)
            for event in ("PreToolUse", "PostToolUse"):
                if event not in spec:
                    continue
                for group in spec[event]:
                    self.assertIn("matcher", group, f"{hook_name}.{event}")
                    self.assertIsInstance(group["hooks"], list, f"{hook_name}.{event}")
                    self._assert_handlers_exist(RESEARCH_CORE, group["hooks"])

            for event in ("SessionStart", "PreInvocation", "PostInvocation", "Stop"):
                if event not in spec:
                    continue
                self.assertIsInstance(spec[event], list, f"{hook_name}.{event}")
                for handler in spec[event]:
                    self.assertNotIn("matcher", handler, f"{hook_name}.{event} must be flat")
                    self.assertIn("command", handler, f"{hook_name}.{event}")
                self._assert_handlers_exist(RESEARCH_CORE, spec[event])

    def _assert_handlers_exist(self, plugin_dir: Path, handlers: list[dict[str, Any]]) -> None:
        for handler in handlers:
            parts = shlex.split(handler["command"])
            script_candidates = [p for p in parts if p.startswith("./")]
            self.assertTrue(script_candidates, f"Expected relative script path in {parts}")
            for rel in script_candidates:
                self.assertTrue((plugin_dir / rel).is_file(), f"Missing hook script: {rel}")

    def test_all_skills_have_valid_frontmatter(self) -> None:
        skill_files = sorted((RESEARCH_CORE / "skills").glob("*/SKILL.md"))
        self.assertEqual(len(skill_files), 15)
        for skill_md in skill_files:
            lines = skill_md.read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(len(lines), 4, str(skill_md))
            self.assertEqual(lines[0].strip(), "---", f"Missing frontmatter start: {skill_md}")
            closing = [i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"]
            self.assertTrue(closing, f"Unclosed frontmatter: {skill_md}")
            header = "\n".join(lines[1 : closing[0]])
            self.assertRegex(header, r"(?m)^name:\s*\S+", str(skill_md))
            self.assertRegex(header, r"(?m)^description:\s*\S+", str(skill_md))

    def test_starter_agents_and_bugs_under_caps(self) -> None:
        self.assertLess((REPO_ROOT / "starter" / "AGENTS.md").stat().st_size, 24000)
        self.assertLess((REPO_ROOT / "starter" / "BUGS.md").stat().st_size, 4000)


class SafetyGuardTests(unittest.TestCase):
    """Verify PreToolUse safety-guard behavior."""

    def test_safe_and_dangerous_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            safe_cmds = [
                "ls -la",
                "git status -sb",
                "git add .agents/plugins.json",
                'git commit -m "remove old rm wrapper"',
                'echo "do not use rm -rf"',
                "python3 -m unittest",
            ]
            for cmd in safe_cmds:
                rc, out, _ = run_hook(
                    ["python3", "./hooks/safety-guard.py"],
                    {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}, "cwd": str(ws)},
                    cwd=RESEARCH_CORE,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(out, {}, cmd)

            risky_cmds = [
                "rm -rf build/",
                "/bin/rm -rf /tmp/foo",
                "mv workbook.tex workbook.tex.bak",
                "git reset --hard HEAD",
                "git push --force origin main",
                "git push -fu origin main",
                "git push --force-if-includes origin main",
                "git add .",
                "git add ./",
                "git add *",
                "git add -u",
                "git add -- .",
                "git add -A && git commit -m test",
                "env -u FOO rm -rf /tmp/x",
                "nice -n 10 rm -rf /tmp/x",
                "timeout 5 rm -rf /tmp/x",
                "find . -name x | xargs rm",
                "find . -name x -ok rm {} +",
                "echo $(rm -rf /tmp/x)",
                "echo `rm -rf /tmp/x`",
                'bash -c "rm -rf /tmp/x"',
            ]
            for cmd in risky_cmds:
                rc, out, _ = run_hook(
                    ["python3", "./hooks/safety-guard.py"],
                    {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}, "cwd": str(ws)},
                    cwd=RESEARCH_CORE,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(out.get("decision"), "force_ask", cmd)
                self.assertIn("reason", out, cmd)

    def test_protected_paths_deny(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / ".agents").mkdir()
            (ws / ".agents" / "protected-paths.txt").write_text(
                "# comment\ndata/ground-truth/**\nnumerics/validated.json\n",
                encoding="utf-8",
            )
            for tool, target in (
                ("write_file", str(ws / "data" / "ground-truth" / "sub" / "table.csv")),
                ("edit_file", "numerics/validated.json"),
            ):
                rc, out, _ = run_hook(
                    ["python3", "./hooks/safety-guard.py"],
                    {"toolCall": {"name": tool, "args": {"Path": target}}, "cwd": str(ws)},
                    cwd=RESEARCH_CORE,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(out.get("decision"), "deny")

            for redirect_cmd in (
                "echo bad > data/ground-truth/x",
                "echo bad >| data/ground-truth/x",
                "cat foo >> numerics/validated.json",
            ):
                rc, out, _ = run_hook(
                    ["python3", "./hooks/safety-guard.py"],
                    {"toolCall": {"name": "run_command", "args": {"CommandLine": redirect_cmd}}, "cwd": str(ws)},
                    cwd=RESEARCH_CORE,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(out.get("decision"), "deny", redirect_cmd)

            rc, out, _ = run_hook(
                ["python3", "./hooks/safety-guard.py"],
                {"toolCall": {"name": "write_file", "args": {"Path": "numerics/scratch.py"}}, "cwd": str(ws)},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out, {})


class PipelineGuardAndCoverageTests(unittest.TestCase):
    """Verify two-stage pipeline-guard and .agents/pipeline-map.tsv coverage."""

    def test_record_and_consume_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            art = Path(tmp) / "art"
            ws.mkdir()
            art.mkdir()

            # Quiet when Pipeline/ contains only starter Pipeline/README.md.
            (ws / "Pipeline").mkdir()
            (ws / "Pipeline" / "README.md").write_text("# Pipeline\n", encoding="utf-8")
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--record"],
                {
                    "toolCall": {"name": "edit_file", "args": {"Path": "numerics/calc.py"}},
                    "cwd": str(ws),
                    "artifactDirectoryPath": str(art),
                },
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out), (0, {}))
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--consume"],
                {"cwd": str(ws), "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out), (0, {}))

            # Editing a real Pipeline doc queues apply-pipeline nudge.
            (ws / "Pipeline" / "engine.md").write_text("# engine\n", encoding="utf-8")
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--record"],
                {
                    "toolCall": {"name": "edit_file", "args": {"Path": "Pipeline/engine.md"}},
                    "cwd": str(ws),
                    "artifactDirectoryPath": str(art),
                },
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out), (0, {}))

            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--consume"],
                {"cwd": str(ws), "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc, 0)
            msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("/apply-pipeline", msg)

            # Second consume is clean.
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--consume"],
                {"cwd": str(ws), "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out), (0, {}))

            # Nested Pipeline/<name>/README.md edits also queue apply-pipeline nudge.
            (ws / "Pipeline" / "stage1").mkdir()
            (ws / "Pipeline" / "stage1" / "README.md").write_text("# stage1\n", encoding="utf-8")
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--record"],
                {
                    "toolCall": {"name": "edit_file", "args": {"Path": "Pipeline/stage1/README.md"}},
                    "cwd": str(ws),
                    "artifactDirectoryPath": str(art),
                },
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out), (0, {}))
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--consume"],
                {"cwd": str(ws), "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
            )
            self.assertIn("/apply-pipeline", out["injectSteps"][0]["systemMessage"]["systemMessage"])

            # Code edit now queues check-pipeline nudge.
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--record"],
                {
                    "toolCall": {"name": "write_file", "args": {"Path": "numerics/calc.py"}},
                    "cwd": str(ws),
                    "artifactDirectoryPath": str(art),
                },
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out), (0, {}))
            rc, out, _ = run_hook(
                ["python3", "./hooks/pipeline-guard.py", "--consume"],
                {"cwd": str(ws), "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
            )
            self.assertIn("/check-pipeline", out["injectSteps"][0]["systemMessage"]["systemMessage"])

    def test_pipeline_coverage_reads_project_tsv(self) -> None:
        cov = RESEARCH_CORE / "hooks" / "pipeline-coverage.sh"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "Pipeline").mkdir()
            (ws / "Pipeline" / "README.md").write_text("# README\n", encoding="utf-8")
            proc = subprocess.run(
                ["bash", str(cov)], cwd=str(ws), capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("No pipeline docs yet", proc.stdout)

            (ws / "numerics").mkdir()
            (ws / "numerics" / "engine.py").write_text("x = 1\n", encoding="utf-8")
            (ws / "Pipeline" / "engine.md").write_text("# engine\n", encoding="utf-8")
            (ws / ".agents").mkdir()
            (ws / ".agents" / "pipeline-map.tsv").write_text(
                "numerics/engine.py\tPipeline/engine.md\n", encoding="utf-8"
            )
            proc = subprocess.run(
                ["bash", str(cov)], cwd=str(ws), capture_output=True, text=True, check=False
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn("Pipeline/README.md", proc.stdout)
            self.assertIn("all mapped main codes have a pipeline", proc.stdout)


class ContextCheckpointTests(unittest.TestCase):
    """Verify debounced PreInvocation checkpoint reminders."""

    def test_threshold_and_debounce(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            art = Path(tmp) / "art"
            art.mkdir()
            env = {"AGY_CHECKPOINT_STEPS": "10"}

            rc, out, _ = run_hook(
                ["python3", "./hooks/context-checkpoint.py"],
                {"conversationId": "c1", "initialNumSteps": 9, "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
                env=env,
            )
            self.assertEqual((rc, out), (0, {}))

            rc, out, _ = run_hook(
                ["python3", "./hooks/context-checkpoint.py"],
                {"conversationId": "c1", "initialNumSteps": 10, "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
                env=env,
            )
            self.assertEqual(rc, 0)
            self.assertIn("session-checkpoint", out["injectSteps"][0]["systemMessage"]["systemMessage"])

            rc, out, _ = run_hook(
                ["python3", "./hooks/context-checkpoint.py"],
                {"conversationId": "c1", "initialNumSteps": 15, "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
                env=env,
            )
            self.assertEqual((rc, out), (0, {}))

            rc, out, _ = run_hook(
                ["python3", "./hooks/context-checkpoint.py"],
                {"conversationId": "c1", "initialNumSteps": 20, "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
                env=env,
            )
            self.assertEqual(rc, 0)
            self.assertIn("session-checkpoint", out["injectSteps"][0]["systemMessage"]["systemMessage"])


class PromiseCheckerTests(unittest.TestCase):
    """Verify Stop hook behavior on Antigravity transcripts."""

    def _write_transcript(self, path: Path, rows: list[dict[str, Any]]) -> None:
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def test_promise_checker_transcript_and_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            ws.mkdir()
            tr = Path(tmp) / "transcript.jsonl"

            self._write_transcript(
                tr,
                [
                    {"type": "USER_INPUT", "content": "Save that bug"},
                    {"type": "PLANNER_RESPONSE", "content": "I've noted that convention for later."},
                ],
            )
            rc, out, _ = run_hook(
                ["python3", "./hooks/promise-checker.py"],
                {
                    "cwd": str(ws),
                    "transcriptPath": str(tr),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                },
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "continue")

            for extra in ({"continuationActive": True}, {"terminationReason": "USER_CANCELED"}):
                payload = {
                    "cwd": str(ws),
                    "transcriptPath": str(tr),
                    "terminationReason": "NO_TOOL_CALL",
                    "continuationActive": False,
                }
                payload.update(extra)
                rc, out, _ = run_hook(["python3", "./hooks/promise-checker.py"], payload, cwd=RESEARCH_CORE)
                self.assertEqual((rc, out), (0, {}))

            # Allowed when a write tool, mutating command, or output redirect ran in the turn.
            for tool_call in (
                {"name": "edit_file", "args": {"Path": "BUGS.md"}},
                {"name": "run_command", "args": {"CommandLine": 'git commit -m "update"'}},
                {"name": "run_command", "args": {"CommandLine": "echo hi > notes.txt"}},
            ):
                self._write_transcript(
                    tr,
                    [
                        {"type": "USER_INPUT", "content": "Save that bug"},
                        {
                            "type": "PLANNER_RESPONSE",
                            "content": "I've updated the changelog.",
                            "tool_calls": [tool_call],
                        },
                    ],
                )
                rc, out, _ = run_hook(
                    ["python3", "./hooks/promise-checker.py"],
                    {
                        "cwd": str(ws),
                        "transcriptPath": str(tr),
                        "terminationReason": "NO_TOOL_CALL",
                        "continuationActive": False,
                    },
                    cwd=RESEARCH_CORE,
                )
                self.assertEqual((rc, out), (0, {}), tool_call)

            # Read-only python3 -c print (even containing "open(" in string) must trigger promise-checker.
            for ro_cmd in (
                "python3 -c 'print(1+1)'",
                """python3 -c 'print("open(x)")'""",
            ):
                self._write_transcript(
                    tr,
                    [
                        {"type": "USER_INPUT", "content": "Note convention"},
                        {
                            "type": "PLANNER_RESPONSE",
                            "content": "I'll remember this convention.",
                            "tool_calls": [{"name": "run_command", "args": {"CommandLine": ro_cmd}}],
                        },
                    ],
                )
                rc, out, _ = run_hook(
                    ["python3", "./hooks/promise-checker.py"],
                    {
                        "cwd": str(ws),
                        "transcriptPath": str(tr),
                        "terminationReason": "NO_TOOL_CALL",
                        "continuationActive": False,
                    },
                    cwd=RESEARCH_CORE,
                )
                self.assertEqual(rc, 0)
                self.assertEqual(out.get("decision"), "continue", ro_cmd)

    def test_promise_checker_handoff_lint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "handoff").mkdir()
            hx = ws / "handoff" / "hx.sh"
            hx.write_text("#!/bin/sh\necho 'FAIL: stub left empty'\nexit 1\n", encoding="utf-8")
            hx.chmod(0o755)
            rc, out, _ = run_hook(
                ["python3", "./hooks/promise-checker.py"],
                {"cwd": str(ws), "terminationReason": "NO_TOOL_CALL", "continuationActive": False},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out.get("decision"), "continue")
            self.assertIn("handoff/hx.sh lint", out["reason"])


class BootstrapAndIntegrationTests(unittest.TestCase):
    """End-to-end smoke test for bootstrap.sh, LaTeX compile, and hx.sh/doc_lint."""

    def test_bootstrap_latex_and_handoff_integration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "My Research (2026)" / "proj"
            proj.mkdir(parents=True)
            answers = "\n".join(
                [
                    r"QFT $x^2$ ~ \alpha & {a}_b #1",
                    "Dr. O'Connor & M. D'Souza",
                    "y",  # numerics
                    "n",  # dual remote
                    "y",  # big project
                    "y",  # second agent (handoff/)
                    "y",  # git init
                ]
            ) + "\n"
            env = os.environ.copy()
            env["BOOTSTRAP_STDIN"] = "1"
            proc = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh")],
                input=answers,
                text=True,
                cwd=str(proj),
                env=env,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            for rel in (
                "AGENTS.md",
                "workbook.tex",
                "brief.tex",
                "bigPicture.tex",
                "strategy-map.md",
                "CHANGELOG.md",
                "next-session-prompts.md",
                "BUGS.md",
                ".gitignore",
                ".agents/plugins.json",
                ".agents/protected-paths.txt",
                "Pipeline/README.md",
                "audits/README.md",
                "handoff/hx.sh",
                "scripts/disk-sweep.sh",
            ):
                self.assertTrue((proj / rel).exists(), f"Missing scaffolded file: {rel}")

            self.assertFalse((proj / "CLAUDE.md").exists())
            self.assertFalse((proj / ".claude").exists())
            self.assertIn(r"QFT $x^2$ ~ \alpha & {a}_b #1", (proj / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertIn(r"Dr. O'Connor \& M. D'Souza", (proj / "workbook.tex").read_text(encoding="utf-8"))
            self.assertIn(r"\textbackslash{}alpha", (proj / "bigPicture.tex").read_text(encoding="utf-8"))
            self.assertIn("Dr. O'Connor & M. D'Souza", (proj / "BUGS.md").read_text(encoding="utf-8"))
            plugins_cfg = json.loads((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
            self.assertEqual(plugins_cfg["entries"][0]["include_only"], ["research-core"])

            # strategy-map.md must satisfy doc_lint.sh [10] out of the box.
            p_smap = subprocess.run(
                ["bash", str(RESEARCH_CORE / "skills" / "doc-audit" / "doc_lint.sh"), str(proj / "strategy-map.md"), "--root", str(proj)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_smap.returncode, 0, p_smap.stdout + p_smap.stderr)
            self.assertIn("nothing missing for type 'strategy-map'", p_smap.stdout)

            # Verify handoff message generated by hx.sh passes both hx.sh lint and doc_lint.sh.
            body = proj / "msg_body.md"
            body.write_text(
                "\n".join(
                    [
                        "VERDICT: CONFIRMED -- base check passed.",
                        "THIS ROUND: finite verification at n = 2; does not establish n > 2.",
                        "",
                        "## Claim",
                        "Base check passes.",
                        "",
                        "## Gates",
                        "G1 passed; does not cover n > 2.",
                        "",
                        "## Touched",
                        "none",
                        "",
                        "## Needs from you",
                        "nothing -- FYI",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            p_new = subprocess.run(
                ["bash", "handoff/hx.sh", "new", "codex", r"Fix \theta | \alpha", "-b", "msg_body.md"],
                cwd=str(proj),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_new.returncode, 0, p_new.stdout + p_new.stderr)
            inbox_txt = (proj / "handoff" / "INBOX.md").read_text(encoding="utf-8")
            self.assertIn(r"Fix \theta \| \alpha", inbox_txt)

            # disk-sweep.sh must work with HOME unset and warn on missing repo path.
            clean_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
            p_sweep = subprocess.run(
                ["bash", "scripts/disk-sweep.sh", "--only", "dupes"],
                cwd=str(proj),
                env=clean_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_sweep.returncode, 0, p_sweep.stdout + p_sweep.stderr)
            self.assertNotIn("/path/to/your-project", p_sweep.stdout)
            warn_env = dict(clean_env, DISK_SWEEP_PROJECTS="/nonexistent/afr_missing_dir")
            p_warn = subprocess.run(
                ["bash", "scripts/disk-sweep.sh", "--only", "latex-aux"],
                cwd=str(proj),
                env=warn_env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertIn("WARNING:", p_warn.stderr)
            p_lint = subprocess.run(
                ["bash", "handoff/hx.sh", "lint"], cwd=str(proj), capture_output=True, text=True, check=False
            )
            self.assertEqual(p_lint.returncode, 0, p_lint.stdout + p_lint.stderr)
            msg_files = list((proj / "handoff" / "msgs").glob("*.md"))
            self.assertEqual(len(msg_files), 1)
            p_doc = subprocess.run(
                ["bash", str(RESEARCH_CORE / "skills" / "doc-audit" / "doc_lint.sh"), str(msg_files[0]), "--root", str(proj)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_doc.returncode, 0, p_doc.stdout + p_doc.stderr)
            self.assertIn("0 handoff-structure faults", p_doc.stdout)

            # Verify starter LaTeX templates compile cleanly with zero Missing character warnings.
            if shutil.which("latexrun"):
                for tex in ("brief.tex", "workbook.tex", "bigPicture.tex"):
                    p_tex = subprocess.run(
                        ["latexrun", "--latex-cmd=lualatex", tex],
                        cwd=str(proj),
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    self.assertEqual(p_tex.returncode, 0, f"{tex} failed:\n{p_tex.stdout}\n{p_tex.stderr}")
                    log_path = proj / "latex.out" / f"{Path(tex).stem}.log"
                    if log_path.is_file():
                        log_text = log_path.read_text(encoding="utf-8", errors="replace")
                        self.assertNotIn("Missing character:", log_text, tex)
                        self.assertNotIn("[inputenc]", log_text, tex)

                if shutil.which("pdftotext"):
                    brief_txt = subprocess.check_output(["pdftotext", str(proj / "brief.pdf"), "-"], text=True)
                    self.assertNotIn("[sec:label). ]", brief_txt)
                    self.assertIn("[sec:label]", brief_txt)
                    big_txt = subprocess.check_output(["pdftotext", str(proj / "bigPicture.pdf"), "-"], text=True)
                    self.assertIn("Result that is fully proven", big_txt)

    def test_bootstrap_prunes_disabled_sections(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "minimal"
            proj.mkdir()
            answers = "\n".join(["Pure Math", "Alice", "n", "n", "n", "n", "n"]) + "\n"
            env = os.environ.copy()
            env["BOOTSTRAP_STDIN"] = "1"
            proc = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh")],
                input=answers,
                text=True,
                cwd=str(proj),
                env=env,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            agents_txt = (proj / "AGENTS.md").read_text(encoding="utf-8")
            self.assertNotIn("## Handover to the other agent", agents_txt)
            self.assertNotIn("## Numerics", agents_txt)
            self.assertNotIn("## Pipeline workflow", agents_txt)
            self.assertNotIn("**bigPicture.tex", agents_txt)


if __name__ == "__main__":
    unittest.main()
