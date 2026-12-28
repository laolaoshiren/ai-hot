#!/usr/bin/env python3
"""Shared stdlib-only utilities for AI-Hot data & build scripts."""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

ROOT: Path = Path(__file__).resolve().parents[1]
DATA_DIR: Path = ROOT / "data"
SITE_DIR: Path = ROOT / "site"
SITE_DATA_DIR: Path = SITE_DIR / "data"
SITE_CONTENT_DIR: Path = SITE_DIR / "content"
SITE_STATIC_DIR: Path = SITE_DIR / "static"

# Fixed UTC+8 avoids ZoneInfo("Asia/Shanghai") failures on Windows without tzdata;
# China does not observe daylight saving time.
SH_TZ: timezone = timezone(timedelta(hours=8))

DEFAULT_USER_AGENT: str = "AI-Hot-Bot/4.0 (https://aihot.bt199.com)"

_UNSET: object = object()
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE = re.compile(r"\s+")


def sh_now() -> datetime:
    """Return current datetime in Asia/Shanghai (UTC+8)."""
    return datetime.now(SH_TZ)


def sh_now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Return formatted current timestamp in Asia/Shanghai (UTC+8)."""
    return sh_now().strftime(fmt)


def sh_now_iso() -> str:
    """Return ISO-8601 current timestamp in Asia/Shanghai (UTC+8)."""
    return sh_now().isoformat(timespec="seconds")


def configure_utf8_stdout() -> None:
    """Ensure stdout/stderr use UTF-8 with replacement on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def load_json(path: Path | str, default: Any = _UNSET) -> Any:
    """Read a UTF-8 JSON file, returning ``default`` if missing and provided."""
    file_path = Path(path)
    if not file_path.exists():
        if default is not _UNSET:
            return default
        raise FileNotFoundError(file_path)
    return json.loads(file_path.read_text(encoding="utf-8"))


def save_json(path: Path | str, data: Any, *, indent: int = 2) -> Path:
    """Write ``data`` as formatted UTF-8 JSON, creating parent directories."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=indent) + "\n"
    file_path.write_text(payload, encoding="utf-8")
    return file_path


def zh_ratio(text: Any) -> float:
    """Compute proportion of CJK ideographs among alphabetic characters."""
    value = str(text or "").strip()
    letters = sum(ch.isalpha() or ("\u4e00" <= ch <= "\u9fff") for ch in value)
    zh = sum("\u4e00" <= ch <= "\u9fff" for ch in value)
    return zh / max(letters, 1)


def clean_line(text: Any) -> str:
    """Collapse control characters and whitespace runs into a single line."""
    value = "" if text is None else str(text)
    value = _CONTROL_RE.sub(" ", value)
    return _WHITESPACE_RE.sub(" ", value).strip()


def build_url(url: str, params: Mapping[str, Any] | None = None) -> str:
    """Append query parameters to ``url`` without duplicating ``?``."""
    if not params:
        return url
    parsed = urllib.parse.urlsplit(url)
    existing = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    merged = existing + [(str(k), str(v)) for k, v in params.items() if v is not None]
    query = urllib.parse.urlencode(merged)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))


def fetch_text(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 20.0,
    encoding: str | None = None,
) -> str:
    """Perform a GET request using stdlib ``urllib`` and decode the response."""
    full_url = build_url(url, params)
    req_headers: dict[str, str] = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(full_url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = encoding or resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def fetch_json(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 20.0,
) -> Any:
    """Perform a GET request using stdlib ``urllib`` and parse JSON."""
    req_headers: dict[str, str] = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    text = fetch_text(url, params=params, headers=req_headers, timeout=timeout)
    return json.loads(text)
