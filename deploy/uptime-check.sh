#!/bin/bash
# llm-rank uptime check -> Feishu alert on state change / hourly reminder.
# Primary on-host probe. Pass the public origin explicitly.
# Usage: uptime-check.sh <base-url>   |   uptime-check.sh --test
#
# Local service: LLM_RANK_UNIT (default llm-rank) must be active.
# Set LLM_RANK_WEB_UNIT as well when a separate web-server unit should be checked.
# The unit name is not in git; confirm it on the host before enabling cron.
set -uo pipefail

ENV_FILE=/opt/llm-rank-monitor/feishu.env
STATE=/var/lib/llm-rank-uptime.state
ALERT_EVERY=3600   # repeat while still down: once per hour
APP_UNIT="${LLM_RANK_UNIT:-llm-rank}"
PROBE="$(cd "$(dirname "$0")" && pwd)/external_uptime.py"

usage() {
    echo "usage: uptime-check.sh <base-url> | uptime-check.sh --test" >&2
    exit 2
}

log() { echo "$(date '+%F %T') $*"; }

load_env() {
    if [ ! -f "$ENV_FILE" ]; then
        echo "missing $ENV_FILE" >&2
        exit 1
    fi
    set -a
    # shellcheck disable=SC1090
    source "$ENV_FILE"
    set +a
    : "${FEISHU_APP_ID:?}"
    : "${FEISHU_APP_SECRET:?}"
    : "${FEISHU_OPEN_ID:?}"
}

feishu_token() {
    curl -sS -m 15 -X POST "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal" \
        -H "Content-Type: application/json" \
        -d "{\"app_id\":\"${FEISHU_APP_ID}\",\"app_secret\":\"${FEISHU_APP_SECRET}\"}" \
        | python3 -c 'import sys,json; print(json.load(sys.stdin).get("tenant_access_token",""))'
}

send_feishu() {  # $1 = text
    if [ "${DRY_RUN:-}" = "1" ]; then
        log "DRY_RUN would send: $1"
        return 0
    fi
    local token body
    token=$(feishu_token)
    [ -z "$token" ] && { log "FEISHU token failed"; return 1; }
    body=$(mktemp)
    python3 - "$body" "$FEISHU_OPEN_ID" "$1" <<'PY'
import json, sys
with open(sys.argv[1], "w", encoding="utf-8") as fh:
    json.dump({"receive_id": sys.argv[2], "msg_type": "text",
               "content": json.dumps({"text": sys.argv[3]}, ensure_ascii=False)}, fh, ensure_ascii=False)
PY
    curl -sS -m 20 -X POST "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id" \
        -H "Authorization: Bearer $token" -H "Content-Type: application/json" \
        --data-binary "@$body" \
        | python3 -c 'import sys,json; d=json.load(sys.stdin); print("feishu:", d.get("msg"), d.get("code"))'
    rm -f "$body"
}

if [ "${1:-}" = "--test" ]; then
    load_env
    send_feishu "✅ llm-rank 告警链路测试

这是一条测试消息，说明这台机器可以主动推送到你的飞书。
监控项：公开页面、/healthz、/readyz，以及首页最近同步和榜单记录时间（超过 36 小时算失败）。每 5 分钟检查一次。"
    exit $?
fi

if [ $# -ne 1 ]; then
    usage
fi

BASE="${1%/}"
case "$BASE" in
    http://*|https://*) ;;
    *) echo "base URL must start with http:// or https://" >&2; exit 2 ;;
esac

if [ ! -f "$PROBE" ]; then
    echo "missing $PROBE" >&2
    exit 1
fi

load_env

exec 9>/var/lock/llm-rank-uptime.lock
flock -n 9 || exit 0

mkdir -p "$(dirname "$STATE")"

prev_ts=0
prev_status=ok
if [ -f "$STATE" ]; then
    read -r prev_ts prev_status < "$STATE" || true
fi

units=("$APP_UNIT")
if [ -n "${LLM_RANK_WEB_UNIT:-}" ]; then
    units+=("$LLM_RANK_WEB_UNIT")
fi
svc_note=""
svc_ok=1
for unit in "${units[@]}"; do
    state=$(systemctl is-active "$unit" 2>/dev/null || echo inactive)
    svc_note="${svc_note}${unit}=${state} "
    if [ "$state" != "active" ]; then
        svc_ok=0
    fi
done

probe_out=$(mktemp)
trap 'rm -f "$probe_out"' EXIT
probe_ok=0
for attempt in 1 2; do
    if env -u FEISHU_APP_ID -u FEISHU_APP_SECRET -u FEISHU_OPEN_ID \
        -u FEISHU_WEBHOOK -u FEISHU_WEBHOOK_SECRET \
        python3 "$PROBE" check \
            --page "$BASE/" \
            --page "$BASE/rank" \
            --page "$BASE/open" \
            --page "$BASE/blog" \
            --page "$BASE/models" \
            --health "$BASE/healthz" \
            --health "$BASE/readyz" \
            --home "$BASE/" \
            --board "$BASE/rank/arena" \
            --board "$BASE/open/arena" \
            --max-age-hours 36 \
            --timeout 20 \
            >"$probe_out" 2>&1; then
        probe_ok=1
        break
    fi
    if [ "$attempt" = "1" ]; then
        sleep 2
    fi
done

detail=$(python3 - "$probe_out" <<'PY'
import pathlib, sys
text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
lines = [line for line in text.splitlines() if line.strip()]
print("\n".join(lines[:30])[:1500])
PY
)
now=$(date +%s)

if [ "$probe_ok" = "1" ] && [ "$svc_ok" = "1" ]; then
    if [ "$prev_status" = "fail" ]; then
        send_feishu "✅ llm-rank 已恢复

站点: $BASE
服务: ${svc_note}
时间: $(date '+%F %T %Z')" || log "FEISHU send failed"
        echo "$now ok" > "$STATE"
        log "RECOVERED units=${svc_note}"
    else
        [ "$prev_status" != "ok" ] && echo "$now ok" > "$STATE"
        log "OK units=${svc_note}"
    fi
    exit 0
fi

log "FAIL probe=$probe_ok units=${svc_note}"
if [ "$prev_status" != "fail" ] || [ $((now - prev_ts)) -ge "$ALERT_EVERY" ]; then
    send_feishu "🚨 llm-rank 告警

站点: $BASE
服务: ${svc_note}
时间: $(date '+%F %T %Z')
检查:
${detail}
将每 5 分钟重试，1 小时提醒一次。" || log "FEISHU send failed"
    echo "$now fail" > "$STATE"
fi
exit 1
