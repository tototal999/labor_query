# Windows 設定：建立 .venv、安裝套件
# 用法（在專案根目錄）：  powershell -ExecutionPolicy Bypass -File tools\win\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

Write-Host "== 建立 .venv (Python 3.12) =="
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip

Write-Host "== 安裝 torch =="
Write-Host "若有 NVIDIA 顯卡，改成下面的 cu126（或你的 CUDA 版本）那一行："
Write-Host "  .\.venv\Scripts\pip.exe install torch --index-url https://download.pytorch.org/whl/cu126"
.\.venv\Scripts\pip.exe install torch

Write-Host "== 安裝其餘套件 =="
.\.venv\Scripts\pip.exe install -r requirements-win.txt

Write-Host "== 環境檢查 =="
.\.venv\Scripts\python.exe -c "import torch, transformers; print('torch', torch.__version__, 'cuda', torch.cuda.is_available()); print('transformers', transformers.__version__)"

Write-Host "== 下載基底模型（約 4.3GB，只需一次；之後都離線執行）=="
$env:HF_HUB_OFFLINE = "0"
$env:HF_HOME = (Join-Path (Get-Location) "outputs\hf_home")   # 和 src/local_qa.py 的預設位置一致
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3.5-2B')"
Remove-Item Env:HF_HUB_OFFLINE

Write-Host "== 資料庫與測試 =="
.\.venv\Scripts\python.exe src\db_init.py
.\.venv\Scripts\python.exe tests\test_code.py
Write-Host "完成。接著執行 tools\win\start_ui.ps1"
