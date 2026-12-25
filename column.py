#!/usr/bin/env python3
"""Weekly column: structured facts from boards already on disk, and readable HTML."""

import html
import re
from html import escape

from common import column_time, humanize_stamps, machine_datetime, model_slug, score_index
from editorial import CODING_BOARD_ORDER, IMAGE_BOARD_ORDER, VIDEO_BOARD_ORDER

VIDEO_NOTE = "这是人类匿名对比视频后的分数，只在各自那张表里比，不能和聊天盲测的分数换算。"
LEGACY_VIDEO_NOTE = "这是人类匿名对比视频后的分数，只在这一张表里比，不能和聊天盲测的分数换算。"
CHAT_NOTE = "各榜分数刻度不同，只在各自的表里比，不能互相换算。"
OPEN_NOTE = "开源页只留开放权重。Arena 开源页的名次是总榜原号，空号是去掉的闭源模型。"
CODING_NOTE = "编程与 Agent 的分数只在各自那张表里比，不能和聊天盲测的分数换算。"
IMAGE_NOTE = "生图与修图的分数只在各自那张表里比，不能和聊天盲测或视频生成的分数换算。"

PAGE_SECTION = {
    "rank": ("chat", "综合对话与能力指数"),
    "open": ("open", "开放权重"),
    "video": ("video", "视频生成"),
    "coding": ("coding", "编程与 Agent"),
    "image": ("image", "生图与修图"),
}
SECTION_ORDER = ("chat", "open", "video", "coding", "image")
PAGE_HEADING = {
    "coding": "编程与 Agent",
    "image": "生图与修图",
}

CODING_SCORE = {
    "webdev": "Arena 分数",
    "agent": "Agent 分数",
    "artificial-analysis": "编程智能体指数",
    "terminal-bench": "解决率 %",
}
IMAGE_SCORE = {
    "arena": "Arena 分数",
    "image-edit": "Arena 分数",
    "artificial-analysis": "Elo",
    "editing": "Elo",
}

# Curated boards the column already discusses. Unknown keys on these pages,
# and boards on a new page, are picked up generically below.
BOARD_SPECS = {
    ("rank", "arena"): {
        "section": "chat",
        "label": "人类盲测",
        "title": "Arena 总榜",
        "n": 3,
        "score_label": "Arena 分数",
        "commentary": "这张榜靠匿名投票，名次说明的是人们更常把哪一个判成更好的回答。",
    },
    ("rank", "artificial-analysis"): {
        "section": "chat",
        "label": "智力指数",
        "title": "Artificial Analysis",
        "n": 3,
        "score_label": "智力指数",
        "commentary": "按智力指数排序。速度和价格不决定这里的名次。",
    },
    ("rank", "epoch"): {
        "section": "chat",
        "label": "能力指数",
        "title": "Epoch 能力指数",
        "n": 2,
        "score_label": "ECI",
        "commentary": "点估计旁边有区间。区间重叠时，名次差不要看成已经拉开的差距。",
    },
    ("rank", "livebench"): {
        "section": "chat",
        "label": "长任务综合分",
        "title": "LiveBench",
        "n": 1,
        "score_label": "综合分",
        "commentary": "这张榜会换题目，用来看长任务，不和投票榜混成一件事。",
    },
    ("open", "artificial-analysis"): {
        "section": "open",
        "label": "开放权重智力指数",
        "title": "Artificial Analysis 开源榜",
        "n": 3,
        "score_label": "智力指数",
        "commentary": "从同一份智力指数里只留开放权重，并按指数重排。",
    },
    ("open", "arena"): {
        "section": "open",
        "label": "开放权重盲测",
        "title": "Arena 开源榜",
        "n": 1,
        "score_label": "Arena 分数",
        "commentary": "这一页的名次是总榜原名次，空号是去掉的闭源模型。",
        "rank_prefix": "总榜第",
    },
}

KNOWN_ORDER = (
    ("rank", "arena"),
    ("rank", "artificial-analysis"),
    ("rank", "epoch"),
    ("rank", "livebench"),
    ("open", "artificial-analysis"),
    ("open", "arena"),
)

_ANCHOR = re.compile(r'<a href="([^"]*)">(.*?)</a>', re.S)
_INTERNAL = re.compile(r"^/[A-Za-z0-9\u4e00-\u9fff][A-Za-z0-9\u4e00-\u9fff/_.+-]*$")


def board_map(data):
    return {(b.get("page"), b.get("key")): b for b in data.get("boards") or []}


def _cell(row, index):
    if index is None or index < 0 or index >= len(row):
        return ""
    return row[index]


def _named(row, board, column):
    cols = list((board or {}).get("columns") or [])
    if column not in cols:
        return ""
    return _cell(row, cols.index(column))


def model_name(row, board):
    cols = list((board or {}).get("columns") or [])
    if "模型" in cols:
        return str(_cell(row, cols.index("模型"))).strip()
    return str(_cell(row, 1)).strip()


def rank_value(row, board):
    cols = list((board or {}).get("columns") or [])
    for name in ("排名", "总榜名次"):
        if name in cols:
            return str(_cell(row, cols.index(name))).strip()
    return str(_cell(row, 0)).strip()


def score_value(row, board, preferred=""):
    cols = list((board or {}).get("columns") or [])
    if preferred and preferred in cols:
        value = _cell(row, cols.index(preferred))
        if value not in (None, ""):
            return str(value), preferred
    # LiveBench stores the composite as 综合; the column calls it 综合分.
    if preferred == "综合分" and "综合" in cols:
        value = _cell(row, cols.index("综合"))
        if value not in (None, ""):
            return str(value), "综合分"
    if preferred == "智力指数" and "智力指数" not in cols:
        index = score_index(cols)
        if index is not None:
            value = _cell(row, index)
            if value not in (None, ""):
                return str(value), cols[index]
    index = score_index(cols)
    if index is None:
        return "", preferred or ""
    value = _cell(row, index)
    if value in (None, ""):
        return "", cols[index]
    return str(value), cols[index]


def named_rows(board, n=3):
    cols = (board or {}).get("columns") or []
    if "模型" not in cols:
        return []
    out = []
    for row in (board.get("rows") or []):
        if not model_name(row, board):
            continue
        out.append(row)
        if len(out) >= n:
            break
    return out


def as_of(board):
    return str((board or {}).get("rows_at") or (board or {}).get("fetched_at") or "")


def internal_href(href):
    text = str(href or "").strip()
    if _INTERNAL.fullmatch(text):
        return text
    return ""


def model_href(name):
    slug = model_slug(name)
    return "/model/" + slug


def board_href(page, key):
    page = str(page or "").strip()
    key = str(key or "").strip()
    if not page or not key:
        return ""
    return internal_href(f"/{page}/{key}")


def _entry(board, row, spec):
    name = model_name(row, board)
    score, label = score_value(row, board, spec.get("score_label") or "")
    rank = rank_value(row, board)
    prefix = spec.get("rank_prefix") or ""
    shown_rank = f"{prefix} {rank} 名" if prefix and rank else rank
    return {
        "rank": shown_rank or "",
        "name": name,
        "href": model_href(name),
        "score": score,
        "score_label": label or spec.get("score_label") or "",
    }


def _spec_for(board):
    page = str(board.get("page") or "")
    key = str(board.get("key") or "")
    known = BOARD_SPECS.get((page, key))
    if known:
        return dict(known)
    video_labels = dict(VIDEO_BOARD_ORDER)
    if page == "video":
        label = video_labels.get(key) or str(board.get("title") or key or "视频")
        return {
            "section": "video",
            "label": label,
            "title": str(board.get("title") or label),
            "n": 3,
            "score_label": "Arena 分数",
            "commentary": "",
        }
    coding_labels = dict(CODING_BOARD_ORDER)
    if page == "coding":
        label = coding_labels.get(key) or str(board.get("title") or key or "编程")
        return {
            "section": "coding",
            "label": label,
            "title": str(board.get("title") or label),
            "n": 3,
            "score_label": CODING_SCORE.get(key) or "",
            "commentary": "",
        }
    image_labels = dict(IMAGE_BOARD_ORDER)
    if page == "image":
        label = image_labels.get(key) or str(board.get("title") or key or "图像")
        return {
            "section": "image",
            "label": label,
            "title": str(board.get("title") or label),
            "n": 3,
            "score_label": IMAGE_SCORE.get(key) or "",
            "commentary": "",
        }
    section_id, _heading = PAGE_SECTION.get(page, (page or "other", PAGE_HEADING.get(page) or page or "其他榜"))
    return {
        "section": section_id,
        "label": str(board.get("title") or key or "这一榜"),
        "title": str(board.get("title") or key or "这一榜"),
        "n": 3,
        "score_label": "",
        "commentary": "这张表的分数只在这一页里比。",
    }


def _section_heading(section_id, boards):
    for page, (sid, heading) in PAGE_SECTION.items():
        if sid == section_id:
            return heading
    if section_id in PAGE_HEADING:
        return PAGE_HEADING[section_id]
    titles = []
    for board in boards:
        if str(board.get("page") or "") == section_id or _spec_for(board)["section"] == section_id:
            title = str(board.get("title") or "").strip()
            if title and title not in titles:
                titles.append(title)
    return PAGE_HEADING.get(section_id) or section_id or "其他榜"


def _stale_note(board):
    if not board.get("kept_previous"):
        return ""
    when = as_of(board)
    shown = column_time(when) if when else "上一份有效数据"
    return f"名次截至 {shown}。这次同步没有拿到新数据，下面仍是上一份有效名次。"


def _board_block(board, spec):
    rows = named_rows(board, spec.get("n") or 3)
    if not rows:
        return None
    entries = [_entry(board, row, spec) for row in rows]
    scores = [item["score"] for item in entries]
    missing = not any(scores)
    commentary = spec.get("commentary") or ""
    if missing:
        commentary = (commentary + "这张表没有可读的分数，这里不补分数。").strip()
    page = str(board.get("page") or "")
    key = str(board.get("key") or "")
    return {
        "page": page,
        "key": key,
        "label": spec.get("label") or "",
        "title": spec.get("title") or str(board.get("title") or key),
        "href": board_href(page, key),
        "entries": entries,
        "commentary": commentary,
        "stale": _stale_note(board),
        "complete_top": len(entries) >= 3,
    }


def _lead_for(section_id, blocks, boards):
    by_key = {(item["page"], item["key"]): item for item in blocks}
    if section_id == "chat":
        arena = by_key.get(("rank", "arena"))
        aa = by_key.get(("rank", "artificial-analysis"))
        live = by_key.get(("rank", "livebench"))
        bits = []
        if arena and aa and arena["entries"] and aa["entries"]:
            left = arena["entries"][0]["name"]
            right = aa["entries"][0]["name"]
            if left == right:
                bits.append(f"Arena 和智力指数的最前面都是 {left}。")
            else:
                bits.append(
                    f"同一批模型在不同榜上的顺序并不一样。Arena 最前面是 {left}，智力指数更靠前的是 {right}。"
                )
        if live and live["entries"] and not bits:
            bits.append("LiveBench 看的是会更换的长任务题目，和投票榜分开读。")
        return "".join(bits)
    if section_id == "open":
        aa_open = by_key.get(("open", "artificial-analysis"))
        aa = None
        closed = boards.get(("rank", "artificial-analysis")) or {}
        closed_rows = named_rows(closed, 1)
        if aa_open and aa_open["entries"] and closed_rows:
            open_score = aa_open["entries"][0].get("score") or ""
            closed_score, _label = score_value(closed_rows[0], closed, "智力指数")
            if open_score and closed_score:
                try:
                    opened = float(open_score)
                    shut = float(closed_score)
                except ValueError:
                    opened = shut = None
                if opened is not None:
                    if opened < shut:
                        aa = f"开放权重智力指数第一是 {open_score}，低于闭源第一的 {closed_score}。"
                    elif opened > shut:
                        aa = f"开放权重智力指数第一是 {open_score}，高于闭源第一的 {closed_score}。"
                    else:
                        aa = f"开放权重智力指数第一是 {open_score}，和闭源第一相同。"
        return aa or ""
    if section_id == "video":
        labels = [block.get("label") for block in blocks if block.get("label")]
        if len(labels) <= 1:
            return "这张表的名次只在视频生成这一页里比。"
        return "、".join(labels) + "各自是一张表，名次不并成一个视频总榜。"
    if section_id == "coding":
        labels = [block.get("label") for block in blocks if block.get("label")]
        if len(labels) <= 1:
            return "这张表的名次只在编程与 Agent 这一页里比。"
        return "、".join(labels) + "各自是一张表，名次不并成一个编程总榜。"
    if section_id == "image":
        labels = [block.get("label") for block in blocks if block.get("label")]
        if len(labels) <= 1:
            return "这张表的名次只在生图与修图这一页里比。"
        return "、".join(labels) + "各自是一张表，名次不并成一个生图总榜。"
    return ""


def _note_for(section_id):
    if section_id == "chat":
        return CHAT_NOTE
    if section_id == "open":
        return OPEN_NOTE
    if section_id == "video":
        return VIDEO_NOTE
    if section_id == "coding":
        return CODING_NOTE
    if section_id == "image":
        return IMAGE_NOTE
    return "这一栏的分数只在各自那张表里比，不能和其他榜换算。"


def _ordered_boards(data):
    boards = [b for b in data.get("boards") or [] if isinstance(b, dict)]
    by = board_map({"boards": boards})
    seen = set()
    ordered = []
    for key in KNOWN_ORDER:
        if key in by:
            ordered.append(by[key])
            seen.add(key)
    for key, _label in VIDEO_BOARD_ORDER:
        item = by.get(("video", key))
        if item is not None and ("video", key) not in seen:
            ordered.append(item)
            seen.add(("video", key))
    for key, _label in CODING_BOARD_ORDER:
        item = by.get(("coding", key))
        if item is not None and ("coding", key) not in seen:
            ordered.append(item)
            seen.add(("coding", key))
    for key, _label in IMAGE_BOARD_ORDER:
        item = by.get(("image", key))
        if item is not None and ("image", key) not in seen:
            ordered.append(item)
            seen.add(("image", key))
    extras = []
    for board in boards:
        key = (board.get("page"), board.get("key"))
        if key in seen:
            continue
        if "模型" not in (board.get("columns") or []):
            continue
        extras.append(board)
        seen.add(key)
    extras.sort(key=lambda b: (str(b.get("page") or ""), str(b.get("key") or "")))
    return ordered + extras


def _highlights(sections):
    bits = []
    blocks = []
    for section in sections:
        blocks.extend(section.get("boards") or [])
    by = {(b.get("page"), b.get("key")): b for b in blocks}

    def names(block, n=3):
        return [item["name"] for item in (block.get("entries") or [])[:n] if item.get("name")]

    arena = by.get(("rank", "arena"))
    if arena and names(arena):
        top = names(arena, 3)
        if len(top) >= 3 and all("Gemini 4" in name for name in top):
            bits.append("Arena 前三是 Gemini 4 系列")
        elif len(top) >= 3:
            bits.append("Arena 前三是 " + "、".join(top))
        else:
            bits.append("Arena 最靠前的是 " + top[0])
    aa = by.get(("rank", "artificial-analysis"))
    epoch = by.get(("rank", "epoch"))
    if aa and epoch and names(aa) and names(epoch):
        if names(aa)[0] == names(epoch)[0]:
            bits.append(f"智力指数和 Epoch 第一是 {names(aa)[0]}")
        else:
            bits.append(f"智力指数第一是 {names(aa)[0]}")
            bits.append(f"Epoch 第一是 {names(epoch)[0]}")
    elif aa and names(aa):
        bits.append(f"智力指数第一是 {names(aa)[0]}")
    elif epoch and names(epoch):
        bits.append(f"Epoch 第一是 {names(epoch)[0]}")
    live = by.get(("rank", "livebench"))
    if live and names(live):
        bits.append(f"LiveBench 综合第一是 {names(live)[0]}")
    open_aa = by.get(("open", "artificial-analysis"))
    open_arena = by.get(("open", "arena"))
    if open_aa and open_arena and names(open_aa) and names(open_arena):
        bits.append(f"开放权重最靠前的是 {names(open_aa)[0]} 和 {names(open_arena)[0]}")
    elif open_aa and names(open_aa):
        bits.append(f"开放权重智力指数最靠前的是 {names(open_aa)[0]}")
    elif open_arena and names(open_arena):
        bits.append(f"Arena 开源榜最靠前的是 {names(open_arena)[0]}")
    for block in blocks:
        if block.get("page") != "video" or not names(block):
            continue
        label = block.get("label") or "视频"
        bits.append(f"{label}最靠前的是 {names(block)[0]}")
    for block in blocks:
        if block.get("page") not in ("coding", "image") or not names(block):
            continue
        label = block.get("label") or block.get("title") or "这一榜"
        bits.append(f"{label}最靠前的是 {names(block)[0]}")
    known = {("rank", "arena"), ("rank", "artificial-analysis"), ("rank", "epoch"), ("rank", "livebench"),
             ("open", "artificial-analysis"), ("open", "arena")}
    for block in blocks:
        key = (block.get("page"), block.get("key"))
        if key in known or block.get("page") in ("video", "coding", "image") or not names(block):
            continue
        bits.append(f"{block.get('title') or block.get('label')}最靠前的是 {names(block)[0]}")
    return bits


def _paragraphs_from(post):
    """Plain archive paragraphs. The page renderer prefers sections."""
    lines = []
    intro = post.get("intro") or ""
    if intro:
        lines.append(intro)
    for section in post.get("sections") or []:
        heading = section.get("heading") or ""
        if heading:
            lines.append(heading)
        lead = section.get("lead") or ""
        if lead:
            lines.append(lead)
        for block in section.get("boards") or []:
            names = "、".join(item.get("name") or "" for item in block.get("entries") or [])
            scores = "、".join(item.get("score") or "" for item in block.get("entries") or [] if item.get("score"))
            title = block.get("title") or block.get("label") or ""
            bit = f"{title}：{names}。"
            if scores:
                bit += f"分数 {scores}。"
            if block.get("commentary"):
                bit += block["commentary"]
            lines.append(bit)
        if section.get("note"):
            lines.append(section["note"])
    return lines


def build_column(data, now):
    """Build this week's column from boards already on disk. None if there is too little to say."""
    year, week, _ = now.isocalendar()
    boards = board_map(data)
    grouped = {}
    section_boards = {}
    for board in _ordered_boards(data):
        spec = _spec_for(board)
        block = _board_block(board, spec)
        if not block:
            continue
        sid = spec["section"]
        grouped.setdefault(sid, []).append(block)
        section_boards.setdefault(sid, []).append(board)
    if not grouped:
        return None
    sections = []
    order = list(SECTION_ORDER) + [sid for sid in grouped if sid not in SECTION_ORDER]
    for sid in order:
        blocks = grouped.get(sid) or []
        if not blocks:
            continue
        sections.append({
            "id": sid,
            "heading": _section_heading(sid, section_boards.get(sid) or []),
            "lead": _lead_for(sid, blocks, boards),
            "boards": blocks,
            "note": _note_for(sid),
        })
    if not sections:
        return None
    synced = str(data.get("synced_at") or "")
    when = column_time(synced) if synced else ""
    if when:
        intro = (
            f"名次取自 {when} 的同步。"
            "「最靠前」指这些公开榜上的前列，不是下载量，也不是讨论热度。"
        )
    else:
        intro = "名次取自这次同步时站上已有的榜。「最靠前」指这些公开榜上的前列，不是下载量，也不是讨论热度。"
    if any(block.get("stale") for section in sections for block in section.get("boards") or []):
        intro += "标了截至时间的榜，用的是上一份有效名次。"
    highlights = _highlights(sections)
    summary = "。".join(highlights) + "。" if highlights else "根据站上已有名次整理本周靠前的模型。"
    post = {
        "slug": f"{year}-w{week:02d}",
        "title": f"{year}年第{week}周：现在最靠前的模型",
        "published": now.isoformat(timespec="seconds"),
        "synced_at": synced,
        "summary": summary,
        "intro": intro,
        "highlights": highlights,
        "sections": sections,
    }
    post["paragraphs"] = _paragraphs_from(post)
    return post


def _time_html(value):
    raw = str(value or "").strip()
    if not raw:
        return ""
    shown = column_time(raw)
    stamp = machine_datetime(raw)
    if not stamp:
        return escape(shown)
    return f'<time datetime="{escape(stamp)}">{escape(shown)}</time>'


def only_internal_anchors(fragment):
    """Drop anchors that are not site paths. Keep the visible text."""
    def repl(match):
        href = match.group(1)
        inner = match.group(2)
        if href.startswith("/") and not href.startswith("//") and "://" not in href and "\\" not in href:
            return f'<a href="{escape(href, quote=True)}">{inner}</a>'
        return inner
    return _ANCHOR.sub(repl, str(fragment or ""))


def _split_anchors(fragment):
    parts = []
    for match in _ANCHOR.finditer(fragment or ""):
        href = internal_href(match.group(1)) or (
            match.group(1) if match.group(1).startswith("/") and "://" not in match.group(1) else ""
        )
        name = html.unescape(re.sub(r"<[^>]+>", "", match.group(2))).strip()
        if name:
            parts.append({"name": name, "href": href, "html": match.group(0) if href else escape(name)})
    return parts


def _entries_from_names(names, scores, score_label, ranks=None):
    entries = []
    for index, item in enumerate(names):
        score = scores[index] if index < len(scores) else ""
        rank = ""
        if ranks and index < len(ranks):
            rank = ranks[index]
        elif ranks is None:
            rank = str(index + 1)
        entries.append({
            "rank": rank,
            "name": item["name"],
            "href": item.get("href") or "",
            "score": score,
            "score_label": score_label if score else "",
        })
    return entries


def _scores(text):
    return [part.strip() for part in str(text or "").split("、") if part.strip()]


def _legacy_block(title, href, label, entries, commentary="", stale=""):
    return {
        "page": "",
        "key": "",
        "label": label,
        "title": title,
        "href": href,
        "entries": entries,
        "commentary": commentary,
        "stale": stale,
        "complete_top": len(entries) >= 3,
        "title_html": "",
    }


def _parse_legacy_paragraph(paragraph):
    """Turn one stored paragraph into a board block, a lead, or leftover prose."""
    text = str(paragraph or "").strip()
    if not text:
        return None
    plain = re.sub(r"<[^>]+>", "", text)

    arena = re.fullmatch(
        r'人类盲测的 (<a href="/rank/arena">[^<]+</a>) (前三|目前站上能读到的最前面)是 (.+?)。'
        r'(?:分数分别是 ([^。]+)。)?'
        r'(这张榜靠匿名投票，名次说明的是人们更常把哪一个判成更好的回答。)?',
        text,
    )
    if arena:
        names = _split_anchors(arena.group(3))
        scores = _scores(arena.group(4))
        commentary = arena.group(5) or ""
        if arena.group(2) != "前三":
            commentary = ("目前站上能读到的最前面是这些名字。" + commentary).strip()
        return ("board", "chat", _legacy_block(
            "Arena 总榜", "/rank/arena", "人类盲测",
            _entries_from_names(names, scores, "Arena 分数"),
            commentary,
        ))

    video = re.fullmatch(
        r'(文生视频|图生视频|视频编辑|.+?)的 (<a href="(/video/[^"]+)">[^<]+</a>) '
        r'(前三|目前站上能读到的最前面)是 (.+?)。'
        r'(?:Arena 分数分别是 ([^。]+)。|Arena 分数 ([^。]+)。)?'
        r'(这张表没有可读的 Arena 分数，这里不补分数。)?'
        r'(?:' + re.escape(LEGACY_VIDEO_NOTE) + r'|' + re.escape(VIDEO_NOTE) + r')?',
        text,
    )
    if video and video.group(3).startswith("/video/"):
        names = _split_anchors(video.group(5))
        scores = _scores(video.group(6) or video.group(7) or "")
        commentary = video.group(8) or ""
        title = html.unescape(re.sub(r"<[^>]+>", "", video.group(2)))
        return ("board", "video", _legacy_block(
            title, video.group(3), video.group(1),
            _entries_from_names(names, scores, "Arena 分数"),
            commentary,
        ))

    if text.startswith("综合智力指数的 ") or text.startswith("Epoch 能力指数") or "目前站上能读到的最前面是" in plain and (
        "Artificial Analysis" in plain or "Epoch" in plain
    ):
        return ("indices", "chat", text)

    if plain.startswith("同一批模型在不同榜上的顺序并不一样") or plain.startswith("LiveBench"):
        return ("lead", "chat", text)

    if plain.startswith("开放权重里"):
        return ("open", "open", text)

    if plain.startswith("这一期看的是") or plain.startswith("名次取自"):
        return ("intro", "", humanize_stamps(text))

    return ("prose", "", text)


def _parse_indices(text):
    blocks = []
    lead_bits = []
    aa = re.search(
        r'综合智力指数的 (<a href="/rank/artificial-analysis">[^<]+</a>) 第一是 (<a href="[^"]+">[^<]+</a>)，指数 ([^。]+)。'
        r'第二、第三是 (.+?)。',
        text,
    )
    if aa:
        names = _split_anchors(aa.group(2)) + _split_anchors(aa.group(4))
        scores = [aa.group(3).strip()]
        # Second and third scores were not written in the old sentence. Leave them blank.
        blocks.append(_legacy_block(
            "Artificial Analysis", "/rank/artificial-analysis", "智力指数",
            _entries_from_names(names, scores, "智力指数"),
            "按智力指数排序。速度和价格不决定这里的名次。",
        ))
    else:
        aa_short = re.search(
            r'综合智力指数的 (<a href="/rank/artificial-analysis">[^<]+</a>) 目前站上能读到的最前面是 (.+?)(?:。|$)',
            text,
        )
        if aa_short:
            names = _split_anchors(aa_short.group(2))
            blocks.append(_legacy_block(
                "Artificial Analysis", "/rank/artificial-analysis", "智力指数",
                _entries_from_names(names, [], "智力指数"),
                "目前站上能读到的最前面是这些名字。",
            ))
    epoch = re.search(
        r'(<a href="/rank/epoch">[^<]+</a>) 第一(?:也)?是 (<a href="[^"]+">[^<]+</a>)（([^）]+)），'
        r'紧随的是 (<a href="[^"]+">[^<]+</a>)（([^）]+)）。'
        r'(两者的分数区间有重叠，名次差不要看成绝对差距。)?',
        text,
    )
    if epoch:
        names = _split_anchors(epoch.group(2)) + _split_anchors(epoch.group(4))
        scores = [epoch.group(3).strip(), epoch.group(5).strip()]
        blocks.append(_legacy_block(
            "Epoch 能力指数", "/rank/epoch", "能力指数",
            _entries_from_names(names, scores, "ECI"),
            epoch.group(6) or "点估计旁边有区间。区间重叠时，名次差不要看成已经拉开的差距。",
        ))
    else:
        epoch_short = re.search(
            r'(?:<a href="/rank/epoch">[^<]+</a>|Epoch 能力指数) 目前站上能读到的最前面是 (.+?)(?:。|$)',
            text,
        )
        if epoch_short:
            names = _split_anchors(epoch_short.group(1))
            blocks.append(_legacy_block(
                "Epoch 能力指数", "/rank/epoch", "能力指数",
                _entries_from_names(names, [], "ECI"),
                "",
            ))
    if "Epoch" in text and not any(block.get("href") == "/rank/epoch" for block in blocks):
        return [], [text]
    if "Artificial Analysis" in text and not any(block.get("href") == "/rank/artificial-analysis" for block in blocks):
        return [], [text]
    if not blocks:
        lead_bits.append(text)
    return blocks, lead_bits


def _parse_livebench(text):
    match = re.search(
        r'(<a href="/rank/livebench">[^<]+</a>) 综合第一是 (<a href="[^"]+">[^<]+</a>)，综合分 ([^。]+)。'
        r'(这张榜会换题目，用来看长任务，不和投票榜混成一件事。)?',
        text,
    )
    lead = text
    block = None
    if match:
        names = _split_anchors(match.group(2))
        block = _legacy_block(
            "LiveBench", "/rank/livebench", "长任务综合分",
            _entries_from_names(names, [match.group(3).strip()], "综合分", ranks=["1"]),
            match.group(4) or "这张榜会换题目，用来看长任务，不和投票榜混成一件事。",
        )
        lead = (text[:match.start()] + text[match.end():]).strip()
    return block, lead


def _parse_open(text):
    blocks = []
    leftover = []
    aa = re.search(
        r'(<a href="/open/artificial-analysis">[^<]+</a>) 第一是 (<a href="[^"]+">[^<]+</a>)，指数 ([^，。]+)'
        r'(?:，低于闭源第一的 ([^。]+))?。'
        r'(?:后面是 (.+?)。)?',
        text,
    )
    if aa:
        names = _split_anchors(aa.group(2)) + _split_anchors(aa.group(5) or "")
        scores = [aa.group(3).strip()]
        commentary = "只留开放权重，并按智力指数重排。"
        if aa.group(4):
            commentary = f"指数 {aa.group(3).strip()}，低于闭源第一的 {aa.group(4).strip()}。" + commentary
        blocks.append(_legacy_block(
            "Artificial Analysis 开源榜", "/open/artificial-analysis", "开放权重智力指数",
            _entries_from_names(names, scores, "智力指数"),
            commentary,
        ))
    arena = re.search(
        r'(<a href="/open/arena">[^<]+</a>) 上最靠前的是 (<a href="[^"]+">[^<]+</a>)，总榜第 ([^ ]+) 名，分数 ([^。]+)。',
        text,
    )
    if arena:
        names = _split_anchors(arena.group(2))
        blocks.append(_legacy_block(
            "Arena 开源榜", "/open/arena", "开放权重盲测",
            _entries_from_names(names, [arena.group(4).strip()], "Arena 分数", ranks=[f"总榜第 {arena.group(3).strip()} 名"]),
            "这一页的名次是总榜原名次，空号是去掉的闭源模型。",
        ))
    if "Artificial Analysis 开源榜" in text and not any(block.get("href") == "/open/artificial-analysis" for block in blocks):
        return [], [text]
    if "Arena 开源榜" in text and not any(block.get("href") == "/open/arena" for block in blocks):
        return [], [text]
    if not blocks:
        leftover.append(text)
    return blocks, leftover


def _highlights_from_summary(summary):
    text = str(summary or "").strip()
    if not text:
        return []
    bits = []
    for part in text.split("。"):
        piece = part.strip()
        if not piece:
            continue
        if "最靠前的是" in piece and "，" in piece and piece.count("最靠前的是") > 1:
            bits.extend(item.strip() for item in piece.split("，") if item.strip())
        else:
            bits.append(piece)
    return bits


def present_legacy(post):
    """Rebuild a readable column view from a paragraph-only post. Facts stay as written."""
    paragraphs = [humanize_stamps(str(item)) for item in (post.get("paragraphs") or [])]
    intro = ""
    leftover = []
    grouped = {sid: {"lead": [], "boards": [], "prose": []} for sid in SECTION_ORDER}
    extra = {}
    saw_video_note = False
    for paragraph in paragraphs:
        if LEGACY_VIDEO_NOTE in paragraph or VIDEO_NOTE in paragraph:
            saw_video_note = True
            paragraph = paragraph.replace(LEGACY_VIDEO_NOTE, "").replace(VIDEO_NOTE, "").strip()
        parsed = _parse_legacy_paragraph(paragraph)
        if not parsed:
            continue
        kind, sid, payload = parsed
        if kind == "intro":
            intro = payload
            continue
        if kind == "board":
            grouped.setdefault(sid, {"lead": [], "boards": [], "prose": []})
            grouped[sid]["boards"].append(payload)
            continue
        if kind == "indices":
            blocks, bits = _parse_indices(payload)
            grouped["chat"]["boards"].extend(blocks)
            grouped["chat"]["lead"].extend(bits)
            continue
        if kind == "lead":
            block, lead = _parse_livebench(payload)
            if block:
                grouped["chat"]["boards"].append(block)
            if lead:
                grouped["chat"]["lead"].append(lead)
            continue
        if kind == "open":
            blocks, bits = _parse_open(payload)
            grouped["open"]["boards"].extend(blocks)
            grouped["open"]["prose"].extend(bits)
            continue
        leftover.append(payload)
    sections = []
    for sid in list(SECTION_ORDER) + [key for key in grouped if key not in SECTION_ORDER]:
        bucket = grouped.get(sid) or {}
        boards = bucket.get("boards") or []
        prose = bucket.get("prose") or []
        lead = "".join(bucket.get("lead") or [])
        if not boards and not prose and not lead:
            continue
        note = ""
        if sid == "video" and (saw_video_note or boards):
            note = VIDEO_NOTE
        elif sid == "chat" and boards:
            note = CHAT_NOTE
        elif sid == "open" and boards:
            note = OPEN_NOTE
        sections.append({
            "id": sid,
            "heading": {
                "chat": "综合对话与能力指数",
                "open": "开放权重",
                "video": "视频生成",
                "coding": "编程与 Agent",
                "image": "生图与修图",
            }.get(sid, sid),
            "lead": lead,
            "boards": boards,
            "note": note,
            "prose": prose,
        })
    highlights = list(post.get("highlights") or []) or _highlights_from_summary(post.get("summary") or "")
    return {
        "intro": intro,
        "highlights": highlights,
        "sections": sections,
        "leftover": leftover,
        "synced_at": post.get("synced_at") or "",
    }


def _render_entries(entries):
    if not entries:
        return ""
    rows = []
    for item in entries:
        name = escape(str(item.get("name") or ""))
        href = internal_href(item.get("href") or "")
        if not href:
            raw = str(item.get("href") or "")
            if raw.startswith("/") and not raw.startswith("//") and "://" not in raw:
                href = raw
        name_html = f'<a href="{escape(href)}">{name}</a>' if href and name else name
        rank = escape(str(item.get("rank") or ""))
        score = str(item.get("score") or "").strip()
        label = escape(str(item.get("score_label") or ""))
        score_html = f'<span class="score">{escape(score)}</span>' if score else ""
        rows.append(
            "<li>"
            f'<span class="place">{rank}</span>'
            f'<span class="who">{name_html}</span>'
            f"{score_html}"
            "</li>"
        )
    return f'<ol class="ranks">{"".join(rows)}</ol>'


def _render_board(block):
    title = escape(str(block.get("title") or block.get("label") or ""))
    href = internal_href(block.get("href") or "")
    if not href:
        raw = str(block.get("href") or "")
        if raw.startswith("/") and not raw.startswith("//") and "://" not in raw:
            href = raw
    title_html = f'<a href="{escape(href)}">{title}</a>' if href and title else title
    label = str(block.get("label") or "").strip()
    score_label = ""
    for item in block.get("entries") or []:
        if item.get("score") and item.get("score_label"):
            score_label = str(item.get("score_label") or "").strip()
            break
    title_text = str(block.get("title") or "")
    bits = []
    if label and label not in title_text:
        bits.append(label)
    if score_label and score_label not in title_text and not any(score_label in bit for bit in bits):
        bits.append(score_label)
    label_html = f'<span class="muted">{escape(" · ".join(bits))}</span>' if bits else ""
    stale = str(block.get("stale") or "").strip()
    stale_html = f'<p class="stale">{escape(humanize_stamps(stale))}</p>' if stale else ""
    commentary = str(block.get("commentary") or "").strip()
    commentary_html = f'<p class="aside">{escape(commentary)}</p>' if commentary else ""
    return (
        '<div class="rank-block">'
        f"<h3>{title_html}{label_html}</h3>"
        f"{stale_html}"
        f"{_render_entries(block.get('entries') or [])}"
        f"{commentary_html}"
        "</div>"
    )


def _render_lead(lead):
    text = str(lead or "").strip()
    if not text:
        return ""
    if "<" in text:
        return f'<p class="take">{only_internal_anchors(humanize_stamps(text))}</p>'
    return f'<p class="take">{escape(text)}</p>'


def render_column(post):
    """Article HTML for a stored column. Structured posts and older paragraph posts both work."""
    post = post or {}
    if post.get("sections"):
        view = {
            "intro": post.get("intro") or "",
            "highlights": list(post.get("highlights") or []) or _highlights_from_summary(post.get("summary") or ""),
            "sections": post.get("sections") or [],
            "leftover": [],
            "synced_at": post.get("synced_at") or "",
        }
    else:
        view = present_legacy(post)
    published = str(post.get("published") or "").strip()
    synced = str(view.get("synced_at") or post.get("synced_at") or "").strip()
    meta_bits = []
    if published:
        meta_bits.append("定稿 " + _time_html(published))
    if synced and synced != published:
        meta_bits.append("名次同步 " + _time_html(synced))
    meta = f'<p class="column-meta">{" · ".join(meta_bits)}</p>' if meta_bits else ""
    intro = str(view.get("intro") or "").strip()
    intro_html = ""
    if intro:
        if "<" in intro:
            intro_html = f'<p class="column-intro">{only_internal_anchors(humanize_stamps(intro))}</p>'
        else:
            intro_html = f'<p class="column-intro">{escape(humanize_stamps(intro))}</p>'
    highlights = [str(item).strip() for item in (view.get("highlights") or []) if str(item).strip()]
    takeaway = ""
    if highlights:
        items = "".join(f"<li>{escape(humanize_stamps(item))}</li>" for item in highlights)
        takeaway = f'<aside class="takeaway"><h2>本期速览</h2><ul>{items}</ul></aside>'
    sections_html = []
    for section in view.get("sections") or []:
        heading = escape(str(section.get("heading") or ""))
        boards = "".join(_render_board(block) for block in section.get("boards") or [])
        prose = "".join(
            f'<p>{only_internal_anchors(humanize_stamps(item))}</p>'
            for item in section.get("prose") or []
            if str(item).strip()
        )
        note = str(section.get("note") or "").strip()
        note_html = f'<p class="method">{escape(note)}</p>' if note else ""
        sections_html.append(
            '<section class="column-section">'
            f"<h2>{heading}</h2>"
            f"{_render_lead(section.get('lead') or '')}"
            f"{boards}{prose}{note_html}"
            "</section>"
        )
    leftover = "".join(
        f'<p>{only_internal_anchors(humanize_stamps(item))}</p>'
        for item in view.get("leftover") or []
        if str(item).strip()
    )
    note = ""
    if published:
        note = (
            f'<p class="muted column-foot">这一期定稿于 {escape(column_time(published))}。'
            "之后每天中午的同步不会回改这篇文章；当天之后的名次以各榜页为准。</p>"
        )
    return (
        '<article class="column">'
        f"{meta}{intro_html}{takeaway}{''.join(sections_html)}{leftover}{note}"
        '<p class="muted"><a href="/blog">全部专栏</a></p>'
        "</article>"
    )
