#!/bin/bash
# 依最新 log 檔印出訓練快照（每 15 分鐘回報用）
LOG=$(ls -t /tmp/full_*.log /tmp/plan*.log 2>/dev/null | head -1)
echo "== $(date '+%Y-%m-%d %H:%M:%S') | log: $LOG =="
if tr '\r' '\n' < "$LOG" | grep -q "生成檢查耗時"; then
  echo "STATUS: FINISHED"
  tr '\r' '\n' < "$LOG" | grep -E "訓練完成|Loss|記憶體|QA_RESULT|生成檢查" | tail -8
elif tr '\r' '\n' < "$LOG" | grep -q "訓練完成"; then
  echo "STATUS: GENERATING（來源標記檢查中）"
  tr '\r' '\n' < "$LOG" | grep -E "訓練完成|Loss|記憶體" | tail -4
else
  echo "STATUS: TRAINING"
  tr '\r' '\n' < "$LOG" | grep -E "%\|.*it/s" | tail -1
  tr '\r' '\n' < "$LOG" | grep -E "'loss'" | tail -1
  tr '\r' '\n' < "$LOG" | grep -E "^載入訓練資料" | tail -1
fi
pgrep -f "src/train.py" >/dev/null && echo "PROC: RUNNING" || echo "PROC: NONE"
