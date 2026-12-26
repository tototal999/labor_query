# Windows 用一個本機模型跑一份題庫
# 用法：  powershell -ExecutionPolicy Bypass -File tools\win\run_eval.ps1 -Tag base_dev_win
param(
  [Parameter(Mandatory=$true)][string]$Tag,
  [string]$Dataset = "data\eval\dev_20.jsonl",
  [string]$Model = "Qwen/Qwen3.5-2B",   # 主模型
  [string]$Memory = ""   # 記憶模型的 checkpoint 目錄
)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$a = @()
if ($Memory) { $a += @("--memory", $Memory) }
& .\.venv\Scripts\python.exe src\eval_runner.py run --dataset $Dataset --main $Model --tag $Tag --blind @a
if ($LASTEXITCODE -ne 0) { throw "執行失敗，已停止" }
Write-Host "完成。兩個模型都跑完後，用 eval_runner.py prepare-blind 混排盲評"
