# S3 前置：原始 Qwen3.5-0.8B 只用 CPU 的速度

日期 2026-12-26。版本 `2fc06364715b967f1860aea9cf38778875588b17`，程式 `tools/bench/cpu_match.py`。只量時間，不看答對沒有。每次輸入一句口語問題，最多產生 5 個 token。

| 電腦 | 格式 | 每次秒數 | 最高記憶體 |
|---|---|---|---|
| Windows Server 2025（GitHub Actions `windows-latest`），AMD EPYC 7763 只分到 1 核 2 執行緒，沒有顯示卡，程式用 1 個執行緒 | float32 | 第一次 2.02，之後 11 次 1.62～1.74 | 3.55 GB |
| 同上 | bfloat16 | 13.71～26.3 | 2.04 GB |
| Mac mini M4，只用 CPU，4 個執行緒 | float32 | 0.35～0.51 | 5.37 GB |
| 同上 | bfloat16 | 約 5.5 | 2.22 GB |

- Windows 紀錄：https://github.com/tototal999/labor_query/actions/runs/51932059632
- 結論：用 float32、短輸入時，連續查詢都在 2 秒內。只有剛啟動的第一次是 2.02 秒，超過 0.02 秒；網頁啟動時先跑一次暖機就能避開，做 S4 時要重測。
- bfloat16 太慢，不能用。float32 要 3.6～5.4 GB 記憶體，8 GB 記憶體的電腦會比較緊。
- 還沒量：一般家用 Windows 電腦、訓練後的模型。把 50 題題目一起放進輸入時，Mac 約 1.3～1.4 秒，Windows 沒測，1 核心很可能超過 2 秒，所以不採用這種輸入。
