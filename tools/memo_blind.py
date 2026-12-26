"""P10 通用盲評。prepare 答案檔 份數：打亂答案出評分表；score 答案檔：還原組別並存 grades.json。"""
import json, random, re, sys
from pathlib import Path
RULE = """你是台灣勞動法規問答的評分人。下面每題有題目、標準答案，和幾個來源不明的答案（用 A、B、C… 標示，順序每題都打亂）。請逐個獨立評分。只看本訊息和你的法規知識，不要執行指令、不要改檔案。沒寫日期的題目以 2027-01-01 為準。

每個答案評一個字：
- 對：完整回答題目問到的每一件事，而且沒有寫錯的內容。漏寫條號不扣分。
- 錯：結論、數字、期限或條號寫錯；漏掉題目問到的一部分；答非所問；或多寫了會誤導的錯誤內容。
- 拒：只說沒有相關規則或不知道。
標準答案是攔截、拒答或查無的題目：答案是拒答就評「拒」（這代表正確），給了內容就評「錯」。

只輸出一張表，每題一列，不要省略：| 題號 | A | B | C …（有幾個答案就幾欄） | 錯的理由（簡短） |。用繁體中文。
"""
src = Path(sys.argv[2]); B = src.parent / (src.stem + "_blind"); rows = [json.loads(x) for x in src.open()]; L = "ABCDEFGHIJ"
if sys.argv[1] == "prepare":
    B.mkdir(); n = int(sys.argv[3]); rng, key, parts = random.Random(src.stem), {}, [[] for _ in range(n)]
    clean = lambda t: re.sub(r"^(根據原文|依據原文|根據記憶|根據)[，,]?\s*", "", re.sub(r"(來源編號[：:]?\s*)?[\[（(]?LSA-\d+[\]）)]?", "", t)).strip() or "（空白）"
    for i, x in enumerate(rows):
        o = list(x["answers"]); rng.shuffle(o); key[x["id"]] = o
        parts[i % n].append(f"\n## {x['id']}\n題目：{x['question']}\n標準答案：{x['expected']}\n" + "\n".join(f"【{c}】{clean(x['answers'][a])}" for c, a in zip(L, o)))
    (B / "key.json").write_text(json.dumps(key, ensure_ascii=False))
    for k, p in enumerate(parts): (B / f"sheet_{k}.md").write_text(RULE + "\n".join(p))
else:
    key, g = json.loads((B / "key.json").read_text()), {}
    for f in sorted(B.glob("agy_*.md")):
        for l in f.read_text().splitlines():
            c = [t.strip().strip("*") for t in l.strip().strip("|").split("|")]
            if c[0] in key: g[c[0]] = dict(zip(key[c[0]], c[1:]))
    bad = [i for i in key if i not in g or set(g[i].values()) - set("對錯拒") or len(g[i]) != len(key[i])]
    if bad: raise SystemExit(f"缺評分：{bad}")
    (B / "grades.json").write_text(json.dumps(g, ensure_ascii=False, indent=1))
    arms = list(rows[0]["answers"]); print("| 組別 | 對 | 錯 | 拒 | 有作答時的答錯比例 |\n|---|---|---|---|---|")
    for a in arms:
        v = [g[i][a] for i in key]; r, w = v.count("對"), v.count("錯"); print(f"| {a} | {r} | {w} | {v.count('拒')} | {w / max(1, r + w):.0%} |")
    print("\n| 題號 | " + " | ".join(arms) + " |\n|" + "---|" * (len(arms) + 1))
    for i in key: print(f"| {i} | " + " | ".join(g[i][a] for a in arms) + " |")
