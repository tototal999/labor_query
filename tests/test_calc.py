"""試算的測試。只用 Python 標準函式庫：python tests/test_calc.py"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
results = []


def check(name, expected, func):
    try:
        actual = func()
    except Exception as e:  # noqa: BLE001
        actual = f"{type(e).__name__}: {e}"
    results.append(actual == expected)
    print("通過" if results[-1] else f"沒過（應該是 {expected}，實際 {actual}）", name)


# 試算（P7.4）
import retire_calc  # noqa: E402
CALC = lambda **d: retire_calc.calculate({"as_of": "2026-12-26"} | d)
B = lambda r, title: next((b for b in r["blocks"] if b["title"].startswith(title)), None)
A = lambda b, label: next((x["amount"] for x in b["amounts"] if x["label"].startswith(label)), None) if b else None
ERR = lambda **d: str(_err(lambda: CALC(**d)))


def _err(func):
    try:
        return func()
    except ValueError as e:
        return e


def _compare():
    sys.path.insert(0, str(ROOT / "tools"))
    import calc_compare
    table = calc_compare.rows()
    return [len(table), [k for k, *_, w, g in table if abs(g - w) / w > 0.01]]


check("試算：官網 38 筆都在 1% 內", [38, []], _compare)
RET = dict(born_roc=50, age=65, hire_date="1995-03-01", retire_date="2026-11-30", avg_wage=50000)
ONLY_NEW = dict(born_roc=50, age=65, balance=1000000, paid_years=20, avg60=40000, ins_years=20)
check("年資：只有舊制（31.75 年＝45 基數）", [2250000, None], lambda: [A(B(CALC(**RET), "勞基法舊制"), "舊制"), B(CALC(**RET), "勞退新制")])
check("年資：只有新制時不顯示舊制", [None, 1000000], lambda: [B(CALC(**ONLY_NEW), "勞基法舊制"), A(B(CALC(**ONLY_NEW), "勞退新制"), "一次退休金")])
check("年資：2005-07-01 後到職不顯示舊制", None, lambda: B(CALC(**RET | {"hire_date": "2005-07-01"}), "勞基法舊制"))
BOTH = CALC(**RET, switch_date="2005-07-01", balance=1000000, paid_years=21, avg60=40000, ins_years=30)
check("年資：兩段都有，舊制只算到改選前（10 年 4 個月＝10.5 年）", [1050000, 1000000], lambda: [A(B(BOTH, "勞基法舊制"), "舊制"), A(B(BOTH, "勞退新制"), "一次退休金")])
check("三筆分開並寫明誰給付", ["勞保局給付", "雇主給付", "勞保局從個人專戶發給"], lambda: [b["payer"] for b in BOTH["blocks"]])
NOT_YET = CALC(born_roc=70, age=50, hire_date="2004-01-01", retire_date="2031-06-30", switch_date="2005-07-01", avg_wage=50000, balance=500000, avg60=40000, ins_years=20)
check("不符合條件（50 歲）：年金與專戶不給金額", [[], []], lambda: [B(NOT_YET, "勞保老年")["amounts"], B(NOT_YET, "勞退新制")["amounts"]])
check("不符合條件：說明原因", True, lambda: all(B(NOT_YET, t)["reasons"] for t in ("勞保老年", "勞退新制")))
check("舊制：14 年 55 歲不符合退休條件", [[], True], lambda: (lambda b: [b["amounts"], "還沒符合退休條件" in b["reasons"][0]])(
    B(CALC(born_roc=50, age=55, hire_date="2003-01-01", retire_date="2016-12-30", avg_wage=40000), "勞基法舊制")))
check("舊制：滿半年算 1 年、不滿半年算半年", [160000, 120000], lambda: [A(B(CALC(born_roc=50, age=65, hire_date=h, retire_date="2026-11-30", switch_date="2005-07-01", avg_wage=40000), "勞基法舊制"), "舊制") for h in ("2004-01-01", "2004-01-02")])
PEN = lambda **d: A(B(CALC(**{"born_roc": 55, "avg60": 40000, "ins_years": 20} | d), "勞保老年"), "老年年金")
check("老年年金：59 歲太早不給金額，60 歲減 20%，65 歲足額", [None, 9920, 12400], lambda: [PEN(age=a) for a in (59, 60, 65)])
# 勞工保險條例施行細則第 79 條：延後從「符合請領條件」的次月起算，離職退保後沒有繼續加保也一樣
check("老年年金：60 歲前已滿 15 年，之後沒再加保，延後 5 年增 20%", [9300, 11160], lambda: [PEN(age=a, ins_years=15) for a in (65, 70)])
check("老年年金：60 歲前已滿 15 年，60 歲後又加保 6 個月，67 歲領延後 2 年", 10379, lambda: PEN(age=67, ins_years=15, ins_after_months=6))
check("老年年金：60 歲後才滿 15 年，延後最少從滿 15 年起算", 9802, lambda: PEN(age=67, ins_years=14, ins_after_years=1, ins_after_months=6))
check("老年一次金：年資不到 15 年", [None, 400000], lambda: [PEN(age=65, ins_years=10), A(B(CALC(born_roc=55, age=65, avg60=40000, ins_years=10), "勞保老年"), "老年一次金")])
check("勞保費：2026 年", [1002, 3509], lambda: [x["amount"] for x in CALC(kind="premium", salary=40000)["blocks"][0]["amounts"]])
check("勞保費：2027 年用新分級表和新費率", "2027-01-01", lambda: CALC(kind="premium", salary=30000, as_of="2027-01-01")["blocks"][0]["data_date"])
# 就業保險投保薪資分級表，勞動部 2026-12-30 勞動保1字第1150102990號令，2027-01-01 生效
PRE = lambda **d: [x["amount"] for x in CALC(kind="premium", **d)["blocks"][0]["amounts"]]
check("勞保費：2027 年起勞保和就保各用自己的分級表（45,800、47,000、50,000 元）", [[1191, 4168], [1195, 4184], [1200, 4201]], lambda: [PRE(salary=w, as_of="2027-01-01") for w in (45800, 47000, 50000)])
check("勞保費：2026 年就保上限還是 45,800 元；沒參加就保的不受影響", [True, [1099, 3847]], lambda: [PRE(salary=50000, as_of="2026-12-31") == PRE(salary=45800, as_of="2026-12-31"), PRE(salary=50000, as_of="2027-01-01", employment_insurance=False)])
check("日期：2028 年沒有官方資料就不算", True, lambda: "不能算" in ERR(kind="premium", salary=30000, as_of="2028-01-01"))
check("日期：月退休金利率過了檢討日就不沿用", [None, True], lambda: (lambda b: [A(b, "月退休金"), "沒有官方資料" in "".join(b["reasons"])])(
    B(CALC(**ONLY_NEW, as_of="2027-03-01"), "勞退新制")))
check("每筆金額都標「僅供參考」", {"僅供參考"}, lambda: {x["note"] for b in BOTH["blocks"] for x in b["amounts"]})
check("每筆都有條號和資料日期", True, lambda: all(b["basis"] and b["data_date"] and b["authority"] for b in BOTH["blocks"]))
check("輸入錯誤說明原因", [True, True], lambda: ["要填數字" in ERR(kind="premium", salary="abc"), "要在" in ERR(kind="premium", salary="NaN")])
check("試算模組不連網、不寫檔", [], lambda: re.findall(r"import (?:socket|urllib|http|requests)|\.write|INSERT|UPDATE|mode=rw", Path(retire_calc.__file__).read_text()))

print(f"\n{sum(results)}/{len(results)} 通過")
sys.exit(0 if all(results) else 1)
