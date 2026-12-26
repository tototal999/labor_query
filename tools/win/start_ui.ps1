# Windows 啟動「勞保小幫手」UI（全本機，不連雲端模型）
# 用法：  powershell -ExecutionPolicy Bypass -File tools\win\start_ui.ps1 -Port 8781 [-Model <checkpoint 目錄>]
param(
  [int]$Port = 8781,
  [string]$HostAddr = "127.0.0.1",
  [string]$Model = "",   # 主模型；未指定時只開「查原文」
  [string]$Memory = ""   # 記憶模型的 checkpoint 目錄
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
  Write-Host "尚未建立 .venv，先執行 tools\win\setup.ps1"
  exit 1
}

$a = @("src\webapp.py", "--host", $HostAddr, "--port", $Port)
if ($Model) { $a += @("--model", $Model) }
if ($Memory) { $a += @("--memory", $Memory) }
Write-Host "啟動於 http://${HostAddr}:$Port  （Ctrl+C 停止）"
& .\.venv\Scripts\python.exe @a
