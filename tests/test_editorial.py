#!/usr/bin/env python3
"""Editorial copy stays specific, uses only fixture rows, and does not link source boards."""

import importlib
import json
import re
import sys
import tempfile
import urllib.parse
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
    "tbench.ai",
    "www.tbench.ai",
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
    assert f'{marker}<time datetime="{stamp}">' in html
    assert server.display_time(stamp) in html
    assert "（上海）" in html


def test_guides_are_unique_and_cover_known_boards():
    texts = list(editorial.BOARD_GUIDE.values())
    assert len(texts) == len(set(texts))
    assert len(texts) >= 13
    assert ("video", "arena") in editorial.BOARD_GUIDE
    assert ("video", "image-to-video") in editorial.BOARD_GUIDE
    assert ("video", "video-edit") in editorial.BOARD_GUIDE
    assert ("coding", "webdev") in editorial.BOARD_GUIDE
    assert ("coding", "agent") in editorial.BOARD_GUIDE
    assert ("coding", "artificial-analysis") in editorial.BOARD_GUIDE
    assert ("coding", "terminal-bench") in editorial.BOARD_GUIDE
    assert ("image", "arena") in editorial.BOARD_GUIDE
    assert ("image", "image-edit") in editorial.BOARD_GUIDE
    assert ("image", "artificial-analysis") in editorial.BOARD_GUIDE
    assert ("image", "editing") in editorial.BOARD_GUIDE
    assert ("video", "arena") in editorial.BOARD_DESC
    assert ("video", "image-to-video") in editorial.BOARD_DESC
    assert ("video", "video-edit") in editorial.BOARD_DESC
    assert ("coding", "webdev") in editorial.BOARD_DESC
    assert ("image", "arena") in editorial.BOARD_DESC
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
    assert f"<h1>{editorial.home_h1()}</h1>" in html
    assert editorial.home_title() in html
    assert "和单张来源榜的差别" in html
    assert "「模型排名」5" not in html
    assert "「模型排名」4 张" in html
    assert "「开源模型排名」3 张" in html
    assert "不另算综合名次" in html
    assert "12:00（上海）" in html
    assert "历史快照" in html
    assert "来源未变，沿用上一份" in html
    assert_marker(html, "最近同步：", "2026-12-04T12:00:00+08:00")
    assert "最近一次写入的时间是 2026-12-04 12:00（上海）。" in html
    header = html.split("</header>", 1)[0]
    assert 'href="/models"' in header
    assert ">按模型</a>" in header
    csp = dict(server.SECURITY_HEADERS)["Content-Security-Policy"]
    assert "script-src 'none'" in csp
    assert "script-src 'unsafe-inline'" not in csp
    assert "style-src 'unsafe-inline'" in csp
    assert ">广告<" in html
    desc = editorial.home_description(data["boards"], data.get("synced_at") or "")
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
    assert editorial.section_description("rank", data["boards"], data.get("synced_at") or "") in rank
    assert editorial.section_description("open", data["boards"], data.get("synced_at") or "") in opened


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
    assert "onchange" not in arena
    assert 'method="get"' in arena
    assert 'name="snap"' in arena
    assert 'type="submit"' in arena
    scripts = re.findall(r"<script\b([^>]*)>", arena)
    assert scripts
    assert all("application/ld+json" in tag for tag in scripts)
    assert 'href="/open/arena"' in arena
    assert 'href="/video/arena"' not in arena
    assert "Elo 是同一列" in arena
    arena_board = data["boards"][0]
    assert editorial.board_description(
        "rank", "arena", "LMSYS Chatbot Arena",
        rows=arena_board["rows"], columns=arena_board["columns"], updated=arena_board["rows_at"],
    ) in arena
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
    assert 'rel="canonical" href="https://rank.seqandchem.com/open/huggingface"' in hf
    assert_no_source_links(hf)
    opened_hf, _ = server.board_page(data, "open", "huggingface")
    assert 'href="/rank/huggingface"' in opened_hf
    assert 'rel="canonical" href="https://rank.seqandchem.com/open/huggingface"' in opened_hf
    split = sample()
    for item in split["boards"]:
        if item["page"] == "rank" and item["key"] == "huggingface":
            item["rows"] = [["9", "样例丙", "11", "1", "2", "3", "4", "5", "mit", "7"]]
    split_hf, _ = server.board_page(split, "rank", "huggingface")
    assert 'rel="canonical" href="https://rank.seqandchem.com/rank/huggingface"' in split_hf
    assert 'href="/open/huggingface"' in split_hf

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
    desc = editorial.model_description(
        "样例甲",
        server.resolve_model(data, "样例甲")[0]["hits"],
        "2026-12-04T12:00:00+08:00",
    )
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
    assert "按首字母或首字分成" in html
    assert 'href="/models/%E6%A0%B7"' in html
    header = html.split("</header>", 1)[0]
    assert 'class="on" href="/models"' in header
    letter, status = server.models_bucket_page(data, "样")
    assert status == 200
    assert_no_source_links(letter)
    for name in ("样例甲", "样例乙", "样例丙", "样例丁", "样例戊"):
        assert name in letter
        slug = server.model_slug(name)
        assert f'href="/model/{slug}"' in letter
    assert "全部分组" in letter
    missing, status = server.models_bucket_page(data, "q")
    assert status == 404
    assert "noindex" in missing
    bad, status = server.models_bucket_page(data, "../secret")
    assert status == 404
    empty = server.models_page({"synced_at": "", "boards": []})
    assert "现在还没有模型行" in empty
    assert "当前 0 页" not in empty

    extra = sample()
    extra["boards"][0]["rows"] = list(extra["boards"][0]["rows"]) + [
        ["2", "Alpha", "org", "Proprietary", "1", "1", "2026-11-22"],
        ["3", "3beta", "org", "Proprietary", "1", "1", "2026-11-22"],
    ]
    hub = server.models_page(extra)
    assert 'href="/models/a"' in hub
    assert 'href="/models/0-9"' in hub
    alpha, status = server.models_bucket_page(extra, "a")
    assert status == 200
    assert "Alpha" in alpha
    assert "样例甲" not in alpha
    digits, status = server.models_bucket_page(extra, "0-9")
    assert status == 200
    assert "3beta" in digits
    model_html, status = server.model_page(data, "样例甲")
    assert status == 200
    assert 'href="/models/%E6%A0%B7"' in model_html

    xml = server.sitemap_xml(data).decode()
    assert "https://rank.seqandchem.com/open/huggingface" in xml
    assert "https://rank.seqandchem.com/rank/huggingface" not in xml
    assert "https://rank.seqandchem.com/models/%E6%A0%B7" in xml
    for rec in server.model_index(data).values():
        assert "/model/" + urllib.parse.quote(rec["slug"]) in xml
    split = sample()
    for item in split["boards"]:
        if item["page"] == "rank" and item["key"] == "huggingface":
            item["rows"] = [["9", "样例丙", "11", "1", "2", "3", "4", "5", "mit", "7"]]
    split_xml = server.sitemap_xml(split).decode()
    assert "https://rank.seqandchem.com/rank/huggingface" in split_xml
    assert "https://rank.seqandchem.com/open/huggingface" in split_xml

    blog = server.blog_list()
    assert "每周一中午" in blog
    assert "不编造分数" in blog
    assert editorial.blog_index_description() in blog or "每周一中午" in blog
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
    assert "2026 年 11 月 30 日 13:10（上海）" in html
    assert 'datetime="2026-11-30T13:10:27+08:00"' in html
    assert "本期速览" in html
    body = html.split("<body>", 1)[1].split("</body>", 1)[0]
    assert "seqandchem" not in body.lower()
    assert ">榜单跟踪<" in body
    assert "2026年第49周：现在最靠前的模型。Arena 前三是样例甲。" in html
    assert_no_source_links(html)


def test_listen_settings_default_and_production_overlay():
    host, port, tls, cert, key = server.listen_settings({})
    assert (host, port, tls) == ("0.0.0.0", 80, True)
    assert str(cert) == "/etc/letsencrypt/live/rank.seqandchem.com/fullchain.pem"
    assert str(key) == "/etc/letsencrypt/live/rank.seqandchem.com/privkey.pem"
    host, port, tls, _, _ = server.listen_settings({"LLM_RANK_HOST": "rank.example"})
    assert (host, port, tls) == ("0.0.0.0", 80, True)
    host, port, tls, _, _ = server.listen_settings({"LLM_RANK_HOST": "127.0.0.1"})
    assert (host, port, tls) == ("127.0.0.1", 8080, False)
    host, port, tls, _, _ = server.listen_settings({
        "LLM_RANK_HOST": "127.0.0.1",
        "LLM_RANK_PORT": "80",
        "LLM_RANK_ENABLE_TLS": "1",
    })
    assert (host, port, tls) == ("127.0.0.1", 80, True)
    host, port, tls, cert, key = server.listen_settings({
        "LLM_RANK_HOST": "203.0.113.8",
        "LLM_RANK_BIND": "127.0.0.1",
        "LLM_RANK_PORT": "8080",
        "LLM_RANK_ENABLE_TLS": "0",
        "LLM_RANK_CERT": "/tmp/fullchain.pem",
        "LLM_RANK_KEY": "/tmp/privkey.pem",
    })
    assert (host, port, tls) == ("127.0.0.1", 8080, False)
    assert str(cert) == "/tmp/fullchain.pem"
    assert str(key) == "/tmp/privkey.pem"
    assert server.listen_settings({"LLM_RANK_PORT": "nope"})[1] == 80
    assert server.listen_settings({"LLM_RANK_PORT": "0"})[1] == 80
    assert server.listen_settings({"LLM_RANK_PORT": "65536"})[1] == 80
    assert server.listen_settings({"LLM_RANK_ENABLE_TLS": "false"})[2] is False
    assert server.listen_settings({"LLM_RANK_ENABLE_TLS": ""})[2] is True
    req = type("Req", (), {"path": "/models/A"})()
    status, _ctype, _body, headers = server.Handler._build(req)
    assert status == 301
    assert dict(headers)["Location"] == "/models/a"


def test_video_board_stands_alone():
    data = sample()
    data["boards"].append(board(
        "video", "arena", "LMSYS Chatbot Arena · 文生视频", ARENA_COLS,
        [
            ["1", "样例视频", "lab", "Proprietary", "1510.4", "30", "2026-11-30"],
            ["4", "样例甲", "lab", "Proprietary", "1400.0", "8", "2026-11-30"],
        ],
        "文生视频盲测。",
        source_url="https://arena.ai/leaderboard/video/text-to-video",
        changed=False,
    ))
    html = server.home(data)
    assert_no_source_links(html)
    assert "「视频生成」1 张" in html
    assert "文生视频的分数只在视频生成那一页里比" in html
    header = html.split("</header>", 1)[0]
    visible = html.split("<header>", 1)[1].split("</header>", 1)[0]
    assert ">视频生成</a>" in header
    assert ">榜单跟踪<" in visible
    assert "seqandchem" not in visible.lower()
    assert "seqandchem" not in body(html).lower()

    section = server.section(data, "video")
    assert_no_source_links(section)
    assert "文生视频模型的公开排名" in section
    assert 'href="/rank"' in section
    assert 'href="/open"' in section
    assert 'href="/video/arena"' in section
    assert editorial.section_description("video", data["boards"], data.get("synced_at") or "") in section

    page_html, status = server.board_page(data, "video", "arena")
    assert status == 200
    assert_no_source_links(page_html)
    assert "样例视频" in page_html
    assert "1510.4" in page_html
    assert "不是同一场对战" in page_html
    assert 'href="/rank/arena"' in page_html
    assert "去掉了闭源行" not in page_html
    assert "来源未变，沿用上一份名次。" in page_html
    video_board = next(item for item in data["boards"] if item["page"] == "video" and item["key"] == "arena")
    assert editorial.board_description(
        "video", "arena", "LMSYS Chatbot Arena · 文生视频",
        rows=video_board["rows"], columns=video_board["columns"], updated=video_board["rows_at"],
    ) in page_html
    assert 'rel="canonical" href="https://rank.seqandchem.com/video/arena"' in page_html
    assert ">广告<" in page_html

    rank_html, _ = server.board_page(data, "rank", "arena")
    assert 'href="/video/arena"' in rank_html
    assert "Elo 是同一列" in rank_html
    assert_no_source_links(rank_html)

    model_html, status = server.model_page(data, "样例甲")
    assert status == 200
    assert "文生视频的名次来自另一场投票" in model_html
    assert_no_source_links(model_html)

    only, status = server.model_page(data, "样例视频")
    assert status == 200
    assert "目前只在这一张榜上出现" in only
    assert "LMSYS Chatbot Arena · 文生视频 第 1 名（Arena 分数 1510.4）" in only
    assert "另一场投票" not in only

    xml = server.sitemap_xml(data).decode()
    assert "<loc>https://rank.seqandchem.com/video</loc>" in xml
    assert "<loc>https://rank.seqandchem.com/video/arena</loc>" in xml
    assert "arena.ai" not in xml
    feed = server.rss_feed(data).decode()
    assert "文生视频" in feed
    assert "arena.ai" not in feed
    bare = server.sitemap_xml(sample()).decode()
    assert "<loc>https://rank.seqandchem.com/video</loc>" in bare
    assert "/video/arena" not in bare


def test_image_and_edit_video_boards_stay_separate():
    data = sample()
    data["boards"].extend([
        board(
            "video", "arena", "LMSYS Chatbot Arena · 文生视频", ARENA_COLS,
            [["1", "样例文生", "lab", "Proprietary", "1540.6", "30", "2026-11-30"]],
            "文生视频盲测。",
            source_url="https://arena.ai/leaderboard/video/text-to-video",
        ),
        board(
            "video", "image-to-video", "LMSYS Chatbot Arena · 图生视频", ARENA_COLS,
            [
                ["1", "样例图生", "lab", "Proprietary", "1510.3", "40", "2026-11-30"],
                ["2", "样例甲", "lab", "Proprietary", "1497.8", "12", "2026-11-30"],
            ],
            "图生视频盲测。",
            source_url="https://arena.ai/leaderboard/video/image-to-video",
        ),
        board(
            "video", "video-edit", "LMSYS Chatbot Arena · 视频编辑", ARENA_COLS,
            [["1", "样例剪辑", "lab", "Proprietary", "1423.6", "9", "2026-11-10"]],
            "视频编辑盲测。",
            source_url="https://arena.ai/leaderboard/video/video-edit",
        ),
    ])
    home = server.home(data)
    assert_no_source_links(home)
    assert "「视频生成」3 张" in home
    assert "文生视频、图生视频、视频编辑的分数各自只在自己那一页里比" in home
    section = server.section(data, "video")
    assert_no_source_links(section)
    assert "文生视频、图生视频、视频编辑的公开排名" in section
    assert 'href="/video/arena"' in section
    assert 'href="/video/image-to-video"' in section
    assert 'href="/video/video-edit"' in section
    assert editorial.section_description("video", data["boards"], data.get("synced_at") or "") in section

    image_html, status = server.board_page(data, "video", "image-to-video")
    assert status == 200
    assert_no_source_links(image_html)
    assert "样例图生" in image_html
    assert "1510.3" in image_html
    assert "图生视频表" in image_html
    assert 'href="/rank/arena"' in image_html
    assert 'href="/video/arena"' in image_html
    assert 'href="/video/video-edit"' in image_html
    assert "去掉了闭源行" not in image_html
    assert 'rel="canonical" href="https://rank.seqandchem.com/video/image-to-video"' in image_html

    edit_html, status = server.board_page(data, "video", "video-edit")
    assert status == 200
    assert_no_source_links(edit_html)
    assert "样例剪辑" in edit_html
    assert "1423.6" in edit_html
    assert "视频编辑表" in edit_html
    assert 'href="/video/image-to-video"' in edit_html
    assert "arena.ai" not in edit_html

    rank_html, _ = server.board_page(data, "rank", "arena")
    assert_no_source_links(rank_html)
    assert 'href="/video/arena"' in rank_html
    assert 'href="/video/image-to-video"' in rank_html
    assert 'href="/video/video-edit"' in rank_html

    model_html, status = server.model_page(data, "样例甲")
    assert status == 200
    assert "图生视频的名次来自另一场投票" in model_html
    assert "文生视频的名次来自另一场投票" not in model_html
    missing, status = server.board_page(data, "video", "not-a-video-board")
    assert status == 404
    assert "没有这个榜单" in missing

    xml = server.sitemap_xml(data).decode()
    assert "<loc>https://rank.seqandchem.com/video/image-to-video</loc>" in xml
    assert "<loc>https://rank.seqandchem.com/video/video-edit</loc>" in xml
    assert "arena.ai" not in xml


def test_coding_and_image_boards_stand_alone():
    data = sample()
    data["boards"].extend([
        board(
            "coding", "webdev", "LMSYS Chatbot Arena · WebDev", ARENA_COLS,
            [["1", "样例网页", "lab", "Proprietary", "1800.1", "20", "2026-12-23"]],
            "网页开发盲测。",
            source_url="https://arena.ai/leaderboard/webdev",
        ),
        board(
            "coding", "agent", "LMSYS Chatbot Arena · Agent",
            ["排名", "模型", "机构", "许可", "Agent 分数", "会话数", "榜单日期"],
            [["1", "样例甲", "lab", "Proprietary", "0.349", "90", "2026-12-23"]],
            "智能体任务。",
            source_url="https://arena.ai/leaderboard/agent",
        ),
        board(
            "coding", "terminal-bench", "Terminal-Bench 4.1",
            ["排名", "模型", "机构", "智能体", "解决率 %", "试验次数", "日期"],
            [["1", "样例终端", "lab", "Agent", "71.21", "330", "2026-12-21"]],
            "终端任务。",
            source_url="https://www.tbench.ai/leaderboard",
        ),
        board(
            "image", "arena", "LMSYS Chatbot Arena · 文生图", ARENA_COLS,
            [
                ["1", "样例生图", "lab", "Proprietary", "1428.5", "30", "2026-12-16"],
                ["2", "样例甲", "lab", "Proprietary", "1400.0", "8", "2026-12-16"],
            ],
            "文生图盲测。",
            source_url="https://arena.ai/leaderboard/text-to-image",
        ),
        board(
            "image", "editing", "Artificial Analysis · 图像编辑",
            ["排名", "模型", "机构", "权重", "Elo", "出场次数", "发布"],
            [["1", "样例修图", "lab", "闭源", "1220.0", "6762", "Nov 2026"]],
            "图像编辑 Elo。",
            source_url="https://artificialanalysis.ai/image/leaderboard/editing",
        ),
    ])
    home = server.home(data)
    assert_no_source_links(home)
    assert "「编程与 Agent」3 张" in home
    assert "「生图与修图」2 张" in home
    header = home.split("</header>", 1)[0]
    visible = home.split("<header>", 1)[1].split("</header>", 1)[0]
    assert ">编程与 Agent</a>" in header
    assert ">生图与修图</a>" in header
    assert ">榜单跟踪<" in visible
    assert "seqandchem" not in visible.lower()
    assert "seqandchem" not in body(home).lower()

    coding = server.section(data, "coding")
    image = server.section(data, "image")
    assert_no_source_links(coding)
    assert_no_source_links(image)
    assert 'href="/coding/webdev"' in coding
    assert 'href="/coding/agent"' in coding
    assert 'href="/coding/terminal-bench"' in coding
    assert 'href="/image/arena"' in image
    assert 'href="/image/editing"' in image
    assert editorial.section_description("coding", data["boards"], data.get("synced_at") or "") in coding
    assert editorial.section_description("image", data["boards"], data.get("synced_at") or "") in image
    assert ">广告<" in coding
    assert ">广告<" in image

    webdev, status = server.board_page(data, "coding", "webdev")
    assert status == 200
    assert_no_source_links(webdev)
    assert "样例网页" in webdev
    assert "1800.1" in webdev
    assert 'rel="canonical" href="https://rank.seqandchem.com/coding/webdev"' in webdev
    assert ">广告<" in webdev
    assert "tbench.ai" not in webdev
    assert "arena.ai" not in webdev

    image_html, status = server.board_page(data, "image", "arena")
    assert status == 200
    assert_no_source_links(image_html)
    assert "样例生图" in image_html
    assert "1428.5" in image_html
    assert 'href="/rank/arena"' in image_html
    assert 'rel="canonical" href="https://rank.seqandchem.com/image/arena"' in image_html

    model_html, status = server.model_page(data, "样例甲")
    assert status == 200
    assert "编程与 Agent 的名次来自另一场评测" in model_html
    assert "生图与修图的名次来自另一场评测" in model_html
    assert_no_source_links(model_html)

    xml = server.sitemap_xml(data).decode()
    assert "<loc>https://rank.seqandchem.com/coding</loc>" in xml
    assert "<loc>https://rank.seqandchem.com/coding/webdev</loc>" in xml
    assert "<loc>https://rank.seqandchem.com/image</loc>" in xml
    assert "<loc>https://rank.seqandchem.com/image/arena</loc>" in xml
    assert "arena.ai" not in xml
    assert "tbench.ai" not in xml
    feed = server.rss_feed(data).decode()
    assert "WebDev" in feed
    assert "文生图" in feed
    assert "arena.ai" not in feed

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "boards.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        previous = server.DATA
        server.DATA = root / "boards.json"
        try:
            req = type("Req", (), {"path": "/coding"})()
            status, _ctype, raw, _headers = server.Handler._build(req)
            assert status == 200
            text = raw.decode()
            assert "编程与 Agent" in text
            assert "seqandchem" not in text.split("<body>", 1)[1].lower()
            req = type("Req", (), {"path": "/image/arena"})()
            status, _ctype, raw, _headers = server.Handler._build(req)
            assert status == 200
            text = raw.decode()
            assert "样例生图" in text
            assert "arena.ai" not in text
        finally:
            server.DATA = previous


def _write_snapshot(root, page, key, sid, body):
    folder = root / "history" / page / key
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sid}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def test_retired_model_url_quotes_last_snapshot_only():
    data = sample()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "boards.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        old = {
            "id": "20261101T120000",
            "at": "2026-11-01T12:00:00+08:00",
            "page": "rank",
            "key": "arena",
            "title": "LMSYS Chatbot Arena",
            "source_url": "https://arena.ai/leaderboard",
            "columns": ARENA_COLS,
            "rows": [[
                "18", "o4-mini-2025-04-16-high", "openai", "Proprietary",
                "1401.2", "100", "2026-10-01",
            ]],
        }
        new = {
            "id": "20261201T120000",
            "at": "2026-12-01T12:00:00+08:00",
            "page": "rank",
            "key": "arena",
            "title": "LMSYS Chatbot Arena",
            "source_url": "https://arena.ai/leaderboard",
            "columns": ARENA_COLS,
            "rows": [[
                "7", "o4-mini-2025-04-16-high", "openai", "Proprietary",
                "1333.3", "80", "2026-11-20",
            ]],
        }
        blank = {
            "id": "20261001T120000",
            "at": "2026-10-01T12:00:00+08:00",
            "page": "open",
            "key": "arena",
            "title": "LMSYS Chatbot Arena · Open Weights",
            "columns": ARENA_COLS,
            "rows": [["", "retired-no-rank", "org", "MIT", "", "1", "2026-09-01"]],
        }
        escaped = {
            "id": "20260901T120000",
            "at": "2026-09-01T12:00:00+08:00",
            "page": "rank",
            "key": "livebench",
            "title": "LiveBench",
            "columns": ["排名", "模型", "综合"],
            "rows": [["3", "样例<旧>", "61.5"]],
        }
        _write_snapshot(root, "rank", "arena", old["id"], old)
        _write_snapshot(root, "rank", "arena", new["id"], new)
        _write_snapshot(root, "open", "arena", blank["id"], blank)
        _write_snapshot(root, "rank", "livebench", escaped["id"], escaped)
        (root / "history" / "index.json").write_text("{}", encoding="utf-8")
        previous = server.DATA
        server.DATA = root / "boards.json"
        server.reset_retired_cache()
        try:
            html, status = server.model_page(server.load(), "o4-mini-2025-04-16-high")
            assert status == 200
            assert_no_source_links(html)
            assert "已不在当前榜单" in html
            assert "不是现在的名次" in html
            assert "不另补一个当前排名" in html
            assert "noindex,follow" in html
            assert 'href="/models"' in html
            assert 'href="/rank/arena"' in html
            assert "1333.3" in html
            assert "当时名次" in html
            assert ">7<" in html
            assert "1401.2" not in html
            assert "9999.9" not in html
            assert "arena.ai" not in html
            assert "seqandchem" not in body(html).lower()

            blank_html, status = server.model_page(server.load(), "retired-no-rank")
            assert status == 200
            assert "retired-no-rank" in blank_html
            assert "—" in blank_html
            assert "8888" not in blank_html
            assert "不另补一个当前排名" in blank_html

            escaped_html, status = server.model_page(server.load(), server.model_slug("样例<旧>"))
            assert status == 200
            visible = body(escaped_html)
            assert "样例<旧>" not in visible
            assert "样例&lt;旧&gt;" in visible
            assert "61.5" in visible

            unknown, status = server.model_page(server.load(), "not-a-real-model-zz")
            assert status == 404
            assert "没有这个名字" in unknown
            assert "当时名次" not in unknown
            assert "noindex" in unknown

            live, status = server.model_page(server.load(), "样例甲")
            assert status == 200
            assert "已不在当前榜单" not in live
            assert "1500.0" in live

            xml = server.sitemap_xml(server.load()).decode()
            assert "/model/o4-mini-2025-04-16-high" not in xml
            assert "/model/not-a-real-model-zz" not in xml

            req = type("Req", (), {"path": "/model/O4-Mini-2025-04-16-High"})()
            status, _ctype, _raw, headers = server.Handler._build(req)
            assert status == 301
            assert dict(headers)["Location"] == "/model/o4-mini-2025-04-16-high"

            req = type("Req", (), {"path": "/model/not-a-real-model-zz"})()
            status, _ctype, raw, _headers = server.Handler._build(req)
            assert status == 404
            assert "没有这个名字" in raw.decode()

            req = type("Req", (), {"path": "/this-is-not-a-ranking-page"})()
            status, _ctype, raw, _headers = server.Handler._build(req)
            assert status == 404
            assert "没有这个地址" in raw.decode()
            assert "当时名次" not in raw.decode()

            req = type("Req", (), {"path": "/model/o4-mini-2025-04-16-high/extra"})()
            status, _ctype, raw, _headers = server.Handler._build(req)
            assert status == 404
            assert "没有这个地址" in raw.decode()
        finally:
            server.DATA = previous
            server.reset_retired_cache()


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
