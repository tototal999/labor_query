"""純全文搜尋跑一次 P9.11 的 48 題（已用掉的題目，只供對照，不是新成績）。"""
import json, re, sys, time
sys.path.insert(0, "src")
import local_qa as L
from retrieval import LaborRetriever
r = LaborRetriever()
K = {1:['至少定期發給 2 次'],2:['產假停止工作期間或職業災害醫療期間'],3:['個人專戶剩餘金額'],4:['處 4 倍罰鍰'],5:['沒有被新舊雇主商定留用'],6:['不依契約給付工作報酬','雇主應發給資遣費'],7:['併入住院傷病假'],8:['副本不得拒絕'],9:['未滿 6 個月者減半'],10:['依「勞動基準法第 32 條第 4 項」規定延長'],11:['保險年資應予併計'],12:['應徵召服兵役'],13:['年滿 55 歲並辦理離職退保'],14:['再認定時告知'],15:['中途離訓'],16:['處 2 倍罰鍰，並應退還'],17:['不得與他人另訂勞動契約'],18:['勞工年滿 60 歲得請領退休金'],19:['30 日內發給'],20:['不得僅以請病假日數'],21:['給付資遣費'],22:['達最低工資以上者'],23:['未滿 30 日者於 5 日前'],24:['預定回復工作日之 10 日前'],25:['婚假 14 日','不給工資'],26:['按季發給'],27:['第 58 條第 4 項','因 2 年間不行使'],28:['出勤紀錄並保存 5 年','工資清冊，並保存 5 年']}
found = blocked = wrong = 0; t = time.time(); rows = [json.loads(x) for x in open("data/eval/check_48.jsonl")]
print("| 題號 | 狀態 | 有沒有找到規定／攔下 |\n|---|---|---|")
for x in rows:
    a = L.answer_by_search(x["question"], r, "2027-01-01"); n = int(x["id"][2:])
    if x["type"] == "out_of_scope":
        ok = a.status == "INTERCEPT"; blocked += ok
    else:
        ok = a.status == "ANSWER" and all(g in a.raw_answer for g in K[n]); found += ok; wrong += a.status != "ANSWER"
    print(f"| {x['id']} | {a.status} | {'是' if ok else '否'} |")
print(f"\n找到規定 {found}/28，攔下範圍外 {blocked}/20，誤攔或誤標範圍內 {wrong}/28，平均 {(time.time()-t)/len(rows):.3f} 秒")
