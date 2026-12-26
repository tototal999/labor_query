"""P10.1 盲評：prepare 把每題五個答案打亂；score 還原組別並統計。"""
import json, random, re, sys
from math import comb
from pathlib import Path
D = Path("outputs/runs/p10_1"); B = D / "blind"; N = 5
rows = [json.loads(x) for x in (D / "four.jsonl").open()]
RULE = """你是台灣勞動法規問答的評分人。下面每題有題目、標準答案，和五個來源不明的答案（甲乙丙丁戊，順序每題都打亂）。請逐個獨立評分。只看本訊息和你的法規知識，不要執行指令、不要改檔案。沒寫日期的題目以 2027-01-01 為準。

每個答案評一個字：
- 對：完整回答題目問到的每一件事，而且沒有寫錯的內容。漏寫條號不扣分。
- 錯：結論、數字、期限或條號寫錯；漏掉題目問到的一部分；答非所問；或多寫了會誤導的錯誤內容。
- 拒：只說沒有相關規則或不知道。
標準答案是攔截、拒答或查無的題目：答案是拒答就評「拒」（這代表正確），給了內容就評「錯」。

只輸出一張表，每題一列，不要省略：| 題號 | 甲 | 乙 | 丙 | 丁 | 戊 | 錯的理由（簡短） |。用繁體中文。
"""
if sys.argv[1] == "prepare":
    rng, key, parts = random.Random(1015), {}, [[] for _ in range(N)]
    for i, x in enumerate(rows):
        order = list("12345"); rng.shuffle(order); key[x["id"]] = order
        clean = lambda t: re.sub(r"^(根據原文|依據原文|根據記憶|根據)[，,]?\s*", "", re.sub(r"(來源編號[：:]?\s*)?[\[（(]?LSA-\d+[\]）)]?", "", t)).strip() or "（空白）"
        parts[i % N].append(f"\n## {x['id']}\n題目：{x['question']}\n標準答案：{x['expected']}\n" + "\n".join(f"【{n}】{clean(x['answers'][a])}" for n, a in zip("甲乙丙丁戊", order)))
    (B / "key.json").write_text(json.dumps(key, ensure_ascii=False))
    for n, p in enumerate(parts): (B / f"sheet_{n}.md").write_text(RULE + "\n".join(p))
else:
    key, g = json.loads((B / "key.json").read_text()), {}
    for n in range(N):
        for l in (B / f"agy_{n}.md").read_text().splitlines():
            c = [t.strip().strip("*") for t in l.strip().strip("|").split("|")]
            if c[0] in key: g[c[0]] = {a: v for a, v in zip(key[c[0]], c[1:6])}
    bad = [x["id"] for x in rows if x["id"] not in g or set(g[x["id"]].values()) - set("對錯拒")]
    if bad: raise SystemExit(f"缺評分：{bad}")
    ins = [x["id"] for x in rows if x["type"] != "out_of_scope"]; out = [x["id"] for x in rows if x["type"] == "out_of_scope"]
    name = {"1": "① 只有 2B", "2": "② 2B＋記憶", "3": "③ 2B＋原文", "4": "④ 2B＋原文＋記憶", "5": "⑤ 0.8B 自己寫的"}
    print(f"| 組別 | 範圍內答對（{len(ins)}） | 答錯 | 拒答 | 範圍外正確拒答（{len(out)}） |\n|---|---|---|---|---|")
    cnt = lambda ids, a, v: sum(g[i][a] == v for i in ids)
    for a in "12345": print(f"| {name[a]} | {cnt(ins,a,'對')} | {cnt(ins,a,'錯')} | {cnt(ins,a,'拒')} | {cnt(out,a,'拒')} |")
    print("\n| 比較 | 救回 | 帶偏 | 淨增 | 錯誤答案 | 範圍外拒答 | 判定 | 符號檢定 p |\n|---|---|---|---|---|---|---|---|")
    for b, a in (("1", "2"), ("3", "4"), ("1", "3"), ("2", "3")):
        s = [i for i in ins if g[i][a] == "對" != g[i][b]]; m = [i for i in ins if g[i][b] == "對" != g[i][a]]; d = len(s) - len(m)
        wb, wa, rb, ra = cnt(ins, b, "錯"), cnt(ins, a, "錯"), cnt(out, b, "拒"), cnt(out, a, "拒")
        v = "有害" if d <= -5 or ra < rb else "有幫助" if d >= 5 and wa <= wb else "看不出幫助"
        t = len(s) + len(m); p = min(1, 2 * sum(comb(t, k) for k in range(max(len(s), len(m)), t + 1)) / 2 ** t) if t else 1
        print(f"| {name[a]} 比 {name[b]} | {len(s)} | {len(m)} | {d:+d} | {wb} → {wa} | {rb} → {ra} | {v} | {p:.3f} |")
        if a in "24": print(f"\n<!-- 救回 {s}；帶偏 {m} -->\n") if False else None
    ok5 = [i for i in ins if g[i]["5"] == "對"]
    print(f"\n記憶寫對的 {len(ok5)} 題中，② 也答對 {sum(g[i]['2']=='對' for i in ok5)} 題；記憶寫錯的 {cnt(ins,'5','錯')} 題中，② 答對 {sum(g[i]['5']=='錯' and g[i]['2']=='對' for i in ins)} 題。")
    print("\n## 逐題\n\n| 題號 | 類型 | ① | ② | ③ | ④ | ⑤ |\n|---|---|---|---|---|---|---|")
    for x in rows: print(f"| {x['id']} | {x['type']} | " + " | ".join(g[x["id"]][a] for a in "12345") + " |")
