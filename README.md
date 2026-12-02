# llm-rank

面向中文读者的大模型公开榜单汇总站。站点按来源分页展示模型总榜和开源模型榜，只汇总已公开的排名与分数，不编造数据。

- 在线站点：https://rank.seqandchem.com/
- 源码仓库：https://github.com/MR820/llm-rank

## 项目说明

本仓库是该站点的全部应用代码。它会定期汇总 Arena、Artificial Analysis、LiveBench、Epoch、Hugging Face、司南（OpenCompass）等公开排行榜，将模型总榜与开源榜分开呈现，每一页都标明跟踪的网站。站点还提供模型详情页、历史快照、RSS / Sitemap，以及根据磁盘上已有排名写成的每周专栏。

## 运行环境

- Python 3
- 仅使用标准库，不需要安装任何第三方包

榜单数据默认位于 `/var/lib/llm-rank/`（例如 `boards.json`、`history/`、`posts/`）。在本地运行前，请先创建该目录（或把源码中的数据路径改成你自己的目录）。同步脚本也可用环境变量 `LLM_RANK_DATA` 指定 `boards.json` 的路径。

HTTP 服务默认监听 `0.0.0.0:80`。若本机 80 端口需要特权，请用有相应权限的账户运行，或先把 `server.py` 里的端口改成未被占用的本地端口。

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

# 启动网站（默认 80 端口）
python3 server.py
```

没有排行数据时，网站仍可启动，但榜单页会显示数据尚未就绪。请先运行 `sync.py` 再查看页面。

## 外部可用性

公开站点的监控在 `deploy/`，不参与页面渲染。主探测是 Cloudflare Worker `llm-rank-uptime` 和本机 `deploy/uptime-check.sh`，都是每 5 分钟一次。GitHub Actions（`.github/workflows/uptime.yml`）大约每天跑 12 次，是尽力而为的辅助探针。检查包含公开页面、`/healthz`、`/readyz`，以及首页最近同步和榜单记录时间是否仍在 36 小时以内。操作步骤、飞书 Secret 和部署方式见 `deploy/README.md`。
