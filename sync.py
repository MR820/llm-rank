#!/usr/bin/env python3
"""Pull public leaderboard pages and write boards.json. No invented scores."""

import csv
import io
import json
import re
import socket
import ssl
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

from common import (
    SITE,
    acquire_lock,
    cell,
    indexable_board_path,
    model_col_index,
    model_slug,
    primary_hash,
    submit_indexnow,
)

# Model pages added to one IndexNow submit. Section and board URLs are not counted.
INDEXNOW_MODEL_LIMIT = 150

DATA = Path(__import__("os").environ.get("LLM_RANK_DATA", "/var/lib/llm-rank/boards.json"))
HIST = DATA.parent / "history"
SH = timezone(timedelta(hours=8))
UA = "llm-rank-sync/1.0 (+https://rank.seqandchem.com)"
CTX = ssl.create_default_context()


def now():
    return datetime.now(SH).isoformat(timespec="seconds")


# Whole-run deadline so a slow Monday noon sync cannot overrun the 12:30 column.
SYNC_BUDGET_SEC = 18 * 60
GET_ATTEMPTS = 3  # first try + 2 retries
_sync_deadline = None


def start_sync_deadline(budget=SYNC_BUDGET_SEC):
    global _sync_deadline
    _sync_deadline = time.monotonic() + budget


def time_left():
    if _sync_deadline is None:
        return SYNC_BUDGET_SEC
    return max(0, _sync_deadline - time.monotonic())


def _retryable_http(exc):
    return isinstance(exc, urllib.error.HTTPError) and exc.code in (429, 500, 502, 503, 504)


def _retryable_net(exc):
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib.error.HTTPError):
        return False
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout, socket.gaierror, ConnectionResetError)):
            return True
        text = str(reason).lower()
        return any(tok in text for tok in ("timed out", "timeout", "temporarily unavailable", "connection reset", "broken pipe"))
    return isinstance(exc, (ConnectionResetError, BrokenPipeError, OSError)) and "timed out" in str(exc).lower()


def get(url, data=None, headers=None, timeout=40, attempts=None):
    h = {"User-Agent": UA, "Accept": "application/json,text/html,text/csv,*/*"}
    if headers:
        h.update(headers)
    body = None
    if data is not None:
        if isinstance(data, (dict, list)):
            body = json.dumps(data).encode()
            h.setdefault("Content-Type", "application/json")
        else:
            body = data
    last_exc = None
    tries = GET_ATTEMPTS if attempts is None else max(1, int(attempts))
    for attempt in range(tries):
        remain = time_left()
        if remain < 1:
            break
        this_timeout = min(timeout, remain)
        req = urllib.request.Request(url, data=body, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=this_timeout, context=CTX) as resp:
                raw = resp.read()
                if raw[:2] == b"\x1f\x8b":
                    import gzip
                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", "replace")
        except Exception as exc:
            last_exc = exc
            retry = _retryable_http(exc) or _retryable_net(exc)
            if not retry or attempt >= tries - 1:
                raise
            sleep = 2 ** attempt
            if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
                raw_wait = (exc.headers or {}).get("Retry-After")
                try:
                    sleep = min(max(int(raw_wait), 1), 15)
                except (TypeError, ValueError):
                    pass
            sleep = min(sleep, time_left() - 1)
            if sleep <= 0:
                raise
            label = getattr(exc, "code", None) or exc
            print(f"  retry {attempt + 1}/{tries - 1} after {label}, sleep {sleep:.0f}s", flush=True)
            time.sleep(sleep)
    if last_exc:
        raise last_exc
    raise TimeoutError("sync deadline reached before request completed")


def board(page, key, title, source_name, source_url, about, columns, rows, note=""):
    at = now()
    return {
        "page": page,
        "key": key,
        "title": title,
        "source_name": source_name,
        "source_url": source_url,
        "about": about,
        "columns": columns,
        "rows": rows,
        "note": note,
        "error": "",
        "fetched_at": at,
        "rows_at": at,
    }


def failed(page, key, title, source_name, source_url, about, err):
    b = board(page, key, title, source_name, source_url, about, [], [])
    b["error"] = str(err)[:500]
    return b


def unescape_next(html):
    chunks = re.findall(r'self\.__next_f\.push\(\[1,"(.*)"\]\)', html)
    if not chunks:
        return ""
    blob = "\n".join(chunks)
    try:
        return blob.encode("utf-8").decode("unicode_escape")
    except Exception:
        return blob.encode("utf-8").decode("unicode_escape", "replace")


def aa_models(html):
    blob = unescape_next(html)
    pat = re.compile(
        r'"name":"((?:\\.|[^"\\])*)"'
        r'.{0,700}?"deprecated":(true|false)'
        r'.{0,200}?"isOpenWeights":(true|false)'
        r'.{0,400}?"modelCreatorName":"((?:\\.|[^"\\])*)"'
        r'.{0,500}?"intelligenceIndex":(null|-?\d+(?:\.\d+)?)'
        r'.{0,6000}?"price1mOutputTokens":(null|-?\d+(?:\.\d+)?)'
        r'.{0,400}?"outputSpeed":(null|-?\d+(?:\.\d+)?)',
        re.S,
    )
    out = []
    for m in pat.finditer(blob):
        name, dep, openw, org, idx, price, speed = m.groups()
        if dep == "true" or idx == "null":
            continue
        out.append({
            "name": name.encode("utf-8").decode("unicode_escape") if "\\u" in name else name,
            "org": org,
            "open": openw == "true",
            "idx": float(idx),
            "price": None if price == "null" else float(price),
            "speed": None if speed == "null" else float(speed),
        })
    # keep the highest index per display name
    best = {}
    for row in out:
        prev = best.get(row["name"])
        if prev is None or row["idx"] > prev["idx"]:
            best[row["name"]] = row
    return sorted(best.values(), key=lambda r: r["idx"], reverse=True)


def fmt_num(v, nd=1):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def load_aa_models():
    html = get("https://artificialanalysis.ai/leaderboards/models", timeout=60)
    rows_src = aa_models(html)
    if not rows_src:
        raise RuntimeError("页面里没有解析到 Intelligence Index")
    return rows_src


def format_aa(rows_src, open_only):
    selected = [r for r in rows_src if r["open"]] if open_only else rows_src
    rows = []
    for i, r in enumerate(selected[:40], 1):
        rows.append([
            i, r["name"], r["org"],
            "开源权重" if r["open"] else "闭源",
            fmt_num(r["idx"], 2),
            fmt_num(r["speed"], 0),
            fmt_num(r["price"], 2),
        ])
    if not rows:
        raise RuntimeError("页面里没有解析到 Intelligence Index")
    return rows


def fetch_aa(open_only, cache=None):
    src = cache.once("aa", load_aa_models) if cache is not None else load_aa_models()
    return format_aa(src, open_only)


def hf_filter(url, timeout=60, attempts=None):
    text = get(url, timeout=timeout, attempts=attempts)
    return json.loads(text)


ARENA_DATASET = "lmarena-ai/leaderboard-dataset"
# Text boards stay at 40. The video overall list is short (about 50), so keep
# the whole category unless it grows past this cap.
VIDEO_ROW_LIMIT = 100
# Coding, agent, and image overall lists are also short enough to keep in full
# unless a category grows past this cap.
SPECIALTY_ROW_LIMIT = 100
# /rows returns every category, so the text board can exceed the old 2000 cap.
ARENA_ROWS_CAP = 20000


def arena_overall(rows_src):
    """Keep the overall category. A missing category is left as already filtered."""
    kept = []
    for row in rows_src or []:
        category = str(row.get("category") or "").strip().lower()
        if category in ("", "overall"):
            kept.append(row)
    return kept


def _arena_page(url, timeout=60, attempts=None):
    data = hf_filter(url, timeout=timeout, attempts=attempts)
    if "error" in data:
        raise RuntimeError(data["error"])
    return data


def load_arena_config_filter(config):
    """Read overall rows through the datasets-server filter endpoint."""
    rows_src = []
    offset = 0
    total = None
    while total is None or offset < total:
        q = urllib.parse.urlencode({
            "dataset": ARENA_DATASET,
            "config": config,
            "split": "latest",
            "where": "\"category\"='overall'",
            "offset": offset,
            "length": 100,
        })
        data = _arena_page(
            "https://datasets-server.huggingface.co/filter?" + q,
            timeout=15,
            attempts=1,
        )
        total = data.get("num_rows_total") or 0
        batch = data.get("rows") or []
        if not batch:
            break
        for item in batch:
            rows_src.append(item["row"])
        offset += len(batch)
        if offset > 2000:
            break
    return arena_overall(rows_src)


def load_arena_config_rows(config):
    """Read every latest row, then keep the overall category locally.

    The filter endpoint currently times out or returns 504. /rows stays up and
    uses the same public dataset.
    """
    rows_src = []
    offset = 0
    total = None
    while total is None or offset < total:
        q = urllib.parse.urlencode({
            "dataset": ARENA_DATASET,
            "config": config,
            "split": "latest",
            "offset": offset,
            "length": 100,
        })
        data = _arena_page("https://datasets-server.huggingface.co/rows?" + q)
        total = data.get("num_rows_total") or 0
        batch = data.get("rows") or []
        if not batch:
            break
        for item in batch:
            rows_src.append(item["row"])
        offset += len(batch)
        if offset > ARENA_ROWS_CAP:
            break
    return arena_overall(rows_src)


def load_arena_config(config, empty_error):
    rows_src = []
    try:
        rows_src = load_arena_config_filter(config)
    except Exception as exc:
        print(f"  arena filter {config} failed ({exc}); reading rows", flush=True)
        rows_src = []
    if not rows_src:
        rows_src = load_arena_config_rows(config)
    if not rows_src:
        raise RuntimeError(empty_error)
    return rows_src


def load_arena_rows():
    return load_arena_config("text_style_control", "没有读到 Arena overall 行")


def load_video_arena_rows():
    # Same dataset as the text board. arena.ai itself blocks a plain fetch;
    # lmarena-ai publishes this config as the text-to-video leaderboard.
    return load_arena_config("text_to_video", "没有读到 Arena 文生视频 overall 行")


# Public video arenas in the same dataset. "arena" keeps the existing text-to-video URL.
ARENA_VIDEO_BOARDS = (
    {
        "key": "arena",
        "config": "text_to_video",
        "cache": "arena-video",
        "title": "LMSYS Chatbot Arena · 文生视频",
        "source_url": "https://arena.ai/leaderboard/video/text-to-video",
        "about": "加州大学伯克利分校等机构发起的 Arena 文生视频盲测。匿名对比两段由文字生成的视频，用人类投票打出 Arena 分数。",
        "empty": "没有读到 Arena 文生视频 overall 行",
    },
    {
        "key": "image-to-video",
        "config": "image_to_video",
        "cache": "arena-image-to-video",
        "title": "LMSYS Chatbot Arena · 图生视频",
        "source_url": "https://arena.ai/leaderboard/video/image-to-video",
        "about": "加州大学伯克利分校等机构发起的 Arena 图生视频盲测。匿名对比两段由图片生成的视频，用人类投票打出 Arena 分数。",
        "empty": "没有读到 Arena 图生视频 overall 行",
    },
    {
        "key": "video-edit",
        "config": "video_edit",
        "cache": "arena-video-edit",
        "title": "LMSYS Chatbot Arena · 视频编辑",
        "source_url": "https://arena.ai/leaderboard/video/video-edit",
        "about": "加州大学伯克利分校等机构发起的 Arena 视频编辑盲测。匿名对比两段编辑后的视频，用人类投票打出 Arena 分数。",
        "empty": "没有读到 Arena 视频编辑 overall 行",
    },
)
ARENA_VIDEO_COLUMNS = ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"]


def fetch_arena_video(config, empty_error, cache=None, cache_key=""):
    def load():
        return load_arena_config(config, empty_error)

    key = cache_key or config
    src = cache.once(key, load) if cache is not None else load()
    return format_arena(src, False, limit=VIDEO_ROW_LIMIT)


def format_arena(rows_src, open_only, limit=40):
    selected = list(rows_src)
    if open_only:
        selected = [r for r in selected if "proprietary" not in str(r.get("license") or "").lower()]
    selected.sort(key=lambda r: (r.get("rank") is None, r.get("rank") or 10**9))
    cap = 40 if limit is None else int(limit)
    if cap < 0:
        cap = 0
    rows = []
    for i, r in enumerate(selected[:cap], 1):
        rows.append([
            r.get("rank") or i,
            r.get("model_name") or "",
            r.get("organization") or "",
            r.get("license") or "",
            fmt_num(r.get("rating"), 1),
            int(r.get("vote_count") or 0),
            r.get("leaderboard_publish_date") or "",
        ])
    if not rows:
        raise RuntimeError("没有读到 Arena overall 行")
    return rows, (selected and selected[0].get("leaderboard_publish_date")) or ""


def fetch_arena(open_only, cache=None):
    src = cache.once("arena", load_arena_rows) if cache is not None else load_arena_rows()
    return format_arena(src, open_only)


def fetch_video_arena(cache=None):
    return fetch_arena_video(
        "text_to_video",
        "没有读到 Arena 文生视频 overall 行",
        cache,
        "arena-video",
    )


def format_arena_agent(rows_src, limit=SPECIALTY_ROW_LIMIT):
    selected = list(rows_src)
    selected.sort(key=lambda r: (r.get("rank") is None, r.get("rank") or 10**9))
    cap = SPECIALTY_ROW_LIMIT if limit is None else int(limit)
    if cap < 0:
        cap = 0
    rows = []
    for i, r in enumerate(selected[:cap], 1):
        score = r.get("score")
        rows.append([
            r.get("rank") or i,
            r.get("model_name") or "",
            r.get("organization") or "",
            r.get("license") or "",
            fmt_num(score, 3) if isinstance(score, (int, float)) else "",
            int(r.get("session_count") or 0),
            r.get("leaderboard_publish_date") or "",
        ])
    if not rows:
        raise RuntimeError("没有读到 Arena Agent overall 行")
    return rows, (selected and selected[0].get("leaderboard_publish_date")) or ""


def fetch_arena_agent(cache=None):
    def load():
        return load_arena_config("agent", "没有读到 Arena Agent overall 行")

    src = cache.once("arena-agent", load) if cache is not None else load()
    return format_arena_agent(src)


def fetch_arena_specialty(config, empty_error, cache=None, cache_key=""):
    def load():
        return load_arena_config(config, empty_error)

    key = cache_key or config
    src = cache.once(key, load) if cache is not None else load()
    return format_arena(src, False, limit=SPECIALTY_ROW_LIMIT)


ARENA_CODING_BOARDS = (
    {
        "key": "webdev",
        "config": "webdev",
        "cache": "arena-webdev",
        "title": "LMSYS Chatbot Arena · WebDev",
        "source_url": "https://arena.ai/leaderboard/webdev",
        "about": "加州大学伯克利分校等机构发起的 Arena 网页开发盲测。匿名对比两份由同一需求生成的页面，用人类投票打出 Arena 分数。",
        "empty": "没有读到 Arena WebDev overall 行",
    },
    {
        "key": "agent",
        "config": "agent",
        "cache": "arena-agent",
        "title": "LMSYS Chatbot Arena · Agent",
        "source_url": "https://arena.ai/leaderboard/agent",
        "about": "加州大学伯克利分校等机构发起的 Arena 智能体评测。按公开任务结果给出 Agent 分数，分数只在这一张表里比大小。",
        "empty": "没有读到 Arena Agent overall 行",
    },
)
ARENA_IMAGE_BOARDS = (
    {
        "key": "arena",
        "config": "text_to_image",
        "cache": "arena-text-to-image",
        "title": "LMSYS Chatbot Arena · 文生图",
        "source_url": "https://arena.ai/leaderboard/text-to-image",
        "about": "加州大学伯克利分校等机构发起的 Arena 文生图盲测。匿名对比两张由文字生成的图片，用人类投票打出 Arena 分数。",
        "empty": "没有读到 Arena 文生图 overall 行",
    },
    {
        "key": "image-edit",
        "config": "image_edit",
        "cache": "arena-image-edit",
        "title": "LMSYS Chatbot Arena · 图像编辑",
        "source_url": "https://arena.ai/leaderboard/image-edit",
        "about": "加州大学伯克利分校等机构发起的 Arena 图像编辑盲测。匿名对比两张编辑后的图片，用人类投票打出 Arena 分数。",
        "empty": "没有读到 Arena 图像编辑 overall 行",
    },
)
ARENA_SCORE_COLUMNS = ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"]
ARENA_AGENT_COLUMNS = ["排名", "模型", "机构", "许可", "Agent 分数", "会话数", "榜单日期"]


def _arena_specialty_fetcher(spec, cache):
    config = spec["config"]
    empty = spec["empty"]
    cache_key = spec["cache"]

    def fetch():
        if config == "agent":
            return fetch_arena_agent(cache)
        return fetch_arena_specialty(config, empty, cache, cache_key)

    return fetch


def parse_json_array(blob, start):
    depth = 0
    for index in range(start, len(blob)):
        char = blob[index]
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(blob[start:index + 1])
                except json.JSONDecodeError:
                    return None
    return None


def aa_image_table(html):
    """Keep the displayed Elo table with the most recorded appearances."""
    blob = unescape_next(html)
    best = []
    best_apps = -1
    for match in re.finditer(r'\[\{"formatted":\{"rank":1,', blob):
        table = parse_json_array(blob, match.start())
        if not isinstance(table, list) or not table:
            continue
        parsed = []
        appearances = 0
        for item in table:
            values = item.get("values") or {}
            formatted = item.get("formatted") or {}
            name = str(values.get("name") or "").strip()
            if not name:
                continue
            creator = values.get("creator") or {}
            org = creator.get("name") if isinstance(creator, dict) else ""
            votes = values.get("appearances")
            try:
                votes = int(votes)
            except (TypeError, ValueError):
                votes = 0
            appearances += votes
            rank = formatted.get("rank")
            if rank in (None, ""):
                rank = values.get("rank")
            parsed.append({
                "rank": rank,
                "name": name,
                "org": org or "",
                "open": bool(values.get("openWeightsUrl")),
                "elo": values.get("elo"),
                "votes": votes,
                "released": formatted.get("released") or values.get("releaseDate") or "",
            })
        if parsed and appearances > best_apps:
            best_apps = appearances
            best = parsed
    if not best:
        raise RuntimeError("页面里没有解析到图像 Elo 表")
    return best


def format_aa_image(rows_src, limit=SPECIALTY_ROW_LIMIT):
    selected = list(rows_src)
    selected.sort(key=lambda r: (
        r.get("rank") in (None, ""),
        int(r.get("rank") or 10**9) if str(r.get("rank") or "").isdigit() else 10**9,
        -(r.get("elo") or 0),
    ))
    cap = SPECIALTY_ROW_LIMIT if limit is None else int(limit)
    if cap < 0:
        cap = 0
    rows = []
    for i, r in enumerate(selected[:cap], 1):
        rank = r.get("rank")
        try:
            rank = int(rank)
        except (TypeError, ValueError):
            rank = i
        if rank <= 0:
            rank = i
        rows.append([
            rank,
            r.get("name") or "",
            r.get("org") or "",
            "开源权重" if r.get("open") else "闭源",
            fmt_num(r.get("elo"), 1) if isinstance(r.get("elo"), (int, float)) else "",
            int(r.get("votes") or 0),
            r.get("released") or "",
        ])
    if not rows:
        raise RuntimeError("页面里没有解析到图像 Elo 表")
    return rows


def fetch_aa_image(kind, cache=None):
    urls = {
        "text-to-image": "https://artificialanalysis.ai/image/leaderboard/text-to-image",
        "editing": "https://artificialanalysis.ai/image/leaderboard/editing",
    }
    cache_keys = {
        "text-to-image": "aa-image-t2i",
        "editing": "aa-image-edit",
    }
    url = urls[kind]

    def load():
        html = get(url, timeout=60)
        return aa_image_table(html)

    src = cache.once(cache_keys[kind], load) if cache is not None else load()
    return format_aa_image(src)


def _enclosing_object(blob, pos, limit=30000):
    depth = 0
    start = None
    for index in range(pos, max(-1, pos - limit), -1):
        char = blob[index]
        if char == "}":
            depth += 1
        elif char == "{":
            if depth == 0:
                start = index
                break
            depth -= 1
    if start is None:
        return None
    depth = 0
    end = None
    for index in range(start, min(len(blob), start + limit)):
        char = blob[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                end = index + 1
                break
    if end is None:
        return None
    try:
        return json.loads(blob[start:end])
    except json.JSONDecodeError:
        return None


def aa_coding_agents(html):
    blob = unescape_next(html)
    best = {}
    for match in re.finditer(r'"displayLabel":"((?:\\.|[^"\\])*)"', blob):
        obj = _enclosing_object(blob, match.start())
        if not isinstance(obj, dict):
            continue
        if obj.get("isUnavailable"):
            continue
        label = str(obj.get("displayLabel") or "").strip()
        score = obj.get("indexScore")
        if not label or not isinstance(score, (int, float)):
            continue
        prev = best.get(label)
        if prev is None or score > prev["score"]:
            creator = obj.get("agentCreator") or {}
            org = creator.get("name") if isinstance(creator, dict) else ""
            mean = obj.get("mean") or {}
            wall = mean.get("agentWallTimeSec") if isinstance(mean, dict) else None
            best[label] = {
                "name": label,
                "org": org or obj.get("provider") or "",
                "agent": obj.get("agentName") or "",
                "score": float(score),
                "wall": wall if isinstance(wall, (int, float)) else None,
            }
    rows_src = sorted(best.values(), key=lambda r: r["score"], reverse=True)
    if not rows_src:
        raise RuntimeError("页面里没有解析到编程智能体指数")
    return rows_src


def format_aa_coding(rows_src, limit=SPECIALTY_ROW_LIMIT):
    cap = SPECIALTY_ROW_LIMIT if limit is None else int(limit)
    if cap < 0:
        cap = 0
    rows = []
    for i, r in enumerate(rows_src[:cap], 1):
        rows.append([
            i,
            r.get("name") or "",
            r.get("org") or "",
            r.get("agent") or "",
            fmt_num(r["score"] * 100, 1),
            fmt_num(r.get("wall"), 0),
        ])
    if not rows:
        raise RuntimeError("页面里没有解析到编程智能体指数")
    return rows


def fetch_aa_coding(cache=None):
    def load():
        html = get("https://artificialanalysis.ai/agents/coding-agents", timeout=60)
        return aa_coding_agents(html)

    src = cache.once("aa-coding-agents", load) if cache is not None else load()
    return format_aa_coding(src)


def tbench_rows(html):
    blob = unescape_next(html)
    marker = blob.find('"rows":')
    if marker < 0:
        raise RuntimeError("页面里没有 Terminal-Bench 行")
    start = blob.find("[", marker)
    table = parse_json_array(blob, start) if start >= 0 else None
    if not isinstance(table, list) or not table:
        raise RuntimeError("页面里没有 Terminal-Bench 行")
    parsed = []
    for item in table:
        if not isinstance(item, dict):
            continue
        meta = item.get("metadata") or {}
        metrics = item.get("metrics") or {}
        model = meta.get("model_display") or {}
        agent = meta.get("agent_display") or {}
        org = meta.get("model_org") or {}
        model_name = model.get("label") if isinstance(model, dict) else ""
        agent_name = agent.get("label") if isinstance(agent, dict) else ""
        if not model_name and not agent_name:
            continue
        label = " · ".join(part for part in (agent_name, model_name) if part)
        accuracy = metrics.get("accuracy")
        parsed.append({
            "rank": item.get("rank"),
            "name": label,
            "org": (org.get("label") if isinstance(org, dict) else "") or "",
            "agent": agent_name or "",
            "accuracy": accuracy if isinstance(accuracy, (int, float)) else None,
            "trials": metrics.get("n_trials") or item.get("n_trials") or "",
            "date": meta.get("date") or "",
        })
    parsed.sort(key=lambda r: (r.get("rank") is None, r.get("rank") or 10**9))
    if not parsed:
        raise RuntimeError("页面里没有 Terminal-Bench 行")
    return parsed


def format_tbench(rows_src, limit=SPECIALTY_ROW_LIMIT):
    cap = SPECIALTY_ROW_LIMIT if limit is None else int(limit)
    if cap < 0:
        cap = 0
    rows = []
    for i, r in enumerate(rows_src[:cap], 1):
        rows.append([
            r.get("rank") or i,
            r.get("name") or "",
            r.get("org") or "",
            r.get("agent") or "",
            fmt_num(float(r.get("accuracy")), 2) if isinstance(r.get("accuracy"), (int, float)) else "",
            r.get("trials") if r.get("trials") != "" else "",
            r.get("date") or "",
        ])
    if not rows:
        raise RuntimeError("页面里没有 Terminal-Bench 行")
    return rows


def fetch_tbench(cache=None):
    def load():
        html = get("https://www.tbench.ai/leaderboard", timeout=40)
        return tbench_rows(html)

    src = cache.once("tbench", load) if cache is not None else load()
    title = ""
    return format_tbench(src), title


def _arena_video_fetcher(spec, cache):
    config = spec["config"]
    empty = spec["empty"]
    cache_key = spec["cache"]

    def fetch():
        return fetch_arena_video(config, empty, cache, cache_key)

    return fetch


def hf_keep(row):
    try:
        average = float(row.get("Average ⬆️") or 0)
    except (TypeError, ValueError):
        return False
    flagged = row.get("Flagged")
    return average > 40 and flagged is not True and str(flagged).lower() != "true"


def load_hf_rows_filter():
    rows_src = []
    offset = 0
    total = None
    while total is None or offset < total:
        q = urllib.parse.urlencode({
            "dataset": "open-llm-leaderboard/contents",
            "config": "default",
            "split": "train",
            "where": "\"Average ⬆️\">40 AND \"Flagged\"=false",
            "offset": offset,
            "length": 100,
        })
        data = hf_filter(
            "https://datasets-server.huggingface.co/filter?" + q,
            timeout=15,
            attempts=1,
        )
        if "error" in data:
            raise RuntimeError(data["error"])
        total = data.get("num_rows_total") or 0
        batch = data.get("rows") or []
        if not batch:
            break
        for item in batch:
            rows_src.append(item["row"])
        offset += len(batch)
        if offset > 5000:
            break
    return rows_src


def load_hf_rows_table():
    rows_src = []
    offset = 0
    total = None
    while total is None or offset < total:
        q = urllib.parse.urlencode({
            "dataset": "open-llm-leaderboard/contents",
            "config": "default",
            "split": "train",
            "offset": offset,
            "length": 100,
        })
        data = hf_filter("https://datasets-server.huggingface.co/rows?" + q)
        if "error" in data:
            raise RuntimeError(data["error"])
        total = data.get("num_rows_total") or 0
        batch = data.get("rows") or []
        if not batch:
            break
        for item in batch:
            row = item["row"]
            if hf_keep(row):
                rows_src.append(row)
        offset += len(batch)
        if offset > 8000:
            break
    return rows_src


def load_hf_rows():
    rows_src = []
    try:
        rows_src = load_hf_rows_filter()
    except Exception as exc:
        print(f"  huggingface filter failed ({exc}); reading rows", flush=True)
        rows_src = []
    if not rows_src:
        rows_src = load_hf_rows_table()
    if not rows_src:
        raise RuntimeError("没有读到 Open LLM Leaderboard 行")
    return rows_src


def format_hf(rows_src):
    selected = sorted(rows_src, key=lambda r: r.get("Average ⬆️") or 0, reverse=True)
    rows = []
    for i, r in enumerate(selected[:40], 1):
        rows.append([
            i,
            r.get("fullname") or "",
            fmt_num(r.get("Average ⬆️"), 2),
            fmt_num(r.get("IFEval"), 2),
            fmt_num(r.get("BBH"), 2),
            fmt_num(r.get("MATH Lvl 5"), 2),
            fmt_num(r.get("GPQA"), 2),
            fmt_num(r.get("MMLU-PRO"), 2),
            r.get("Hub License") or "",
            fmt_num(r.get("#Params (B)"), 1),
        ])
    if not rows:
        raise RuntimeError("没有读到 Open LLM Leaderboard 行")
    return rows


def fetch_hf(cache=None):
    src = cache.once("hf", load_hf_rows) if cache is not None else load_hf_rows()
    return format_hf(src)


def fetch_livebench():
    home = get("https://livebench.ai/", timeout=30)
    srcs = re.findall(r'src="(\./static/js/[^"]+)"', home)
    if not srcs:
        raise RuntimeError("找不到 LiveBench 脚本")
    js = get("https://livebench.ai/" + srcs[0].lstrip("./"), timeout=40)
    dates = re.findall(r"20\d{6}", js)
    if not dates:
        raise RuntimeError("找不到 LiveBench 发布日期")
    release = max(dates)
    table = get(f"https://livebench.ai/data/{release}/table.csv", timeout=30)
    cats = json.loads(get(f"https://livebench.ai/data/{release}/categories.json", timeout=30))
    weights = cats.get("_overall_weights") or {}
    # map suite name -> csv column (first key)
    col_w = {}
    for name, cols in cats.items():
        if name.startswith("_") or not cols:
            continue
        col_w[cols[0]] = float(weights.get(name, 1.0))
    reader = csv.DictReader(io.StringIO(table))
    scored = []
    for row in reader:
        num = 0.0
        den = 0.0
        for col, w in col_w.items():
            raw = row.get(col)
            if raw is None or raw == "":
                continue
            num += float(raw) * w
            den += w
        if den == 0:
            continue
        scored.append((num / den, row))
    scored.sort(key=lambda x: x[0], reverse=True)
    rows = []
    for i, (overall, row) in enumerate(scored[:40], 1):
        rows.append([
            i,
            row.get("model") or "",
            fmt_num(overall, 1),
            row.get("long_agentic") or "",
            row.get("reasoning") or "",
            row.get("coding") or "",
            row.get("browser") or "",
            row.get("data_analysis") or "",
            row.get("research") or "",
            row.get("design") or "",
        ])
    if not rows:
        raise RuntimeError("LiveBench 表是空的")
    return rows, release


def fetch_epoch():
    text = get("https://epoch.ai/data/eci_scores.csv", timeout=40)
    reader = csv.DictReader(io.StringIO(text))
    items = []
    for row in reader:
        try:
            score = float(row.get("eci") or "")
        except ValueError:
            continue
        items.append((score, row))
    items.sort(key=lambda x: x[0], reverse=True)
    rows = []
    for i, (score, row) in enumerate(items[:40], 1):
        rows.append([
            i,
            row.get("Display name") or row.get("Model") or "",
            row.get("Organization") or "",
            fmt_num(score, 2),
            row.get("eci_ci_low") or "",
            row.get("eci_ci_high") or "",
            row.get("date") or "",
            row.get("Model accessibility") or "",
        ])
    if not rows:
        raise RuntimeError("ECI 表是空的")
    return rows


def fetch_open_weights():
    html = get("https://theopenweights.com/leaderboards", timeout=40)
    marker = '<h2 class="font-display text-xl font-medium tracking-tight">'
    pat = re.compile(
        r'text-faint">(\d+)</span><span class="truncate font-sans text-sm font-medium text-ink">([^<]+)</span>'
        r'(?:.*?<a[^>]*>([^<]+)</a>)?'
        r'.*?<span class="shrink-0 font-mono text-sm tabular-nums text-ink">([^<]+)</span>'
        r'(?:.*?<span>([\d.]+)<!-- --> t/s</span>)?'
        r'(?:.*?<span>\$<!-- -->([^<]+)<!-- -->/M blended</span>)?',
        re.S,
    )
    best = []
    for part in html.split(marker):
        if not part.startswith("LLM Intelligence"):
            continue
        found = []
        for m in pat.finditer(part):
            rank, name, org, score, speed, price = m.groups()
            found.append([
                rank, name.strip(), (org or "").strip(), score.strip(),
                (speed or "").strip(), (price or "").strip(),
            ])
            if len(found) >= 40:
                break
        if len(found) > len(best):
            best = found
    if not best:
        raise RuntimeError("没有解析到 The Open Weights 的 LLM Intelligence 列表")
    return best


def fetch_benchlm():
    text = get("https://benchlm.ai/api/data/leaderboard?format=csv&mode=bench-align-v5", timeout=40)
    reader = csv.DictReader(io.StringIO(text))
    rows = []
    for row in reader:
        if str(row.get("sourceType") or "").lower() != "open weight":
            continue
        rows.append([
            row.get("rank") or "",
            row.get("model") or "",
            row.get("creator") or "",
            row.get("overallScore") or "",
            row.get("coding") or "",
            row.get("agentic") or "",
            row.get("reasoning") or "",
            row.get("outputPrice") or "",
            row.get("evidenceStatus") or "",
        ])
    if not rows:
        raise RuntimeError("BenchLM CSV 里没有 Open Weight 行")
    return rows


def objs_with(blob, marker):
    found = []
    start = 0
    while True:
        i = blob.find(marker, start)
        if i < 0:
            break
        # walk back to the object start at this depth
        j = i
        while j > 0 and blob[j] != "{":
            j -= 1
        depth = 0
        end = None
        for k in range(j, min(len(blob), j + 8000)):
            if blob[k] == "{":
                depth += 1
            elif blob[k] == "}":
                depth -= 1
                if depth == 0:
                    end = k + 1
                    break
        if end:
            try:
                found.append(json.loads(blob[j:end]))
            except json.JSONDecodeError:
                pass
        start = i + len(marker)
    return found


def fetch_onyx():
    html = get("https://onyx.app/open-llm-leaderboard", timeout=40)
    blob = unescape_next(html)
    models = []
    seen = set()
    for obj in objs_with(blob, '"benchmarks":'):
        name = obj.get("name")
        if not name or name in seen or "benchmarks" not in obj:
            continue
        seen.add(name)
        b = obj.get("benchmarks") or {}
        op = obj.get("operational") or {}
        keys = ["mmlu_pro", "gpqa_diamond", "swe_bench_verified", "livecode_bench", "terminal_bench"]
        vals = [b.get(k) for k in keys if isinstance(b.get(k), (int, float))]
        if not vals:
            continue
        mean = sum(vals) / len(vals)
        models.append((mean, [
            name,
            obj.get("provider") or "",
            fmt_num(mean, 1),
            fmt_num(b.get("mmlu_pro"), 1),
            fmt_num(b.get("gpqa_diamond"), 1),
            fmt_num(b.get("swe_bench_verified"), 1),
            fmt_num(b.get("livecode_bench"), 1),
            op.get("license") or "",
            op.get("min_gpu") or "",
        ]))
    models.sort(key=lambda x: x[0], reverse=True)
    rows = []
    for i, (_mean, cols) in enumerate(models[:40], 1):
        rows.append([i] + cols)
    if not rows:
        raise RuntimeError("没有解析到 Onyx 模型基准")
    return rows


def fetch_opencompass():
    # rankingType=0 benchmarkType=0 is the official academic board
    # (research-rank / 公开学术评测集), confirmed against the public month API.
    # That table includes API/closed models for comparison; this page keeps
    # only rows officially marked OpenSource.
    meta = json.loads(get(
        "https://rank.opencompass.org.cn/gw/opencompass-be/api/v1/rank/listRankTableAvailableMonths",
        data={"rankingType": 0, "benchmarkType": 0},
        timeout=30,
    ))
    if meta.get("msgCode") not in ("10000", 10000):
        raise RuntimeError(meta.get("msg") or "司南月份接口失败")
    files = meta.get("data") or []
    if not files:
        raise RuntimeError("司南没有返回开源榜文件")
    current = files[0]
    raw = get("https://cdn.opencompass.org.cn/" + current["fileName"], timeout=40)
    data = json.loads(raw)
    table = data.get("OverallTable") or []
    models = data.get("models") or {}
    if not models and isinstance(data.get("globalData"), dict):
        models = data["globalData"].get("models") or {}
    closed_labels = {"api", "closesource", "closed", "proprietary", "close"}
    open_labels = {"opensource", "open", "open source", "open-source"}
    kept, skipped = [], 0
    for row in table:
        name = row.get("model") or ""
        meta_row = models.get(name) or {}
        release = str(meta_row.get("release") or "").strip()
        kind = release.lower()
        if kind in closed_labels:
            skipped += 1
            continue
        if kind and kind not in open_labels:
            kept.append(row)
            continue
        if not kind:
            weight = meta_row.get("weight") or []
            has_weight = any(str(x).strip() for x in weight) if isinstance(weight, list) else bool(str(weight).strip())
            if not has_weight:
                skipped += 1
                continue
        kept.append(row)
    kept = sorted(kept, key=lambda r: float(r.get("Average") or 0), reverse=True)
    rows = []
    for i, row in enumerate(kept[:40], 1):
        rows.append([
            i,
            row.get("model") or "",
            row.get("org") or "",
            row.get("Average") if row.get("Average") is not None else "",
            row.get("MMLU-Pro") if row.get("MMLU-Pro") is not None else "",
            row.get("GPQA-Diamond") if row.get("GPQA-Diamond") is not None else "",
            row.get("LiveCodeBenchV6") if row.get("LiveCodeBenchV6") is not None else "",
            row.get("num") or "",
        ])
    if not rows:
        raise RuntimeError("司南开源榜 OverallTable 是空的")
    note = f"{current.get('month')} 更新于 {current.get('updateTime')}"
    if skipped:
        note += f"。已去掉 {skipped} 行对照用闭源/API"
    return rows, note


CATALOG = []  # filled in main via builders


def content_hash(columns, rows):
    """Hash rank, model name, and primary score only (not speed or price)."""
    return primary_hash(columns, rows)


def load_json(path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def snapshot_id(at):
    return at.replace("-", "").replace(":", "").replace("+0800", "").replace("+08:00", "")[:15]


class FetchCache:
    """Load a source once per sync, then format into total / open boards."""

    def __init__(self):
        self._data = {}
        self._err = {}

    def once(self, key, fn):
        if key in self._err:
            raise self._err[key]
        if key in self._data:
            return self._data[key]
        try:
            self._data[key] = fn()
            return self._data[key]
        except Exception as exc:
            self._err[key] = exc
            raise


def data_time(kept, prior=None):
    """Timestamp of the kept rows, never the failed attempt time."""
    rows_at = kept.get("rows_at") or ""
    fetched = kept.get("fetched_at") or ""
    if rows_at and rows_at != fetched:
        return rows_at
    if not kept.get("error"):
        return rows_at or fetched or kept.get("at") or ""
    if kept.get("at"):
        return kept["at"]
    for item in prior or []:
        if item.get("rows") and item.get("at"):
            return item["at"]
    if rows_at:
        return rows_at
    return ""


def previous_primary_hash(prev, last, item):
    """Recompute the new (primary-only) hash from the last known rows."""
    if prev and (prev.get("rows") or prev.get("columns")):
        return content_hash(prev.get("columns") or item.get("columns") or [], prev.get("rows") or [])
    if last:
        page, key, sid = item.get("page"), item.get("key"), last.get("id")
        if page and key and sid:
            body = load_json(HIST / page / key / f"{sid}.json", {})
            if body.get("rows") or body.get("columns"):
                return content_hash(body.get("columns") or item.get("columns") or [], body.get("rows") or [])
        if last.get("hash"):
            return last.get("hash")
    return None


def last_good_board(prev, prior, item):

    """Most recent copy that still has ranking rows, even if it already carries an error."""
    if prev and prev.get("rows"):
        return prev
    page = item.get("page")
    key = item.get("key")
    if not page or not key:
        return None
    for snap in prior:
        sid = snap.get("id")
        if not sid or snap.get("rows") == 0:
            continue
        body = load_json(HIST / page / key / f"{sid}.json", {})
        if body.get("rows"):
            return body
    return None


def record_snapshots(boards):
    """Write a snapshot only when ranking columns or rows change.

    Fetch failures keep the last rows on disk, even if that copy already has an
    error. If boards.json has no rows left, fall back to the newest history
    snapshot that still has rows. Failures do not write a new snapshot.
    """
    index = load_json(HIST / "index.json", {})
    previous = {}
    old = load_json(DATA, {})
    for item in old.get("boards") or []:
        previous[(item.get("page"), item.get("key"))] = item
    for item in boards:
        ident = f"{item.get('page')}/{item.get('key')}"
        prior = list(index.get(ident) or [])
        if item.get("error"):
            prev = previous.get((item.get("page"), item.get("key")))
            kept = last_good_board(prev, prior, item)
            if kept:
                item["columns"] = kept.get("columns") or []
                item["rows"] = kept.get("rows") or []
                item["content_hash"] = content_hash(item["columns"], item["rows"])
                item["rows_at"] = data_time(kept, prior)
                if not item.get("note") and kept.get("note"):
                    item["note"] = kept.get("note")
                item["kept_previous"] = True
                src = kept.get("id") or "boards.json"
                print(f"  keep {len(item['rows'])} rows from {src} (rows_at={item['rows_at']})", flush=True)
            item["snapshots"] = prior
            continue
        item["rows_at"] = item.get("rows_at") or item.get("fetched_at") or now()
        digest = content_hash(item.get("columns") or [], item.get("rows") or [])
        last = prior[0] if prior else None
        prev = previous.get((item.get("page"), item.get("key")))
        if last is None:
            status = "first"
        elif previous_primary_hash(prev, last, item) != digest:
            status = "changed"
        else:
            item["content_hash"] = digest
            item["changed"] = False
            item["status"] = "same"
            item["snapshots"] = prior[:90]
            continue
        changed = True
        at = item.get("fetched_at") or now()
        sid = snapshot_id(at)
        body = {
            "id": sid,
            "at": at,
            "changed": changed,
            "status": status,
            "hash": digest,
            "page": item.get("page"),
            "key": item.get("key"),
            "title": item.get("title"),
            "source_name": item.get("source_name"),
            "source_url": item.get("source_url"),
            "about": item.get("about"),
            "note": item.get("note") or "",
            "columns": item.get("columns") or [],
            "rows": item.get("rows") or [],
        }
        folder = HIST / item["page"] / item["key"]
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{sid}.json"
        if not target.exists():
            target.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            prior.insert(0, {
                "id": sid,
                "at": at,
                "changed": changed,
                "status": status,
                "hash": digest,
                "rows": len(body["rows"]),
            })
        item["content_hash"] = digest
        item["changed"] = changed
        item["status"] = status
        item["snapshots"] = prior[:90]
        index[ident] = prior
    HIST.mkdir(parents=True, exist_ok=True)
    tmp = HIST / "index.json.tmp"
    tmp.write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    tmp.replace(HIST / "index.json")


def model_names_in_rows(board):
    cols = board.get("columns") or []
    index = model_col_index(cols)
    if index is None:
        return []
    names = []
    for row in board.get("rows") or []:
        name = str(cell(row, index) or "").strip()
        if name:
            names.append(name)
    return names


def indexnow_targets(changed, boards=None, limit=INDEXNOW_MODEL_LIMIT):
    """Section URLs, changed board URLs, and model pages those boards name.

    Returns (urls, submitted_model_count, capped). The IndexNow key is not included.
    """
    catalog = list(changed or [] if boards is None else boards)
    urls = [
        SITE + "/",
        SITE + "/rank",
        SITE + "/open",
        SITE + "/video",
        SITE + "/coding",
        SITE + "/image",
        SITE + "/models",
        SITE + "/feed.xml",
        SITE + "/sitemap.xml",
    ]
    seen_paths = set()
    slugs = []
    seen_slugs = set()
    for item in changed or []:
        path = indexable_board_path(item, catalog)
        if path not in seen_paths:
            seen_paths.add(path)
            urls.append(SITE + path)
        for name in model_names_in_rows(item):
            slug = model_slug(name)
            if not slug or slug in seen_slugs:
                continue
            seen_slugs.add(slug)
            slugs.append(slug)
    try:
        cap = int(limit)
    except (TypeError, ValueError):
        cap = INDEXNOW_MODEL_LIMIT
    if cap < 0:
        cap = 0
    chosen = slugs[:cap]
    for slug in chosen:
        urls.append(SITE + "/model/" + urllib.parse.quote(slug))
    return urls, len(chosen), len(slugs) > len(chosen)


def notify_indexnow(changed, boards=None, submit=None, limit=INDEXNOW_MODEL_LIMIT):
    """Submit IndexNow for changed boards. Does not log the key or the URL list."""
    if not changed:
        return False, "no-changes"
    urls, model_count, capped = indexnow_targets(changed, boards, limit=limit)
    send = submit or submit_indexnow
    ok, detail = send(urls)
    extra = f"models={model_count}"
    if capped:
        extra += " capped"
    return ok, f"{detail} {extra}".strip()


def run():
    if _sync_deadline is None:
        start_sync_deadline()
    cache = FetchCache()
    builders = [
        ("rank", "arena", "LMSYS Chatbot Arena", "https://arena.ai/leaderboard",
         "加州大学伯克利分校等机构发起。匿名盲测对战，用 Elo 评分，依据人类真实投票。",
         ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"],
         lambda: fetch_arena(False, cache)),
        ("rank", "artificial-analysis", "Artificial Analysis", "https://artificialanalysis.ai/leaderboards/models",
         "独立综合评测。下表按页面中的 Intelligence Index 从高到低，并带上输出速度和每百万输出 token 价格。",
         ["排名", "模型", "机构", "权重", "智力指数", "输出速度 tok/s", "输出价格 $/1M"],
         lambda: (fetch_aa(False, cache), "")),
        ("rank", "huggingface", "Hugging Face Open LLM Leaderboard", "https://huggingface.co/spaces/open-llm-leaderboard/open_llm_leaderboard",
         "开源模型官方自动评测。下表是平均分高于 40 且未标记异常的模型，按 Average 从高到低。",
         ["排名", "模型", "平均分", "IFEval", "BBH", "MATH Lvl 5", "GPQA", "MMLU-PRO", "许可", "参数量 B"],
         lambda: (fetch_hf(cache), "")),
        ("rank", "livebench", "LiveBench", "https://livebench.ai/",
         "题目按月更新，自动客观评分。综合分按站点 categories.json 里的权重，对当次发布的分套件加权。",
         ["排名", "模型", "综合", "长程智能体", "推理", "编程", "浏览器", "数据分析", "研究", "设计"],
         lambda: fetch_livebench()),
        ("rank", "epoch", "Epoch AI Capabilities Index", "https://epoch.ai/eci",
         "跟踪前沿模型在数学和科学推理上的能力上限。分数来自官方 eci_scores.csv。",
         ["排名", "模型", "机构", "ECI", "区间下限", "区间上限", "发布日期", "可获得性"],
         lambda: (fetch_epoch(), "")),
        ("open", "artificial-analysis", "Artificial Analysis · Open Weights", "https://artificialanalysis.ai/leaderboards/models",
         "同一个 Artificial Analysis 网站。这一页只保留页面数据里 isOpenWeights 为真的模型。",
         ["排名", "模型", "机构", "权重", "智力指数", "输出速度 tok/s", "输出价格 $/1M"],
         lambda: (fetch_aa(True, cache), "")),
        ("open", "arena", "LMSYS Chatbot Arena · Open Weights", "https://arena.ai/leaderboard",
         "同一个 Arena 网站的文本总榜。这一页去掉 license 含 Proprietary 的模型。",
         ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"],
         lambda: fetch_arena(True, cache)),
        ("open", "open-weights", "The Open Weights", "https://theopenweights.com/leaderboards",
         "聚合开源模型的智力、速度和每百万 token 价格。下表是该页 LLM Intelligence 一节。",
         ["排名", "模型", "机构", "智力指数", "速度 tok/s", "混合价格 $/1M"],
         lambda: (fetch_open_weights(), "")),
        ("open", "benchlm", "BenchLM.ai · Open-Source", "https://benchlm.ai/best/open-source",
         "BenchLM 总榜 CSV 里 sourceType 为 Open Weight 的模型，保留站点给出的总榜名次。",
         ["总榜名次", "模型", "机构", "综合分", "编程", "智能体", "推理", "输出价格", "证据"],
         lambda: (fetch_benchlm(), "")),
        ("open", "onyx", "Onyx Open LLM Leaderboard", "https://onyx.app/open-llm-leaderboard",
         "Onyx 页面公布的编码、推理和数学基准。排序用这些已公布分数的平均值，不是另造的 S/A/B/C 等级。",
         ["排名", "模型", "机构", "已公布基准均值", "MMLU-Pro", "GPQA", "SWE-bench", "LiveCode", "许可", "最低显卡"],
         lambda: (fetch_onyx(), "")),
        ("open", "opencompass", "OpenCompass 司南 · 开源榜", "https://rank.opencompass.org.cn/leaderboard-llm",
         "上海人工智能实验室维护的学术开源评测集。这一页用官网公开学术评测集的最新 Overall 表，只保留官方标记为开源的模型；对照用的闭源或 API 模型不列入。",
         ["排名", "模型", "机构", "平均分", "MMLU-Pro", "GPQA", "LiveCodeBench", "参数量"],
         fetch_opencompass),
        ("open", "huggingface", "Hugging Face Open LLM Leaderboard", "https://huggingface.co/spaces/open-llm-leaderboard/open_llm_leaderboard",
         "同一个 Hugging Face 榜单网站。社区把这份自动评测当作开源基座和微调模型的存档。",
         ["排名", "模型", "平均分", "IFEval", "BBH", "MATH Lvl 5", "GPQA", "MMLU-PRO", "许可", "参数量 B"],
         lambda: (fetch_hf(cache), "")),
    ]
    insert_at = next(i for i, item in enumerate(builders) if item[0] == "open")
    builders[insert_at:insert_at] = [
        (
            "video",
            spec["key"],
            spec["title"],
            spec["source_url"],
            spec["about"],
            list(ARENA_VIDEO_COLUMNS),
            _arena_video_fetcher(spec, cache),
        )
        for spec in ARENA_VIDEO_BOARDS
    ]
    insert_at = next(i for i, item in enumerate(builders) if item[0] == "open")
    extra = []
    for spec in ARENA_CODING_BOARDS:
        extra.append((
            "coding",
            spec["key"],
            spec["title"],
            spec["source_url"],
            spec["about"],
            list(ARENA_AGENT_COLUMNS if spec["key"] == "agent" else ARENA_SCORE_COLUMNS),
            _arena_specialty_fetcher(spec, cache),
        ))
    extra.extend([
        (
            "coding",
            "artificial-analysis",
            "Artificial Analysis · 编程智能体",
            "https://artificialanalysis.ai/agents/coding-agents",
            "独立综合评测。下表按页面中的编程智能体指数从高到低，指数按来源 0 到 1 的分数乘以 100 写出，并带上单任务耗时。",
            ["排名", "模型", "机构", "智能体", "编程智能体指数", "单任务耗时 秒"],
            lambda: (fetch_aa_coding(cache), ""),
        ),
        (
            "coding",
            "terminal-bench",
            "Terminal-Bench 4.1",
            "https://www.tbench.ai/leaderboard",
            "公开的终端任务评测。下表按来源给出的名次和解决率排列，模型和智能体写在同一行。",
            ["排名", "模型", "机构", "智能体", "解决率 %", "试验次数", "日期"],
            lambda: fetch_tbench(cache),
        ),
    ])
    for spec in ARENA_IMAGE_BOARDS:
        extra.append((
            "image",
            spec["key"],
            spec["title"],
            spec["source_url"],
            spec["about"],
            list(ARENA_SCORE_COLUMNS),
            _arena_specialty_fetcher(spec, cache),
        ))
    extra.extend([
        (
            "image",
            "artificial-analysis",
            "Artificial Analysis · 文生图",
            "https://artificialanalysis.ai/image/leaderboard/text-to-image",
            "独立综合评测。下表按页面默认总表的 Elo 排列，并带上出场次数。同一页里还有按题材拆开的表，这里只收出场次数最多的那一张总表。",
            ["排名", "模型", "机构", "权重", "Elo", "出场次数", "发布"],
            lambda: (fetch_aa_image("text-to-image", cache), ""),
        ),
        (
            "image",
            "editing",
            "Artificial Analysis · 图像编辑",
            "https://artificialanalysis.ai/image/leaderboard/editing",
            "同一个 Artificial Analysis 图像评测。这一页是图像编辑总表，按 Elo 排列，和文生图不是同一场对战。",
            ["排名", "模型", "机构", "权重", "Elo", "出场次数", "发布"],
            lambda: (fetch_aa_image("editing", cache), ""),
        ),
    ])
    builders[insert_at:insert_at] = extra
    abouts = { (p, k): a for p, k, _t, _u, a, _c, _fn in builders }
    titles = { (p, k): t for p, k, t, _u, _a, _c, _fn in builders }
    urls = { (p, k): u for p, k, _t, u, _a, _c, _fn in builders }
    columns = { (p, k): c for p, k, _t, _u, _a, c, _fn in builders }

    boards = []
    for page, key, title, url, about, cols, fn in builders:
        print(f"fetch {page}/{key}", flush=True)
        try:
            result = fn()
            if isinstance(result, tuple) and result and isinstance(result[0], list):
                rows, extra = result
            else:
                rows, extra = result, ""
            note = f"来源发布标记：{extra}" if extra else ""
            boards.append(board(page, key, title, title.split(" · ")[0], url, about, cols, rows, note))
        except Exception as exc:
            print(f"  fail {exc}", flush=True)
            boards.append(failed(page, key, title, title.split(" · ")[0], url, about, exc))
        time.sleep(0.2)
    record_snapshots(boards)
    payload = {"synced_at": now(), "boards": boards}
    DATA.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA)
    ok = sum(1 for b in boards if not b["error"])
    failed_ids = [f"{b['page']}/{b['key']}" for b in boards if b.get("error")]
    line = f"wrote {DATA} ok={ok}/{len(boards)}"
    if failed_ids:
        line += " fail=" + ",".join(failed_ids)
    print(line, flush=True)
    changed = [item for item in boards if item.get("changed")]
    if changed:
        _ok, detail = notify_indexnow(changed, boards)
        # Short status only. Never print the key or the submitted URL list.
        print(f"indexnow changed={len(changed)} {detail}", flush=True)


def snapshot_only():
    old = load_json(DATA, {})
    boards = old.get("boards") or []
    if not boards:
        raise SystemExit("no boards.json to snapshot")
    at = now()
    for item in boards:
        if not item.get("error"):
            item["fetched_at"] = at
    record_snapshots(boards)
    payload = {"synced_at": at, "boards": boards}
    tmp = DATA.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(DATA)
    print(f"snapshotted {len(boards)} boards")


if __name__ == "__main__":
    import sys
    lock = acquire_lock()
    try:
        if "--snapshot-only" in sys.argv:
            snapshot_only()
        else:
            start_sync_deadline()
            run()
    except SystemExit:
        raise
    except Exception:
        print("sync failed", flush=True)
        traceback.print_exc()
        raise
    finally:
        lock.close()
