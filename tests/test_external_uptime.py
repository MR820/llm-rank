import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy" / "external_uptime.py"
SH = timezone(timedelta(hours=8))


def load_module():
    spec = importlib.util.spec_from_file_location("external_uptime", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UPTIME = load_module()


class ProbeServer:
    def __init__(self, handler, host="127.0.0.1"):
        self.httpd = ThreadingHTTPServer((host, 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def iso(delta):
    return (datetime.now(SH) + delta).isoformat(timespec="seconds")


def page(sync_at, record_at, health="ok\n", status=200):
    html = (
        "<p class='muted'>最近同步：{sync}</p>"
        "<p class=\"muted\">记录时间：{record} · 40 行</p>"
    ).format(sync=sync_at, record=record_at).encode()

    class Handler(BaseHTTPRequestHandler):
        def _note(self):
            state.setdefault("seen", []).append({
                "path": self.path,
                "ua": self.headers.get("User-Agent", ""),
                "accept": self.headers.get("Accept", ""),
                "probe_key": self.headers.get(UPTIME.PROBE_KEY_HEADER),
                "probe_header_names": [
                    name for name, _value in self.headers.items()
                    if name.lower() == UPTIME.PROBE_KEY_HEADER.lower()
                ],
            })

        def do_GET(self):
            self._note()
            if self.path == "/healthz":
                body = health.encode() if isinstance(health, str) else health
                self._send(status, body, "text/plain")
                return
            if self.path == "/readyz":
                self._send(status, health.encode() if isinstance(health, str) else health, "text/plain")
                return
            if self.path == "/down":
                self._send(500, b"no", "text/plain")
                return
            if self.path == "/blocked":
                self._send(403, b"blocked", "text/plain")
                return
            if self.path == "/stale":
                old = iso(timedelta(hours=-48))
                body = (
                    f"<p class='muted'>最近同步：{old}</p>"
                    f"<p class=\"muted\">记录时间：{old} · 40 行</p>"
                ).encode()
                self._send(200, body, "text/html")
                return
            if self.path == "/missing-sync":
                self._send(200, "<p class='muted'>最近同步：尚未同步</p>".encode(), "text/html")
                return
            self._send(200, html, "text/html")

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    return Handler


state = {}


def run_cli(args, env=None):
    merged = os.environ.copy()
    for key in (
        "FEISHU_WEBHOOK",
        "FEISHU_WEBHOOK_SECRET",
        "FEISHU_APP_ID",
        "FEISHU_APP_SECRET",
        "FEISHU_OPEN_ID",
        "UPTIME_PROBE_KEY",
    ):
        merged.pop(key, None)
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        env=merged,
        text=True,
        capture_output=True,
        check=False,
    )


def check_args(base, **overrides):
    fresh = iso(timedelta(hours=-1))
    home = overrides.get("home", base + "/")
    board = overrides.get("board", base + "/rank/arena")
    health = overrides.get("health", base + "/healthz")
    ready = overrides.get("ready", base + "/readyz")
    page_url = overrides.get("page", base + "/")
    return [
        "check",
        "--page", page_url,
        "--page", base + "/rank",
        "--page", base + "/open",
        "--page", base + "/blog",
        "--page", base + "/models",
        "--health", health,
        "--health", ready,
        "--home", home,
        "--board", board,
        "--board", base + "/open/arena",
        "--max-age-hours", "36",
        "--timeout", "2",
    ]


def test_script_has_no_production_or_feishu_defaults():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "seqandchem.com" not in text
    assert "hooks.feishu" not in text
    assert "tenant_access_token/internal" in text
    assert "receive_id_type=open_id" in text
    assert "FEISHU_APP_ID" in text
    assert "FEISHU_APP_SECRET" in text
    assert "FEISHU_OPEN_ID" in text
    assert not re.search(r'FEISHU_APP_SECRET\s*=\s*["\'][^"\']+', text)
    assert "Mozilla/" not in text
    assert "Chrome/" not in text
    assert UPTIME.MONITOR_USER_AGENT.startswith("llm-rank-Uptime/")
    assert "Python-urllib" not in UPTIME.MONITOR_USER_AGENT
    assert UPTIME.STALE_AFTER == timedelta(hours=36)
    shell = (ROOT / "deploy" / "uptime-check.sh").read_text(encoding="utf-8")
    assert "seqandchem.com" not in shell
    assert "FEISHU_APP_SECRET" + "=" not in shell


def test_check_requires_explicit_urls():
    result = run_cli(["check"])
    assert result.returncode != 0
    assert "seqandchem.com" not in result.stdout + result.stderr


def test_host_script_requires_explicit_url():
    script = ROOT / "deploy" / "uptime-check.sh"
    syntax = subprocess.run(["bash", "-n", str(script)], text=True, capture_output=True, check=False)
    assert syntax.returncode == 0, syntax.stderr
    result = subprocess.run(["bash", str(script)], text=True, capture_output=True, check=False)
    assert result.returncode == 2
    combined = result.stdout + result.stderr
    assert "seqandchem.com" not in combined
    assert "usage:" in combined


def test_workflow_is_best_effort_secondary():
    text = (ROOT / ".github" / "workflows" / "uptime.yml").read_text(encoding="utf-8")
    assert "best-effort" in text.lower() or "Best-effort" in text
    assert "not a minute-level SLA" in text
    assert "FEISHU_WEBHOOK" in text
    assert "FEISHU_WEBHOOK_SECRET" in text
    assert "secrets.FEISHU_APP_ID" in text
    assert "secrets.FEISHU_APP_SECRET" in text
    assert "secrets.FEISHU_OPEN_ID" in text
    assert 'cron: "17 */3 * * *"' in text
    assert 'cron: "47 1,7,13,19 * * *"' in text
    assert 'cron: "0 ' not in text
    assert "*/5 * * * *" not in text
    assert "open.feishu.cn" not in text
    assert "hooks.feishu" not in text
    assert "--max-age-hours 36" in text
    assert "if: failure()" in text
    check_step, _, after_check = text.partition("name: Check public pages and sync freshness")
    check_body, _, after_notify = after_check.partition("name: Notify Feishu on failure")
    assert "UPTIME_PROBE_KEY: ${{ secrets.UPTIME_PROBE_KEY }}" in check_body
    notify_body, _, _ = after_notify.partition("name: Record best-effort context")
    assert "UPTIME_PROBE_KEY" not in notify_body


def test_worker_matches_probe_contract():
    text = (ROOT / "deploy" / "cloudflare-uptime-worker" / "worker.mjs").read_text(encoding="utf-8")
    assert "36 * 60 * 60 * 1000" in text
    assert "llm-rank-Uptime/1.0 (Cloudflare Worker primary uptime probe)" in text
    assert "最近同步：" in text
    assert "记录时间：" in text
    assert "/healthz" in text
    assert "/readyz" in text
    assert "/blog" in text
    assert "/models" in text
    assert "/rank/arena" in text
    assert "/open/arena" in text
    assert "FEISHU_WEBHOOK" not in text
    assert "hooks.feishu" not in text
    assert "async fetch(" not in text


def test_stamp_threshold_matches_ready_rule():
    now = datetime(2026, 12, 4, 0, 0, tzinfo=SH)
    fresh = "<p class='muted'>最近同步：2026-12-02T12:00:00+08:00</p>"
    assert UPTIME.stamp_error("homepage last-sync", fresh, UPTIME.HOME_MARKER, now, UPTIME.STALE_AFTER) is None
    edge = "<p class='muted'>最近同步：2026-12-02T12:00:00+08:00</p>"
    just_over = datetime(2026, 12, 4, 0, 0, 1, tzinfo=SH)
    stale = UPTIME.stamp_error("homepage last-sync", edge, UPTIME.HOME_MARKER, just_over, UPTIME.STALE_AFTER)
    assert stale is not None and "stale" in stale
    missing = "<p class='muted'>最近同步：尚未同步</p>"
    assert "timestamp missing" in UPTIME.stamp_error(
        "homepage last-sync", missing, UPTIME.HOME_MARKER, now, UPTIME.STALE_AFTER
    )
    future = "<p class='muted'>最近同步：2026-12-04T06:00:00+08:00</p>"
    assert "in the future" in UPTIME.stamp_error(
        "homepage last-sync", future, UPTIME.HOME_MARKER, now, UPTIME.STALE_AFTER
    )
    naive = "<p class=\"muted\">记录时间：2026-12-03T12:00:00 · 1 行</p>"
    assert "timestamp missing" in UPTIME.stamp_error(
        "board record time", naive, UPTIME.BOARD_MARKER, now, UPTIME.STALE_AFTER
    )
    wrapped = (
        "<p class='muted'>最近同步："
        "<time datetime=\"2026-12-03T12:00:00+08:00\">2026-12-03 12:00（上海）</time></p>"
    )
    assert UPTIME.stamp_error(
        "homepage last-sync", wrapped, UPTIME.HOME_MARKER, now, UPTIME.STALE_AFTER
    ) is None


def test_rendered_sync_time_stays_probeable():
    sys.path.insert(0, str(ROOT))
    import server
    stamp = (datetime.now(SH) - timedelta(hours=2)).isoformat(timespec="seconds")
    data = {
        "synced_at": stamp,
        "boards": [{
            "page": "rank",
            "key": "arena",
            "title": "Arena",
            "source_name": "Arena",
            "about": "盲测。",
            "columns": ["排名", "模型"],
            "rows": [["1", "甲"]],
            "fetched_at": stamp,
            "rows_at": stamp,
            "at": stamp,
        }],
    }
    home = server.home(data)
    board, status = server.board_page(data, "rank", "arena")
    assert status == 200
    now = datetime.now(SH)
    assert UPTIME.stamp_error("homepage last-sync", home, UPTIME.HOME_MARKER, now, UPTIME.STALE_AFTER) is None
    assert UPTIME.stamp_error("board record time", board, UPTIME.BOARD_MARKER, now, UPTIME.STALE_AFTER) is None
    assert "（上海）" in home and "（上海）" in board
    assert f'datetime="{stamp}"' in home
    assert f'datetime="{stamp}"' in board


def test_health_body_must_be_ok():
    assert UPTIME.health_error("health /healthz", 200, b"ok\n") is None
    assert UPTIME.health_error("health /readyz", 200, b"ok") is None
    assert "body is not ok" in UPTIME.health_error("health /readyz", 200, b"stale\n")
    assert "HTTP 503" in UPTIME.health_error("health /readyz", 503, b"stale\n")


def test_successful_local_probe():
    global state
    state = {"seen": []}
    fresh = iso(timedelta(hours=-1))
    server = ProbeServer(page(fresh, fresh))
    try:
        result = run_cli(check_args(server.base))
    finally:
        server.close()
    assert result.returncode == 0, result.stderr
    assert "homepage last-sync fresh" in result.stdout
    assert "health /readyz 200" in result.stdout
    assert "board /open/arena record time fresh" in result.stdout
    for item in state["seen"]:
        assert item["ua"] == UPTIME.MONITOR_USER_AGENT
        assert not item["ua"].startswith("Python-urllib")
        assert item["probe_key"] is None
        assert item["probe_header_names"] == []
    accepts = {item["path"]: item["accept"] for item in state["seen"]}
    assert accepts["/"] == "text/html"
    assert accepts["/healthz"] == "text/plain"


def test_stale_sync_and_bad_health_fail():
    fresh = iso(timedelta(hours=-1))
    server = ProbeServer(page(fresh, fresh))
    try:
        base = server.base
        stale = run_cli(check_args(base, home=base + "/stale", board=base + "/stale"))
        missing = run_cli(check_args(base, home=base + "/missing-sync"))
        down = run_cli(check_args(base, page=base + "/blocked", health=base + "/down", ready=base + "/down"))
        refused = run_cli(check_args("http://127.0.0.1:1", home="http://127.0.0.1:1/", board="http://127.0.0.1:1/rank/arena",
                                     health="http://127.0.0.1:1/healthz", ready="http://127.0.0.1:1/readyz",
                                     page="http://127.0.0.1:1/"))
    finally:
        server.close()
    assert stale.returncode == 1
    assert "homepage last-sync stale" in stale.stderr
    assert "board /stale record time stale" in stale.stderr
    assert missing.returncode == 1
    assert "homepage last-sync timestamp missing" in missing.stderr
    assert down.returncode == 1
    assert "page /blocked HTTP 403" in down.stderr
    assert "health /down HTTP 500" in down.stderr
    assert "seqandchem.com" not in refused.stderr
    assert refused.returncode == 1


def test_bad_ready_body_fails_even_when_status_is_200():
    fresh = iso(timedelta(hours=-1))
    server = ProbeServer(page(fresh, fresh, health="stale\n"))
    try:
        result = run_cli(check_args(server.base))
    finally:
        server.close()
    assert result.returncode == 1
    assert "health /healthz body is not ok" in result.stderr
    assert "health /readyz body is not ok" in result.stderr


def test_feishu_sign_and_local_notify():
    sign = UPTIME.feishu_sign("1700000000", "test-secret")
    assert sign == "mbm4Y4oluIPQ00qlBIhX8vAZ0EKv3nw0LuTb91jPL84="
    payload = UPTIME.build_feishu_payload("hello", "test-secret", timestamp="1700000000")
    assert payload["sign"] == sign
    assert payload["timestamp"] == "1700000000"
    assert payload["msg_type"] == "text"
    assert "sign" not in UPTIME.build_feishu_payload("hello", "")

    captured = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            captured["body"] = json.loads(self.rfile.read(length).decode())
            captured["ua"] = self.headers.get("User-Agent", "")
            captured["path"] = self.path
            body = b'{"StatusCode":0}'
            if self.path == "/reject":
                body = b'{"code":19001}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ProbeServer(Handler)
    try:
        skipped = run_cli(["notify", "--text", "hello"])
        accepted = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/hook", "--timeout", "2"],
            env={"FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
        accepted_body = dict(captured["body"])
        accepted_ua = captured["ua"]
        rejected = run_cli(
            ["notify", "--text", "hello", "--webhook", server.base + "/reject", "--timeout", "2"],
            env={"FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
    finally:
        server.close()

    assert skipped.returncode == 0
    assert "FEISHU_WEBHOOK is not configured" in skipped.stdout
    assert accepted.returncode == 0, accepted.stderr
    assert accepted_body["content"]["text"] == "hello"
    assert accepted_body["sign"] == UPTIME.feishu_sign(accepted_body["timestamp"], "test-secret")
    assert accepted_ua == UPTIME.MONITOR_USER_AGENT
    assert "test-secret" not in accepted.stdout + accepted.stderr
    assert rejected.returncode == 1
    assert "code=19001" in rejected.stderr


def test_app_notify_when_webhook_unset_and_webhook_wins():
    posts = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            posts.append({
                "path": self.path,
                "body": json.loads(raw.decode()),
                "auth": self.headers.get("Authorization", ""),
                "ua": self.headers.get("User-Agent", ""),
            })
            if self.path == "/token":
                body = b'{"code":0,"tenant_access_token":"tenant-token"}'
            elif self.path == "/token-bad":
                body = b'{"code":99991663,"msg":"invalid"}'
            elif self.path == "/token-empty":
                body = b'{"code":0}'
            elif self.path == "/message-bad":
                body = b'{"code":19001}'
            else:
                body = b'{"code":0,"msg":"success"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    app_env = {
        "FEISHU_APP_ID": "app-id",
        "FEISHU_APP_SECRET": "app-secret",
        "FEISHU_OPEN_ID": "ou_test",
    }
    server = ProbeServer(Handler)
    try:
        base = server.base
        sent = run_cli(
            [
                "notify",
                "--text",
                "hello",
                "--token-url",
                base + "/token",
                "--message-url",
                base + "/message",
                "--timeout",
                "2",
            ],
            env=app_env,
        )
        sent_posts = list(posts)
        posts.clear()
        preferred = run_cli(
            [
                "notify",
                "--text",
                "hello",
                "--webhook",
                base + "/hook",
                "--token-url",
                base + "/token",
                "--message-url",
                base + "/message",
                "--timeout",
                "2",
            ],
            env={**app_env, "FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
        preferred_posts = list(posts)
        posts.clear()
        bad_token = run_cli(
            [
                "notify",
                "--text",
                "hello",
                "--token-url",
                base + "/token-bad",
                "--message-url",
                base + "/message",
                "--timeout",
                "2",
            ],
            env=app_env,
        )
        bad_token_posts = list(posts)
        posts.clear()
        empty_token = run_cli(
            [
                "notify",
                "--text",
                "hello",
                "--token-url",
                base + "/token-empty",
                "--message-url",
                base + "/message",
                "--timeout",
                "2",
            ],
            env=app_env,
        )
        bad_message = run_cli(
            [
                "notify",
                "--text",
                "hello",
                "--token-url",
                base + "/token",
                "--message-url",
                base + "/message-bad",
                "--timeout",
                "2",
            ],
            env=app_env,
        )
        partial = run_cli(
            [
                "notify",
                "--text",
                "hello",
                "--token-url",
                "http://127.0.0.1:1/token",
                "--message-url",
                "http://127.0.0.1:1/message",
                "--timeout",
                "1",
            ],
            env={"FEISHU_APP_ID": "app-id"},
        )
    finally:
        server.close()

    assert sent.returncode == 0, sent.stderr
    assert [item["path"] for item in sent_posts] == ["/token", "/message"]
    assert sent_posts[0]["body"] == {"app_id": "app-id", "app_secret": "app-secret"}
    assert sent_posts[1]["auth"] == "Bearer tenant-token"
    assert sent_posts[1]["body"]["receive_id"] == "ou_test"
    assert sent_posts[1]["body"]["msg_type"] == "text"
    assert json.loads(sent_posts[1]["body"]["content"]) == {"text": "hello"}
    for item in sent_posts:
        assert item["ua"] == UPTIME.MONITOR_USER_AGENT
    hidden = sent.stdout + sent.stderr
    assert "app-secret" not in hidden
    assert "tenant-token" not in hidden
    assert "ou_test" not in hidden

    assert preferred.returncode == 0, preferred.stderr
    assert [item["path"] for item in preferred_posts] == ["/hook"]
    assert preferred_posts[0]["body"]["content"]["text"] == "hello"
    assert "app-secret" not in preferred.stdout + preferred.stderr

    assert bad_token.returncode == 1
    assert [item["path"] for item in bad_token_posts] == ["/token-bad"]
    assert "code=99991663" in bad_token.stderr
    assert "app-secret" not in bad_token.stdout + bad_token.stderr
    assert empty_token.returncode == 1
    assert "tenant_access_token missing" in empty_token.stderr
    assert bad_message.returncode == 1
    assert "code=19001" in bad_message.stderr
    assert partial.returncode == 0
    assert "FEISHU_WEBHOOK is not configured" in partial.stdout
    assert "incomplete" in partial.stdout
    assert "app-id" not in partial.stdout + partial.stderr


def test_probe_sends_header_when_key_set():
    global state
    state = {"seen": []}
    secret = "uptime-probe-9f3c2a7b"
    fresh = iso(timedelta(hours=-1))
    server = ProbeServer(page(fresh, fresh))
    try:
        result = run_cli(
            check_args(server.base),
            env={"UPTIME_PROBE_KEY": f"  {secret} \n"},
        )
    finally:
        server.close()
    assert result.returncode == 0, result.stderr
    assert "homepage last-sync fresh" in result.stdout
    assert state["seen"]
    for item in state["seen"]:
        assert item["probe_key"] == secret
        assert item["probe_header_names"] == [UPTIME.PROBE_KEY_HEADER]
        assert item["ua"] == UPTIME.MONITOR_USER_AGENT
    hidden = result.stdout + result.stderr
    assert secret not in hidden
    assert "UPTIME_PROBE_KEY" not in hidden


def test_probe_omits_header_when_key_unset_or_blank():
    global state
    state = {"seen": []}
    fresh = iso(timedelta(hours=-1))
    server = ProbeServer(page(fresh, fresh))
    try:
        cases = []
        for env in (None, {"UPTIME_PROBE_KEY": ""}, {"UPTIME_PROBE_KEY": " \t\r\n "}):
            state["seen"].clear()
            result = run_cli(check_args(server.base), env=env)
            cases.append((result, list(state["seen"])))
    finally:
        server.close()
    for result, seen in cases:
        assert result.returncode == 0, result.stderr
        assert seen
        assert all(item["probe_key"] is None for item in seen)
        assert all(item["probe_header_names"] == [] for item in seen)


def test_probe_key_not_sent_to_alerts_or_leaked():
    secret = "uptime-probe-9f3c2a7b"
    posts = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            posts.append({
                "path": self.path,
                "body": raw.decode("utf-8"),
                "probe_key": self.headers.get(UPTIME.PROBE_KEY_HEADER),
                "names": [
                    name for name, _value in self.headers.items()
                    if name.lower() == UPTIME.PROBE_KEY_HEADER.lower()
                ],
            })
            if self.path == "/token":
                body = b'{"code":0,"tenant_access_token":"tenant-token"}'
            else:
                body = b'{"code":0,"StatusCode":0}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    global state
    state = {"seen": []}
    fresh = iso(timedelta(hours=-1))
    pages = ProbeServer(page(fresh, fresh))
    hooks = ProbeServer(Handler)
    env = {"UPTIME_PROBE_KEY": secret}
    try:
        webhook = run_cli(
            ["notify", "--text", "site down", "--webhook", hooks.base + "/hook", "--timeout", "2"],
            env={**env, "FEISHU_WEBHOOK_SECRET": "test-secret"},
        )
        webhook_posts = list(posts)
        posts.clear()
        app = run_cli(
            [
                "notify",
                "--text",
                "site down",
                "--token-url",
                hooks.base + "/token",
                "--message-url",
                hooks.base + "/message",
                "--timeout",
                "2",
            ],
            env={
                **env,
                "FEISHU_APP_ID": "app-id",
                "FEISHU_APP_SECRET": "app-secret",
                "FEISHU_OPEN_ID": "ou_test",
            },
        )
        app_posts = list(posts)
        blocked = run_cli(
            check_args(pages.base, page=pages.base + "/blocked"),
            env=env,
        )
        blocked_seen = list(state["seen"])
        refused = run_cli(
            check_args(
                "http://127.0.0.1:1",
                home="http://127.0.0.1:1/",
                board="http://127.0.0.1:1/rank/arena",
                health="http://127.0.0.1:1/healthz",
                ready="http://127.0.0.1:1/readyz",
                page="http://127.0.0.1:1/",
            ),
            env=env,
        )
        notify_refused = run_cli(
            ["notify", "--text", "site down", "--webhook", "http://127.0.0.1:1/hook", "--timeout", "1"],
            env=env,
        )
        state["seen"].clear()
        invalid = run_cli(
            check_args(pages.base),
            env={"UPTIME_PROBE_KEY": secret + "\nmore"},
        )
        invalid_seen = list(state["seen"])
        state["seen"].clear()
        foreign = run_cli(
            check_args(pages.base),
            env={"UPTIME_PROBE_KEY": secret + "\u0100"},
        )
        foreign_seen = list(state["seen"])
    finally:
        pages.close()
        hooks.close()

    assert webhook.returncode == 0, webhook.stderr
    assert len(webhook_posts) == 1
    assert webhook_posts[0]["probe_key"] is None
    assert webhook_posts[0]["names"] == []
    assert secret not in webhook_posts[0]["body"]
    assert secret not in webhook.stdout + webhook.stderr

    assert app.returncode == 0, app.stderr
    assert [item["path"] for item in app_posts] == ["/token", "/message"]
    for item in app_posts:
        assert item["probe_key"] is None
        assert item["names"] == []
        assert secret not in item["body"]
    assert secret not in app.stdout + app.stderr
    assert "app-secret" not in app.stdout + app.stderr

    assert blocked.returncode == 1
    assert "HTTP 403" in blocked.stderr
    assert secret not in blocked.stdout + blocked.stderr
    blocked_hits = [item for item in blocked_seen if item["path"] == "/blocked"]
    assert blocked_hits
    assert all(item["probe_key"] == secret for item in blocked_seen)

    assert refused.returncode == 1
    assert "URLError" in refused.stderr
    assert secret not in refused.stdout + refused.stderr
    assert notify_refused.returncode == 1
    assert secret not in notify_refused.stdout + notify_refused.stderr

    assert invalid.returncode == 1
    assert invalid_seen == []
    assert secret not in invalid.stdout + invalid.stderr
    assert "not a valid HTTP header value" in invalid.stderr
    assert foreign.returncode == 1
    assert foreign_seen == []
    assert secret not in foreign.stdout + foreign.stderr
    assert "\u0100" not in foreign.stdout + foreign.stderr


def test_probe_errors_omit_exception_text():
    secret = "uptime-probe-9f3c2a7b"
    previous = os.environ.get("UPTIME_PROBE_KEY")
    os.environ["UPTIME_PROBE_KEY"] = secret
    original = UPTIME._probe

    def explode(url, accept, timeout):
        raise urllib.error.URLError(secret)

    UPTIME._probe = explode
    try:
        errors = UPTIME.run_checks(
            ["http://probe.example/"],
            ["http://probe.example/healthz"],
            "http://probe.example/",
            ["http://probe.example/board"],
            1,
        )
    finally:
        UPTIME._probe = original
        if previous is None:
            os.environ.pop("UPTIME_PROBE_KEY", None)
        else:
            os.environ["UPTIME_PROBE_KEY"] = previous
    rendered = "\n".join(errors)
    assert secret not in rendered
    assert "URLError" in rendered


def test_probe_key_stays_on_target_host_only():
    secret = "uptime-probe-9f3c2a7b"
    foreign_seen = []

    class Foreign(BaseHTTPRequestHandler):
        def do_GET(self):
            foreign_seen.append({
                "path": self.path,
                "probe_key": self.headers.get(UPTIME.PROBE_KEY_HEADER),
                "names": [
                    name for name, _value in self.headers.items()
                    if name.lower() == UPTIME.PROBE_KEY_HEADER.lower()
                ],
            })
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    local_seen = []

    class Local(BaseHTTPRequestHandler):
        def do_GET(self):
            local_seen.append({
                "path": self.path,
                "probe_key": self.headers.get(UPTIME.PROBE_KEY_HEADER),
            })
            if self.path == "/offsite":
                self.send_response(302)
                self.send_header("Location", foreign_base + "/landed")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path == "/onsite":
                self.send_response(302)
                self.send_header("Location", "/landed")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    foreign = ProbeServer(Foreign, host="127.0.0.2")
    foreign_base = f"http://127.0.0.2:{foreign.httpd.server_address[1]}"
    local = ProbeServer(Local)
    previous = os.environ.get("UPTIME_PROBE_KEY")
    os.environ["UPTIME_PROBE_KEY"] = f"  {secret}  "
    try:
        on_status, _on_body = UPTIME._request(
            local.base + "/onsite",
            None,
            UPTIME._probe_headers("text/plain"),
            2,
            site_probe=True,
        )
        off_status, _off_body = UPTIME._request(
            local.base + "/offsite",
            None,
            UPTIME._probe_headers("text/plain"),
            2,
            site_probe=True,
        )
    finally:
        if previous is None:
            os.environ.pop("UPTIME_PROBE_KEY", None)
        else:
            os.environ["UPTIME_PROBE_KEY"] = previous
        local.close()
        foreign.close()

    assert on_status == 200
    assert off_status == 200
    assert [item["path"] for item in local_seen] == ["/onsite", "/landed", "/offsite"]
    assert all(item["probe_key"] == secret for item in local_seen)
    assert foreign_seen == [{"path": "/landed", "probe_key": None, "names": []}]


def test_repo_has_no_secret_material():
    banned = (
        "hooks." + "feishu.cn",
        "open.feishu.cn/open-apis/" + "bot",
        "cli" + "_",
        "HANDOVER" + ".md",
    )
    roots = [ROOT / "deploy", ROOT / ".github", ROOT / "tests", ROOT / "README.md"]
    for root in roots:
        files = [root] if root.is_file() else [path for path in root.rglob("*") if path.is_file()]
        for path in files:
            if path.suffix in {".png", ".pyc"}:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for token in banned:
                assert token not in text, f"{token} in {path}"
            for match in re.finditer(r"FEISHU_[A-Z_]+=(\S+)", text):
                assert match.group(1) == "...", match.group(0)


if __name__ == "__main__":
    import traceback

    failed = 0
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]
    for fn in tests:
        try:
            fn()
        except Exception:
            failed += 1
            traceback.print_exc()
            print(f"FAIL {fn.__name__}")
        else:
            print(f"ok {fn.__name__}")
    print(f"{len(tests) - failed} passed, {failed} failed")
    raise SystemExit(1 if failed else 0)
