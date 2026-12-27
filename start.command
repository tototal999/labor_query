#!/bin/bash
# Mac（M 系列晶片）啟動勞保小助手。第一次會下載工具和模型，之後直接開。全部放在這個資料夾裡
set -e
cd "$(dirname "$0")"
A="$PWD/.app"
export UV_CACHE_DIR="$A/cache" UV_PYTHON_INSTALL_DIR="$A/python" UV_PYTHON_PREFERENCE=only-managed UV_PYTHON_INSTALL_BIN=0
trap 'echo; echo "沒有完成。請把這個畫面拍下來回報。"' ERR
if [ "$(uname -m)" != arm64 ]; then echo "這個版本只支援 M 系列晶片的 Mac。"; exit 1; fi
if ! cmp -s requirements-app.txt "$A/installed.txt"; then
  echo "[1/2] 第一次使用，下載工具（約 0.5 GB）…"
  mkdir -p "$A"
  [ -x "$A/uv" ] || curl -fsSL https://github.com/astral-sh/uv/releases/download/0.11.3/uv-aarch64-apple-darwin.tar.gz | tar xz -C "$A" --strip-components 1
  [ -x "$A/venv/bin/python" ] || "$A/uv" venv --no-project --python 3.12 "$A/venv"
  "$A/uv" pip install --python "$A/venv/bin/python" -r requirements-app.txt
  cp requirements-app.txt "$A/installed.txt"
fi
echo "[2/2] 啟動…"
exec "$A/venv/bin/python" src/answers_app.py "$@"
