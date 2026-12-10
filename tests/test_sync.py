#!/usr/bin/env python3
"""IndexNow targets for a changed sync, without calling the network."""

import io
import sys
import urllib.error
import urllib.parse
from email.message import Message
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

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
    assert urls[:6] == [
        SITE + "/",
        SITE + "/rank",
        SITE + "/open",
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
    assert urls[:6] == [
        SITE + "/",
        SITE + "/rank",
        SITE + "/open",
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


def main():
    tests = [value for name, value in globals().items() if name.startswith("test_") and callable(value)]
    for test in tests:
        test()
        print("ok", test.__name__)
    print(f"passed {len(tests)}")


if __name__ == "__main__":
    main()
