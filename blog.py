#!/usr/bin/env python3
"""Write this week's column from the rankings already on disk. No invented scores."""

import html
import json
import re
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import SITE, acquire_lock, model_slug, submit_indexnow
from editorial import CODING_BOARD_ORDER, IMAGE_BOARD_ORDER, VIDEO_BOARD_ORDER

DATA = Path("/var/lib/llm-rank/boards.json")
POSTS = DATA.parent / "posts"
SH = timezone(timedelta(hours=8))


def link_model(name):
    return f'<a href="/model/{html.escape(model_slug(name))}">{html.escape(name)}</a>'


def link_board(page, key, label):
    return f'<a href="/{html.escape(page)}/{html.escape(key)}">{html.escape(label)}</a>'


def board_map(data):
    return {(b.get("page"), b.get("key")): b for b in data.get("boards") or []}


def tops(board, n=3):
    cols = board.get("columns") or []
    if "模型" not in cols:
        return []
    at = cols.index("模型")
    out = []
    for row in (board.get("rows") or [])[:n]:
        if at < len(row):
            out.append(row)
    return out


def cell(row, index):
    return row[index] if index < len(row) else ""


def model_name(row, board=None):
    if board:
        cols = board.get("columns") or []
        if "模型" in cols:
            return cell(row, cols.index("模型"))
    return cell(row, 1)


def as_of(board):
    return board.get("rows_at") or board.get("fetched_at") or ""


def cell_named(row, board, column):
    cols = list((board or {}).get("columns") or [])
    if column not in cols:
        return None
    index = cols.index(column)
    if index >= len(row):
        return None
    return row[index]


def video_paragraph(board, label):
    """One paragraph from a video board already on disk. Empty when it has no names."""
    if not board:
        return ""
    named = []
    for row in tops(board, 3):
        if str(model_name(row, board)).strip():
            named.append(row)
    if not named:
        return ""
    title = str(board.get("title") or label)
    linked = link_board(board.get("page") or "video", board.get("key") or "", title)
    who = "、".join(link_model(model_name(row, board)) for row in named)
    scores = [cell_named(row, board, "Arena 分数") for row in named]
    have_scores = all(score not in (None, "") for score in scores)
    kind = html.escape(label)
    note = "这是人类匿名对比视频后的分数，只在这一张表里比，不能和聊天盲测的分数换算。"
    if have_scores and len(named) >= 3:
        shown = "、".join(html.escape(str(score)) for score in scores)
        return f"{kind}的 {linked} 前三是 {who}。Arena 分数分别是 {shown}。{note}"
    if have_scores and len(named) == 1:
        return (
            f"{kind}的 {linked} 目前站上能读到的最前面是 {who}，"
            f"Arena 分数 {html.escape(str(scores[0]))}。{note}"
        )
    if have_scores:
        shown = "、".join(html.escape(str(score)) for score in scores)
        return f"{kind}的 {linked} 目前站上能读到的最前面是 {who}。Arena 分数分别是 {shown}。{note}"
    return f"{kind}的 {linked} 目前站上能读到的最前面是 {who}。这张表没有可读的 Arena 分数，这里不补分数。"


def specialty_paragraph(board, label, score_column, note):
    """One paragraph from a coding or image board already on disk."""
    if not board:
        return ""
    named = []
    for row in tops(board, 3):
        if str(model_name(row, board)).strip():
            named.append(row)
    if not named:
        return ""
    title = str(board.get("title") or label)
    linked = link_board(board.get("page") or "", board.get("key") or "", title)
    who = "、".join(link_model(model_name(row, board)) for row in named)
    scores = [cell_named(row, board, score_column) for row in named]
    have_scores = all(score not in (None, "") for score in scores)
    kind = html.escape(label)
    if have_scores and len(named) >= 3:
        shown = "、".join(html.escape(str(score)) for score in scores)
        return f"{kind}的 {linked} 前三是 {who}。{html.escape(score_column)}分别是 {shown}。{note}"
    if have_scores and len(named) == 1:
        return (
            f"{kind}的 {linked} 目前站上能读到的最前面是 {who}，"
            f"{html.escape(score_column)} {html.escape(str(scores[0]))}。{note}"
        )
    if have_scores:
        shown = "、".join(html.escape(str(score)) for score in scores)
        return f"{kind}的 {linked} 目前站上能读到的最前面是 {who}。{html.escape(score_column)}分别是 {shown}。{note}"
    return f"{kind}的 {linked} 目前站上能读到的最前面是 {who}。这张表没有可读的主分，这里不补分数。"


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


def write_post():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    now = datetime.now(SH)
    year, week, _ = now.isocalendar()
    slug = f"{year}-w{week:02d}"
    POSTS.mkdir(parents=True, exist_ok=True)
    path = POSTS / f"{slug}.json"
    if path.exists():
        print(f"exists {slug}", flush=True)
        return
    boards = board_map(data)
    arena = boards.get(("rank", "arena")) or {}
    aa = boards.get(("rank", "artificial-analysis")) or {}
    live = boards.get(("rank", "livebench")) or {}
    epoch = boards.get(("rank", "epoch")) or {}
    open_aa = boards.get(("open", "artificial-analysis")) or {}
    open_arena = boards.get(("open", "arena")) or {}
    arena_top = tops(arena)
    aa_top = tops(aa)
    live_top = tops(live, 1)
    epoch_top = tops(epoch, 2)
    open_aa_top = tops(open_aa, 3)
    open_arena_top = tops(open_arena, 1)
    synced = data.get("synced_at") or ""

    def names(rows, board=None):
        return "、".join(link_model(model_name(row, board)) for row in rows)

    stale = []
    stale_boards = [
        ("Arena 总榜", arena),
        ("Artificial Analysis", aa),
        ("LiveBench", live),
        ("Epoch 能力指数", epoch),
        ("Artificial Analysis 开源榜", open_aa),
        ("Arena 开源榜", open_arena),
    ]
    for key, label in VIDEO_BOARD_ORDER:
        video_board = boards.get(("video", key)) or {}
        if video_board:
            stale_boards.append((f"Arena {label}", video_board))
    for key, label in CODING_BOARD_ORDER:
        coding_board = boards.get(("coding", key)) or {}
        if coding_board:
            stale_boards.append((label, coding_board))
    for key, label in IMAGE_BOARD_ORDER:
        image_board = boards.get(("image", key)) or {}
        if image_board:
            stale_boards.append((label, image_board))
    for label, board in stale_boards:
        if board.get("kept_previous"):
            when = as_of(board) or "上一份有效数据"
            stale.append(f"{label}的名次截至 {html.escape(str(when))}")

    intro = (
        f"这一期看的是 {html.escape(synced)} 这次同步时站上已有的名次。"
        "这里说的「最火」，指这些公开榜上最靠前，不是下载量，也不是讨论热度。"
    )
    if stale:
        intro += (
            "其中" + "、".join(stale) +
            "，本次同步没有拿到新数据。下面按仍保留的上一份有效名次来写，不是这一次新拉到的结果。"
        )
    paragraphs = [intro]

    if len(arena_top) >= 3:
        a1, a2, a3 = arena_top
        paragraphs.append(
            f"人类盲测的 {link_board('rank', 'arena', 'Arena 总榜')} 前三是 {names(arena_top, arena)}。"
            f"分数分别是 {html.escape(str(cell(a1, 4)))}、{html.escape(str(cell(a2, 4)))}、{html.escape(str(cell(a3, 4)))}。"
            "这张榜靠匿名投票，名次说明的是人们更常把哪一个判成更好的回答。"
        )
    elif arena_top:
        paragraphs.append(
            f"人类盲测的 {link_board('rank', 'arena', 'Arena 总榜')} 目前站上能读到的最前面是 {names(arena_top, arena)}。"
            "这张榜靠匿名投票，名次说明的是人们更常把哪一个判成更好的回答。"
        )

    if len(aa_top) >= 3 and len(epoch_top) >= 2:
        i1, i2 = epoch_top
        aa_first = model_name(aa_top[0], aa)
        ep_first = model_name(i1, epoch)
        epoch_lead = (
            f"{link_board('rank', 'epoch', 'Epoch 能力指数')} 第一也是 {link_model(ep_first)}"
            if aa_first == ep_first
            else f"{link_board('rank', 'epoch', 'Epoch 能力指数')} 第一是 {link_model(ep_first)}"
        )
        paragraphs.append(
            f"综合智力指数的 {link_board('rank', 'artificial-analysis', 'Artificial Analysis')} 第一是 {link_model(aa_first)}，"
            f"指数 {html.escape(str(cell(aa_top[0], 4)))}。第二、第三是 {names(aa_top[1:], aa)}。"
            f"{epoch_lead}（{html.escape(str(cell(i1, 3)))}），"
            f"紧随的是 {link_model(model_name(i2, epoch))}（{html.escape(str(cell(i2, 3)))}）。两者的分数区间有重叠，名次差不要看成绝对差距。"
        )
    elif len(aa_top) >= 3:
        paragraphs.append(
            f"综合智力指数的 {link_board('rank', 'artificial-analysis', 'Artificial Analysis')} 第一是 {link_model(model_name(aa_top[0], aa))}，"
            f"指数 {html.escape(str(cell(aa_top[0], 4)))}。第二、第三是 {names(aa_top[1:], aa)}。"
        )
    elif len(epoch_top) >= 2:
        i1, i2 = epoch_top
        paragraphs.append(
            f"{link_board('rank', 'epoch', 'Epoch 能力指数')} 第一是 {link_model(model_name(i1, epoch))}（{html.escape(str(cell(i1, 3)))}），"
            f"紧随的是 {link_model(model_name(i2, epoch))}（{html.escape(str(cell(i2, 3)))}）。两者的分数区间有重叠，名次差不要看成绝对差距。"
        )
    elif aa_top or epoch_top:
        bits = []
        if aa_top:
            bits.append(
                f"综合智力指数的 {link_board('rank', 'artificial-analysis', 'Artificial Analysis')} 目前站上能读到的最前面是 {names(aa_top, aa)}"
            )
        if epoch_top:
            bits.append(
                f"{link_board('rank', 'epoch', 'Epoch 能力指数')} 目前站上能读到的最前面是 {names(epoch_top, epoch)}"
            )
        paragraphs.append("。".join(bits) + "。")

    if len(arena_top) >= 1 and len(aa_top) >= 1 and len(live_top) >= 1:
        paragraphs.append(
            f"同一批模型在不同榜上的顺序并不一样。Arena 最前面是 {link_model(model_name(arena_top[0], arena))}，智力指数和能力指数更靠前的是 {link_model(model_name(aa_top[0], aa))}。"
            f"{link_board('rank', 'livebench', 'LiveBench')} 综合第一是 {link_model(model_name(live_top[0], live))}，综合分 {html.escape(str(cell(live_top[0], 2)))}。这张榜会换题目，用来看长任务，不和投票榜混成一件事。"
        )
    elif live_top:
        paragraphs.append(
            f"{link_board('rank', 'livebench', 'LiveBench')} 综合第一是 {link_model(model_name(live_top[0], live))}，综合分 {html.escape(str(cell(live_top[0], 2)))}。这张榜会换题目，用来看长任务，不和投票榜混成一件事。"
        )

    if len(open_aa_top) >= 3 and len(aa_top) >= 1 and len(open_arena_top) >= 1:
        o1 = open_arena_top[0]
        paragraphs.append(
            f"开放权重里，{link_board('open', 'artificial-analysis', 'Artificial Analysis 开源榜')} 第一是 {link_model(model_name(open_aa_top[0], open_aa))}，"
            f"指数 {html.escape(str(cell(open_aa_top[0], 4)))}，低于闭源第一的 {html.escape(str(cell(aa_top[0], 4)))}。"
            f"后面是 {names(open_aa_top[1:], open_aa)}。"
            f"{link_board('open', 'arena', 'Arena 开源榜')} 上最靠前的是 {link_model(model_name(o1, open_arena))}，总榜第 {html.escape(str(o1[0]))} 名，分数 {html.escape(str(cell(o1, 4)))}。"
            "这一页的名次是总榜原名次，空号是去掉的闭源模型。"
        )
    else:
        bits = []
        if open_aa_top:
            bits.append(
                f"{link_board('open', 'artificial-analysis', 'Artificial Analysis 开源榜')} 最靠前的是 {names(open_aa_top, open_aa)}"
            )
        if open_arena_top:
            o1 = open_arena_top[0]
            bits.append(
                f"{link_board('open', 'arena', 'Arena 开源榜')} 上最靠前的是 {link_model(model_name(o1, open_arena))}，总榜第 {html.escape(str(o1[0]))} 名，分数 {html.escape(str(cell(o1, 4)))}"
            )
        if bits:
            extra = "这一页的名次是总榜原名次，空号是去掉的闭源模型。" if open_arena_top else ""
            paragraphs.append("开放权重里，" + "。".join(bits) + "。" + extra)

    for key, label in VIDEO_BOARD_ORDER:
        paragraph = video_paragraph(boards.get(("video", key)) or {}, label)
        if paragraph:
            paragraphs.append(paragraph)
    for key, label in CODING_BOARD_ORDER:
        paragraph = specialty_paragraph(
            boards.get(("coding", key)) or {},
            label,
            CODING_SCORE.get(key) or "主分",
            "这张表的分数只在这一页里比，不能和聊天盲测的分数换算。",
        )
        if paragraph:
            paragraphs.append(paragraph)
    for key, label in IMAGE_BOARD_ORDER:
        paragraph = specialty_paragraph(
            boards.get(("image", key)) or {},
            label,
            IMAGE_SCORE.get(key) or "主分",
            "这张表的分数只在这一页里比，不能和聊天盲测或视频生成的分数换算。",
        )
        if paragraph:
            paragraphs.append(paragraph)

    if len(paragraphs) < 2:
        print("skip: not enough rankings on disk to write a column", flush=True)
        return

    summary_bits = []
    if len(arena_top) >= 3:
        if all("Gemini 4" in str(model_name(row, arena)) for row in arena_top[:3]):
            summary_bits.append("Arena 前三是 Gemini 4 系列")
        else:
            summary_bits.append("Arena 前三是 " + "、".join(str(model_name(row, arena)) for row in arena_top[:3]))
    elif arena_top:
        summary_bits.append(f"Arena 最靠前的是 {model_name(arena_top[0], arena)}")
    if aa_top and epoch_top:
        aa_name = model_name(aa_top[0], aa)
        ep_name = model_name(epoch_top[0], epoch)
        if aa_name == ep_name:
            summary_bits.append(f"智力指数和 Epoch 第一是 {aa_name}")
        else:
            summary_bits.append(f"智力指数第一是 {aa_name}")
            summary_bits.append(f"Epoch 第一是 {ep_name}")
    elif aa_top:
        summary_bits.append(f"智力指数第一是 {model_name(aa_top[0], aa)}")
    elif epoch_top:
        summary_bits.append(f"Epoch 第一是 {model_name(epoch_top[0], epoch)}")
    if open_aa_top and open_arena_top:
        summary_bits.append(
            f"开放权重最靠前的是 {model_name(open_aa_top[0], open_aa)} 和 {model_name(open_arena_top[0], open_arena)}"
        )
    elif open_aa_top:
        summary_bits.append(f"开放权重智力指数最靠前的是 {model_name(open_aa_top[0], open_aa)}")
    elif open_arena_top:
        summary_bits.append(f"Arena 开源榜最靠前的是 {model_name(open_arena_top[0], open_arena)}")
    video_summary = []
    for key, label in VIDEO_BOARD_ORDER:
        video_board = boards.get(("video", key)) or {}
        video_top = tops(video_board, 1)
        if not video_top or not str(model_name(video_top[0], video_board)).strip():
            continue
        video_summary.append(f"{label}最靠前的是 {model_name(video_top[0], video_board)}")
    if video_summary:
        summary_bits.append("，".join(video_summary))
    summary = "。".join(summary_bits) + "。" if summary_bits else "根据站上已有名次整理本周靠前的模型。"

    post = {
        "slug": slug,
        "title": f"{year}年第{week}周：现在最靠前的模型",
        "published": now.isoformat(timespec="seconds"),
        "summary": summary,
        "paragraphs": paragraphs,
    }
    (POSTS / f"{slug}.json").write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    index_path = POSTS / "index.json"
    index = []
    if index_path.exists():
        index = json.loads(index_path.read_text(encoding="utf-8"))
    index = [item for item in index if item.get("slug") != slug]
    index.insert(0, {"slug": slug, "title": post["title"], "published": post["published"], "summary": summary})
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {slug}", flush=True)
    _ok, detail = submit_indexnow([
        f"{SITE}/blog/{slug}",
        SITE + "/blog",
        SITE + "/feed.xml",
        SITE + "/",
    ])
    print(f"indexnow {detail}", flush=True)


if __name__ == "__main__":
    now = datetime.now(SH)
    print(f"===== blog start {now.strftime('%a %b %d %H:%M:%S')} CST {now.year} =====", flush=True)
    lock = acquire_lock()
    try:
        write_post()
    except SystemExit:
        raise
    except Exception:
        print("blog failed", flush=True)
        traceback.print_exc()
        raise
    finally:
        lock.close()
