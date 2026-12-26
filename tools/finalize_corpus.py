"""留下複審過的口語題，補足還沒有口語題的主題，輸出正式訓練檔並印出統計。

    PYTHONPATH=src .venv312/bin/python tools/finalize_corpus.py 產出.jsonl 正式.jsonl
"""
import json
import sys
from collections import Counter
from pathlib import Path

import synth

rows = [json.loads(x) for x in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if x.strip()]
ok = set(Path("data/synth/approved.txt").read_text(encoding="utf-8").splitlines())
bad = [r["question"] for r in rows if r["type"] == "colloquial" and r["question"] not in ok]
rows = [r for r in rows if not (r["type"] == "colloquial" and r["question"] in bad or r["type"] == "cross_doc" and any(b in r["question"] for b in bad))]
have = {s for r in rows if r["type"] == "colloquial" for s in r["source"]}
topics = [p.stem for p in sorted(Path("data/raw_md").glob("LSA-*.md"))]
for t in topics:
    if t in have:
        continue
    for f in synth.load_facts(t):
        for g in synth.targets(f) if f["kind"] == "rule" else []:
            base = synth.cloze(f, g)
            q = synth.spoken(base).split("：", 1)[-1]
            if not synth.question_errors(q, [f], base):
                n = 1 + sum(r["type"] == "colloquial" for r in rows)
                rows.append({**rows[0], "id": f"colloquial-p{n:03d}", "source": [t], "type": "colloquial", "question": q, "answer": f"{f['answer']}[{t}]"})
                print("補", t, q)
# 只有一題的規定，用程式換過用語的原題補一題
count = Counter(r["answer"] for r in rows if r["type"] in ("direct", "cloze", "colloquial"))
for t in topics:
    for f in synth.load_facts(t):
        full = f"{f['answer']}[{t}]"
        if f["kind"] == "rule" and count[full] == 1:
            q = synth.spoken(synth.cloze(f, synth.targets(f)[0]))
            if any(r["question"] == q for r in rows):
                q = f"請問{q}"
            n += 1
            rows.append({**rows[0], "id": f"cloze-p{n:03d}", "source": [t], "type": "cloze", "question": q, "answer": full})
Path(sys.argv[2]).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
per = Counter((s, r["type"]) for r in rows for s in r["source"])
rules = Counter(r["answer"] for r in rows if r["type"] in ("direct", "cloze", "colloquial"))
print(f"{len(rows)} 筆", dict(Counter(r["type"] for r in rows)))
print("沒有口語題的主題：", [t for t in topics if not per[t, "colloquial"]] or "無")
print("不到 2 題的規定：", [a[:50] for a, n in rules.items() if n < 2] or "無")
for t in topics:
    print(t, {k: n for (s, k), n in sorted(per.items()) if s == t})
