"""檢查 50 題教材：重複、同句不同題號，以及不看內容能不能猜出是不是沒收錄。"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

R = [json.loads(x) for x in (Path(__file__).resolve().parents[2] / "data/match/full/train.jsonl").read_text().splitlines()]
strip = lambda s: re.sub(r"\W|不好意思|大家好|網路上查不到|想幫朋友問|新手發問|求解|想問一下|想問大家|請問|想問|有人知道|我想知道|謝謝|嗎|急$|啊$", "", s)
g = defaultdict(set)
for r in R:
    g[strip(r["q"])].add(r["id"])
print("同一句不同題號：", [(q, v) for q, v in g.items() if len(v) > 1])
A, N = [r for r in R if r["id"] != "NONE"], [r for r in R if r["id"] == "NONE"]
rate = lambda S, f: sum(map(f, (r["q"] for r in S))) / len(S)
best = max(((rate(N, lambda q: a <= len(q) <= b) + 1 - rate(A, lambda q: a <= len(q) <= b)) / 2, a, b) for a in range(2, 40) for b in range(a, 60))
print("只看長度，最好猜對", [round(best[0], 3), *best[1:]], "（亂猜 0.5）；平均長度", round(rate(A, len), 1), round(rate(N, len), 1))
for w in ("請問", "想問", "謝謝", "？", " ", "怎麼辦", "可以", "多少", "公司", "勞保", "政府", "怎麼"):
    print(w, round(rate(A, lambda q: w in q), 3), round(rate(N, lambda q: w in q), 3), end="；")
print()
# 兩字詞只出現在某一題的情況，抓可能的捷徑
c = defaultdict(Counter)
for r in R:
    for k in {r["q"][j:j + 3] for j in range(len(r["q"]) - 2)}:
        c[k][r["id"]] += 1
print("沒收錄獨佔的三字詞：", [(k, sum(v.values())) for k, v in sorted(c.items(), key=lambda x: -sum(x[1].values())) if set(v) == {"NONE"} and re.fullmatch(r"\w+", k)][:25])
