"""Verification suite for Antigravity research plugins, hooks, skills, and bootstrap."""

from __future__ import annotations

import ast
import asyncio
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RESEARCH_CORE = REPO_ROOT / "plugins" / "research-core"
RESEARCH_EXPERIMENTS = REPO_ROOT / "plugins" / "research-experiments"
RESEARCH_LIT = REPO_ROOT / "plugins" / "research-lit"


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
        exp_manifest = json.loads((RESEARCH_EXPERIMENTS / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(exp_manifest.get("name"), "research-experiments")
        lit_manifest = json.loads((RESEARCH_LIT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(lit_manifest.get("name"), "research-lit")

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
        core_skills = sorted((RESEARCH_CORE / "skills").glob("*/SKILL.md"))
        exp_skills = sorted((RESEARCH_EXPERIMENTS / "skills").glob("*/SKILL.md"))
        lit_skills = sorted((RESEARCH_LIT / "skills").glob("*/SKILL.md"))
        self.assertEqual(len(core_skills), 15)
        self.assertEqual(len(exp_skills), 3)
        self.assertEqual(len(lit_skills), 2)
        for skill_md in core_skills + exp_skills + lit_skills:
            raw_text = skill_md.read_text(encoding="utf-8")
            lines = raw_text.splitlines()
            self.assertGreaterEqual(len(lines), 4, str(skill_md))
            self.assertEqual(lines[0].strip(), "---", f"Missing frontmatter start: {skill_md}")
            closing = [i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"]
            self.assertTrue(closing, f"Unclosed frontmatter: {skill_md}")
            header = "\n".join(lines[1 : closing[0]])
            m_name = re.search(r"(?m)^name:\s*(\S+)\s*$", header)
            self.assertIsNotNone(m_name, str(skill_md))
            self.assertEqual(m_name.group(1), skill_md.parent.name, str(skill_md))
            m_desc = re.search(r"(?m)^description:\s*(.+)$", header)
            self.assertIsNotNone(m_desc, str(skill_md))
            self.assertLessEqual(len(m_desc.group(1).strip()), 200, str(skill_md))
            body = "\n".join(lines[closing[0] + 1 :])
            for lk in re.findall(r"\[[^\]]+\]\(([^)]+)\)", body):
                if lk.startswith(("http://", "https://", "#")):
                    continue
                target = (skill_md.parent / lk.split("#")[0]).resolve()
                self.assertTrue(target.exists(), f"Broken link {lk} in {skill_md}")

        readme = REPO_ROOT / "README.md"
        readme_text = readme.read_text(encoding="utf-8")
        for lk in re.findall(r"\[[^\]]+\]\(([^)]+)\)", readme_text):
            if lk.startswith(("http://", "https://", "#")):
                continue
            self.assertTrue((REPO_ROOT / lk.split("#")[0]).resolve().exists(), f"Broken README link: {lk}")
        for skill_md in core_skills + exp_skills + lit_skills:
            self.assertIn(f"`{skill_md.parent.name}`", readme_text, f"Missing from README.md: {skill_md.parent.name}")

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
                "chmod 644 notes.txt",
                "find . -name '*.py'",
                "git push -u origin main",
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
                "chmod -Rf 777 /tmp/x",
                "env -S 'rm -rf /tmp/x'",
                "env --split-string='rm -rf /tmp/x'",
                "xargs sh -c 'rm /tmp/x'",
                r"find . -exec sh -c 'rm {}' \;",
                "git push origin +main",
                "git push --force-with-lease=main",
                "git add -Av",
                "git add -uv",
                "bash -c -- 'rm -rf /tmp/x'",
                "xargs --max-args 1 rm -rf /tmp/x",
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
                r"find . -exec sh -c 'echo bad > data/ground-truth/x' \;",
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

            # Standalone invocation in a non-git subdir inside a parent git repo must stay local.
            parent_repo = ws / "parent_git"
            subprocess.run(["git", "init", "-b", "main", str(parent_repo)], check=True, capture_output=True)
            (parent_repo / ".agents").mkdir()
            (parent_repo / ".agents" / "pipeline-map.tsv").write_text("bad.py\tPipeline/missing.md\n", encoding="utf-8")
            child_ws = parent_repo / "child_nongit"
            (child_ws / ".agents").mkdir(parents=True)
            (child_ws / "Pipeline").mkdir()
            (child_ws / "numerics").mkdir()
            (child_ws / "numerics" / "ok.py").write_text("x = 1\n", encoding="utf-8")
            (child_ws / "Pipeline" / "ok.md").write_text("# ok\n", encoding="utf-8")
            (child_ws / ".agents" / "pipeline-map.tsv").write_text("numerics/ok.py\tPipeline/ok.md\n", encoding="utf-8")
            p_child = subprocess.run(["bash", str(cov)], cwd=str(child_ws), capture_output=True, text=True, check=False)
            self.assertEqual(p_child.returncode, 0, p_child.stdout + p_child.stderr)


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
                {"name": "run_command", "args": {"CommandLine": 'python3 -c \'open("notes.txt", "w").write("x")\''}},
                {"name": "run_command", "args": {"CommandLine": "echo done && git commit -m x"}},
                {"name": "run_command", "args": {"CommandLine": "echo x > /dev/null_fake"}},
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

            # Read-only commands and read-only open() must trigger promise-checker.
            for ro_cmd in (
                "python3 -c 'print(1+1)'",
                """python3 -c 'print("open(x)")'""",
                """python3 -c 'open("notes.txt").read()'""",
                """python3 -c 'open("notes.txt", "r").read()'""",
                "echo hi >| /dev/null",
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
            self.assertEqual(plugins_cfg["entries"][0]["include_only"], ["research-core", "research-experiments"])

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

            # Empty-slug subject falls back to THREAD: msg and passes lint.
            p_slug = subprocess.run(
                ["bash", "handoff/hx.sh", "new", "codex", "$$$", "-b", "msg_body.md"],
                cwd=str(proj),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_slug.returncode, 0, p_slug.stdout + p_slug.stderr)
            slug_files = sorted((proj / "handoff" / "msgs").glob("*-msg.md"))
            self.assertEqual(len(slug_files), 1)
            self.assertIn("THREAD: msg", slug_files[0].read_text(encoding="utf-8"))
            p_lint2 = subprocess.run(
                ["bash", "handoff/hx.sh", "lint"], cwd=str(proj), capture_output=True, text=True, check=False
            )
            self.assertEqual(p_lint2.returncode, 0, p_lint2.stdout + p_lint2.stderr)

            # disk-sweep.sh --help latex-aux must match code (no .log).
            p_help = subprocess.run(
                ["bash", "scripts/disk-sweep.sh", "--help"],
                cwd=str(proj),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_help.returncode, 0, p_help.stderr)
            latex_aux_lines = [ln for ln in p_help.stdout.splitlines() if "latex-aux" in ln]
            self.assertEqual(len(latex_aux_lines), 1)
            self.assertNotIn(".log", latex_aux_lines[0])

            # Re-running bootstrap.sh with all 'n' answers must not modify existing files.
            agents_before = (proj / "AGENTS.md").read_bytes()
            workbook_before = (proj / "workbook.tex").read_bytes()
            bugs_before = (proj / "BUGS.md").read_bytes()
            rerun_answers = "\n".join(["Other", "Other", "n", "n", "n", "n", "n"]) + "\n"
            p_rerun = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh")],
                input=rerun_answers,
                text=True,
                cwd=str(proj),
                env=env,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(p_rerun.returncode, 0, p_rerun.stderr + p_rerun.stdout)
            self.assertEqual((proj / "AGENTS.md").read_bytes(), agents_before)
            self.assertEqual((proj / "workbook.tex").read_bytes(), workbook_before)
            self.assertEqual((proj / "BUGS.md").read_bytes(), bugs_before)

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
            self.assertNotIn("CHANGELOG.md", agents_txt)
            p_doc = subprocess.run(
                [
                    "bash",
                    str(RESEARCH_CORE / "skills" / "doc-audit" / "doc_lint.sh"),
                    str(proj / "AGENTS.md"),
                    "--root",
                    str(proj),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_doc.returncode, 0, p_doc.stdout + p_doc.stderr)
            self.assertNotIn("NOT FOUND", p_doc.stdout)
            plugins_min = json.loads((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
            self.assertEqual(plugins_min["entries"][0]["include_only"], ["research-core"])

            # --help and unknown CLI flags must not write any files.
            empty_tmp = Path(tmp) / "flags_check"
            empty_tmp.mkdir()
            p_help = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh"), "--help"],
                cwd=str(empty_tmp),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_help.returncode, 0)
            self.assertIn("--with-lit", p_help.stdout)
            self.assertEqual(list(empty_tmp.iterdir()), [])

            p_bad_flag = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh"), "--bogus"],
                cwd=str(empty_tmp),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_bad_flag.returncode, 1)
            self.assertEqual(list(empty_tmp.iterdir()), [])

            # --with-lit enables research-lit with both NUMERICS=n and NUMERICS=y.
            for idx, (num_ans, expected_packs) in enumerate(
                [
                    ("n", ["research-core", "research-lit"]),
                    ("y", ["research-core", "research-experiments", "research-lit"]),
                ]
            ):
                pdir = Path(tmp) / f"with_lit_{idx}"
                pdir.mkdir()
                lit_answers = "\n".join(["Lit Test", "Alice", num_ans, "n", "n", "n", "y"]) + "\n"
                p_lit = subprocess.run(
                    ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh"), "--with-lit"],
                    input=lit_answers,
                    text=True,
                    cwd=str(pdir),
                    env=env,
                    capture_output=True,
                    timeout=20,
                    check=False,
                )
                self.assertEqual(p_lit.returncode, 0, p_lit.stderr + p_lit.stdout)
                cfg = json.loads((pdir / ".agents" / "plugins.json").read_text(encoding="utf-8"))
                self.assertEqual(cfg["entries"][0]["include_only"], expected_packs)

            # Local idempotent re-run prints real local doctor.py path in --enable-pack tip.
            p_rerun = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh")],
                input=answers,
                text=True,
                cwd=str(proj),
                env=env,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(p_rerun.returncode, 0, p_rerun.stderr + p_rerun.stdout)
            self.assertIn(str(RESEARCH_CORE / "scripts" / "doctor.py"), p_rerun.stdout)
            self.assertNotIn("/path/to/antigravity-for-researchers", p_rerun.stdout)

    def test_git_push_both_idempotent_and_multi_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gh = root / "github.git"
            gl = root / "gitlab.git"
            work = root / "work"
            subprocess.run(["git", "init", "--bare", "-b", "main", str(gh)], check=True, capture_output=True)
            subprocess.run(["git", "init", "--bare", "-b", "main", str(gl)], check=True, capture_output=True)
            subprocess.run(["git", "init", "-b", "main", str(work)], check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "GitHub Author"], cwd=str(work), check=True)
            subprocess.run(["git", "config", "user.email", "gh@example.com"], cwd=str(work), check=True)
            subprocess.run(["git", "remote", "add", "github", str(gh)], cwd=str(work), check=True)
            subprocess.run(["git", "remote", "add", "gitlab", str(gl)], cwd=str(work), check=True)

            shutil.copy2(REPO_ROOT / "starter" / "scripts" / "git-push-both.sh", work / "git-push-both.sh")
            (work / "file.txt").write_text("v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "git-push-both.sh", "file.txt"], cwd=str(work), check=True)
            subprocess.run(["git", "commit", "-m", "c1"], cwd=str(work), check=True, capture_output=True)

            # Initial sync push to both remotes.
            p1 = subprocess.run(["bash", "./git-push-both.sh", "main"], cwd=str(work), capture_output=True, text=True, check=False)
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            gl_content = subprocess.check_output(["git", f"--git-dir={gl}", "show", "main:file.txt"], text=True)
            self.assertEqual(gl_content, "v1\n")
            gl_email = subprocess.check_output(["git", f"--git-dir={gl}", "log", "-1", "--format=%ae", "main"], text=True).strip()
            self.assertEqual(gl_email, "YOUR_ID@YOUR_INSTITUTION.ac.uk")

            # Re-run with zero new commits (must succeed cleanly).
            p_empty = subprocess.run(["bash", "./git-push-both.sh", "main"], cwd=str(work), capture_output=True, text=True, check=False)
            self.assertEqual(p_empty.returncode, 0, p_empty.stdout + p_empty.stderr)

            # Second commit modifying same file.
            (work / "file.txt").write_text("v2\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.txt"], cwd=str(work), check=True)
            subprocess.run(["git", "commit", "-m", "c2"], cwd=str(work), check=True, capture_output=True)
            p2 = subprocess.run(["bash", "./git-push-both.sh", "main"], cwd=str(work), capture_output=True, text=True, check=False)
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)

            # Fetch gitlab then push third commit modifying the same line (must not self-conflict).
            subprocess.run(["git", "fetch", "gitlab"], cwd=str(work), check=True, capture_output=True)
            (work / "file.txt").write_text("v3\n", encoding="utf-8")
            subprocess.run(["git", "add", "file.txt"], cwd=str(work), check=True)
            subprocess.run(["git", "commit", "-m", "c3"], cwd=str(work), check=True, capture_output=True)
            p3 = subprocess.run(["bash", "./git-push-both.sh", "main"], cwd=str(work), capture_output=True, text=True, check=False)
            self.assertEqual(p3.returncode, 0, p3.stdout + p3.stderr)
            cur_branch = subprocess.check_output(["git", "branch", "--show-current"], cwd=str(work), text=True).strip()
            self.assertEqual(cur_branch, "main")
            gl_content_v3 = subprocess.check_output(["git", f"--git-dir={gl}", "show", "main:file.txt"], text=True)
            self.assertEqual(gl_content_v3, "v3\n")


class SessionBriefTests(unittest.TestCase):
    """Verify SessionStart briefing hook on non-research and AFR workspaces."""

    def test_silent_on_non_research_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, err = run_hook(
                ["python3", "./hooks/session-brief.py"],
                {"cwd": tmp, "hookEventName": "SessionStart"},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual((rc, out, err), (0, {}, ""))

    def test_brief_reports_git_next_task_handoff_pipeline_and_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            subprocess.run(["git", "init", "-b", "research/test", str(ws)], check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(ws), check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(ws), check=True)
            (ws / "AGENTS.md").write_text("# AGENTS\n" + ("x" * 21000), encoding="utf-8")
            (ws / "next-session-prompts.md").write_text(
                "## Prompt A -- Prove Lemma 2 <- NEXT\n\n## Tooling reminders\n# DONE\n## Prompt Z -- Old\n",
                encoding="utf-8",
            )
            (ws / "handoff").mkdir()
            (ws / "handoff" / "INBOX.md").write_text(
                "\n".join(
                    [
                        "| id | from -> to | status | subject |",
                        "|---|---|---|---|",
                        r"| 2026-12-01-01 | codex (Codex) -> antigravity (Gemini) | OPEN | Check \| sign |",
                        "| 2026-12-01-02 | antigravity (Gemini) -> codex (Codex) | OPEN | Outgoing |",
                        "| 2026-12-01-03 | codex -> antigravity | CLOSED | Done |",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / ".agents").mkdir()
            (ws / ".agents" / "pipeline-map.tsv").write_text(
                "numerics/a.py\tPipeline/missing.md\n", encoding="utf-8"
            )
            (ws / "Pipeline").mkdir()
            (ws / "Pipeline" / "README.md").write_text("# README\n", encoding="utf-8")
            (ws / "Pipeline" / "orphan.md").write_text("# orphan\n", encoding="utf-8")
            subprocess.run(
                [
                    "git",
                    "add",
                    "AGENTS.md",
                    "next-session-prompts.md",
                    "handoff/INBOX.md",
                    ".agents/pipeline-map.tsv",
                    "Pipeline/README.md",
                    "Pipeline/orphan.md",
                ],
                cwd=str(ws),
                check=True,
            )
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(ws), check=True, capture_output=True)
            (ws / "dirty.txt").write_text("untracked\n", encoding="utf-8")

            rc, out, err = run_hook(
                ["python3", "./hooks/session-brief.py"],
                {"cwd": str(ws), "hookEventName": "SessionStart"},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc, 0, err)
            msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("research/test (1 dirty file)", msg)
            self.assertIn("Prompt A -- Prove Lemma 2 <- NEXT", msg)
            self.assertIn("1 OPEN for antigravity (2026-12-01-01; 2 total OPEN)", msg)
            self.assertIn("missing_doc=1", msg)
            self.assertIn("orphan=1", msg)
            self.assertIn("approaching 24 KB rule cap", msg)

            # Detached HEAD reports detached instead of HEAD.
            subprocess.run(["git", "add", "dirty.txt"], cwd=str(ws), check=True)
            subprocess.run(["git", "commit", "-m", "clean"], cwd=str(ws), check=True, capture_output=True)
            subprocess.run(["git", "checkout", "--detach"], cwd=str(ws), check=True, capture_output=True)
            rc_det, out_det, err_det = run_hook(
                ["python3", "./hooks/session-brief.py"],
                {"cwd": str(ws), "hookEventName": "SessionStart"},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc_det, 0, err_det)
            self.assertIn("Git: detached (clean)", out_det["injectSteps"][0]["systemMessage"]["systemMessage"])


class WorkflowScriptsTests(unittest.TestCase):
    """Verify run_workflow scripts compile with top-level await and run cleanly."""

    def _run_top_level_await(self, script_path: Path, namespace: dict[str, Any]) -> None:
        src = script_path.read_text(encoding="utf-8")
        code = compile(src, str(script_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

        async def _runner() -> None:
            res = eval(code, namespace)
            if asyncio.iscoroutine(res):
                await res

        asyncio.run(_runner())

    def test_audit_claim_workflow(self) -> None:
        script_file = RESEARCH_CORE / "workflows" / "audit_claim.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            code_path = ws / "numerics" / "check.py"
            code_path.parent.mkdir(parents=True)
            code_path.write_text(
                "def gate(label, ok):\n    assert ok, label\n\ngate('symmetry passes', True)\n",
                encoding="utf-8",
            )
            (ws / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")

            recorded_prompts: list[str] = []
            logs: list[str] = []

            async def fake_agent(prompt=None, schema=None, role=None, type_name="self", workspace="inherit", model=None):
                recorded_prompts.append(prompt or "")
                verdict = "OVERCLAIMED" if role == "Check-Body Falsifier" else "SUPPORTED"
                return {
                    "angle": role,
                    "verdict": verdict,
                    "weakest_supported_claim": "symmetry check passed on literal True",
                    "findings": ["vacuous gate body"] if verdict == "OVERCLAIMED" else [],
                    "vacuous_checks": ["symmetry passes"] if verdict == "OVERCLAIMED" else [],
                    "missing_evidence": [],
                }

            async def fake_parallel(items, fn):
                return await asyncio.gather(*(fn(item) for item in items))

            ns = {
                "__file__": str(script_file),
                "WORKSPACES": (str(ws),),
                "args": {
                    "claim": "Exact symmetry proved for all N",
                    "artifacts": ["numerics/check.py"],
                    "report_path": "audits/claim-report.md",
                },
                "log": lambda *a: logs.append(" ".join(str(x) for x in a)),
                "phase": lambda name: logs.append(f"PHASE:{name}"),
                "agent": fake_agent,
                "parallel": fake_parallel,
            }
            self._run_top_level_await(script_file, ns)
            res = ns["result"]
            self.assertEqual(res["overall_verdict"], "OVERCLAIMED")
            self.assertTrue(res["disagreement"])
            self.assertEqual(res["gate_audit_exit"], 0)
            self.assertEqual(len(recorded_prompts), 3)
            self.assertTrue((ws / "audits" / "claim-report.md").is_file())
            report_txt = (ws / "audits" / "claim-report.md").read_text(encoding="utf-8")
            self.assertIn("DISAGREEMENT across angles", report_txt)

            # Empty artifacts must raise ValueError.
            ns_bad = dict(ns, args={"claim": "x", "artifacts": []})
            with self.assertRaises(ValueError):
                self._run_top_level_await(script_file, ns_bad)

            # Inline mode (__file__ omitted) skips disabled entry; unknown verdict -> UNVERIFIABLE; pipes/newlines escaped.
            decoy_root = ws / "decoy_plugins" / "research-core" / "skills" / "claim-audit"
            decoy_root.mkdir(parents=True)
            (ws / "decoy_plugins" / "research-core" / "plugin.json").write_text('{"name":"research-core"}', encoding="utf-8")
            (decoy_root / "gate_audit.sh").write_text("#!/bin/sh\necho DECOY_RAN\n", encoding="utf-8")
            (ws / ".agents").mkdir()
            (ws / ".agents" / "plugins.json").write_text(
                json.dumps({"entries": [{"path": "./decoy_plugins", "enabled": False, "include_only": ["research-core"]}]}),
                encoding="utf-8",
            )

            async def bogus_agent(prompt=None, schema=None, role=None, type_name="self", workspace="inherit", model=None):
                return {
                    "angle": role,
                    "verdict": "" if role == "Check-Body Falsifier" else "SUPPORTED",
                    "weakest_supported_claim": "line1\nline2 | pipe",
                    "findings": [],
                    "vacuous_checks": [],
                    "missing_evidence": [],
                }

            ns_inline = {
                "WORKSPACES": (str(ws),),
                "args": {
                    "claim": "Claim | a\nb",
                    "artifacts": ["numerics/check.py"],
                    "report_path": "~/claim-tilde.md",
                },
                "log": lambda *a: logs.append(" ".join(str(x) for x in a)),
                "phase": lambda name: logs.append(f"PHASE:{name}"),
                "agent": bogus_agent,
                "parallel": fake_parallel,
            }
            home_dir = ws / "fake_home"
            home_dir.mkdir()
            old_home = os.environ.get("HOME")
            os.environ["HOME"] = str(home_dir)
            try:
                self._run_top_level_await(script_file, ns_inline)
            finally:
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home
            res_inline = ns_inline["result"]
            self.assertEqual(res_inline["overall_verdict"], "UNVERIFIABLE")
            self.assertIsNone(res_inline["gate_audit_exit"])
            inline_md = (home_dir / "claim-tilde.md").read_text(encoding="utf-8")
            self.assertIn(r"line1 line2 \| pipe", inline_md)
            self.assertIn("`UNVERIFIABLE`", inline_md)
            self.assertNotIn("``", inline_md)

            # Overwrite guard on artifacts (direct and via symlink).
            sym_art = ws / "sym_check.py"
            sym_art.symlink_to("numerics/check.py")
            orig_code = code_path.read_text(encoding="utf-8")
            for bad_rep in ("numerics/check.py", "sym_check.py"):
                ns_ow = dict(ns, args={"claim": "x", "artifacts": ["numerics/check.py"], "report_path": bad_rep})
                with self.assertRaises(ValueError):
                    self._run_top_level_await(script_file, ns_ow)
                self.assertEqual(code_path.read_text(encoding="utf-8"), orig_code)

    def test_audit_doc_workflow(self) -> None:
        script_file = RESEARCH_CORE / "workflows" / "audit_doc.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            doc = ws / "notes.md"
            original_text = "# Notes\n\nTheorem proved for all cases.\n"
            doc.write_text(original_text, encoding="utf-8")
            (ws / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")

            logs: list[str] = []

            async def fake_agent(prompt=None, schema=None, role=None, type_name="self", workspace="inherit", model=None):
                if role and role.startswith("Sweep "):
                    return {
                        "claims": [
                            {
                                "id": "C1",
                                "where": "L3",
                                "claim": "Theorem proved for all cases.",
                                "evidence": ["notes.md"],
                            }
                        ]
                    }
                return {
                    "id": "C1",
                    "verdict": "UNSUPPORTED",
                    "type_as_written": "UNTYPED",
                    "weakest_supported_statement": "Assertion appears without proof.",
                    "safe_to_rely_on": "no -- supply derivation",
                    "breaks": ["[BLOCKING] No proof linked"],
                    "drift": "none",
                    "unstated_assumptions": ["domain unspecified"],
                    "not_checked": "external scripts",
                }

            async def fake_parallel(items, fn):
                return await asyncio.gather(*(fn(item) for item in items))

            ns = {
                "__file__": str(script_file),
                "WORKSPACES": (str(ws),),
                "args": {
                    "doc_path": "notes.md",
                    "report_path": "audits/doc-report.md",
                },
                "log": lambda *a: logs.append(" ".join(str(x) for x in a)),
                "phase": lambda name: logs.append(f"PHASE:{name}"),
                "agent": fake_agent,
                "parallel": fake_parallel,
            }
            self._run_top_level_await(script_file, ns)
            res = ns["result"]
            self.assertEqual(res["doc_lint_exit"], 0)
            self.assertEqual(len(res["audited"]), 1)
            self.assertEqual(res["audited"][0]["verdict"], "UNSUPPORTED")
            self.assertTrue((ws / "audits" / "doc-report.md").is_file())
            self.assertEqual(doc.read_text(encoding="utf-8"), original_text)

            # report_path == doc_path or conventions must refuse without overwriting.
            for bad_rep in ("notes.md", "AGENTS.md"):
                orig_target = (ws / bad_rep).read_text(encoding="utf-8")
                ns_overwrite = dict(ns, args={"doc_path": "notes.md", "report_path": bad_rep})
                with self.assertRaises(ValueError):
                    self._run_top_level_await(script_file, ns_overwrite)
                self.assertEqual((ws / bad_rep).read_text(encoding="utf-8"), orig_target)

            # None/empty verdict normalizes to UNVERIFIABLE (no empty backticks).
            async def none_verdict_agent(**kwargs):
                return {
                    "id": "C1",
                    "verdict": None,
                    "type_as_written": "UNTYPED",
                    "weakest_supported_statement": "Assertion appears without proof.",
                    "safe_to_rely_on": "no",
                    "breaks": [],
                    "drift": "none",
                    "unstated_assumptions": [],
                    "not_checked": "none",
                }

            ns_none = dict(
                ns,
                args={"doc_path": "notes.md", "claims": [{"id": "C1", "where": "L3", "claim": "x", "evidence": []}], "report_path": "audits/none-rep.md"},
                agent=none_verdict_agent,
            )
            self._run_top_level_await(script_file, ns_none)
            none_md = (ws / "audits" / "none-rep.md").read_text(encoding="utf-8")
            self.assertIn("`UNVERIFIABLE`", none_md)
            self.assertNotIn("``", none_md)
            self.assertNotIn("`None`", none_md)

            # max_claims <= 0 must raise ValueError.
            for bad_max in (0, -1):
                ns_max = dict(ns, args={"doc_path": "notes.md", "max_claims": bad_max})
                with self.assertRaises(ValueError):
                    self._run_top_level_await(script_file, ns_max)

            # Empty doc (doc_lint exit 3) fails fast before calling Sweep agent.
            empty_doc = ws / "empty.md"
            empty_doc.write_text("", encoding="utf-8")
            called_on_empty = False

            async def guard_agent(**kwargs):
                nonlocal called_on_empty
                called_on_empty = True
                return {}

            ns_empty = dict(ns, args={"doc_path": "empty.md"}, agent=guard_agent)
            with self.assertRaises(ValueError):
                self._run_top_level_await(script_file, ns_empty)
            self.assertFalse(called_on_empty)


class DoctorTests(unittest.TestCase):
    """Verify doctor.py catches broken workspaces and passes clean ones."""

    def test_doctor_on_bootstrapped_and_broken_workspaces(self) -> None:
        doctor = RESEARCH_CORE / "scripts" / "doctor.py"
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            answers = "\n".join(["Wave Test", "Bob", "y", "n", "n", "y", "y"]) + "\n"
            env = os.environ.copy()
            env["BOOTSTRAP_STDIN"] = "1"
            p_boot = subprocess.run(
                ["sh", str(REPO_ROOT / "scripts" / "bootstrap.sh")],
                input=answers,
                text=True,
                cwd=str(proj),
                env=env,
                capture_output=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(p_boot.returncode, 0, p_boot.stderr + p_boot.stdout)

            p_ok = subprocess.run(
                ["python3", str(doctor), str(proj), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)
            report_ok = json.loads(p_ok.stdout)
            self.assertTrue(report_ok["ok"])
            self.assertEqual(report_ok["counts"]["FAIL"], 0)
            self.assertEqual(report_ok["active_packs"], ["research-core", "research-experiments"])
            ok_statuses = {c["name"]: c["status"] for c in report_ok["checks"]}
            self.assertEqual(ok_statuses["doc-lint"], "PASS")

            # Pack management CLI: enable, idempotent enable, disable, error/conflict/symlink guards.
            p_en = subprocess.run(
                ["python3", str(doctor), str(proj), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_en.returncode, 0, p_en.stderr)
            en_rep = json.loads(p_en.stdout)
            self.assertTrue(en_rep["changed"])
            self.assertEqual(en_rep["active_packs"], ["research-core", "research-experiments", "research-lit"])

            p_en2 = subprocess.run(
                ["python3", str(doctor), str(proj), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_en2.returncode, 0)
            self.assertFalse(json.loads(p_en2.stdout)["changed"])

            p_dis = subprocess.run(
                ["python3", str(doctor), str(proj), "--disable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dis.returncode, 0, p_dis.stderr)
            dis_rep = json.loads(p_dis.stdout)
            self.assertTrue(dis_rep["changed"])
            self.assertEqual(dis_rep["active_packs"], ["research-core", "research-experiments"])

            plugins_snapshot = (proj / ".agents" / "plugins.json").read_text(encoding="utf-8")
            for bad_args, exp_rc in [
                (["--disable-pack", "research-core", "--json"], 2),
                (["--enable-pack", "research-lit", "--disable-pack", "research-lit", "--json"], 2),
                (["--enable-pack", "bogus", "--json"], 2),
            ]:
                p_bad_cli = subprocess.run(
                    ["python3", str(doctor), str(proj), *bad_args],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(p_bad_cli.returncode, exp_rc, bad_args)
                self.assertFalse(json.loads(p_bad_cli.stdout)["ok"])
                self.assertEqual((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"), plugins_snapshot)

            # Disabling a pack when include_only is omitted converts to explicit include_only.
            omit_ws = Path(tmp) / "omit_ws"
            (omit_ws / ".agents").mkdir(parents=True)
            (omit_ws / ".agents" / "plugins.json").write_text(
                json.dumps({"entries": [{"path": str(REPO_ROOT / "plugins")}]}), encoding="utf-8"
            )
            p_dis_omit = subprocess.run(
                ["python3", str(doctor), str(omit_ws), "--disable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dis_omit.returncode, 0, p_dis_omit.stderr)
            self.assertEqual(json.loads(p_dis_omit.stdout)["active_packs"], ["research-core", "research-experiments"])

            # Disabling a single-plugin entry sets enabled=False without disabling research-core.
            split_ws = Path(tmp) / "split_ws"
            (split_ws / ".agents").mkdir(parents=True)
            (split_ws / ".agents" / "plugins.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {"path": str(RESEARCH_CORE)},
                            {"path": str(RESEARCH_LIT)},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            p_dis_single = subprocess.run(
                ["python3", str(doctor), str(split_ws), "--disable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dis_single.returncode, 0, p_dis_single.stderr)
            split_cfg = json.loads((split_ws / ".agents" / "plugins.json").read_text(encoding="utf-8"))
            self.assertIsNone(split_cfg["entries"][0].get("enabled", None))
            self.assertFalse(split_cfg["entries"][1]["enabled"])
            self.assertEqual(json.loads(p_dis_single.stdout)["active_packs"], ["research-core"])

            # Re-enabling a disabled single-plugin entry restores enabled=True cleanly.
            p_reen_single = subprocess.run(
                ["python3", str(doctor), str(split_ws), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_reen_single.returncode, 0, p_reen_single.stderr + p_reen_single.stdout)
            reen_rep = json.loads(p_reen_single.stdout)
            self.assertTrue(reen_rep["changed"])
            self.assertEqual(reen_rep["active_packs"], ["research-core", "research-lit"])
            split_cfg_after = json.loads((split_ws / ".agents" / "plugins.json").read_text(encoding="utf-8"))
            self.assertTrue(split_cfg_after["entries"][1]["enabled"])

            # Filesystem type collisions (.agents is a file; plugins.json is a directory) return JSON exit 1 without tracebacks.
            file_agents_ws = Path(tmp) / "file_agents_ws"
            file_agents_ws.mkdir()
            (file_agents_ws / ".agents").write_text("not a dir\n", encoding="utf-8")
            p_fa = subprocess.run(
                ["python3", str(doctor), str(file_agents_ws), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_fa.returncode, 1)
            self.assertFalse(json.loads(p_fa.stdout)["ok"])

            dir_pjson_ws = Path(tmp) / "dir_pjson_ws"
            (dir_pjson_ws / ".agents" / "plugins.json").mkdir(parents=True)
            p_dp = subprocess.run(
                ["python3", str(doctor), str(dir_pjson_ws), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_dp.returncode, 1)
            self.assertFalse(json.loads(p_dp.stdout)["ok"])

            # Disabled entry with missing path is ignored; corrupt child plugin.json is not silently PASS.
            mixed_ws = Path(tmp) / "mixed_ws"
            (mixed_ws / ".agents").mkdir(parents=True)
            (mixed_ws / "AGENTS.md").write_text("# AGENTS\n## Files\n- AGENTS.md\n## Current status\nok\n", encoding="utf-8")
            bad_plug_root = mixed_ws / "plug_root"
            for pname in ("research-core", "research-lit"):
                shutil.copytree(REPO_ROOT / "plugins" / pname, bad_plug_root / pname)
            (bad_plug_root / "research-lit" / "plugin.json").write_text("{corrupt", encoding="utf-8")
            (mixed_ws / ".agents" / "plugins.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {"path": "/no/such/disabled/path", "enabled": False},
                            {"path": str(bad_plug_root), "include_only": ["research-core", "research-lit"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            p_mix = subprocess.run(["python3", str(doctor), str(mixed_ws), "--json"], capture_output=True, text=True, check=False)
            self.assertEqual(p_mix.returncode, 0, p_mix.stdout)
            mix_rep = json.loads(p_mix.stdout)
            self.assertEqual(mix_rep["active_packs"], ["research-core"])
            mix_checks = {c["name"]: c for c in mix_rep["checks"]}
            self.assertEqual(mix_checks["plugins.json"]["status"], "WARN")

            # Missing project_dir with --enable-pack exits 1 and creates nothing.
            no_proj = Path(tmp) / "no_proj_pack"
            p_noproj = subprocess.run(
                ["python3", str(doctor), str(no_proj), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_noproj.returncode, 1)
            self.assertFalse(no_proj.exists())

            # Missing .agents/plugins.json: --disable-pack fails without creating; --enable-pack creates valid file.
            fresh_ws = Path(tmp) / "fresh_ws"
            fresh_ws.mkdir()
            p_fresh_dis = subprocess.run(
                ["python3", str(doctor), str(fresh_ws), "--disable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_fresh_dis.returncode, 1)
            self.assertFalse((fresh_ws / ".agents").exists())
            p_fresh_en = subprocess.run(
                ["python3", str(doctor), str(fresh_ws), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_fresh_en.returncode, 0, p_fresh_en.stderr)
            self.assertEqual(json.loads(p_fresh_en.stdout)["active_packs"], ["research-core", "research-lit"])

            # Malformed include_only or missing pack under path exits 1 without modifying plugins.json.
            mal_ws = Path(tmp) / "mal_ws"
            (mal_ws / ".agents").mkdir(parents=True)
            for bad_content in (
                '{"entries": [{"path": "' + str(REPO_ROOT / "plugins") + '", "include_only": "research-core"}]}',
                '{"entries": [{"path": "' + str(RESEARCH_CORE) + '", "include_only": ["research-core"]}]}',
            ):
                (mal_ws / ".agents" / "plugins.json").write_text(bad_content, encoding="utf-8")
                p_mal = subprocess.run(
                    ["python3", str(doctor), str(mal_ws), "--enable-pack", "research-lit", "--json"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(p_mal.returncode, 1)
                self.assertEqual((mal_ws / ".agents" / "plugins.json").read_text(encoding="utf-8"), bad_content)

            # Typo pack in include_only yields WARN for plugins.json check.
            typo_ws = Path(tmp) / "typo_ws"
            (typo_ws / ".agents").mkdir(parents=True)
            (typo_ws / "AGENTS.md").write_text("# AGENTS\n## Files\n- AGENTS.md\n## Current status\nok\n", encoding="utf-8")
            (typo_ws / ".agents" / "plugins.json").write_text(
                json.dumps({"entries": [{"path": str(REPO_ROOT / "plugins"), "include_only": ["research-core", "research-typo"]}]}),
                encoding="utf-8",
            )
            p_typo = subprocess.run(["python3", str(doctor), str(typo_ws), "--json"], capture_output=True, text=True, check=False)
            self.assertEqual(p_typo.returncode, 0, p_typo.stdout)
            typo_checks = {c["name"]: c for c in json.loads(p_typo.stdout)["checks"]}
            self.assertEqual(typo_checks["plugins.json"]["status"], "WARN")
            self.assertNotIn("--disable-pack", typo_checks["plugins.json"]["fix"])

            # Symlinked .agents/plugins.json remains a symlink after --enable-pack.
            sym_ws = Path(tmp) / "sym_ws"
            (sym_ws / ".agents").mkdir(parents=True)
            real_cfg = Path(tmp) / "real_plugins.json"
            real_cfg.write_text(
                json.dumps({"entries": [{"path": str(REPO_ROOT / "plugins"), "include_only": ["research-core"]}]}),
                encoding="utf-8",
            )
            sym_cfg = sym_ws / ".agents" / "plugins.json"
            sym_cfg.symlink_to(real_cfg)
            p_sym = subprocess.run(
                ["python3", str(doctor), str(sym_ws), "--enable-pack", "research-lit", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_sym.returncode, 0, p_sym.stderr)
            self.assertTrue(sym_cfg.is_symlink())
            self.assertEqual(json.loads(p_sym.stdout)["active_packs"], ["research-core", "research-lit"])

            # Empty AGENTS.md -> FAIL; dirty detached HEAD -> WARN; parent git repo must not hijack non-git child pipeline-coverage.
            empty_ws = Path(tmp) / "parent_git" / "sub_nongit"
            parent_git = empty_ws.parent
            subprocess.run(["git", "init", "-b", "main", str(parent_git)], check=True, capture_output=True)
            (parent_git / ".agents").mkdir()
            (parent_git / ".agents" / "pipeline-map.tsv").write_text("x.py\tPipeline/missing.md\n", encoding="utf-8")
            empty_ws.mkdir(parents=True)
            (empty_ws / "AGENTS.md").write_text("", encoding="utf-8")
            (empty_ws / "Pipeline").mkdir()
            (empty_ws / "Pipeline" / "stage.md").write_text("# stage\n", encoding="utf-8")
            p_empty_ws = subprocess.run(
                ["python3", str(doctor), str(empty_ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_empty_ws.returncode, 1)
            empty_statuses = {c["name"]: c["status"] for c in json.loads(p_empty_ws.stdout)["checks"]}
            self.assertEqual(empty_statuses["AGENTS.md"], "FAIL")
            self.assertEqual(empty_statuses["pipeline-coverage"], "WARN")

            # Non-existent project_dir fails cleanly with project-dir FAIL and valid JSON.
            missing_dir = Path(tmp) / "does_not_exist_dir"
            p_missing = subprocess.run(
                ["python3", str(doctor), str(missing_dir), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_missing.returncode, 1)
            miss_rep = json.loads(p_missing.stdout)
            self.assertFalse(miss_rep["ok"])
            self.assertEqual(miss_rep["checks"][0]["name"], "project-dir")
            self.assertEqual(miss_rep["checks"][0]["status"], "FAIL")

            # Dirty detached HEAD in proj warns instead of passing git-repo.
            subprocess.run(["git", "config", "user.name", "Bob"], cwd=str(proj), check=True)
            subprocess.run(["git", "config", "user.email", "b@example.com"], cwd=str(proj), check=True)
            subprocess.run(["git", "add", "AGENTS.md"], cwd=str(proj), check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(proj), check=True, capture_output=True)
            subprocess.run(["git", "checkout", "--detach"], cwd=str(proj), check=True, capture_output=True)
            p_det = subprocess.run(["python3", str(doctor), str(proj), "--json"], capture_output=True, text=True, check=False)
            det_statuses = {c["name"]: c["status"] for c in json.loads(p_det.stdout)["checks"]}
            self.assertEqual(det_statuses["git-repo"], "WARN")

            # Break plugins.json, AGENTS.md size, pipeline map, and handoff hx.sh.
            (proj / ".agents" / "plugins.json").write_text("{bad json", encoding="utf-8")
            (proj / "AGENTS.md").write_text("# AGENTS\n" + ("a" * 24500), encoding="utf-8")
            (proj / ".agents" / "pipeline-map.tsv").write_text(
                "numerics/a.py\tPipeline/missing.md\n", encoding="utf-8"
            )
            hx = proj / "handoff" / "hx.sh"
            hx.write_text("#!/bin/sh\necho 'FAIL: stub'\nexit 1\n", encoding="utf-8")
            hx.chmod(0o755)

            p_bad = subprocess.run(
                ["python3", str(doctor), str(proj), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_bad.returncode, 1, p_bad.stdout + p_bad.stderr)
            report_bad = json.loads(p_bad.stdout)
            statuses = {c["name"]: c["status"] for c in report_bad["checks"]}
            for fail_name in ("plugins.json", "AGENTS.md", "doc-lint", "pipeline-coverage", "handoff-lint"):
                self.assertEqual(statuses[fail_name], "FAIL", fail_name)


class ResearchExperimentsTests(unittest.TestCase):
    """Verify run_logged.py provenance tracking and check_figures.py."""

    def test_run_logged_provenance_and_find(self) -> None:
        run_logged = RESEARCH_EXPERIMENTS / "scripts" / "run_logged.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            subprocess.run(["git", "init", "-b", "research/exp", str(ws)], check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Exp"], cwd=str(ws), check=True)
            subprocess.run(["git", "config", "user.email", "e@example.com"], cwd=str(ws), check=True)
            (ws / "sim.py").write_text(
                "from pathlib import Path\nPath('out/res.txt').parent.mkdir(parents=True, exist_ok=True)\nPath('out/res.txt').write_text('value=1\\n')\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "sim.py"], cwd=str(ws), check=True)
            subprocess.run(["git", "commit", "-m", "add sim"], cwd=str(ws), check=True, capture_output=True)

            p1 = subprocess.run(
                [
                    "python3",
                    str(run_logged),
                    "--tag",
                    "test1",
                    "--seed",
                    "42",
                    "--out",
                    "out/res.txt",
                    "--cwd",
                    str(ws),
                    "--",
                    "python3",
                    "sim.py",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            ledger_rows = [json.loads(line) for line in (ws / "runs" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(ledger_rows), 1)
            self.assertEqual(ledger_rows[0]["git_branch"], "research/exp")
            self.assertTrue(ledger_rows[0]["git_commit"])
            self.assertFalse(ledger_rows[0]["git_dirty"])
            self.assertEqual(ledger_rows[0]["seed"], "42")
            self.assertEqual(ledger_rows[0]["tag"], "test1")
            self.assertTrue(ledger_rows[0]["outputs"][0]["sha256"])

            p_find_ok = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--find", "out/res.txt", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_find_ok.returncode, 0, p_find_ok.stderr)
            self.assertEqual(json.loads(p_find_ok.stdout)["status"], "MATCH")

            (ws / "out" / "res.txt").write_text("value=999\n", encoding="utf-8")
            p_find_mod = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--find", "out/res.txt", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_find_mod.returncode, 0, p_find_mod.stderr)
            self.assertEqual(json.loads(p_find_mod.stdout)["status"], "MODIFIED_SINCE_RUN")

            p_fail = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--tag", "broken", "--", "python3", "-c", "import sys; sys.exit(3)"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_fail.returncode, 3)

            p_tail = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--tail", "2", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_tail.returncode, 0, p_tail.stderr)
            tail_rows = json.loads(p_tail.stdout)
            self.assertEqual(len(tail_rows), 2)
            self.assertEqual(tail_rows[1]["exit_code"], 3)

            # A failed run sharing --out must NOT shadow an earlier successful run on --find.
            subprocess.run(
                [
                    "python3",
                    str(run_logged),
                    "--cwd",
                    str(ws),
                    "--tag",
                    "ok_before_fail",
                    "--out",
                    "out/res.txt",
                    "--",
                    "python3",
                    "sim.py",
                ],
                check=True,
                capture_output=True,
            )
            subprocess.run(
                [
                    "python3",
                    str(run_logged),
                    "--cwd",
                    str(ws),
                    "--tag",
                    "fail_same_out",
                    "--out",
                    "out/res.txt",
                    "--",
                    "python3",
                    "-c",
                    "import sys; sys.exit(2)",
                ],
                check=False,
                capture_output=True,
            )
            p_find_ok2 = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--find", "out/res.txt", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            find_res = json.loads(p_find_ok2.stdout)
            self.assertEqual(find_res["status"], "MATCH")
            self.assertEqual(find_res["run"]["tag"], "ok_before_fail")
            self.assertEqual(find_res["run"]["exit_code"], 0)

            # Missing executable exits 127 cleanly and records a ledger row.
            p_missing_cmd = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--tag", "nocmd", "--", "afr_no_such_cmd_xyz"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_missing_cmd.returncode, 127)
            tail_last = json.loads(
                subprocess.check_output(
                    ["python3", str(run_logged), "--cwd", str(ws), "--tail", "1", "--json"], text=True
                )
            )
            self.assertEqual(tail_last[0]["exit_code"], 127)

            # --out dir and symlink preserve path and directory metadata.
            (ws / "outdir").mkdir()
            sym = ws / "sym_res.txt"
            sym.symlink_to("out/res.txt")
            subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--out", "outdir", "--out", "sym_res.txt", "--", "python3", "-c", "pass"],
                check=True,
                capture_output=True,
            )
            dir_sym_row = json.loads(
                subprocess.check_output(
                    ["python3", str(run_logged), "--cwd", str(ws), "--tail", "1", "--json"], text=True
                )
            )[0]
            self.assertTrue(dir_sym_row["outputs"][0]["is_dir"])
            self.assertEqual(dir_sym_row["outputs"][1]["path"], "sym_res.txt")

            # --find on tracked directory returns DIR_EXISTS (not FILE_MISSING).
            p_find_dir = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--find", "outdir", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_find_dir.returncode, 0, p_find_dir.stderr)
            dir_res = json.loads(p_find_dir.stdout)
            self.assertEqual(dir_res["status"], "DIR_EXISTS")
            self.assertTrue(dir_res["exists"])

            # Exec format error (ENOEXEC) exits 126 cleanly and writes ledger row.
            bad_exec = ws / "bad_exec.sh"
            bad_exec.write_bytes(b"\x7fELFnot_valid")
            bad_exec.chmod(0o755)
            p_enoexec = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--tag", "badexec", "--", "./bad_exec.sh"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_enoexec.returncode, 126)
            enoexec_row = json.loads(
                subprocess.check_output(
                    ["python3", str(run_logged), "--cwd", str(ws), "--tail", "1", "--json"], text=True
                )
            )[0]
            self.assertEqual(enoexec_row["tag"], "badexec")
            self.assertEqual(enoexec_row["exit_code"], 126)

            # Non-existent --cwd exits 2 cleanly and must NOT create directories.
            missing_cwd = Path(tmp) / "no_such_cwd"
            p_no_cwd = subprocess.run(
                ["python3", str(run_logged), "--cwd", str(missing_cwd), "--", "true"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_no_cwd.returncode, 2)
            self.assertIn("working directory does not exist", p_no_cwd.stderr)
            self.assertFalse(missing_cwd.exists())

            # Symlinked --cwd paired with absolute --out under symlink normalizes cleanly.
            link_ws = Path(tmp) / "link_ws"
            link_ws.symlink_to(ws)
            subprocess.run(
                [
                    "python3",
                    str(run_logged),
                    "--cwd",
                    str(link_ws),
                    "--tag",
                    "symcwd",
                    "--out",
                    str(link_ws / "out" / "res.txt"),
                    "--",
                    "python3",
                    "-c",
                    "pass",
                ],
                check=True,
                capture_output=True,
            )
            symcwd_row = json.loads(
                subprocess.check_output(
                    ["python3", str(run_logged), "--cwd", str(ws), "--tail", "1", "--json"], text=True
                )
            )[0]
            self.assertEqual(symcwd_row["outputs"][0]["path"], "out/res.txt")

            # Zero-commit git repo produces distinct git_diff_sha256 for distinct staged edits.
            zero_ws = Path(tmp) / "zero_git"
            subprocess.run(["git", "init", "-b", "main", str(zero_ws)], check=True, capture_output=True)
            (zero_ws / "m.py").write_text("x = 1\n", encoding="utf-8")
            subprocess.run(["git", "add", "m.py"], cwd=str(zero_ws), check=True)
            subprocess.run(["python3", str(run_logged), "--cwd", str(zero_ws), "--", "python3", "-c", "pass"], check=True)
            (zero_ws / "m.py").write_text("x = 2\n", encoding="utf-8")
            subprocess.run(["git", "add", "m.py"], cwd=str(zero_ws), check=True)
            subprocess.run(["python3", str(run_logged), "--cwd", str(zero_ws), "--", "python3", "-c", "pass"], check=True)
            zero_rows = [json.loads(ln) for ln in (zero_ws / "runs" / "ledger.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertNotEqual(zero_rows[0]["git_diff_sha256"], zero_rows[1]["git_diff_sha256"])

    def test_check_figures_map_ledger_and_staleness(self) -> None:
        run_logged = RESEARCH_EXPERIMENTS / "scripts" / "run_logged.py"
        check_figs = RESEARCH_EXPERIMENTS / "scripts" / "check_figures.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "figures").mkdir()
            (ws / "numerics").mkdir()
            (ws / ".agents").mkdir()

            gen_a = ws / "numerics" / "gen_a.py"
            gen_a.write_text("# generator a\n", encoding="utf-8")
            plot_a = ws / "figures" / "plot_a.pdf"
            plot_a.write_bytes(b"%PDF-1.4 plot_a\n")
            base_mtime = plot_a.stat().st_mtime
            os.utime(gen_a, (base_mtime - 10, base_mtime - 10))
            os.utime(plot_a, (base_mtime, base_mtime))

            (ws / ".agents" / "figure-map.tsv").write_text(
                "figures/plot_a.pdf\tnumerics/gen_a.py\n", encoding="utf-8"
            )
            (ws / "figures" / "unmapped.png").write_bytes(b"PNG")
            (ws / "figures" / "ignored.pdf").write_bytes(b"%PDF")

            subprocess.run(
                [
                    "python3",
                    str(run_logged),
                    "--cwd",
                    str(ws),
                    "--out",
                    "figures/plot_b.pdf",
                    "--",
                    "python3",
                    "-c",
                    "from pathlib import Path; Path('figures/plot_b.pdf').write_bytes(b'%PDF-1.4 b\\n')",
                ],
                check=True,
                capture_output=True,
            )

            tex = ws / "brief.tex"
            tex.write_text(
                "\n".join(
                    [
                        r"\graphicspath{{figures/}}",
                        r"\includegraphics{plot_a}",
                        r"\includegraphics[width=\linewidth]{figures/plot_b.pdf}",
                        r"\includegraphics{figures/unmapped.png}",
                        r"% \includegraphics{figures/ignored.pdf}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            p_ok = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)
            rep_ok = json.loads(p_ok.stdout)
            by_fig = {item["figure"]: item for item in rep_ok["figures"]}
            self.assertEqual(by_fig["figures/plot_a.pdf"]["reason"], "OK")
            self.assertEqual(by_fig["figures/plot_b.pdf"]["reason"], "OK")
            self.assertEqual(by_fig["figures/unmapped.png"]["reason"], "UNMAPPED")
            self.assertEqual(by_fig["figures/unmapped.png"]["status"], "WARN")
            self.assertNotIn("figures/ignored.pdf", by_fig)

            # Touch gen_a.py newer than plot_a.pdf -> STALE FAIL.
            os.utime(gen_a, (base_mtime + 10, base_mtime + 10))
            p_stale = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_stale.returncode, 1)
            stale_by_fig = {item["figure"]: item for item in json.loads(p_stale.stdout)["figures"]}
            self.assertEqual(stale_by_fig["figures/plot_a.pdf"]["reason"], "STALE")

            # Mutate ledger-tracked plot_b.pdf -> HASH_MISMATCH FAIL.
            (ws / "figures" / "plot_b.pdf").write_bytes(b"%PDF-1.4 tampered\n")
            p_hash = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_hash.returncode, 1)
            hash_by_fig = {item["figure"]: item for item in json.loads(p_hash.stdout)["figures"]}
            self.assertEqual(hash_by_fig["figures/plot_b.pdf"]["reason"], "HASH_MISMATCH")

            # Missing referenced figure -> MISSING_FILE FAIL.
            tex.write_text(tex.read_text(encoding="utf-8") + r"\includegraphics{figures/missing.pdf}" + "\n", encoding="utf-8")
            p_miss = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_miss.returncode, 1)
            miss_by_fig = {item["figure"]: item for item in json.loads(p_miss.stdout)["figures"]}
            self.assertEqual(miss_by_fig["figures/missing.pdf"]["reason"], "MISSING_FILE")

            # Figure in BOTH figure-map.tsv and ledger must still fail on HASH_MISMATCH when tampered.
            (ws / "numerics" / "gen_b.py").write_text("# gen b\n", encoding="utf-8")
            (ws / ".agents" / "figure-map.tsv").write_text(
                "figures/plot_a.pdf\tnumerics/gen_a.py\nfigures/plot_b.pdf\tnumerics/gen_b.py\n",
                encoding="utf-8",
            )
            os.utime(ws / "numerics" / "gen_b.py", (base_mtime - 10, base_mtime - 10))
            p_both_hash = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"], capture_output=True, text=True, check=False
            )
            self.assertEqual(p_both_hash.returncode, 1)
            both_by_fig = {item["figure"]: item for item in json.loads(p_both_hash.stdout)["figures"]}
            self.assertEqual(both_by_fig["figures/plot_b.pdf"]["reason"], "HASH_MISMATCH")

            # Traverse \input{sections/ch1.tex}, nested [alt={[foo]}] + space before {, and ignore \\% comments.
            (ws / "sections").mkdir()
            (ws / "sections" / "ch1.tex").write_text(
                "\n".join(
                    [
                        r"\includegraphics[alt={[foo]}] {figures/in_ch1.pdf}",
                        r"line \\% \includegraphics{figures/ignored_after_newline.pdf}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            tex.write_text(r"\input{sections/ch1}" + "\n", encoding="utf-8")
            p_ch1 = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"], capture_output=True, text=True, check=False
            )
            self.assertEqual(p_ch1.returncode, 1)
            ch1_by_fig = {item["figure"]: item for item in json.loads(p_ch1.stdout)["figures"]}
            self.assertEqual(ch1_by_fig["figures/in_ch1.pdf"]["reason"], "MISSING_FILE")
            self.assertNotIn("figures/ignored_after_newline.pdf", ch1_by_fig)

            # _script_from_command handles -m pkg.mod, versioned python3.12, and ignores -c data.csv.
            (ws / "pkg").mkdir()
            (ws / "pkg" / "mod.py").write_text("# mod\n", encoding="utf-8")
            (ws / "venv_bin").mkdir()
            fake_py = ws / "venv_bin" / "python3.12"
            fake_py.write_text("#!/bin/sh\n", encoding="utf-8")
            (ws / "data.csv").write_text("a,b\n", encoding="utf-8")
            (ws / "figures" / "fig_m.pdf").write_bytes(b"%PDF")
            t_fig = (ws / "figures" / "fig_m.pdf").stat().st_mtime
            os.utime(ws / "pkg" / "mod.py", (t_fig + 20, t_fig + 20))
            os.utime(fake_py, (t_fig + 20, t_fig + 20))
            os.utime(ws / "data.csv", (t_fig + 20, t_fig + 20))
            ledger_lines = [
                json.dumps(
                    {
                        "exit_code": 0,
                        "command": ["python3", "-m", "pkg.mod"],
                        "outputs": [{"path": "figures/fig_m.pdf", "sha256": None}],
                    }
                ),
                json.dumps(
                    {
                        "exit_code": 0,
                        "command": ["venv_bin/python3.12", "numerics/gen_a.py"],
                        "outputs": [{"path": "figures/plot_a.pdf", "sha256": None}],
                    }
                ),
                json.dumps(
                    {
                        "exit_code": 0,
                        "command": ["python3", "-c", "pass", "data.csv"],
                        "outputs": [{"path": "figures/unmapped.png", "sha256": None}],
                    }
                ),
            ]
            (ws / ".agents" / "figure-map.tsv").unlink()
            (ws / "runs").mkdir(exist_ok=True)
            (ws / "runs" / "ledger.jsonl").write_text("\n".join(ledger_lines) + "\n", encoding="utf-8")
            tex.write_text(
                "\n".join(
                    [
                        r"\includegraphics{figures/fig_m.pdf}",
                        r"\includegraphics{figures/plot_a.pdf}",
                        r"\includegraphics{figures/unmapped.png}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            p_cmd = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"], capture_output=True, text=True, check=False
            )
            self.assertEqual(p_cmd.returncode, 1)
            cmd_by_fig = {item["figure"]: item for item in json.loads(p_cmd.stdout)["figures"]}
            self.assertEqual(cmd_by_fig["figures/fig_m.pdf"]["reason"], "STALE")
            self.assertEqual(cmd_by_fig["figures/plot_a.pdf"]["reason"], "STALE")
            self.assertEqual(cmd_by_fig["figures/unmapped.png"]["reason"], "OK")

            # Starred \includegraphics*, symlinked ledger output tampering, map+ledger script staleness,
            # Python -W ignore, bash -e -o pipefail, and env -C sub.
            sym_fig = ws / "figures" / "sym_plot.pdf"
            sym_target = ws / "figures" / "real_plot.pdf"
            sym_target.write_bytes(b"%PDF-real\n")
            sym_fig.symlink_to("real_plot.pdf")
            subprocess.run(
                ["python3", str(run_logged), "--cwd", str(ws), "--out", "figures/sym_plot.pdf", "--", "python3", "-c", "pass"],
                check=True,
                capture_output=True,
            )
            sym_target.write_bytes(b"%PDF-tampered\n")

            (ws / "sub").mkdir()
            sub_gen = ws / "sub" / "gen_sub.py"
            sub_gen.write_text("# sub gen\n", encoding="utf-8")
            fig_sub = ws / "figures" / "fig_sub.pdf"
            fig_sub.write_bytes(b"%PDF-sub\n")
            fig_sh = ws / "figures" / "fig_sh.pdf"
            fig_sh.write_bytes(b"%PDF-sh\n")
            gen_sh = ws / "numerics" / "run.sh"
            gen_sh.write_text("#!/bin/sh\n", encoding="utf-8")
            map_old_gen = ws / "numerics" / "map_old.py"
            map_old_gen.write_text("# old mapped\n", encoding="utf-8")
            led_new_gen = ws / "numerics" / "led_new.py"
            led_new_gen.write_text("# new ledger\n", encoding="utf-8")
            fig_both = ws / "figures" / "fig_both.pdf"
            fig_both.write_bytes(b"%PDF-both\n")

            t_ref = fig_sub.stat().st_mtime
            os.utime(fig_sub, (t_ref, t_ref))
            os.utime(fig_sh, (t_ref, t_ref))
            os.utime(fig_both, (t_ref, t_ref))
            os.utime(map_old_gen, (t_ref - 20, t_ref - 20))
            os.utime(sub_gen, (t_ref + 20, t_ref + 20))
            os.utime(gen_sh, (t_ref + 20, t_ref + 20))
            os.utime(led_new_gen, (t_ref + 20, t_ref + 20))
            os.utime(gen_a, (t_ref + 20, t_ref + 20))

            (ws / ".agents" / "figure-map.tsv").write_text(
                "figures/fig_both.pdf\tnumerics/map_old.py\n", encoding="utf-8"
            )
            import hashlib
            both_sha = hashlib.sha256(fig_both.read_bytes()).hexdigest()
            extra_ledger = [
                json.dumps({"exit_code": 0, "command": ["python3", "-c", "pass"], "outputs": [{"path": "figures/sym_plot.pdf", "sha256": hashlib.sha256(b"%PDF-real\n").hexdigest()}]}),
                json.dumps({"exit_code": 0, "command": ["env", "-C", "sub", "python3", "gen_sub.py"], "outputs": [{"path": "figures/fig_sub.pdf", "sha256": None}]}),
                json.dumps({"exit_code": 0, "command": ["bash", "-e", "-o", "pipefail", "numerics/run.sh"], "outputs": [{"path": "figures/fig_sh.pdf", "sha256": None}]}),
                json.dumps({"exit_code": 0, "command": ["python3", "-W", "ignore", "numerics/led_new.py"], "outputs": [{"path": "figures/fig_both.pdf", "sha256": both_sha}]}),
            ]
            (ws / "runs" / "ledger.jsonl").write_text("\n".join(extra_ledger) + "\n", encoding="utf-8")
            tex.write_text(
                "\n".join(
                    [
                        r"\includegraphics*[width=0.5\textwidth] {figures/sym_plot.pdf}",
                        r"\includegraphics*{figures/fig_sub.pdf}",
                        r"\includegraphics{figures/fig_sh.pdf}",
                        r"\includegraphics{figures/fig_both.pdf}",
                        r"\includegraphics*{figures/missing_star.pdf}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            p_adv = subprocess.run(
                ["python3", str(check_figs), str(ws), "--json"], capture_output=True, text=True, check=False
            )
            self.assertEqual(p_adv.returncode, 1)
            adv_by_fig = {item["figure"]: item for item in json.loads(p_adv.stdout)["figures"]}
            self.assertEqual(adv_by_fig["figures/real_plot.pdf"]["reason"], "HASH_MISMATCH")
            self.assertEqual(adv_by_fig["figures/fig_sub.pdf"]["reason"], "STALE")
            self.assertEqual(adv_by_fig["figures/fig_sh.pdf"]["reason"], "STALE")
            self.assertEqual(adv_by_fig["figures/fig_both.pdf"]["reason"], "STALE")
            self.assertEqual(adv_by_fig["figures/missing_star.pdf"]["reason"], "MISSING_FILE")

            # Non-existent project_dir fails cleanly with MISSING_PROJECT_DIR (exit 1).
            p_miss_proj = subprocess.run(
                ["python3", str(check_figs), str(Path(tmp) / "no_such_proj"), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_miss_proj.returncode, 1)
            self.assertEqual(json.loads(p_miss_proj.stdout)["figures"][0]["reason"], "MISSING_PROJECT_DIR")

            # \includegraphics *, Beamer <2>[...], multi-option [...][...], and run["cwd"] subdir ledger.
            sub_fig = ws / "sub" / "figs" / "f.pdf"
            sub_fig.parent.mkdir(parents=True)
            sub_fig.write_bytes(b"%PDF-sub-original\n")
            sub_ledger = ws / "runs" / "sub_ledger.jsonl"
            subprocess.run(
                [
                    "python3",
                    str(run_logged),
                    "--cwd",
                    str(ws / "sub"),
                    "--ledger",
                    str(sub_ledger),
                    "--out",
                    "figs/f.pdf",
                    "--",
                    "python3",
                    "-c",
                    "pass",
                ],
                check=True,
                capture_output=True,
            )
            sub_fig.write_bytes(b"%PDF-sub-tampered\n")
            sub_tex = ws / "sub_test.tex"
            sub_tex.write_text(
                "\n".join(
                    [
                        r"\includegraphics *[width=1cm]{figures/missing_space_star.pdf}",
                        r"\includegraphics<2>[width=1cm]{figures/missing_beamer.pdf}",
                        r"\includegraphics[width=1cm][draft]{figures/missing_multi.pdf}",
                        r"\includegraphics{sub/figs/f.pdf}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            p_sub = subprocess.run(
                [
                    "python3",
                    str(check_figs),
                    str(ws),
                    "--tex",
                    "sub_test.tex",
                    "--ledger",
                    str(sub_ledger),
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_sub.returncode, 1)
            sub_by_fig = {item["figure"]: item for item in json.loads(p_sub.stdout)["figures"]}
            self.assertEqual(sub_by_fig["figures/missing_space_star.pdf"]["reason"], "MISSING_FILE")
            self.assertEqual(sub_by_fig["figures/missing_beamer.pdf"]["reason"], "MISSING_FILE")
            self.assertEqual(sub_by_fig["figures/missing_multi.pdf"]["reason"], "MISSING_FILE")
            self.assertEqual(sub_by_fig["sub/figs/f.pdf"]["reason"], "HASH_MISMATCH")

            # Explicit missing --tex reports MISSING_TEX_FILE and exits 1.
            p_mtex = subprocess.run(
                ["python3", str(check_figs), str(ws), "--tex", "does_not_exist.tex", "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mtex.returncode, 1)
            self.assertEqual(json.loads(p_mtex.stdout)["figures"][0]["reason"], "MISSING_TEX_FILE")


class ResearchLitTests(unittest.TestCase):
    """Verify check_bib.py BibTeX/LaTeX hygiene and audit_citations.py workflow."""

    def _run_top_level_await(self, script_path: Path, namespace: dict[str, Any]) -> None:
        src = script_path.read_text(encoding="utf-8")
        code = compile(src, str(script_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

        async def _runner() -> None:
            res = eval(code, namespace)
            if asyncio.iscoroutine(res):
                await res

        asyncio.run(_runner())

    def test_check_bib_closure_bibtex_and_findings(self) -> None:
        check_bib_py = RESEARCH_LIT / "scripts" / "check_bib.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "sections").mkdir()
            (ws / "main.tex").write_text(
                "\n".join(
                    [
                        r"\documentclass{article}",
                        r"\begin{document}",
                        r"\input{sections/ch1}",
                        r"\bibliography{refs}",
                        r"\end{document}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "sections" / "ch1.tex").write_text(
                "\n".join(
                    [
                        r"Energy quantization holds \citep[see][p. 2]{einstein1905, missing2025}.",
                        r"Repeated key \cite*<2>[cf.]{dupkey}.",
                        r"\nocite{nocite_ok}",
                        r"\\% \cite{commented_out}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "refs.bib").write_text(
                "\n".join(
                    [
                        r'@string{J = "Phys."}',
                        r"@article{einstein1905,",
                        r"  author = {Albert Einstein},",
                        r"  title = {On a Heuristic Point of View},",
                        r"  year = {1905},",
                        r"  doi = {10.1002/andp.19053220607}",
                        r"}",
                        r"@article{dupkey,",
                        r'  author = "Jane Doe",',
                        r"  title = {Incomplete Duplicate},",
                        r"  doi = {https://doi.org/10.1000/xyz}",
                        r"}",
                        r"@article{dupkey,",
                        r"  author = {Jane Doe},",
                        r"  title = {Second Copy},",
                        r"  year = 2023",
                        r"}",
                        r"@article{nocite_ok,",
                        r"  editor = {Ada Lovelace},",
                        r"  title = {Notes},",
                        r"  date = {1843}",
                        r"}",
                        r"@article{unused2020,",
                        r"  author = {Unused Author},",
                        r"  title = {Unused Title},",
                        r"  year = {2020}",
                        r"}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            p = subprocess.run(
                ["python3", str(check_bib_py), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            rep = json.loads(p.stdout)
            self.assertFalse(rep["ok"])
            reasons_by_key = {(f["reason"], f["key"]): f for f in rep["findings"]}
            self.assertIn(("MISSING_KEY", "missing2025"), reasons_by_key)
            self.assertIn(("DUPLICATE_KEY", "dupkey"), reasons_by_key)
            self.assertIn(("MALFORMED_DOI", "dupkey"), reasons_by_key)
            self.assertIn(("INCOMPLETE_ENTRY", "dupkey"), reasons_by_key)
            self.assertIn(("UNUSED_KEY", "unused2020"), reasons_by_key)
            self.assertNotIn(("MISSING_KEY", "commented_out"), reasons_by_key)
            self.assertNotIn(("UNUSED_KEY", "nocite_ok"), reasons_by_key)

            ctx_by_key = {c["key"]: c for c in rep["cited_contexts"]}
            self.assertIn("einstein1905", ctx_by_key)
            self.assertEqual(ctx_by_key["einstein1905"]["tex"], "sections/ch1.tex")
            self.assertEqual(ctx_by_key["einstein1905"]["bib_entry"]["fields"]["year"], "1905")

            # \nocite{*} suppresses UNUSED_KEY warnings.
            (ws / "sections" / "ch1.tex").write_text(
                r"\nocite{*}" + "\n" + r"\cite{einstein1905}" + "\n", encoding="utf-8"
            )
            p_star = subprocess.run(
                ["python3", str(check_bib_py), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            star_rep = json.loads(p_star.stdout)
            self.assertFalse(any(f["reason"] == "UNUSED_KEY" for f in star_rep["findings"]))

            # Missing .bib file reports MISSING_BIB_FILE (exit 1).
            (ws / "main.tex").write_text(r"\bibliography{missing_refs}" + "\n", encoding="utf-8")
            p_mbib = subprocess.run(
                ["python3", str(check_bib_py), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mbib.returncode, 1)
            self.assertTrue(any(f["reason"] == "MISSING_BIB_FILE" for f in json.loads(p_mbib.stdout)["findings"]))

            # Missing project_dir reports MISSING_PROJECT_DIR (exit 1).
            p_mdir = subprocess.run(
                ["python3", str(check_bib_py), str(ws / "no_such_dir"), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_mdir.returncode, 1)
            self.assertEqual(json.loads(p_mdir.stdout)["findings"][0]["reason"], "MISSING_PROJECT_DIR")

            # Explicit missing --tex reports ONLY MISSING_TEX_FILE even with explicit --bib (exit 1).
            for bib_extra in ([], ["--bib", "refs.bib"]):
                p_tex_miss = subprocess.run(
                    ["python3", str(check_bib_py), str(ws), "--tex", "does_not_exist.tex", *bib_extra, "--json"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(p_tex_miss.returncode, 1)
                miss_reasons = [f["reason"] for f in json.loads(p_tex_miss.stdout)["findings"]]
                self.assertIn("MISSING_TEX_FILE", miss_reasons, bib_extra)
                self.assertNotIn("UNUSED_KEY", miss_reasons, bib_extra)
                if not bib_extra:
                    self.assertEqual(miss_reasons, ["MISSING_TEX_FILE"])

            # Paren entries, braced quotes in "...", % comments anywhere, unclosed @comment, bad key space, \verb**...*.
            (ws / "refs.bib").write_text(
                "\n".join(
                    [
                        r"% @article{fake_pct_comment, author={X}, title={Y}, year={2020}}",
                        r"@comment{ unbalanced { @article{ghost_in_comment, author={X}, title={Y}, year={2020}} }",
                        r"@article{bad key, author={A}, title={Bad Key}, year={2020}}",
                        r"@article(paren_unbal, author={B}, title={1) Unbalanced}, year=2024)",
                        r'@article(paren_quote, author={C}, title={5" display}, year=2024)',
                        r"@article{ % comment, comma",
                        r" c_key, author={A},",
                        r" title = % after eq",
                        r"  {Real} # % after hash",
                        r"  { Title},",
                        r" year = 2024%nospace",
                        r' , note={ok} % unmatched } and "',
                        r"}",
                        r'@article{q_brace, author={F}, title="Say {5" display} world", year=2024}',
                        r'@article(q_paren, author={F}, title="Say {5" display} world", year=2024)',
                        r"@article{concat_doi,",
                        r"  author={D},",
                        r"  % old_title = {Old},",
                        r"  title={Concat Test},",
                        r"  year={2024},",
                        r"  doi = {10.1234/} # {abc}",
                        r"}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "main.tex").write_text(
                "\n".join(
                    [
                        r"\parencites[see]{paren_unbal}[cf.]{paren_quote}",
                        r"\textcites{concat_doi}{m_t}",
                        r"\autocites{m_a1}{m_a2}",
                        r"\Cite{m_cap}",
                        r"\citetitle{m_title}",
                        r"\citefield{m_field}{title}",
                        r"\cite{m_a1}",
                        r"\cites(pre)(post)[p1]{c_key}[p2]{q_brace}",
                        r"\parencites(g1)(g2){q_paren}{g_miss1}",
                        r"\Cites(gpre){g_miss2}{g_miss3}",
                        r"\citeurl{m_url} \footcitetext{m_foottext}",
                        r"\verb|\cite{k_verb}| \verb|100% \cite{k_verb2}| \verb** \cite{k_star_verb} * \cite{k_after_verb}",
                        r"\begin{verbatim}",
                        r"\cite{k_verbatim}",
                        r"\end{verbatim}",
                        r"% \begin{verbatim}",
                        r"\cite{k_after_commented_env}",
                        r"\bibliography{refs}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            p_edge = subprocess.run(
                ["python3", str(check_bib_py), str(ws), "--json"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(p_edge.returncode, 1)
            edge_rep = json.loads(p_edge.stdout)
            edge_findings = {(f["reason"], f["key"]): f for f in edge_rep["findings"]}
            for no_unused in ("fake_pct_comment", "ghost_in_comment", "bad", "c_key", "q_brace", "q_paren"):
                self.assertNotIn(("UNUSED_KEY", no_unused), edge_findings, no_unused)
            for no_inc in ("concat_doi", "paren_unbal", "c_key", "q_brace", "q_paren"):
                self.assertNotIn(("INCOMPLETE_ENTRY", no_inc), edge_findings, no_inc)
            self.assertNotIn(("MALFORMED_DOI", "concat_doi"), edge_findings)
            self.assertNotIn(("MISSING_KEY", "paren_quote"), edge_findings)
            for no_verb in ("k_verb", "k_verb2", "k_star_verb", "k_verbatim"):
                self.assertNotIn(("MISSING_KEY", no_verb), edge_findings, no_verb)
            for mk in (
                "m_t",
                "m_a1",
                "m_a2",
                "m_cap",
                "m_title",
                "m_field",
                "g_miss1",
                "g_miss2",
                "g_miss3",
                "m_url",
                "m_foottext",
                "k_after_verb",
                "k_after_commented_env",
            ):
                self.assertIn(("MISSING_KEY", mk), edge_findings, mk)
            self.assertEqual(edge_findings[("MISSING_KEY", "m_a1")]["location"], "main.tex:3")
            ctx_edge = {
                c["key"]: c["bib_entry"]["fields"]
                for c in edge_rep["cited_contexts"]
                if c.get("bib_entry") is not None
            }
            self.assertEqual(ctx_edge["c_key"]["title"], "Real Title")
            self.assertEqual(ctx_edge["c_key"]["year"], "2024")
            self.assertEqual(ctx_edge["q_brace"]["year"], "2024")
            self.assertEqual(ctx_edge["q_paren"]["year"], "2024")

    def test_audit_citations_workflow(self) -> None:
        script_file = RESEARCH_LIT / "workflows" / "audit_citations.py"
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
            (ws / "main.tex").write_text(
                "\n".join(
                    [
                        r"\cite{einstein1905}",
                        r"Pipe claim \cite{key_pipe}.",
                        r"\bibliography{refs}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "refs.bib").write_text(
                "\n".join(
                    [
                        r"@article{einstein1905, author={A. Einstein}, title={Light}, year={1905}}",
                        r"@article{key_pipe, author={B. Doe}, title={Pipe}, year={2021}}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            logs: list[str] = []

            async def fake_agent(prompt=None, schema=None, role=None, type_name="self", workspace="inherit", model=None):
                key = role.split("Verify ", 1)[1] if role and role.startswith("Verify ") else ""
                if key == "key_pipe":
                    return {
                        "key": key,
                        "metadata_status": None,
                        "claim_support": "",
                        "verified_source": "OpenAlex | arXiv",
                        "discrepancies": ["bad | cell\nline"],
                        "notes": "line1\nline2 | note",
                    }
                return {
                    "key": key,
                    "metadata_status": "VERIFIED",
                    "claim_support": "SUPPORTED",
                    "verified_source": "arXiv + OpenAlex",
                    "discrepancies": [],
                    "notes": "Confirmed.",
                }

            async def fake_parallel(items, fn):
                return await asyncio.gather(*(fn(item) for item in items))

            ns = {
                "__file__": str(script_file),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "report_path": "audits/citations.md",
                },
                "log": lambda *a: logs.append(" ".join(str(x) for x in a)),
                "phase": lambda name: logs.append(f"PHASE:{name}"),
                "agent": fake_agent,
                "parallel": fake_parallel,
            }
            self._run_top_level_await(script_file, ns)
            res = ns["result"]
            self.assertTrue(res["bib_ok"])
            self.assertEqual(res["keys_total"], 2)
            self.assertEqual(res["keys_audited"], 2)
            md = (ws / "audits" / "citations.md").read_text(encoding="utf-8")
            self.assertIn("`UNVERIFIED`", md)
            self.assertIn("`NOT_CHECKED`", md)
            self.assertIn(r"OpenAlex \| arXiv", md)
            self.assertIn(r"line1 line2 \| note", md)
            self.assertNotIn("``", md)

            # Overwrite guards on main.tex, refs.bib, and AGENTS.md.
            for protected in ("main.tex", "refs.bib", "AGENTS.md"):
                orig = (ws / protected).read_text(encoding="utf-8")
                ns_ow = dict(ns, args={"project_dir": ".", "report_path": protected})
                with self.assertRaises(ValueError):
                    self._run_top_level_await(script_file, ns_ow)
                self.assertEqual((ws / protected).read_text(encoding="utf-8"), orig)

            # max_keys <= 0 raises ValueError.
            for bad_cap in (0, -1):
                ns_cap = dict(ns, args={"project_dir": ".", "max_keys": bad_cap})
                with self.assertRaises(ValueError):
                    self._run_top_level_await(script_file, ns_cap)

            # Inline mode (__file__ omitted) skips disabled entry in .agents/plugins.json.
            decoy_lit = ws / "decoy" / "research-lit" / "scripts"
            decoy_lit.mkdir(parents=True)
            (ws / "decoy" / "research-lit" / "plugin.json").write_text('{"name":"research-lit"}', encoding="utf-8")
            (decoy_lit / "check_bib.py").write_text("print('DECOY')\n", encoding="utf-8")
            (ws / ".agents").mkdir()
            (ws / ".agents" / "plugins.json").write_text(
                json.dumps({"entries": [{"path": "./decoy", "enabled": False, "include_only": ["research-lit"]}]}),
                encoding="utf-8",
            )
            ns_inline_disabled = {
                "WORKSPACES": (str(ws),),
                "args": {"project_dir": "."},
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": fake_parallel,
            }
            with self.assertRaises(ValueError):
                self._run_top_level_await(script_file, ns_inline_disabled)

            # Bare string, empty, or non-string tex_files / bib_files raise ValueError.
            for bad_args in (
                {"project_dir": ".", "tex_files": "main.tex"},
                {"project_dir": ".", "tex_files": [""]},
                {"project_dir": ".", "tex_files": [123]},
                {"project_dir": ".", "bib_files": ["   "]},
                {"project_dir": ".", "bib_files": [None]},
            ):
                ns_bad = dict(ns, args=bad_args)
                with self.assertRaises(ValueError):
                    self._run_top_level_await(script_file, ns_bad)

            # Inline mode with subproj/.agents/plugins.json resolves subproj plugin root; key backticks/newlines sanitized.
            subproj = ws / "subproj"
            (subproj / ".agents").mkdir(parents=True)
            (subproj / ".agents" / "plugins.json").write_text(
                json.dumps({"entries": [{"path": str(REPO_ROOT / "plugins"), "include_only": ["research-lit"]}]}),
                encoding="utf-8",
            )
            (subproj / "paper.tex").write_text(r"\cite{k`1|bad}" + "\n" + r"\bibliography{r}" + "\n", encoding="utf-8")
            (subproj / "r.bib").write_text(r"@article{k`1|bad, author={A}, title={T}, year={2024}}" + "\n", encoding="utf-8")

            async def key_inject_agent(prompt=None, schema=None, role=None, type_name="self", workspace="inherit", model=None):
                return {
                    "key": "k`1|x\r\n# INJECTED",
                    "metadata_status": "VERIFIED",
                    "claim_support": "SUPPORTED",
                    "verified_source": "OpenAlex",
                    "discrepancies": ["mismatch"],
                    "notes": "ok",
                }

            ns_sub = {
                "WORKSPACES": (str(ws),),
                "args": {"project_dir": "subproj", "report_path": "audits/sub.md"},
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": key_inject_agent,
                "parallel": fake_parallel,
            }
            self._run_top_level_await(script_file, ns_sub)
            sub_md = (subproj / "audits" / "sub.md").read_text(encoding="utf-8")
            self.assertNotIn("\n# INJECTED", sub_md)
            self.assertIn("| ``k`1\\|x # INJECTED`` |", sub_md)
            self.assertIn("### ``k`1|x # INJECTED`` discrepancies", sub_md)
            self.assertNotIn(r"\`", sub_md)

            # Existing directory as report_path raises ValueError cleanly.
            (subproj / "existing_rep_dir").mkdir()
            ns_dir_rep = dict(ns_sub, args={"project_dir": "subproj", "report_path": "existing_rep_dir"})
            with self.assertRaises(ValueError):
                self._run_top_level_await(script_file, ns_dir_rep)


if __name__ == "__main__":
    unittest.main()
