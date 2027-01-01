#!/usr/bin/env python3
"""Deterministic citation metadata and retraction verifier (stdlib only)."""

from __future__ import annotations

import argparse
import hashlib
import html
import inspect
import json
import os
from pathlib import Path
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable, Optional

USER_AGENT = "antigravity-for-researchers/1.0"
CACHE_VERSION = 1
REQUEST_TIMEOUT = 20
CROSSREF_URL = "https://api.crossref.org/works/{doi}"
OPENALEX_URL = "https://api.openalex.org/works/doi:{doi}"
SEMANTIC_SCHOLAR_URL = "https://api.semanticscholar.org/graph/v1/paper/DOI:{doi}"
ARXIV_URL = "https://export.arxiv.org/api/query?id_list={arxiv}"
CROSSREF_SEARCH_URL = (
    "https://api.crossref.org/works?query.bibliographic={query}&rows=5"
)
OPENALEX_SEARCH_URL = "https://api.openalex.org/works?search={query}&per-page=5"
SEMANTIC_SCHOLAR_SEARCH_URL = (
    "https://api.semanticscholar.org/graph/v1/paper/search?query={query}&limit=5"
)

VERIFIED = "VERIFIED"
FIELD_MISMATCH = "FIELD_MISMATCH"
RETRACTED = "RETRACTED"
SINGLE_SOURCE = "SINGLE_SOURCE"
NOT_FOUND = "NOT_FOUND"
NETWORK_ERROR = "NETWORK_ERROR"
YEAR_OFF_BY_ONE = "YEAR_OFF_BY_ONE"

OK_STATUSES = frozenset({VERIFIED, YEAR_OFF_BY_ONE})
STRICT_FAIL_STATUSES = frozenset(
    {FIELD_MISMATCH, RETRACTED, NOT_FOUND, NETWORK_ERROR, SINGLE_SOURCE}
)
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b")
ARXIV_ID_RE = re.compile(
    r"^(?:arXiv:)?((?:\d{4}\.\d{4,5})|(?:[A-Za-z][A-Za-z0-9.-]*/\d{7}))(?:v\d+)?$",
    re.IGNORECASE,
)
ARXIV_URL_RE = re.compile(
    r"arxiv\.org/(?:abs|pdf)/([A-Za-z0-9./-]+?)(?:\.pdf)?(?:[?#].*)?$",
    re.IGNORECASE,
)


class NotFoundError(Exception):
    """Raised by a fetcher when a source explicitly has no record."""


class NetworkError(Exception):
    """Raised by a fetcher when a source cannot be reached or parsed."""


def default_fetch(url: str, headers: Optional[dict[str, str]] = None) -> str:
    """Fetch a URL with the generic project User-Agent."""
    req_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, application/atom+xml, */*",
    }
    if headers:
        req_headers.update(headers)
    request = urllib.request.Request(url, headers=req_headers)
    response = None
    try:
        response = urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT)
        data = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 410):
            raise NotFoundError(f"HTTP {exc.code} for {url}") from exc
        raise NetworkError(f"HTTP {exc.code} for {url}") from exc
    except NotFoundError:
        raise
    except Exception as exc:
        raise NetworkError(str(exc)) from exc
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


def resolve_cache_dir(cache_dir: Optional[str | Path] = None) -> Path:
    """Resolve the persistent cache directory from CLI, env, or home."""
    if cache_dir is not None and str(cache_dir).strip():
        return Path(os.path.expanduser(str(cache_dir)))
    plugin_data = os.environ.get("PLUGIN_DATA", "").strip()
    if plugin_data:
        return Path(os.path.expanduser(plugin_data)) / "ref-cache"
    return Path.home() / ".cache" / "afr-ref-cache"


def _cache_path(cache_dir: Path, url: str) -> Path:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
    return cache_dir / f"{digest}.json"


def _cache_read(cache_dir: Path, url: str) -> Optional[str]:
    path = _cache_path(cache_dir, url)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("url") != url:
        return None
    body = payload.get("body")
    return body if isinstance(body, str) else None


def _cache_write(cache_dir: Path, url: str, body: str) -> None:
    path = _cache_path(cache_dir, url)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "version": CACHE_VERSION,
            "url": url,
            "fetched_at": time.time(),
            "body": body,
        }
        tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
        tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        return


def _invoke_fetcher(
    fetcher: Callable[..., Any],
    url: str,
    headers: Optional[dict[str, str]],
) -> Any:
    """Call a one- or two-argument fetcher without masking real errors."""
    try:
        sig = inspect.signature(fetcher)
        params = list(sig.parameters.values())
        positional = [
            p
            for p in params
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        has_var_kw = any(p.kind == p.VAR_KEYWORD for p in params)
        has_headers = any(p.name == "headers" for p in params)
        if has_headers or len(positional) >= 2:
            return fetcher(url, headers)
        if has_var_kw:
            return fetcher(url, headers=headers)
    except (TypeError, ValueError):
        pass
    return fetcher(url)


def _is_not_found_exception(exc: Exception) -> bool:
    if isinstance(exc, NotFoundError):
        return True
    code = getattr(exc, "code", None)
    return code in (404, 410)


def _fetch_source(
    url: str,
    fetcher: Optional[Callable[..., Any]],
    cache_dir: Path,
    use_cache: bool,
    offline: bool,
    accept: str,
) -> dict[str, Any]:
    """Return the raw body for one URL using cache, offline, and fetcher rules."""
    if use_cache:
        cached = _cache_read(cache_dir, url)
        if cached is not None:
            return {"body": cached, "not_found": False, "error": None, "cached": True}
    if offline:
        return {
            "body": None,
            "not_found": False,
            "error": "offline cache miss",
            "cached": False,
        }
    active = fetcher or default_fetch
    headers = {"Accept": accept, "User-Agent": USER_AGENT}
    try:
        raw = _invoke_fetcher(active, url, headers)
    except Exception as exc:
        if _is_not_found_exception(exc):
            return {"body": None, "not_found": True, "error": None, "cached": False}
        return {
            "body": None,
            "not_found": False,
            "error": str(exc) or exc.__class__.__name__,
            "cached": False,
        }
    if raw is None:
        return {"body": None, "not_found": True, "error": None, "cached": False}
    if isinstance(raw, (dict, list)):
        body = json.dumps(raw, ensure_ascii=False)
    elif isinstance(raw, bytes):
        body = raw.decode("utf-8", errors="replace")
    else:
        body = str(raw)
    if not body.strip():
        return {"body": None, "not_found": True, "error": None, "cached": False}
    if use_cache:
        _cache_write(cache_dir, url, body)
    return {"body": body, "not_found": False, "error": None, "cached": False}


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_doi(raw: Any) -> str:
    """Strip resolver prefixes and normalize a DOI to bare lowercase form."""
    text = str(raw or "").strip()
    text = re.sub(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text)
    return text.strip().rstrip(".,").lower()


def normalize_arxiv_id(raw: Any) -> str:
    """Normalize an arXiv identifier, stripping common URL and arXiv prefixes."""
    text = str(raw or "").strip()
    match = ARXIV_URL_RE.search(text)
    if match:
        text = match.group(1)
    text = re.sub(r"(?i)^arxiv:\s*", "", text)
    text = re.sub(r"(?i)\.pdf$", "", text)
    match = ARXIV_ID_RE.match(text)
    if match:
        return match.group(1)
    return text.strip()


def normalize_title(raw: Any) -> str:
    """Normalize a title for deterministic equality comparisons."""
    text = _clean_text(raw)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    tokens = re.findall(r"[a-z0-9]+", text)
    return " ".join(tokens)


def normalize_author(raw: Any) -> str:
    """Normalize an author name to a comparable ``given surname`` form."""
    text = _clean_text(raw)
    text = text.split(" and ")[0]
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("{", " ").replace("}", " ")
    if "," in text:
        surname, given = text.split(",", 1)
        tokens = re.findall(r"[a-z0-9]+", given) + re.findall(r"[a-z0-9]+", surname)
    else:
        tokens = re.findall(r"[a-z0-9]+", text)
    return " ".join(tokens)


def authors_match(expected: Any, actual: Any) -> bool:
    """Compare first authors tolerantly across ``Last, First`` and full names."""
    exp = normalize_author(expected)
    act = normalize_author(actual)
    if not exp or not act:
        return False
    if exp == act:
        return True
    exp_tokens = exp.split()
    act_tokens = act.split()
    exp_surname = exp_tokens[-1]
    act_surname = act_tokens[-1]
    if exp_surname != act_surname:
        return False
    if len(exp_tokens) == 1 or len(act_tokens) == 1:
        return True
    exp_initial = exp_tokens[0][0]
    act_initial = act_tokens[0][0]
    return exp_initial == act_initial


def extract_year(raw: Any) -> str:
    """Extract the first four-digit year from a value."""
    if raw is None:
        return ""
    match = YEAR_RE.search(str(raw))
    if match:
        return match.group(1)
    if isinstance(raw, int):
        text = str(raw)
        return text if len(text) == 4 else ""
    return ""


def _first_title(value: Any) -> str:
    if isinstance(value, list):
        for item in value:
            if item:
                return _clean_text(item)
        return ""
    return _clean_text(value)


def _parse_json_body(body: Optional[str]) -> Any:
    if body is None:
        return None
    return json.loads(body)

def _record(found: bool, **kwargs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "found": found,
        "title": "",
        "year": "",
        "first_author": "",
        "retracted": False,
    }
    base.update(kwargs)
    return base


def parse_crossref(body: Optional[str]) -> dict[str, Any]:
    """Parse a Crossref ``/works/<doi>`` response into a normalized record."""
    data = _parse_json_body(body)
    if not isinstance(data, dict):
        return _record(False)
    message = data.get("message") if isinstance(data.get("message"), dict) else data
    if not isinstance(message, dict):
        return _record(False)
    title = _first_title(message.get("title"))
    year = ""
    for key in ("issued", "published-print", "published-online", "published", "created"):
        block = message.get(key)
        if isinstance(block, dict):
            parts = block.get("date-parts")
            if isinstance(parts, list) and parts and isinstance(parts[0], list):
                if parts[0]:
                    year = extract_year(parts[0][0])
        if year:
            break
    first_author = ""
    authors = message.get("author")
    if isinstance(authors, list) and authors:
        first = authors[0]
        if isinstance(first, dict):
            given = _clean_text(first.get("given"))
            family = _clean_text(first.get("family"))
            first_author = f"{given} {family}".strip() or _clean_text(first.get("name"))
    retracted = False
    relation = message.get("relation")
    if isinstance(relation, dict):
        is_retracted_by = relation.get("is-retracted-by")
        if isinstance(is_retracted_by, (list, dict, str)) and is_retracted_by:
            retracted = True
    for key in ("update-to", "updated-by"):
        updates = message.get(key)
        if isinstance(updates, dict):
            updates = [updates]
        if isinstance(updates, list):
            for item in updates:
                if isinstance(item, dict):
                    if str(item.get("type", "")).strip().lower() == "retraction":
                        retracted = True
    doi_value = _clean_text(message.get("DOI"))
    return _record(
        bool(title or year or first_author or doi_value or retracted),
        title=title,
        year=year,
        first_author=first_author,
        retracted=retracted,
        doi=doi_value,
    )


def parse_openalex(body: Optional[str]) -> dict[str, Any]:
    """Parse an OpenAlex work response into a normalized record."""
    data = _parse_json_body(body)
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return _record(False)
    title = _clean_text(data.get("title") or data.get("display_name"))
    year = extract_year(data.get("publication_year") or data.get("publication_date"))
    first_author = ""
    authorships = data.get("authorships")
    if isinstance(authorships, list) and authorships:
        first = authorships[0]
        if isinstance(first, dict):
            author = first.get("author")
            if isinstance(author, dict):
                first_author = _clean_text(author.get("display_name"))
            if not first_author:
                first_author = _clean_text(first.get("raw_author_name"))
    if not first_author:
        authors = data.get("authors")
        if isinstance(authors, list) and authors:
            first = authors[0]
            if isinstance(first, dict):
                first_author = _clean_text(
                    first.get("display_name") or first.get("name")
                )
            elif isinstance(first, str):
                first_author = _clean_text(first)
    retracted = bool(data.get("is_retracted"))
    doi_value = _clean_text(data.get("doi"))
    return _record(
        bool(title or year or first_author or doi_value or retracted),
        title=title,
        year=year,
        first_author=first_author,
        retracted=retracted,
        doi=doi_value,
    )


def parse_semantic_scholar(body: Optional[str]) -> dict[str, Any]:
    """Parse a Semantic Scholar paper response into a normalized record."""
    data = _parse_json_body(body)
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return _record(False)
    title = _clean_text(data.get("title"))
    year = extract_year(data.get("year") or data.get("publicationDate"))
    first_author = ""
    authors = data.get("authors")
    if isinstance(authors, list) and authors:
        first = authors[0]
        if isinstance(first, dict):
            first_author = _clean_text(first.get("name"))
        elif isinstance(first, str):
            first_author = _clean_text(first)
    retracted = bool(data.get("isRetracted") or data.get("is_retracted"))
    if not (title or year or first_author or retracted):
        return _record(False)
    return _record(
        True,
        title=title,
        year=year,
        first_author=first_author,
        retracted=retracted,
    )


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def parse_arxiv_atom(body: Optional[str]) -> dict[str, Any]:
    """Parse an arXiv Atom feed response into a normalized record."""
    if not body or not body.strip():
        return _record(False)
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return _record(False)
    entries = [node for node in root.iter() if _local_name(node.tag) == "entry"]
    if not entries:
        return _record(False)
    entry = entries[0]
    values: dict[str, Any] = {"title": "", "published": "", "updated": ""}
    first_author = ""
    for child in entry:
        name = _local_name(child.tag)
        if name == "title":
            values["title"] = _clean_text("".join(child.itertext()))
        elif name in ("published", "updated"):
            values[name] = _clean_text("".join(child.itertext()))
        elif name == "author" and not first_author:
            for sub in child:
                if _local_name(sub.tag) == "name":
                    first_author = _clean_text("".join(sub.itertext()))
    title = str(values["title"])
    if title.strip().lower() == "error":
        return _record(False)
    year = extract_year(values["published"]) or extract_year(values["updated"])
    if not (title or year or first_author):
        return _record(False)
    return _record(
        True,
        title=title,
        year=year,
        first_author=first_author,
        retracted=False,
    )


def _parse_arxiv_search(body: Optional[str]) -> list[dict[str, Any]]:
    """Return all entries from an arXiv Atom feed (for title searches)."""
    if not body or not body.strip():
        return []
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        return []
    records: list[dict[str, Any]] = []
    for node in root.iter():
        if _local_name(node.tag) != "entry":
            continue
        title = ""
        published = ""
        first_author = ""
        for child in node:
            name = _local_name(child.tag)
            if name == "title":
                title = _clean_text("".join(child.itertext()))
            elif name in ("published", "updated") and not published:
                published = _clean_text("".join(child.itertext()))
            elif name == "author" and not first_author:
                for sub in child:
                    if _local_name(sub.tag) == "name":
                        first_author = _clean_text("".join(sub.itertext()))
        if title and title.strip().lower() != "error":
            records.append(
                _record(
                    True,
                    title=title,
                    year=extract_year(published),
                    first_author=first_author,
                )
            )
    return records


def _normalize_expected(
    expected: Optional[dict[str, Any]],
    title: Optional[str] = None,
    year: Optional[str | int] = None,
    author: Optional[str] = None,
) -> dict[str, str]:
    source = expected if isinstance(expected, dict) else {}
    raw_title = title if title is not None else source.get("title")
    raw_year = year if year is not None else source.get("year")
    raw_author = author if author is not None else source.get("author")
    if raw_author is None:
        raw_author = source.get("first_author")
    if raw_year is None:
        raw_year = source.get("date")
    return {
        "title": _clean_text(raw_title) if raw_title is not None else "",
        "year": extract_year(raw_year),
        "author": _clean_text(raw_author) if raw_author is not None else "",
    }


def _compare_record(
    record: dict[str, Any],
    expected: dict[str, str],
) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    mismatches: list[dict[str, str]] = []
    hard = False
    off = False
    any_expected = False
    exp_title = expected.get("title", "")
    if exp_title:
        any_expected = True
        actual = record.get("title", "")
        matched = bool(actual) and normalize_title(actual) == normalize_title(exp_title)
        fields["title"] = matched
        if not matched:
            hard = True
            mismatches.append(
                {"field": "title", "expected": exp_title, "actual": actual}
            )
    exp_author = expected.get("author", "")
    if exp_author:
        any_expected = True
        actual = record.get("first_author", "")
        matched = authors_match(exp_author, actual)
        fields["author"] = matched
        fields["first_author"] = matched
        if not matched:
            hard = True
            mismatches.append(
                {"field": "author", "expected": exp_author, "actual": actual}
            )
    exp_year = expected.get("year", "")
    if exp_year:
        any_expected = True
        actual_year = extract_year(record.get("year"))
        matched = actual_year == exp_year
        fields["year"] = matched
        if not matched:
            if actual_year and abs(int(actual_year) - int(exp_year)) == 1:
                off = True
            else:
                hard = True
                mismatches.append(
                    {"field": "year", "expected": exp_year, "actual": actual_year}
                )
    if not any_expected:
        return {
            "exact": True,
            "off_by_one": False,
            "hard_mismatch": False,
            "fields": fields,
            "mismatches": [],
        }
    return {
        "exact": not hard and not off,
        "off_by_one": not hard and off,
        "hard_mismatch": hard,
        "fields": fields,
        "mismatches": mismatches,
    }


def _registry_calls(
    doi: str,
) -> list[tuple[str, str, str, Callable[[Optional[str]], dict[str, Any]]]]:
    safe_doi = urllib.parse.quote(doi, safe="/:()._-")
    return [
        (
            "crossref",
            CROSSREF_URL.format(doi=safe_doi),
            "application/json",
            parse_crossref,
        ),
        (
            "openalex",
            OPENALEX_URL.format(doi=safe_doi),
            "application/json",
            parse_openalex,
        ),
        (
            "semantic_scholar",
            SEMANTIC_SCHOLAR_URL.format(doi=safe_doi),
            "application/json",
            parse_semantic_scholar,
        ),
    ]


def _collect_sources(
    calls: list[tuple[str, str, str, Callable[[Optional[str]], dict[str, Any]]]],
    fetcher: Optional[Callable[..., Any]],
    cache_dir: Path,
    use_cache: bool,
    offline: bool,
) -> dict[str, dict[str, Any]]:
    sources: dict[str, dict[str, Any]] = {}
    for name, url, accept, parser in calls:
        fetched = _fetch_source(url, fetcher, cache_dir, use_cache, offline, accept)
        record: dict[str, Any] = {
            "found": False,
            "error": fetched["error"],
            "cached": fetched["cached"],
            "retracted": False,
            "title": "",
            "year": "",
            "first_author": "",
        }
        if fetched["error"] is None and not fetched["not_found"]:
            try:
                parsed = parser(fetched["body"])
            except (ValueError, TypeError, ET.ParseError) as exc:
                record["error"] = f"invalid response: {exc}"
            else:
                if parsed.get("found"):
                    record.update(parsed)
                    record["found"] = True
                elif isinstance(parsed.get("error"), str):
                    record["error"] = parsed["error"]
        sources[name] = record
    return sources


def _decide_status(
    expected: dict[str, str],
    sources: dict[str, dict[str, Any]],
    *,
    single_authoritative: bool = False,
) -> dict[str, Any]:
    found_names: list[str] = []
    exact_names: list[str] = []
    off_names: list[str] = []
    hard_names: list[str] = []
    error_names: list[str] = []
    not_found_names: list[str] = []
    retracted_names: list[str] = []
    mismatches: list[dict[str, str]] = []
    has_expected = any(expected.get(f) for f in ("title", "year", "author"))

    for name, record in sources.items():
        if record.get("error"):
            error_names.append(name)
        if not record.get("found"):
            if not record.get("error"):
                not_found_names.append(name)
            continue
        found_names.append(name)
        comparison = _compare_record(record, expected)
        record["matches"] = comparison["fields"]
        record["match"] = comparison["exact"]
        record["off_by_one"] = comparison["off_by_one"]
        record["mismatches"] = comparison["mismatches"]
        if record.get("retracted"):
            retracted_names.append(name)
        if comparison["hard_mismatch"]:
            hard_names.append(name)
        elif comparison["off_by_one"]:
            off_names.append(name)
        elif comparison["exact"]:
            exact_names.append(name)
        for mismatch in comparison["mismatches"]:
            item = dict(mismatch)
            item["source"] = name
            mismatches.append(item)

    if retracted_names:
        status = RETRACTED
    elif single_authoritative:
        if not found_names:
            status = NETWORK_ERROR if error_names else NOT_FOUND
        elif not has_expected or exact_names:
            status = VERIFIED
        elif off_names and not hard_names:
            status = YEAR_OFF_BY_ONE
        else:
            status = FIELD_MISMATCH
    elif not found_names:
        if error_names and len(not_found_names) < 2:
            status = NETWORK_ERROR
        else:
            status = NOT_FOUND
    elif not has_expected:
        if len(found_names) >= 2:
            status = VERIFIED
        elif len(found_names) == 1:
            status = SINGLE_SOURCE
        else:
            status = NOT_FOUND
    elif len(exact_names) >= 2:
        status = VERIFIED
    elif len(exact_names) == 1 and not hard_names and not off_names:
        status = SINGLE_SOURCE
    elif off_names and not hard_names and len(exact_names) + len(off_names) >= 2:
        status = YEAR_OFF_BY_ONE
    elif not hard_names and (exact_names or off_names):
        status = SINGLE_SOURCE
    else:
        status = FIELD_MISMATCH

    warnings: list[str] = []
    if off_names:
        warnings.append(YEAR_OFF_BY_ONE)
    if status == RETRACTED:
        detail = f"retracted DOI detected via {', '.join(retracted_names)}"
    elif status == VERIFIED:
        detail = f"verified by {len(exact_names) or len(found_names)} registry source(s)"
    elif status == YEAR_OFF_BY_ONE:
        detail = "metadata matches except publication year is off by one"
    elif status == SINGLE_SOURCE:
        detail = "only one registry matched, consensus not reached"
    elif status == FIELD_MISMATCH:
        detail = "real identifier found but expected metadata fields do not match"
    elif status == NETWORK_ERROR:
        detail = "registry lookup failed or offline cache miss"
    else:
        detail = "identifier not found in checked registries"

    return {
        "status": status,
        "ok": status in OK_STATUSES,
        "strict_ok": status in OK_STATUSES,
        "warning": status == YEAR_OFF_BY_ONE,
        "warnings": warnings,
        "sources": sources,
        "found_count": len(found_names),
        "match_count": len(exact_names),
        "matched_sources": exact_names,
        "off_by_one_sources": off_names,
        "mismatched_sources": hard_names,
        "retracted": bool(retracted_names),
        "retraction_sources": retracted_names,
        "mismatches": mismatches,
        "cached_sources": [n for n, r in sources.items() if r.get("cached")],
        "detail": detail,
    }


def verify_doi(
    doi: str,
    expected: Optional[dict[str, Any]] = None,
    *,
    title: Optional[str] = None,
    year: Optional[str | int] = None,
    author: Optional[str] = None,
    fetcher: Optional[Callable[..., Any]] = None,
    cache_dir: Optional[str | Path] = None,
    use_cache: bool = True,
    offline: bool = False,
) -> dict[str, Any]:
    """Verify a DOI against Crossref, OpenAlex, and Semantic Scholar."""
    canonical = normalize_doi(doi)
    expected_fields = _normalize_expected(expected, title, year, author)
    cache_root = resolve_cache_dir(cache_dir)
    if not canonical or not DOI_RE.match(canonical):
        result = {
            "kind": "doi",
            "doi": canonical or None,
            "arxiv": None,
            "expected": expected_fields,
            "status": NOT_FOUND,
            "ok": False,
            "strict_ok": False,
            "warning": False,
            "warnings": [],
            "sources": {},
            "found_count": 0,
            "match_count": 0,
            "matched_sources": [],
            "off_by_one_sources": [],
            "mismatched_sources": [],
            "retracted": False,
            "retraction_sources": [],
            "mismatches": [],
            "cached_sources": [],
            "detail": f"invalid DOI format: {doi!r}",
        }
        return result
    sources = _collect_sources(
        _registry_calls(canonical), fetcher, cache_root, use_cache, offline
    )
    result = _decide_status(expected_fields, sources)
    result.update({"kind": "doi", "doi": canonical, "arxiv": None, "expected": expected_fields})
    return result


def verify_arxiv(
    arxiv_id: str,
    expected: Optional[dict[str, Any]] = None,
    *,
    title: Optional[str] = None,
    year: Optional[str | int] = None,
    author: Optional[str] = None,
    fetcher: Optional[Callable[..., Any]] = None,
    cache_dir: Optional[str | Path] = None,
    use_cache: bool = True,
    offline: bool = False,
) -> dict[str, Any]:
    """Verify an arXiv-only reference against the arXiv Atom API."""
    canonical = normalize_arxiv_id(arxiv_id)
    expected_fields = _normalize_expected(expected, title, year, author)
    cache_root = resolve_cache_dir(cache_dir)
    safe_id = urllib.parse.quote(canonical, safe="/.-")
    calls = [
        (
            "arxiv",
            ARXIV_URL.format(arxiv=safe_id),
            "application/atom+xml",
            parse_arxiv_atom,
        )
    ]
    sources = _collect_sources(calls, fetcher, cache_root, use_cache, offline)
    result = _decide_status(expected_fields, sources, single_authoritative=True)
    result.update(
        {"kind": "arxiv", "doi": None, "arxiv": canonical, "expected": expected_fields}
    )
    return result


def _parse_search_records(
    name: str,
    body: Optional[str],
) -> list[dict[str, Any]]:
    if body is None:
        return []
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return []
    items: list[Any] = []
    if isinstance(data, list):
        items = data
    elif name == "crossref":
        if isinstance(data, dict):
            message = data.get("message")
            if isinstance(message, dict) and isinstance(message.get("items"), list):
                items = message["items"]
            elif isinstance(message, dict) and message:
                items = [message]
            elif "title" in data or "DOI" in data:
                items = [data]
    elif name == "openalex":
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            items = data["results"]
        elif isinstance(data, dict) and (
            "title" in data or "display_name" in data or "is_retracted" in data
        ):
            items = [data]
    elif name == "semantic_scholar":
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            items = data["data"]
        elif isinstance(data, dict) and ("title" in data or "isRetracted" in data):
            items = [data]
    records: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        wrapped = json.dumps(item, ensure_ascii=False)
        if name == "crossref":
            record = parse_crossref(json.dumps({"message": item}, ensure_ascii=False))
        elif name == "openalex":
            record = parse_openalex(wrapped)
        else:
            record = parse_semantic_scholar(wrapped)
        if record.get("found"):
            records.append(record)
    return records


def verify_title(
    title: str,
    year: Optional[str | int] = None,
    author: Optional[str] = None,
    *,
    fetcher: Optional[Callable[..., Any]] = None,
    cache_dir: Optional[str | Path] = None,
    use_cache: bool = True,
    offline: bool = False,
) -> dict[str, Any]:
    """Search Crossref, OpenAlex, and Semantic Scholar by title and compare."""
    expected_fields = _normalize_expected(None, title, year, author)
    cache_root = resolve_cache_dir(cache_dir)
    query = urllib.parse.quote_plus(title)
    specs = [
        ("crossref", CROSSREF_SEARCH_URL.format(query=query), parse_crossref),
        ("openalex", OPENALEX_SEARCH_URL.format(query=query), parse_openalex),
        (
            "semantic_scholar",
            SEMANTIC_SCHOLAR_SEARCH_URL.format(query=query),
            parse_semantic_scholar,
        ),
    ]
    sources: dict[str, dict[str, Any]] = {}
    for name, url, _ in specs:
        fetched = _fetch_source(
            url, fetcher, cache_root, use_cache, offline, "application/json"
        )
        record: dict[str, Any] = {
            "found": False,
            "error": fetched["error"],
            "cached": fetched["cached"],
            "retracted": False,
            "title": "",
            "year": "",
            "first_author": "",
        }
        if fetched["error"] is None and not fetched["not_found"]:
            candidates = _parse_search_records(name, fetched["body"])
            chosen: Optional[dict[str, Any]] = None
            off_candidate: Optional[dict[str, Any]] = None
            for candidate in candidates:
                comparison = _compare_record(candidate, expected_fields)
                if comparison["exact"]:
                    chosen = candidate
                    break
                if comparison["off_by_one"] and off_candidate is None:
                    off_candidate = candidate
                if chosen is None:
                    chosen = candidate
            if off_candidate is not None and not _compare_record(chosen, expected_fields)["exact"]:
                chosen = off_candidate
            if chosen is not None:
                record.update(chosen)
                record["found"] = True
        sources[name] = record
    result = _decide_status(expected_fields, sources)
    result.update({"kind": "title", "doi": None, "arxiv": None, "expected": expected_fields})
    return result


def _load_bib_parser() -> Callable[..., list[dict[str, Any]]]:
    import importlib.util

    path = Path(__file__).resolve().parent / "check_bib.py"
    spec = importlib.util.spec_from_file_location("_afr_check_bib_for_refs", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load check_bib.py from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    parser = getattr(module, "parse_bib_file", None)
    if not callable(parser):
        raise RuntimeError("check_bib.py does not expose parse_bib_file")
    return parser


def _arxiv_from_fields(fields: dict[str, str]) -> str:
    archive = (
        fields.get("archiveprefix")
        or fields.get("eprinttype")
        or fields.get("archive")
        or ""
    ).strip().lower()
    for key in ("eprint", "arxiv", "arxivid"):
        raw = fields.get(key, "").strip()
        if not raw:
            continue
        if key == "eprint":
            if archive and "arxiv" not in archive:
                continue
            candidate = normalize_arxiv_id(raw)
            if ARXIV_ID_RE.match(candidate) or raw.lower().startswith("arxiv:"):
                return candidate
        else:
            candidate = normalize_arxiv_id(raw)
            if candidate:
                return candidate
    url = fields.get("url", "")
    match = ARXIV_URL_RE.search(url)
    if match:
        return normalize_arxiv_id(match.group(1))
    return ""


def _missing_result(kind: str, detail: str) -> dict[str, Any]:
    return {
        "kind": kind,
        "doi": None,
        "arxiv": None,
        "expected": {"title": "", "year": "", "author": ""},
        "status": NOT_FOUND,
        "ok": False,
        "strict_ok": False,
        "warning": False,
        "warnings": [],
        "sources": {},
        "found_count": 0,
        "match_count": 0,
        "matched_sources": [],
        "off_by_one_sources": [],
        "mismatched_sources": [],
        "retracted": False,
        "retraction_sources": [],
        "mismatches": [],
        "cached_sources": [],
        "detail": detail,
    }


def verify_bib(
    bib_path: str | Path,
    root: Optional[str | Path] = None,
    *,
    fetcher: Optional[Callable[..., Any]] = None,
    cache_dir: Optional[str | Path] = None,
    use_cache: bool = True,
    offline: bool = False,
) -> dict[str, Any]:
    """Verify every BibTeX entry in ``bib_path`` using its DOI, arXiv, or title."""
    bib_abs = Path(bib_path).expanduser().resolve()
    root_path = Path(root).expanduser().resolve() if root else bib_abs.parent
    parse_bib_file = _load_bib_parser()
    entries = parse_bib_file(bib_abs, root_path)
    results: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for entry in entries:
        fields = entry.get("fields") or {}
        expected = {
            "title": fields.get("title", ""),
            "year": fields.get("year") or fields.get("date") or "",
            "author": fields.get("author") or fields.get("editor") or "",
        }
        doi = normalize_doi(fields.get("doi", "")) if fields.get("doi") else ""
        arxiv_id = _arxiv_from_fields(fields)
        if doi:
            verification = verify_doi(
                doi,
                expected,
                fetcher=fetcher,
                cache_dir=cache_dir,
                use_cache=use_cache,
                offline=offline,
            )
        elif arxiv_id:
            verification = verify_arxiv(
                arxiv_id,
                expected,
                fetcher=fetcher,
                cache_dir=cache_dir,
                use_cache=use_cache,
                offline=offline,
            )
        elif fields.get("title"):
            verification = verify_title(
                fields.get("title", ""),
                expected["year"],
                expected["author"],
                fetcher=fetcher,
                cache_dir=cache_dir,
                use_cache=use_cache,
                offline=offline,
            )
        else:
            verification = _missing_result(
                "none", "entry has no DOI, arXiv ID, or title to verify"
            )
        item = dict(verification)
        item.update(
            {
                "key": entry.get("key", ""),
                "entry_type": entry.get("type", ""),
                "bib": entry.get("bib", ""),
                "line": entry.get("line", 0),
                "bib_entry": {
                    "type": entry.get("type", ""),
                    "bib": entry.get("bib", ""),
                    "line": entry.get("line", 0),
                    "fields": fields,
                },
            }
        )
        results.append(item)
        status = item.get("status", NOT_FOUND)
        counts[status] = counts.get(status, 0) + 1
    ok = all(bool(item.get("ok")) for item in results)
    strict_ok = all(bool(item.get("strict_ok")) for item in results)
    try:
        bib_label = bib_abs.relative_to(root_path).as_posix()
    except ValueError:
        bib_label = bib_abs.name
    return {
        "mode": "bib",
        "ok": ok,
        "strict_ok": strict_ok,
        "bib_file": bib_label,
        "root": str(root_path),
        "counts": counts,
        "results": results,
        "entries": results,
    }


def verify_reference(
    reference: Optional[dict[str, Any]] = None,
    *,
    doi: Optional[str] = None,
    arxiv: Optional[str] = None,
    title: Optional[str] = None,
    year: Optional[str | int] = None,
    author: Optional[str] = None,
    fetcher: Optional[Callable[..., Any]] = None,
    cache_dir: Optional[str | Path] = None,
    use_cache: bool = True,
    offline: bool = False,
) -> dict[str, Any]:
    """Dispatch verification by DOI, then arXiv ID, then title."""
    source: dict[str, Any] = {}
    if isinstance(reference, dict):
        source.update(reference)
        expected_block = reference.get("expected")
        if isinstance(expected_block, dict):
            source.update(expected_block)
    if doi is None:
        doi = source.get("doi")
    if arxiv is None:
        arxiv = source.get("arxiv") or source.get("arxiv_id") or source.get("eprint")
    if title is None:
        title = source.get("title")
    if year is None:
        year = source.get("year", source.get("date"))
    if author is None:
        author = source.get("author", source.get("first_author"))
    if doi:
        return verify_doi(
            str(doi),
            title=title,
            year=year,
            author=author,
            fetcher=fetcher,
            cache_dir=cache_dir,
            use_cache=use_cache,
            offline=offline,
        )
    if arxiv:
        return verify_arxiv(
            str(arxiv),
            title=title,
            year=year,
            author=author,
            fetcher=fetcher,
            cache_dir=cache_dir,
            use_cache=use_cache,
            offline=offline,
        )
    if title:
        return verify_title(
            str(title),
            year=year,
            author=author,
            fetcher=fetcher,
            cache_dir=cache_dir,
            use_cache=use_cache,
            offline=offline,
        )
    return _missing_result("none", "no DOI, arXiv ID, or title supplied")


def _print_human(result: dict[str, Any]) -> None:
    print(f"STATUS: {result.get('status', 'UNKNOWN')}")
    if result.get("doi"):
        print(f"DOI: {result['doi']}")
    if result.get("arxiv"):
        print(f"ARXIV: {result['arxiv']}")
    print(f"DETAIL: {result.get('detail', '')}")
    for name, source in (result.get("sources") or {}).items():
        found = source.get("found")
        error = source.get("error")
        cached = " (cached)" if source.get("cached") else ""
        state = "found" if found else ("error: " + str(error) if error else "not found")
        print(f"  {name}: {state}{cached}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministically verify citation metadata and retractions."
    )
    parser.add_argument("--doi", help="DOI to verify")
    parser.add_argument("--arxiv", help="arXiv ID to verify (arXiv-only references)")
    parser.add_argument("--title", help="Expected title, or title search when used alone")
    parser.add_argument("--year", help="Expected publication year")
    parser.add_argument("--author", help="Expected first author")
    parser.add_argument(
        "--bib", action="append", default=[], help="BibTeX file to verify"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit 1 on mismatch, retraction, not found, or unverified result",
    )
    parser.add_argument("--cache-dir", help="Override persistent cache directory")
    parser.add_argument("--no-cache", action="store_true", help="Bypass the cache")
    parser.add_argument(
        "--offline", action="store_true", help="Use cache only, never touch network"
    )
    ns = parser.parse_args(argv)

    common = {
        "cache_dir": ns.cache_dir,
        "use_cache": not ns.no_cache,
        "offline": ns.offline,
    }

    if ns.bib and (ns.doi or ns.arxiv):
        parser.error("cannot combine --bib with --doi or --arxiv")
    if ns.bib:
        reports: list[dict[str, Any]] = []
        for raw_bib in ns.bib:
            reports.append(verify_bib(raw_bib, **common))
        if len(reports) == 1:
            output: dict[str, Any] = reports[0]
            output.pop("root", None)
        else:
            merged_results: list[dict[str, Any]] = []
            merged_counts: dict[str, int] = {}
            for report in reports:
                merged_results.extend(report.get("results") or [])
                for key, value in (report.get("counts") or {}).items():
                    merged_counts[key] = merged_counts.get(key, 0) + int(value)
            output = {
                "mode": "bib",
                "ok": all(bool(r.get("ok")) for r in reports),
                "strict_ok": all(bool(r.get("strict_ok")) for r in reports),
                "bib_files": [r.get("bib_file") for r in reports],
                "counts": merged_counts,
                "results": merged_results,
                "entries": merged_results,
            }
        if ns.json:
            print(json.dumps(output, indent=2))
        else:
            print(f"=== verify_refs: {len(output.get('results') or [])} entr(y/ies) ===")
            for item in output.get("results") or []:
                print(f"{item.get('key', ''):<24} {item.get('status', '')}")
                print(f"  {item.get('detail', '')}")
            print(f"RESULT: {json.dumps(output.get('counts') or {}, sort_keys=True)}")
        if ns.strict and not output.get("strict_ok"):
            return 1
        return 0

    if ns.doi:
        single = verify_doi(
            ns.doi,
            title=ns.title,
            year=ns.year,
            author=ns.author,
            **common,
        )
    elif ns.arxiv:
        single = verify_arxiv(
            ns.arxiv,
            title=ns.title,
            year=ns.year,
            author=ns.author,
            **common,
        )
    elif ns.title:
        single = verify_title(
            ns.title,
            ns.year,
            ns.author,
            **common,
        )
    else:
        parser.error("provide --bib, --doi, --arxiv, or --title")

    if ns.json:
        print(json.dumps(single, indent=2))
    else:
        _print_human(single)
    if ns.strict and not single.get("strict_ok"):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
