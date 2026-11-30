#!/usr/bin/env python3
"""One site, a separate page for each tracked leaderboard."""

import json
import re
import ssl
import urllib.parse
from datetime import datetime, timedelta, timezone
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from common import score_index

DATA = Path("/var/lib/llm-rank/boards.json")
ADS = DATA.parent / "ads.json"
ACME_ROOT = Path("/var/lib/llm-rank/acme-www")
CERT = Path("/etc/letsencrypt/live/rank.seqandchem.com/fullchain.pem")
KEY = Path("/etc/letsencrypt/live/rank.seqandchem.com/privkey.pem")
ACME_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")
HOST = "0.0.0.0"
PORT = 80

SITE = "https://rank.seqandchem.com"
INDEXNOW_KEY = "8f3c1e0a7b2d4e6f9a1c3d5e7f902468"
BLURB = "每天中午汇总 Arena、Artificial Analysis、LiveBench、Epoch、Hugging Face、司南等公开榜。模型总榜和开源榜分开，每一页都写明跟踪的网站。"
PAGES = {
    "rank": "模型排名",
    "open": "开源模型排名",
}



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


def page(title, body, current="", description="", path="/", document_title="", crumbs=None, robots="", ld=None):
    nav = []
    for key, label in PAGES.items():
        cls = " on" if current == key else ""
        nav.append(f'<a class="{cls.strip()}" href="/{key}">{escape(label)}</a>')
    blog_cls = "on" if current == "blog" else ""
    nav.append(f'<a class="{blog_cls}" href="/blog">专栏</a>')
    desc = description or BLURB
    canonical = SITE + (path if path.startswith("/") else "/" + path)
    full_title = document_title or title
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
    ld_html = ""
    if ld:
        payload = json.dumps(ld, ensure_ascii=False).replace("<", "\\u003c")
        ld_html = f'<script type="application/ld+json">{payload}</script>'
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(full_title)}</title>
<meta name="description" content="{escape(desc)}">
{robots_html}
<link rel="canonical" href="{escape(canonical)}">
<link rel="alternate" type="application/rss+xml" title="大模型排名" href="{SITE}/feed.xml">
<meta property="og:type" content="website">
<meta property="og:locale" content="zh_CN">
<meta property="og:site_name" content="模型榜单">
<meta property="og:title" content="{escape(full_title)}">
<meta property="og:description" content="{escape(desc)}">
<meta property="og:url" content="{escape(canonical)}">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{escape(full_title)}">
<meta name="twitter:description" content="{escape(desc)}">
{ld_html}
<style>
:root {{ color-scheme: light; --ink:#1c1917; --muted:#57534e; --line:#e7e5e4; --bg:#fafaf9; --card:#fff; --accent:#9a3412; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; font:15px/1.55 "Iowan Old Style", Palatino, "Songti SC", serif; color:var(--ink); background:var(--bg); }}
header {{ background:var(--card); border-bottom:1px solid var(--line); }}
.wrap {{ max-width:1080px; margin:0 auto; padding:20px 20px 48px; }}
.top {{ display:flex; justify-content:space-between; gap:16px; align-items:end; flex-wrap:wrap; }}
h1 {{ font-size:28px; line-height:1.2; margin:0; letter-spacing:-0.02em; }}
nav {{ display:flex; gap:8px; }}
nav a {{ text-decoration:none; color:var(--ink); border:1px solid var(--line); padding:6px 12px; border-radius:999px; background:#fff; }}
nav a.on {{ background:var(--ink); color:#fff; border-color:var(--ink); }}
.crumbs {{ margin:0 0 14px; color:var(--muted); font-size:13px; }}
.crumbs a {{ color:var(--muted); }}
h2 {{ font-size:20px; margin:28px 0 8px; }}
p {{ margin:8px 0; }}
.muted {{ color:var(--muted); }}
.source {{ border-left:3px solid var(--accent); padding:8px 12px; background:#fff; }}
a {{ color:var(--accent); }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); gap:12px; }}
.card {{ display:block; background:#fff; border:1px solid var(--line); padding:14px; text-decoration:none; color:inherit; }}
.card strong {{ display:block; margin-bottom:4px; }}
table {{ width:100%; border-collapse:collapse; background:#fff; font-size:14px; }}
th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--line); vertical-align:top; }}
th {{ font-size:12px; letter-spacing:.04em; color:var(--muted); font-weight:600; }}
td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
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
<footer>每天 12:00（上海）同步一次。分数只来自各网站当次公开数据，同步失败的页面不会填入猜测名次。广告单独标明，不进入排名。<a href="/models">按模型查看</a> · <a href="/advertise">广告合作</a></footer>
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


def home(data):

    synced = escape(data.get("synced_at") or "尚未同步")
    blocks = []
    by = {}
    for b in data.get("boards") or []:
        by.setdefault(b["page"], []).append(b)
    for key, label in PAGES.items():
        cards = []
        for b in by.get(key, []):
            if b.get("kept_previous") or b.get("error"):
                until = rows_as_of(b)
                state = f"本次同步失败，名次截至 {until}" if until else "本次同步失败"
            else:
                state = "已同步"
            cards.append(
                f'<a class="card" href="/{escape(key)}/{escape(b["key"])}">'
                f'<strong>{escape(b["title"])}</strong>'
                f'<span class="muted">{escape(state)} · {len(b.get("rows") or [])} 行</span></a>'
            )
        blocks.append(f"<h2>{escape(label)}</h2><div class='cards'>{''.join(cards)}</div>")
    body = (
        "<p>这里每天汇总公开榜上的大模型排名和开源模型排名。"
        "每张榜、每个模型都有单独页面，写明名次和这份榜在测什么。</p>"
        f"<p class='muted'>最近同步：{synced}</p>"
        + render_slot("home-banner")
        + "".join(blocks)
    )
    return page(
        "大模型排名",
        body,
        description="大模型排名与开源模型排名。每天汇总 Arena、Artificial Analysis、LiveBench、Epoch、Hugging Face、司南等公开榜的名次。",
        path="/",
        document_title="大模型排名与开源模型排名",
        ld={
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "大模型排名",
            "url": SITE,
            "inLanguage": "zh-CN",
            "description": "每天汇总公开榜上的大模型排名和开源模型排名。",
        },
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
        cards.append(
            f'<a class="card" href="/{escape(key)}/{escape(b["key"])}">'
            f'<strong>{escape(b["title"])}</strong>'
            f'<span class="muted">{escape(about)}</span></a>'
        )
    body = (
        f"<p>{escape(label)}按来源分开。点进一张榜看名次，点模型名看它在各榜的位置。</p>"
        + render_slot(f"{key}-banner")
        + f"<div class='cards'>{''.join(cards)}</div>"
    )
    desc = {
        "rank": "大模型排名，汇总盲测、综合评测和学术榜上的当前名次。",
        "open": "开源模型排名，只看开放权重模型在各公开榜上的名次。",
    }.get(key, label)
    return page(
        label,
        body,
        key,
        description=desc,
        path=f"/{key}",
        crumbs=[("/", "首页"), (f"/{key}", label)],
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


def board_page(data, group, key, snap=""):
    b = next((x for x in data.get("boards") or [] if x["page"] == group and x["key"] == key), None)
    label = PAGES.get(group, "")
    if not b:
        return page("没有这一页", "<p>没有这个榜单。</p>", group), 404
    viewing = None
    if snap:
        viewing = load_snapshot(group, key, snap)
        if viewing is None:
            return page("没有这份快照", "<p>这个时间的排名快照不存在。</p>", group), 404
    shown = viewing or b
    rows = shown.get("rows") or []
    cols = shown.get("columns") or b.get("columns") or []
    model_col = next((i for i, col in enumerate(cols) if col == "模型"), None)

    def cell(tag, i, value):
        cls = " class=\"num\"" if i else ""
        text = str(value)
        if tag == "td" and i == model_col and text.strip():
            href = "/model/" + urllib.parse.quote(model_slug(text))
            return f'<td><a href="{escape(href)}">{escape(text)}</a></td>'
        return f"<{tag}{cls}>{escape(text)}</{tag}>"

    head = "".join(cell("th", i, c) for i, c in enumerate(cols))
    body_rows = []
    for row in rows:
        body_rows.append("<tr>" + "".join(cell("td", i, value) for i, value in enumerate(row)) + "</tr>")
    table = f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>" if rows else ""
    err = f"<div class='err'>这次同步没有拿到榜单：{escape(b.get('error') or '')}</div>" if b.get("error") else ""
    note = f"<p class='muted'>{escape(shown.get('note') or b.get('note') or '')}</p>" if (shown.get("note") or b.get("note")) else ""
    snaps = history_index().get(f"{group}/{key}") or b.get("snapshots") or []
    options = ['<option value="">当前排名</option>']
    for item in snaps:
        sid = item.get("id") or ""
        if not re.fullmatch(r"\d{8}T\d{6}", sid):
            continue
        status = item.get("status") or ("changed" if item.get("changed") else "same")
        mark = {"first": "首次记录", "changed": "排名有更新", "same": "没有更新，沿用上一份"}.get(status, "快照")
        selected = " selected" if sid == snap else ""
        options.append(
            f'<option value="{escape(sid)}"{selected}>{escape(item.get("at") or sid)} · {mark}</option>'
        )
    picker = (
        f'<form method="get" action="/{escape(group)}/{escape(key)}">'
        f'<label>回溯 <select name="snap" onchange="this.form.submit()">{"".join(options)}</select></label>'
        f'</form>'
    )
    if viewing:
        status = viewing.get("status") or ("changed" if viewing.get("changed") else "same")
        state = {
            "first": "这是这份榜单的第一份快照。",
            "changed": "这份快照是排名更新后的新名次。上一份仍可在列表里回溯。",
            "same": "当时来源没有更新，这份快照保存的是上一份排名。",
        }.get(status, "这是当时保存的排名。")
        when = f'<p class="source">正在查看 {escape(viewing.get("at") or snap)}。{escape(state)} <a href="/{escape(group)}/{escape(key)}">回到当前排名</a></p>'
    elif b.get("kept_previous") or (b.get("error") and (shown.get("rows") or b.get("rows"))):
        until = rows_as_of(b)
        until_txt = escape(until) if until else "上一份有效数据"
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
            '<p class="source">官网这张学术开源评测集含对照用的非开源模型。'
            '这一页只保留官方标记为开源的行，名次按平均分在开源模型中重排。</p>'
        )
    body = f"""
<p class="muted"><a href="/{escape(group)}">{escape(label)}</a></p>
<div class="source">
<div>跟踪网站：{escape(b['source_name'])}</div>
<div class="muted">{escape(b.get('about') or '')}</div>
</div>
{picker}
{when}
{gap}
{render_slot("board-banner")}
<p class="muted">记录时间：{escape(shown.get("at") or rows_as_of(shown if viewing else b) or "")} · {len(rows)} 行</p>
{note}{err}{table}
"""
    desc = (b.get("about") or BLURB)[:160]
    names = []
    if model_col is not None:
        for row in rows[:10]:
            if model_col < len(row) and str(row[model_col]).strip():
                names.append(str(row[model_col]).strip())
    ld = {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": f"{b['title']} 排名",
        "itemListOrder": "https://schema.org/ItemListOrderAscending",
        "numberOfItems": len(names),
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "url": SITE + "/model/" + urllib.parse.quote(model_slug(name))}
            for i, name in enumerate(names, 1)
        ],
    }
    return page(
        b["title"],
        body,
        group,
        description=desc,
        path=f"/{group}/{key}",
        document_title=f"{b['title']} 排名",
        crumbs=[("/", "首页"), (f"/{group}", label), (f"/{group}/{key}", b["title"])],
        ld=ld,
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


def model_slug(name):
    text = re.sub(r"\s+", " ", str(name)).strip().lower().replace(" ", "-")
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff.+_-]", "", text)
    return text[:96] or "model"


def model_index(data):
    found = {}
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
            slug = model_slug(name)
            rec = found.setdefault(slug, {"name": name, "hits": []})
            rec["hits"].append({
                "page": board.get("page"),
                "key": board.get("key"),
                "title": board.get("title") or "",
                "label": PAGES.get(board.get("page"), ""),
                "rank": row[0] if row else "",
                "score": row[score_at] if score_at is not None and score_at < len(row) else "",
            })
    return found


def models_page(data):
    items = sorted(model_index(data).values(), key=lambda rec: rec["name"].lower())
    cards = []
    for rec in items:
        slug = model_slug(rec["name"])
        boards = "、".join(hit["label"] for hit in rec["hits"][:3])
        cards.append(
            f'<a class="card" href="/model/{escape(slug)}">'
            f'<strong>{escape(rec["name"])}</strong>'
            f'<span class="muted">出现在{escape(boards)}，共 {len(rec["hits"])} 个榜</span></a>'
        )
    body = (
        "<p>按模型查看它在大模型排名和开源模型排名里的名次。名字点进去是本站页面。</p>"
        + f"<div class='cards'>{''.join(cards)}</div>"
    )
    return page(
        "按模型查看排名",
        body,
        description="按模型查看它在大模型排名和开源模型排名里的当前名次。",
        path="/models",
        crumbs=[("/", "首页"), ("/models", "按模型查看")],
    )


def model_page(data, slug):
    rec = model_index(data).get(slug)
    if not rec:
        return page("没有这个模型", "<p>当前榜单里没有这个名字。</p>"), 404
    name = rec["name"]
    rows = []
    for hit in rec["hits"]:
        rows.append(
            "<tr>"
            f"<td>{escape(hit['label'])}</td>"
            f"<td><a href='/{escape(hit['page'])}/{escape(hit['key'])}'>{escape(hit['title'])}</a></td>"
            f"<td class='num'>{escape(str(hit['rank']))}</td>"
            f"<td class='num'>{escape(str(hit['score']))}</td>"
            "</tr>"
        )
    places = "、".join(f"{hit['label']}第 {hit['rank']} 名" for hit in rec["hits"][:4])
    body = f"""
<p>{escape(name)} 当前{escape(places)}。</p>
<table>
<thead><tr><th>栏目</th><th>榜单</th><th class="num">名次</th><th class="num">该榜主分</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
<p class="muted"><a href="/models">全部模型</a></p>
"""
    return page(
        f"{name} 排名",
        body,
        description=f"{name} 在大模型排名和开源模型排名中的当前名次。",
        path=f"/model/{slug}",
        crumbs=[("/", "首页"), ("/models", "按模型查看"), (f"/model/{slug}", name)],
    ), 200


def rss_feed(data):
    synced = data.get("synced_at") or ""
    items = []
    for board in data.get("boards") or []:
        cols = board.get("columns") or []
        rows = board.get("rows") or []
        name_at = cols.index("模型") if "模型" in cols else None
        top = []
        if name_at is not None:
            for row in rows[:3]:
                if name_at < len(row):
                    top.append(str(row[name_at]))
        link = f"{SITE}/{board.get('page')}/{board.get('key')}"
        title = f"{board.get('title')} 排名"
        summary = "、".join(top)
        if summary:
            summary = "前三名：" + summary
        items.append(
            "<item>"
            f"<title>{escape(title)}</title>"
            f"<link>{escape(link)}</link>"
            f"<guid>{escape(link)}</guid>"
            f"<description>{escape(summary)}</description>"
            "</item>"
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        "<title>大模型排名</title>"
        f"<link>{SITE}/</link>"
        "<description>每天汇总公开榜上的大模型排名和开源模型排名。</description>"
        f"<lastBuildDate>{escape(synced)}</lastBuildDate>"
        + "".join(items)
        + "</channel></rss>"
    )
    return xml.encode("utf-8")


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


def blog_list():
    posts = load_post_index()
    if not posts:
        body = "<p>专栏还没有文章。每周一中午同步之后发一篇，讲当时最靠前的模型。</p>"
    else:
        cards = []
        for item in posts:
            cards.append(
                f'<a class="card" href="/blog/{escape(item.get("slug") or "")}">'
                f'<strong>{escape(item.get("title") or "")}</strong>'
                f'<span class="muted">{escape(item.get("published") or "")} · {escape(item.get("summary") or "")}</span></a>'
            )
        body = "<p>每周一篇，只根据本站当时的名次讲最靠前的模型。</p>" + f"<div class='cards'>{''.join(cards)}</div>"
    return page(
        "专栏",
        body,
        current="blog",
        description="每周一篇，讲解当前公开榜上最靠前的模型。",
        path="/blog",
        crumbs=[("/", "首页"), ("/blog", "专栏")],
    )


def blog_post(slug):
    post = load_post(slug)
    if not post:
        return page("没有这篇专栏", "<p>这篇专栏不存在。</p>", current="blog"), 404
    paragraphs = "".join(f"<p>{part}</p>" for part in post.get("paragraphs") or [])
    body = f'<p class="muted">{escape(post.get("published") or "")}</p>{paragraphs}<p class="muted"><a href="/blog">全部专栏</a></p>'
    return page(
        post.get("title") or "专栏",
        body,
        current="blog",
        description=post.get("summary") or "",
        path=f"/blog/{slug}",
        crumbs=[("/", "首页"), ("/blog", "专栏"), (f"/blog/{slug}", post.get("title") or slug)],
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


class Handler(BaseHTTPRequestHandler):

    protocol_version = "HTTP/1.1"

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
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        for key, value in extra_headers:
            self.send_header(key, value)
        self.end_headers()
        if write_body:
            self.wfile.write(body)

    def _build(self):
        raw_path = urllib.parse.urlparse(self.path).path
        acme = acme_challenge(raw_path)
        if acme is not None:
            status, ctype, body = acme
            return status, ctype, body, (("Cache-Control", "no-store"),)
        path = raw_path.rstrip("/") or "/"
        if path == "/healthz":
            body = b"ok\n"
            return 200, "text/plain; charset=utf-8", body, ()
        data = load()
        if path == "/readyz":
            status, body = ready_status(data)
            return status, "text/plain; charset=utf-8", body, ()
        if path == f"/{INDEXNOW_KEY}.txt":
            return 200, "text/plain; charset=utf-8", INDEXNOW_KEY.encode(), ()
        if path == "/feed.xml":
            return 200, "application/rss+xml; charset=utf-8", rss_feed(data), ()
        if path == "/robots.txt":
            text = "User-agent: *\nAllow: /\nSitemap: https://rank.seqandchem.com/sitemap.xml\n"
            return 200, "text/plain; charset=utf-8", text.encode(), ()
        if path == "/sitemap.xml":
            urls = [SITE + "/", SITE + "/rank", SITE + "/open", SITE + "/models", SITE + "/blog"]
            for item in load_post_index():
                if re.fullmatch(r"\d{4}-w\d{2}", item.get("slug") or ""):
                    urls.append(f"{SITE}/blog/{item['slug']}")
            for b in data.get("boards") or []:
                urls.append(f"{SITE}/{b['page']}/{b['key']}")
            for slug in model_index(data):
                urls.append(SITE + "/model/" + urllib.parse.quote(slug))
            lastmod = escape((data.get("synced_at") or "")[:10])
            stamp = f"<lastmod>{lastmod}</lastmod>" if lastmod else ""
            items = "".join(f"<url><loc>{escape(u)}</loc>{stamp}</url>" for u in urls)
            raw = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                + items + "</urlset>"
            ).encode()
            return 200, "application/xml; charset=utf-8", raw, ()
        status = 200
        if path == "/":
            html = home(data)
        elif path in ("/rank", "/open"):
            html = section(data, path[1:])
        else:
            parts = path.strip("/").split("/")
            if path == "/blog":
                html = blog_list()
            elif len(parts) == 2 and parts[0] == "blog":
                html, status = blog_post(parts[1])
            elif path == "/models":
                html = models_page(data)
            elif path == "/advertise":
                html = advertise_page()
            elif len(parts) == 2 and parts[0] == "model":
                html, status = model_page(data, urllib.parse.unquote(parts[1]))
            elif len(parts) == 2 and parts[0] in PAGES:
                snap = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("snap", [""])[0]
                html, status = board_page(data, parts[0], parts[1], snap)
            else:
                html = page("没有这一页", "<p>没有这个地址。</p>")
                status = 404
        return status, "text/html; charset=utf-8", html.encode("utf-8"), ()

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args))


def serve(port, context=None):
    httpd = ThreadingHTTPServer((HOST, port), Handler)
    if context is not None:
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    httpd.serve_forever()


if __name__ == "__main__":
    import threading
    if CERT.exists() and KEY.exists():
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT, KEY)
        threading.Thread(target=serve, args=(443, ctx), daemon=True).start()
    serve(PORT)
