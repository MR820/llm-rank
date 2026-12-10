import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import {
  FUTURE_SLACK_MS,
  MONITOR_USER_AGENT,
  PRODUCTION_TARGETS,
  STALE_AFTER_MS,
  freshnessError,
  runChecks,
} from "../deploy/cloudflare-uptime-worker/worker.mjs";

const workerSource = readFileSync(
  fileURLToPath(new URL("../deploy/cloudflare-uptime-worker/worker.mjs", import.meta.url)),
  "utf8",
);

function iso(offsetMs, from = Date.parse("2026-12-04T00:00:00+08:00")) {
  return new Date(from + offsetMs).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function html(syncAt, recordAt) {
  return `<p class='muted'>最近同步：${syncAt}</p><p class="muted">记录时间：${recordAt} · 40 行</p>`;
}

function mockFetch(routes) {
  const seen = [];
  const impl = async (url, options = {}) => {
    seen.push({
      url,
      ua: options.headers?.["User-Agent"] || "",
      accept: options.headers?.Accept || "",
    });
    const route = routes[url];
    if (!route) return new Response("missing", { status: 404 });
    return new Response(route.body ?? "", { status: route.status ?? 200 });
  };
  impl.seen = seen;
  return impl;
}

function targets(origin) {
  return {
    pages: [`${origin}/`, `${origin}/rank`, `${origin}/open`, `${origin}/blog`, `${origin}/models`],
    health: [`${origin}/healthz`, `${origin}/readyz`],
    home: `${origin}/`,
    boards: [`${origin}/rank/arena`, `${origin}/open/arena`],
  };
}

test("worker source keeps the SeqChem shape without webhook secrets", () => {
  assert.match(workerSource, /async scheduled\(/);
  assert.doesNotMatch(workerSource, /async fetch\(/);
  assert.equal(STALE_AFTER_MS, 36 * 60 * 60 * 1000);
  assert.match(MONITOR_USER_AGENT, /^llm-rank-Uptime\//);
  assert.equal(MONITOR_USER_AGENT.includes("Python-urllib"), false);
  assert.equal(workerSource.includes("FEISHU_WEBHOOK"), false);
  assert.equal(workerSource.includes("hooks.feishu"), false);
  for (const url of [...PRODUCTION_TARGETS.pages, ...PRODUCTION_TARGETS.health, PRODUCTION_TARGETS.home, ...PRODUCTION_TARGETS.boards]) {
    assert.equal(url.startsWith("https://rank.seqandchem.com"), true);
  }
});

test("fresh local targets pass and send the worker user agent", async () => {
  const now = Date.parse("2026-12-04T00:00:00+08:00");
  const stamp = iso(-60 * 60 * 1000, now);
  const origin = "http://127.0.0.1:9";
  const body = html(stamp, stamp);
  const routes = {};
  for (const url of targets(origin).pages.concat(targets(origin).boards, [targets(origin).home])) {
    routes[url] = { body };
  }
  routes[`${origin}/healthz`] = { body: "ok\n" };
  routes[`${origin}/readyz`] = { body: "ok\n" };
  const fetchImpl = mockFetch(routes);
  const result = await runChecks(targets(origin), { fetchImpl, nowMs: now, timeoutMs: 1000 });
  assert.deepEqual(result.errors, []);
  assert.equal(fetchImpl.seen.length > 0, true);
  for (const item of fetchImpl.seen) {
    assert.equal(item.ua, MONITOR_USER_AGENT);
    assert.equal(item.url.includes("seqandchem.com"), false);
  }
  assert.equal(fetchImpl.seen.find((item) => item.url.endsWith("/healthz")).accept, "text/plain");
  assert.equal(fetchImpl.seen.find((item) => item.url.endsWith("/rank/arena")).accept, "text/html");
});

test("stale sync, bad health, and a future timestamp fail", async () => {
  const now = Date.parse("2026-12-04T00:00:00+08:00");
  const fresh = iso(-60 * 60 * 1000, now);
  const old = iso(-(36 * 60 * 60 * 1000 + 1000), now);
  const origin = "http://127.0.0.1:9";
  const chosen = targets(origin);
  const routes = {};
  for (const url of chosen.pages) routes[url] = { body: html(fresh, fresh) };
  routes[chosen.home] = { body: html(old, fresh) };
  routes[chosen.boards[0]] = { body: html(fresh, old) };
  routes[chosen.boards[1]] = { body: html(fresh, fresh) };
  routes[`${origin}/healthz`] = { status: 200, body: "ok\n" };
  routes[`${origin}/readyz`] = { status: 200, body: "stale\n" };
  const result = await runChecks(chosen, { fetchImpl: mockFetch(routes), nowMs: now, timeoutMs: 1000 });
  assert.equal(result.errors.some((item) => item.includes("homepage last-sync stale")), true);
  assert.equal(result.errors.some((item) => item.includes("board /rank/arena record time stale")), true);
  assert.equal(result.errors.some((item) => item.includes("health /readyz body is not ok")), true);

  const exactly = freshnessError(
    "homepage last-sync",
    html(new Date(now - STALE_AFTER_MS).toISOString(), fresh),
    "最近同步：",
    now,
    STALE_AFTER_MS,
  );
  assert.equal(exactly, null);
  const over = freshnessError(
    "homepage last-sync",
    html(new Date(now - STALE_AFTER_MS - 1000).toISOString(), fresh),
    "最近同步：",
    now,
    STALE_AFTER_MS,
  );
  assert.match(over, /stale/);
  const future = freshnessError(
    "homepage last-sync",
    html(new Date(now + FUTURE_SLACK_MS + 1000).toISOString(), fresh),
    "最近同步：",
    now,
    STALE_AFTER_MS,
  );
  assert.match(future, /in the future/);
  const missing = freshnessError("homepage last-sync", "最近同步：尚未同步", "最近同步：", now, STALE_AFTER_MS);
  assert.match(missing, /timestamp missing/);
  const wrapped = `<p class='muted'>最近同步：<time datetime="2026-12-03T12:00:00+08:00">2026-12-03 12:00（上海）</time></p>`;
  assert.equal(freshnessError("homepage last-sync", wrapped, "最近同步：", now, STALE_AFTER_MS), null);
  const wrappedOld = `<p class="muted">记录时间：<time datetime="2026-12-01T00:00:00+08:00">2026-12-01 00:00（上海）</time> · 1 行</p>`;
  assert.match(freshnessError("board record time", wrappedOld, "记录时间：", now, STALE_AFTER_MS), /stale/);
});

test("HTTP 403 is a failed page check", async () => {
  const origin = "http://127.0.0.1:9";
  const chosen = targets(origin);
  const routes = {};
  for (const url of chosen.pages.concat(chosen.boards, chosen.health, [chosen.home])) {
    routes[url] = { status: 403, body: "blocked" };
  }
  const result = await runChecks(chosen, {
    fetchImpl: mockFetch(routes),
    nowMs: Date.parse("2026-12-04T00:00:00+08:00"),
    timeoutMs: 1000,
  });
  assert.equal(result.errors.some((item) => item === "page / HTTP 403"), true);
  assert.equal(result.errors.some((item) => item === "health /healthz HTTP 403"), true);
});
