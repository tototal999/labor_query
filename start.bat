@echo off
setlocal
chcp 65001 >nul
title Labor helper
cd /d "%~dp0"
set "A=%~dp0.app"
set "UV_CACHE_DIR=%A%\cache"
set "UV_PYTHON_INSTALL_DIR=%A%\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
set "PYTHONUTF8=1"
set "PSModulePath="
set "CUDA_VISIBLE_DEVICES="
fc /b requirements-app.txt "%A%\installed.txt" >nul 2>&1
if not errorlevel 1 goto run
echo [1/2] First run: downloading tools (about 0.5 GB) ...
if not exist "%A%" mkdir "%A%"
if not exist "%A%\uv.exe" powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing 'https://github.com/astral-sh/uv/releases/download/0.11.3/uv-x86_64-pc-windows-msvc.zip' -OutFile (Join-Path $env:A 'uv.zip'); Expand-Archive -Force (Join-Path $env:A 'uv.zip') $env:A"
if not exist "%A%\uv.exe" goto fail
if not exist "%A%\venv\Scripts\python.exe" "%A%\uv.exe" venv --no-project --python 3.12 "%A%\venv"
if errorlevel 1 goto fail
"%A%\uv.exe" pip install --python "%A%\venv\Scripts\python.exe" -r requirements-app.txt --torch-backend cpu
if errorlevel 1 goto fail
copy /y requirements-app.txt "%A%\installed.txt" >nul
:run
echo [2/2] Starting ...
"%A%\venv\Scripts\python.exe" src\answers_app.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo.
echo FAILED. Please take a photo of this window.
if not defined CI pause
exit /b 1
