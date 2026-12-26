# 勞保小助手 · 使用說明

> 38 個勞動與勞保法規主題，基準日 **2027-01-01**。全部在本機執行。輸出僅供查詢與學習，**不構成法律意見**。

以下指令都在專案根目錄執行。

## 1. 查詢 UI

```bash
bash tools/webapp_service.sh start      # start | stop | status | restart
```

- 本機：http://127.0.0.1:8781 。同一個 Wi-Fi 的手機也能開，網址會在啟動時印出。
- **查原文**：顯示條號查表、最低工資與 memo 最相關的段落，不用模型。
- **找相關規定**：由本機 2B 挑出最相關的規定（預設，每題約 9 秒，第一次要先載入）。想和純全文搜尋比較時，把模型設成空白：

```bash
MODEL= bash tools/webapp_service.sh restart
```

系統規則：
- 問是否違法、提告、求償：直接攔截。
- 只寫條號、沒寫法規名稱：反問是哪一部法規。
- 小模型的答案沒通過出處核對：只給原文。
- memo 沒有的內容：回「查無相關規則」。

## 2. 檢查與重建

```bash
.venv312/bin/python tests/test_code.py
```

改過 `data/raw_md` 或 `data/seed` 後要重建索引：

```bash
.venv312/bin/python src/db_init.py
```

## 3. 產生語料

```bash
.venv312/bin/python src/synth.py synth --out data/synth/train.local.jsonl
```

淘汰的題目與原因會存成同名的 `.dropped.jsonl`。加上 `--topics LSA-003 LSA-011` 可以只跑部分主題。

## 4. 訓練

語料附有原文，長度上限要比舊版高，全量訓練前先試訓確認記憶體：

```bash
.venv312/bin/python src/train.py --plan B --data data/synth/train.local.jsonl --max-length 2048 --out-root outputs/models_local --smoke-test
```

## 5. 評測

```bash
.venv312/bin/python src/eval_runner.py run --dataset data/eval/dev_20.jsonl --main Qwen/Qwen3.5-2B --tag base_dev
```

- 加 `--memory <checkpoint 目錄>` 就會先讓記憶模型寫草稿。`test_50b` 只在最後驗收使用，要加 `--final`。加 `--blind` 不印作答。
- 盲評：先用 `prepare-blind --inputs <兩份結果> --name <名稱>` 混排，在 `*_sheet.jsonl` 的 `human_pass` 填 `true` 或 `false`，再用 `unblind --sheet … --key …` 還原。評完前不要開 `*_key.json`。
