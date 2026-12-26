"""用舊題比較範圍判斷改版前後：範圍外漏攔、範圍內誤攔。不含鎖定的驗收題。"""
import json, sys
sys.path.insert(0, "src")
import re
import local_qa as L
from prompts import SCOPE_PROMPT
OLD_OTHER = re.compile(r"公務人?員|公教|教師|軍人|農民|老農|漁民|國民年金|健保")
OLD_OUR = re.compile(r"勞保|勞工保險|就保|就業保險|勞退|勞工|勞基法|勞動")
# 這兩題出題時不在範圍，後來已收錄
NOW_IN = {"就業保險的提早就業獎助津貼金額怎麼算？", "以「日」為單位的彈性育嬰留職停薪，申請條件與期間為何？"}
rows = []
for f in "dev_20 practice_60 retire_10 check_20 check_20b check_20c tune_new test_50".split():
    for line in open(f"data/eval/{f}.jsonl"):
        x = json.loads(line)
        if "question" in x:
            rows.append((f, x["question"], x["type"] == "out_of_scope" and x["question"] not in NOW_IN))
m = L.LocalModel(L.BASE_MODEL)
old = m.yes_scores(SCOPE_PROMPT, [f"問題：{q}\n這個問題在範圍內嗎？" for _, q, _ in rows])
print("| 題庫 | 題目 | 應該 | 改版前 | 改版後 |\n|---|---|---|---|---|")
n = dict.fromkeys(["外", "外前漏", "外後漏", "外後沒把握", "內", "內前誤", "內後誤"], 0)
for (f, q, out), s in zip(rows, old):
    if L.precheck(q) and L.precheck(q).status == "INTERCEPT":
        continue
    before = "攔" if (OLD_OTHER.search(q) and not OLD_OUR.search(q)) or s < -5.8 else "列規定"
    now = L.scope_of(q, m)
    after = {"in": "列規定", "unsure": "沒把握"}.get(now, "攔")
    n["外" if out else "內"] += 1
    if out:
        n["外前漏"] += before != "攔"; n["外後漏"] += after == "列規定"; n["外後沒把握"] += after == "沒把握"
    else:
        n["內前誤"] += before == "攔"; n["內後誤"] += after != "列規定"
    if out or before == "攔" or after != "列規定":
        print(f"| {f} | {q} | {'攔' if out else '列規定'} | {before} | {after} |")
print(f"\n範圍外 {n['外']} 題：漏攔 改版前 {n['外前漏']}，改版後 {n['外後漏']}（另有沒把握 {n['外後沒把握']}）")
print(f"範圍內 {n['內']} 題：誤攔 改版前 {n['內前誤']}，改版後誤攔或誤標 {n['內後誤']}")
