"""勞保小助手（標準答案庫版）。只用 Python 標準函式庫，只在自己的電腦上開。

    python3 src/answers_app.py            # 開 http://127.0.0.1:8782

小模型配對還沒接上（S3 通過後才接），現在由使用者在畫面上選題。試算用 retire_calc，不寫紀錄、不存檔。
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import retire_calc

ROOT = Path(__file__).resolve().parent.parent
FILES = {"/": (ROOT / "src/answers_web/index.html", "text/html; charset=utf-8"),
         "/api/answers": (ROOT / "data/answers/answers.json", "application/json; charset=utf-8")}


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
        if urlparse(self.path).path != "/api/calc":
            self.send(404, b"not found", "text/plain")
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 10_000:
                raise ValueError("輸入內容不正確")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("輸入內容不正確")
            out = retire_calc.calculate(data)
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
    port = p.parse_args().port
    print(f"勞保小助手： http://127.0.0.1:{port}  （按 Ctrl+C 關閉）")
    try:
        ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
