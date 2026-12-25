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
    assert urls[:9] == [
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
    assert urls[:9] == [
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


def test_arena_coding_and_image_configs_are_the_published_overall_boards():
    coding = {item["key"]: item for item in sync.ARENA_CODING_BOARDS}
    image = {item["key"]: item for item in sync.ARENA_IMAGE_BOARDS}
    assert list(coding) == ["webdev", "agent"]
    assert coding["webdev"]["config"] == "webdev"
    assert coding["agent"]["config"] == "agent"
    assert list(image) == ["arena", "image-edit"]
    assert image["arena"]["config"] == "text_to_image"
    assert image["image-edit"]["config"] == "image_edit"
    for item in sync.ARENA_CODING_BOARDS + sync.ARENA_IMAGE_BOARDS:
        assert "http" not in item["about"]
        assert item["title"].startswith("LMSYS Chatbot Arena · ")
        assert item["source_url"].startswith("https://")


def test_arena_rows_fallback_keeps_overall_when_filter_fails():
    calls = []

    def fake(url, timeout=60, attempts=None):
        calls.append(url)
        if "/filter?" in url:
            raise TimeoutError("filter down")
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        offset = int(query.get("offset", ["0"])[0])
        if offset:
            return {"num_rows_total": 3, "rows": []}
        return {
            "num_rows_total": 3,
            "rows": [
                {"row": {"rank": 2, "model_name": "乙", "category": "webdev", "rating": 1}},
                {"row": {"rank": 1, "model_name": "甲", "category": "overall", "rating": 9}},
                {"row": {"rank": 3, "model_name": "丙", "category": "", "rating": 8}},
            ],
        }

    old = sync.hf_filter
    sync.hf_filter = fake
    try:
        rows = sync.load_arena_config("webdev", "empty")
    finally:
        sync.hf_filter = old
    assert [row["model_name"] for row in rows] == ["甲", "丙"]
    assert any("/filter?" in url for url in calls)
    assert any("/rows?" in url for url in calls)


def test_aa_image_parser_keeps_the_table_with_most_appearances():
    small = (
        '[{"formatted":{"rank":1,"elo":"1100","appearances":"10","released":"Jan 2026"},'
        '"values":{"id":"a","name":"SmallTable","url":null,"rank":0,"elo":1100.2,"appearances":10,'
        '"creator":{"id":"1","name":"Lab"},"openWeightsUrl":null}}]'
    )
    big = (
        '[{"formatted":{"rank":1,"elo":"1265","appearances":"6,391","released":"Nov 2026"},'
        '"values":{"id":"b","name":"MainAlpha","url":null,"rank":0,"elo":1265.42,"appearances":6391,'
        '"creator":{"id":"2","name":"OpenAI"},"openWeightsUrl":null}},'
        '{"formatted":{"rank":2,"elo":"1200","appearances":"100","released":"Oct 2026"},'
        '"values":{"id":"c","name":"MainBeta","url":null,"rank":1,"elo":1200.1,"appearances":100,'
        '"creator":{"id":"3","name":"Lab"},"openWeightsUrl":"https://example.invalid/w"}}]'
    )
    blob = small + big
    escaped = blob.replace("\\", "\\\\").replace('"', '\\"')
    html = '<script>self.__next_f.push([1,"' + escaped + '"])</script>'
    rows = sync.format_aa_image(sync.aa_image_table(html))
    assert [row[1] for row in rows] == ["MainAlpha", "MainBeta"]
    assert rows[0][:5] == [1, "MainAlpha", "OpenAI", "闭源", "1265.4"]
    assert rows[1][3] == "开源权重"
    assert "SmallTable" not in {row[1] for row in rows}


def test_aa_coding_and_tbench_parsers_keep_source_order():
    coding_blob = (
        '{"displayLabel":"AgentB - ModelB","agentName":"AgentB","provider":"b",'
        '"agentCreator":{"name":"LabB"},"isUnavailable":false,"indexScore":0.51,'
        '"mean":{"agentWallTimeSec":12.2}}'
        '{"displayLabel":"AgentA - ModelA","agentName":"AgentA","provider":"a",'
        '"agentCreator":{"name":"LabA"},"isUnavailable":false,"indexScore":0.6022,'
        '"mean":{"agentWallTimeSec":30}}'
        '{"displayLabel":"Retired","agentName":"Retired","provider":"x",'
        '"agentCreator":{"name":"LabX"},"isUnavailable":true,"indexScore":0.99,'
        '"mean":{"agentWallTimeSec":1}}'
    )
    escaped = coding_blob.replace("\\", "\\\\").replace('"', '\\"')
    html = '<script>self.__next_f.push([1,"' + escaped + '"])</script>'
    rows = sync.format_aa_coding(sync.aa_coding_agents(html))
    assert [row[1] for row in rows] == ["AgentA - ModelA", "AgentB - ModelB"]
    assert rows[0][4] == "60.2"
    assert "Retired" not in {row[1] for row in rows}

    tbench_blob = (
        '{"rows":['
        '{"rank":2,"metadata":{"date":"2026-12-21","model_org":{"label":"Anthropic"},'
        '"agent_display":{"label":"Claude Code"},"model_display":{"label":"Opus 5.6"}},'
        '"metrics":{"accuracy":70.3,"n_trials":330}},'
        '{"rank":1,"metadata":{"date":"2026-11-17","model_org":{"label":"GitHub"},'
        '"agent_display":{"label":"GitHub Copilot"},"model_display":{"label":"Copilot Fusion"}},'
        '"metrics":{"accuracy":71.21,"n_trials":330}}'
        "]}"
    )
    escaped = tbench_blob.replace("\\", "\\\\").replace('"', '\\"')
    html = '<script>self.__next_f.push([1,"' + escaped + '"])</script>'
    formatted = sync.format_tbench(sync.tbench_rows(html))
    assert formatted[0][:5] == [1, "GitHub Copilot · Copilot Fusion", "GitHub", "GitHub Copilot", "71.21"]
    assert formatted[1][1] == "Claude Code · Opus 5.6"
    whole = sync.format_tbench([{"rank": 1, "name": "Codex · GPT-6 Astra", "org": "OpenAI", "agent": "Codex", "accuracy": 60, "trials": 330, "date": "2026-09-03"}])
    assert whole[0][4] == "60.00"


def test_agent_arena_rows_keep_source_score():
    rows, date = sync.format_arena_agent([
        {"rank": 2, "model_name": "乙", "organization": "b", "license": "MIT", "score": 0.2, "session_count": 3, "leaderboard_publish_date": "2026-12-23"},
        {"rank": 1, "model_name": "甲", "organization": "a", "license": "Proprietary", "score": 0.3493, "session_count": 9, "leaderboard_publish_date": "2026-12-23"},
    ])
    assert date == "2026-12-23"
    assert rows[0][:5] == [1, "甲", "a", "Proprietary", "0.349"]
    assert rows[1][1] == "乙"


def test_unchanged_coding_ranks_do_not_write_a_snapshot():
    cols = ["排名", "模型", "机构", "智能体", "解决率 %", "试验次数", "日期"]
    base = ["1", "样例编程", "lab", "Agent", "71.21", "330", "2026-12-21"]
    trials_only = ["1", "样例编程", "lab", "Agent", "71.21", "400", "2026-12-22"]
    score_changed = ["1", "样例编程", "lab", "Agent", "70.30", "330", "2026-12-21"]
    assert sync.content_hash(cols, [base]) == sync.content_hash(cols, [trials_only])
    assert sync.content_hash(cols, [base]) != sync.content_hash(cols, [score_changed])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        old_data, old_hist = sync.DATA, sync.HIST
        sync.DATA = root / "boards.json"
        sync.HIST = root / "history"
        try:
            item = {
                "page": "coding",
                "key": "terminal-bench",
                "title": "Terminal-Bench 4.1",
                "columns": cols,
                "rows": [base],
                "fetched_at": "2026-12-12T12:00:00+08:00",
                "rows_at": "2026-12-12T12:00:00+08:00",
                "error": "",
            }
            sync.record_snapshots([item])
            folder = sync.HIST / "coding" / "terminal-bench"
            assert len(list(folder.glob("*.json"))) == 1
            sync.DATA.write_text(json.dumps({"boards": [item]}, ensure_ascii=False), encoding="utf-8")
            again = dict(item)
            again["rows"] = [trials_only]
            again["fetched_at"] = "2026-12-13T12:00:00+08:00"
            again["rows_at"] = "2026-12-13T12:00:00+08:00"
            sync.record_snapshots([again])
            assert again["changed"] is False
            assert again["status"] == "same"
            assert len(list(folder.glob("*.json"))) == 1
        finally:
            sync.DATA = old_data
            sync.HIST = old_hist


def test_one_source_failure_does_not_stop_the_sync_run():
    names = [
        "fetch_arena", "fetch_aa", "fetch_hf", "fetch_livebench", "fetch_epoch",
        "fetch_open_weights", "fetch_benchlm", "fetch_onyx", "fetch_opencompass",
        "fetch_arena_video", "fetch_arena_agent", "fetch_arena_specialty",
        "fetch_aa_coding", "fetch_tbench", "fetch_aa_image",
    ]
    originals = {name: getattr(sync, name) for name in names}
    old_record = sync.record_snapshots
    old_notify = sync.notify_indexnow
    old_sleep = sync.time.sleep
    old_data = sync.DATA

    def boom(*_args, **_kwargs):
        raise TimeoutError("upstream down")

    def ok_rows(*_args, **_kwargs):
        return [[1, "甲", "1"]], ""

    for name in names:
        setattr(sync, name, ok_rows)
    sync.fetch_tbench = boom
    sync.record_snapshots = lambda boards: None
    sync.notify_indexnow = lambda changed, boards=None: (False, "no-changes")
    sync.time.sleep = lambda _seconds: None
    with tempfile.TemporaryDirectory() as tmp:
        sync.DATA = Path(tmp) / "boards.json"
        try:
            sync.run()
            payload = json.loads(sync.DATA.read_text(encoding="utf-8"))
            by_id = {(item["page"], item["key"]): item for item in payload["boards"]}
            assert by_id[("coding", "terminal-bench")]["error"]
            assert by_id[("coding", "webdev")]["rows"] == [[1, "甲", "1"]]
            assert by_id[("image", "arena")]["rows"] == [[1, "甲", "1"]]
            assert not by_id[("image", "arena")]["error"]
        finally:
            sync.DATA = old_data
            sync.record_snapshots = old_record
            sync.notify_indexnow = old_notify
            sync.time.sleep = old_sleep
            for name, fn in originals.items():
                setattr(sync, name, fn)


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
