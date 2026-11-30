#!/usr/bin/env python3
"""Shared ranking-column helpers, snapshot hashing, and a process lock."""

import fcntl
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

RANK_COL_NAMES = ("排名", "总榜名次")
MODEL_COL_NAMES = ("模型",)
# Primary score columns, in match priority order. Secondary columns such as
# speed, price, votes, or dates are intentionally omitted from snapshot hashes.
SCORE_COL_NAMES = (
    "Arena 分数",
    "智力指数",
    "ECI",
    "平均分",
    "综合",
    "综合分",
    "已公布基准均值",
)

DEFAULT_LOCK = Path("/var/lib/llm-rank/llm-rank.lock")


def col_index(columns, names):
    cols = list(columns or [])
    wanted = set(names)
    for i, name in enumerate(cols):
        if name in wanted:
            return i
    return None


def rank_index(columns):
    return col_index(columns, RANK_COL_NAMES)


def model_col_index(columns):
    return col_index(columns, MODEL_COL_NAMES)


def score_index(columns):
    return col_index(columns, SCORE_COL_NAMES)


def cell(row, index):
    if index is None or index < 0 or index >= len(row):
        return ""
    return row[index]


def primary_payload(columns, rows):
    """Rank, model name, and primary score only — used to decide snapshots."""
    cols = list(columns or [])
    ri = rank_index(cols)
    mi = model_col_index(cols)
    si = score_index(cols)
    if mi is None:
        # Unknown shape: be conservative and hash the whole table.
        return [cols, list(rows or [])]
    out = []
    for row in rows or []:
        out.append([
            cell(row, 0 if ri is None else ri),
            cell(row, mi),
            cell(row, si) if si is not None else "",
        ])
    return out


def primary_hash(columns, rows):
    blob = json.dumps(primary_payload(columns, rows), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def acquire_lock(path=None):
    """Non-blocking exclusive lock. Caller should keep the file object open."""
    lock_path = Path(os.environ.get("LLM_RANK_LOCK", path or DEFAULT_LOCK))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_path, "a+", encoding="utf-8")
    try:
        os.chmod(lock_path, 0o666)
    except OSError:
        pass
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        print("locked: another sync or blog run is in progress", flush=True)
        raise SystemExit(1)
    return fh


INDEXNOW_KEY = "8f3c1e0a7b2d4e6f9a1c3d5e7f902468"
INDEXNOW_ENDPOINT = "https://api.indexnow.org/indexnow"
SITE = "https://rank.seqandchem.com"


def model_slug(name):
    """URL slug for a single display name. Spaces become hyphens; punctuation is stripped."""
    text = re.sub(r"\s+", " ", str(name)).strip().lower().replace(" ", "-")
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff.+_-]", "", text)
    return text[:96] or "model"


def _normalize_model_name(name):
    text = str(name).strip()
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-").replace("_", "-")
    return re.sub(r"\s+", " ", text)


def model_merge_key(name):
    """Light alias key: unify dashes and glue letter-to-version spaces/hyphens.

    "Qwen 3.8 Max" and "Qwen3.8 Max" share a key. Qualifiers such as (High)
    remain distinct.
    """
    text = _normalize_model_name(name).lower()
    text = re.sub(r"([a-z\u4e00-\u9fff])[\s-]+(?=\d)", r"\1", text)
    text = text.replace(" ", "-")
    text = re.sub(r"-{2,}", "-", text)
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff.+_-]", "", text)
    return text.strip("-")[:96] or "model"


def model_family_key(name):
    """Looser key for 'related names' links. Strips parentheticals and a trailing High."""
    text = _normalize_model_name(name)
    text = re.sub(r"\s*\([^)]*\)\s*", " ", text)
    text = re.sub(r"\s+High\b", "", text, flags=re.IGNORECASE)
    return model_merge_key(text)


def parse_rank_value(value):
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return None
    if number != int(number):
        return number
    return int(number)


def rfc822(value):
    """Format an ISO timestamp or datetime as RFC 822, or return empty."""
    from datetime import datetime, timezone, timedelta
    from email.utils import format_datetime
    if isinstance(value, datetime):
        dt = value
    else:
        text = (value or "").strip()
        if not text:
            return ""
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=8)))
    return format_datetime(dt)


def lastmod_day(value):
    """W3C date (YYYY-MM-DD) for sitemap lastmod."""
    text = (value or "").strip()
    return text[:10] if len(text) >= 10 else ""


def submit_indexnow(urls, opener=None):
    """Notify IndexNow. Returns (ok, detail). Never raises. Does not log the key."""
    host = "rank.seqandchem.com"
    clean = []
    seen = set()
    for url in urls or []:
        text = str(url).strip()
        if not text:
            continue
        if text.startswith("/"):
            text = SITE + text
        if not text.startswith("https://" + host):
            continue
        if text in seen:
            continue
        seen.add(text)
        clean.append(text)
    if not clean:
        return False, "no-urls"
    payload = json.dumps({
        "host": host,
        "key": INDEXNOW_KEY,
        "keyLocation": f"{SITE}/{INDEXNOW_KEY}.txt",
        "urlList": clean,
    }).encode("utf-8")
    req = urllib.request.Request(
        INDEXNOW_ENDPOINT,
        data=payload,
        method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    fetch = opener or urllib.request.urlopen
    try:
        with fetch(req, timeout=15) as resp:
            status = getattr(resp, "status", 200)
            return 200 <= int(status) < 300, f"http-{status}:{len(clean)}"
    except urllib.error.HTTPError as exc:
        return False, f"http-{exc.code}"
    except Exception as exc:
        return False, type(exc).__name__
