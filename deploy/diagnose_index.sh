#!/bin/bash
# macOS 版索引诊断入口（等价于 deploy/diagnose.bat）。
# 用法：./deploy/diagnose_index.sh "/Users/you/素材目录"
set -u
cd "$(dirname "$0")/.." || exit 1
PY=".runtime/embedding/bin/python"
if [ ! -x "$PY" ]; then
  echo "找不到 .runtime/embedding/bin/python；请先按 docs/DEPLOY-macos.md 安装环境" >&2
  exit 1
fi
exec "$PY" deploy/diagnose_index.py "${1:-}"
