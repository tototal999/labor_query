"""勞保小助手：勞動法規查詢 UI。全部在本機執行，不連雲端模型。

    .venv312/bin/python src/webapp.py --port 8781                  # 只開「查原文」
    .venv312/bin/python src/webapp.py --port 8781 --model <目錄>    # 另開「小模型回答」

--model 可用訓練好的 checkpoint 目錄，或 Qwen/Qwen3.5-2B（未訓練）。第一次回答時才載入。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import local_qa  # noqa: E402
import retire_calc  # noqa: E402
from retrieval import LaborRetriever  # noqa: E402

DB_PATH = ROOT / "db" / "labor_law.db"
STATIC_DIR = ROOT / "src" / "webapp_static"


def text_mode(retriever: LaborRetriever, question: str) -> dict:
    out: dict = {"mode": "text", "query": question, "articles": [], "amounts": [],
                 "chunks": [], "intercept": None, "clarify": None}
    early = local_qa.precheck(question)
    if early and early.status == "INTERCEPT":
        out["intercept"] = {"reason": early.reason, "message": early.answer}
    elif early:
        out["clarify"] = {"message": early.answer,
                          "candidates": ["勞動基準法", "勞工保險條例", "就業保險法", "勞工職業災害保險及保護法",
                                         "勞工請假規則", "性別平等工作法", "勞工退休金條例", "最低工資法"]}
    if early:
        return out
    ev = local_qa.gather(retriever, question)
    out.update(articles=ev.articles, missing=ev.missing, amounts=ev.amounts, chunks=ev.chunks,
               as_of=ev.as_of, notices=ev.notices)
    return out


class Handler(BaseHTTPRequestHandler):
    model_path: str | None = None
    memory_path: str | None = None
    model: local_qa.LocalModel | None = None
    load_lock = threading.Lock()

    @classmethod
    def get_model(cls) -> local_qa.LocalModel:
        with cls.load_lock:  # 只載入一次
            if cls.model is None:
                cls.model = local_qa.LocalModel(cls.model_path, cls.memory_path)
            return cls.model

    def ai_mode(self, retriever: LaborRetriever, question: str) -> dict:
        base = text_mode(retriever, question) | {"mode": "ai"}
        if base["intercept"] or base["clarify"]:
            return base
        res = (local_qa.answer(question, retriever, self.get_model()) if self.model_path
               else local_qa.answer_by_search(question, retriever))
        return base | {"status": res.status, "answer": res.answer, "reason": res.reason,
                       "notices": res.notices if res.status == "ANSWER" else base["notices"],
                       "cited_sources": res.cited_sources, "number_warnings": res.number_warnings}

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send(200, (STATIC_DIR / "index.html").read_bytes(), "text/html; charset=utf-8")
            return
        if parsed.path == "/api/search":
            qs = parse_qs(parsed.query)
            question = (qs.get("q") or [""])[0].strip()
            mode = (qs.get("mode") or ["text"])[0]
            if not question:
                self._json(400, {"error": "缺少 q 參數"})
                return
            try:
                retriever = LaborRetriever(DB_PATH)  # sqlite 連線不可跨執行緒共用
                try:
                    data = self.ai_mode(retriever, question) if mode == "ai" else text_mode(retriever, question)
                finally:
                    retriever.close()
            except Exception as e:  # noqa: BLE001
                data = {"error": f"{type(e).__name__}: {e}"}
            self._json(200, data)
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def do_POST(self) -> None:  # noqa: N802
        """試算：輸入放在 POST 內容，不進網址、不寫紀錄、不存檔。"""
        if urlparse(self.path).path != "/api/calc":
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= 10_000:
                raise ValueError("輸入內容不正確")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("輸入內容不正確")
            result = retire_calc.calculate(data, DB_PATH)
        except json.JSONDecodeError:
            result = {"error": "輸入內容不正確"}
        except ValueError as e:
            result = {"error": str(e)}
        self._json(200, result)

    def log_message(self, fmt, *args):
        sys.stderr.write("[web] " + (fmt % args) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8781)
    parser.add_argument("--model", default=local_qa.BASE_MODEL, help="主模型，預設本機 2B；給空字串時「找相關規定」用全文搜尋")
    parser.add_argument("--memory", default=None, help="記憶模型的 checkpoint 目錄")
    args = parser.parse_args()

    Handler.model_path = args.model
    Handler.memory_path = args.memory
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"勞保小助手啟動： http://{args.host}:{args.port}  (Ctrl+C 停止)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
