#!/usr/bin/env bash
# 安答 Termux 精简版：单端口启动前端页面与 API
set -e
cd "$(dirname "$0")"

if [ ! -f .env ]; then
  cp .env.example .env
fi

# 防止 Android 休眠把服务冻住（非 Termux 环境自动跳过）
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock
  trap 'termux-wake-unlock' EXIT
fi

PORT_VALUE=$(grep -E '^PORT=' .env | tail -n 1 | cut -d= -f2)
PORT_VALUE=${PORT_VALUE:-8000}

echo "安答已启动：http://127.0.0.1:${PORT_VALUE}"
echo "同一 Wi-Fi 下其他设备：http://手机IP:${PORT_VALUE}"
echo "按 Ctrl+C 停止服务"
python -m Backend.app
