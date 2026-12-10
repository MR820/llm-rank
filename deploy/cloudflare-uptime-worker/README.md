# llm-rank 外部可用性 Worker

这是主探测之一。Cron Worker 每 5 分钟从生产主机以外检查公开站点，并在状态变化时发飞书消息。另一条主探测是本机 `../uptime-check.sh`（cron `*/5`）。GitHub Actions（`.github/workflows/uptime.yml`）只是尽力而为的辅助探针，不能当作分钟级可用性承诺。Actions 失败时，若仓库里没有自定义机器人 Webhook，就用同一套飞书应用凭证给 `FEISHU_OPEN_ID` 发消息。

每次运行检查：

- `GET /`、`/rank`、`/open`、`/blog`、`/models`（HTTP 200）
- `GET /healthz`、`/readyz`（HTTP 200，正文为 `ok`）
- 首页「最近同步」和 `/rank/arena`、`/open/arena` 的「记录时间」距离检查时刻不超过 36 小时。可读时间是上海时间；探针读 `<time datetime>`，也认旧的 ISO 原文

它把 `state`、`last_check`、`last_result`、`last_alert` 写到 KV 命名空间 `llm_rank_uptime` 的 `status` 键。从正常到故障、从故障到恢复都会发消息；故障持续时每 6 小时再提醒一次。

请求使用 `llm-rank-Uptime/1.0 (Cloudflare Worker primary uptime probe)`，并关闭边缘缓存（`cacheTtl: 0`），避免把一份过期的成功页面当成新的同步。

部署后的预期形态：

- Worker：`llm-rank-uptime`
- KV：`llm_rank_uptime`（由 `deploy.sh` 创建或复用）
- 计划：`*/5 * * * *`
- 兼容日期：`2026-12-02`
- 已打开 Workers Logs 和 Traces
- Worker 没有 `fetch` 处理函数，不回答 HTTP，也没有公开的 `/check`
- `workers.dev` 子域只为了满足 Cloudflare 对 cron 的要求

## 令牌权限

部署令牌限定在你的 Cloudflare 账号，并包含：

- Workers Scripts: Read + Write
- Workers KV Storage: Read + Write

Workers Scripts Write 覆盖脚本上传、secret 上传和 cron。脚本不会创建 zone 路由或 DNS 记录。

## 用人自己创建的令牌部署

1. 在 Cloudflare 控制台创建具备上述权限的 API 令牌。
2. 把它放进 `~/.cloudflare-api.env` 的 `CLOUDFLARE_WORKERS_TOKEN=...`（模式 600）。
3. 设置部署变量。仓库里没有凭证：

   ```bash
   export CLOUDFLARE_ACCOUNT_ID=...
   export LLM_RANK_HOST=...
   export LLM_RANK_SSH_KEY=...
   ```

4. 在本目录执行：

   ```bash
   ./load-feishu-secrets.sh
   ./deploy.sh
   ```

5. 等第一次 5 分钟 cron 跑完，再从 Cloudflare 控制台或 API 读 KV 的 `status`（`last_check`、`state`、`last_result`）。

`load-feishu-secrets.sh` 从 llm-rank 主机的 `/opt/llm-rank-monitor/feishu.env` 取出 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_OPEN_ID`，写成模式 600 的 `secret-*` 文件，不把值打出来。主机须已按 `../README.md` 放好这份文件。

## 临时令牌

如果账号里只有不能访问 Workers 的「Create Additional Tokens」用户令牌，可以另建一个具备上述权限的临时账号令牌，部署完立刻删掉。这一步需要明确的人工确认。用完后执行 `./cleanup-token.sh`，它会删掉临时令牌和本地凭证文件，已部署的 Worker 保留。

## 入口

没有 HTTP 入口。Worker 只实现 `scheduled`。要确认某次运行，看 KV 的 `status`，或看 Workers Logs 里的 `uptime_check` JSON。

不要为这个 Worker 修改 `seqandchem.com` 的 DNS、证书或 HSTS，不要打开整个 zone 的 Authenticated Origin Pulls，也不要关闭 Bot Fight 或 Browser Integrity Check。
