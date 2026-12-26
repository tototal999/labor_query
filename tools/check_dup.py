"""比對題庫之間、題庫和語料之間有沒有近似題。只列題號，不印 test_50b 的內容。

    PYTHONPATH=src .venv312/bin/python tools/check_dup.py [語料.jsonl ...]
"""
import json, sys
from pathlib import Path
from synth import too_similar

load = lambda p: [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]
NEW = ["check_48.jsonl", "check_20c.jsonl", "check_20b.jsonl", "practice_60.jsonl", "check_20.jsonl", "tune_new.jsonl", "accept_retire_24.jsonl", "accept_ins_batch1_24.jsonl"]
bank = [(p.name, r["id"], r["question"]) for p in sorted(Path("data/eval").glob("*.jsonl")) for r in load(p)]
left = [(p, r["id"], r["question"]) for p in sys.argv[1:] for r in load(p) if r["type"] != "direct"] or [b for b in bank if b[0] in NEW]
hits = [(a[:2], b[:2]) for a in left for b in bank if a[:2] != b[:2] and too_similar(a[2], b[2])]
print(f"比對 {len(left)} × {len(bank)} 題，近似 {len(hits)} 組"); print(*hits, sep="\n")
