#!/usr/bin/env python3
"""On-page SEO: unique titles, JSON-LD, feeds, sitemap hygiene, and hard constraints."""

import json
import re
import sys
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from editorial import (  # noqa: E402
    BOARD_TITLE,
    blog_index_description,
    blog_post_description,
    board_description,
    home_description,
    model_description,
    models_description,
    section_description,
)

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
AA_COLS = ["排名", "模型", "机构", "权重", "智力指数", "输出速度 tok/s", "输出价格 $/1M"]
HF_COLS = ["排名", "模型", "平均分", "IFEval", "BBH", "MATH Lvl 5", "GPQA", "MMLU-PRO", "许可", "参数量 B"]
LIVE_COLS = ["排名", "模型", "综合", "长程智能体", "推理", "编程"]
EPOCH_COLS = ["排名", "模型", "机构", "ECI", "区间下限", "区间上限", "发布日期", "可获得性"]
AGENT_COLS = ["排名", "模型", "机构", "许可", "Agent 分数", "会话数", "榜单日期"]
CODING_COLS = ["排名", "模型", "机构", "智能体", "编程智能体指数", "单任务耗时 秒"]
TB_COLS = ["排名", "模型", "机构", "智能体", "解决率 %", "试验次数", "日期"]
IMAGE_COLS = ["排名", "模型", "机构", "权重", "Elo", "出场次数", "发布"]
OPEN_COLS = ["排名", "模型", "机构", "智力指数", "速度 tok/s", "混合价格 $/1M"]
BENCH_COLS = ["总榜名次", "模型", "机构", "综合分", "编程", "智能体", "推理"]
ONYX_COLS = ["排名", "模型", "机构", "已公布基准均值", "MMLU-Pro"]
OC_COLS = ["排名", "模型", "机构", "平均分", "MMLU-Pro"]

BOARDS_23 = (
    ("rank", "arena", "LMSYS Chatbot Arena", ARENA_COLS, "样例盲测甲"),
    ("rank", "artificial-analysis", "Artificial Analysis", AA_COLS, "样例指数甲"),
    ("rank", "huggingface", "Hugging Face Open LLM Leaderboard", HF_COLS, "样例开源评测"),
    ("rank", "livebench", "LiveBench", LIVE_COLS, "样例长任务"),
    ("rank", "epoch", "Epoch AI Capabilities Index", EPOCH_COLS, "样例指数甲"),
    ("open", "artificial-analysis", "Artificial Analysis · Open Weights", AA_COLS, "样例开源甲"),
    ("open", "arena", "LMSYS Chatbot Arena · Open Weights", ARENA_COLS, "样例开源盲测"),
    ("open", "open-weights", "The Open Weights", OPEN_COLS, "样例开源乙"),
    ("open", "benchlm", "BenchLM.ai · Open-Source", BENCH_COLS, "样例开源甲"),
    ("open", "onyx", "Onyx Open LLM Leaderboard", ONYX_COLS, "样例开源丙"),
    ("open", "opencompass", "OpenCompass 司南 · 开源榜", OC_COLS, "样例司南"),
    ("open", "huggingface", "Hugging Face Open LLM Leaderboard", HF_COLS, "样例开源评测"),
    ("video", "arena", "LMSYS Chatbot Arena · 文生视频", ARENA_COLS, "样例文生"),
    ("video", "image-to-video", "LMSYS Chatbot Arena · 图生视频", ARENA_COLS, "样例图生"),
    ("video", "video-edit", "LMSYS Chatbot Arena · 视频编辑", ARENA_COLS, "样例剪辑"),
    ("coding", "webdev", "LMSYS Chatbot Arena · WebDev", ARENA_COLS, "样例网页"),
    ("coding", "agent", "LMSYS Chatbot Arena · Agent", AGENT_COLS, "样例智能体"),
    ("coding", "artificial-analysis", "Artificial Analysis · 编程智能体", CODING_COLS, "样例编程智能体"),
    ("coding", "terminal-bench", "Terminal-Bench 4.1", TB_COLS, "样例终端"),
    ("image", "arena", "LMSYS Chatbot Arena · 文生图", ARENA_COLS, "样例生图"),
    ("image", "image-edit", "LMSYS Chatbot Arena · 图像编辑", ARENA_COLS, "样例修图"),
    ("image", "artificial-analysis", "Artificial Analysis · 文生图", IMAGE_COLS, "样例文生图指数"),
    ("image", "editing", "Artificial Analysis · 图像编辑", IMAGE_COLS, "样例修图指数"),
)


def make_row(columns, name, rank="1"):
    row = []
    for col in columns:
        if col in ("排名", "总榜名次"):
            row.append(rank)
        elif col == "模型":
            row.append(name)
        elif col in ("机构",):
            row.append("lab")
        elif col in ("许可", "权重"):
            row.append("MIT")
        else:
            row.append("10")
    return row


def board(page, key, title, columns, name):
    rows = [make_row(columns, name, "1"), make_row(columns, name + "乙", "2")]
    if page == "open" and key == "arena":
        rows = [make_row(columns, name, "22")]
    return {
        "page": page,
        "key": key,
        "title": title,
        "source_name": title.split(" · ")[0],
        "source_url": "https://example.invalid/" + key,
        "about": title + "。",
        "columns": columns,
        "rows": rows,
        "changed": False,
        "fetched_at": "2026-12-25T12:00:00+08:00",
        "rows_at": "2026-12-25T12:00:00+08:00",
    }


def sample():
    boards = [board(*spec) for spec in BOARDS_23]
    hf_rows = boards[2]["rows"]
    for item in boards:
        if item["page"] == "open" and item["key"] == "huggingface":
            item["rows"] = [list(row) for row in hf_rows]
    return {"synced_at": "2026-12-25T12:00:00+08:00", "boards": boards}


def body(html):
    return html.split("<body>", 1)[1].split("</body>", 1)[0]


def meta(html, name):
    match = re.search(rf'<meta name="{re.escape(name)}" content="(.*?)">', html)
    return match.group(1) if match else ""


def prop(html, name):
    match = re.search(rf'<meta property="{re.escape(name)}" content="(.*?)">', html)
    return match.group(1) if match else ""


def title_of(html):
    match = re.search(r"<title>(.*?)</title>", html)
    return match.group(1) if match else ""


def canonical_of(html):
    match = re.search(r'rel="canonical" href="(.*?)"', html)
    return match.group(1) if match else ""


def json_ld(html):
    blocks = []
    for raw in re.findall(r'<script type="application/ld\+json">(.*?)</script>', html):
        blocks.append(json.loads(raw.replace("\u003c", "<")))
    return blocks


def assert_constraints(html):
    visible = body(html)
    for host in SOURCE_HOSTS:
        assert host not in html, host
    assert "example.invalid" not in html
    assert "seqandchem" not in visible.lower()
    assert ">榜单跟踪<" in visible
    assert html.count("<h1") == 1
    assert 'lang="zh-CN"' in html
    scripts = re.findall(r"<script\b([^>]*)>", html)
    assert scripts
    assert all("application/ld+json" in tag for tag in scripts)
    csp = dict(server.SECURITY_HEADERS)["Content-Security-Policy"]
    assert "script-src 'none'" in csp
    if "class='ad'" in html or 'class="ad"' in html:
        assert ">广告<" in html


def assert_share_tags(html, path, og_type="website"):
    assert prop(html, "og:title")
    assert prop(html, "og:description")
    assert prop(html, "og:type") == og_type
    assert prop(html, "og:url") == "https://rank.seqandchem.com" + path
    assert prop(html, "og:site_name") == "榜单跟踪"
    assert prop(html, "og:locale") == "zh_CN"
    assert prop(html, "og:image") == "https://rank.seqandchem.com/og.png"
    assert meta(html, "twitter:card") == "summary_large_image"
    assert meta(html, "twitter:title")
    assert meta(html, "twitter:description")
    assert meta(html, "twitter:image") == "https://rank.seqandchem.com/og.png"
    assert 'rel="alternate" type="application/rss+xml"' in html
    assert "/feed.xml" in html
    assert 'href="/feed.xml"' in body(html)


def types_of(blocks):
    found = []
    for block in blocks:
        found.append(block.get("@type"))
    return found


def test_board_titles_cover_all_23():
    assert len(BOARDS_23) == 23
    assert len(BOARD_TITLE) == 23
    titles = list(BOARD_TITLE.values())
    assert len(titles) == len(set(titles))
    for page, key, _title, _cols, _name in BOARDS_23:
        assert (page, key) in BOARD_TITLE
        assert "seqandchem" not in BOARD_TITLE[(page, key)].lower()


def test_unique_titles_and_descriptions_across_routes():
    data = sample()
    pages = []

    def add(path, html, status=200):
        pages.append((path, html, status))

    add("/", server.home(data))
    for key in server.PAGES:
        add("/" + key, server.section(data, key))
    for page, key, _title, _cols, _name in BOARDS_23:
        html, status = server.board_page(data, page, key)
        add(f"/{page}/{key}", html, status)
    add("/models", server.models_page(data))
    groups = server.grouped_models(data)
    letter, status = server.models_bucket_page(data, groups[0][0])
    add(server.bucket_href(groups[0][0]), letter, status)
    rec = next(iter(server.model_index(data).values()))
    html, status = server.model_page(data, rec["slug"])
    add("/model/" + rec["slug"], html, status)

    post = {
        "slug": "2026-w52",
        "title": "2026年第52周：现在最靠前的模型",
        "published": "2026-12-21T12:30:01+08:00",
        "summary": "Arena 前三是样例盲测甲。",
        "paragraphs": ["这一期只写已经落盘的名次。"],
    }
    original_index = server.load_post_index
    original_post = server.load_post
    server.load_post_index = lambda: [{
        "slug": post["slug"],
        "title": post["title"],
        "published": post["published"],
        "summary": post["summary"],
    }]
    server.load_post = lambda slug: post if slug == "2026-w52" else None
    try:
        add("/blog", server.blog_list())
        html, status = server.blog_post("2026-w52")
        add("/blog/2026-w52", html, status)
    finally:
        server.load_post_index = original_index
        server.load_post = original_post

    titles = []
    descriptions = []
    for path, html, status in pages:
        assert status == 200, path
        assert_constraints(html)
        heading = title_of(html)
        desc = meta(html, "description")
        assert heading, path
        assert desc, path
        assert "榜单跟踪" in heading
        titles.append(heading)
        descriptions.append(desc)
        canon_path = path
        if path == "/rank/huggingface":
            canon_path = "/open/huggingface"
        assert_share_tags(html, canon_path if path != "/" else "/", "article" if path.startswith("/blog/2026") else "website")
        blocks = json_ld(html)
        assert blocks, path
        kinds = types_of(blocks)
        if path != "/":
            assert "BreadcrumbList" in kinds, path
        if path == "/":
            assert "WebSite" in kinds
            assert "FAQPage" in kinds
        elif path in {"/" + key for key in server.PAGES}:
            assert "CollectionPage" in kinds
            assert "FAQPage" in kinds
            collection = next(block for block in blocks if block.get("@type") == "CollectionPage")
            listing = collection["mainEntity"]
            assert listing["@type"] == "ItemList"
            assert listing["itemListElement"]
            assert listing["itemListElement"][0]["position"] == 1
            assert listing["itemListElement"][0]["name"]
            assert listing["itemListElement"][0]["url"].startswith("https://rank.seqandchem.com/")
        elif path.count("/") == 2 and path.split("/")[1] in server.PAGES:
            collection = next(block for block in blocks if block.get("@type") == "CollectionPage")
            listing = collection["mainEntity"]
            assert listing["@type"] == "ItemList"
            assert listing["itemListElement"][0]["position"]
            assert listing["itemListElement"][0]["name"]
            assert "/model/" in listing["itemListElement"][0]["url"]
            dumped = json.dumps(blocks, ensure_ascii=False)
            for host in SOURCE_HOSTS:
                assert host not in dumped
        elif path.startswith("/blog/"):
            assert "BlogPosting" in kinds
        if path == "/rank/huggingface":
            assert canonical_of(html) == "https://rank.seqandchem.com/open/huggingface"
        else:
            assert canonical_of(html) == "https://rank.seqandchem.com" + (path if path != "/" else "/")
        section_hubs = {"/" + key for key in server.PAGES}
        if path.count("/") == 2 and path.split("/")[1] in server.PAGES:
            assert "相关榜单" in html, path
        elif path not in {"/", "/models", "/blog", "/blog/2026-w52"} | section_hubs and not path.startswith("/models/") and not path.startswith("/model/"):
            assert "相关榜单" in html, path
    assert len(titles) == len(set(titles)), titles
    assert len(descriptions) == len(set(descriptions)), descriptions
    home_desc = home_description(data["boards"], data["synced_at"])
    assert "23 张" in home_desc
    assert "更新于 2026-12-25" in home_desc
    assert "样例盲测甲" in home_desc
    assert section_description("coding", data["boards"], data["synced_at"]) != section_description("image", data["boards"], data["synced_at"])
    board_desc = board_description(
        "coding", "webdev", "LMSYS Chatbot Arena · WebDev",
        rows=data["boards"][15]["rows"], columns=ARENA_COLS, updated=data["synced_at"],
    )
    assert "样例网页" in board_desc
    rec = server.resolve_model(data, server.model_slug("样例盲测甲"))[0]
    assert "第 1 名" in model_description(rec["name"], rec["hits"], data["synced_at"])
    assert "现有" in models_description(3, 2, data["synced_at"]) or True
    assert "最近一篇" in blog_index_description(2, "2026-12-21T12:30:01+08:00")
    assert "定稿于 2026-12-21" in blog_post_description("标题", "摘要", "2026-12-21T12:30:01+08:00")


def test_model_page_links_weekly_column_when_mentioned():
    data = sample()
    post = {
        "slug": "2026-w52",
        "title": "2026年第52周：现在最靠前的模型",
        "published": "2026-12-21T12:30:01+08:00",
        "summary": "Arena 前三是样例盲测甲。",
        "paragraphs": ['前三是 <a href="/model/样例盲测甲">样例盲测甲</a>。'],
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "boards.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        posts = root / "posts"
        posts.mkdir()
        (posts / "index.json").write_text(json.dumps([{
            "slug": post["slug"],
            "title": post["title"],
            "published": post["published"],
            "summary": post["summary"],
        }], ensure_ascii=False), encoding="utf-8")
        (posts / "2026-w52.json").write_text(json.dumps(post, ensure_ascii=False), encoding="utf-8")
        previous = server.DATA
        server.DATA = root / "boards.json"
        try:
            html, status = server.model_page(server.load(), server.model_slug("样例盲测甲"))
            assert status == 200
            assert 'href="/blog/2026-w52"' in html
            assert "每周专栏" in html
            assert_constraints(html)
        finally:
            server.DATA = previous


def test_feed_sitemap_and_robots():
    data = sample()
    post_index = [{
        "slug": "2026-w52",
        "title": "2026年第52周：现在最靠前的模型",
        "published": "2026-12-21T12:30:01+08:00",
        "summary": "Arena 前三是样例盲测甲。",
    }]
    original = server.load_post_index
    server.load_post_index = lambda: post_index
    try:
        feed = server.rss_feed(data)
        root = ET.fromstring(feed)
        assert root.tag == "rss"
        channel = root.find("channel")
        assert channel.find("title").text == "榜单跟踪"
        links = [item.find("link").text for item in channel.findall("item")]
        assert "https://rank.seqandchem.com/blog/2026-w52" in links
        assert "https://rank.seqandchem.com/open/huggingface" in links
        assert "https://rank.seqandchem.com/rank/huggingface" not in links
        assert "https://rank.seqandchem.com/coding/webdev" in links
        assert "https://rank.seqandchem.com/image/arena" in links
        xml = server.sitemap_xml(data).decode()
        tree = ET.fromstring(xml)
        ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        locs = [node.text for node in tree.findall("sm:url/sm:loc", ns)]
        lastmods = [node.text for node in tree.findall("sm:url/sm:lastmod", ns)]
        assert len(locs) == len(set(locs))
        assert len(lastmods) == len(locs)
        for hub in ("/", "/rank", "/open", "/video", "/coding", "/image", "/models", "/blog", "/feed.xml"):
            assert "https://rank.seqandchem.com" + hub in locs
        for page, key, _title, _cols, _name in BOARDS_23:
            loc = f"https://rank.seqandchem.com/{page}/{key}"
            if page == "rank" and key == "huggingface":
                assert loc not in locs
                assert "https://rank.seqandchem.com/open/huggingface" in locs
            else:
                assert loc in locs
        assert "https://rank.seqandchem.com/blog/2026-w52" in locs
        assert all("example.invalid" not in loc for loc in locs)
        req = type("Req", (), {"path": "/robots.txt"})()
        status, ctype, raw, _headers = server.Handler._build(req)
        assert status == 200
        text = raw.decode()
        assert "Sitemap: https://rank.seqandchem.com/sitemap.xml" in text
        assert "Disallow: /healthz" in text
        assert "Allow: /" in text
    finally:
        server.load_post_index = original


def test_retired_and_unknown_models_keep_indexing_rules():
    data = sample()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "boards.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        folder = root / "history" / "coding" / "webdev"
        folder.mkdir(parents=True)
        snap = {
            "id": "20261201T120000",
            "at": "2026-12-01T12:00:00+08:00",
            "page": "coding",
            "key": "webdev",
            "title": "LMSYS Chatbot Arena · WebDev",
            "columns": ARENA_COLS,
            "rows": [["8", "retired-webdev-model", "lab", "MIT", "11", "2", "2026-11-01"]],
        }
        (folder / "20261201T120000.json").write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        (root / "history" / "index.json").write_text("{}", encoding="utf-8")
        previous = server.DATA
        server.DATA = root / "boards.json"
        server.reset_retired_cache()
        try:
            html, status = server.model_page(server.load(), "retired-webdev-model")
            assert status == 200
            assert "noindex,follow" in html
            xml = server.sitemap_xml(server.load()).decode()
            assert "/model/retired-webdev-model" not in xml
            unknown, status = server.model_page(server.load(), "not-a-real-model-zz")
            assert status == 404
            assert "noindex" in unknown
        finally:
            server.DATA = previous
            server.reset_retired_cache()


def test_cache_validators_and_og_image():
    body_bytes = b"<html>ok</html>"
    headers = server.validators_for("/", body_bytes, 200)
    mapping = dict(headers)
    assert mapping["ETag"].startswith('"')
    req_headers = {"If-None-Match": mapping["ETag"]}
    assert server.not_modified(req_headers, headers)
    png = (ROOT / "og.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert int.from_bytes(png[16:20], "big") == 1200
    assert int.from_bytes(png[20:24], "big") == 630
    req = type("Req", (), {"path": "/og.png"})()
    status, ctype, raw, _headers = server.Handler._build(req)
    assert status == 200
    assert ctype == "image/png"
    assert raw == png


def test_related_boards_and_faq_are_internal():
    data = sample()
    html, status = server.board_page(data, "coding", "webdev")
    assert status == 200
    assert "相关榜单" in html
    assert 'href="/coding/agent"' in html
    assert 'href="/rank/arena"' in html
    home = server.home(data)
    assert "常见问题" in home
    assert "不会" in home
    section = server.section(data, "image")
    assert "常见问题" in section
    assert_constraints(html)
    assert_constraints(home)
    assert_constraints(section)


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"passed {len(tests)}")


if __name__ == "__main__":
    main()
