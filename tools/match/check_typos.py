"""錯字改正前後的比較。用法：.venv312/bin/python tools/match/check_typos.py

1. 練習題 278 題（正式考題不用來調整）：改正前後各答一次。
2. 自製錯字題：把練習題裡的正確用詞換成錯字表裡的寫法，看改正前後的差別。題目是照錯字表做的，只能看出改正有沒有生效，不代表真人的準確率。
3. 100 題接線對照：沒有錯字的題目，選的題號要和考試時相同。存成 outputs/evidence/s4_3/wiring.json，給畫面檢查用。不是重新考試。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import matcher  # noqa: E402

fix, m = matcher.fix, matcher.Matcher()


def run(q: str, on: bool) -> str:
    matcher.fix = fix if on else (lambda x: x)
    return m.match(q)


def score(rows: list) -> str:
    right = sum(p == r["id"] for r, p in rows)
    hard = sum(p not in (r["id"], "NONE") for r, p in rows)
    return f"對 {right}、硬答 {hard}、有收錄卻說沒有 {len(rows) - right - hard}，共 {len(rows)} 題"


dev = [json.loads(x) for x in (ROOT / "data/match/full/dev.jsonl").read_text(encoding="utf-8").splitlines()]
made = []
for right, wrongs in matcher.TYPOS.items():
    for w in wrongs:
        hits = [r for r in dev if right in r["q"] and r["id"] != "NONE"][:3]
        made += [{"id": r["id"], "q": r["q"].replace(right, w)} for r in hits]
for name, rows in (("練習題", dev), ("自製錯字題", made)):
    a, b = ([(r, run(r["q"], on)) for r in rows] for on in (False, True))
    print(f"{name}\n  改正前：{score(a)}\n  改正後：{score(b)}")
    for (r, x), (_, y) in zip(a, b):
        if x != y and (name == "練習題" or y != r["id"]):
            print(f"  {r['q'][:40]}（應該是 {r['id']}）：{x} → {y}")
items = json.loads((ROOT / "outputs/evidence/s3_full_result.json").read_text(encoding="utf-8"))["trained"]["items"]
out = [{"q": r["q"], "pred": run(r["q"], True), "typo": fix(r["q"]) != r["q"]} for r in items]
bad = [r["q"] for r, o in zip(items, out) if not o["typo"] and o["pred"] != r["pred"]]
(ROOT / "outputs/evidence/s4_3/wiring.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(f"接線對照：100 題裡 {sum(o['typo'] for o in out)} 題有錯字會先改正；其他題和考試時不同的有 {len(bad)} 題 {bad}")
sys.exit(bool(bad))
