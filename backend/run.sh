#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r requirements.txt
# 默认载入 T6「死亡确认 × 终测交割」标准场景；如只需原始 20 模块种子，可设 ANCIENT_TREE_SCENARIO=off
export ANCIENT_TREE_SCENARIO="${ANCIENT_TREE_SCENARIO:-t6}"
exec .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
