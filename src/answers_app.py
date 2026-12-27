"""勞保小助手（標準答案庫版）。只用 Python 標準函式庫，只在自己的電腦上開。

    python3 src/answers_app.py            # 開 http://127.0.0.1:8782

問題由訓練過的 0.8B 配到題號（matcher.py），答案是事先寫好的。試算用 retire_calc。
問題和試算內容不寫紀錄、不存檔、不傳出去。需要的套件見 requirements-app.txt。
"""
import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import retire_calc
from matcher import Matcher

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

    def do_GET(self) -> None:  # noqa: N802
        path, ctype = FILES.get(urlparse(self.path).path, (None, None))
        if path:
            self.send(200, path.read_bytes(), ctype)
        else:
            self.send(404, b"not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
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


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8782)
    p.add_argument("--no-browser", action="store_true", help="不要自動開瀏覽器")
    a = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print("載入模型中，大約需要 10 秒…", flush=True)
    matcher = Matcher()
    url = f"http://127.0.0.1:{a.port}"
    print(f"勞保小助手已經開好： {url}  （關掉這個視窗就會停止）", flush=True)
    if not a.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
