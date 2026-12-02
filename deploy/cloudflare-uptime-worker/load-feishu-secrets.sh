#!/bin/bash
# Pull the three Feishu app credentials from the llm-rank host into 0600 files
# under this directory. The values are never printed.
# A human operator runs this. It is not part of CI and it does not touch
# seqandchem.com.
set -euo pipefail
umask 077
work="$(cd "$(dirname "$0")" && pwd)"

: "${LLM_RANK_HOST:?Set LLM_RANK_HOST to the llm-rank production host}"
: "${LLM_RANK_SSH_KEY:?Set LLM_RANK_SSH_KEY to the SSH private key path}"

ssh -i "$LLM_RANK_SSH_KEY" -o BatchMode=yes "root@$LLM_RANK_HOST" \
  'cat /opt/llm-rank-monitor/feishu.env' > "$work/feishu.env"

python3 - "$work/feishu.env" "$work" <<'PY'
import pathlib, sys
src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
env = {}
for line in src.read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    key, value = line.split("=", 1)
    env[key.strip()] = value.strip().strip('"').strip("'")
for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_OPEN_ID"):
    if not env.get(key):
        raise SystemExit(f"missing {key} in feishu.env")
    (out / f"secret-{key}").write_text(env[key])
print("loaded Feishu secrets from the llm-rank host")
PY
rm -f "$work/feishu.env"
