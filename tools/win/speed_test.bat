@echo off
setlocal
chcp 65001 >nul
title Labor speed test (CPU only)
set "D=%USERPROFILE%\labor_speed_test"
if not exist "%D%" mkdir "%D%"
set "SELF=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t=[IO.File]::ReadAllText($env:SELF,[Text.Encoding]::UTF8); $m='#===PY'+'===#'; $c=$t.Substring($t.IndexOf($m)+$m.Length); [IO.File]::WriteAllText((Join-Path $env:D 'speed.py'),$c,(New-Object Text.UTF8Encoding $false))"
if errorlevel 1 goto fail
echo [1/3] Downloading tools (Python, about 0.5 GB) ...
if not exist "%D%\uv.exe" powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; Invoke-WebRequest -UseBasicParsing 'https://github.com/astral-sh/uv/releases/download/0.11.3/uv-x86_64-pc-windows-msvc.zip' -OutFile (Join-Path $env:D 'uv.zip'); Expand-Archive -Force (Join-Path $env:D 'uv.zip') $env:D"
if not exist "%D%\uv.exe" goto fail
set "UV_CACHE_DIR=%D%\cache"
set "UV_PYTHON_INSTALL_DIR=%D%\python"
set "UV_PYTHON_PREFERENCE=only-managed"
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
set "HF_HOME=%D%\model"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "HF_HUB_DISABLE_TELEMETRY=1"
set "PYTHONUTF8=1"
if not exist "%D%\venv\Scripts\python.exe" "%D%\uv.exe" venv --no-project --python 3.12 "%D%\venv"
if errorlevel 1 goto fail
"%D%\uv.exe" pip install --python "%D%\venv\Scripts\python.exe" torch --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 goto fail
"%D%\uv.exe" pip install --python "%D%\venv\Scripts\python.exe" "transformers>=5,<6" psutil
if errorlevel 1 goto fail
echo [2/3] Downloading the model (about 1.7 GB) ...
"%D%\venv\Scripts\python.exe" "%D%\speed.py" download
if errorlevel 1 goto fail
echo [3/3] Testing, about 1 to 5 minutes ...
"%D%\venv\Scripts\python.exe" "%D%\speed.py" all
if errorlevel 1 goto fail
if defined CI exit /b 0
start notepad "%D%\result.txt"
pause
exit /b 0
:fail
echo.
echo FAILED. Please take a photo of this window.
if defined CI exit /b 1
pause
exit /b 1
#===PY===#
"""量 Qwen3.5-0.8B 只用 CPU 時，配對一次要幾秒。只量時間，不看答對沒有。不會上傳任何資料。"""
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

os.environ["CUDA_VISIBLE_DEVICES"] = ""
HERE = Path(__file__).resolve().parent
MODEL, REV = "Qwen/Qwen3.5-0.8B", "2fc06364715b967f1860aea9cf38778875588b17"
SYS = "把問題配到題號，只輸出代號。"
QS = ["老闆叫我明天不用來了，錢怎麼算", "我老公可以請陪產假幾天", "騎車上班被撞算公傷嗎", "房東不退押金怎麼辦",
      "公司已經兩個月沒發薪水，我不想做了，可以馬上走而且要資遣費嗎"] * 10 + ["過年上班薪水幾倍"]


def one():
    """開一次程式：載入模型，第一次查詢，再連續查 50 次。"""
    import psutil
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    assert not torch.cuda.is_available()
    t = time.perf_counter()
    tok = AutoTokenizer.from_pretrained(MODEL, revision=REV)
    model = AutoModelForCausalLM.from_pretrained(MODEL, revision=REV, dtype=torch.float32).eval()
    load, secs = time.perf_counter() - t, []
    for q in QS:
        t = time.perf_counter()
        x = tok.apply_chat_template([{"role": "system", "content": SYS}, {"role": "user", "content": q}],
                                    add_generation_prompt=True, enable_thinking=False, return_dict=False)
        with torch.no_grad():
            model(input_ids=torch.tensor([x]), logits_to_keep=1).logits[0, -1].argmax().item()
        secs.append(time.perf_counter() - t)
    m = psutil.Process().memory_info()
    rest = sorted(secs[1:])
    print("DATA", load, secs[0], rest[25], rest[47], rest[-1], getattr(m, "peak_wset", m.rss) / 1e9, torch.get_num_threads(), torch.__version__)


def cpu_name():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except ImportError:
        return platform.processor()


def main():
    import psutil
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    runs = []
    for i in range(3):
        out = subprocess.run([sys.executable, __file__, "one"], env=env, capture_output=True, text=True, encoding="utf-8")
        line = [x for x in out.stdout.splitlines() if x.startswith("DATA")]
        if not line:
            sys.exit(out.stderr[-2000:])
        runs.append(line[0].split()[1:])
        print(f"  {i + 1}/3 OK", flush=True)
    f = [[float(x) for x in r[:6]] for r in runs]
    bat = psutil.sensors_battery()
    first, slow = max(r[1] for r in f), max(r[4] for r in f)
    text = "\n".join([
        "勞保小助手 測速結果（只用 CPU，沒有用顯示卡）", "",
        f"第一次查詢：最慢 {first:.2f} 秒（重開 3 次：{'、'.join(f'{r[1]:.2f}' for r in f)}）",
        f"之後每次查詢：一般 {max(r[2] for r in f):.2f} 秒，95% 在 {max(r[3] for r in f):.2f} 秒內，最慢 {slow:.2f} 秒（共 150 次）",
        f"2 秒標準：{'通過' if max(first, slow) <= 2 else '沒通過'}", "",
        f"載入模型：{'、'.join(f'{r[0]:.1f}' for r in f)} 秒", f"最高記憶體：{max(r[5] for r in f):.1f} GB",
        f"電腦：{cpu_name()}，{psutil.cpu_count(logical=False)} 核心，記憶體 {psutil.virtual_memory().total / 2**30:.0f} GB",
        f"系統：{platform.platform()}，插著電源：{'不明' if bat is None else '是' if bat.power_plugged else '否'}",
        f"程式：torch {runs[0][7]}，{runs[0][6]} 個執行緒，{time.strftime('%Y-%m-%d %H:%M')}", ""])
    (HERE / "result.txt").write_text(text, encoding="utf-8-sig")
    print("\n" + text)


if sys.argv[1] == "download":
    from huggingface_hub import snapshot_download
    snapshot_download(MODEL, revision=REV)
elif sys.argv[1] == "one":
    one()
else:
    main()
