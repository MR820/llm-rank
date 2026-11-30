#!/usr/bin/env python3
"""Shared ranking-column helpers, snapshot hashing, and a process lock."""

import fcntl
import hashlib
import json
import os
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
