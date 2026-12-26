# 移到 Windows（PowerShell）

全部在本機執行，不需要金鑰。這些 `.ps1` 尚未在 Windows 上實測。

```powershell
cd labor-memo-exp
powershell -ExecutionPolicy Bypass -File tools\win\setup.ps1      # 建 .venv、裝套件、下載基底模型、建 DB、跑測試
powershell -ExecutionPolicy Bypass -File tools\win\start_ui.ps1   # 開 http://127.0.0.1:8781（只開「查原文」）
powershell -ExecutionPolicy Bypass -File tools\win\run_eval.ps1 -Tag base_dev_win
```

- `setup.ps1` 預設裝 CPU 版 torch。有 NVIDIA 顯卡時，改用腳本裡印出的 cu126（或你的 CUDA 版）那一行。
- 基底模型 Qwen3.5-2B 約 4.3GB，只在安裝時下載一次，之後程式預設離線。
- 要在 UI 開「小模型回答」：`start_ui.ps1 -Model <checkpoint 目錄>`。
- 裝置由 `src/train.py` 的 `pick_device()` 依序選 CUDA、MPS、CPU。
- 有 CUDA 時，訓練用 `adamw_bnb_8bit`，需要 `requirements-win.txt` 裡的 bitsandbytes。
- 移轉包由 Mac 上的 `tools/make_transfer_bundle.sh` 產生。`dist/` 裡 2026-12-25 的包是舊的雲端版，要等重訓後重新打包，不要再用。
