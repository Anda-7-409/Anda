#!/usr/bin/env bash
# 安答 Termux 精简版：安装 Python 与运行依赖
set -e
cd "$(dirname "$0")"

pkg update -y
pkg install -y python
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

if [ ! -f .env ]; then
  cp .env.example .env
  echo "已生成 .env，请按需填写 API Key 后再启动。"
fi

echo "安装完成。运行：bash start.sh"
