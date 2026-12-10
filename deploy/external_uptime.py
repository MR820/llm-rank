#!/usr/bin/env python3
"""Best-effort external uptime probe for GitHub Actions.

The Cloudflare Worker ``llm-rank-uptime`` and the on-host cron are the primary
checks. This script is only the secondary probe. Check targets have no default
URLs. Notify has no default webhook: a set ``FEISHU_WEBHOOK`` uses the custom
bot, otherwise the three Feishu app credentials send the same text through the
app IM API, and if those are absent the process exits 0. Tests pass their own
API URLs and never call Feishu.

Each ``--page`` must return HTTP 200. Each ``--health`` URL must return HTTP
200 with a body of ``ok`` (the live ``/healthz`` and ``/readyz`` responses).
The homepage ``最近同步`` time and each board page ``记录时间`` must be
timezone-aware and younger than 36 hours. A page that renders HTTP 200 while
the noon sync is stale is still a failure. The stamp may be the raw ISO text
after the marker, or the ``datetime`` attribute of a following ``<time>``.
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

# Feishu app IM endpoints used when the custom-bot webhook is unset.
# These are API hosts, not credentials. Tests pass their own URLs.
FEISHU_TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
FEISHU_MESSAGE_URL = "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id"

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


def extract_stamp(html: str, marker: str) -> str | None:
    """ISO stamp after a marker: ``<time datetime>`` or the historical raw text."""
    pos = html.find(marker)
    if pos < 0:
        return None
    window = html[pos + len(marker): pos + len(marker) + 500]
    tagged = re.search(r"""datetime=["']""" + _STAMP, window)
    if tagged:
        return tagged.group(1)
    legacy = re.match(r"\s*" + _STAMP, window)
    if legacy:
        return legacy.group(1)
    return None


def stamp_error(
    label: str,
    html: str,
    marker: str,
    now: datetime,
    max_age: timedelta,
) -> str | None:
    found = extract_stamp(html, marker)
    if not found:
        return f"{label} timestamp missing"
    stamp = parse_stamp(found)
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


def _json_object(body: bytes) -> dict | None:
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _rejected_code(parsed: dict | None):
    if not isinstance(parsed, dict):
        return None
    for key in ("StatusCode", "code"):
        if key in parsed and parsed[key] not in (0, "0"):
            return key, parsed[key]
    return None


def notify_webhook(webhook: str, secret: str, text: str, timeout: float) -> int:
    payload = build_feishu_payload(text, secret)
    status, body = _request(
        webhook,
        json.dumps(payload).encode(),
        _probe_headers("application/json", {"Content-Type": "application/json"}),
        timeout,
    )
    parsed = _json_object(body)
    rejected = _rejected_code(parsed)
    if status != 200 or rejected:
        if rejected:
            print(f"feishu notify rejected {rejected[0]}={rejected[1]}", file=sys.stderr)
        else:
            print(f"feishu notify HTTP {status}", file=sys.stderr)
        return 1
    print(f"feishu notify HTTP {status}")
    return 0


def notify_app(
    app_id: str,
    app_secret: str,
    open_id: str,
    text: str,
    timeout: float,
    token_url: str = FEISHU_TOKEN_URL,
    message_url: str = FEISHU_MESSAGE_URL,
) -> int:
    """Send via the Feishu app IM API, the same two calls as the on-host cron."""
    status, body = _request(
        token_url,
        json.dumps({"app_id": app_id, "app_secret": app_secret}).encode(),
        _probe_headers("application/json", {"Content-Type": "application/json"}),
        timeout,
    )
    parsed = _json_object(body)
    token = parsed.get("tenant_access_token") if parsed else None
    rejected = _rejected_code(parsed)
    if status != 200 or rejected or not isinstance(token, str) or not token:
        if rejected:
            print(f"feishu tenant_access_token rejected {rejected[0]}={rejected[1]}", file=sys.stderr)
        elif status != 200:
            print(f"feishu tenant_access_token HTTP {status}", file=sys.stderr)
        else:
            print("feishu tenant_access_token missing", file=sys.stderr)
        return 1
    message = {
        "receive_id": open_id,
        "msg_type": "text",
        "content": json.dumps({"text": text}, ensure_ascii=False),
    }
    status, body = _request(
        message_url,
        json.dumps(message, ensure_ascii=False).encode(),
        _probe_headers(
            "application/json",
            {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
        ),
        timeout,
    )
    parsed = _json_object(body)
    rejected = _rejected_code(parsed)
    if status != 200 or rejected or parsed is None:
        if rejected:
            print(f"feishu notify rejected {rejected[0]}={rejected[1]}", file=sys.stderr)
        else:
            print(f"feishu notify HTTP {status}", file=sys.stderr)
        return 1
    print(f"feishu app notify HTTP {status}")
    return 0


def notify(
    webhook: str,
    secret: str,
    text: str,
    timeout: float,
    app_id: str = "",
    app_secret: str = "",
    open_id: str = "",
    token_url: str = FEISHU_TOKEN_URL,
    message_url: str = FEISHU_MESSAGE_URL,
) -> int:
    """Webhook first, then the Feishu app, then Actions' own failure record.

    A configured ``FEISHU_WEBHOOK`` always wins. The app path runs only when
    that webhook is empty and ``FEISHU_APP_ID``, ``FEISHU_APP_SECRET``, and
    ``FEISHU_OPEN_ID`` are all set. Anything else exits 0.
    """
    if (webhook or "").strip():
        return notify_webhook(webhook.strip(), secret, text, timeout)
    app_id = (app_id or "").strip()
    app_secret = (app_secret or "").strip()
    open_id = (open_id or "").strip()
    if app_id and app_secret and open_id:
        return notify_app(app_id, app_secret, open_id, text, timeout, token_url, message_url)
    print("FEISHU_WEBHOOK is not configured; relying on GitHub Actions failure notifications.")
    if any((app_id, app_secret, open_id)):
        print("Feishu app credentials are incomplete.")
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

    alert = sub.add_parser("notify", help="Send a failure text to Feishu")
    alert.add_argument("--text", required=True)
    alert.add_argument("--webhook", default=os.environ.get("FEISHU_WEBHOOK", ""))
    alert.add_argument("--token-url", default=FEISHU_TOKEN_URL)
    alert.add_argument("--message-url", default=FEISHU_MESSAGE_URL)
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
    return notify(
        args.webhook,
        secret,
        args.text,
        args.timeout,
        app_id=os.environ.get("FEISHU_APP_ID", ""),
        app_secret=os.environ.get("FEISHU_APP_SECRET", ""),
        open_id=os.environ.get("FEISHU_OPEN_ID", ""),
        token_url=args.token_url,
        message_url=args.message_url,
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.URLError as exc:
        print(f"notify request failed: {exc.__class__.__name__}", file=sys.stderr)
        sys.exit(1)
