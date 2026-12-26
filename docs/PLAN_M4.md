> **已作廢（2026-12-25）。** 這份是用雲端主模型的舊計畫，只留作紀錄。現行計畫見根目錄 `PLAN.md`，全程在本機執行。

# 勞動法規問答實驗：MeMo 實作計畫（本機 M4 版）

依 2026-12-25 修訂：把原本「6GB GPU 筆電 + WSL2 + CUDA + Unsloth」改成這台機器。**標示「實測」的數字來自本機，其餘是估計。**

## 0. 本機規格（實測）

- 機型：Mac mini Mac16,10（Apple M4，10 核：4P+6E，10 核 GPU），16GB 統合記憶體，macOS 27.3，arm64
- 沒有 CUDA、沒有 NVIDIA GPU、沒有 WSL2、沒有 nvidia-smi
- MPS 可用；`torch.mps.recommended_max_memory()` 實測約 11.8～12.7GB 上限
- 磁碟：可用約 50GB
- 主模型：仍為選項 C（雲端 API）。16GB 跑不了 31B；本機只能放 2B bf16（4.5GB 權重）

## 1. 目標與範圍（不變）

同原計畫第 1 節。實驗仍只做技術驗證，輸出不作為法律意見。

## 2. 動工前決定（已定）

- 法規基準日：**2027-01-01**
- 主模型：**C，雲端 API**；`LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 走環境變數。本機實測可用端點：`https://api.deepseek.com`，模型 `deepseek-flash`（模型清單另有 `deepseek-v4-pro`）。網路可達全國法規資料庫、Hugging Face、DeepSeek API。

## 3. 記憶模型選型（改：顯存改為統合記憶體 + MPS 實測欄）

| 方案 | 基底 | 微調 | 精度 | 本機評估 |
|---|---|---|---|---|
| A | Qwen2.5-0.5B-Instruct | 全參數，Adafactor | bf16 | 實測可跑。128 筆 1 epoch 的 probe：8 筆 1 步 12.9 秒；正式試訓每步約 16 秒（8 筆／步），loss 1.75→0.20（4 個 epoch），`current_allocated` 1.02GB、`driver_allocated` 10.9GB |
| B | Qwen3.5-2B | LoRA r=16（**不用 Unsloth**，見下） | bf16 | 權重 4.5GB（2.27B 參數），16GB 放得下；試訓實測待填 |
| C | Qwen3.5-0.8B | LoRA r=16 | bf16 | 只在 B 放不下或太慢時取代 B |

- **不用 Unsloth**：Unsloth 的 wheel 雖裝得上 macOS（`unsloth 2026.12.16`，無 macOS 專用 wheel、xformers/triton 條件只在 Linux/Windows），但核心是 CUDA/Triton kernel，MPS 無法使用。方案 B、C 改用 `transformers 5.x + peft`，其餘設定照原計畫：r=16、alpha=32、dropout=0、目標層 q/k/v/o/gate/up/down_proj 加上 `in_proj_qkv`、`in_proj_z`、`out_proj`。
- **不用 QLoRA**：本機 16GB 不需要量化；照原計畫跳過 4-bit。
- **環境**：Qwen3.5 需要 `transformers>=5`（`qwen3_5` 模組只在 5.x；4.57.6 沒有）。本機已建 `.venv312`（Python 3.12.13、transformers 5.27.1、peft 0.22.0、torch 2.8.0）。**所有訓練與推論改用 `.venv312`**；`.venv`（Python 3.9.6、transformers 4.57.6）只用於資料、檢索、合成、評測。
- 方案 A 與 B 的模型世代、大小、微調方式都不同，比較結果只能說哪個組合好，不能推論全參數或 LoRA 哪個好（原計畫已說明）。
- 論文 1.5B 對照數據保留作風險參考（LoRA 29.78/21.84/31.53 vs 全參 44.11/24.00/42.90）。

## 4. 語料與資料表（不變，已實作）

已用 `tools/law_fetch.py` 從全國法規資料庫抓 4 部法規（98/13/52/69 條）與沿革，逐條回推 `effective_date`；`tools/build_corpus.py` 產 20 份 md（60 個 `##` 段落）與 3 個 seed 檔（32 條條文、46 筆條號對應、4 筆最低工資）。實測符合基準日：性平法第 15 條產假 14 週／陪產檢及陪產假 14 日（2027-01-01 生效）、勞基法第 50 條仍 8 週、請假規則第 9-1 條（2026-10-01 施行）。

待辦：最低工資金額（30,900／205）尚未對勞動部公告核對。

## 5. 合成問答（不變，已實作並實跑）

- `tools/synth_parallel.py` 併發跑 20 主題（8 workers 約 2 分 40 秒），`src/synth.py --mode synth` 產 `data/synth/train.jsonl`：540 筆，超範圍 55 筆（10.2%）；`--mode validate` 抓 7 筆不合格（3 筆代名詞殘留、4 筆跨文件答案含金額），`tools/clean_train.py` 剔除後 `train.clean.jsonl` 533 筆。
- 已知品質問題：每主題約 25 筆，含「施行日是什麼時候」這類低價值題；LSA-019／LSA-020 引「注意事項／勞動部見解」沒有條號可比對。
- Round-Trip 語意驗證與 10% 人工抽查仍待寫程式。

## 6. 訓練設定（改：硬體、優化器、顯存量測、門檻）

**環境**：macOS + MPS，`.venv312`。訓練時關閉其他佔用記憶體的程式。MPS 沒有 `PYTORCH_CUDA_ALLOC_CONF`，需要時改設 `PYTORCH_MPS_HIGH_WATERMARK_RATIO=0.0`（解除上限，有 swap 風險）。

| 項目 | 方案 A：0.5B 全參數 | 方案 B：Qwen3.5-2B LoRA | 方案 C（備案） |
|---|---|---|---|
| 基底 | Qwen2.5-0.5B-Instruct | Qwen3.5-2B | Qwen3.5-0.8B |
| 精度 | bf16 | bf16 | bf16 |
| 優化器 | Adafactor | `adamw_torch`（原 8-bit AdamW 是 CUDA 專用，MPS 不可用） | 同 B |
| 學習率 | 2e-5、1e-4 各一次 | 2e-4 | 2e-4 |
| LoRA | 無 | r=16、alpha=32、dropout=0，目標層含 `in_proj_qkv`、`in_proj_z`、`out_proj` | 同 B |
| batch／累積 | 1／8 | 1／8 | 1／8 |
| 最大長度 | 512 | 512 | 512 |
| epoch | 3（每 epoch 存檔並跑選模題） | 3 | 3 |

- **顯存量測**：改用 `torch.mps.current_allocated_memory()`、`driver_allocated_memory()`、`recommended_max_memory()`，`train.py` 會自行印出。原「nvidia-smi 峰值低於 5.5GB」改成：**`current_allocated` 明顯低於建議上限，且訓練期間不觸發 swap**；保守做法是 `current_allocated` 仍控制在 5.5GB 以下（方案 A 實測 1.0GB）。
- **試訓**（100 筆隨機、10 epoch）三項確認不變：記憶體不超標、loss 下降、來源標記 ≥80%（內容人工看）。
- **每步秒數**：方案 A 實測約 16 秒／步；方案 B 試訓後再換算全量時間，試訓前不估。
- **關閉思考模式**：Qwen3.5 是 hybrid thinking，`apply_chat_template(..., enable_thinking=False)`，並檢查 `full_ids[:len(prompt_ids)] == prompt_ids`（空的 `<think></think>` 落在遮罩內）。
- **圖文模型**：先試 `AutoModelForCausalLM`（`Qwen3_5ForCausalLM`，text-only），失敗才退 `AutoModelForImageTextToText`；並印出 `visual` 參數量，必須為 0。
- **推論載入方式**：與訓練一致（同一支 `load_base_model()` + `peft`），避免層名不同、LoRA 未套用卻不報錯。
- 顯存不足時調整順序：最大長度 384 → r 降 8、alpha 16 → 方案 C（0.8B）或 24GB 機器。
- 法規修正時用全部語料從原始模型重訓（不變）。

## 7. 問答流程（不變，已實作）

`src/orchestrator.py` 已照原計畫 7 節六步驟實作，並改成本機裝置判別（`pick_device()` 回 mps）與 `load_base_model`。門檻（3 輪追問、top-2 段落、回查覆蓋率 30%）仍待選模題調整。

## 8. 選模與驗收（不變）

六組、20 題選模、50 題驗收、選模規則、盲測規則都不變；改用方案 C 時取代方案 B 的 3 個候選。**尚未產出 `data/eval/dev_20.jsonl` 與 `test_50.jsonl`。**

## 9. 執行順序（改：第 5、6 階段指令）

階段 0、1 待辦；階段 2 已完成（md、seed、db、FTS5）；階段 4 已跑完（合成＋格式檢查＋清洗）；階段 5 方案 A 試訓中斷於 58/130 步（checkpoint-39 已存）。

```bash
cd ~/labor-memo-exp
# 資料與檢索（.venv 即可）
.venv/bin/python tests/test_code.py          # 23/23 PASS
.venv/bin/python src/db_init.py
.venv/bin/python tools/law_fetch.py && .venv/bin/python tools/build_corpus.py
export LLM_BASE_URL=https://api.deepseek.com LLM_API_KEY="$(cat ~/.openclaw/.deepseek_key)" LLM_MODEL=deepseek-flash
.venv/bin/python src/synth.py --mode synth && .venv/bin/python src/synth.py --mode validate
.venv/bin/python tools/clean_train.py

# 訓練改用 Python 3.12 環境（Qwen3.5 需要 transformers 5.x）
.venv312/bin/python src/train.py --plan A --lr 2e-5 --smoke-test --data data/synth/train.clean.jsonl
.venv312/bin/python src/train.py --plan A --lr 1e-4 --smoke-test --data data/synth/train.clean.jsonl
.venv312/bin/python src/train.py --plan B --smoke-test --data data/synth/train.clean.jsonl
.venv312/bin/python src/train.py --plan C --smoke-test --data data/synth/train.clean.jsonl   # 備案
# 顯存不足：--max-length 384 → --lora-r 8
# 階段 6 全量：拿掉 --smoke-test，另加 --epochs 3
```

- 輸出目錄名尾端加 `_mps`，與原 CUDA checkpoint 區分；目錄已存在時程式停止。
- 沒有 nvidia-smi 可以 watch，改看 `train.py` 最後印出的 `記憶體峰值`；或另開終端 `memory_pressure` 觀察。

## 10. 主要風險（改一列）

原風險表保留，其中「Qwen3.5 顯存超過 5.5GB → 對照 nvidia-smi」改為「看 `mps driver_allocated` 與 `memory_pressure`／swap」。新增風險：**Unsloth 在 macOS 不可用，方案 B 的顯存與速度與計畫書的 Unsloth 數字不能直接對照**，必須以本機試訓實測為準。另一列新增：**transformers 5 與 4.57.6 的行為差異**（`dtype=` 參數、`enable_thinking`、GenerationConfig 預設），訓練與推論一律用 `.venv312`。

## 11. 目前進度（實測）

- 已完成：專案骨架與 9 支程式（23/23 測試 PASS）、20 份 md、3 個 seed、`db/labor_law.db`（60 段落）、`train.jsonl`（540）與 `train.clean.jsonl`（533）、方案 A 部分試訓、Qwen3.5-2B 下載完成（4.5GB）。
- 未完：方案 A 完整試訓與方案 B／C 試訓、階段 1 題庫（選模 20／驗收 50）、Round-Trip 驗證與 10% 抽查、六組評測。
