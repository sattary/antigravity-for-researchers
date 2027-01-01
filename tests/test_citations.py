"""Offline mocked tests for Wave 3 citation verification and hardening."""

from __future__ import annotations

import ast
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
RESEARCH_LIT = REPO_ROOT / "plugins" / "research-lit"
VERIFY_REFS = RESEARCH_LIT / "scripts" / "verify_refs.py"
CHECK_BIB = RESEARCH_LIT / "scripts" / "check_bib.py"
AUDIT_CITATIONS = RESEARCH_LIT / "workflows" / "audit_citations.py"
PYTHON = sys.executable


def load_verify_refs():
    spec = importlib.util.spec_from_file_location("_afr_verify_refs_test", VERIFY_REFS)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {VERIFY_REFS}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PLUGIN_DATA", None)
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


def make_records(
    title: str = "A Great Paper",
    year: int = 2020,
    author: str = "Alice Smith",
    *,
    retracted: bool = False,
) -> dict[str, dict]:
    parts = author.split()
    given = parts[0] if len(parts) > 1 else ""
    family = parts[-1]
    cross = {
        "message": {
            "title": [title],
            "issued": {"date-parts": [[year]]},
            "author": [{"given": given, "family": family}],
            "DOI": "10.1234/test",
        }
    }
    if retracted:
        cross["message"]["relation"] = {"is-retracted-by": [{"id": "retraction"}]}
    openalex = {
        "title": title,
        "publication_year": year,
        "authorships": [{"author": {"display_name": author}}],
        "is_retracted": retracted,
        "doi": "https://doi.org/10.1234/test",
    }
    s2 = {
        "title": title,
        "year": year,
        "authors": [{"name": author}],
        "isRetracted": retracted,
    }
    return {
        "crossref": {"message": {**cross["message"]}},
        "openalex": openalex,
        "semantic_scholar": s2,
    }


def source_name(url: str) -> str:
    if "crossref" in url:
        return "crossref"
    if "openalex" in url:
        return "openalex"
    if "semanticscholar" in url:
        return "semantic_scholar"
    if "arxiv" in url:
        return "arxiv"
    return "unknown"


def make_fetcher(
    records: dict[str, object],
    *,
    missing: set[str] | None = None,
    errors: dict[str, Exception] | None = None,
    calls: list[str] | None = None,
    as_json: bool = False,
):
    missing_set = missing or set()
    error_map = errors or {}

    def fetcher(url: str, headers: dict[str, str] | None = None):
        if calls is not None:
            calls.append(url)
        name = source_name(url)
        if name in error_map:
            raise error_map[name]
        if name in missing_set or name not in records:
            return None
        body = records[name]
        if as_json and not isinstance(body, (str, bytes)):
            return json.dumps(body, ensure_ascii=False)
        return body

    return fetcher


ATOM_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>{title}</title>
    <published>{year}-02-03T00:00:00Z</published>
    <author><name>{author}</name></author>
  </entry>
</feed>
"""


class VerifyRefsTests(unittest.TestCase):
    """Verify deterministic DOI, arXiv, title, bib, cache, and CLI behavior."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.vr = load_verify_refs()

    def test_doi_verified_reference_dispatch_and_expected_fields(self) -> None:
        vr = self.vr
        records = make_records()
        calls: list[str] = []
        with tempfile.TemporaryDirectory() as tmp:
            fetcher = make_fetcher(records, calls=calls, as_json=True)
            result = vr.verify_doi(
                "https://doi.org/10.1234/TEST.",
                title="A Great Paper",
                year="2020",
                author="Smith, Alice",
                fetcher=fetcher,
                cache_dir=tmp,
            )
            self.assertEqual(result["status"], "VERIFIED")
            self.assertTrue(result["ok"])
            self.assertTrue(result["strict_ok"])
            self.assertEqual(result["doi"], "10.1234/test")
            self.assertEqual(result["matched_sources"], sorted(result["matched_sources"]))
            self.assertEqual(
                set(result["matched_sources"]),
                {"crossref", "openalex", "semantic_scholar"},
            )
            self.assertEqual(
                result["expected"],
                {"title": "A Great Paper", "year": "2020", "author": "Smith, Alice"},
            )
            self.assertEqual(len(calls), 3)
            ref = vr.verify_reference(
                {
                    "doi": "10.1234/test",
                    "title": "A Great Paper",
                    "year": "2020",
                    "author": "Alice Smith",
                },
                fetcher=make_fetcher(records),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(ref["status"], "VERIFIED")
            ref_kw = vr.verify_reference(
                doi="10.1234/test",
                title="A Great Paper",
                year=2020,
                author="Alice Smith",
                fetcher=make_fetcher(records),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(ref_kw["status"], "VERIFIED")

    def test_field_mismatch_single_source_not_found_network_error(self) -> None:
        vr = self.vr
        with tempfile.TemporaryDirectory() as tmp:
            mismatch = vr.verify_doi(
                "10.1234/test",
                title="A Different Title",
                year=2020,
                author="Alice Smith",
                fetcher=make_fetcher(make_records()),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(mismatch["status"], "FIELD_MISMATCH")
            self.assertFalse(mismatch["ok"])
            self.assertFalse(mismatch["strict_ok"])
            self.assertTrue(any(m["field"] == "title" for m in mismatch["mismatches"]))
            author_bad = vr.verify_doi(
                "10.1234/test",
                title="A Great Paper",
                year=2020,
                author="Bob Jones",
                fetcher=make_fetcher(make_records()),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(author_bad["status"], "FIELD_MISMATCH")
            self.assertTrue(any(m["field"] == "author" for m in author_bad["mismatches"]))

            single = vr.verify_doi(
                "10.1234/test",
                title="A Great Paper",
                year=2020,
                author="Alice Smith",
                fetcher=make_fetcher(
                    make_records(), missing={"openalex", "semantic_scholar"}
                ),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(single["status"], "SINGLE_SOURCE")
            self.assertFalse(single["ok"])

            missing = vr.verify_doi(
                "10.1234/test",
                title="A Great Paper",
                fetcher=make_fetcher({}),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(missing["status"], "NOT_FOUND")
            self.assertFalse(missing["ok"])

            network = vr.verify_doi(
                "10.1234/test",
                title="A Great Paper",
                fetcher=make_fetcher(
                    {},
                    errors={
                        "crossref": RuntimeError("offline"),
                        "openalex": RuntimeError("offline"),
                        "semantic_scholar": RuntimeError("offline"),
                    },
                ),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(network["status"], "NETWORK_ERROR")
            self.assertFalse(network["strict_ok"])

            invalid = vr.verify_doi(
                "not-a-doi",
                title="A Great Paper",
                fetcher=make_fetcher({}),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(invalid["status"], "NOT_FOUND")
            self.assertIn("invalid DOI", invalid["detail"])

    def test_retraction_detection_variants(self) -> None:
        vr = self.vr
        with tempfile.TemporaryDirectory() as tmp:
            retracted = make_records(retracted=True)
            self.assertIn("is-retracted-by", retracted["crossref"]["message"]["relation"])
            for name, patch in (
                ("crossref_relation", {"crossref": retracted["crossref"]}),
                (
                    "crossref_update_to",
                    {
                        "crossref": {
                            "message": {
                                **make_records()["crossref"]["message"],
                                "update-to": [{"type": "retraction", "DOI": "x"}],
                            }
                        }
                    },
                ),
                (
                    "crossref_updated_by",
                    {
                        "crossref": {
                            "message": {
                                **make_records()["crossref"]["message"],
                                "updated-by": {"type": "Retraction", "DOI": "x"},
                            }
                        }
                    },
                ),
                ("openalex_flag", {"openalex": make_records(retracted=True)["openalex"]}),
                (
                    "semantic_scholar_flag",
                    {"semantic_scholar": make_records(retracted=True)["semantic_scholar"]},
                ),
            ):
                records = make_records()
                for source, override in patch.items():
                    if source == "openalex":
                        records["openalex"] = override
                    elif source == "semantic_scholar":
                        records["semantic_scholar"] = override
                    else:
                        records["crossref"] = override
                result = vr.verify_doi(
                    "10.1234/test",
                    title="A Great Paper",
                    year=2020,
                    author="Alice Smith",
                    fetcher=make_fetcher(records),
                    cache_dir=tmp,
                    use_cache=False,
                )
                self.assertEqual(result["status"], "RETRACTED", name)
                self.assertTrue(result["retracted"], name)
                self.assertFalse(result["ok"], name)
                self.assertFalse(result["strict_ok"], name)
                self.assertTrue(result["retraction_sources"], name)

            minimal = vr.verify_doi(
                "10.1234/retracted-minimal",
                fetcher=lambda url: {"is_retracted": True}
                if "openalex" in url
                else None,
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(minimal["status"], "RETRACTED")

    def test_year_off_by_one_is_ok_warning(self) -> None:
        vr = self.vr
        with tempfile.TemporaryDirectory() as tmp:
            result = vr.verify_doi(
                "10.1234/test",
                title="A Great Paper",
                year=2021,
                author="Alice Smith",
                fetcher=make_fetcher(
                    make_records(year=2020), missing={"semantic_scholar"}
                ),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(result["status"], "YEAR_OFF_BY_ONE")
            self.assertTrue(result["ok"])
            self.assertTrue(result["strict_ok"])
            self.assertTrue(result["warning"])
            self.assertIn("YEAR_OFF_BY_ONE", result["warnings"])

    def test_arxiv_title_search_search_lists_and_errors(self) -> None:
        vr = self.vr
        atom = ATOM_TEMPLATE.format(
            title="Quantum Thing", year=2021, author="Ada Lovelace"
        )
        with tempfile.TemporaryDirectory() as tmp:
            verified = vr.verify_arxiv(
                "arXiv:2101.00001v2",
                title="Quantum Thing",
                year=2021,
                author="Lovelace",
                fetcher=lambda url: atom,
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(verified["status"], "VERIFIED")
            self.assertEqual(verified["arxiv"], "2101.00001")
            self.assertTrue(verified["ok"])
            mismatch = vr.verify_arxiv(
                "2101.00001",
                title="Different",
                fetcher=lambda url: atom,
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(mismatch["status"], "FIELD_MISMATCH")
            not_found = vr.verify_arxiv(
                "2101.00001",
                fetcher=lambda url: None,
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(not_found["status"], "NOT_FOUND")

            def boom(url: str) -> None:
                raise RuntimeError("down")

            network = vr.verify_arxiv(
                "2101.00001", fetcher=boom, cache_dir=tmp, use_cache=False
            )
            self.assertEqual(network["status"], "NETWORK_ERROR")

            records = make_records()
            search_records = {
                "crossref": {"message": {"items": [records["crossref"]["message"]]}},
                "openalex": {"results": [records["openalex"]]},
                "semantic_scholar": {"data": [records["semantic_scholar"]]},
            }
            title_ok = vr.verify_title(
                "A Great Paper",
                2020,
                "Alice Smith",
                fetcher=make_fetcher(search_records),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(title_ok["status"], "VERIFIED")
            single = vr.verify_title(
                "A Great Paper",
                fetcher=make_fetcher(search_records, missing={"openalex", "semantic_scholar"}),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(single["status"], "SINGLE_SOURCE")
            list_records = {
                "crossref": [records["crossref"]["message"]],
                "openalex": [records["openalex"]],
                "semantic_scholar": [records["semantic_scholar"]],
            }
            list_title = vr.verify_title(
                "A Great Paper",
                fetcher=make_fetcher(list_records),
                cache_dir=tmp,
                use_cache=False,
            )
            self.assertEqual(list_title["status"], "VERIFIED")

    def test_cache_offline_nocache_and_resolve_cache_dir(self) -> None:
        vr = self.vr
        records = make_records()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache"
            calls: list[str] = []
            first = vr.verify_doi(
                "10.1234/cache",
                title="A Great Paper",
                fetcher=make_fetcher(records, calls=calls),
                cache_dir=cache,
            )
            self.assertEqual(first["status"], "VERIFIED")
            self.assertEqual(len(calls), 3)
            cache_files = sorted(cache.glob("*.json"))
            self.assertEqual(len(cache_files), 3)
            for path in cache_files:
                payload = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(payload["version"], 1)
                self.assertIn("url", payload)
                self.assertIn("fetched_at", payload)
                self.assertIsInstance(payload["body"], str)
                expected_name = hashlib.sha256(
                    payload["url"].encode("utf-8")
                ).hexdigest()
                self.assertEqual(path.name, f"{expected_name}.json")

            cached_calls: list[str] = []

            def fail_fetch(url: str) -> None:
                cached_calls.append(url)
                raise AssertionError("network should not be touched on cache hit")

            second = vr.verify_doi(
                "10.1234/cache",
                title="A Great Paper",
                fetcher=fail_fetch,
                cache_dir=cache,
            )
            self.assertEqual(second["status"], "VERIFIED")
            self.assertEqual(cached_calls, [])
            self.assertEqual(len(second["cached_sources"]), 3)

            offline_calls: list[str] = []

            def offline_fetch(url: str) -> None:
                offline_calls.append(url)
                raise AssertionError("offline mode must not fetch")

            offline_hit = vr.verify_doi(
                "10.1234/cache",
                title="A Great Paper",
                fetcher=offline_fetch,
                cache_dir=cache,
                offline=True,
            )
            self.assertEqual(offline_hit["status"], "VERIFIED")
            self.assertEqual(offline_calls, [])
            empty_cache = Path(tmp) / "empty-cache"
            offline_miss = vr.verify_doi(
                "10.1234/cache",
                title="A Great Paper",
                fetcher=offline_fetch,
                cache_dir=empty_cache,
                offline=True,
            )
            self.assertEqual(offline_miss["status"], "NETWORK_ERROR")
            self.assertEqual(offline_calls, [])
            self.assertFalse(empty_cache.exists())

            nocache_calls: list[str] = []
            nocache_dir = Path(tmp) / "nocache"
            nocache = vr.verify_doi(
                "10.1234/cache",
                title="A Great Paper",
                fetcher=make_fetcher(records, calls=nocache_calls),
                cache_dir=nocache_dir,
                use_cache=False,
            )
            self.assertEqual(nocache["status"], "VERIFIED")
            self.assertEqual(len(nocache_calls), 3)
            self.assertEqual(list(nocache_dir.glob("*.json")), [])

            explicit = vr.resolve_cache_dir(Path(tmp) / "explicit")
            self.assertEqual(explicit, Path(tmp) / "explicit")
            with mock.patch.dict(
                os.environ, {"PLUGIN_DATA": str(Path(tmp) / "data")}, clear=False
            ):
                env_cache = vr.resolve_cache_dir()
                self.assertEqual(env_cache, Path(tmp) / "data" / "ref-cache")
            with mock.patch.dict(
                os.environ, {"HOME": str(Path(tmp) / "home")}, clear=False
            ):
                os.environ.pop("PLUGIN_DATA", None)
                default_cache = vr.resolve_cache_dir()
                self.assertEqual(
                    default_cache,
                    Path(tmp) / "home" / ".cache" / "afr-ref-cache",
                )

    def test_verify_bib_batch(self) -> None:
        vr = self.vr
        atom = ATOM_TEMPLATE.format(
            title="Arxiv Paper", year=2021, author="Bob Jones"
        )
        records = make_records()
        search_records = {
            "crossref": {"message": {"items": [records["crossref"]["message"]]}},
            "openalex": {"results": [records["openalex"]]},
            "semantic_scholar": {"data": [records["semantic_scholar"]]},
        }

        def fetcher(url: str) -> object:
            if "arxiv.org" in url:
                return atom
            if "api.crossref.org/works/" in url and "query." not in url:
                return records["crossref"]
            if (
                "api.openalex.org/works/doi:" in url
                or "graph/v1/paper/DOI:" in url
            ):
                return records[source_name(url)]
            return search_records[source_name(url)]

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "refs.bib").write_text(
                "\n".join(
                    [
                        "@article{doikey,",
                        "  author = {Alice Smith},",
                        "  title = {A Great Paper},",
                        "  year = {2020},",
                        "  doi = {10.1234/test}",
                        "}",
                        "@article{arxkey,",
                        "  author = {Bob Jones},",
                        "  title = {Arxiv Paper},",
                        "  year = {2021},",
                        "  eprint = {2101.00001},",
                        "  archiveprefix = {arXiv}",
                        "}",
                        "@article{titlekey,",
                        "  author = {Alice Smith},",
                        "  title = {A Great Paper},",
                        "  year = {2020}",
                        "}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            report = vr.verify_bib(
                ws / "refs.bib",
                ws,
                fetcher=fetcher,
                cache_dir=ws / "cache",
            )
            self.assertTrue(report["ok"])
            self.assertTrue(report["strict_ok"])
            self.assertEqual(report["counts"], {"VERIFIED": 3})
            self.assertEqual(len(report["results"]), 3)
            by_key = {item["key"]: item for item in report["results"]}
            self.assertEqual(by_key["doikey"]["status"], "VERIFIED")
            self.assertEqual(by_key["arxkey"]["status"], "VERIFIED")
            self.assertEqual(by_key["titlekey"]["status"], "VERIFIED")
            self.assertEqual(report["bib_file"], "refs.bib")

    def test_default_fetch_user_agent_and_errors_and_cli(self) -> None:
        vr = self.vr
        seen: dict[str, object] = {}

        class FakeResponse:
            def read(self) -> bytes:
                return b"payload"

            def close(self) -> None:
                seen["closed"] = True

        def fake_urlopen(request, timeout=0):
            seen["request"] = request
            seen["timeout"] = timeout
            return FakeResponse()

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            body = vr.default_fetch("https://example.invalid/record")
        self.assertEqual(body, "payload")
        self.assertEqual(vr.USER_AGENT, "antigravity-for-researchers/1.0")
        request = seen["request"]
        self.assertEqual(request.get_header("User-agent"), vr.USER_AGENT)
        self.assertEqual(seen["timeout"], vr.REQUEST_TIMEOUT)
        self.assertTrue(seen.get("closed"))

        import urllib.error

        with mock.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.HTTPError(
                "https://example.invalid", 404, "Not Found", {}, None
            ),
        ):
            with self.assertRaises(vr.NotFoundError):
                vr.default_fetch("https://example.invalid")
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.HTTPError(
                "https://example.invalid", 500, "Server Error", {}, None
            ),
        ):
            with self.assertRaises(vr.NetworkError):
                vr.default_fetch("https://example.invalid")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            cache = ws / "cache"
            records = make_records()
            verified = vr.verify_doi(
                "10.1234/test",
                title="A Great Paper",
                fetcher=make_fetcher(records),
                cache_dir=cache,
            )
            self.assertEqual(verified["status"], "VERIFIED")
            cli_hit = run_script(
                VERIFY_REFS,
                [
                    "--doi",
                    "10.1234/test",
                    "--title",
                    "A Great Paper",
                    "--json",
                    "--offline",
                    "--cache-dir",
                    str(cache),
                ],
            )
            self.assertEqual(cli_hit.returncode, 0, cli_hit.stderr)
            hit_data = json.loads(cli_hit.stdout)
            self.assertEqual(hit_data["status"], "VERIFIED")
            self.assertEqual(len(hit_data["cached_sources"]), 3)

            empty = ws / "empty"
            cli_miss = run_script(
                VERIFY_REFS,
                [
                    "--doi",
                    "10.1234/absent",
                    "--json",
                    "--offline",
                    "--cache-dir",
                    str(empty),
                ],
            )
            self.assertEqual(cli_miss.returncode, 0, cli_miss.stderr)
            miss_data = json.loads(cli_miss.stdout)
            self.assertEqual(miss_data["status"], "NETWORK_ERROR")
            self.assertFalse(miss_data["ok"])
            cli_strict = run_script(
                VERIFY_REFS,
                [
                    "--doi",
                    "10.1234/absent",
                    "--json",
                    "--offline",
                    "--strict",
                    "--cache-dir",
                    str(empty),
                ],
            )
            self.assertEqual(cli_strict.returncode, 1)
            self.assertEqual(json.loads(cli_strict.stdout)["status"], "NETWORK_ERROR")

            bib_ws = ws / "bibws"
            bib_ws.mkdir()
            (bib_ws / "refs.bib").write_text(
                "@article{nope, author={A}, title={T}, year={2020}, doi={10.1234/nope}}\n",
                encoding="utf-8",
            )
            cli_bib = run_script(
                VERIFY_REFS,
                [
                    "--bib",
                    "refs.bib",
                    "--json",
                    "--offline",
                    "--strict",
                    "--cache-dir",
                    str(empty),
                ],
                cwd=bib_ws,
            )
            self.assertEqual(cli_bib.returncode, 1)
            bib_data = json.loads(cli_bib.stdout)
            self.assertEqual(bib_data["counts"], {"NETWORK_ERROR": 1})
            self.assertEqual(bib_data["results"][0]["key"], "nope")


class CheckBibHardeningTests(unittest.TestCase):
    """Verify Wave 3 BibTeX parsing, closure, duplicate, and context hardening."""

    def test_parse_errors_macros_duplicates_and_full_sentence_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            long_sentence = (
                "A long opening clause with many words keeps going before the "
                "citation \\cite{good} and continues well past one hundred and forty "
                "characters so the entire sentence must survive extraction without "
                "any clipping at all."
            )
            (ws / "main.tex").write_text(
                "\n".join(
                    [
                        long_sentence,
                        r"\cite{arx1,dupdoi}",
                        r"\bibliography{refs}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "refs.bib").write_text(
                "\n".join(
                    [
                        r'@string{J = "Journal " # "of Tests"}',
                        r"@article{good,",
                        r"  author = {Alice Smith},",
                        r"  title = {Good Paper},",
                        r"  year = {2020},",
                        r"  journal = J,",
                        r"  doi = {https://doi.org/10.5555/ABC}",
                        r"}",
                        r"@article{dupdoi,",
                        r"  author = {Bob Jones},",
                        r"  title = {Duplicate DOI},",
                        r"  year = {2021},",
                        r"  doi = {10.5555/abc}",
                        r"}",
                        r"@article{arx1,",
                        r"  author = {Cat Doe},",
                        r"  title = {Arxiv One},",
                        r"  year = {2022},",
                        r"  eprint = {2101.00001},",
                        r"  archiveprefix = {arXiv}",
                        r"}",
                        r"@article{arx2,",
                        r"  author = {Dan Roe},",
                        r"  title = {Arxiv Two},",
                        r"  year = {2022},",
                        r"  url = {https://arxiv.org/abs/2101.00001v2}",
                        r"}",
                        r"@article{bad key, author={X}, title={Y}, year={2020}}",
                        r"@article{broken, title={unclosed",
                        r"@string{malformedstring}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            proc = run_script(CHECK_BIB, [str(ws), "--json"])
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            rep = json.loads(proc.stdout)
            self.assertFalse(rep["ok"])
            self.assertEqual(rep["project_dir"], ".")
            findings = rep["findings"]
            parse_errors = [f for f in findings if f["reason"] == "PARSE_ERROR"]
            self.assertGreaterEqual(len(parse_errors), 3)
            self.assertTrue(any("unbalanced" in f["detail"] for f in parse_errors))
            self.assertTrue(any("malformed entry" in f["detail"] for f in parse_errors))
            self.assertTrue(
                any("malformed @string" in f["detail"] for f in parse_errors)
            )
            duplicate_doi = [f for f in findings if f["reason"] == "DUPLICATE_DOI"]
            self.assertEqual(len(duplicate_doi), 1)
            self.assertIn("good", duplicate_doi[0]["detail"])
            self.assertIn("dupdoi", duplicate_doi[0]["detail"])
            duplicate_arx = [f for f in findings if f["reason"] == "DUPLICATE_ARXIV"]
            self.assertEqual(len(duplicate_arx), 1)
            self.assertIn("arx1", duplicate_arx[0]["detail"])
            self.assertIn("arx2", duplicate_arx[0]["detail"])

            ctx_by_key = {}
            for ctx in rep["cited_contexts"]:
                ctx_by_key.setdefault(ctx["key"], []).append(ctx)
            good_ctx = ctx_by_key["good"][0]
            self.assertIn("continues well past one hundred and forty", good_ctx["context"])
            self.assertIn("any clipping at all.", good_ctx["context"])
            self.assertEqual(
                good_ctx["bib_entry"]["fields"]["journal"], "Journal of Tests"
            )
            self.assertEqual(good_ctx["tex"], "main.tex")
            self.assertFalse(any(Path(f["location"]).is_absolute() for f in findings))
            self.assertEqual(rep["bib_files"], ["refs.bib"])
            self.assertEqual(rep["tex_files"], ["main.tex"])

    def test_includeonly_recursive_discovery_exclusions_and_allow_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "paper").mkdir()
            (ws / "paper" / "main.tex").write_text(
                "\n".join(
                    [
                        r"\documentclass{article}",
                        r"\begin{document}",
                        r"\includeonly{paper/keep}",
                        r"\include{paper/keep}",
                        r"\include{paper/skip}",
                        r"\bibliography{refs}",
                        r"\end{document}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "paper" / "keep.tex").write_text(
                r"Kept claim \cite{kee2020}." + "\n", encoding="utf-8"
            )
            (ws / "paper" / "skip.tex").write_text(
                r"Skipped claim \cite{skip2020}." + "\n", encoding="utf-8"
            )
            for excluded in ("Overleaf", "build", "tmp", ".venv", "node_modules"):
                (ws / excluded).mkdir()
                (ws / excluded / "ghost.tex").write_text(
                    r"\cite{ghost2020}" + "\n", encoding="utf-8"
                )
            (ws / "paper" / "refs.bib").write_text(
                "@article{kee2020, author={Alice Smith}, title={K}, year={2020}}\n",
                encoding="utf-8",
            )
            proc = run_script(CHECK_BIB, [str(ws), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rep = json.loads(proc.stdout)
            self.assertTrue(rep["ok"])
            self.assertEqual(
                set(rep["tex_files"]), {"paper/main.tex", "paper/keep.tex"}
            )
            self.assertEqual(rep["bib_files"], ["paper/refs.bib"])
            reasons = {(f["reason"], f["key"]) for f in rep["findings"]}
            self.assertNotIn(("MISSING_KEY", "skip2020"), reasons)
            self.assertNotIn(("MISSING_KEY", "ghost2020"), reasons)
            self.assertEqual(rep["project_dir"], ".")

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "Overleaf").mkdir()
            (ws / "Overleaf" / "old.tex").write_text(
                r"\cite{ghost2020}", encoding="utf-8"
            )
            proc = run_script(CHECK_BIB, [str(ws), "--json"])
            self.assertEqual(proc.returncode, 1)
            rep = json.loads(proc.stdout)
            self.assertTrue(rep["no_tex_found"])
            self.assertIn("NO_TEX_FOUND", [f["reason"] for f in rep["findings"]])
            self.assertNotIn(
                ("MISSING_KEY", "ghost2020"),
                {(f["reason"], f["key"]) for f in rep["findings"]},
            )
            proc_ok = run_script(CHECK_BIB, [str(ws), "--json", "--allow-empty"])
            self.assertEqual(proc_ok.returncode, 0)
            rep_ok = json.loads(proc_ok.stdout)
            self.assertTrue(rep_ok["ok"])
            self.assertTrue(rep_ok["no_tex_found"])

    def test_citefield_nocite_strict_warnings_bib_options_and_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "main.tex").write_text(
                "\n".join(
                    [
                        r"Selector call \citefield{journaltitle}{smith2020}.",
                        r"Name call \citename{author}{smith2020}.",
                        r"List call \citelist{location}{smith2020}.",
                        r"\nocite{nocitekey}",
                        r"\bibliography{refs}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (ws / "refs.bib").write_text(
                "\n".join(
                    [
                        "@article{smith2020,",
                        "  author = {Alice Smith},",
                        "  title = {Smith Paper},",
                        "  year = {2020},",
                        "  journal = {Journal of Tests}",
                        "}",
                        "@misc{nocitekey,",
                        "  author = {Bob Jones},",
                        "  title = {Nocite Paper}",
                        "}",
                        "@misc{unusedkey,",
                        "  author = {Cat Doe},",
                        "  title = {Unused Paper},",
                        "  year = {2022},",
                        "  doi = {https://doi.org/10.1234/badformat?}",
                        "}",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            proc = run_script(CHECK_BIB, [str(ws), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            rep = json.loads(proc.stdout)
            self.assertTrue(rep["ok"])
            keys = {c["key"] for c in rep["cited_contexts"]}
            self.assertEqual(keys, {"smith2020"})
            self.assertNotIn("journaltitle", keys)
            self.assertNotIn("author", keys)
            self.assertEqual(rep["nocite_keys"], ["nocitekey"])
            self.assertFalse(rep["nocite_star"])
            self.assertEqual(rep["bib_keys"], ["nocitekey", "smith2020", "unusedkey"])
            reasons = {(f["reason"], f["key"]) for f in rep["findings"]}
            self.assertIn(("UNUSED_KEY", "unusedkey"), reasons)
            self.assertIn(("MALFORMED_DOI", "unusedkey"), reasons)
            self.assertIn(("INCOMPLETE_ENTRY", "nocitekey"), reasons)
            self.assertFalse(rep["strict_failed"])

            strict_proc = run_script(CHECK_BIB, [str(ws), "--json", "--strict-warnings"])
            self.assertEqual(strict_proc.returncode, 1)
            strict_rep = json.loads(strict_proc.stdout)
            self.assertTrue(strict_rep["strict_warnings"])
            self.assertTrue(strict_rep["strict_failed"])
            self.assertFalse(strict_rep["ok"])

            extra = ws / "extra.bib"
            extra.write_text(
                "@misc{extraonly, author={Dan Roe}, title={Extra}, year={2023}}\n",
                encoding="utf-8",
            )
            augmented = run_script(CHECK_BIB, [str(ws), "--json", "--bib", "extra.bib"])
            aug_rep = json.loads(augmented.stdout)
            self.assertEqual(aug_rep["bib_files"], ["extra.bib", "refs.bib"])
            only = run_script(
                CHECK_BIB,
                [str(ws), "--json", "--bib", "extra.bib", "--bib-only"],
            )
            only_rep = json.loads(only.stdout)
            self.assertEqual(only_rep["bib_files"], ["extra.bib"])
            only_reasons = {(f["reason"], f["key"]) for f in only_rep["findings"]}
            self.assertIn(("MISSING_KEY", "smith2020"), only_reasons)
            self.assertNotIn(("UNUSED_KEY", "name"), only_reasons)

            missing = run_script(CHECK_BIB, [str(ws / "nope"), "--json"])
            self.assertEqual(missing.returncode, 1)
            miss_rep = json.loads(missing.stdout)
            self.assertEqual(miss_rep["project_dir"], ".")
            self.assertEqual(miss_rep["findings"][0]["reason"], "MISSING_PROJECT_DIR")
            self.assertEqual(miss_rep["findings"][0]["location"], ".")

            missing_tex = run_script(
                CHECK_BIB,
                [str(ws), "--json", "--tex", "does_not_exist.tex"],
            )
            self.assertEqual(missing_tex.returncode, 1)
            miss_tex_rep = json.loads(missing_tex.stdout)
            self.assertEqual(
                [f["reason"] for f in miss_tex_rep["findings"]],
                ["MISSING_TEX_FILE"],
            )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "main.tex").write_text(
                r"\nocite{*}" + "\n" + r"\cite{smith2020}" + "\n", encoding="utf-8"
            )
            (ws / "refs.bib").write_text(
                "@article{smith2020, author={Alice Smith}, title={T}, year={2020}}\n"
                "@article{other, author={Bob Jones}, title={U}, year={2021}}\n",
                encoding="utf-8",
            )
            proc = run_script(CHECK_BIB, [str(ws), "--json"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            rep = json.loads(proc.stdout)
            self.assertTrue(rep["nocite_star"])
            self.assertFalse(
                any(f["reason"] == "UNUSED_KEY" for f in rep["findings"])
            )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "main.tex").write_text(
                r"\cite{smith2020}" + "\n" + r"\bibliography{refs}" + "\n",
                encoding="utf-8",
            )
            (ws / "refs.bib").write_text(
                "@article{smith2020, author={Alice Smith}, title={T}, year={2020}}\n",
                encoding="utf-8",
            )
            (ws / "extra.bib").write_text(
                "@article{extra, author={Bob Jones}, title={U}, year={2021}}\n",
                encoding="utf-8",
            )
            proc = run_script(CHECK_BIB, [str(ws), "--json", "--bib", "extra.bib"])
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(
                json.loads(proc.stdout)["bib_files"], ["extra.bib", "refs.bib"]
            )


def run_audit_workflow(namespace: dict) -> None:
    src = AUDIT_CITATIONS.read_text(encoding="utf-8")
    code = compile(src, str(AUDIT_CITATIONS), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    async def runner() -> None:
        value = eval(code, namespace)
        if asyncio.iscoroutine(value):
            await value

    asyncio.run(runner())


def write_audit_workspace(
    ws: Path,
    keys: tuple[str, ...],
    *,
    main_tex: str | None = None,
    bib_entries: dict[str, str] | None = None,
) -> None:
    (ws / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
    if main_tex is None:
        tex_lines = [rf"\cite{{{key}}}" for key in keys]
        tex_lines.append(r"\bibliography{refs}")
        main_tex = "\n".join(tex_lines) + "\n"
    (ws / "main.tex").write_text(main_tex, encoding="utf-8")
    bib_lines = []
    for key in keys:
        if bib_entries and key in bib_entries:
            bib_lines.append(bib_entries[key])
        else:
            bib_lines.append(
                f"@article{{{key}, author={{Alice Smith}}, title={{Title {key}}}, "
                "year={2020}, doi={10.5555/" + key + "}}"
            )
    (ws / "refs.bib").write_text("\n".join(bib_lines) + "\n", encoding="utf-8")


class AuditCitationsTests(unittest.TestCase):
    """Verify deterministic-first workflow, strict validation, and reports."""

    def make_agent(self, responses: dict[str, object] | None = None):
        prompts: list[str] = []
        schemas: list[dict] = []

        async def fake_agent(
            prompt=None,
            schema=None,
            role=None,
            type_name="self",
            workspace="inherit",
            model=None,
        ):
            key = role.split("Verify ", 1)[1] if role and role.startswith("Verify ") else ""
            prompts.append(prompt or "")
            schemas.append(schema or {})
            if responses is not None and key in responses:
                value = responses[key]
                return value(key) if callable(value) else value
            return {
                "key": key,
                "claim_support": "SUPPORTED",
                "evidence_source": "abstract",
                "discrepancies": [],
                "notes": "ok",
            }

        return fake_agent, prompts, schemas

    async def fake_parallel(self, items, fn):
        return await asyncio.gather(*(fn(item) for item in items))

    def test_inprocess_injection_prompt_schema_markdown_and_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            lines = [
                f"Sentence marker{i} cites \\cite{{key1}} with context." for i in range(1, 7)
            ]
            long_tail = (
                "Long clause marker keeps going across more than one hundred and forty "
                "characters before the citation \\cite{key1} and finishes with a unique "
                "tail marker here."
            )
            tex = "\n".join(
                lines
                + [long_tail, r"Other \cite{key2}.", r"\nocite{nkey}", r"\bibliography{refs}"]
            )
            bib_entries = {
                "nkey": "@article{nkey, author={Cat Doe}, title={Nocite}, year={2022}}",
            }
            write_audit_workspace(
                ws,
                ("key1", "key2", "nkey"),
                main_tex=tex + "\n",
                bib_entries=bib_entries,
            )
            responses = {
                "key1": {
                    "key": "key1",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "abstract",
                    "discrepancies": ["bad | cell\nline"],
                    "notes": "line1\nline2 | note",
                },
                "key2": {
                    "key": "key2",
                    "claim_support": "PARTIALLY_SUPPORTED",
                    "evidence_source": "full text",
                    "discrepancies": [],
                    "notes": "mostly",
                },
                "nkey": {
                    "key": "nkey",
                    "claim_support": "UNCERTAIN",
                    "evidence_source": "bibliography only",
                    "discrepancies": [],
                    "notes": "no claim context",
                },
            }
            fake_agent, prompts, schemas = self.make_agent(responses)
            ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "report_path": "audits/citations.md",
                    "verify_results": [
                        {"key": "key1", "status": "VERIFIED", "detail": "ok"},
                        {"key": "key2", "status": "VERIFIED", "detail": "ok"},
                        {"key": "nkey", "status": "VERIFIED", "detail": "ok"},
                    ],
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": self.fake_parallel,
            }
            run_audit_workflow(ns)
            res = ns["result"]
            self.assertTrue(res["ok"], res["errors"])
            self.assertTrue(res["strict_ok"])
            self.assertTrue(res["bib_ok"])
            self.assertEqual(res["project_dir"], ".")
            self.assertEqual(res["report_path"], "audits/citations.md")
            self.assertEqual(res["keys_total"], 3)
            self.assertEqual(res["keys_audited"], 3)
            self.assertEqual(res["keys_omitted"], 0)
            self.assertEqual(res["deterministic_checked"], 3)
            self.assertTrue(res["deterministic_ok"])
            self.assertEqual(
                res["deterministic_statuses"],
                {"key1": "VERIFIED", "key2": "VERIFIED", "nkey": "VERIFIED"},
            )
            self.assertEqual(res["nocite_keys"], ["nkey"])
            self.assertEqual(res["bib_files"], ["refs.bib"])
            self.assertEqual(len(prompts), 3)
            prompt_key1 = next(p for p in prompts if "Citation key: key1" in p)
            self.assertIn("AUTHORITATIVE", prompt_key1)
            self.assertIn("claim entailment", prompt_key1)
            self.assertIn("Do NOT re-verify or override", prompt_key1)
            for i in range(1, 7):
                self.assertIn(f"Sentence marker{i}", prompt_key1)
            self.assertIn("finishes with a unique tail marker here.", prompt_key1)
            self.assertIn("VERIFIED", prompt_key1)
            self.assertNotIn("metadata_status", prompt_key1)
            self.assertEqual(
                schemas[0]["properties"]["claim_support"]["enum"],
                [
                    "SUPPORTED",
                    "PARTIALLY_SUPPORTED",
                    "UNSUPPORTED",
                    "UNCERTAIN",
                    "UNVERIFIED",
                ],
            )
            self.assertIn("evidence_source", schemas[0]["properties"])
            self.assertNotIn("metadata_status", schemas[0]["properties"])
            self.assertNotIn("verified_source", schemas[0]["properties"])
            md = (ws / "audits" / "citations.md").read_text(encoding="utf-8")
            for heading in (
                "## Offline BibTeX Findings",
                "## Deterministic Verification",
                "## Nocite Entries",
                "## Verification Results",
            ):
                self.assertIn(heading, md)
            self.assertIn("`VERIFIED`", md)
            self.assertIn("`PARTIALLY_SUPPORTED`", md)
            self.assertIn("`UNCERTAIN`", md)
            self.assertIn(r"line1 line2 \| note", md)
            self.assertIn(r"bad \| cell line", md)
            self.assertNotIn("line2\nnote", md)
            self.assertIn("### `key1` discrepancies", md)
            for row in res["verifications"]:
                self.assertNotIn("metadata_status", row)
                self.assertNotIn("verified_source", row)

    def test_strict_validation_and_claim_failures(self) -> None:
        cases = [
            (
                "legacy_fields",
                {
                    "key": "k1",
                    "metadata_status": "VERIFIED",
                    "claim_support": "SUPPORTED",
                    "verified_source": "OpenAlex",
                    "discrepancies": [],
                    "notes": "old",
                },
                "legacy fields",
            ),
            (
                "legacy_alongside_new",
                {
                    "key": "k1",
                    "metadata_status": "VERIFIED",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "abstract",
                    "verified_source": "OpenAlex",
                    "discrepancies": [],
                    "notes": "mixed",
                },
                "legacy fields",
            ),
            (
                "key_mismatch",
                {
                    "key": "other",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "abstract",
                    "discrepancies": [],
                    "notes": "wrong key",
                },
                "key mismatch",
            ),
            (
                "bad_enum",
                {
                    "key": "k1",
                    "claim_support": "CONTRADICTED",
                    "evidence_source": "abstract",
                    "discrepancies": [],
                    "notes": "old enum",
                },
                "claim_support must be one of",
            ),
            (
                "empty_evidence",
                {
                    "key": "k1",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "   ",
                    "discrepancies": [],
                    "notes": "no source",
                },
                "evidence_source must be a non-empty string",
            ),
            (
                "missing_field",
                {
                    "key": "k1",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "abstract",
                    "discrepancies": [],
                },
                "missing required fields: notes",
            ),
            (
                "bad_discrepancies",
                {
                    "key": "k1",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "abstract",
                    "discrepancies": "not a list",
                    "notes": "x",
                },
                "discrepancies must be a list of strings",
            ),
        ]
        for name, verdict, expected_error in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                write_audit_workspace(ws, ("k1",))
                fake_agent, _prompts, _schemas = self.make_agent({"k1": verdict})
                ns = {
                    "__file__": str(AUDIT_CITATIONS),
                    "WORKSPACES": (str(ws),),
                    "args": {
                        "project_dir": ".",
                        "verify_results": [{"key": "k1", "status": "VERIFIED"}],
                    },
                    "log": lambda *a: None,
                    "phase": lambda name: None,
                    "agent": fake_agent,
                    "parallel": self.fake_parallel,
                }
                run_audit_workflow(ns)
                res = ns["result"]
                self.assertFalse(res["ok"], name)
                self.assertFalse(res["strict_ok"], name)
                self.assertTrue(
                    any(expected_error in err for err in res["validation_errors"]),
                    (name, res["validation_errors"]),
                )
                row = res["verifications"][0]
                self.assertEqual(row["key"], "k1")
                self.assertNotIn("metadata_status", row)
                self.assertNotIn("verified_source", row)
                if name == "bad_enum":
                    self.assertEqual(row["claim_support"], "UNVERIFIED")
                    self.assertFalse(res["ok"])

        for claim in ("UNSUPPORTED", "UNVERIFIED"):
            with self.subTest(claim=claim), tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                write_audit_workspace(ws, ("k1",))
                fake_agent, _prompts, _schemas = self.make_agent(
                    {
                        "k1": {
                            "key": "k1",
                            "claim_support": claim,
                            "evidence_source": "abstract",
                            "discrepancies": [],
                            "notes": "bad",
                        }
                    }
                )
                ns = {
                    "__file__": str(AUDIT_CITATIONS),
                    "WORKSPACES": (str(ws),),
                    "args": {
                        "project_dir": ".",
                        "deterministic_evidence": {"k1": "VERIFIED"},
                    },
                    "log": lambda *a: None,
                    "phase": lambda name: None,
                    "agent": fake_agent,
                    "parallel": self.fake_parallel,
                }
                run_audit_workflow(ns)
                res = ns["result"]
                self.assertFalse(res["ok"], claim)
                self.assertTrue(any(claim in err for err in res["errors"]))

    def test_deterministic_failure_statuses_and_year_warning(self) -> None:
        for status in (
            "RETRACTED",
            "FIELD_MISMATCH",
            "SINGLE_SOURCE",
            "NOT_FOUND",
            "NETWORK_ERROR",
        ):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                ws = Path(tmp)
                write_audit_workspace(ws, ("k1",))
                fake_agent, _prompts, _schemas = self.make_agent()
                ns = {
                    "__file__": str(AUDIT_CITATIONS),
                    "WORKSPACES": (str(ws),),
                    "args": {
                        "project_dir": ".",
                        "verify_results": [
                            {"key": "k1", "status": status, "detail": status}
                        ],
                    },
                    "log": lambda *a: None,
                    "phase": lambda name: None,
                    "agent": fake_agent,
                    "parallel": self.fake_parallel,
                }
                run_audit_workflow(ns)
                res = ns["result"]
                self.assertFalse(res["ok"], status)
                self.assertFalse(res["strict_ok"], status)
                self.assertFalse(res["deterministic_ok"], status)
                self.assertTrue(
                    any(status in err for err in res["errors"]),
                    (status, res["errors"]),
                )
                self.assertEqual(res["deterministic_statuses"]["k1"], status)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1",))
            fake_agent, _prompts, _schemas = self.make_agent()
            ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "verify_results": [
                        {"key": "k1", "status": "YEAR_OFF_BY_ONE"}
                    ],
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": self.fake_parallel,
            }
            run_audit_workflow(ns)
            res = ns["result"]
            self.assertTrue(res["ok"], res["errors"])
            self.assertTrue(res["deterministic_ok"])
            self.assertTrue(res["warnings"])

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1",))
            fake_agent, _prompts, _schemas = self.make_agent()
            ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "verify_results": [{"key": "other", "status": "VERIFIED"}],
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": self.fake_parallel,
            }
            run_audit_workflow(ns)
            res = ns["result"]
            self.assertFalse(res["ok"])
            self.assertTrue(any("missing deterministic evidence" in e for e in res["errors"]))

    def test_omitted_responses_and_max_keys_and_not_checked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1", "k2"))
            fake_agent, _prompts, _schemas = self.make_agent()

            async def short_parallel(items, fn):
                return [await fn(items[0])]

            ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "verify_results": [
                        {"key": "k1", "status": "VERIFIED"},
                        {"key": "k2", "status": "VERIFIED"},
                    ],
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": short_parallel,
            }
            run_audit_workflow(ns)
            res = ns["result"]
            self.assertFalse(res["ok"])
            self.assertEqual(res["keys_total"], 2)
            self.assertEqual(res["keys_audited"], 1)
            self.assertTrue(
                any("missing auditor response" in e for e in res["validation_errors"])
            )

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1", "k2"))
            fake_agent, prompts, _schemas = self.make_agent()
            ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "report_path": "audits/truncated.md",
                    "max_keys": 1,
                    "verify_results": [
                        {"key": "k1", "status": "VERIFIED"},
                        {"key": "k2", "status": "VERIFIED"},
                    ],
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": self.fake_parallel,
            }
            run_audit_workflow(ns)
            res = ns["result"]
            self.assertFalse(res["ok"])
            self.assertTrue(any("omitted due to max_keys=1" in e for e in res["errors"]))
            self.assertEqual(res["keys_omitted"], 1)
            self.assertEqual(res["keys_audited"], 1)
            self.assertEqual(len(prompts), 1)
            md = (ws / "audits" / "truncated.md").read_text(encoding="utf-8")
            self.assertIn("## Not Checked", md)
            self.assertIn("`k2`", md)

    def test_subprocess_verify_refs_flags_order_and_injection_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1",))
            fake_verify = ws / "fake_verify.py"
            fake_verify.write_text(
                "import json\n"
                "from pathlib import Path\n"
                "import sys\n"
                "Path('order.log').open('a', encoding='utf-8').write("
                "'verify ' + ' '.join(sys.argv[1:]) + '\\n')\n"
                "print(json.dumps({'results': [{'key': 'k1', "
                "'status': 'VERIFIED', 'detail': 'ok'}]}))\n",
                encoding="utf-8",
            )
            order_log = ws / "order.log"

            async def agent(prompt=None, schema=None, role=None, **kwargs):
                order_log.open("a", encoding="utf-8").write("agent\n")
                return {
                    "key": "k1",
                    "claim_support": "SUPPORTED",
                    "evidence_source": "abstract",
                    "discrepancies": [],
                    "notes": "ok",
                }

            ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "report_path": "audits/sub.md",
                    "offline": True,
                    "no_cache": True,
                    "cache_dir": "my-cache",
                    "verify_refs_script": "fake_verify.py",
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": agent,
                "parallel": self.fake_parallel,
            }
            run_audit_workflow(ns)
            res = ns["result"]
            self.assertTrue(res["ok"], res["errors"])
            lines = order_log.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines[0].startswith("verify "), lines)
            self.assertEqual(lines[1], "agent")
            verify_line = lines[0]
            self.assertIn("--bib refs.bib", verify_line)
            self.assertIn("--json", verify_line)
            self.assertIn("--offline", verify_line)
            self.assertIn("--no-cache", verify_line)
            self.assertIn("--cache-dir", verify_line)
            self.assertIn("my-cache", verify_line)
            self.assertEqual(res["deterministic_checked"], 1)

            # Injected deterministic_evidence mapping bypasses verify_refs subprocess.
            fake_agent, _prompts, _schemas = self.make_agent()
            ns_inject = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "args": {
                    "project_dir": ".",
                    "report_path": "audits/inject.md",
                    "deterministic_evidence": {"k1": "VERIFIED"},
                },
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": self.fake_parallel,
            }
            run_audit_workflow(ns_inject)
            self.assertTrue(ns_inject["result"]["ok"])
            self.assertEqual(
                ns_inject["result"]["deterministic_statuses"], {"k1": "VERIFIED"}
            )

    def test_report_guard_argument_validation_and_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1",))
            fake_agent, _prompts, _schemas = self.make_agent()
            base_args = {
                "project_dir": ".",
                "verify_results": [{"key": "k1", "status": "VERIFIED"}],
            }
            base_ns = {
                "__file__": str(AUDIT_CITATIONS),
                "WORKSPACES": (str(ws),),
                "log": lambda *a: None,
                "phase": lambda name: None,
                "agent": fake_agent,
                "parallel": self.fake_parallel,
            }
            for report_path in (
                "main.tex",
                "refs.bib",
                "AGENTS.md",
                "report.md",
                "../escape.md",
                "audits/../main.tex",
            ):
                ns = dict(base_ns, args={**base_args, "report_path": report_path})
                with self.assertRaises(ValueError, msg=report_path):
                    run_audit_workflow(ns)
            self.assertIn(r"\cite{k1}", (ws / "main.tex").read_text(encoding="utf-8"))

            existing = ws / "audits" / "existing.md"
            existing.parent.mkdir(parents=True)
            existing.write_text("keep\n", encoding="utf-8")
            ns_existing = dict(
                base_ns, args={**base_args, "report_path": "audits/existing.md"}
            )
            with self.assertRaises(ValueError):
                run_audit_workflow(ns_existing)
            self.assertEqual(existing.read_text(encoding="utf-8"), "keep\n")

            (ws / "audits" / "adir").mkdir()
            ns_dir = dict(base_ns, args={**base_args, "report_path": "audits/adir"})
            with self.assertRaises(ValueError):
                run_audit_workflow(ns_dir)

            for bad_args in (
                {"project_dir": ".", "tex_files": "main.tex"},
                {"project_dir": ".", "tex_files": [""]},
                {"project_dir": ".", "tex_files": [123]},
                {"project_dir": ".", "bib_files": ["   "]},
                {"project_dir": ".", "bib_files": [None]},
                {"project_dir": ".", "max_keys": 0},
                {"project_dir": ".", "max_keys": -1},
                {"project_dir": ".", "max_keys": "abc"},
                {"project_dir": ".", "cache_dir": "   "},
                {"project_dir": ".", "verify_refs_script": "missing_verify.py"},
            ):
                ns = dict(base_ns, args=bad_args)
                with self.assertRaises(ValueError, msg=repr(bad_args)):
                    run_audit_workflow(ns)

            missing_proj = dict(
                base_ns, args={**base_args, "project_dir": "does_not_exist"}
            )
            with self.assertRaises(ValueError):
                run_audit_workflow(missing_proj)

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            write_audit_workspace(ws, ("k1",))
            outside = ws.parent / "outside_audits"
            outside.mkdir()
            try:
                (ws / "audits").symlink_to(outside, target_is_directory=True)
                fake_agent, _prompts, _schemas = self.make_agent()
                ns = {
                    "__file__": str(AUDIT_CITATIONS),
                    "WORKSPACES": (str(ws),),
                    "args": {
                        "project_dir": ".",
                        "report_path": "audits/symlink.md",
                        "verify_results": [{"key": "k1", "status": "VERIFIED"}],
                    },
                    "log": lambda *a: None,
                    "phase": lambda name: None,
                    "agent": fake_agent,
                    "parallel": self.fake_parallel,
                }
                with self.assertRaises(ValueError):
                    run_audit_workflow(ns)
                self.assertEqual(list(outside.iterdir()), [])
            finally:
                outside.rmdir()


if __name__ == "__main__":
    unittest.main()
