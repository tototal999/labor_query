#!/bin/bash
# 產生給 Windows 測試用的移轉包
#   bash tools/make_transfer_bundle.sh          # 輕量包（含勝出者 B 的 3 個 LoRA checkpoint）
#   bash tools/make_transfer_bundle.sh --full   # 另加方案 A 的 6 個 0.5B 全參數 checkpoint（+5.7GB）
set -eu
cd ~/labor-memo-exp
STAMP=$(date +%Y%m%d)
OUT=dist/labor-memo-exp-win-$STAMP.zip
FULL=0
[ "${1:-}" = "--full" ] && FULL=1

rm -rf dist/_stage
mkdir -p dist/_stage/labor-memo-exp
STAGE=dist/_stage/labor-memo-exp

# 程式、資料、資料庫、文件
cp -R src tools tests docs data requirements-win.txt README.md PLAN.md $STAGE/ 2>/dev/null || true
mkdir -p $STAGE/db && cp db/labor_law.db $STAGE/db/
mkdir -p $STAGE/outputs/runs && cp -R outputs/runs/. $STAGE/outputs/runs/

# 模型：方案 B 的 3 個 LoRA 候選（各 79MB）
mkdir -p $STAGE/outputs/models
cp -R outputs/models/planB_r16_lr2e-04_len512_full_mps $STAGE/outputs/models/
# 第二版語料（clean2）訓練的 B 候選
if [ -d outputs/models_v2/planB_r16_lr2e-04_len512_full_mps ]; then
  mkdir -p $STAGE/outputs/models_v2
  cp -R outputs/models_v2/planB_r16_lr2e-04_len512_full_mps $STAGE/outputs/models_v2/
fi
# 第三版語料（clean2 + LSA-021）訓練的 B 候選，第 2 輪勝出者 checkpoint-189
if [ -d outputs/models_v3/planB_r16_lr2e-04_len512_full_mps ]; then
  mkdir -p $STAGE/outputs/models_v3
  cp -R outputs/models_v3/planB_r16_lr2e-04_len512_full_mps $STAGE/outputs/models_v3/
fi

if [ "$FULL" = "1" ]; then
  cp -R outputs/models/planA_lr2e-05_len512_full_mps $STAGE/outputs/models/
  cp -R outputs/models/planA_lr1e-04_len512_full_mps $STAGE/outputs/models/
fi

# 排除雜物
find $STAGE -name "__pycache__" -type d -prune -exec rm -rf {} + 2>/dev/null || true
find $STAGE -name "*.pyc" -delete 2>/dev/null || true

mkdir -p dist
rm -f "$OUT"
(cd dist/_stage && zip -qr "../$(basename "$OUT")" labor-memo-exp)
rm -rf dist/_stage
ls -lh "$OUT"
shasum -a 256 "$OUT"
