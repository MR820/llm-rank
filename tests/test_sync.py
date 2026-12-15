#!/usr/bin/env python3
"""IndexNow targets for a changed sync, without calling the network."""

import io
import json
import sys
import tempfile
import urllib.error
import urllib.parse
from email.message import Message
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
import sync  # noqa: E402
from common import INDEXNOW_KEY, SITE, model_slug  # noqa: E402


def board(page, key, rows, columns=None):
    return {
        "page": page,
        "key": key,
        "columns": columns or ["排名", "模型", "平均分"],
        "rows": rows,
    }


def test_notify_submits_model_pages_and_hides_the_key():
    rows = [["1", "样例丙", "55"], ["2", "样例丙", "54"], ["3", "Other Model", "40"]]
    rank_hf = board("rank", "huggingface", rows)
    open_hf = board("open", "huggingface", rows)
    live = board("rank", "livebench", [["1", "样例丙", "70"], ["4", "Other Model", "10"]])
    calls = []

    def fake(urls):
        calls.append(list(urls))
        return True, f"http-200:{len(urls)}"

    ok, detail = sync.notify_indexnow([rank_hf, live], [rank_hf, open_hf, live], submit=fake)
    assert ok and len(calls) == 1
    urls = calls[0]
    assert urls[:7] == [
        SITE + "/",
        SITE + "/rank",
        SITE + "/open",
        SITE + "/video",
        SITE + "/models",
        SITE + "/feed.xml",
        SITE + "/sitemap.xml",
    ]
    assert SITE + "/open/huggingface" in urls
    assert SITE + "/rank/huggingface" not in urls
    assert SITE + "/rank/livebench" in urls
    sample = SITE + "/model/" + urllib.parse.quote(model_slug("样例丙"))
    other = SITE + "/model/" + urllib.parse.quote(model_slug("Other Model"))
    assert urls.count(sample) == 1
    assert urls.count(other) == 1
    assert "models=2" in detail
    assert "capped" not in detail
    assert INDEXNOW_KEY not in detail
    assert all(INDEXNOW_KEY not in url for url in urls)

    split = board("rank", "huggingface", [["9", "别的模型", "1"]])
    calls.clear()
    ok, detail = sync.notify_indexnow([split], [split, open_hf], submit=fake)
    assert ok
    assert SITE + "/rank/huggingface" in calls[0]
    assert SITE + "/open/huggingface" not in calls[0]
    assert INDEXNOW_KEY not in detail


def test_model_url_cap_keeps_section_urls():
    names = [f"Model{i}" for i in range(5)]
    changed = [board("open", "onyx", [[str(i), name, "1"] for i, name in enumerate(names, 1)])]
    calls = []

    def fake(urls):
        calls.append(list(urls))
        return False, "http-422"

    ok, detail = sync.notify_indexnow(changed, changed, submit=fake, limit=2)
    assert not ok
    urls = calls[0]
    assert urls[:7] == [
        SITE + "/",
        SITE + "/rank",
        SITE + "/open",
        SITE + "/video",
        SITE + "/models",
        SITE + "/feed.xml",
        SITE + "/sitemap.xml",
    ]
    assert SITE + "/open/onyx" in urls
    model_urls = [url for url in urls if "/model/" in url]
    assert model_urls == [
        SITE + "/model/" + urllib.parse.quote(model_slug(names[0])),
        SITE + "/model/" + urllib.parse.quote(model_slug(names[1])),
    ]
    assert "models=2 capped" in detail
    assert INDEXNOW_KEY not in detail
    assert all(INDEXNOW_KEY not in url for url in urls)


def test_notify_skips_submit_when_nothing_changed():
    calls = []
    ok, detail = sync.notify_indexnow([], submit=lambda urls: calls.append(urls) or (True, "x"))
    assert ok is False
    assert detail == "no-changes"
    assert calls == []


def test_submit_indexnow_detail_omits_the_key():
    class Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def opener(req, timeout=15):
        opener.body = req.data.decode()
        return Resp()

    ok, detail = sync.submit_indexnow([SITE + "/models", "/rank"], opener=opener)
    assert ok
    assert detail == "http-200:2"
    assert INDEXNOW_KEY in opener.body
    assert INDEXNOW_KEY not in detail

    def fail(req, timeout=15):
        raise urllib.error.HTTPError(
            "https://api.indexnow.org/indexnow",
            422,
            "no",
            Message(),
            io.BytesIO(b"ignored"),
        )

    ok, detail = sync.submit_indexnow([SITE + "/"], opener=fail)
    assert not ok
    assert detail == "http-422"
    assert INDEXNOW_KEY not in detail


VIDEO_COLS = ["排名", "模型", "机构", "许可", "Arena 分数", "票数", "榜单日期"]


def test_indexnow_includes_every_section_and_a_changed_video_board():
    for key in server.PAGES:
        assert SITE + "/" + key in sync.indexnow_targets([board("rank", "livebench", [["1", "甲", "1"]])])[0]
    video = board("video", "arena", [["1", "样例视频", "1500.0"]], VIDEO_COLS)
    live = board("rank", "livebench", [["1", "样例甲", "70"]])
    urls, _, _ = sync.indexnow_targets([live], [live, video])
    assert SITE + "/video" in urls
    assert SITE + "/video/arena" not in urls
    urls, _, _ = sync.indexnow_targets([video], [live, video])
    assert SITE + "/video/arena" in urls
    assert all("arena.ai" not in url for url in urls)
    assert all(INDEXNOW_KEY not in url for url in urls)


def test_video_arena_rows_keep_source_rank():
    rows = [
        {
            "rank": 2, "model_name": "乙", "organization": "b", "license": "MIT",
            "rating": 10.04, "vote_count": 3, "category": "style",
            "leaderboard_publish_date": "2026-11-30",
        },
        {
            "rank": 1, "model_name": "甲", "organization": "a", "license": "Proprietary",
            "rating": 1540.647, "vote_count": 9, "category": "overall",
            "leaderboard_publish_date": "2026-11-30",
        },
        {
            "rank": 3, "model_name": "丙", "organization": "c", "license": "Apache 2.0",
            "rating": 9, "vote_count": 4, "category": "",
            "leaderboard_publish_date": "2026-11-30",
        },
    ]
    kept = sync.arena_overall(rows)
    assert [row["model_name"] for row in kept] == ["甲", "丙"]
    formatted, date = sync.format_arena(kept, False, limit=sync.VIDEO_ROW_LIMIT)
    assert date == "2026-11-30"
    assert formatted[0][:5] == [1, "甲", "a", "Proprietary", "1540.6"]
    assert formatted[1][1] == "丙"
    assert "乙" not in {row[1] for row in formatted}
    many = [
        {
            "rank": i, "model_name": f"m{i}", "organization": "o", "license": "MIT",
            "rating": 1000 - i, "vote_count": 10, "category": "overall",
            "leaderboard_publish_date": "2026-11-30",
        }
        for i in range(1, 46)
    ]
    assert len(sync.format_arena(many, False)[0]) == 40
    assert len(sync.format_arena(many, False, limit=sync.VIDEO_ROW_LIMIT)[0]) == 45


def test_arena_video_configs_are_the_published_overall_boards():
    by_key = {item["key"]: item for item in sync.ARENA_VIDEO_BOARDS}
    assert list(by_key) == ["arena", "image-to-video", "video-edit"]
    assert by_key["arena"]["config"] == "text_to_video"
    assert by_key["image-to-video"]["config"] == "image_to_video"
    assert by_key["video-edit"]["config"] == "video_edit"
    for item in sync.ARENA_VIDEO_BOARDS:
        assert "http" not in item["about"]
        assert item["title"].startswith("LMSYS Chatbot Arena · ")
        assert item["source_url"].startswith("https://")


def test_unchanged_video_ranks_do_not_write_a_snapshot():
    cols = VIDEO_COLS
    base = ["1", "样例视频", "lab", "Proprietary", "1500.0", "20", "2026-11-30"]
    votes_only = ["1", "样例视频", "lab", "Proprietary", "1500.0", "99", "2026-12-01"]
    score_changed = ["1", "样例视频", "lab", "Proprietary", "1490.0", "20", "2026-11-30"]
    assert sync.content_hash(cols, [base]) == sync.content_hash(cols, [votes_only])
    assert sync.content_hash(cols, [base]) != sync.content_hash(cols, [score_changed])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        old_data, old_hist = sync.DATA, sync.HIST
        sync.DATA = root / "boards.json"
        sync.HIST = root / "history"
        try:
            item = {
                "page": "video",
                "key": "arena",
                "title": "LMSYS Chatbot Arena · 文生视频",
                "columns": cols,
                "rows": [base],
                "fetched_at": "2026-12-12T12:00:00+08:00",
                "rows_at": "2026-12-12T12:00:00+08:00",
                "error": "",
            }
            sync.record_snapshots([item])
            assert item["status"] == "first"
            folder = sync.HIST / "video" / "arena"
            assert len(list(folder.glob("*.json"))) == 1
            sync.DATA.write_text(json.dumps({"boards": [item]}, ensure_ascii=False), encoding="utf-8")
            again = {
                "page": "video",
                "key": "arena",
                "title": item["title"],
                "columns": cols,
                "rows": [votes_only],
                "fetched_at": "2026-12-13T12:00:00+08:00",
                "rows_at": "2026-12-13T12:00:00+08:00",
                "error": "",
            }
            sync.record_snapshots([again])
            assert again["changed"] is False
            assert again["status"] == "same"
            assert len(list(folder.glob("*.json"))) == 1
            moved = dict(again)
            moved["rows"] = [score_changed]
            moved["fetched_at"] = "2026-12-14T12:00:00+08:00"
            moved.pop("changed", None)
            moved.pop("status", None)
            moved.pop("snapshots", None)
            sync.DATA.write_text(json.dumps({"boards": [again]}, ensure_ascii=False), encoding="utf-8")
            sync.record_snapshots([moved])
            assert moved["changed"] is True
            assert moved["status"] == "changed"
            assert len(list(folder.glob("*.json"))) == 2
        finally:
            sync.DATA = old_data
            sync.HIST = old_hist


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"passed {len(tests)}")


if __name__ == "__main__":
    main()
