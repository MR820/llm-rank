#!/usr/bin/env python3
"""One site, a separate page for each tracked leaderboard."""

import hashlib
import ipaddress
import json
import os
import re
import ssl
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime, parsedate_to_datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from common import (
    INDEXNOW_KEY,
    display_time,
    indexable_board_path,
    lastmod_day,
    machine_datetime,
    model_bucket,
    model_family_key,
    model_merge_key,
    model_slug,
    parse_rank_value,
    rfc822,
    score_index,
)
from column import render_column
from editorial import (
    BLOG_H1,
    HOME_H1,
    MODELS_H1,
    blog_index_description,
    blog_index_prose,
    blog_post_description,
    blog_post_title,
    blog_title,
    board_description,
    board_prose,
    board_title,
    faq_html,
    faq_items,
    home_description,
    home_h1,
    home_prose,
    home_title,
    model_description,
    model_prose,
    model_title,
    models_title,
    retired_model_description,
    retired_model_prose,
    related_boards_html,
    models_description,
    models_letter_description,
    models_letter_prose,
    models_letter_title,
    models_prose,
    section_description,
    section_h1,
    section_prose,
    section_title,
)

DATA = Path("/var/lib/llm-rank/boards.json")
ADS = DATA.parent / "ads.json"
ACME_ROOT = Path("/var/lib/llm-rank/acme-www")
# Defaults stay the Let's Encrypt paths already used by this process.
# Operators override them with LLM_RANK_CERT / LLM_RANK_KEY. Do not commit
# a machine-local origin certificate path here.
DEFAULT_CERT = "/etc/letsencrypt/live/rank.seqandchem.com/fullchain.pem"
DEFAULT_KEY = "/etc/letsencrypt/live/rank.seqandchem.com/privkey.pem"
CERT = Path(DEFAULT_CERT)
KEY = Path(DEFAULT_KEY)
# Per-hostname Authenticated Origin Pulls CA (host-only; not in git).
AOP_CA = Path("/etc/llm-rank/aop/ca.crt")
ACME_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")
HOST = "0.0.0.0"
PORT = 80
_LOOPBACK_PORT = 8080


def _ip_literal(value):
    """IP address or localhost. Hostnames return empty so they are not bind targets."""
    text = str(value or "").strip()
    if not text:
        return ""
    if text.lower() == "localhost":
        return text
    try:
        ipaddress.ip_address(text.strip("[]"))
    except ValueError:
        return ""
    return text


def _is_loopback(host):
    if str(host or "").lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(str(host).strip("[]")).is_loopback
    except ValueError:
        return False


def listen_settings(env=None):
    """Bind address, HTTP port, and whether this process should load TLS.

    Unset variables keep the historical defaults: 0.0.0.0:80, TLS on when the
    certificate files exist.

    LLM_RANK_BIND is the listen address. LLM_RANK_HOST is the SSH hostname used
    by the uptime deploy helper, and the production unit currently sets it to
    127.0.0.1. An IP in that variable is accepted as the listen address so a
    deploy does not fall back to 0.0.0.0. A hostname is ignored. When the
    address comes from that loopback value and port/TLS are unset, the process
    stays on 127.0.0.1:8080 with TLS off, matching the host overlay.
    """
    src = os.environ if env is None else env
    explicit = str(src.get("LLM_RANK_BIND", "") or "").strip()
    legacy_ip = _ip_literal(src.get("LLM_RANK_HOST"))
    if explicit:
        host = explicit
        legacy_loopback = False
    elif legacy_ip:
        host = legacy_ip
        legacy_loopback = _is_loopback(legacy_ip)
    else:
        host = "0.0.0.0"
        legacy_loopback = False
    raw_port = str(src.get("LLM_RANK_PORT", "") or "").strip()
    port = _LOOPBACK_PORT if legacy_loopback else 80
    if raw_port:
        try:
            parsed = int(raw_port)
        except ValueError:
            parsed = 0
        if 1 <= parsed <= 65535:
            port = parsed
    raw_tls = src.get("LLM_RANK_ENABLE_TLS")
    if raw_tls is None or str(raw_tls).strip() == "":
        enable_tls = not legacy_loopback
    else:
        enable_tls = str(raw_tls).strip().lower() not in {"0", "false", "no", "off"}
    cert = Path(str(src.get("LLM_RANK_CERT", "") or "").strip() or DEFAULT_CERT)
    key = Path(str(src.get("LLM_RANK_KEY", "") or "").strip() or DEFAULT_KEY)
    return host, port, enable_tls, cert, key

SITE = "https://rank.seqandchem.com"
BLURB = "对照多份公开榜的大模型排名、开源模型排名、视频生成排名、编程与 Agent 排名和生图与修图排名，不另算综合名次。每天 12:00（上海）同步，名次变化才记历史快照。"
PAGES = {
    "rank": "模型排名",
    "open": "开源模型排名",
    "video": "视频生成",
    "coding": "编程与 Agent",
    "image": "生图与修图",
}
BRAND = "榜单跟踪"
GITHUB_REPO = "https://github.com/MR820/llm-rank"
OG_IMAGE_PATH = Path(__file__).resolve().parent / "og.png"
# Google Search Console / Bing Webmaster HTML or XML verification files live here,
# not in git. Only exact well-known filenames are served from the site root.
VERIFY_ROOT = Path("/var/lib/llm-rank/verify")
VERIFY_NAME_RE = re.compile(r"^(google[a-z0-9]+\.html|BingSiteAuth\.xml)$")



def acme_challenge(raw_path):
    """Serve HTTP-01 tokens from the certbot webroot. Return None if not an ACME path."""
    prefix = "/.well-known/acme-challenge/"
    if not raw_path.startswith(prefix):
        return None
    token = raw_path[len(prefix):].rstrip("/")
    missing = (404, "text/plain; charset=utf-8", b"not found\n")
    if not token or "/" in token or "\\" in token or not ACME_TOKEN_RE.fullmatch(token):
        return missing
    root = ACME_ROOT / ".well-known" / "acme-challenge"
    path = root / token
    try:
        path = path.resolve()
        root = root.resolve()
        if path.parent != root:
            return missing
        body = path.read_bytes()
    except OSError:
        return missing
    return 200, "text/plain", body


def load():
    if not DATA.exists():
        return {"synced_at": "", "boards": [], "_load_error": "missing"}
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"synced_at": "", "boards": [], "_load_error": str(exc)[:200]}
    if not isinstance(data, dict):
        return {"synced_at": "", "boards": [], "_load_error": "invalid"}
    data.setdefault("synced_at", "")
    data.setdefault("boards", [])
    if not isinstance(data["boards"], list):
        data["boards"] = []
        data["_load_error"] = "invalid-boards"
    return data


DEFAULT_ADS = {
    "contact": "",
    "slots": [
        {
            "id": "home-banner",
            "name": "首页横幅",
            "where": "首页介绍下方，进站的人都会看到",
            "format": "赞助商名称、一行说明、一个链接",
            "price": "面议",
            "ad": None,
        },
        {
            "id": "board-banner",
            "name": "榜单页横幅",
            "where": "每张榜单的排名表上方",
            "format": "赞助商名称、一行说明、一个链接",
            "price": "面议",
            "ad": None,
        },
        {
            "id": "rank-banner",
            "name": "模型排名横幅",
            "where": "模型排名栏目页，榜单列表上方",
            "format": "赞助商名称、一行说明、一个链接",
            "price": "面议",
            "ad": None,
        },
        {
            "id": "open-banner",
            "name": "开源模型排名横幅",
            "where": "开源模型排名栏目页，榜单列表上方",
            "format": "赞助商名称、一行说明、一个链接",
            "price": "面议",
            "ad": None,
        },
        {
            "id": "coding-banner",
            "name": "编程与 Agent 横幅",
            "where": "编程与 Agent 栏目页，榜单列表上方",
            "format": "赞助商名称、一行说明、一个链接",
            "price": "面议",
            "ad": None,
        },
        {
            "id": "image-banner",
            "name": "生图与修图横幅",
            "where": "生图与修图栏目页，榜单列表上方",
            "format": "赞助商名称、一行说明、一个链接",
            "price": "面议",
            "ad": None,
        },
    ],
}


def load_ads():
    if not ADS.exists():
        return json.loads(json.dumps(DEFAULT_ADS))
    try:
        data = json.loads(ADS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return json.loads(json.dumps(DEFAULT_ADS))
    have = {slot.get("id") for slot in data.get("slots") or []}
    slots = list(data.get("slots") or [])
    for slot in DEFAULT_ADS["slots"]:
        if slot["id"] not in have:
            slots.append(json.loads(json.dumps(slot)))
    data["slots"] = slots
    return data


def slot_by_id(slot_id):
    for slot in load_ads().get("slots") or []:
        if slot.get("id") == slot_id:
            return slot
    return None


def safe_href(url):
    raw = (url or "").strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return raw
    return ""


def render_slot(slot_id):
    slot = slot_by_id(slot_id)
    if not slot:
        return ""
    ad = slot.get("ad") or None
    href = safe_href((ad or {}).get("href"))
    if ad and href and (ad.get("name") or "").strip():
        text = (ad.get("text") or "").strip()
        extra = f"<div class='muted'>{escape(text)}</div>" if text else ""
        return (
            "<aside class='ad'>"
            "<div class='tag'>广告</div>"
            f"<a class='slot' href='{escape(href)}' rel='sponsored nofollow noopener' target='_blank'>"
            f"<strong>{escape(ad.get('name').strip())}</strong></a>"
            f"{extra}</aside>"
        )
    return (
        "<aside class='ad'>"
        "<div class='tag'>广告</div>"
        f"<a href='/advertise'>{escape(slot.get('name') or '广告位')}空置</a>"
        "</aside>"
    )


def branded_title(title):
    """Put the site name in the document title for search and social snippets."""
    text = (title or "").strip() or BRAND
    suffix = " · " + BRAND
    if text == BRAND or text.endswith(suffix):
        return text
    return text + suffix


def breadcrumb_ld(crumbs):
    if not crumbs:
        return None
    elements = []
    for i, (href, label) in enumerate(crumbs, 1):
        item = {"@type": "ListItem", "position": i, "name": label}
        if href and i < len(crumbs):
            item["item"] = SITE + href
        elements.append(item)
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": elements}


def json_ld_scripts(*blocks):
    parts = []
    for block in blocks:
        if not block:
            continue
        payload = json.dumps(block, ensure_ascii=False, separators=(",", ":")).replace("<", "\u003c")
        parts.append(f'<script type="application/ld+json">{payload}</script>')
    return "".join(parts)


def faq_ld(items):
    rows = [(q, a) for q, a in (items or []) if q and a]
    if not rows:
        return None
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": question,
                "acceptedAnswer": {"@type": "Answer", "text": answer},
            }
            for question, answer in rows
        ],
    }


def ranked_item_list(name, desc, url, rows, columns):
    cols = list(columns or [])
    model_at = next((i for i, col in enumerate(cols) if col == "模型"), None)
    rank_at = next((i for i, col in enumerate(cols) if col in ("排名", "总榜名次")), None)
    elements = []
    if model_at is not None:
        for index, row in enumerate(rows or [], 1):
            if model_at >= len(row):
                continue
            model = str(row[model_at]).strip()
            if not model:
                continue
            position = index
            if rank_at is not None and rank_at < len(row):
                parsed = parse_rank_value(row[rank_at])
                if isinstance(parsed, int):
                    position = parsed
            elements.append({
                "@type": "ListItem",
                "position": position,
                "name": model,
                "url": SITE + "/model/" + urllib.parse.quote(model_slug(model)),
            })
    return {
        "@type": "ItemList",
        "name": name,
        "description": desc,
        "url": url,
        "itemListOrder": "https://schema.org/ItemListOrderAscending",
        "numberOfItems": len(elements),
        "itemListElement": elements,
    }


def time_html(value):
    """Visible Shanghai time plus a machine-readable datetime attribute."""
    raw = str(value or "").strip()
    if not raw:
        return ""
    shown = display_time(raw)
    dt = machine_datetime(raw)
    if not dt:
        return escape(shown)
    return f'<time datetime="{escape(dt)}">{escape(shown)}</time>'


def marked_time(label, value, empty=""):
    raw = str(value or "").strip()
    if not raw:
        return label + escape(empty)
    return label + time_html(raw)


def page(title, body, current="", description="", path="/", document_title="", crumbs=None, robots="", ld=None, og_type="website", published="", canonical_path=""):
    nav = []
    for key, label in PAGES.items():
        cls = " on" if current == key else ""
        nav.append(f'<a class="{cls.strip()}" href="/{key}">{escape(label)}</a>')
    models_cls = "on" if current == "models" else ""
    nav.append(f'<a class="{models_cls}" href="/models">按模型</a>')
    blog_cls = "on" if current == "blog" else ""
    nav.append(f'<a class="{blog_cls}" href="/blog">专栏</a>')
    desc = description or BLURB
    canon_path = canonical_path or path
    canonical = SITE + (canon_path if canon_path.startswith("/") else "/" + canon_path)
    full_title = branded_title(document_title or title)
    crumb_html = ""
    if crumbs:
        bits = []
        for i, (href, label) in enumerate(crumbs):
            if i == len(crumbs) - 1:
                bits.append(f"<span>{escape(label)}</span>")
            else:
                bits.append(f'<a href="{escape(href)}">{escape(label)}</a>')
        crumb_html = '<nav class="crumbs" aria-label="当前位置">' + " / ".join(bits) + "</nav>"
    robots_html = f'<meta name="robots" content="{escape(robots)}">' if robots else ""
    og = (og_type or "website").strip() or "website"
    published_html = ""
    if og == "article" and published:
        published_html = f'<meta property="article:published_time" content="{escape(published)}">'
    image = SITE + "/og.png"
    ld_blocks = ld if isinstance(ld, (list, tuple)) else ([ld] if ld else [])
    ld_html = json_ld_scripts(*ld_blocks, breadcrumb_ld(crumbs))
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(full_title)}</title>
<meta name="description" content="{escape(desc)}">
{robots_html}
<link rel="canonical" href="{escape(canonical)}">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="icon" type="image/x-icon" href="/favicon.ico">
<link rel="alternate" type="application/rss+xml" title="大模型排名" href="{SITE}/feed.xml">
<meta property="og:type" content="{escape(og)}">
<meta property="og:locale" content="zh_CN">
<meta property="og:site_name" content="{escape(BRAND)}">
<meta property="og:title" content="{escape(full_title)}">
<meta property="og:description" content="{escape(desc)}">
<meta property="og:url" content="{escape(canonical)}">
<meta property="og:image" content="{escape(image)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{escape(BRAND + '：大模型排名、开源模型排名、视频生成、编程与 Agent、生图与修图')}">
{published_html}
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{escape(full_title)}">
<meta name="twitter:description" content="{escape(desc)}">
<meta name="twitter:image" content="{escape(image)}">
<meta name="twitter:image:alt" content="{escape(BRAND + '：大模型排名、开源模型排名、视频生成、编程与 Agent、生图与修图')}">
{ld_html}
<style>
:root {{ color-scheme: light; --ink:#1c1917; --muted:#57534e; --line:#e7e5e4; --bg:#fafaf9; --card:#fff; --accent:#9a3412; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; font:15px/1.55 "Iowan Old Style", Palatino, "Songti SC", serif; color:var(--ink); background:var(--bg); }}
header {{ background:var(--card); border-bottom:1px solid var(--line); }}
.wrap {{ max-width:1080px; margin:0 auto; padding:20px 20px 48px; }}
.top {{ display:flex; justify-content:space-between; gap:16px; align-items:end; flex-wrap:wrap; }}
.top > div:first-child {{ flex:1 1 320px; min-width:0; }}
h1 {{ font-size:28px; line-height:1.25; margin:0; letter-spacing:-0.02em; text-wrap:pretty; }}
nav {{ display:flex; gap:8px; flex-wrap:wrap; }}
nav a {{ text-decoration:none; color:var(--ink); border:1px solid var(--line); padding:6px 12px; border-radius:999px; background:#fff; }}
nav a.on {{ background:var(--ink); color:#fff; border-color:var(--ink); }}
.crumbs {{ margin:0 0 14px; color:var(--muted); font-size:13px; }}
.crumbs a {{ color:var(--muted); }}
h2 {{ font-size:20px; margin:28px 0 8px; }}
.prose {{ max-width:68ch; }}
.prose h2 {{ font-size:18px; margin-top:22px; }}
.prose h3 {{ font-size:16px; margin:16px 0 4px; }}
p {{ margin:8px 0; }}
.muted {{ color:var(--muted); }}
.source {{ border-left:3px solid var(--accent); padding:8px 12px; background:#fff; }}
a {{ color:var(--accent); }}
.column {{ max-width:68ch; font-size:16px; line-height:1.75; }}
.column a {{ color:#7c2d12; text-decoration:underline; text-decoration-color:rgba(124,45,18,.38); text-underline-offset:.16em; text-decoration-thickness:1px; }}
.column a:hover {{ text-decoration-color:currentColor; }}
.column-meta, .column-intro {{ color:var(--muted); }}
.column-meta {{ margin:0 0 10px; font-size:14px; }}
.column-intro {{ margin:0 0 16px; }}
.takeaway {{ background:#fff; border:1px solid var(--line); border-left:3px solid var(--accent); padding:12px 16px 6px; margin:0 0 8px; }}
.takeaway h2 {{ margin:0 0 6px; font-size:13px; letter-spacing:.06em; color:var(--muted); font-weight:600; }}
.takeaway ul {{ margin:0; padding-left:1.15em; }}
.takeaway li {{ margin:0 0 6px; }}
.column-section {{ margin-top:28px; }}
.column-section > h2 {{ margin:0 0 10px; padding-bottom:6px; border-bottom:1px solid var(--line); font-size:20px; }}
.column .take {{ margin:0 0 12px; }}
.rank-block {{ background:#fff; border:1px solid var(--line); padding:12px 14px 8px; margin:12px 0; }}
.rank-block h3 {{ margin:0 0 6px; font-size:15px; font-weight:600; }}
.rank-block h3 .muted {{ margin-left:8px; font-weight:400; }}
.ranks {{ list-style:none; margin:0; padding:0; }}
.ranks li {{ display:grid; grid-template-columns:minmax(2.2em, auto) 1fr auto; gap:8px 10px; align-items:baseline; padding:7px 0; border-top:1px solid var(--line); }}
.ranks li:first-child {{ border-top:0; }}
.place {{ color:var(--muted); font-variant-numeric:tabular-nums; }}
.who {{ min-width:0; }}
.score {{ font-variant-numeric:tabular-nums; white-space:nowrap; }}
.score .muted {{ margin-right:6px; font-size:12px; }}
.aside, .method, .stale {{ margin:8px 0 4px; font-size:13.5px; line-height:1.65; }}
.aside, .method {{ color:var(--muted); }}
.stale {{ color:#9a3412; }}
.column-foot {{ margin-top:28px; }}
@media (max-width:640px) {{
  h1 {{ font-size:24px; }}
  .ranks li {{ grid-template-columns:minmax(2.2em, auto) 1fr; }}
  .ranks .score {{ grid-column:2; }}
}}
.cards {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); gap:12px; }}
.card {{ display:block; background:#fff; border:1px solid var(--line); padding:14px; text-decoration:none; color:inherit; }}
.card strong {{ display:block; margin-bottom:4px; }}
table {{ width:100%; border-collapse:collapse; background:#fff; font-size:14px; }}
th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }}
th {{ font-size:12px; letter-spacing:.04em; color:var(--muted); font-weight:600; }}
td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.table-wrap {{ overflow-x:auto; -webkit-overflow-scrolling:touch; }}
.delta {{ white-space:nowrap; font-variant-numeric:tabular-nums; }}
.delta.up {{ color:#166534; }}
.delta.down {{ color:#9a3412; }}
.snap-form {{ margin:12px 0; display:flex; flex-wrap:wrap; gap:8px; align-items:center; }}
.snap-form button {{ font:inherit; padding:4px 12px; border:1px solid var(--line); background:#fff; border-radius:6px; cursor:pointer; }}
.err {{ background:#fff7ed; border:1px solid #fed7aa; padding:12px; }}
.ad {{ margin:14px 0; padding:10px 12px; background:#fff; border:1px dashed var(--line); }}
.ad .tag {{ font-size:12px; letter-spacing:.06em; color:var(--muted); }}
.ad a.slot {{ color:inherit; text-decoration:none; }}
.ad strong {{ font-weight:600; }}
footer {{ margin-top:28px; color:var(--muted); font-size:13px; }}
</style>
</head>
<body>
<header><div class="wrap top">
<div>
<div class="muted">榜单跟踪</div>
<h1>{escape(title)}</h1>
</div>
<nav>{''.join(nav)}</nav>
</div></header>
<div class="wrap">
{crumb_html}
{body}
<footer>每天 12:00（上海）同步一次。分数只来自各网站当次公开数据，同步失败的页面不会填入猜测名次。广告单独标明，不进入排名。<a href="/models">按模型查看</a> · <a href="/blog">专栏</a> · <a href="/feed.xml">RSS</a> · <a href="/advertise">广告合作</a> · <a href="{escape(GITHUB_REPO)}">源码</a></footer>
</div>
</body>
</html>"""


def rows_as_of(board):
    """When the visible ranking rows were last successfully obtained."""
    if board.get("rows_at"):
        return board["rows_at"]
    if board.get("kept_previous"):
        snaps = list(board.get("snapshots") or [])
        if not snaps:
            snaps = history_index().get(f"{board.get('page')}/{board.get('key')}") or []
        for item in snaps:
            if item.get("rows") and item.get("at"):
                return item["at"]
        return ""
    return board.get("fetched_at") or ""


def board_card_state(board):
    """Card copy for home and section pages. Distinguishes unchanged vs failed keep."""
    count = len(board.get("rows") or [])
    rows_txt = f"{count} 行"
    if board.get("kept_previous") or board.get("error"):
        until = rows_as_of(board)
        if until:
            return f"本次拉取失败，仍是上一份。名次截至 {display_time(until)} · {rows_txt}"
        return f"本次拉取失败，仍是上一份 · {rows_txt}"
    if board.get("changed") is False:
        return f"来源未变，沿用上一份 · {rows_txt}"
    return f"已同步 · {rows_txt}"


def home(data):

    synced = marked_time("最近同步：", data.get("synced_at"), "尚未同步")
    blocks = []
    by = {}
    for b in data.get("boards") or []:
        by.setdefault(b["page"], []).append(b)
    for key, label in PAGES.items():
        cards = []
        for b in by.get(key, []):
            state = board_card_state(b)
            cards.append(
                f'<a class="card" href="/{escape(key)}/{escape(b["key"])}">'
                f'<strong>{escape(b["title"])}</strong>'
                f'<span class="muted">{escape(state)}</span></a>'
            )
        blocks.append(f"<h2>{escape(label)}</h2><div class='cards'>{''.join(cards)}</div>")
    desc = home_description(data.get("boards") or [], data.get("synced_at") or "")
    faq = faq_items()
    body = (
        home_prose(data.get("boards") or [], data.get("synced_at") or "")
        + f"<p class='muted'>{synced}</p>"
        + render_slot("home-banner")
        + "".join(blocks)
        + faq_html(faq)
    )
    return page(
        home_h1(),
        body,
        description=desc,
        path="/",
        document_title=home_title(),
        ld=[
            {
                "@context": "https://schema.org",
                "@type": "WebSite",
                "name": BRAND,
                "alternateName": ["大模型排名", "开源模型排名", "视频生成排名", "编程与 Agent 排名", "生图与修图排名"],
                "url": SITE,
                "inLanguage": "zh-CN",
                "description": desc,
            },
            faq_ld(faq),
        ],
    )


def section(data, key):
    label = PAGES[key]
    items = [b for b in data.get("boards") or [] if b["page"] == key]
    cards = []
    for b in items:
        parts = [p.strip() for p in (b.get("about") or "").split("。") if p.strip()]
        about = parts[0] if parts else ""
        if len(about) < 18 and len(parts) > 1:
            about = about + "。" + parts[1]
        state = board_card_state(b)
        detail = " · ".join(part for part in (about, state) if part)
        cards.append(
            f'<a class="card" href="/{escape(key)}/{escape(b["key"])}">'
            f'<strong>{escape(b["title"])}</strong>'
            f'<span class="muted">{escape(detail)}</span></a>'
        )
    desc = section_description(key, data.get("boards") or [], data.get("synced_at") or "")
    faq = faq_items(key)
    body = (
        section_prose(key, data.get("boards") or [])
        + render_slot(f"{key}-banner")
        + f"<div class='cards'>{''.join(cards)}</div>"
        + faq_html(faq)
    )
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": section_h1(key),
        "url": SITE + f"/{key}",
        "inLanguage": "zh-CN",
        "description": desc,
        "isPartOf": {"@type": "WebSite", "name": BRAND, "url": SITE},
        "mainEntity": {
            "@type": "ItemList",
            "itemListOrder": "https://schema.org/ItemListOrderAscending",
            "numberOfItems": len(items),
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i,
                    "name": b["title"],
                    "url": SITE + f"/{key}/{b['key']}",
                }
                for i, b in enumerate(items, 1)
            ],
        },
    }
    return page(
        section_h1(key),
        body,
        key,
        description=desc,
        path=f"/{key}",
        document_title=section_title(key),
        crumbs=[("/", "首页"), (f"/{key}", label)],
        ld=[ld, faq_ld(faq)],
    )


def history_index():
    path = DATA.parent / "history" / "index.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def load_snapshot(group, key, sid):
    if not re.fullmatch(r"\d{8}T\d{6}", sid or ""):
        return None
    path = DATA.parent / "history" / group / key / f"{sid}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def previous_snapshot(group, key, snap=""):
    """The snapshot immediately older than the view (current, or ?snap=)."""
    snaps = []
    for item in history_index().get(f"{group}/{key}") or []:
        sid = item.get("id") or ""
        if re.fullmatch(r"\d{8}T\d{6}", sid):
            snaps.append(item)
    if not snaps:
        return None
    if snap:
        ids = [item["id"] for item in snaps]
        if snap in ids:
            index = ids.index(snap)
            if index + 1 < len(ids):
                return snaps[index + 1]
        return None
    if len(snaps) >= 2:
        return snaps[1]
    return None


def rank_map(columns, rows):
    """Map merge_key -> official rank value (not the row index)."""
    cols = list(columns or [])
    model_at = next((i for i, col in enumerate(cols) if col == "模型"), None)
    rank_at = next((i for i, col in enumerate(cols) if col in ("排名", "总榜名次")), 0)
    out = {}
    if model_at is None:
        return out
    for row in rows or []:
        if model_at >= len(row):
            continue
        name = str(row[model_at]).strip()
        if not name:
            continue
        rank = parse_rank_value(row[rank_at] if rank_at < len(row) else "")
        out[model_merge_key(name)] = rank
    return out


def rank_delta_html(current, previous):
    if current is None:
        return "<span class=\"delta\" title=\"这一行没有可比较的名次\">—</span>"
    if previous is None:
        return "<span class=\"delta\">新</span>"
    change = previous - current
    if change > 0:
        return f"<span class=\"delta up\" title=\"比上一份上升 {change} 位\">↑{change}</span>"
    if change < 0:
        return f"<span class=\"delta down\" title=\"比上一份下降 {abs(change)} 位\">↓{abs(change)}</span>"
    return "<span class=\"delta\" title=\"名次未变\">—</span>"


def board_page(data, group, key, snap=""):
    b = next((x for x in data.get("boards") or [] if x["page"] == group and x["key"] == key), None)
    label = PAGES.get(group, "")
    if not b:
        return page(
            "没有这一页",
            "<p>没有这个榜单。</p>",
            current=group,
            path=f"/{group}/{key}",
            robots="noindex",
        ), 404
    viewing = None
    if snap:
        viewing = load_snapshot(group, key, snap)
        if viewing is None:
            return page(
                "没有这份快照",
                "<p>这个时间的排名快照不存在。</p>",
                current=group,
                path=f"/{group}/{key}",
                robots="noindex",
            ), 404
    shown = viewing or b
    rows = shown.get("rows") or []
    cols = shown.get("columns") or b.get("columns") or []
    model_col = next((i for i, col in enumerate(cols) if col == "模型"), None)

    prev_meta = previous_snapshot(group, key, snap)
    prev_body = load_snapshot(group, key, prev_meta["id"]) if prev_meta else None
    prev_ranks = rank_map((prev_body or {}).get("columns") or cols, (prev_body or {}).get("rows") or [])
    show_delta = bool(prev_ranks)
    rank_at = next((i for i, col in enumerate(cols) if col in ("排名", "总榜名次")), 0)

    def cell(tag, i, value):
        cls = " class=\"num\"" if i else ""
        text = str(value)
        if tag == "td" and i == model_col and text.strip():
            href = "/model/" + urllib.parse.quote(model_slug(text))
            return f'<td><a href="{escape(href)}">{escape(text)}</a></td>'
        return f"<{tag}{cls}>{escape(text)}</{tag}>"

    head = "".join(cell("th", i, c) for i, c in enumerate(cols))
    if show_delta:
        head += '<th class="num">较上次</th>'
    body_rows = []
    for row in rows:
        cells = "".join(cell("td", i, value) for i, value in enumerate(row))
        if show_delta:
            name = str(row[model_col]).strip() if model_col is not None and model_col < len(row) else ""
            current_rank = parse_rank_value(row[rank_at] if rank_at < len(row) else "")
            previous_rank = prev_ranks.get(model_merge_key(name)) if name else None
            cells += f'<td class="num">{rank_delta_html(current_rank, previous_rank)}</td>'
        body_rows.append("<tr>" + cells + "</tr>")
    table = (
        f"<div class=\"table-wrap\"><table><thead><tr>{head}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody></table></div>"
        if rows else ""
    )
    compared = ""
    if show_delta and prev_meta:
        prev_when = prev_meta.get("at") or prev_meta.get("id") or ""
        compared = f'<p class="muted">名次升降相对 {escape(display_time(prev_when) if prev_meta.get("at") else prev_when)} 的快照，按来源名次计算，不是按表格行号。</p>'
    err = f"<div class='err'>这次同步没有拿到榜单：{escape(b.get('error') or '')}</div>" if b.get("error") else ""
    raw_note = shown.get("note") or b.get("note") or ""
    if group == "open" and key == "opencompass":
        raw_note = re.sub(
            r"官网这张学术开源评测集含对照用的闭源或 API 模型，这一页只保留官方标记为开源的行（已去掉 (\d+) 行）",
            r"已去掉 \1 行",
            raw_note,
        )
        raw_note = re.sub(
            r"已按官方 OpenSource 过滤对照用闭源/API，去掉 (\d+) 行",
            r"已去掉 \1 行",
            raw_note,
        )
    note = f"<p class='muted'>{escape(raw_note)}</p>" if raw_note else ""
    snaps = history_index().get(f"{group}/{key}") or b.get("snapshots") or []
    options = ['<option value="">当前排名</option>']
    for item in snaps:
        sid = item.get("id") or ""
        if not re.fullmatch(r"\d{8}T\d{6}", sid):
            continue
        status = item.get("status") or ("changed" if item.get("changed") else "same")
        mark = {"first": "首次记录", "changed": "排名有更新", "same": "没有更新，沿用上一份"}.get(status, "快照")
        selected = " selected" if sid == snap else ""
        label_at = item.get("at") or ""
        shown_at = display_time(label_at) if label_at else sid
        options.append(
            f'<option value="{escape(sid)}"{selected}>{escape(shown_at)} · {mark}</option>'
        )
    picker = (
        f'<form class="snap-form" method="get" action="/{escape(group)}/{escape(key)}">'
        f'<label>回溯 <select name="snap">{"".join(options)}</select></label>'
        f'<button type="submit">查看</button>'
        f'</form>'
    )
    if viewing:
        status = viewing.get("status") or ("changed" if viewing.get("changed") else "same")
        state = {
            "first": "这是这份榜单的第一份快照。",
            "changed": "这份快照是排名更新后的新名次。上一份仍可在列表里回溯。",
            "same": "当时来源没有更新，这份快照保存的是上一份排名。",
        }.get(status, "这是当时保存的排名。")
        seen_at = viewing.get("at") or ""
        seen = time_html(seen_at) if seen_at else escape(snap)
        when = f'<p class="source">正在查看 {seen}。{escape(state)} <a href="/{escape(group)}/{escape(key)}">回到当前排名</a></p>'
    elif b.get("kept_previous") or (b.get("error") and (shown.get("rows") or b.get("rows"))):
        until = rows_as_of(b)
        until_txt = escape(display_time(until)) if until else "上一份有效数据"
        when = (
            f'<p class="source">名次截至 {until_txt}，本次同步失败，仍是上一份有效排名，没有新快照。</p>'
        )
    elif b.get("changed") is False:
        when = '<p class="muted">来源未变，沿用上一份名次。</p>'
    else:
        when = ""
    gap = ""
    if group == "open" and key == "arena":
        gap = (
            '<p class="source">名次是 Arena 总榜上的原名次。'
            '前面和中间空掉的位置是被去掉的闭源模型，不是这一页漏排。</p>'
        )
    elif group == "open" and key == "benchlm":
        gap = (
            '<p class="source">这一列是 BenchLM 总榜上的原名次。'
            '前面和中间空掉的位置是被去掉的非开放权重模型，不是这一页漏排。</p>'
        )
    elif group == "open" and key == "opencompass":
        gap = (
            '<p class="source">名次按平均分在开源模型中重排，不沿用含对照行的原名次。</p>'
        )
    prose = board_prose(
        group,
        key,
        b.get("title") or "",
        cols,
        rows,
        viewing=bool(viewing),
        failed=bool((not viewing) and (b.get("kept_previous") or b.get("error"))),
        boards=data.get("boards") or [],
    )
    related = related_boards_html(group, key, data.get("boards") or [])
    heading = board_title(group, key, b.get("title") or "")
    body = f"""
<p class="muted"><a href="/{escape(group)}">{escape(label)}</a></p>
<div class="source">
<div>跟踪网站：{escape(b['source_name'])}</div>
<div class="muted">{escape(b.get('about') or '')}</div>
</div>
{prose}
{picker}
{when}
{gap}
{render_slot("board-banner")}
<p class="muted">{marked_time("记录时间：", shown.get("at") or rows_as_of(shown if viewing else b) or "")} · {len(rows)} 行</p>
{compared}{note}{err}{table}
{related}
"""
    updated = shown.get("at") or rows_as_of(shown if viewing else b) or ""
    desc = board_description(group, key, b.get("title") or "", rows=rows, columns=cols, updated=updated)
    canon = indexable_board_path(b, data.get("boards") or [])
    ld = {
        "@context": "https://schema.org",
        "@type": "CollectionPage",
        "name": heading,
        "url": SITE + canon,
        "inLanguage": "zh-CN",
        "description": desc,
        "isPartOf": {"@type": "WebSite", "name": BRAND, "url": SITE},
        "mainEntity": ranked_item_list(f"{heading}", desc, SITE + canon, rows, cols),
    }
    return page(
        heading,
        body,
        group,
        description=desc,
        path=f"/{group}/{key}",
        document_title=heading,
        crumbs=[("/", "首页"), (f"/{group}", label), (f"/{group}/{key}", heading)],
        robots="noindex,follow" if snap else "",
        ld=ld,
        canonical_path=canon,
    ), 200


def mailto_quote(contact, slot_name):
    subject = f"广告位报价：{slot_name}"
    body = (
        f"位置：{slot_name}\n"
        "报价：\n"
        "服务商名称：\n"
        "落地页：\n"
        "说明：\n"
    )
    query = urllib.parse.urlencode({"subject": subject, "body": body}, quote_via=urllib.parse.quote)
    return f"mailto:{contact}?{query}"


def model_index(data):
    """Group visibly identical names (spaces/hyphens before a version) under one slug."""
    buckets = {}
    for board in data.get("boards") or []:
        cols = board.get("columns") or []
        if "模型" not in cols:
            continue
        name_at = cols.index("模型")
        score_at = score_index(cols)
        for row in board.get("rows") or []:
            if name_at >= len(row):
                continue
            name = str(row[name_at]).strip()
            if not name:
                continue
            key = model_merge_key(name)
            rec = buckets.setdefault(key, {"names": {}, "hits": []})
            rec["names"][name] = rec["names"].get(name, 0) + 1
            rec["hits"].append({
                "page": board.get("page"),
                "key": board.get("key"),
                "title": board.get("title") or "",
                "label": PAGES.get(board.get("page"), ""),
                "rank": row[0] if row else "",
                "score": row[score_at] if score_at is not None and score_at < len(row) else "",
                "score_label": cols[score_at] if score_at is not None else "",
                "name": name,
                "changed": board.get("changed"),
                "kept_previous": bool(board.get("kept_previous")),
                "error": board.get("error") or "",
            })
    found = {}
    alias_to_slug = {}
    for rec in buckets.values():
        names = rec["names"]
        slug_counts = {}
        for name, count in names.items():
            slug_counts[model_slug(name)] = slug_counts.get(model_slug(name), 0) + count
        canon_slug = max(slug_counts, key=lambda s: (slug_counts[s], -len(s)))
        candidates = [name for name in names if model_slug(name) == canon_slug]
        canon_name = max(
            candidates,
            key=lambda name: (names[name], 0 if name.islower() else 1, len(name)),
        )
        aliases = {model_slug(name) for name in names}
        rec["name"] = canon_name
        rec["slug"] = canon_slug
        rec["aliases"] = aliases
        rec["display_names"] = sorted(names, key=lambda n: (-names[n], n.lower()))
        rec["family"] = model_family_key(canon_name)
        found[canon_slug] = rec
        for slug in aliases:
            alias_to_slug[slug] = canon_slug
    for rec in found.values():
        rec["alias_to_slug"] = alias_to_slug
    return found


def resolve_model(data, slug):
    index = model_index(data)
    if slug in index:
        return index[slug], False
    for rec in index.values():
        if slug in rec["aliases"]:
            return rec, True
    return None, False


def bucket_sort_key(bucket):
    if bucket == "0-9":
        return (0, "")
    if len(bucket) == 1 and "a" <= bucket <= "z":
        return (1, bucket)
    if bucket == "other":
        return (3, "")
    return (2, bucket)


def valid_model_bucket(token):
    if token in ("0-9", "other"):
        return True
    if len(token) == 1 and "a" <= token <= "z":
        return True
    if len(token) == 1 and "\u4e00" <= token <= "\u9fff":
        return True
    return False


def grouped_models(data):
    buckets = {}
    for rec in model_index(data).values():
        buckets.setdefault(model_bucket(rec["name"]), []).append(rec)
    ordered = []
    for bucket in sorted(buckets, key=bucket_sort_key):
        items = sorted(buckets[bucket], key=lambda rec: rec["name"].lower())
        ordered.append((bucket, items))
    return ordered


def model_card(rec):
    slug = rec.get("slug") or model_slug(rec["name"])
    boards = "、".join(hit["label"] for hit in rec["hits"][:3])
    return (
        f'<a class="card" href="/model/{escape(slug)}">'
        f'<strong>{escape(rec["name"])}</strong>'
        f'<span class="muted">出现在{escape(boards)}，共 {len(rec["hits"])} 个榜</span></a>'
    )


def bucket_href(bucket):
    return "/models/" + urllib.parse.quote(bucket)


def models_page(data):
    groups = grouped_models(data)
    count = sum(len(items) for _bucket, items in groups)
    cards = []
    for bucket, items in groups:
        examples = "、".join(rec["name"] for rec in items[:3])
        more = " 等" if len(items) > 3 else ""
        cards.append(
            f'<a class="card" href="{escape(bucket_href(bucket))}">'
            f'<strong>{escape(models_letter_title(bucket))}</strong>'
            f'<span class="muted">{len(items)} 个，例如 {escape(examples)}{more}</span></a>'
        )
    listing = f"<nav class='cards' aria-label=\"按首字\">{''.join(cards)}</nav>" if cards else ""
    desc = models_description(count, len(groups), data.get("synced_at") or "")
    body = models_prose(count, len(groups)) + listing
    return page(
        MODELS_H1,
        body,
        current="models",
        description=desc,
        path="/models",
        document_title=models_title(),
        crumbs=[("/", "首页"), ("/models", "按模型查看")],
        ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": "按模型查看排名",
            "url": SITE + "/models",
            "inLanguage": "zh-CN",
            "description": desc,
            "isPartOf": {"@type": "WebSite", "name": BRAND, "url": SITE},
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(groups),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i,
                        "name": models_letter_title(bucket),
                        "url": SITE + bucket_href(bucket),
                    }
                    for i, (bucket, _items) in enumerate(groups, 1)
                ],
            },
        },
    )


def models_bucket_page(data, token):
    if not valid_model_bucket(token):
        return page(
            "没有这一组",
            "<p>没有这个分组。</p>",
            current="models",
            path="/models",
            robots="noindex",
        ), 404
    items = dict(grouped_models(data)).get(token) or []
    title = models_letter_title(token)
    href = bucket_href(token)
    if not items:
        return page(
            title,
            "<p>这一组还没有模型。</p><p class='muted'><a href='/models'>全部分组</a></p>",
            current="models",
            path=href,
            robots="noindex",
        ), 404
    desc = models_letter_description(token, len(items))
    body = (
        models_letter_prose(token, len(items))
        + f"<div class='cards'>{''.join(model_card(rec) for rec in items)}</div>"
        + "<p class='muted'><a href='/models'>全部分组</a></p>"
    )
    return page(
        title,
        body,
        current="models",
        description=desc,
        path=href,
        crumbs=[("/", "首页"), ("/models", "按模型查看"), (href, title)],
        ld={
            "@context": "https://schema.org",
            "@type": "CollectionPage",
            "name": title,
            "url": SITE + href,
            "inLanguage": "zh-CN",
            "description": desc,
            "isPartOf": {"@type": "CollectionPage", "name": "按模型查看排名", "url": SITE + "/models"},
            "mainEntity": {
                "@type": "ItemList",
                "numberOfItems": len(items),
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": i,
                        "name": rec["name"],
                        "url": SITE + "/model/" + urllib.parse.quote(rec.get("slug") or model_slug(rec["name"])),
                    }
                    for i, rec in enumerate(items, 1)
                ],
            },
        },
    ), 200


_HISTORY_PAGE_RE = re.compile(r"^(rank|open|video|coding|image)$")
_HISTORY_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,48}$")
_SNAPSHOT_ID_RE = re.compile(r"^\d{8}T\d{6}$")
_MODEL_SLUG_RE = re.compile(r"^[0-9a-z\u4e00-\u9fff.+_-]{1,96}$")
_RETIRED = {"stamp": None, "rows": {}}


def reset_retired_cache():
    _RETIRED["stamp"] = None
    _RETIRED["rows"] = {}


def _history_root():
    return DATA.parent / "history"


def _newer_sighting(at, sid, prev):
    if not prev:
        return True
    prev_at = prev.get("at") or ""
    prev_sid = prev.get("snapshot") or ""
    if at != prev_at:
        return at > prev_at
    return sid > prev_sid


def _absorb_snapshot(found, body, page, key, sid):
    cols = body.get("columns") or []
    if not isinstance(cols, list) or "模型" not in cols:
        return
    name_at = cols.index("模型")
    rank_at = next((i for i, col in enumerate(cols) if col in ("排名", "总榜名次")), None)
    score_at = score_index(cols)
    at = str(body.get("at") or "")
    title = str(body.get("title") or "")
    rows = body.get("rows") or []
    if not isinstance(rows, list):
        return
    for row in rows:
        if not isinstance(row, list) or name_at >= len(row):
            continue
        name = str(row[name_at]).strip()
        if not name:
            continue
        slug = model_slug(name)
        if not _MODEL_SLUG_RE.fullmatch(slug):
            continue
        rank = ""
        if rank_at is not None and rank_at < len(row):
            rank = str(row[rank_at]).strip()
        score = ""
        score_label = ""
        if score_at is not None and score_at < len(row):
            score = str(row[score_at]).strip()
            score_label = str(cols[score_at])
        rec = found.setdefault(slug, {"name": "", "name_at": "", "name_sid": "", "boards": {}})
        if _newer_sighting(at, sid, {"at": rec.get("name_at") or "", "snapshot": rec.get("name_sid") or ""}):
            rec["name"] = name
            rec["name_at"] = at
            rec["name_sid"] = sid
        board_key = (page, key)
        sighting = {
            "page": page,
            "key": key,
            "title": title,
            "at": at,
            "snapshot": sid,
            "rank": rank,
            "score": score,
            "score_label": score_label,
        }
        if _newer_sighting(at, sid, rec["boards"].get(board_key)):
            rec["boards"][board_key] = sighting


def _scan_retired(root):
    found = {}
    try:
        page_dirs = list(root.iterdir())
    except OSError:
        return found
    for page_dir in page_dirs:
        if not page_dir.is_dir() or not _HISTORY_PAGE_RE.fullmatch(page_dir.name):
            continue
        page = page_dir.name
        try:
            key_dirs = list(page_dir.iterdir())
        except OSError:
            continue
        for key_dir in key_dirs:
            if not key_dir.is_dir() or not _HISTORY_KEY_RE.fullmatch(key_dir.name):
                continue
            key = key_dir.name
            try:
                paths = list(key_dir.glob("*.json"))
            except OSError:
                continue
            for path in paths:
                sid = path.stem
                if not _SNAPSHOT_ID_RE.fullmatch(sid):
                    continue
                try:
                    body = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError, UnicodeError):
                    continue
                if not isinstance(body, dict):
                    continue
                _absorb_snapshot(found, body, page, key, sid)
    return found


def retired_index():
    """Slug -> last stored sighting per board. Built from snapshot files, not guessed."""
    root = _history_root()
    index_path = root / "index.json"
    try:
        stat = index_path.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        stamp = None
    if stamp is not None and _RETIRED["stamp"] == stamp:
        return _RETIRED["rows"]
    rows = _scan_retired(root) if root.is_dir() else {}
    if stamp is not None:
        _RETIRED["stamp"] = stamp
        _RETIRED["rows"] = rows
    return rows


def retired_appearance(slug):
    text = str(slug or "")
    if not _MODEL_SLUG_RE.fullmatch(text):
        return None
    rec = retired_index().get(text)
    if not rec or not rec.get("boards"):
        return None
    return rec


def retired_model_page(data, slug, rec):
    name = rec["name"]
    page_order = {key: i for i, key in enumerate(PAGES)}
    appearances = sorted(
        rec["boards"].values(),
        key=lambda item: (page_order.get(item["page"], 9), item["key"]),
    )
    current = {(b.get("page"), b.get("key")) for b in data.get("boards") or []}
    rows = []
    for item in appearances:
        label = PAGES.get(item["page"], item["page"])
        title = item.get("title") or item["key"]
        if (item["page"], item["key"]) in current:
            title_html = (
                f'<a href="/{escape(item["page"])}/{escape(item["key"])}">{escape(title)}</a>'
            )
        elif item["page"] in PAGES:
            title_html = f'<a href="/{escape(item["page"])}">{escape(title)}</a>'
        else:
            title_html = escape(title)
        rank = item.get("rank") or ""
        rank_html = escape(rank) if rank else "—"
        score = item.get("score") or ""
        score_label = item.get("score_label") or ""
        if score and score_label:
            score_html = f"{escape(score_label)} {escape(score)}"
        elif score:
            score_html = escape(score)
        else:
            score_html = "—"
        when = escape(display_time(item.get("at") or "")) or "—"
        rows.append(
            "<tr>"
            f"<td>{escape(label)}</td>"
            f"<td>{title_html}</td>"
            f"<td>{when}</td>"
            f"<td class='num'>{rank_html}</td>"
            f"<td class='num'>{score_html}</td>"
            "</tr>"
        )
    desc = retired_model_description(name)
    bucket = model_bucket(name)
    body = f"""
{retired_model_prose(name, len(appearances))}
<div class="table-wrap"><table>
<thead><tr><th>栏目</th><th>榜单</th><th>快照时间</th><th class="num">当时名次</th><th class="num">当时主分</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table></div>
<p class="muted"><a href="{escape(bucket_href(bucket))}">{escape(models_letter_title(bucket))}</a> · <a href="/models">全部模型</a></p>
"""
    return page(
        f"{name} 已不在当前榜单",
        body,
        current="models",
        description=desc,
        path=f"/model/{slug}",
        crumbs=[("/", "首页"), ("/models", "按模型查看"), (f"/model/{slug}", name)],
        robots="noindex,follow",
        ld={
            "@context": "https://schema.org",
            "@type": "WebPage",
            "name": f"{name} 已不在当前榜单",
            "url": SITE + f"/model/{slug}",
            "inLanguage": "zh-CN",
            "description": desc,
        },
    )


def model_page(data, slug):
    rec, aliased = resolve_model(data, slug)
    if not rec:
        retired = retired_appearance(slug)
        if retired:
            return retired_model_page(data, slug, retired), 200
        return page(
            "没有这个模型",
            "<p>当前榜单里没有这个名字。</p>",
            current="models",
            path=f"/model/{slug}",
            robots="noindex",
        ), 404
    if aliased:
        return rec, 301
    name = rec["name"]
    rows = []
    for hit in rec["hits"]:
        shown = hit.get("name") or name
        extra = f" <span class=\"muted\">({escape(shown)})</span>" if shown != name else ""
        rows.append(
            "<tr>"
            f"<td>{escape(hit['label'])}</td>"
            f"<td><a href='/{escape(hit['page'])}/{escape(hit['key'])}'>{escape(hit['title'])}</a>{extra}</td>"
            f"<td class='num'>{escape(str(hit['rank']))}</td>"
            f"<td class='num'>{escape(str(hit['score']))}</td>"
            "</tr>"
        )
    also = [n for n in rec.get("display_names") or [] if n != name]
    related = []
    family = rec.get("family") or model_family_key(name)
    for other in model_index(data).values():
        if other["slug"] == rec["slug"]:
            continue
        if other.get("family") == family:
            related.append(other)
    related_html = ""
    if related:
        links = "、".join(
            f"<a href=\"/model/{escape(item['slug'])}\">{escape(item['name'])}</a>"
            for item in sorted(related, key=lambda item: item["name"].lower())
        )
        related_html = f"<p>相关名称（分数不并进这一页）：{links}</p>"
    stamps = []
    for hit in rec["hits"]:
        board = next(
            (
                item
                for item in data.get("boards") or []
                if item.get("page") == hit.get("page") and item.get("key") == hit.get("key")
            ),
            None,
        )
        if board:
            stamps.append(rows_as_of(board) or board.get("fetched_at") or "")
    updated = max((stamp for stamp in stamps if stamp), default=data.get("synced_at") or "")
    desc = model_description(name, rec["hits"], updated)
    columns_html = columns_mentioning_html(name, rec.get("slug") or slug, rec.get("display_names") or [])
    heading = model_title(name)
    body = f"""
{model_prose(name, rec["hits"], also)}
<div class="table-wrap"><table>
<thead><tr><th>栏目</th><th>榜单</th><th class="num">名次</th><th class="num">该榜主分</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table></div>
{related_html}
{columns_html}
<p class="muted"><a href="{escape(bucket_href(model_bucket(name)))}">{escape(models_letter_title(model_bucket(name)))}</a> · <a href="/models">全部模型</a></p>
"""
    ld = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": heading,
        "url": SITE + f"/model/{rec['slug']}",
        "inLanguage": "zh-CN",
        "description": desc,
        "isPartOf": {"@type": "WebSite", "name": BRAND, "url": SITE},
        "mainEntity": {
            "@type": "ItemList",
            "name": f"{name} 在各榜的名次",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": i,
                    "name": f"{hit['label']}第 {hit['rank']} 名",
                    "url": SITE + f"/{hit['page']}/{hit['key']}",
                }
                for i, hit in enumerate(rec["hits"], 1)
            ],
        },
    }
    return page(
        heading,
        body,
        current="models",
        description=desc,
        path=f"/model/{rec['slug']}",
        document_title=heading,
        crumbs=[("/", "首页"), ("/models", "按模型查看"), (f"/model/{rec['slug']}", name)],
        ld=ld,
    ), 200


def rss_item(title, link, guid, description, pub):
    parts = [
        "<item>",
        f"<title>{escape(title)}</title>",
        f"<link>{escape(link)}</link>",
        f'<guid isPermaLink="false">{escape(guid)}</guid>',
        f"<description>{escape(description)}</description>",
    ]
    if pub:
        parts.append(f"<pubDate>{escape(pub)}</pubDate>")
    parts.append("</item>")
    return "".join(parts)


def rss_feed(data):
    synced = data.get("synced_at") or ""
    built = rfc822(synced)
    items = []
    for post in load_post_index():
        slug = post.get("slug") or ""
        if not re.fullmatch(r"\d{4}-w\d{2}", slug):
            continue
        link = f"{SITE}/blog/{slug}"
        published = post.get("published") or ""
        items.append(rss_item(
            post.get("title") or slug,
            link,
            f"{link}#{published}",
            post.get("summary") or "",
            rfc822(published),
        ))
    seen_board_links = set()
    for board in data.get("boards") or []:
        cols = board.get("columns") or []
        rows = board.get("rows") or []
        name_at = cols.index("模型") if "模型" in cols else None
        top = []
        if name_at is not None:
            for row in rows[:3]:
                if name_at < len(row):
                    top.append(str(row[name_at]))
        link = SITE + indexable_board_path(board, data.get("boards") or [])
        if link in seen_board_links:
            continue
        seen_board_links.add(link)
        title = board_title(board.get("page") or "", board.get("key") or "", board.get("title") or "")
        summary = "、".join(top)
        if summary:
            summary = "前三名：" + summary
        stamp = rows_as_of(board) or board.get("fetched_at") or synced
        digest = board.get("content_hash") or stamp
        items.append(rss_item(title, link, f"{link}#{digest}", summary, rfc822(stamp)))
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f"<title>{escape(BRAND)}</title>"
        f"<link>{SITE}/</link>"
        f'<atom:link href="{SITE}/feed.xml" rel="self" type="application/rss+xml"/>'
        "<language>zh-CN</language>"
        f"<description>{escape(BLURB)}</description>"
        + (f"<lastBuildDate>{escape(built)}</lastBuildDate>" if built else "")
        + "".join(items)
        + "</channel></rss>"
    )
    return xml.encode("utf-8")


def sitemap_xml(data):
    entries = []

    def add(loc, when=""):
        day = lastmod_day(when)
        stamp = f"<lastmod>{escape(day)}</lastmod>" if day else ""
        entries.append(f"<url><loc>{escape(loc)}</loc>{stamp}</url>")

    add(SITE + "/", data.get("synced_at") or "")
    by_page = {}
    for board in data.get("boards") or []:
        by_page.setdefault(board.get("page"), []).append(board)
        own = f"/{board.get('page')}/{board.get('key')}"
        if indexable_board_path(board, data.get("boards") or []) != own:
            continue
        add(SITE + own, rows_as_of(board) or board.get("fetched_at") or "")
    for key in PAGES:
        times = [rows_as_of(board) or board.get("fetched_at") or "" for board in by_page.get(key, [])]
        add(SITE + "/" + key, max(times) if times else data.get("synced_at") or "")
    posts = [item for item in load_post_index() if re.fullmatch(r"\d{4}-w\d{2}", item.get("slug") or "")]
    add(SITE + "/blog", posts[0]["published"] if posts else "")
    for item in posts:
        add(f"{SITE}/blog/{item['slug']}", item.get("published") or "")
    add(SITE + "/models", data.get("synced_at") or "")
    add(SITE + "/feed.xml", data.get("synced_at") or (posts[0]["published"] if posts else ""))
    for bucket, _items in grouped_models(data):
        add(SITE + bucket_href(bucket), data.get("synced_at") or "")
    for rec in model_index(data).values():
        times = []
        for hit in rec.get("hits") or []:
            board = next(
                (item for item in data.get("boards") or [] if item.get("page") == hit.get("page") and item.get("key") == hit.get("key")),
                None,
            )
            if board:
                times.append(rows_as_of(board) or board.get("fetched_at") or "")
        add(SITE + "/model/" + urllib.parse.quote(rec["slug"]), max(times) if times else data.get("synced_at") or "")
    raw = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(entries) + "</urlset>"
    )
    return raw.encode()


FAVICON_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    b'<rect width="32" height="32" rx="6" fill="#9a3412"/>'
    b'<rect x="7" y="16" width="5" height="9" fill="#fff"/>'
    b'<rect x="14" y="10" width="5" height="15" fill="#fff"/>'
    b'<rect x="21" y="13" width="5" height="12" fill="#fff"/>'
    b'</svg>'
)


def load_post_index():
    path = DATA.parent / "posts" / "index.json"
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []


def load_post(slug):
    if not re.fullmatch(r"\d{4}-w\d{2}", slug or ""):
        return None
    path = DATA.parent / "posts" / f"{slug}.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _post_blob(post):
    try:
        return json.dumps(post or {}, ensure_ascii=False)
    except (TypeError, ValueError):
        return ""


def columns_mentioning_html(name, slug, aliases=None):
    needles = []
    for item in [name, slug, *(aliases or [])]:
        text = str(item or "").strip()
        if text and text not in needles:
            needles.append(text)
    href_slug = "/model/" + urllib.parse.quote(str(slug or ""))
    hits = []
    for item in load_post_index():
        post_slug = item.get("slug") or ""
        if not re.fullmatch(r"\d{4}-w\d{2}", post_slug):
            continue
        post = load_post(post_slug) or item
        blob = _post_blob(post)
        if href_slug in blob or any(needle in blob for needle in needles if len(needle) >= 2):
            hits.append(item)
    if not hits:
        return ""
    links = "、".join(
        f'<a href="/blog/{escape(item.get("slug") or "")}">{escape(item.get("title") or item.get("slug") or "")}</a>'
        for item in hits[:6]
    )
    return f'<p>提到这个名字的每周专栏：{links}</p>'


def blog_list():
    posts = load_post_index()
    cards = []
    for item in posts:
        cards.append(
            f'<a class="card" href="/blog/{escape(item.get("slug") or "")}">'
            f'<strong>{escape(item.get("title") or "")}</strong>'
            f'<span class="muted">{escape(display_time(item.get("published") or ""))} · {escape(item.get("summary") or "")}</span></a>'
        )
    card_html = f"<div class='cards'>{''.join(cards)}</div>" if cards else ""
    latest = posts[0].get("published") if posts else ""
    desc = blog_index_description(len(posts), latest)
    body = blog_index_prose(len(posts)) + card_html
    return page(
        BLOG_H1,
        body,
        current="blog",
        description=desc,
        path="/blog",
        document_title=blog_title(),
        crumbs=[("/", "首页"), ("/blog", "专栏")],
        ld={
            "@context": "https://schema.org",
            "@type": "Blog",
            "name": "专栏",
            "url": SITE + "/blog",
            "inLanguage": "zh-CN",
            "description": desc,
            "isPartOf": {"@type": "WebSite", "name": BRAND, "url": SITE},
        },
    )


def blog_post(slug):
    post = load_post(slug)
    if not post:
        return page(
            "没有这篇专栏",
            "<p>这篇专栏不存在。</p>",
            current="blog",
            path=f"/blog/{slug}",
            robots="noindex",
        ), 404
    published = post.get("published") or ""
    body = render_column(post)
    title = post.get("title") or "专栏"
    description = blog_post_description(title, post.get("summary") or "", published)
    heading = blog_post_title(title)
    ld = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "headline": title,
        "description": description,
        "inLanguage": "zh-CN",
        "url": SITE + f"/blog/{slug}",
        "mainEntityOfPage": SITE + f"/blog/{slug}",
        "datePublished": published,
        "dateModified": published,
        "author": {"@type": "Organization", "name": BRAND, "url": SITE},
        "publisher": {"@type": "Organization", "name": BRAND, "url": SITE},
        "image": SITE + "/og.png",
        "isPartOf": {"@type": "Blog", "name": "专栏", "url": SITE + "/blog"},
    }
    return page(
        title,
        body,
        current="blog",
        description=description,
        path=f"/blog/{slug}",
        document_title=heading,
        crumbs=[("/", "首页"), ("/blog", "专栏"), (f"/blog/{slug}", post.get("title") or slug)],
        ld=ld,
        og_type="article",
        published=published,
    ), 200


def advertise_page():
    ads = load_ads()
    contact = (ads.get("contact") or "").strip()
    rows = []
    for slot in ads.get("slots") or []:
        sold = bool((slot.get("ad") or {}).get("name"))
        state = "已售" if sold else "空置"
        name = slot.get("name") or ""
        if contact and not sold:
            link = f"<a href='{escape(mailto_quote(contact, name))}'>发邮件并写上报价</a>"
        elif sold:
            link = ""
        else:
            link = ""
        rows.append(
            "<tr>"
            f"<td>{escape(name)}</td>"
            f"<td>{escape(slot.get('where') or '')}</td>"
            f"<td>{escape(slot.get('format') or '')}</td>"
            f"<td>{escape(str(slot.get('price') or '面议'))}</td>"
            f"<td>{state}</td>"
            f"<td>{link}</td>"
            "</tr>"
        )
    mail = ""
    if contact:
        mail = (
            f"<p>购买请发邮件到 <a href='mailto:{escape(contact)}'>{escape(contact)}</a>。"
            "邮件里写明想买的位置和报价。</p>"
        )
    body = f"""
<p>这些位置卖给提供模型调用额度的服务商。广告出现在排名外面，页面上写明「广告」，不改变名次。价格面议，由你在邮件里报价。</p>
{mail}
<table>
<thead><tr><th>位置</th><th>出现在哪</th><th>内容</th><th>价格</th><th>状态</th><th></th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
"""
    return page("广告位", body, description="购买广告位请发邮件并写上报价。", path="/advertise", robots="noindex")


def parse_iso(value):
    text = (value or "").strip()
    if not text:
        return None
    try:
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def ready_status(data):
    """Readiness: parseable data with a successful board fetch in the last 36 hours."""
    if data.get("_load_error") or not (data.get("boards") or []):
        return 503, b"no-data\n"
    horizon = datetime.now(timezone(timedelta(hours=8))) - timedelta(hours=36)
    latest = None
    success = 0
    for board in data.get("boards") or []:
        if board.get("error"):
            continue
        success += 1
        stamp = parse_iso(board.get("fetched_at") or board.get("rows_at") or data.get("synced_at"))
        if stamp is not None and (latest is None or stamp > latest):
            latest = stamp
    if success == 0:
        return 503, b"fetch-failed\n"
    if latest is None or latest < horizon:
        return 503, b"stale\n"
    return 200, b"ok\n"


SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
    ("X-Frame-Options", "SAMEORIGIN"),
    (
        "Content-Security-Policy",
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
        "script-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'",
    ),
)


def verification_file(name):
    """Serve a Search Console / Bing Webmaster verification file from VERIFY_ROOT."""
    if not VERIFY_NAME_RE.fullmatch(name or ""):
        return None
    root = VERIFY_ROOT.resolve()
    path = (VERIFY_ROOT / name)
    try:
        path = path.resolve()
        if path.parent != root:
            return None
        body = path.read_bytes()
    except OSError:
        return None
    ctype = "text/xml; charset=utf-8" if name.endswith(".xml") else "text/html; charset=utf-8"
    return 200, ctype, body


def favicon_ico():
    """A tiny 16x16 ICO matching the SVG mark. No third-party tools."""
    import struct
    width = 16
    pixels = bytearray()
    for y in range(width - 1, -1, -1):
        for x in range(width):
            r, g, b, a = 0x9A, 0x34, 0x12, 255
            def bar(x0, y0, w, h):
                return x0 <= x < x0 + w and y0 <= y < y0 + h
            if bar(3, 8, 3, 5) or bar(7, 5, 3, 8) or bar(10, 6, 3, 7):
                r, g, b = 255, 255, 255
            pixels.extend((b, g, r, a))
    xor = bytes(pixels)
    and_mask = b"\x00" * (4 * width)
    dib = struct.pack("<IiiHHIIiiII", 40, width, width * 2, 1, 32, 0, len(xor), 0, 0, 0, 0)
    image = dib + xor + and_mask
    entry = struct.pack("<BBBBHHII", width, width, 0, 0, 1, 32, len(image), 6 + 16)
    return struct.pack("<HHH", 0, 1, 1) + entry + image


def cache_for(path, status, ctype):
    if status >= 400:
        return "no-store"
    if path in ("/healthz", "/readyz") or path.startswith("/.well-known/acme-challenge/"):
        return "no-store"
    if VERIFY_NAME_RE.fullmatch(path.lstrip("/")):
        return "no-store"
    if path in ("/favicon.svg", "/favicon.ico", "/og.png"):
        return "public, max-age=86400"
    if path == f"/{INDEXNOW_KEY}.txt" or path == "/robots.txt":
        return "public, max-age=86400"
    if path in ("/feed.xml", "/sitemap.xml"):
        return "public, max-age=300"
    return "public, max-age=120"


def http_date(stamp):
    if stamp is None:
        return ""
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return format_datetime(stamp.astimezone(timezone.utc), usegmt=True)


def validators_for(path, body, status):
    if status >= 400 or not body:
        return []
    headers = [("ETag", '"' + hashlib.sha256(body).hexdigest()[:16] + '"')]
    stamp = None
    clean = (path or "/").rstrip("/") or "/"
    if clean == "/og.png":
        try:
            stamp = datetime.fromtimestamp(OG_IMAGE_PATH.stat().st_mtime, timezone.utc)
        except OSError:
            stamp = None
    elif DATA.exists():
        try:
            stamp = datetime.fromtimestamp(DATA.stat().st_mtime, timezone.utc)
        except OSError:
            stamp = None
    if stamp is not None:
        headers.append(("Last-Modified", http_date(stamp)))
    return headers


def not_modified(request_headers, response_headers):
    headers = {key.lower(): value for key, value in response_headers}
    inm = ""
    ims = ""
    if request_headers is not None:
        inm = str(request_headers.get("If-None-Match") or "").strip()
        ims = str(request_headers.get("If-Modified-Since") or "").strip()
    etag = headers.get("etag") or ""
    if etag and inm and inm == etag:
        return True
    last_mod = headers.get("last-modified") or ""
    if last_mod and ims:
        try:
            return parsedate_to_datetime(ims) >= parsedate_to_datetime(last_mod)
        except (TypeError, ValueError, IndexError, OverflowError):
            return False
    return False


class Handler(BaseHTTPRequestHandler):
    server_version = "rank"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    def version_string(self):
        return "rank"

    def do_HEAD(self):
        self._respond(write_body=False)

    def do_GET(self):
        self._respond(write_body=True)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
        if path == "/advertise":
            body = b"method not allowed\n"
            self.send_response(405)
            self.send_header("Allow", "GET, HEAD")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404)

    def _respond(self, write_body):
        status, ctype, body, extra_headers = self._build()
        path = urllib.parse.urlparse(self.path).path
        headers = list(SECURITY_HEADERS)
        headers.append(("Cache-Control", cache_for(path.rstrip("/") or "/", status, ctype)))
        clean = path.rstrip("/") or "/"
        if clean in ("/healthz", "/readyz") or VERIFY_NAME_RE.fullmatch(path.lstrip("/")):
            headers.append(("X-Robots-Tag", "noindex"))
        for key, value in extra_headers:
            headers = [(k, v) for k, v in headers if k.lower() != key.lower()]
            headers.append((key, value))
        for key, value in validators_for(clean, body, status):
            headers = [(k, v) for k, v in headers if k.lower() != key.lower()]
            headers.append((key, value))
        if status == 200 and not_modified(getattr(self, "headers", None), headers):
            self.send_response(304)
            self.send_header("Connection", "close")
            for key, value in headers:
                if key.lower() in {"etag", "last-modified", "cache-control"}:
                    self.send_header(key, value)
            self.end_headers()
            return
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        if write_body:
            self.wfile.write(body)

    def _build(self):
        parsed = urllib.parse.urlparse(self.path)
        raw_path = parsed.path
        acme = acme_challenge(raw_path)
        if acme is not None:
            status, ctype, body = acme
            return status, ctype, body, (("Cache-Control", "no-store"),)
        if raw_path != "/" and raw_path.endswith("/"):
            loc = raw_path.rstrip("/")
            if parsed.query:
                loc += "?" + parsed.query
            return 301, "text/plain; charset=utf-8", b"moved\n", (("Location", loc),)
        path = raw_path.rstrip("/") or "/"
        if path == "/healthz":
            body = b"ok\n"
            return 200, "text/plain; charset=utf-8", body, ()
        if path == "/favicon.svg":
            return 200, "image/svg+xml", FAVICON_SVG, ()
        if path == "/favicon.ico":
            return 200, "image/x-icon", favicon_ico(), ()
        if path == "/og.png":
            try:
                return 200, "image/png", OG_IMAGE_PATH.read_bytes(), ()
            except OSError:
                return 404, "text/plain; charset=utf-8", b"missing\n", ()
        verify = verification_file(path.lstrip("/"))
        if verify is not None:
            return verify[0], verify[1], verify[2], (("Cache-Control", "no-store"),)
        data = load()
        if path == "/readyz":
            status, body = ready_status(data)
            return status, "text/plain; charset=utf-8", body, ()
        if path == f"/{INDEXNOW_KEY}.txt":
            return 200, "text/plain; charset=utf-8", INDEXNOW_KEY.encode(), ()
        if path == "/feed.xml":
            return 200, "application/rss+xml; charset=utf-8", rss_feed(data), ()
        if path == "/robots.txt":
            text = (
                "User-agent: *\n"
                "Allow: /\n"
                "Disallow: /healthz\n"
                "Disallow: /readyz\n"
                "Disallow: /advertise\n"
                "Sitemap: https://rank.seqandchem.com/sitemap.xml\n"
            )
            return 200, "text/plain; charset=utf-8", text.encode(), ()
        if path == "/sitemap.xml":
            return 200, "application/xml; charset=utf-8", sitemap_xml(data), ()
        status = 200
        if path == "/":
            html = home(data)
        elif path[1:] in PAGES:
            html = section(data, path[1:])
        else:
            parts = path.strip("/").split("/")
            if path == "/blog":
                html = blog_list()
            elif len(parts) == 2 and parts[0] == "blog":
                html, status = blog_post(parts[1])
            elif path == "/models":
                html = models_page(data)
            elif len(parts) == 2 and parts[0] == "models":
                token = urllib.parse.unquote(parts[1])
                if len(token) == 1 and "A" <= token <= "Z":
                    loc = "/models/" + token.lower()
                    return 301, "text/plain; charset=utf-8", b"moved\n", (("Location", loc),)
                html, status = models_bucket_page(data, token)
            elif path == "/advertise":
                html = advertise_page()
            elif len(parts) == 2 and parts[0] == "model":
                want = urllib.parse.unquote(parts[1])
                rec, aliased = resolve_model(data, want)
                if rec and aliased:
                    loc = "/model/" + urllib.parse.quote(rec["slug"])
                    return 301, "text/plain; charset=utf-8", b"moved\n", (("Location", loc),)
                folded = model_slug(want)
                if folded != want and folded != "model":
                    folded_rec, _folded_alias = resolve_model(data, folded)
                    if folded_rec or retired_appearance(folded):
                        target = folded_rec["slug"] if folded_rec else folded
                        loc = "/model/" + urllib.parse.quote(target)
                        return 301, "text/plain; charset=utf-8", b"moved\n", (("Location", loc),)
                html, status = model_page(data, want)
            elif len(parts) == 2 and parts[0] in PAGES:
                snap = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("snap", [""])[0]
                html, status = board_page(data, parts[0], parts[1], snap)
            else:
                html = page("没有这一页", "<p>没有这个地址。</p>", path=path, robots="noindex")
                status = 404
        return status, "text/html; charset=utf-8", html.encode("utf-8"), ()

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))


class RankServer(ThreadingHTTPServer):
    # Default TCPServer backlog is 5; a short crawl burst can otherwise be refused.
    request_queue_size = 128


def serve(port, context=None, host=None):
    httpd = RankServer((HOST if host is None else host, port), Handler)
    if context is not None:
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    httpd.serve_forever()


if __name__ == "__main__":
    import threading
    host, port, enable_tls, cert, key = listen_settings()
    tls_on = bool(enable_tls and cert.exists() and key.exists())
    print(f"listen {host}:{port} tls={'on' if tls_on else 'off'}", flush=True)
    if tls_on:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        if AOP_CA.is_file():
            # Require a client cert signed by the rank-only Origin Pull CA.
            # The HTTP port is unchanged so HTTP-01 renewal still works.
            ctx.load_verify_locations(cafile=str(AOP_CA))
            ctx.verify_mode = ssl.CERT_REQUIRED
        threading.Thread(target=serve, args=(443, ctx, host), daemon=True).start()
    serve(port, host=host)
