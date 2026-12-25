#!/usr/bin/env python3
"""Write this week's column from the rankings already on disk. No invented scores."""

import json
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

from column import build_column
from common import SITE, acquire_lock, submit_indexnow

DATA = Path("/var/lib/llm-rank/boards.json")
POSTS = DATA.parent / "posts"
SH = timezone(timedelta(hours=8))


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
    post = build_column(data, now)
    if not post:
        print("skip: not enough rankings on disk to write a column", flush=True)
        return
    summary = post["summary"]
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
