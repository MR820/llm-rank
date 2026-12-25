#!/usr/bin/env python3
"""Weekly posts quote boards already on disk, stay frozen, and render as a readable column."""

import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import blog  # noqa: E402
import server  # noqa: E402
from column import CODING_NOTE, IMAGE_NOTE, VIDEO_NOTE, build_column, render_column  # noqa: E402
from common import column_time  # noqa: E402

SH = timezone(timedelta(hours=8))
ARENA_COLS = ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"]
AA_COLS = ["排名", "模型", "机构", "权重", "智力指数", "输出速度 tok/s", "输出价格 $/1M"]
EPOCH_COLS = ["排名", "模型", "机构", "ECI", "区间下限", "区间上限", "发布日期", "可获得性"]
LIVE_COLS = ["排名", "模型", "综合", "推理"]

LEGACY_VIDEO_NOTE = "这是人类匿名对比视频后的分数，只在这一张表里比，不能和聊天盲测的分数换算。"


def week_slug():
    now = datetime.now(SH)
    year, week, _ = now.isocalendar()
    return f"{year}-w{week:02d}"


def video_board(key, title, rows, **extra):
    item = {
        "page": "video",
        "key": key,
        "title": title,
        "columns": ARENA_COLS,
        "rows": rows,
        "fetched_at": "2026-12-15T12:00:00+08:00",
        "rows_at": "2026-12-15T12:00:00+08:00",
        "changed": False,
    }
    item.update(extra)
    return item


def sample_boards():
    return {
        "synced_at": "2026-12-15T12:00:00+08:00",
        "boards": [
            video_board(
                "arena",
                "LMSYS Chatbot Arena · 文生视频",
                [
                    ["1", "样例文生甲", "lab", "Proprietary", "1540.6", "30", "2026-11-30"],
                    ["2", "样例文生乙", "lab", "Proprietary", "1513.5", "20", "2026-11-30"],
                    ["3", "样例文生丙", "lab", "Proprietary", "1510.8", "18", "2026-11-30"],
                ],
                kept_previous=True,
                rows_at="2026-11-30T12:00:00+08:00",
            ),
            video_board(
                "image-to-video",
                "LMSYS Chatbot Arena · 图生视频",
                [
                    ["1", "样例图生甲", "lab", "Proprietary", "1510.3", "40", "2026-11-30"],
                    ["2", "样例图生乙", "lab", "Proprietary", "1497.8", "12", "2026-11-30"],
                ],
            ),
            video_board(
                "video-edit",
                "LMSYS Chatbot Arena · 视频编辑",
                [["1", "样例剪辑甲", "lab", "Proprietary", "1423.6", "9", "2026-11-10"]],
            ),
        ],
    }


def full_boards():
    data = sample_boards()
    data["boards"] = [
        {
            "page": "rank",
            "key": "arena",
            "title": "LMSYS Chatbot Arena",
            "columns": ARENA_COLS,
            "rows": [
                ["1", "样例盲测甲", "lab", "Proprietary", "1501.2", "40", "2026-12-15"],
                ["2", "样例盲测乙", "lab", "Proprietary", "1490.0", "30", "2026-12-15"],
                ["3", "样例盲测丙", "lab", "Proprietary", "1488.4", "20", "2026-12-15"],
            ],
        },
        {
            "page": "rank",
            "key": "artificial-analysis",
            "title": "Artificial Analysis",
            "columns": AA_COLS,
            "rows": [
                ["1", "样例指数甲", "lab", "Proprietary", "61.4", "10", "1"],
                ["2", "样例指数乙", "lab", "Proprietary", "58.0", "10", "1"],
                ["3", "样例指数丙", "lab", "Proprietary", "55.2", "10", "1"],
            ],
        },
        {
            "page": "rank",
            "key": "epoch",
            "title": "Epoch AI Capabilities Index",
            "columns": EPOCH_COLS,
            "rows": [
                ["1", "样例指数甲", "lab", "170.1", "168", "172", "2026-01-01", "API"],
                ["2", "样例指数乙", "lab", "169.4", "167", "171", "2026-01-01", "API"],
            ],
        },
        {
            "page": "rank",
            "key": "livebench",
            "title": "LiveBench",
            "columns": LIVE_COLS,
            "rows": [["1", "样例长任务", "85.7", "80"]],
        },
        {
            "page": "open",
            "key": "artificial-analysis",
            "title": "Artificial Analysis · Open",
            "columns": AA_COLS,
            "rows": [
                ["1", "样例开源甲", "lab", "MIT", "37.6", "10", "1"],
                ["2", "样例开源乙", "lab", "MIT", "36.1", "10", "1"],
                ["3", "样例开源丙", "lab", "MIT", "35.0", "10", "1"],
            ],
        },
        {
            "page": "open",
            "key": "arena",
            "title": "LMSYS Chatbot Arena · Open",
            "columns": ARENA_COLS,
            "rows": [["24", "样例开源盲测", "lab", "MIT", "1400.5", "12", "2026-12-15"]],
        },
        {
            "page": "coding",
            "key": "swe",
            "title": "样例编程榜",
            "columns": ["排名", "模型", "综合"],
            "rows": [["1", "样例编程甲", "70.2"], ["2", "样例编程乙", "66.0"]],
        },
    ] + data["boards"]
    return data


def run_write(data, posts):
    root = posts.parent
    data_path = root / "boards.json"
    data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    posts.mkdir(parents=True, exist_ok=True)
    old_data, old_posts, old_submit = blog.DATA, blog.POSTS, blog.submit_indexnow
    calls = []
    blog.DATA = data_path
    blog.POSTS = posts

    def submit(urls):
        calls.append(list(urls))
        return True, "test"

    blog.submit_indexnow = submit
    try:
        blog.write_post()
    finally:
        blog.DATA = old_data
        blog.POSTS = old_posts
        blog.submit_indexnow = old_submit
    return calls


def load_post(posts):
    path = posts / f"{week_slug()}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def blocks_of(post):
    found = []
    for section in post.get("sections") or []:
        found.extend(section.get("boards") or [])
    return found


def block_named(post, label):
    return next(item for item in blocks_of(post) if item.get("label") == label or label in (item.get("title") or ""))


def test_column_time_is_readable_chinese():
    assert column_time("2026-12-21T12:00:15+08:00") == "2026 年 12 月 21 日 12:00（上海）"
    assert column_time("not-a-time") == "not-a-time"
    assert "T12:00:15" not in column_time("2026-12-21T12:00:15+08:00")


def test_future_post_quotes_video_boards_without_inventing():
    with tempfile.TemporaryDirectory() as tmp:
        posts = Path(tmp) / "posts"
        calls = run_write(sample_boards(), posts)
        post = load_post(posts)
        assert post is not None
        text = json.dumps(post, ensure_ascii=False)
        assert "样例文生甲" in text and "1540.6" in text
        assert "样例文生乙" in text and "1513.5" in text
        assert "样例文生丙" in text and "1510.8" in text
        assert "样例图生甲" in text and "1510.3" in text
        assert "样例图生乙" in text and "1497.8" in text
        assert "样例剪辑甲" in text and "1423.6" in text
        assert "虚构视频甲" not in text
        assert "9999.9" not in text
        assert "arena.ai" not in text
        assert "seqandchem" not in text.lower()
        text_to_video = block_named(post, "文生视频")
        image = block_named(post, "图生视频")
        edit = block_named(post, "视频编辑")
        assert len(text_to_video["entries"]) == 3
        assert len(image["entries"]) == 2
        assert len(edit["entries"]) == 1
        assert text_to_video["href"] == "/video/arena"
        assert image["href"] == "/video/image-to-video"
        assert edit["href"] == "/video/video-edit"
        assert "2026-11-30T12:00:00+08:00" not in post["intro"]
        assert "2026 年 12 月 15 日 12:00（上海）" in post["intro"]
        assert "2026 年 11 月 30 日 12:00（上海）" in text_to_video["stale"]
        video = next(section for section in post["sections"] if section["id"] == "video")
        assert video["note"] == VIDEO_NOTE
        assert all(VIDEO_NOTE not in (block.get("commentary") or "") for block in video["boards"])
        assert render_column(post).count(VIDEO_NOTE) == 1
        assert LEGACY_VIDEO_NOTE not in text
        assert "文生视频最靠前的是 样例文生甲" in post["summary"]
        assert "图生视频最靠前的是 样例图生甲" in post["summary"]
        assert "视频编辑最靠前的是 样例剪辑甲" in post["summary"]
        assert calls
        assert all("arena.ai" not in url for url in calls[0])


def test_missing_video_board_is_not_invented():
    data = sample_boards()
    data["boards"] = [item for item in data["boards"] if item["key"] != "image-to-video"]
    noscore = video_board(
        "video-edit",
        "LMSYS Chatbot Arena · 视频编辑",
        [["1", "样例剪辑甲", "lab"]],
    )
    noscore["columns"] = ["排名", "模型", "机构"]
    data["boards"] = [item for item in data["boards"] if item["key"] != "video-edit"]
    data["boards"].append(noscore)
    with tempfile.TemporaryDirectory() as tmp:
        posts = Path(tmp) / "posts"
        run_write(data, posts)
        post = load_post(posts)
        text = json.dumps(post, ensure_ascii=False)
        assert "图生视频" not in text
        assert "样例图生甲" not in text
        assert "样例剪辑甲" in text
        assert "这里不补分数" in text
        assert "1423.6" not in text


def test_full_column_has_sections_and_new_pages():
    now = datetime(2026, 12, 21, 12, 30, tzinfo=SH)
    post = build_column(full_boards(), now)
    assert post["slug"] == "2026-w52"
    headings = [section["heading"] for section in post["sections"]]
    assert headings == ["综合对话与能力指数", "开放权重", "视频生成", "编程与 Agent"]
    assert post["highlights"][0].startswith("Arena 前三是")
    assert any("样例编程甲" in item for item in post["highlights"])
    open_arena = block_named(post, "开放权重盲测")
    assert open_arena["entries"][0]["rank"] == "总榜第 24 名"
    assert open_arena["entries"][0]["score"] == "1400.5"
    html = render_column(post)
    assert "本期速览" in html
    assert "综合对话与能力指数" in html
    assert "开放权重" in html
    assert "视频生成" in html
    assert "<h2>编程与 Agent</h2>" in html
    assert 'href="/coding/swe"' in html
    assert 'href="/model/' in html
    assert 'class="ranks"' in html
    assert html.count(VIDEO_NOTE) == 1
    visible = __import__("re").sub(r"<[^>]+>", "", html)
    assert "2026-12-15T12:00:00+08:00" not in visible
    assert 'datetime="2026-12-15T12:00:00+08:00"' in html
    assert "2026 年 12 月 15 日 12:00（上海）" in html
    assert "arena.ai" not in html
    assert "seqandchem" not in html.lower()
    assert "样例编程甲" in html and "70.2" in html
    assert "9999" not in html


def test_column_quotes_coding_and_image_boards_without_inventing():
    data = full_boards()
    data["boards"].extend([
        {
            "page": "coding",
            "key": "webdev",
            "title": "LMSYS Chatbot Arena · WebDev",
            "columns": ARENA_COLS,
            "rows": [
                ["1", "样例网页甲", "lab", "Proprietary", "1800.1", "20", "2026-12-23"],
                ["2", "样例网页乙", "lab", "Proprietary", "1770.4", "12", "2026-12-23"],
            ],
        },
        {
            "page": "coding",
            "key": "agent",
            "title": "LMSYS Chatbot Arena · Agent",
            "columns": ["排名", "模型", "机构", "许可", "Agent 分数", "会话数", "榜单日期"],
            "rows": [["1", "样例智能体", "lab", "Proprietary", "0.349", "90", "2026-12-23"]],
        },
        {
            "page": "coding",
            "key": "artificial-analysis",
            "title": "Artificial Analysis · 编程智能体",
            "columns": ["排名", "模型", "机构", "智能体", "编程智能体指数", "单任务耗时 秒"],
            "rows": [["1", "样例编程智能体", "lab", "Agent", "72.4", "18"]],
        },
        {
            "page": "coding",
            "key": "terminal-bench",
            "title": "Terminal-Bench 4.1",
            "columns": ["排名", "模型", "机构", "智能体", "解决率 %", "试验次数", "日期"],
            "rows": [["1", "样例终端", "lab", "Agent", "71.21", "330", "2026-12-21"]],
            "kept_previous": True,
            "rows_at": "2026-12-21T12:00:00+08:00",
        },
        {
            "page": "image",
            "key": "arena",
            "title": "LMSYS Chatbot Arena · 文生图",
            "columns": ARENA_COLS,
            "rows": [
                ["1", "样例生图甲", "lab", "Proprietary", "1428.5", "30", "2026-12-16"],
                ["2", "样例生图乙", "lab", "Proprietary", "1400.0", "8", "2026-12-16"],
            ],
        },
        {
            "page": "image",
            "key": "image-edit",
            "title": "LMSYS Chatbot Arena · 图像编辑",
            "columns": ARENA_COLS,
            "rows": [["1", "样例修图甲", "lab", "Proprietary", "1390.2", "11", "2026-12-16"]],
        },
        {
            "page": "image",
            "key": "artificial-analysis",
            "title": "Artificial Analysis · 文生图",
            "columns": ["排名", "模型", "机构", "权重", "Elo", "出场次数", "发布"],
            "rows": [["1", "样例文生图指数", "lab", "闭源", "1188.0", "5400", "Dec 2026"]],
        },
        {
            "page": "image",
            "key": "editing",
            "title": "Artificial Analysis · 图像编辑",
            "columns": ["排名", "模型", "机构", "权重", "Elo", "出场次数", "发布"],
            "rows": [["1", "样例修图指数", "lab", "闭源", "1220.0", "6762", "Nov 2026"]],
        },
    ])
    post = build_column(data, datetime(2026, 12, 21, 12, 30, tzinfo=SH))
    headings = [section["heading"] for section in post["sections"]]
    assert headings == ["综合对话与能力指数", "开放权重", "视频生成", "编程与 Agent", "生图与修图"]
    text = json.dumps(post, ensure_ascii=False)
    assert "样例网页甲" in text and "1800.1" in text
    assert "样例智能体" in text and "0.349" in text
    assert "样例编程智能体" in text and "72.4" in text
    assert "样例终端" in text and "71.21" in text
    assert "样例生图甲" in text and "1428.5" in text
    assert "样例修图甲" in text and "1390.2" in text
    assert "样例文生图指数" in text and "1188.0" in text
    assert "样例修图指数" in text and "1220.0" in text
    assert "虚构编程甲" not in text
    assert "9999.9" not in text
    assert "arena.ai" not in text
    assert "artificialanalysis.ai" not in text
    assert "tbench.ai" not in text
    assert "seqandchem" not in text.lower()
    webdev = block_named(post, "WebDev")
    agent = block_named(post, "Agent")
    coding_index = block_named(post, "编程智能体")
    terminal = block_named(post, "Terminal-Bench")
    image = block_named(post, "文生图")
    image_edit = block_named(post, "图像编辑")
    image_index = block_named(post, "文生图指数")
    editing = block_named(post, "图像编辑指数")
    assert webdev["href"] == "/coding/webdev"
    assert agent["href"] == "/coding/agent"
    assert coding_index["href"] == "/coding/artificial-analysis"
    assert terminal["href"] == "/coding/terminal-bench"
    assert image["href"] == "/image/arena"
    assert image_edit["href"] == "/image/image-edit"
    assert image_index["href"] == "/image/artificial-analysis"
    assert editing["href"] == "/image/editing"
    assert webdev["entries"][0]["score"] == "1800.1"
    assert webdev["entries"][0]["score_label"] == "Arena 分数"
    assert agent["entries"][0]["score_label"] == "Agent 分数"
    assert coding_index["entries"][0]["score_label"] == "编程智能体指数"
    assert terminal["entries"][0]["score_label"] == "解决率 %"
    assert image_index["entries"][0]["score_label"] == "Elo"
    assert editing["entries"][0]["score_label"] == "Elo"
    assert "2026 年 12 月 21 日 12:00（上海）" in terminal["stale"]
    coding = next(section for section in post["sections"] if section["id"] == "coding")
    image_section = next(section for section in post["sections"] if section["id"] == "image")
    assert [block["key"] for block in coding["boards"]] == [
        "webdev", "agent", "artificial-analysis", "terminal-bench", "swe",
    ]
    assert [block["key"] for block in image_section["boards"]] == [
        "arena", "image-edit", "artificial-analysis", "editing",
    ]
    assert coding["note"] == CODING_NOTE
    assert image_section["note"] == IMAGE_NOTE
    html = render_column(post)
    assert "<h2>编程与 Agent</h2>" in html
    assert "<h2>生图与修图</h2>" in html
    assert 'href="/coding/webdev"' in html
    assert 'href="/image/arena"' in html
    assert html.count(CODING_NOTE) == 1
    assert html.count(IMAGE_NOTE) == 1
    assert "arena.ai" not in html
    assert "seqandchem" not in html.lower()
    assert "WebDev最靠前的是 样例网页甲" in post["summary"]
    assert "文生图最靠前的是 样例生图甲" in post["summary"]


def test_legacy_column_renders_sections_and_one_video_note():
    post = {
        "slug": "2026-w52",
        "title": "2026年第52周：现在最靠前的模型",
        "published": "2026-12-21T12:30:01+08:00",
        "summary": "Arena 前三是样例甲。文生视频最靠前的是样例视频，图生视频最靠前的是样例图。",
        "paragraphs": [
            "这一期看的是 2026-12-21T12:00:15+08:00 这次同步时站上已有的名次。这里说的「最火」，指这些公开榜上最靠前，不是下载量，也不是讨论热度。",
            '人类盲测的 <a href="/rank/arena">Arena 总榜</a> 前三是 <a href="/model/a">样例甲</a>、<a href="/model/b">样例乙</a>、<a href="/model/c">样例丙</a>。分数分别是 1501.2、1490.0、1488.4。这张榜靠匿名投票，名次说明的是人们更常把哪一个判成更好的回答。',
            '综合智力指数的 <a href="/rank/artificial-analysis">Artificial Analysis</a> 第一是 <a href="/model/d">样例丁</a>，指数 61.46。第二、第三是 <a href="/model/e">样例戊</a>、<a href="/model/f">样例己</a>。<a href="/rank/epoch">Epoch 能力指数</a> 第一也是 <a href="/model/d">样例丁</a>（174.70），紧随的是 <a href="/model/e">样例戊</a>（172.51）。两者的分数区间有重叠，名次差不要看成绝对差距。',
            '同一批模型在不同榜上的顺序并不一样。Arena 最前面是 <a href="/model/a">样例甲</a>，智力指数和能力指数更靠前的是 <a href="/model/d">样例丁</a>。<a href="/rank/livebench">LiveBench</a> 综合第一是 <a href="/model/g">样例庚</a>，综合分 85.7。这张榜会换题目，用来看长任务，不和投票榜混成一件事。',
            '开放权重里，<a href="/open/artificial-analysis">Artificial Analysis 开源榜</a> 第一是 <a href="/model/h">样例辛</a>，指数 37.67，低于闭源第一的 61.46。后面是 <a href="/model/i">样例壬</a>、<a href="/model/j">样例癸</a>。<a href="/open/arena">Arena 开源榜</a> 上最靠前的是 <a href="/model/k">样例子</a>，总榜第 24 名，分数 1488.0。这一页的名次是总榜原名次，空号是去掉的闭源模型。',
            '文生视频的 <a href="/video/arena">文生视频榜</a> 前三是 <a href="/model/v1">样例视频</a>、<a href="/model/v2">样例视频乙</a>、<a href="/model/v3">样例视频丙</a>。Arena 分数分别是 1594.8、1539.4、1513.3。' + LEGACY_VIDEO_NOTE,
            '图生视频的 <a href="/video/image-to-video">图生视频榜</a> 前三是 <a href="/model/v1">样例视频</a>、<a href="/model/i2">样例图</a>、<a href="/model/i3">样例图乙</a>。Arena 分数分别是 1580.3、1507.7、1496.6。' + LEGACY_VIDEO_NOTE,
            '视频编辑的 <a href="/video/video-edit">视频编辑榜</a> 前三是 <a href="/model/v1">样例视频</a>、<a href="/model/e2">样例剪</a>、<a href="/model/e3">样例剪乙</a>。Arena 分数分别是 1450.9、1424.4、1412.9。' + LEGACY_VIDEO_NOTE,
        ],
    }
    html = render_column(post)
    assert "本期速览" in html
    assert "<h2>综合对话与能力指数</h2>" in html
    assert "<h2>开放权重</h2>" in html
    assert "<h2>视频生成</h2>" in html
    assert "1501.2" in html and "174.70" in html and "1488.0" in html
    assert "总榜第 24 名" in html
    visible = __import__("re").sub(r"<[^>]+>", "", html)
    assert "2026-12-21T12:00:15+08:00" not in visible
    assert "2026-12-21T12:30:01+08:00" not in visible
    assert "2026 年 12 月 21 日 12:00（上海）" in html
    assert "2026 年 12 月 21 日 12:30（上海）" in html
    assert html.count(VIDEO_NOTE) == 1
    assert LEGACY_VIDEO_NOTE not in html
    assert 'href="https://arena.ai' not in html
    assert "seqandchem" not in html.lower()
    assert 'href="/rank/arena"' in html
    assert 'href="/model/a"' in html


def test_published_post_is_not_rewritten():
    slug = week_slug()
    marker = "已发布正文，不讨论视频。"
    with tempfile.TemporaryDirectory() as tmp:
        posts = Path(tmp) / "posts"
        posts.mkdir()
        path = posts / f"{slug}.json"
        original = {"slug": slug, "paragraphs": [marker], "summary": marker}
        path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        calls = run_write(sample_boards(), posts)
        saved = json.loads(path.read_text(encoding="utf-8"))
        assert saved == original
        assert calls == []
        assert "样例文生甲" not in path.read_text(encoding="utf-8")


def test_rendered_column_page_keeps_constraints():
    post = build_column(full_boards(), datetime(2026, 12, 21, 12, 30, tzinfo=SH))
    original = server.load_post
    server.load_post = lambda slug: post if slug == "2026-w52" else None
    try:
        html, status = server.blog_post("2026-w52")
    finally:
        server.load_post = original
    assert status == 200
    body = html.split("<body>", 1)[1].split("</body>", 1)[0]
    assert "本期速览" in body
    assert ">榜单跟踪<" in body
    assert "seqandchem" not in body.lower()
    assert "arena.ai" not in html
    assert "artificialanalysis.ai" not in html
    csp = dict(server.SECURITY_HEADERS)["Content-Security-Policy"]
    assert "script-src 'none'" in csp
    assert "style-src 'unsafe-inline'" in csp
    assert "script-src 'unsafe-inline'" not in csp


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"passed {len(tests)}")


if __name__ == "__main__":
    main()
