#!/usr/bin/env python3
"""Editorial copy stays specific, uses only fixture rows, and does not link source boards."""

import importlib
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

editorial = importlib.import_module("editorial")

SOURCE_HOSTS = (
    "arena.ai",
    "artificialanalysis.ai",
    "huggingface.co",
    "livebench.ai",
    "epoch.ai",
    "theopenweights.com",
    "benchlm.ai",
    "onyx.app",
    "opencompass.org.cn",
    "cdn.opencompass.org.cn",
)

ARENA_COLS = ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"]
LIVE_COLS = ["排名", "模型", "综合", "长程智能体", "推理", "编程", "浏览器", "数据分析", "研究", "设计"]
HF_COLS = ["排名", "模型", "平均分", "IFEval", "BBH", "MATH Lvl 5", "GPQA", "MMLU-PRO", "许可", "参数量 B"]
EPOCH_COLS = ["排名", "模型", "机构", "ECI", "区间下限", "区间上限", "发布日期", "可获得性"]


def board(page, key, title, columns, rows, about, **extra):
    item = {
        "page": page,
        "key": key,
        "title": title,
        "source_name": title.split(" · ")[0],
        "source_url": "https://example.invalid/" + key,
        "about": about,
        "columns": columns,
        "rows": rows,
        "changed": extra.pop("changed", False),
        "fetched_at": "2026-12-04T12:00:00+08:00",
        "rows_at": "2026-12-04T12:00:00+08:00",
    }
    item.update(extra)
    return item


def sample():
    return {
        "synced_at": "2026-12-04T12:00:00+08:00",
        "boards": [
            board(
                "rank", "arena", "LMSYS Chatbot Arena", ARENA_COLS,
                [["1", "样例甲", "org", "Proprietary", "1500.0", "10", "2026-11-22"]],
                "匿名盲测。",
                changed=False,
            ),
            board(
                "rank", "livebench", "LiveBench", LIVE_COLS,
                [["4", "样例甲", "70.0", "", "", "", "", "", "", ""]],
                "会换题。",
                changed=True,
            ),
            board(
                "rank", "epoch", "Epoch AI Capabilities Index", EPOCH_COLS,
                [["2", "样例乙", "lab", "10", "9", "11", "2026-01-01", "开放"]],
                "能力指数。",
                changed=True,
            ),
            board(
                "rank", "huggingface", "Hugging Face Open LLM Leaderboard", HF_COLS,
                [["3", "样例丙", "55", "1", "2", "3", "4", "5", "mit", "7"]],
                "自动评测。",
                changed=False,
            ),
            board(
                "open", "arena", "LMSYS Chatbot Arena · Open Weights", ARENA_COLS,
                [["22", "样例丁", "org", "MIT", "1400.0", "8", "2026-11-22"]],
                "去掉闭源。",
                changed=False,
            ),
            board(
                "open", "huggingface", "Hugging Face Open LLM Leaderboard", HF_COLS,
                [["3", "样例丙", "55", "1", "2", "3", "4", "5", "mit", "7"]],
                "同一张表。",
                changed=False,
            ),
            board(
                "open", "opencompass", "OpenCompass 司南 · 开源榜",
                ["排名", "模型", "机构", "平均分", "MMLU-Pro", "GPQA", "LiveCodeBench", "参数量"],
                [["1", "样例戊", "lab", "60", "1", "2", "3", "70"]],
                "开源子集。",
                changed=False,
            ),
        ],
    }


def body(html):
    return html.split("<body>", 1)[1].split("</body>", 1)[0]


def prose(html):
    match = re.search(r'<div class="prose">(.*?)</div>', html, re.S)
    assert match, "missing prose"
    return match.group(1)


def text_of(html):
    return re.sub(r"<[^>]+>", "", html)


def assert_no_source_links(html):
    for host in SOURCE_HOSTS:
        assert host not in html, host
    assert "example.invalid" not in html
    assert "seqandchem" not in body(html).lower()
    assert ">榜单跟踪<" in body(html)


def assert_marker(html, marker, stamp):
    match = re.search(re.escape(marker) + r"\s*(\S+)", html)
    assert match, marker
    assert match.group(1).startswith(stamp), match.group(1)


def test_guides_are_unique_and_cover_known_boards():
    texts = list(editorial.BOARD_GUIDE.values())
    assert len(texts) == len(set(texts))
    assert len(texts) >= 12
    descs = list(editorial.BOARD_DESC.values())
    assert len(descs) == len(set(descs)) == len(texts)
    for text in texts:
        assert "http" not in text
        assert "seqandchem" not in text.lower()
        assert len(text) > 40


def test_home_section_and_markers():
    data = sample()
    html = server.home(data)
    assert_no_source_links(html)
    assert "<h1>大模型排名与开源模型排名</h1>" in html
    assert "和单张来源榜的差别" in html
    assert "「模型排名」5" not in html
    assert "「模型排名」4 张" in html
    assert "「开源模型排名」3 张" in html
    assert "不另算综合名次" in html
    assert "12:00（上海）" in html
    assert "历史快照" in html
    assert "来源未变，沿用上一份" in html
    assert_marker(html, "最近同步：", "2026-12-04T12:00:00+08:00")
    assert ">广告<" in html
    desc = editorial.home_description(data["boards"])
    assert f'<meta name="description" content="{desc}">' in html
    assert "样例甲" not in prose(html)
    assert "1500" not in prose(html)

    rank = server.section(data, "rank")
    opened = server.section(data, "open")
    assert prose(rank) != prose(opened)
    assert "这些表测的不是一件事" in rank
    assert "Elo" in rank and "会更换的题目" in rank
    assert "各页处理名次的方式不一样" in opened
    assert "保留总榜原名次" in opened
    assert "重排" in opened
    assert_no_source_links(rank)
    assert_no_source_links(opened)
    assert editorial.section_description("rank", data["boards"]) in rank
    assert editorial.section_description("open", data["boards"]) in opened


def test_home_without_boards_does_not_invent_counts():
    html = server.home({"synced_at": "", "boards": []})
    assert "0 张" not in html
    assert "「模型排名」" not in prose(html)
    assert "样例" not in html
    assert "数据还没到这台机器" in html
    assert "最近同步：尚未同步" in html


def test_board_pages_quote_real_rows_only():
    data = sample()
    arena, status = server.board_page(data, "rank", "arena")
    assert status == 200
    assert_no_source_links(arena)
    assert "票数少的行" in arena
    assert "样例甲" in arena
    assert "1500.0" in arena
    assert "Arena 分数" in arena
    assert "样例丁" not in prose(arena)
    assert "来源未变，沿用上一份名次。" in arena
    assert_marker(arena, "记录时间：", "2026-12-04T12:00:00+08:00")
    assert 'href="/open/arena"' in arena
    assert "Elo 是同一列" in arena
    assert editorial.board_description("rank", "arena", "LMSYS Chatbot Arena") in arena
    assert ">广告<" in arena

    opened, status = server.board_page(data, "open", "arena")
    assert status == 200
    assert "这一页去掉了闭源行" in opened
    assert "那一页去掉闭源行" not in opened
    assert "样例丁" in opened
    assert "名次 22" in opened
    assert "这一行的名次不是 1" in opened
    assert "空号是被去掉的闭源模型" in opened
    assert "名次是 Arena 总榜上的原名次" in opened
    assert "1500.0" not in prose(opened)

    hf, _ = server.board_page(data, "rank", "huggingface")
    assert "同一张表的另一入口" in hf
    assert "两页规则不同" not in hf
    assert 'href="/open/huggingface"' in hf
    assert "过滤和名次规则不同" not in hf

    compass, _ = server.board_page(data, "open", "opencompass")
    assert "不沿用含对照行的原名次" in compass
    assert "参数量不参与排序" in compass
    assert "样例戊" in compass

    epoch, _ = server.board_page(data, "rank", "epoch")
    assert "区间重叠" in epoch
    assert "样例乙" in epoch
    assert "ECI 10" in epoch
    assert "票数少" not in epoch

    missing, status = server.board_page(data, "rank", "missing")
    assert status == 404
    assert "noindex" in missing


def test_failed_board_does_not_call_rows_fresh():
    data = sample()
    data["boards"][0]["error"] = "timeout"
    data["boards"][0]["kept_previous"] = True
    html, status = server.board_page(data, "rank", "arena")
    assert status == 200
    assert "上一份有效数据的第一行是 样例甲" in html
    assert "本次拉取没有写成新快照" in html
    assert "本次同步失败，仍是上一份有效排名，没有新快照" in html
    assert "1500.0" in html
    assert "样例己" not in html


def test_snapshot_wording_uses_snapshot_rows():
    text = editorial.board_prose(
        "rank", "livebench", "LiveBench", LIVE_COLS,
        [["9", "旧快照模型", "61.5"]],
        viewing=True,
    )
    assert "这份快照的第一行是 旧快照模型" in text
    assert "综合 61.5" in text
    assert "它能被单独留下" in text
    assert "当前表的第一行" not in text


def test_model_pages_name_each_board():
    data = sample()
    html, status = server.model_page(data, "样例甲")
    assert status == 200
    assert_no_source_links(html)
    assert "出现在 2 张榜上" in html
    assert "LMSYS Chatbot Arena 第 1 名（Arena 分数 1500.0）" in html
    assert "LiveBench 第 4 名（综合 70.0）" in html
    assert "这些名次从第 1 到第 4" in html
    assert "当前模型排名第" not in html
    assert "样例丁" not in html
    assert "不另算综合分" in html
    desc = editorial.model_description("样例甲", server.resolve_model(data, "样例甲")[0]["hits"])
    assert desc in html
    assert "seqandchem" not in desc.lower()

    only, status = server.model_page(data, "样例乙")
    assert status == 200
    assert "目前只在这一张榜上出现" in only
    assert "Epoch AI Capabilities Index 第 2 名（ECI 10）" in only

    both, status = server.model_page(data, "样例丙")
    assert status == 200
    assert "Hugging Face 在两个栏目是同一张表" in both
    assert "来源未变，名次仍是上一份快照" in both


def test_model_name_is_escaped():
    data = sample()
    data["boards"][0]["rows"] = [["1", "<样例>", "org", "Proprietary", "1", "1", "2026-11-22"]]
    html, status = server.model_page(data, server.model_slug("<样例>"))
    assert status == 200
    assert "<样例>" not in body(html)
    assert "&lt;样例&gt;" in html


def test_models_index_and_blog_index():
    data = sample()
    html = server.models_page(data)
    assert_no_source_links(html)
    assert "不另做加权总分" in html
    assert "当前 5 页" in html or "当前 6 页" in html or "当前 4 页" in html
    assert "共 N 个榜" in html
    empty = server.models_page({"synced_at": "", "boards": []})
    assert "现在还没有模型行" in empty
    assert "当前 0 页" not in empty

    blog = server.blog_list()
    assert "每周一中午" in blog
    assert "不编造分数" in blog
    assert editorial.blog_index_description() in blog
    assert_no_source_links(blog)


def test_blog_post_keeps_article_and_adds_freeze_note():
    post = {
        "slug": "2026-w49",
        "title": "2026年第49周：现在最靠前的模型",
        "published": "2026-11-30T13:10:27+08:00",
        "summary": "Arena 前三是样例甲。",
        "paragraphs": ["这一期只写已经落盘的名次。样例甲在盲测最前。"],
    }
    original = server.load_post
    server.load_post = lambda slug: post if slug == "2026-w49" else None
    try:
        html, status = server.blog_post("2026-w49")
    finally:
        server.load_post = original
    assert status == 200
    assert "这一期只写已经落盘的名次。样例甲在盲测最前。" in html
    assert "不会回改这篇文章" in html
    assert "2026-11-30T13:10:27+08:00" in html
    assert "2026年第49周：现在最靠前的模型。Arena 前三是样例甲。" in html
    assert_no_source_links(html)


def test_unknown_board_does_not_invent_a_top_score():
    text = editorial.board_prose("rank", "future", "未来榜", ["排名", "模型"], [], failed=True)
    assert "未来榜只列出该来源当次公开的名次" in text
    assert "没有拿到名次" in text
    assert "第一名是" not in text


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"passed {len(tests)}")


if __name__ == "__main__":
    main()
