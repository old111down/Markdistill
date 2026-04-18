#!/usr/bin/env bash
# 一键启动脚本：自动创建虚拟环境、安装依赖并运行 GUI
set -e

cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-python3}"
VENV_DIR=".venv"

if [ ! -d "$VENV_DIR" ]; then
  echo "[setup] 创建虚拟环境 $VENV_DIR ..."
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

source "$VENV_DIR/bin/activate"

echo "[setup] 升级 pip ..."
python -m pip install --upgrade pip >/dev/null

# 通过标记文件判断是否需要重新安装依赖
REQ_HASH_FILE="$VENV_DIR/.requirements.sha1"
CURRENT_HASH="$(shasum requirements.txt | awk '{print $1}')"
PREVIOUS_HASH=""
if [ -f "$REQ_HASH_FILE" ]; then
  PREVIOUS_HASH="$(cat "$REQ_HASH_FILE")"
fi

if [ "$CURRENT_HASH" != "$PREVIOUS_HASH" ]; then
  echo "[setup] 安装/更新依赖 ..."
  pip install -r requirements.txt
  echo "$CURRENT_HASH" > "$REQ_HASH_FILE"
fi

echo "[run] 启动 Document → Markdown ..."
exec python -m src.main "$@"
