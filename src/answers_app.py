"""勞保小助手（標準答案庫版）。只用 Python 標準函式庫，只在自己的電腦上開。

    python3 src/answers_app.py            # 開 http://127.0.0.1:8782

問題由訓練過的 0.8B 配到題號（matcher.py），答案是事先寫好的。試算用 retire_calc。
問題和試算內容不寫紀錄、不存檔、不傳出去。需要的套件見 requirements-app.txt。
"""
import argparse
import json
import os
import shutil
import threading
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import retire_calc
from matcher import Matcher, download

VERSION = "0.2.3"  # 要和 CHANGELOG.md 最上面一版相同，打包時會檢查

ROOT = Path(__file__).resolve().parent.parent
FILES = {"/": (ROOT / "src/answers_web/index.html", "text/html; charset=utf-8"),
         "/api/answers": (ROOT / "data/answers/answers.json", "application/json; charset=utf-8")}


matcher: Matcher


def ask(data: dict) -> dict:
    q = data.get("q")
    if not isinstance(q, str) or not q.strip():
        raise ValueError("請先打問題")
    if len(q) > 200:
        raise ValueError("問題太長，請縮短到 200 字以內")
    return {"id": matcher.match(q.strip())}


class Handler(BaseHTTPRequestHandler):
    def send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self) -> bool:
        """只接受這個程式自己的網頁。其他網站就算知道網址，也不能叫它做事或讀內容。"""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        ok = self.headers.get("Host") in hosts and (origin is None or origin in {f"http://{h}" for h in hosts})
        if not ok:
            self.send(403, b"forbidden", "text/plain")
        return ok

    def do_GET(self) -> None:  # noqa: N802
        if not self.allowed():
            return
        path, ctype = FILES.get(urlparse(self.path).path, (None, None))
        if path:
            self.send(200, path.read_bytes().replace(b"__VERSION__", f"v{VERSION}".encode()), ctype)
        else:
            self.send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if not self.allowed():
            return
        work = {"/api/calc": retire_calc.calculate, "/api/ask": ask}.get(urlparse(self.path).path)
        if not work:
            self.send(404, b"not found", "text/plain")
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 10_000:
                raise ValueError("輸入內容不正確")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("輸入內容不正確")
            out = work(data)
        except (json.JSONDecodeError, UnicodeDecodeError):
            out = {"error": "輸入內容不正確"}
        except ValueError as e:
            out = {"error": str(e)}
        self.send(200, json.dumps(out, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def log_message(self, *args) -> None:
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"  # Windows 開著這個設定，會讓兩個程式同時占用同一個埠


def already_open(url: str) -> str:
    """埠被占用時，看是不是勞保小助手自己。回傳 yes、starting（還在下載或載入）或 other。"""
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return "yes" if "<title>勞保小助手" in r.read().decode("utf-8", "replace") else "other"
    except TimeoutError:
        return "starting"
    except (urllib.error.URLError, OSError) as e:
        return "starting" if isinstance(getattr(e, "reason", e), TimeoutError) else "other"


def prepare() -> None:
    """第一次使用時下載模型；失敗就用中文說明原因。"""
    try:
        download()
    except Exception as e:  # noqa: BLE001
        free = shutil.disk_usage(ROOT).free / 1e9
        why = (f"硬碟只剩 {free:.1f} GB，請先空出 6 GB。" if free < 2.5 else
               "請確認電腦有連上網路。公司或學校的網路可能會擋，可以換家裡的網路或手機熱點。")
        print(f"\n模型沒有下載完成。{why}\n之後再開一次就會接著下載。\n（給回報用：{type(e).__name__}）", flush=True)
        raise SystemExit(1) from None


def speed() -> None:
    """量查詢要幾秒，結果存成 speed_result.txt。只量時間，不會上傳任何資料。"""
    import platform
    import time

    import psutil
    print("測速中，大約 1 到 5 分鐘…", flush=True)
    t = time.perf_counter()
    prepare()
    m = Matcher()
    load, secs = time.perf_counter() - t, []
    for q in ["老闆叫我明天不用來了，錢怎麼算", "我老公可以請陪產假幾天", "騎車上班被撞算公傷嗎", "房東不退押金怎麼辦",
              "公司已經兩個月沒發薪水，我不想做了，可以馬上走而且要資遣費嗎"] * 20:
        t = time.perf_counter()
        m.match(q)
        secs.append(time.perf_counter() - t)
    o, cpu = sorted(secs), platform.processor()
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            cpu = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except ImportError:
        pass
    bat, mem = psutil.sensors_battery(), psutil.Process().memory_info()
    text = "\n".join([
        "勞保小助手 測速結果（訓練好的 0.8B，只用 CPU，沒有用顯示卡）", "",
        f"第一次查詢 {secs[0]:.2f} 秒；一般 {o[50]:.2f} 秒；95% 在 {o[94]:.2f} 秒內；最慢 {o[-1]:.2f} 秒（共 100 次）",
        f"2 秒標準：{'通過' if o[-1] <= 2 else '沒通過'}", "",
        f"開啟程式（載入模型）{load:.0f} 秒，最高記憶體 {getattr(mem, 'peak_wset', mem.rss) / 1e9:.1f} GB",
        f"電腦：{cpu}，{psutil.cpu_count(logical=False)} 核心，記憶體 {psutil.virtual_memory().total / 2**30:.0f} GB",
        f"系統：{platform.platform()}，插著電源：{'不明' if bat is None else '是' if bat.power_plugged else '否'}，{time.strftime('%Y-%m-%d %H:%M')}", ""])
    out = ROOT / "speed_result.txt"
    out.write_text(text, encoding="utf-8-sig")
    print("\n" + text, flush=True)
    if hasattr(os, "startfile") and not os.environ.get("CI"):
        os.startfile(out)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8782)
    p.add_argument("--speed", action="store_true", help="只測速，不開網頁")
    p.add_argument("--no-browser", action="store_true", help="不要自動開瀏覽器")
    a = p.parse_args()
    if a.speed:
        speed()
        raise SystemExit
    url = f"http://127.0.0.1:{a.port}"
    print(f"勞保小助手 v{VERSION}", flush=True)
    try:
        server = Server(("127.0.0.1", a.port), Handler)
    except OSError:
        state = already_open(url)
        if state == "yes":
            print(f"勞保小助手已經在執行了，直接打開網頁： {url}", flush=True)
            if not a.no_browser:
                webbrowser.open(url)
            raise SystemExit from None
        print("另一個視窗正在準備勞保小助手，請等那個視窗出現「已經開好」。" if state == "starting" else
              f"{a.port} 這個埠被別的程式占用了，請先關掉那個程式，或重新開機再試。", flush=True)
        raise SystemExit(1) from None
    prepare()
    print("載入模型中，大約需要 10 秒…", flush=True)
    matcher = Matcher()
    print(f"勞保小助手已經開好： {url}  （關掉這個視窗就會停止）", flush=True)
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
