"""逐條比對：條文全文裡的數字，有沒有出現在同一條的重點句裡；沒有數字的句子看用詞重疊多少（P9.8）。只列出疑似漏掉的，由人看過再決定補不補。

    .venv312/bin/python tools/check_points.py > outputs/evidence/points_gap.txt
"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from local_qa import is_full_text
from retrieval import LaborRetriever, cn_to_int
from rules import extract_articles

r = LaborRetriever()
NUM = re.compile(r"([一二兩三四五六七八九十百]+)(?=年|個月|月|日|歲|人|倍|小時|星期|次|週)")
rows = r.conn.execute("SELECT source_id, heading, content, valid_from, valid_to FROM topic_chunks").fetchall()
grams = lambda t: {t[i:i + 2] for i in range(len(t) - 1)}
points: dict = {}
for c in map(dict, rows):
    if not is_full_text(c):
        for a in extract_articles(c["content"])[0]:
            points.setdefault(a, []).append(c["content"])
for a in map(dict, r.conn.execute("SELECT * FROM law_article WHERE effective_to IS NULL ORDER BY law_name, id")):
    mine = points.get((a["law_name"], a["article_no"]), [])
    have = set(re.findall(r"\d+", " ".join(mine)))
    sentences = [s for s in re.split(r"(?<=。)", a["article_text"]) if s]
    words = grams(re.sub(r"[「」，。；：、\d ]", "", "".join(mine)))
    cover = lambda s: len((g := grams(re.sub(r"[「」，。；：、一二三四五六七八九十百]", "", s))) & words) / max(1, len(g))
    gap = [s for s in sentences if cover(s) < 0.5 or (n := {str(cn_to_int(x)) for x in NUM.findall(s)}) and not n <= have and cover(s) < 0.75]
    state = "沒有重點句" if not mine else f"{len(mine)} 句"
    if not mine or gap:
        print(f"## {a['law_name']}{a['article_no']}（{state}）")
        for s in (gap or sentences):
            print("   ", s[:230])
