#!/bin/bash
# macOS 启动入口：在 Finder 里双击即可（等价于 Windows 的 launch.vbs）。
# 关闭这个终端窗口即停止服务；Ctrl+C 也可以退出。
set -u
cd "$(dirname "$0")" || exit 1

PORT="$(/usr/bin/python3 -c 'import json;print(json.load(open("workbench.config.json")).get("port",8765))' 2>/dev/null || echo 8765)"
URL="http://127.0.0.1:${PORT}/"

PY=".runtime/embedding/bin/python"
if [ ! -x "$PY" ]; then
  echo "没找到 .runtime/embedding/bin/python，改用系统 python3"
  PY="$(command -v python3)"
fi

echo "工作台启动中… 就绪后会自动打开 ${URL}"
echo "（保持这个窗口开着；关闭窗口 = 停止服务）"
# 等端口起来再打开浏览器，避免打开一个空白错误页。
( for _ in $(seq 1 60); do
    if /usr/bin/curl -fsS -o /dev/null "${URL}" 2>/dev/null; then /usr/bin/open "${URL}"; break; fi
    sleep 1
  done ) &

exec "$PY" boot_workbench.py --config workbench.config.json
