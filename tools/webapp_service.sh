#!/bin/bash
# 勞保小助手 Web UI 服務控制： start | stop | status | restart
# 預設 port 8781（8765 已被其他 app 佔用）
set -u
cd ~/labor-memo-exp
PORT=${PORT:-8781}
MODEL=${MODEL-Qwen/Qwen3.5-2B}   # 預設用本機 2B；設成空白（MODEL=）時改用全文搜尋
MEMORY=${MEMORY:-}  # 記憶模型的 checkpoint 目錄
LOG=/tmp/webapp.log
case "${1:-status}" in
  start)
    if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then echo "已在執行 (port $PORT)"; exit 0; fi
    nohup .venv312/bin/python src/webapp.py --host 0.0.0.0 --port $PORT --model "$MODEL" ${MEMORY:+--memory "$MEMORY"} > $LOG 2>&1 &
    sleep 2
    lsof -nP -iTCP:$PORT -sTCP:LISTEN | tail -1
    echo "http://127.0.0.1:$PORT  (LAN: http://$(ipconfig getifaddr en0 2>/dev/null):$PORT)"
    ;;
  stop)
    pkill -f "src/webapp.py --host 0.0.0.0 --port $PORT" && echo "已停止" || echo "本來就沒在跑"
    ;;
  status)
    if lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
      echo "執行中 (port $PORT) http://127.0.0.1:$PORT"
      lsof -nP -iTCP:$PORT -sTCP:LISTEN | tail -1
    else echo "未執行 (port $PORT)"; fi
    ;;
  restart)
    "$0" stop; sleep 1; "$0" start
    ;;
  *) echo "用法： $0 {start|stop|status|restart}"; exit 1 ;;
esac
