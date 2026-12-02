#!/usr/bin/env python3
"""Best-effort external uptime probe for GitHub Actions.

The Cloudflare Worker ``llm-rank-uptime`` and the on-host cron are the primary
checks. This script is only the secondary probe. It has no default URLs and
no default webhook, so tests and local runs cannot reach production or Feishu
unless every target is passed explicitly.

Each ``--page`` must return HTTP 200. Each ``--health`` URL must return HTTP
200 with a body of ``ok`` (the live ``/healthz`` and ``/readyz`` responses).
The homepage ``最近同步`` time and each board page ``记录时间`` must be
timezone-aware and younger than 36 hours. A page that renders HTTP 200 while
the noon sync is stale is still a failure.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# Honest identity for this secondary probe. It replaces urllib's default
# Python-urllib token, which Cloudflare Browser Integrity Check blocks.
# It is not a browser User-Agent.
MONITOR_USER_AGENT = "llm-rank-Uptime/1.0 (GitHub Actions secondary uptime probe)"

# Operators already treat board data older than 36 hours as not ready.
# Exactly 36 hours is still fresh; anything older is stale.
STALE_AFTER = timedelta(hours=36)
FUTURE_SLACK = timedelta(hours=1)

_STAMP = r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2}))"
HOME_MARKER = "最近同步："
BOARD_MARKER = "记录时间："


def _probe_headers(accept: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"User-Agent": MONITOR_USER_AGENT, "Accept": accept}
    if extra:
        headers.update(extra)
    return headers


def feishu_sign(timestamp: str, secret: str) -> str:
    """Feishu custom-bot signature: HMAC-SHA256 of an empty message.

    The key is ``timestamp + newline + secret``.
    """
    key = f"{timestamp}\n{secret}".encode()
    digest = hmac.new(key, b"", hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _request(url: str, data: bytes | None, headers: dict[str, str], timeout: float):
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            return response.status, body
    except urllib.error.HTTPError as exc:
        body = exc.read()
        return exc.code, body


def _path_of(url: str) -> str:
    path = urllib.parse.urlparse(url).path or "/"
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def health_error(name: str, status: int, body: bytes) -> str | None:
    if status != 200:
        return f"{name} HTTP {status}"
    try:
        text = body.decode("utf-8").strip()
    except UnicodeDecodeError:
        return f"{name} body is not ok"
    if text != "ok":
        return f"{name} body is not ok"
    return None


def parse_stamp(value: str) -> datetime | None:
    raw = (value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if stamp.tzinfo is None:
        return None
    return stamp


def stamp_error(
    label: str,
    html: str,
    marker: str,
    now: datetime,
    max_age: timedelta,
) -> str | None:
    match = re.search(re.escape(marker) + r"\s*" + _STAMP, html)
    if not match:
        return f"{label} timestamp missing"
    stamp = parse_stamp(match.group(1))
    if stamp is None:
        return f"{label} timestamp unparsable"
    if stamp > now + FUTURE_SLACK:
        return f"{label} timestamp in the future"
    if stamp < now - max_age:
        shown = stamp.isoformat(timespec="seconds")
        hours = int(max_age.total_seconds() // 3600)
        return f"{label} stale: {shown} is older than {hours}h"
    return None


def run_checks(
    pages: list[str],
    health_urls: list[str],
    home: str,
    boards: list[str],
    timeout: float,
    now: datetime | None = None,
    max_age: timedelta = STALE_AFTER,
) -> list[str]:
    errors: list[str] = []
    current = now or datetime.now(timezone.utc)

    for url in pages:
        name = f"page {_path_of(url)}"
        try:
            status, _body = _request(url, None, _probe_headers("text/html"), timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append(f"{name}: {exc.__class__.__name__}")
            continue
        if status != 200:
            errors.append(f"{name} HTTP {status}")
        else:
            print(f"{name} {status}")

    for url in health_urls:
        name = f"health {_path_of(url)}"
        try:
            status, body = _request(url, None, _probe_headers("text/plain"), timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append(f"{name}: {exc.__class__.__name__}")
            continue
        error = health_error(name, status, body)
        if error:
            errors.append(error)
        else:
            print(f"{name} {status}")

    try:
        status, body = _request(home, None, _probe_headers("text/html"), timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        errors.append(f"homepage last-sync: {exc.__class__.__name__}")
    else:
        if status != 200:
            errors.append(f"homepage last-sync HTTP {status}")
        else:
            html = body.decode("utf-8", "replace")
            error = stamp_error("homepage last-sync", html, HOME_MARKER, current, max_age)
            if error:
                errors.append(error)
            else:
                print("homepage last-sync fresh")

    for url in boards:
        name = f"board {_path_of(url)} record time"
        try:
            status, body = _request(url, None, _probe_headers("text/html"), timeout)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append(f"{name}: {exc.__class__.__name__}")
            continue
        if status != 200:
            errors.append(f"{name} HTTP {status}")
            continue
        html = body.decode("utf-8", "replace")
        error = stamp_error(name, html, BOARD_MARKER, current, max_age)
        if error:
            errors.append(error)
        else:
            print(f"{name} fresh")
    return errors


def build_feishu_payload(text: str, secret: str, timestamp: str | None = None) -> dict:
    payload: dict = {"msg_type": "text", "content": {"text": text}}
    if secret:
        stamp = timestamp if timestamp is not None else str(int(time.time()))
        payload["timestamp"] = stamp
        payload["sign"] = feishu_sign(stamp, secret)
    return payload


def notify(webhook: str, secret: str, text: str, timeout: float) -> int:
    if not webhook:
        print("FEISHU_WEBHOOK is not configured; relying on GitHub Actions failure notifications.")
        return 0
    payload = build_feishu_payload(text, secret)
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        webhook,
        data=body,
        headers=_probe_headers("application/json", {"Content-Type": "application/json"}),
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8", "replace")
        status = response.status
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None
    if isinstance(parsed, dict):
        for key in ("StatusCode", "code"):
            if key in parsed and parsed[key] not in (0, "0"):
                print(f"feishu notify rejected {key}={parsed[key]}", file=sys.stderr)
                return 1
    print(f"feishu notify HTTP {status}")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Secondary llm-rank uptime probe")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="Probe explicitly provided URLs")
    check.add_argument("--page", action="append", required=True, dest="pages")
    check.add_argument("--health", action="append", required=True, dest="health")
    check.add_argument("--home", required=True)
    check.add_argument("--board", action="append", required=True, dest="boards")
    check.add_argument("--max-age-hours", type=float, default=STALE_AFTER.total_seconds() / 3600)
    check.add_argument("--timeout", type=float, default=20)

    alert = sub.add_parser("notify", help="POST a failure text to a Feishu custom-bot webhook")
    alert.add_argument("--text", required=True)
    alert.add_argument("--webhook", default=os.environ.get("FEISHU_WEBHOOK", ""))
    alert.add_argument("--timeout", type=float, default=20)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == "check":
        if not math.isfinite(args.max_age_hours) or args.max_age_hours <= 0:
            parser.error("--max-age-hours must be a positive number")
        errors = run_checks(
            args.pages,
            args.health,
            args.home,
            args.boards,
            args.timeout,
            max_age=timedelta(hours=args.max_age_hours),
        )
        if errors:
            print("uptime check failed:", file=sys.stderr)
            for error in errors:
                print(f"- {error}", file=sys.stderr)
            return 1
        return 0
    secret = os.environ.get("FEISHU_WEBHOOK_SECRET", "")
    return notify(args.webhook, secret, args.text, args.timeout)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.URLError as exc:
        print(f"notify request failed: {exc.__class__.__name__}", file=sys.stderr)
        sys.exit(1)
