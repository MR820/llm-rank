# 外部可用性监控

公开站点的监控沿用 SeqChem 的三层，不改站点页面，也不给运行中的网站加依赖。探针只读公开页面。

| 层 | 位置 | 节奏 | 告警 |
| --- | --- | --- | --- |
| 主探测 | Cloudflare Worker `llm-rank-uptime`（`cloudflare-uptime-worker/`） | cron `*/5 * * * *` | 飞书应用机器人，状态变化时发送，故障持续则 6 小时提醒一次 |
| 主探测 | 本机 `uptime-check.sh` | cron `*/5 * * * *` | 同一套飞书应用凭证，状态变化时发送，故障持续则 1 小时提醒一次 |
| 辅助探测 | `.github/workflows/uptime.yml` | 大约每天 12 次，刻意避开第 0 分钟 | 有 Webhook 时用自定义机器人；否则用飞书应用凭证；都没有则只留下 Actions 失败记录 |

GitHub 会延迟或丢掉计划事件，尤其在整点，并且不会补跑错过的那一次。工作流因此不请求 15 分钟或 5 分钟的节奏，只在 `17 */3 * * *` 和 `47 1,7,13,19 * * *` 这两个表达式上等待大约每天 12 次。这是尽力而为的辅助探针，不能当作分钟级可用性承诺。主探测仍是 Worker 和本机 cron。

HTTP 403 算失败。不要为了让探针通过而关闭 Bot Fight Mode 或 Browser Integrity Check。探针使用专用 User-Agent，而不是 Python urllib 的默认标识。

## 每次检查什么

- 公开页面返回 HTTP 200：`/`、`/rank`、`/open`、`/blog`、`/models`
- `/healthz` 与 `/readyz` 返回 HTTP 200，且正文去掉空白后是 `ok`
- 首页「最近同步」时间，以及 `/rank/arena`、`/open/arena` 的「记录时间」，带时区且距离检查时刻不超过 36 小时。页面上写成 `2026-12-05 12:01（上海）` 这样的上海时间，时刻在 `<time datetime>` 里。探针认这个属性，也认旧的 ISO 原文
- 本机 cron 额外要求 systemd 单元处于 `active`

36 小时与站点 `/readyz` 使用同一条线：刚好 36 小时仍算新鲜，更老则失败。站点大约每天 12:00（Asia/Shanghai）同步一次。只看 HTTP 200 不够，页面可以在同步停住之后继续正常渲染。

时刻没有时区、正文是「尚未同步」，或时间落到未来一小时之后，都算失败。

## GitHub Actions 的飞书通知

失败通知只读仓库 Actions secrets，不把值写进仓库、README 或工作流日志。顺序是：

1. `FEISHU_WEBHOOK` 有值时，走飞书自定义机器人。`FEISHU_WEBHOOK_SECRET` 有值时附上签名：密钥是 `timestamp + 换行 + secret`，对空消息做 HMAC-SHA256，再做 Base64。只配置了地址、没配置签名密钥时，脚本会发送不带签名的消息；机器人若要求签名，飞书会拒绝，这一步随之失败。
2. Webhook 为空，且 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_OPEN_ID` 三个都有值时，走与本机 cron 相同的飞书应用接口：先换 `tenant_access_token`，再按 `open_id` 发文本消息。
3. 上面都没有，或三个应用凭证不齐，通知步骤说明未配置并成功退出。失败仍然留在 Actions 运行记录里。

三个应用 Secret 与 SeqChem 本机 cron、Cloudflare Worker 使用同一套飞书应用。值只放在 GitHub 的 Actions secrets 里。Webhook 两个 Secret 可以以后再加；加上之后会优先于应用凭证。

工作流使用 `contents: read`，不能用来部署。

## 本机 cron

由人在 llm-rank 的生产机器上操作。下面的命令是操作说明，不会由仓库里的自动化登录这台机器。

1. 确认站点单元名称。仓库里没有单元名。默认按 `llm-rank` 检查；名称不同就在 cron 里改 `LLM_RANK_UNIT`。前面还有独立的 Web 单元时，再设置 `LLM_RANK_WEB_UNIT`。单元不是 `active` 会告警。
2. 安装脚本（探针脚本必须和检查脚本放在同一目录）：

   ```bash
   install -d -m 755 /opt/llm-rank-monitor
   install -m 755 deploy/uptime-check.sh deploy/external_uptime.py /opt/llm-rank-monitor/
   ```

3. 写 `/opt/llm-rank-monitor/feishu.env`，模式 `600`，内容只放在这台机器上：

   ```
   FEISHU_APP_ID=...
   FEISHU_APP_SECRET=...
   FEISHU_OPEN_ID=...
   ```

4. 先发一条测试消息，再挂 cron。地址要写全，脚本没有默认生产地址：

   ```bash
   /opt/llm-rank-monitor/uptime-check.sh --test
   ```

   ```
   */5 * * * * /opt/llm-rank-monitor/uptime-check.sh https://rank.seqandchem.com
   ```

   单元名不同时：

   ```
   */5 * * * * LLM_RANK_UNIT=实际单元名 /opt/llm-rank-monitor/uptime-check.sh https://rank.seqandchem.com
   ```

状态文件是 `/var/lib/llm-rank-uptime.state`，锁是 `/var/lock/llm-rank-uptime.lock`。同一时刻已有检查在跑时，后一次直接退出。公开检查失败会隔 2 秒再试一次。`DRY_RUN=1` 时只打印将要发送的文本。

## Cloudflare Worker

由人在自己的机器上部署。部署脚本只上传账号级 Worker、KV 和 cron，不创建 DNS 记录，不改 zone 设置，也不动 `seqandchem.com`。

详细步骤、令牌权限和校验方式见 `cloudflare-uptime-worker/README.md`。

Worker 名称是 `llm-rank-uptime`，KV 标题是 `llm_rank_uptime`，计划是 `*/5 * * * *`。它只有 `scheduled` 处理函数，没有公开的 HTTP 入口。密钥是上面的三个飞书应用变量，通过 `deploy.sh` 写成 Worker secret，不进 git。

`load-feishu-secrets.sh` 会从 llm-rank 主机读取 `/opt/llm-rank-monitor/feishu.env`。使用前设置 `LLM_RANK_HOST` 和 `LLM_RANK_SSH_KEY`。这是 llm-rank 那台机器，不是 SeqChem 主站。

## 站点进程的监听

不设环境变量时，进程仍是 `0.0.0.0:80`，证书文件存在才开 TLS。生产 drop-in 现在是 `LLM_RANK_HOST=127.0.0.1`。这个值是 IP，所以会当作监听地址：端口和 TLS 都没另设时，继续听 `127.0.0.1:8080`，并且不开 TLS。因此只换成这份 `server.py`、不改 drop-in，也不会改去绑 `0.0.0.0:80` 或打开 TLS。

`LLM_RANK_HOST` 若是主机名（监控脚本用来 SSH 的那台机器），不当监听地址。`LLM_RANK_BIND` 优先于它。

以后可以把 drop-in 写成下面这样，并在同一份文件里同时改掉，不要只把 `LLM_RANK_HOST` 换成 `LLM_RANK_BIND` 就停下来（那样端口会回到 80，TLS 也会按证书是否存在打开）：

```
[Service]
Environment=LLM_RANK_BIND=127.0.0.1
Environment=LLM_RANK_PORT=8080
Environment=LLM_RANK_ENABLE_TLS=0
```

证书仍由本进程加载时，再加 `LLM_RANK_CERT` 和 `LLM_RANK_KEY`。路径只放在这台机器的 drop-in 里，不要提交进仓库。不设这两个变量时，仍用原来的 Let's Encrypt 文件。

部署站点时，把本仓库的探针一并换上：本机 cron 用的是 `/opt/llm-rank-monitor` 里的副本，Worker 要重新发布。新探针同时认旧的 ISO 原文和新的 `<time datetime>`，可以先更新探针再更新站点。这次改动本身不部署这些探针。

## 不要一起改的东西

- 不要关闭 Bot Fight Mode 或 Browser Integrity Check。403 就是失败。
- 不要修改 `seqandchem.com` 的 DNS、证书或 HSTS。
- 不要打开整个 zone 的 Authenticated Origin Pulls。
- 不要把 Webhook、签名密钥、飞书应用凭证或 Cloudflare 令牌提交到仓库。Worker 目录的 `.gitignore` 会忽略 `secret-*`、`temp-token` 和 `feishu.env`。
