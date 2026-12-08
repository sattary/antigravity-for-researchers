"""Verification suite for Antigravity research plugins, hooks, skills, and bootstrap."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
RESEARCH_CORE = REPO_ROOT / "plugins" / "research-core"
WOLFRAM_OVERLEAF = REPO_ROOT / "plugins" / "wolfram-overleaf"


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
        for plugin_dir in (RESEARCH_CORE, WOLFRAM_OVERLEAF):
            manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
            self.assertIn("name", manifest)

            hooks_cfg = json.loads((plugin_dir / "hooks.json").read_text(encoding="utf-8"))
            self.assertIsInstance(hooks_cfg, dict)

            for hook_name, spec in hooks_cfg.items():
                self.assertIsInstance(spec, dict, hook_name)
                for event in ("PreToolUse", "PostToolUse"):
                    if event not in spec:
                        continue
                    for group in spec[event]:
                        self.assertIn("matcher", group, f"{hook_name}.{event}")
                        self.assertIsInstance(group["hooks"], list, f"{hook_name}.{event}")
                        self._assert_handlers_exist(plugin_dir, group["hooks"])

                for event in ("SessionStart", "PreInvocation", "PostInvocation", "Stop"):
                    if event not in spec:
                        continue
                    self.assertIsInstance(spec[event], list, f"{hook_name}.{event}")
                    for handler in spec[event]:
                        self.assertNotIn("matcher", handler, f"{hook_name}.{event} must be flat")
                        self.assertIn("command", handler, f"{hook_name}.{event}")
                    self._assert_handlers_exist(plugin_dir, spec[event])

    def _assert_handlers_exist(self, plugin_dir: Path, handlers: list[dict[str, Any]]) -> None:
        for handler in handlers:
            parts = shlex.split(handler["command"])
            script_candidates = [p for p in parts if p.startswith("./")]
            self.assertTrue(script_candidates, f"Expected relative script path in {parts}")
            for rel in script_candidates:
                self.assertTrue((plugin_dir / rel).is_file(), f"Missing hook script: {rel}")

    def test_all_skills_have_valid_frontmatter(self) -> None:
        skill_files = sorted((REPO_ROOT / "plugins").glob("*/skills/*/SKILL.md"))
        self.assertGreaterEqual(len(skill_files), 18)
        for skill_md in skill_files:
            lines = skill_md.read_text(encoding="utf-8").splitlines()
            self.assertGreaterEqual(len(lines), 4, str(skill_md))
            self.assertEqual(lines[0].strip(), "---", f"Missing frontmatter start: {skill_md}")
            closing = [i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"]
            self.assertTrue(closing, f"Unclosed frontmatter: {skill_md}")
            header = "\n".join(lines[1 : closing[0]])
            self.assertRegex(header, r"(?m)^name:\s*\S+", str(skill_md))
            self.assertRegex(header, r"(?m)^description:\s*\S+", str(skill_md))

    def test_starter_agents_md_under_antigravity_cap(self) -> None:
        size = (REPO_ROOT / "starter" / "AGENTS.md").stat().st_size
        self.assertLess(size, 24000)


class SafetyGuardTests(unittest.TestCase):
    """Verify PreToolUse safety-guard behavior."""

    def test_safe_and_dangerous_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            safe_cmds = [
                "ls -la",
                "git status -sb",
                "git add .agents/plugins.json",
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
                "git reset --hard HEAD",
                "git push --force origin main",
                "git add .",
                "git add -A && git commit -m test",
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

            rc, out, _ = run_hook(
                ["python3", "./hooks/safety-guard.py"],
                {"toolCall": {"name": "write_file", "args": {"Path": "numerics/scratch.py"}}, "cwd": str(ws)},
                cwd=RESEARCH_CORE,
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out, {})


class PipelineGuardTests(unittest.TestCase):
    """Verify two-stage PostToolUse -> PreInvocation pipeline-guard."""

    def test_record_and_consume_cycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            art = Path(tmp) / "art"
            ws.mkdir()
            art.mkdir()

            # Quiet before any Pipeline/*.md exists.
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

            # Editing a Pipeline doc queues apply-pipeline nudge.
            (ws / "Pipeline").mkdir()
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

            # Same bucket is debounced.
            rc, out, _ = run_hook(
                ["python3", "./hooks/context-checkpoint.py"],
                {"conversationId": "c1", "initialNumSteps": 15, "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
                env=env,
            )
            self.assertEqual((rc, out), (0, {}))

            # Next bucket triggers again.
            rc, out, _ = run_hook(
                ["python3", "./hooks/context-checkpoint.py"],
                {"conversationId": "c1", "initialNumSteps": 20, "artifactDirectoryPath": str(art)},
                cwd=RESEARCH_CORE,
                env=env,
            )
            self.assertEqual(rc, 0)
            self.assertIn("session-checkpoint", out["injectSteps"][0]["systemMessage"]["systemMessage"])


class PromiseCheckerAndWolframHookTests(unittest.TestCase):
    """Verify Stop hook behavior on Antigravity transcripts and Wolfram reaper."""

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

            # Allowed when continuationActive is True or non-normal termination.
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

            # Allowed when a write tool ran in the same turn.
            self._write_transcript(
                tr,
                [
                    {"type": "USER_INPUT", "content": "Save that bug"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "content": "I've noted that in BUGS.md.",
                        "tool_calls": [{"name": "edit_file", "args": {"Path": "BUGS.md"}}],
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
            self.assertEqual((rc, out), (0, {}))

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

    def test_reap_wolfram_hook_emits_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rc, out, _ = run_hook(
                ["bash", "./hooks/reap-wolfram-hook.sh"],
                {"cwd": tmp},
                cwd=WOLFRAM_OVERLEAF,
                env={"HOME": tmp},
            )
            self.assertEqual(rc, 0)
            self.assertEqual(out, {})


class BootstrapTests(unittest.TestCase):
    """End-to-end smoke test for scripts/bootstrap.sh."""

    def test_bootstrap_scaffolds_lean_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "my-proj"
            proj.mkdir()
            answers = "\n".join(
                [
                    "Pendulum Test",
                    "Ada Lovelace",
                    "p",  # python
                    "n",  # overleaf
                    "n",  # dual remote
                    "n",  # big project
                    "n",  # second agent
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
                timeout=15,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            for rel in (
                "AGENTS.md",
                "workbook.tex",
                "brief.tex",
                "next-session-prompts.md",
                "BUGS.md",
                ".gitignore",
                ".agents/plugins.json",
                ".agents/protected-paths.txt",
                "Pipeline/README.md",
                "audits/README.md",
                "scripts/disk-sweep.sh",
            ):
                self.assertTrue((proj / rel).exists(), f"Missing scaffolded file: {rel}")

            self.assertFalse((proj / "CLAUDE.md").exists())
            self.assertFalse((proj / ".claude").exists())
            self.assertIn("Pendulum Test", (proj / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertIn("Ada Lovelace", (proj / "workbook.tex").read_text(encoding="utf-8"))
            plugins_cfg = json.loads((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
            self.assertEqual(plugins_cfg["entries"][0]["include_only"], ["research-core"])


if __name__ == "__main__":
    unittest.main()
