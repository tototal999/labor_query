# 配對用的 LoRA（50 題）

搭配 Qwen3.5-0.8B 使用。輸入一句口語問題，選出 50 題中的一題，或「沒收錄」。它不寫答案。

- `adapter_model.safetensors`：LoRA，r16，SHA-256 `7313ea4dde41a804cb3574e93741d65d040f95bf3e24d2db42540b135ee154a1`
- `match.json`：原始模型版本、題號順序、拒答門檻
- 正式考試 100 題對 96 題、硬答 1 題，見 `outputs/evidence/s3_full_result.md`
- 訓練句和程式：`data/match/full/`、`tools/match/`
- 原始模型 Qwen3.5-0.8B 由使用者自己從 Hugging Face 下載，授權 Apache-2.0
