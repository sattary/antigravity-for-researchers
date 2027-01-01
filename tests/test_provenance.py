"""Offline fixture tests for Wave 2 provenance, figure checks, and claim manifests."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
EXP_SCRIPTS = REPO_ROOT / "plugins" / "research-experiments" / "scripts"
RUN_LOGGED = EXP_SCRIPTS / "run_logged.py"
CHECK_FIGURES = EXP_SCRIPTS / "check_figures.py"
CLAIM_MANIFEST = EXP_SCRIPTS / "claim_manifest.py"
PYTHON = sys.executable

SCHEDULER_VARS = (
    "SLURM_JOB_ID",
    "SLURM_ARRAY_JOB_ID",
    "SLURM_ARRAY_TASK_ID",
    "SLURM_CPUS_PER_TASK",
    "PBS_JOBID",
    "JOB_ID",
)


def test_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    for key in SCHEDULER_VARS + ("AFR_SEED", "SEED", "PYTHONHASHSEED"):
        env.pop(key, None)
    if extra:
        env.update(extra)
    return env


def run_script(
    script: Path,
    args: list[str],
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PYTHON, "-B", str(script), *args],
        cwd=str(cwd) if cwd is not None else None,
        env=test_env(env),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def dir_manifest_sha(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for rel in sorted(files):
        data = files[rel]
        digest.update(f"{rel}\t{len(data)}\t{sha256_bytes(data)}\n".encode("utf-8"))
    return digest.hexdigest()


def git_ws(root: Path, branch: str = "research/exp") -> None:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", branch, str(root)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    subprocess.run(
        ["git", "config", "user.name", "Tester"],
        cwd=str(root),
        check=True,
        capture_output=True,
        timeout=30,
    )
    subprocess.run(
        ["git", "config", "user.email", "tester@example.invalid"],
        cwd=str(root),
        check=True,
        capture_output=True,
        timeout=30,
    )


def git_commit_all(root: Path, message: str = "fixture") -> str:
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=str(root),
        check=True,
        capture_output=True,
        timeout=30,
    )
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(root),
        check=True,
        capture_output=True,
        text=True,
    )
    return head.stdout.strip()


def write_file(path: Path, content: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content, encoding="utf-8")


def read_ledger(ledger: Path) -> list[dict[str, object]]:
    rows = []
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def set_mtime(path: Path, timestamp: float) -> None:
    os.utime(path, (timestamp, timestamp))


class RunLoggedProvenanceTests(unittest.TestCase):
    """Verify run_logged.py git, environment, seed, log, and manifest provenance."""

    def test_clean_run_git_env_seed_log_and_find(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws, branch="research/exp")
            write_file(ws / ".gitignore", "out/\n")
            write_file(ws / "sim.py", "print('sim')\n")
            probe = (
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "Path('out').mkdir(exist_ok=True)\n"
                "Path('out/result.json').write_text(json.dumps({\n"
                "    'PYTHONHASHSEED': os.environ.get('PYTHONHASHSEED'),\n"
                "    'AFR_SEED': os.environ.get('AFR_SEED'),\n"
                "    'SEED': os.environ.get('SEED'),\n"
                "}) + '\\n')\n"
                "print('probe-stdout')\n"
                "print('probe-stderr', file=sys.stderr)\n"
            )
            write_file(ws / "probe.py", probe)
            head = git_commit_all(ws, "initial")
            scheduler_env = {
                "SLURM_JOB_ID": "4242",
                "SLURM_ARRAY_JOB_ID": "4200",
                "SLURM_ARRAY_TASK_ID": "2",
                "SLURM_CPUS_PER_TASK": "4",
                "PBS_JOBID": "99.pbs",
                "JOB_ID": "77",
            }
            proc = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--tag",
                    "clean",
                    "--seed",
                    "7",
                    "--in",
                    "sim.py",
                    "--out",
                    "out/result.json",
                    "--",
                    PYTHON,
                    "-B",
                    "probe.py",
                ],
                env=scheduler_env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("probe-stdout", proc.stdout)
            self.assertIn("probe-stderr", proc.stdout)

            ledger = ws / "runs" / "ledger.jsonl"
            rows = read_ledger(ledger)
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["git_commit"], head)
            self.assertEqual(row["git_branch"], "research/exp")
            self.assertIs(row["git_dirty"], False)
            self.assertEqual(row["git_diff_sha256"], row["git_pre"]["git_diff_sha256"])
            self.assertEqual(row["git_pre"], row["git_post"])
            self.assertIs(row["code_changed_during_run"], False)
            self.assertIsNone(row["hash_skipped_reason"])
            self.assertEqual(row["cwd"], ".")
            self.assertEqual(row["project_root"], ".")
            self.assertRegex(row["git_diff_sha256"], r"^[0-9a-f]{64}$")

            self.assertEqual(row["seed"], "7")
            self.assertIs(row["seed_injected"], True)
            child_env = json.loads((ws / "out" / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(child_env["PYTHONHASHSEED"], "7")
            self.assertEqual(child_env["AFR_SEED"], "7")
            self.assertEqual(child_env["SEED"], "7")

            self.assertTrue(row["python_version"])
            self.assertTrue(row["platform"])
            self.assertTrue(row["hostname"])
            self.assertRegex(row["packages_sha256"], r"^[0-9a-f]{64}$")
            self.assertEqual(row["scheduler"], scheduler_env)
            if "gpu" in row:
                self.assertTrue(row["gpu"] is None or isinstance(row["gpu"], str))

            log_info = row["log"]
            self.assertTrue(log_info["path"].startswith("runs/logs/"))
            self.assertFalse(log_info["path"].startswith("/"))
            log_file = ws / log_info["path"]
            self.assertTrue(log_file.is_file())
            log_text = log_file.read_text(encoding="utf-8")
            self.assertIn("probe-stdout", log_text)
            self.assertIn("probe-stderr", log_text)
            self.assertEqual(log_info["sha256"], sha256_file(log_file))
            self.assertEqual(log_info["bytes"], log_file.stat().st_size)

            input_row = row["inputs"][0]
            self.assertEqual(input_row["path"], "sim.py")
            self.assertEqual(input_row["sha256"], sha256_file(ws / "sim.py"))
            self.assertEqual(input_row["bytes"], (ws / "sim.py").stat().st_size)
            out_row = row["outputs"][0]
            self.assertEqual(out_row["path"], "out/result.json")
            self.assertEqual(out_row["sha256"], sha256_file(ws / "out" / "result.json"))

            found = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--find", "out/result.json", "--json"],
            )
            self.assertEqual(found.returncode, 0, found.stdout + found.stderr)
            result = json.loads(found.stdout)
            self.assertEqual(result["status"], "MATCH")
            self.assertEqual(result["path"], "out/result.json")

            missing = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--find", "out/absent.json", "--json"],
            )
            self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
            self.assertEqual(json.loads(missing.stdout)["status"], "NOT_FOUND")

            plain = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--tag", "plain", "--", PYTHON, "-B", "-c", "pass"],
            )
            self.assertEqual(plain.returncode, 0, plain.stdout + plain.stderr)
            plain_row = read_ledger(ledger)[-1]
            self.assertIsNone(plain_row["seed"])
            self.assertIs(plain_row["seed_injected"], False)

    def test_untracked_content_hash_and_max_hash_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / "sim.py", "print(1)\n")
            git_commit_all(ws, "initial")
            scratch = ws / "scratch.txt"
            write_file(scratch, "alpha\n")

            proc1 = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--tag", "u1", "--", PYTHON, "-B", "-c", "pass"],
            )
            self.assertEqual(proc1.returncode, 0, proc1.stdout + proc1.stderr)
            row1 = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            self.assertIs(row1["git_dirty"], True)
            self.assertIsNone(row1["hash_skipped_reason"])
            diff1 = row1["git_diff_sha256"]

            write_file(scratch, "bravo\n")
            proc2 = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--tag", "u2", "--", PYTHON, "-B", "-c", "pass"],
            )
            self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
            row2 = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            diff2 = row2["git_diff_sha256"]
            self.assertNotEqual(diff1, diff2)

            proc3 = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--tag",
                    "u3",
                    "--max-hash-bytes",
                    "3",
                    "--",
                    PYTHON,
                    "-B",
                    "-c",
                    "pass",
                ],
            )
            self.assertEqual(proc3.returncode, 0, proc3.stdout + proc3.stderr)
            row3 = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            self.assertIn(
                "untracked_bytes_exceed_max_hash_bytes:6>3",
                row3["hash_skipped_reason"],
            )
            self.assertEqual(row3["git_pre"]["hash_skipped_reason"], row3["hash_skipped_reason"])
            self.assertNotEqual(row3["git_diff_sha256"], diff2)
            self.assertRegex(row3["git_diff_sha256"], r"^[0-9a-f]{64}$")

    def test_code_changed_during_run_detects_tracked_and_untracked_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / "sim.py", "x = 1\n")
            git_commit_all(ws, "initial")

            modify = "from pathlib import Path; Path('sim.py').write_text('x = 2\\n')"
            proc1 = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--tag", "tracked", "--", PYTHON, "-B", "-c", modify],
            )
            self.assertEqual(proc1.returncode, 0, proc1.stdout + proc1.stderr)
            row1 = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            self.assertIs(row1["code_changed_during_run"], True)
            self.assertIs(row1["git_pre"]["git_dirty"], False)
            self.assertIs(row1["git_post"]["git_dirty"], True)
            self.assertEqual(row1["git_commit"], row1["git_pre"]["git_commit"])
            self.assertEqual(row1["git_commit"], row1["git_post"]["git_commit"])
            self.assertNotEqual(
                row1["git_pre"]["git_diff_sha256"],
                row1["git_post"]["git_diff_sha256"],
            )

            write_file(ws / "sim.py", "x = 1\n")
            create = "from pathlib import Path; Path('new_helper.py').write_text('y = 3\\n')"
            proc2 = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--tag", "untracked", "--", PYTHON, "-B", "-c", create],
            )
            self.assertEqual(proc2.returncode, 0, proc2.stdout + proc2.stderr)
            row2 = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            self.assertIs(row2["git_pre"]["git_dirty"], False)
            self.assertIs(row2["git_post"]["git_dirty"], True)
            self.assertIs(row2["code_changed_during_run"], True)

    def test_inputs_directory_manifests_and_find_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / ".gitignore", "outdir/\nbigdir/\nruns/\n")
            write_file(ws / "inputs" / "a.csv", "a\n")
            write_file(ws / "inputs" / "sub" / "b.csv", "bb\n")
            git_commit_all(ws, "initial")
            create = (
                "from pathlib import Path\n"
                "Path('outdir/nested').mkdir(parents=True, exist_ok=True)\n"
                "Path('outdir/z.txt').write_text('zz')\n"
                "Path('outdir/a.txt').write_text('a')\n"
                "Path('outdir/nested/m.txt').write_text('mmm')\n"
            )
            proc = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--tag",
                    "dirs",
                    "--in",
                    "inputs/a.csv",
                    "--in",
                    "inputs/sub",
                    "--out",
                    "outdir",
                    "--",
                    PYTHON,
                    "-B",
                    "-c",
                    create,
                ],
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            row = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            self.assertIs(row["code_changed_during_run"], False)

            file_in, dir_in = row["inputs"]
            self.assertEqual(file_in["path"], "inputs/a.csv")
            self.assertEqual(file_in["kind"], "file")
            self.assertEqual(file_in["sha256"], sha256_bytes(b"a\n"))
            self.assertEqual(file_in["bytes"], 2)
            self.assertIsNone(file_in["hash_skipped_reason"])

            sub_files = {"b.csv": b"bb\n"}
            sub_digest = dir_manifest_sha(sub_files)
            self.assertEqual(dir_in["path"], "inputs/sub")
            self.assertEqual(dir_in["kind"], "dir")
            self.assertEqual(dir_in["manifest_sha256"], sub_digest)
            self.assertEqual(dir_in["file_count"], 1)
            self.assertEqual(dir_in["total_bytes"], 3)
            self.assertIsNone(dir_in["bytes"])
            self.assertIsNone(dir_in["sha256"])
            self.assertIsNone(dir_in["hash_skipped_reason"])
            self.assertEqual(
                dir_in["manifest"],
                [{"path": "b.csv", "bytes": 3, "sha256": sha256_bytes(b"bb\n")}],
            )

            out_files = {"a.txt": b"a", "nested/m.txt": b"mmm", "z.txt": b"zz"}
            out_digest = dir_manifest_sha(out_files)
            out_dir = row["outputs"][0]
            self.assertEqual(out_dir["path"], "outdir")
            self.assertIs(out_dir["exists"], True)
            self.assertIs(out_dir["is_dir"], True)
            self.assertIsNone(out_dir["bytes"])
            self.assertIsNone(out_dir["sha256"])
            self.assertEqual(out_dir["manifest_sha256"], out_digest)
            self.assertEqual(out_dir["file_count"], 3)
            self.assertEqual(out_dir["total_bytes"], 6)
            self.assertEqual(
                [entry["path"] for entry in out_dir["manifest"]],
                ["a.txt", "nested/m.txt", "z.txt"],
            )
            for entry in out_dir["manifest"]:
                data = out_files[entry["path"]]
                self.assertEqual(entry["bytes"], len(data))
                self.assertEqual(entry["sha256"], sha256_bytes(data))

            match = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--find", "outdir", "--json"],
            )
            self.assertEqual(match.returncode, 0, match.stdout + match.stderr)
            match_res = json.loads(match.stdout)
            self.assertEqual(match_res["status"], "MATCH")
            self.assertEqual(match_res["recorded_manifest_sha256"], out_digest)
            self.assertEqual(match_res["current_manifest_sha256"], out_digest)
            self.assertIsNone(match_res["recorded_sha256"])

            with (ws / "outdir" / "z.txt").open("ab") as fh:
                fh.write(b"!")
            modified = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--find", "outdir", "--json"],
            )
            self.assertEqual(modified.returncode, 1, modified.stdout + modified.stderr)
            mod_res = json.loads(modified.stdout)
            self.assertEqual(mod_res["status"], "MODIFIED_SINCE_RUN")
            self.assertNotEqual(
                mod_res["recorded_manifest_sha256"],
                mod_res["current_manifest_sha256"],
            )

            shutil.rmtree(ws / "outdir")
            gone = run_script(
                RUN_LOGGED,
                ["--cwd", str(ws), "--find", "outdir", "--json"],
            )
            self.assertEqual(gone.returncode, 1, gone.stdout + gone.stderr)
            self.assertEqual(json.loads(gone.stdout)["status"], "FILE_MISSING")

            create_big = "from pathlib import Path; Path('bigdir').mkdir(); Path('bigdir/new.txt').write_text('12345')"
            proc_big = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--tag",
                    "bigdir",
                    "--max-hash-bytes",
                    "4",
                    "--in",
                    "inputs/sub",
                    "--out",
                    "bigdir",
                    "--",
                    PYTHON,
                    "-B",
                    "-c",
                    create_big,
                ],
            )
            self.assertEqual(proc_big.returncode, 0, proc_big.stdout + proc_big.stderr)
            big_row = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            big_out = big_row["outputs"][0]
            self.assertIs(big_out["is_dir"], True)
            self.assertIsNone(big_out["manifest_sha256"])
            self.assertIsNone(big_out["manifest"])
            self.assertIn(
                "directory_bytes_exceed_max_hash_bytes:5>4",
                big_out["hash_skipped_reason"],
            )
            self.assertIn("directory_bytes_exceed_max_hash_bytes", big_row["hash_skipped_reason"])
            unhashed = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--max-hash-bytes",
                    "4",
                    "--find",
                    "bigdir",
                    "--json",
                ],
            )
            self.assertEqual(unhashed.returncode, 1, unhashed.stdout + unhashed.stderr)
            unhashed_res = json.loads(unhashed.stdout)
            self.assertEqual(unhashed_res["status"], "DIR_EXISTS")
            self.assertIs(unhashed_res["exists"], True)
            self.assertIsNone(unhashed_res["recorded_manifest_sha256"])
            self.assertIsNone(unhashed_res["current_manifest_sha256"])

            proc_in_big = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--tag",
                    "biginput",
                    "--max-hash-bytes",
                    "1",
                    "--in",
                    "inputs/a.csv",
                    "--",
                    PYTHON,
                    "-B",
                    "-c",
                    "pass",
                ],
            )
            self.assertEqual(proc_in_big.returncode, 0, proc_in_big.stdout + proc_in_big.stderr)
            in_big_row = read_ledger(ws / "runs" / "ledger.jsonl")[-1]
            self.assertIsNone(in_big_row["inputs"][0]["sha256"])
            self.assertIn(
                "input_file_bytes_exceed_max_hash_bytes:2>1",
                in_big_row["inputs"][0]["hash_skipped_reason"],
            )
            self.assertIn("input_file_bytes_exceed_max_hash_bytes", in_big_row["hash_skipped_reason"])

    def test_project_relative_paths_with_subdirectory_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / ".gitignore", "runs/\nout/\n")
            write_file(
                ws / "sub" / "sim.py",
                "from pathlib import Path\n"
                "Path('out').mkdir(exist_ok=True)\n"
                "Path('out/res.txt').write_text('ok\\n')\n",
            )
            git_commit_all(ws, "initial")
            ledger = ws / "runs" / "ledger.jsonl"
            proc = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws / "sub"),
                    "--ledger",
                    str(ledger),
                    "--tag",
                    "sub",
                    "--in",
                    "sim.py",
                    "--out",
                    "out/res.txt",
                    "--",
                    PYTHON,
                    "-B",
                    "sim.py",
                ],
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            row = read_ledger(ledger)[-1]
            self.assertEqual(row["cwd"], "sub")
            self.assertEqual(row["project_root"], ".")
            self.assertEqual(row["inputs"][0]["path"], "sub/sim.py")
            self.assertEqual(row["outputs"][0]["path"], "sub/out/res.txt")
            self.assertTrue(row["log"]["path"].startswith("sub/runs/logs/"))
            self.assertFalse(row["log"]["path"].startswith("/"))
            self.assertTrue((ws / row["log"]["path"]).is_file())

            from_root = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--ledger",
                    str(ledger),
                    "--find",
                    "sub/out/res.txt",
                    "--json",
                ],
            )
            self.assertEqual(from_root.returncode, 0, from_root.stdout + from_root.stderr)
            self.assertEqual(json.loads(from_root.stdout)["path"], "sub/out/res.txt")

            from_sub = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws / "sub"),
                    "--ledger",
                    str(ledger),
                    "--find",
                    "out/res.txt",
                    "--json",
                ],
            )
            self.assertEqual(from_sub.returncode, 0, from_sub.stdout + from_sub.stderr)
            self.assertEqual(json.loads(from_sub.stdout)["status"], "MATCH")

            absolute = run_script(
                RUN_LOGGED,
                [
                    "--cwd",
                    str(ws),
                    "--ledger",
                    str(ledger),
                    "--find",
                    str(ws / "sub" / "out" / "res.txt"),
                    "--json",
                ],
            )
            self.assertEqual(absolute.returncode, 0, absolute.stdout + absolute.stderr)
            self.assertEqual(json.loads(absolute.stdout)["path"], "sub/out/res.txt")


class CheckFiguresProvenanceTests(unittest.TestCase):
    """Verify check_figures.py discovery, include scoping, and provenance checks."""

    def test_recursive_discovery_exclusions_and_allow_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            empty = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(empty.returncode, 1, empty.stdout + empty.stderr)
            report = json.loads(empty.stdout)
            self.assertIs(report["ok"], False)
            self.assertIs(report["no_tex_found"], True)
            self.assertEqual(report["project_dir"], ".")
            self.assertEqual(report["counts"]["FAIL"], 1)
            self.assertEqual(report["figures"][0]["reason"], "NO_TEX_FOUND")

            allowed = run_script(CHECK_FIGURES, [str(root), "--json", "--allow-empty"])
            self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)
            allowed_report = json.loads(allowed.stdout)
            self.assertIs(allowed_report["ok"], True)
            self.assertIs(allowed_report["no_tex_found"], True)
            self.assertEqual(allowed_report["counts"]["FAIL"], 0)

            for excluded in (".git", "Overleaf", "build", "tmp", ".venv", "node_modules"):
                write_file(
                    root / excluded / "bad.tex",
                    "\\includegraphics{figures/missing.pdf}\n",
                )
            still_empty = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(still_empty.returncode, 1, still_empty.stdout + still_empty.stderr)
            self.assertIs(json.loads(still_empty.stdout)["no_tex_found"], True)

            write_file(root / "figures" / "plot.pdf", b"%PDF-1.4\n")
            write_file(
                root / "docs" / "sections" / "ch1.tex",
                "\\includegraphics{figures/plot.pdf}\n",
            )
            nested = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(nested.returncode, 0, nested.stdout + nested.stderr)
            nested_report = json.loads(nested.stdout)
            self.assertIs(nested_report["ok"], True)
            self.assertIs(nested_report["no_tex_found"], False)
            self.assertEqual(nested_report["project_dir"], ".")
            self.assertEqual(nested_report["tex_files"], ["docs/sections/ch1.tex"])
            self.assertEqual(len(nested_report["figures"]), 1)
            item = nested_report["figures"][0]
            self.assertEqual(item["figure"], "figures/plot.pdf")
            self.assertEqual(item["tex"], "docs/sections/ch1.tex")
            self.assertEqual(item["status"], "WARN")
            self.assertEqual(item["reason"], "UNMAPPED")
            self.assertNotIn(str(root), nested.stdout)

    def test_include_macros_includeonly_and_includesvg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            write_file(
                root / "main.tex",
                "\\documentclass{article}\n"
                "\\includeonly{sections/keep}\n"
                "\\begin{document}\n"
                "\\input{sections/macros}\n"
                "\\include{sections/keep}\n"
                "\\include{sections/skip}\n"
                "\\subfile{sections/sub}\n"
                "\\import{imports/}{imported}\n"
                "\\subimport{sections/}{subimported}\n"
                "\\includesvg[width=2in]{figures/diagram}\n"
                "\\end{document}\n",
            )
            write_file(root / "sections" / "macros.tex", "\\includegraphics{figures/a.pdf}\n")
            write_file(root / "sections" / "keep.tex", "\\includegraphics{figures/keep.pdf}\n")
            write_file(root / "sections" / "skip.tex", "\\includegraphics{figures/skipped.pdf}\n")
            write_file(root / "sections" / "sub.tex", "\\includegraphics{figures/sub.pdf}\n")
            write_file(root / "imports" / "imported.tex", "\\includegraphics{figures/imported.pdf}\n")
            write_file(
                root / "sections" / "subimported.tex",
                "\\includegraphics{figures/subimported.pdf}\n",
            )
            for name in ("a.pdf", "keep.pdf", "sub.pdf", "imported.pdf", "subimported.pdf"):
                write_file(root / "figures" / name, b"%PDF-" + name.encode())
            write_file(root / "figures" / "diagram.svg", b"<svg></svg>\n")

            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIs(report["ok"], True)
            self.assertEqual(report["tex_files"], ["main.tex"])
            found = {item["figure"]: item for item in report["figures"]}
            self.assertEqual(
                set(found),
                {
                    "figures/a.pdf",
                    "figures/keep.pdf",
                    "figures/sub.pdf",
                    "figures/imported.pdf",
                    "figures/subimported.pdf",
                    "figures/diagram.svg",
                },
            )
            for item in found.values():
                self.assertEqual(item["status"], "WARN")
                self.assertEqual(item["reason"], "UNMAPPED")

    def test_graphicspath_is_scoped_per_document(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            write_file(
                root / "main.tex",
                "\\graphicspath{{figs_main/}}\n"
                "\\includegraphics{only_main}\n"
                "\\input{chapters/ch1}\n",
            )
            write_file(
                root / "chapters" / "ch1.tex",
                "\\graphicspath{{figs_ch1/}}\n"
                "\\includegraphics{only_ch1}\n"
                "\\includegraphics{fallback}\n",
            )
            write_file(root / "figs_main" / "only_main.pdf", b"%PDF-main\n")
            write_file(root / "figs_main" / "fallback.pdf", b"%PDF-main-fallback\n")
            write_file(root / "figs_ch1" / "only_ch1.pdf", b"%PDF-ch1\n")

            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIs(report["ok"], False)
            by_figure = {item["figure"]: item for item in report["figures"]}
            self.assertEqual(by_figure["figs_main/only_main.pdf"]["reason"], "UNMAPPED")
            self.assertEqual(by_figure["figs_ch1/only_ch1.pdf"]["reason"], "UNMAPPED")
            self.assertIn("fallback", by_figure)
            self.assertEqual(by_figure["fallback"]["status"], "FAIL")
            self.assertEqual(by_figure["fallback"]["reason"], "MISSING_FILE")
            self.assertNotIn("figs_main/fallback.pdf", by_figure)

    def test_unresolved_macro_paths_warn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            write_file(
                root / "main.tex",
                "\\newcommand{\\figdir}{figures}\n"
                "\\includegraphics{\\figdir/plot.pdf}\n"
                "\\includegraphics{\\missingfig}\n",
            )
            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIs(report["ok"], True)
            self.assertEqual(report["counts"]["FAIL"], 0)
            self.assertEqual(report["counts"]["WARN"], 2)
            self.assertEqual(
                {item["figure"] for item in report["figures"]},
                {"\\figdir/plot.pdf", "\\missingfig"},
            )
            for item in report["figures"]:
                self.assertEqual(item["status"], "WARN")
                self.assertEqual(item["reason"], "UNRESOLVED_MACRO")

    def test_wrapper_commands_resolve_generator_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            old = 1_700_000_000
            new = 1_700_000_100
            commands = {
                "fig_uv.pdf": ["uv", "run", "--with", "numpy", "python3", "gen_uv.py"],
                "fig_srun.pdf": ["srun", "-n", "4", "--chdir=.", "python3", "gen_srun.py"],
                "fig_sbatch.pdf": ["sbatch", "--wrap", "python3 gen_sbatch.py"],
                "fig_ssh.pdf": ["ssh", "-p", "2222", "user@host", "python3", "gen_ssh.py"],
                "fig_nohup.pdf": ["nohup", "python3", "gen_nohup.py"],
                "fig_nice.pdf": ["nice", "-n", "10", "python3", "gen_nice.py"],
                "fig_env.pdf": ["env", "-C", ".", "OMP_NUM_THREADS=1", "python3", "gen_env.py"],
                "fig_timeout.pdf": ["timeout", "-s", "KILL", "30", "python3", "gen_timeout.py"],
            }
            tex_lines = ["\\documentclass{article}", "\\begin{document}"]
            ledger_rows = []
            expected_generators = {}
            for fig_name, command in commands.items():
                stem = fig_name[:-4]
                script = f"gen_{stem[4:]}.py"
                write_file(root / script, f"# {script}\n")
                set_mtime(root / script, old)
                fig_rel = f"figures/{fig_name}"
                write_file(root / fig_rel, b"%PDF-" + fig_name.encode())
                set_mtime(root / fig_rel, new)
                tex_lines.append(f"\\includegraphics{{{fig_rel}}}")
                expected_generators[fig_rel] = script
                ledger_rows.append(
                    {
                        "exit_code": 0,
                        "cwd": ".",
                        "command": command,
                        "outputs": [
                            {
                                "path": fig_rel,
                                "exists": True,
                                "sha256": sha256_file(root / fig_rel),
                            }
                        ],
                    }
                )
            tex_lines.append("\\end{document}")
            write_file(root / "main.tex", "\n".join(tex_lines) + "\n")
            write_file(
                root / "runs" / "ledger.jsonl",
                "\n".join(json.dumps(row) for row in ledger_rows) + "\n",
            )

            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIs(report["ok"], True)
            self.assertEqual(len(report["figures"]), len(commands))
            for item in report["figures"]:
                self.assertEqual(item["status"], "PASS", item)
                self.assertEqual(item["reason"], "OK")
                self.assertEqual(item["generator"], expected_generators[item["figure"]])
                generator_file = root / item["generator"]
                self.assertEqual(item["generator_sha256"], sha256_file(generator_file))

    def test_figure_map_inputs_tracking_and_staleness(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            old = 1_700_000_000
            new = 1_700_000_100
            newer = 1_700_000_200
            write_file(root / "main.tex", "\\includegraphics{figures/mapped.pdf}\n")
            write_file(root / "gen_map.py", "# generator\n")
            write_file(root / "helper.py", "# helper\n")
            write_file(root / "data" / "input.csv", "x\n")
            write_file(root / "data" / "samples" / "s1.txt", "sample\n")
            write_file(root / "figures" / "mapped.pdf", b"%PDF-mapped\n")
            write_file(
                root / ".agents" / "figure-map.tsv",
                "figures/mapped.pdf\tgen_map.py\tdata/input.csv,helper.py,data/samples\n",
            )
            for rel in ("gen_map.py", "helper.py", "data/input.csv"):
                set_mtime(root / rel, old)
            set_mtime(root / "figures" / "mapped.pdf", new)

            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertIs(report["ok"], True)
            self.assertEqual(report["project_dir"], ".")
            item = report["figures"][0]
            self.assertEqual(item["status"], "PASS")
            self.assertEqual(item["reason"], "OK")
            self.assertEqual(item["generator"], "gen_map.py")
            self.assertEqual(item["generator_sha256"], sha256_file(root / "gen_map.py"))
            inputs_by_path = {entry["path"]: entry for entry in item["inputs"]}
            self.assertEqual(
                set(inputs_by_path),
                {"data/input.csv", "helper.py", "data/samples"},
            )
            self.assertEqual(
                inputs_by_path["data/input.csv"]["sha256"],
                sha256_bytes(b"x\n"),
            )
            self.assertEqual(
                inputs_by_path["helper.py"]["sha256"],
                sha256_bytes(b"# helper\n"),
            )
            self.assertEqual(
                inputs_by_path["data/samples"]["manifest_sha256"],
                dir_manifest_sha({"s1.txt": b"sample\n"}),
            )
            self.assertIs(inputs_by_path["data/samples"]["is_dir"], True)

            write_file(root / "data" / "input.csv", "changed\n")
            set_mtime(root / "data" / "input.csv", newer)
            stale = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(stale.returncode, 1, stale.stdout + stale.stderr)
            stale_report = json.loads(stale.stdout)
            self.assertIs(stale_report["ok"], False)
            stale_item = stale_report["figures"][0]
            self.assertEqual(stale_item["status"], "FAIL")
            self.assertEqual(stale_item["reason"], "STALE")
            self.assertIn("data/input.csv", stale_item["detail"])

            set_mtime(root / "data" / "input.csv", old)
            (root / "helper.py").unlink()
            missing_input = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(missing_input.returncode, 1)
            missing_item = json.loads(missing_input.stdout)["figures"][0]
            self.assertEqual(missing_item["status"], "FAIL")
            self.assertEqual(missing_item["reason"], "MISSING_INPUT")
            self.assertIn("helper.py", missing_item["detail"])

    def test_ledger_cwd_resolution_inputs_and_directory_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            old = 1_700_000_000
            new = 1_700_000_100
            write_file(root / "main.tex", "\\includegraphics{work/out.pdf}\n")
            write_file(root / "work" / "gen.py", "# gen\n")
            write_file(root / "work" / "out.pdf", b"%PDF-out\n")
            write_file(root / "data" / "led.csv", "led\n")
            write_file(root / "data" / "dir" / "x.txt", "dir\n")
            set_mtime(root / "work" / "gen.py", old)
            set_mtime(root / "work" / "out.pdf", new)
            set_mtime(root / "data" / "led.csv", old)
            set_mtime(root / "data" / "dir" / "x.txt", old)
            ledger_row = {
                "exit_code": 0,
                "cwd": "work",
                "git_commit": "abc123",
                "command": ["python3", "gen.py"],
                "inputs": [
                    {
                        "path": "data/led.csv",
                        "kind": "file",
                        "exists": True,
                        "sha256": sha256_file(root / "data" / "led.csv"),
                    },
                    {
                        "path": "data/dir",
                        "kind": "dir",
                        "exists": True,
                        "manifest_sha256": dir_manifest_sha({"x.txt": b"dir\n"}),
                        "hash_skipped_reason": None,
                    },
                ],
                "outputs": [
                    {
                        "path": "out.pdf",
                        "exists": True,
                        "sha256": sha256_file(root / "work" / "out.pdf"),
                    }
                ],
            }
            write_file(root / "runs" / "ledger.jsonl", json.dumps(ledger_row) + "\n")

            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            item = report["figures"][0]
            self.assertEqual(item["figure"], "work/out.pdf")
            self.assertEqual(item["status"], "PASS")
            self.assertEqual(item["reason"], "OK")
            self.assertEqual(item["generator"], "work/gen.py")
            inputs_by_path = {entry["path"]: entry for entry in item["inputs"]}
            self.assertEqual(
                inputs_by_path["data/led.csv"]["sha256"],
                sha256_bytes(b"led\n"),
            )
            self.assertEqual(
                inputs_by_path["data/dir"]["manifest_sha256"],
                dir_manifest_sha({"x.txt": b"dir\n"}),
            )

            write_file(root / "data" / "led.csv", "changed\n")
            changed_file = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(changed_file.returncode, 1, changed_file.stdout + changed_file.stderr)
            changed_item = json.loads(changed_file.stdout)["figures"][0]
            self.assertEqual(changed_item["status"], "FAIL")
            self.assertEqual(changed_item["reason"], "INPUT_CHANGED")
            self.assertIn("data/led.csv", changed_item["detail"])

            write_file(root / "data" / "led.csv", "led\n")
            write_file(root / "data" / "dir" / "x.txt", "other\n")
            changed_dir = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(changed_dir.returncode, 1, changed_dir.stdout + changed_dir.stderr)
            changed_dir_item = json.loads(changed_dir.stdout)["figures"][0]
            self.assertEqual(changed_dir_item["status"], "FAIL")
            self.assertEqual(changed_dir_item["reason"], "INPUT_CHANGED")
            self.assertIn("data/dir", changed_dir_item["detail"])

    def test_ledger_ignores_null_sha_failed_runs_and_exists_false(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            write_file(
                root / "main.tex",
                "\\includegraphics{figures/nullsha.pdf}\n"
                "\\includegraphics{figures/absent.pdf}\n"
                "\\includegraphics{figures/failed.pdf}\n",
            )
            for name in ("nullsha.pdf", "absent.pdf", "failed.pdf"):
                write_file(root / "figures" / name, b"%PDF-" + name.encode())
            write_file(root / "gen.py", "# gen\n")
            rows = [
                {
                    "exit_code": 0,
                    "cwd": ".",
                    "command": ["python3", "gen.py"],
                    "outputs": [
                        {"path": "figures/nullsha.pdf", "exists": True, "sha256": None}
                    ],
                },
                {
                    "exit_code": 0,
                    "cwd": ".",
                    "command": ["python3", "gen.py"],
                    "outputs": [
                        {
                            "path": "figures/absent.pdf",
                            "exists": False,
                            "sha256": sha256_file(root / "figures" / "absent.pdf"),
                        }
                    ],
                },
                {
                    "exit_code": 1,
                    "cwd": ".",
                    "command": ["python3", "gen.py"],
                    "outputs": [
                        {
                            "path": "figures/failed.pdf",
                            "exists": True,
                            "sha256": sha256_file(root / "figures" / "failed.pdf"),
                        }
                    ],
                },
            ]
            write_file(
                root / "runs" / "ledger.jsonl",
                "\n".join(json.dumps(row) for row in rows) + "\n",
            )
            proc = run_script(CHECK_FIGURES, [str(root), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(len(report["figures"]), 3)
            for item in report["figures"]:
                self.assertEqual(item["status"], "WARN")
                self.assertEqual(item["reason"], "UNMAPPED")
                self.assertNotIn("generator", item)
                self.assertNotIn("generator_sha256", item)


class ClaimManifestTests(unittest.TestCase):
    """Verify claim_manifest.py record, verify, check, and failure modes."""

    def _add_args(self, ws: Path, claim_id: str, doc: str = "doc.md", line: str = "3") -> list[str]:
        return [
            "--root",
            str(ws),
            "--add",
            "--claim-id",
            claim_id,
            "--doc",
            doc,
            "--line",
            line,
        ]

    def test_add_verify_check_and_replace(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / "doc.md", "line one\nline two\nClaim C1 lives here.\n")
            write_file(ws / "inputs" / "data.csv", "a,b\n1,2\n")
            write_file(ws / "outputs" / "fig.pdf", b"%PDF-fig\n")
            write_file(ws / "runs" / "run.log", "run output\n")
            write_file(ws / "prereg.md", "# Preregistration\n")
            head = git_commit_all(ws, "initial")

            add_args = self._add_args(ws, "C1")
            add_args += [
                "--input",
                "inputs/data.csv",
                "--output",
                "outputs/fig.pdf",
                "--log",
                "runs/run.log",
                "--prereg",
                "prereg.md",
                "--run-id",
                "run-001",
            ]
            added = run_script(CLAIM_MANIFEST, add_args)
            self.assertEqual(added.returncode, 0, added.stdout + added.stderr)
            manifest_path = ws / "audits" / "claim-manifest.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["version"], 1)
            self.assertEqual(len(manifest["claims"]), 1)
            record = manifest["claims"][0]
            self.assertEqual(record["claim_id"], "C1")
            self.assertEqual(record["doc"], "doc.md")
            self.assertEqual(record["line"], 3)
            self.assertEqual(record["doc_sha256"], sha256_file(ws / "doc.md"))
            self.assertEqual(record["git_commit"], head)
            self.assertEqual(record["run_id"], "run-001")
            self.assertEqual(
                record["inputs"],
                [{"path": "inputs/data.csv", "sha256": sha256_file(ws / "inputs" / "data.csv")}],
            )
            self.assertEqual(
                record["outputs"],
                [{"path": "outputs/fig.pdf", "sha256": sha256_file(ws / "outputs" / "fig.pdf")}],
            )
            self.assertEqual(
                record["log"],
                {"path": "runs/run.log", "sha256": sha256_file(ws / "runs" / "run.log")},
            )
            self.assertEqual(
                record["prereg"],
                {"path": "prereg.md", "sha256": sha256_file(ws / "prereg.md")},
            )

            verified = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify", "--json"])
            self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
            report = json.loads(verified.stdout)
            self.assertIs(report["ok"], True)
            self.assertEqual(report["manifest"], "audits/claim-manifest.json")
            self.assertEqual(report["claims"][0]["claim_id"], "C1")
            self.assertIs(report["claims"][0]["ok"], True)
            self.assertEqual(report["claims"][0]["checked"], 5)

            checked = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--check", "C1"])
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("OK: 1 claim(s) verified", checked.stdout)

            unknown = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--check", "NOPE"])
            self.assertEqual(unknown.returncode, 1, unknown.stdout + unknown.stderr)
            self.assertIn("claim not found: NOPE", unknown.stdout)

            write_file(ws / "doc.md", "line one\nline two\nline three\nClaim C1 moved.\n")
            replaced = run_script(CLAIM_MANIFEST, self._add_args(ws, "C1", line="4"))
            self.assertEqual(replaced.returncode, 0, replaced.stdout + replaced.stderr)
            manifest_after = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(len(manifest_after["claims"]), 1)
            self.assertEqual(manifest_after["claims"][0]["line"], 4)
            self.assertEqual(
                manifest_after["claims"][0]["doc_sha256"],
                sha256_file(ws / "doc.md"),
            )

            add_second = self._add_args(ws, "C2", line="1")
            add_second += ["--output", "outputs/fig.pdf"]
            second = run_script(CLAIM_MANIFEST, add_second)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            manifest_two = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual([c["claim_id"] for c in manifest_two["claims"]], ["C1", "C2"])
            verified_two = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify", "--json"])
            self.assertEqual(verified_two.returncode, 0, verified_two.stdout + verified_two.stderr)
            self.assertEqual(len(json.loads(verified_two.stdout)["claims"]), 2)

    def test_missing_and_invalid_manifest_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            ws.mkdir(parents=True, exist_ok=True)
            missing = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
            self.assertIn("manifest missing: audits/claim-manifest.json", missing.stdout)

            write_file(ws / "audits" / "bad.json", "not json\n")
            invalid = run_script(
                CLAIM_MANIFEST,
                ["--root", str(ws), "--verify", "--manifest", "audits/bad.json"],
            )
            self.assertEqual(invalid.returncode, 1, invalid.stdout + invalid.stderr)
            self.assertIn("manifest unreadable", invalid.stdout)

            write_file(ws / "audits" / "empty.json", '{"version": 1, "claims": []}\n')
            empty = run_script(
                CLAIM_MANIFEST,
                ["--root", str(ws), "--verify", "--manifest", "audits/empty.json"],
            )
            self.assertEqual(empty.returncode, 1, empty.stdout + empty.stderr)
            self.assertIn("manifest has no claims", empty.stdout)

    def test_untracked_binding_fails_unless_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / "doc.md", "Claim here.\n")
            write_file(ws / "inputs" / "data.csv", "x\n")
            git_commit_all(ws, "tracked inputs")
            write_file(ws / "outputs" / "fig.pdf", b"%PDF-untracked\n")

            args = self._add_args(ws, "U1", line="1")
            args += ["--input", "inputs/data.csv", "--output", "outputs/fig.pdf"]
            added = run_script(CLAIM_MANIFEST, args)
            self.assertEqual(added.returncode, 0, added.stdout + added.stderr)

            failed = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
            self.assertIn("outputs untracked: outputs/fig.pdf", failed.stdout)

            allowed = run_script(
                CLAIM_MANIFEST,
                ["--root", str(ws), "--verify", "--allow-untracked"],
            )
            self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)

            subprocess.run(
                ["git", "add", "outputs/fig.pdf"],
                cwd=str(ws),
                check=True,
                capture_output=True,
            )
            tracked = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(tracked.returncode, 0, tracked.stdout + tracked.stderr)

    def test_sha_mismatch_missing_artifact_and_directory_binding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            git_ws(ws)
            write_file(ws / "doc.md", "Claim here.\n")
            write_file(ws / "data.csv", "original\n")
            write_file(ws / "data_dir" / "x.txt", "dir-original\n")
            write_file(ws / "fig.pdf", b"%PDF-fig\n")
            git_commit_all(ws, "initial")

            args = self._add_args(ws, "H1", line="1")
            args += [
                "--input",
                "data.csv",
                "--input",
                "data_dir",
                "--output",
                "fig.pdf",
            ]
            added = run_script(CLAIM_MANIFEST, args)
            self.assertEqual(added.returncode, 0, added.stdout + added.stderr)
            ok = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify", "--json"])
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertEqual(json.loads(ok.stdout)["claims"][0]["checked"], 4)

            write_file(ws / "data.csv", "changed\n")
            bad_csv = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(bad_csv.returncode, 1, bad_csv.stdout + bad_csv.stderr)
            self.assertIn("inputs sha256 mismatch: data.csv", bad_csv.stdout)

            write_file(ws / "data.csv", "original\n")
            write_file(ws / "data_dir" / "x.txt", "dir-changed\n")
            bad_dir = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(bad_dir.returncode, 1, bad_dir.stdout + bad_dir.stderr)
            self.assertIn("inputs sha256 mismatch: data_dir", bad_dir.stdout)

            write_file(ws / "data_dir" / "x.txt", "dir-original\n")
            (ws / "fig.pdf").unlink()
            missing = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(missing.returncode, 1, missing.stdout + missing.stderr)
            self.assertIn("outputs missing: fig.pdf", missing.stdout)

    def test_non_git_workspace_and_list_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            ws.mkdir(parents=True, exist_ok=True)
            write_file(ws / "doc.md", "Claim here.\n")
            write_file(ws / "out.csv", "a,b\n")
            added = run_script(
                CLAIM_MANIFEST,
                [
                    "--root",
                    str(ws),
                    "--add",
                    "--claim-id",
                    "N1",
                    "--doc",
                    "doc.md",
                    "--line",
                    "1",
                    "--output",
                    "out.csv",
                ],
            )
            self.assertEqual(added.returncode, 0, added.stdout + added.stderr)
            manifest = json.loads(
                (ws / "audits" / "claim-manifest.json").read_text(encoding="utf-8")
            )
            self.assertIsNone(manifest["claims"][0]["git_commit"])
            verified = run_script(CLAIM_MANIFEST, ["--root", str(ws), "--verify"])
            self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)

            list_manifest = [
                {
                    "claim_id": "L1",
                    "doc": "doc.md",
                    "line": 1,
                    "doc_sha256": sha256_file(ws / "doc.md"),
                    "outputs": [{"path": "out.csv", "sha256": sha256_file(ws / "out.csv")}],
                }
            ]
            write_file(ws / "list.json", json.dumps(list_manifest) + "\n")
            listed = run_script(
                CLAIM_MANIFEST,
                ["--root", str(ws), "--verify", "--manifest", "list.json"],
            )
            self.assertEqual(listed.returncode, 0, listed.stdout + listed.stderr)


if __name__ == "__main__":
    unittest.main()
