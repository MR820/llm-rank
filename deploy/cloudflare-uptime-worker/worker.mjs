// Primary external uptime check. Cron only: there is no fetch handler, so the
// Worker does not answer HTTP. Production URLs live here because this file is
// the deployed probe, matching the SeqChem worker. Tests call runChecks() with
// their own URLs and do not invoke scheduled().

export const MONITOR_USER_AGENT = "llm-rank-Uptime/1.0 (Cloudflare Worker primary uptime probe)";
export const STALE_AFTER_MS = 36 * 60 * 60 * 1000;
export const FUTURE_SLACK_MS = 60 * 60 * 1000;
const ALERT_INTERVAL_MS = 6 * 60 * 60 * 1000;
const STATUS_KEY = "status";
const HOME_MARKER = "最近同步：";
const BOARD_MARKER = "记录时间：";
const STAMP_SRC = "(\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:Z|[+-]\\d{2}:\\d{2}))";

export const PRODUCTION_TARGETS = {
  pages: [
    "https://rank.seqandchem.com/",
    "https://rank.seqandchem.com/rank",
    "https://rank.seqandchem.com/open",
    "https://rank.seqandchem.com/blog",
    "https://rank.seqandchem.com/models",
  ],
  health: [
    "https://rank.seqandchem.com/healthz",
    "https://rank.seqandchem.com/readyz",
  ],
  home: "https://rank.seqandchem.com/",
  boards: [
    "https://rank.seqandchem.com/rank/arena",
    "https://rank.seqandchem.com/open/arena",
  ],
};

function pathOf(url) {
  try {
    const path = new URL(url).pathname || "/";
    return path.replace(/\/+$/, "") || "/";
  } catch (_) {
    return url;
  }
}

function timeoutMessage(error) {
  return error && error.name === "AbortError" ? "timeout" : String(error && error.message ? error.message : error);
}

async function fetchText(fetchImpl, url, accept, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetchImpl(url, {
      method: "GET",
      headers: {
        "User-Agent": MONITOR_USER_AGENT,
        Accept: accept,
      },
      signal: controller.signal,
      cf: { cacheTtl: 0 },
    });
    const text = await res.text();
    return { status: res.status, text };
  } finally {
    clearTimeout(timer);
  }
}

export function extractStamp(html, marker) {
  const text = String(html);
  const pos = text.indexOf(marker);
  if (pos < 0) return null;
  const slice = text.slice(pos + marker.length, pos + marker.length + 500);
  const tagged = slice.match(new RegExp("datetime=[\"']" + STAMP_SRC));
  if (tagged) return tagged[1];
  const legacy = slice.match(new RegExp("^\\s*" + STAMP_SRC));
  if (legacy) return legacy[1];
  return null;
}

export function freshnessError(label, html, marker, nowMs, maxAgeMs) {
  const found = extractStamp(html, marker);
  if (!found) return `${label} timestamp missing`;
  const stamp = Date.parse(found);
  if (Number.isNaN(stamp)) return `${label} timestamp unparsable`;
  if (stamp > nowMs + FUTURE_SLACK_MS) return `${label} timestamp in the future`;
  if (stamp < nowMs - maxAgeMs) {
    const hours = Math.round(maxAgeMs / 3600000);
    return `${label} stale: ${found} is older than ${hours}h`;
  }
  return null;
}

function healthError(name, status, text) {
  if (status !== 200) return `${name} HTTP ${status}`;
  if (String(text).trim() !== "ok") return `${name} body is not ok`;
  return null;
}

async function settle(name, job) {
  try {
    return await job();
  } catch (error) {
    return { checks: [], errors: [`${name}: ${timeoutMessage(error)}`] };
  }
}

export async function runChecks(targets, options = {}) {
  const fetchImpl = options.fetchImpl || fetch;
  const nowMs = options.nowMs ?? Date.now();
  const maxAgeMs = options.maxAgeMs ?? STALE_AFTER_MS;
  const timeoutMs = options.timeoutMs ?? 15000;
  const jobs = [];

  for (const url of targets.pages || []) {
    const name = `page ${pathOf(url)}`;
    jobs.push(settle(name, async () => {
      const { status } = await fetchText(fetchImpl, url, "text/html", timeoutMs);
      return {
        checks: [`${name} ${status}`],
        errors: status === 200 ? [] : [`${name} HTTP ${status}`],
      };
    }));
  }

  for (const url of targets.health || []) {
    const name = `health ${pathOf(url)}`;
    jobs.push(settle(name, async () => {
      const { status, text } = await fetchText(fetchImpl, url, "text/plain", timeoutMs);
      const error = healthError(name, status, text);
      return { checks: [`${name} ${status}`], errors: error ? [error] : [] };
    }));
  }

  if (targets.home) {
    const name = "homepage last-sync";
    jobs.push(settle(name, async () => {
      const { status, text } = await fetchText(fetchImpl, targets.home, "text/html", timeoutMs);
      if (status !== 200) return { checks: [`${name} ${status}`], errors: [`${name} HTTP ${status}`] };
      const error = freshnessError(name, text, HOME_MARKER, nowMs, maxAgeMs);
      return { checks: [`${name} ${status}`], errors: error ? [error] : [] };
    }));
  }

  for (const url of targets.boards || []) {
    const name = `board ${pathOf(url)} record time`;
    jobs.push(settle(name, async () => {
      const { status, text } = await fetchText(fetchImpl, url, "text/html", timeoutMs);
      if (status !== 200) return { checks: [`${name} ${status}`], errors: [`${name} HTTP ${status}`] };
      const error = freshnessError(name, text, BOARD_MARKER, nowMs, maxAgeMs);
      return { checks: [`${name} ${status}`], errors: error ? [error] : [] };
    }));
  }

  const settled = await Promise.all(jobs);
  return {
    errors: settled.flatMap((item) => item.errors),
    checks: settled.flatMap((item) => item.checks),
  };
}

async function fetchJson(url, options, timeoutMs) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { ...options, signal: controller.signal });
    const text = await res.text();
    let data = null;
    try {
      data = JSON.parse(text);
    } catch (_) {
      data = null;
    }
    return { res, data };
  } finally {
    clearTimeout(timer);
  }
}

async function sendFeishu(env, text) {
  const tokenResult = await fetchJson(
    "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ app_id: env.FEISHU_APP_ID, app_secret: env.FEISHU_APP_SECRET }),
    },
    10000,
  );
  const tokenJson = tokenResult.data;
  if (!tokenJson || !tokenJson.tenant_access_token) {
    throw new Error("feishu tenant_access_token failed");
  }

  const result = await fetchJson(
    "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id",
    {
      method: "POST",
      headers: {
        "content-type": "application/json",
        authorization: `Bearer ${tokenJson.tenant_access_token}`,
      },
      body: JSON.stringify({
        receive_id: env.FEISHU_OPEN_ID,
        msg_type: "text",
        content: JSON.stringify({ text }),
      }),
    },
    10000,
  );
  const json = result.data;
  if (!json || json.code !== 0) {
    throw new Error(`feishu send failed code=${json ? json.code : "invalid response"}`);
  }
}

function nowIso() {
  return new Date().toISOString();
}

async function readStatus(env) {
  const raw = await env.UPTIME_KV.get(STATUS_KEY);
  if (!raw) return { state: null, last_alert: 0, last_check: null, last_result: null };
  try {
    return { state: null, last_alert: 0, last_check: null, last_result: null, ...JSON.parse(raw) };
  } catch (_) {
    return { state: null, last_alert: 0, last_check: null, last_result: null };
  }
}

export default {
  async scheduled(_event, env, _ctx) {
    const { errors, checks } = await runChecks(PRODUCTION_TARGETS);
    const down = errors.length > 0;
    const status = await readStatus(env);
    const previous = status.state;
    let notified = false;
    let notifyError = null;
    let stateAfter = down ? "down" : "up";

    try {
      if (down) {
        const lastAlert = Number(status.last_alert || 0);
        if (previous !== "down" || Date.now() - lastAlert > ALERT_INTERVAL_MS) {
          await sendFeishu(
            env,
            [
              "llm-rank external uptime check FAILED",
              `time: ${nowIso()}`,
              ...errors.map((item) => `- ${item}`),
              `checks: ${checks.join(", ")}`,
              "site: https://rank.seqandchem.com",
            ].join("\n"),
          );
          status.last_alert = Date.now();
          notified = true;
        }
      } else if (previous === "down") {
        await sendFeishu(
          env,
          [
            "llm-rank external uptime RECOVERED",
            `time: ${nowIso()}`,
            `checks: ${checks.join(", ")}`,
            "site: https://rank.seqandchem.com",
          ].join("\n"),
        );
        notified = true;
      }
    } catch (error) {
      notifyError = timeoutMessage(error);
      if (!down) stateAfter = "down";
    }

    status.state = stateAfter;
    status.last_check = nowIso();
    status.last_result = { ok: !down, errors, checks, notified, notifyError };
    console.log(JSON.stringify({
      event: "uptime_check",
      state: stateAfter,
      ok: !down,
      errors,
      checks,
      notified,
      notifyError,
    }));
    await env.UPTIME_KV.put(STATUS_KEY, JSON.stringify(status));
  },
};
