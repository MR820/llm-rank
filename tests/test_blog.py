#!/usr/bin/env python3
"""Weekly posts quote video boards already on disk and do not rewrite published files."""

import json
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import blog  # noqa: E402

SH = timezone(timedelta(hours=8))
ARENA_COLS = ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"]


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


def test_future_post_quotes_video_boards_without_inventing():
    with tempfile.TemporaryDirectory() as tmp:
        posts = Path(tmp) / "posts"
        calls = run_write(sample_boards(), posts)
        post = load_post(posts)
        assert post is not None
        text = "\n".join(post["paragraphs"])
        assert "样例文生甲" in text and "1540.6" in text
        assert "样例文生乙" in text and "1513.5" in text
        assert "样例文生丙" in text and "1510.8" in text
        assert "样例图生甲" in text and "1510.3" in text
        assert "样例图生乙" in text and "1497.8" in text
        assert "样例剪辑甲" in text and "1423.6" in text
        assert "虚构视频甲" not in text
        assert "9999.9" not in text
        assert 'href="/video/arena"' in text
        assert 'href="/video/image-to-video"' in text
        assert 'href="/video/video-edit"' in text
        assert "arena.ai" not in text
        edit = next(p for p in post["paragraphs"] if "视频编辑" in p)
        image = next(p for p in post["paragraphs"] if "图生视频" in p)
        text_to_video = next(p for p in post["paragraphs"] if "文生视频" in p and "前三" in p)
        assert "前三" in text_to_video
        assert "前三" not in edit
        assert "前三" not in image
        assert "Arena 文生视频的名次截至 2026-11-30T12:00:00+08:00" in post["paragraphs"][0]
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
        text = "\n".join(post["paragraphs"])
        assert "图生视频" not in text
        assert "样例图生甲" not in text
        assert "样例剪辑甲" in text
        assert "这里不补分数" in text
        assert "1423.6" not in text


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


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"passed {len(tests)}")


if __name__ == "__main__":
    main()
