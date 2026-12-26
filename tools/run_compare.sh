#!/bin/bash
# P6.1：A（只有 2B）、B（2B＋2B LoRA）、C（2B＋0.8B LoRA）跑相同題目，再產生混排盲評表。不含鎖定題庫。
# 中斷後重跑會略過已完成的部分；跑到一半的檔案要先改名。
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${OUT:-outputs/runs/p6_b1}
M=outputs/models/b1; D=_r16_lr2e-04_len512_full_mps/checkpoint-1010
mkdir -p "$OUT/questions"
cat data/eval/dev_20.jsonl data/eval/retire_10.jsonl > "$OUT/questions/old30.jsonl"
cp data/eval/tune_new.jsonl "$OUT/questions/new16.jsonl"
for g in A C B; do
  case $g in A) mem=();; B) mem=(--memory "$M/planB$D");; C) mem=(--memory "$M/planC$D");; esac
  for d in old30 new16; do
    f="$OUT/${g}_$d.jsonl"; q="$OUT/questions/$d.jsonl"
    [ -f "$f" ] && [ "$(wc -l < "$f")" -eq "$(wc -l < "$q")" ] && continue
    .venv312/bin/python src/eval_runner.py run --dataset "$q" --tag "${g}_$d" --as-of 2027-01-01 --blind --out-dir "$OUT" ${mem[@]+"${mem[@]}"}
  done
done
for d in old30 new16; do
  .venv312/bin/python src/eval_runner.py prepare-blind --inputs "$OUT"/{A,B,C}_$d.jsonl --name "$d" --out-dir "$OUT/blind"
done
