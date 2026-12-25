# llm-rank

面向中文读者的大模型公开榜单汇总站。站点按来源分页展示模型总榜、开源模型榜、视频生成榜、编程与 Agent 榜和生图与修图榜，只汇总已公开的排名与分数，不编造数据。

- 在线站点：https://rank.seqandchem.com/
- 源码仓库：https://github.com/MR820/llm-rank

## 项目说明

本仓库是该站点的全部应用代码。它会定期汇总 Arena、Artificial Analysis、LiveBench、Epoch、Hugging Face、司南（OpenCompass）、Terminal-Bench 等公开排行榜，将模型总榜与开源榜分开呈现，并在视频生成、编程与 Agent、生图与修图栏目列出对应的公开名次。每一页都标明跟踪的网站。站点还提供模型详情页、历史快照、RSS / Sitemap，以及根据磁盘上已有排名写成的每周专栏。已经离开全部当前榜、但快照里出现过的模型地址会说明最后一次快照记录，并链到模型目录；从未出现过的地址仍是 404。

## 运行环境

- Python 3
- 仅使用标准库，不需要安装任何第三方包

榜单数据默认位于 `/var/lib/llm-rank/`（例如 `boards.json`、`history/`、`posts/`）。在本地运行前，请先创建该目录（或把源码中的数据路径改成你自己的目录）。同步脚本也可用环境变量 `LLM_RANK_DATA` 指定 `boards.json` 的路径。

HTTP 服务在不设环境变量时仍监听 `0.0.0.0:80`。证书文件存在时会同时在 443 开启 TLS；没有证书就只提供 HTTP。监听用环境变量，不必改 `server.py`：

| 变量 | 默认 | 作用 |
| --- | --- | --- |
| `LLM_RANK_BIND` | 见下 | 监听地址。设了就优先于 `LLM_RANK_HOST` |
| `LLM_RANK_PORT` | `80`，回环兼容时为 `8080` | HTTP 端口 |
| `LLM_RANK_ENABLE_TLS` | 开启；回环兼容时关闭 | 设为 `0` 则不加载证书 |
| `LLM_RANK_CERT` / `LLM_RANK_KEY` | Let's Encrypt 上该站点现有路径 | 可选，用来换证书文件 |

`LLM_RANK_HOST` 在监控脚本里是 SSH 主机名。生产单元目前把它设成 `127.0.0.1`。这个值如果是 IP，就当作监听地址，避免部署后改去听 `0.0.0.0`；如果是主机名则忽略。仅有 `LLM_RANK_HOST=127.0.0.1`、没有端口和 TLS 变量时，进程继续听 `127.0.0.1:8080` 且不开 TLS。主机名不会被当成监听地址。

显式写给 nginx 的例子：

```bash
LLM_RANK_BIND=127.0.0.1 LLM_RANK_PORT=8080 LLM_RANK_ENABLE_TLS=0 python3 server.py
```

## 主要入口

| 文件 | 作用 |
| --- | --- |
| `server.py` | 网站服务：榜单页、模型页、专栏、RSS、Sitemap、健康检查等 |
| `sync.py` | 从公开来源拉取排行榜并写入 `boards.json` |
| `blog.py` | 根据已有排名数据生成本周专栏 |
| `common.py` | 共享的排名列处理、快照哈希和进程锁 |

```bash
# 拉取或更新榜单
python3 sync.py

# 只做快照、不重新拉榜
python3 sync.py --snapshot-only

# 根据磁盘上已有的排名写专栏
python3 blog.py

# 启动网站（未设变量时 0.0.0.0:80；证书存在时另听 443）
python3 server.py
```

没有排行数据时，网站仍可启动，但榜单页会显示数据尚未就绪。请先运行 `sync.py` 再查看页面。

## 外部可用性

公开站点的监控在 `deploy/`，不参与页面渲染。主探测是 Cloudflare Worker `llm-rank-uptime` 和本机 `deploy/uptime-check.sh`，都是每 5 分钟一次。GitHub Actions（`.github/workflows/uptime.yml`）大约每天跑 12 次，是尽力而为的辅助探针。检查包含公开页面、`/healthz`、`/readyz`，以及首页最近同步和榜单记录时间是否仍在 36 小时以内。操作步骤、飞书 Secret 和部署方式见 `deploy/README.md`。
