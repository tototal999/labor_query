"""對開著的勞保小助手做檢查：正式考題重跑一次對照、錯誤輸入、試算比對、每題標示。用法：python tools/check_app.py [port] [--speed-report]"""
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import retire_calc  # noqa: E402

URL = f"http://127.0.0.1:{sys.argv[1] if len(sys.argv) > 1 else 8782}"


def call(path, data=None):
    body = data if isinstance(data, bytes) else None if data is None else json.dumps(data).encode()
    return json.loads(urllib.request.urlopen(urllib.request.Request(URL + path, body), timeout=60).read())


bad = []


def check(name, ok, note=""):
    print("通過" if ok else "沒過", name, note)
    bad.extend([] if ok else [name])


# 1. 接到網頁後，選的題號要和直接問模型一樣（不是重新考試，只確認接線沒錯）。對照檔由 tools/match/check_typos.py 產生：
#    沒有錯字的 97 題和考試時相同，另外 3 題會先改正錯字
items = json.loads((ROOT / "outputs/evidence/s4_3/wiring.json").read_text(encoding="utf-8"))
secs, diff = [], []
for r in items:
    t = time.perf_counter()
    got = call("/api/ask", {"q": r["q"]})["id"]
    secs.append(time.perf_counter() - t)
    diff += [(r["q"], r["pred"], got)] if got != r["pred"] else []
check("100 題選的題號和對照檔相同", not diff, f"最慢 {max(secs):.2f} 秒 {diff}")
o = sorted(secs)
print(f"速度：第一次 {secs[0]:.2f} 秒，一般 {o[50]:.2f} 秒，95% 在 {o[94]:.2f} 秒內，最慢 {o[-1]:.2f} 秒，超過 2 秒 {sum(x > 2 for x in secs)} 次")
if "--speed-report" not in sys.argv:  # 安裝測試的雲端電腦比一般電腦慢，只記錄速度，不當成安裝失敗
    check("每次查詢 2 秒內", o[-1] <= 2)
# 2. 錯誤輸入
for name, d in {"空白": {"q": "  "}, "沒有問題": {}, "不是文字": {"q": 5}, "太長": {"q": "加班" * 101}, "不是 JSON": b"abc"}.items():
    check(f"提問擋下：{name}", "error" in call("/api/ask", d))
# 3. 試算和 retire_calc 一致，錯誤輸入會擋
good = [{"kind": "premium", "salary": s, "as_of": d, "employment_insurance": e} for s in ("29500", "40000", "80000") for d in ("2026-12-27", "2027-01-01") for e in (True, False)]
good += [{"kind": "retire", "born_roc": "51", "age": "65", "as_of": "2026-12-26", "avg60": "45800", "ins_years": "30", "before_2009": True, "avg36": "45800",
          "hire_date": "1997-01-01", "switch_date": "2005-07-01", "retire_date": "2027-06-30", "avg_wage": "50000",
          "balance": "900000", "paid_years": "21", "new_years": "1", "salary": "50000", "return_rate": "3"}]


def direct(d):
    try:
        return json.loads(json.dumps(retire_calc.calculate(d)))
    except ValueError as e:
        return {"error": str(e)}


check(f"試算 {len(good)} 組和 retire_calc 一致", all(call("/api/calc", d) == direct(d) for d in good) and all("error" not in direct(d) for d in good))
for v in ("-1", "abc", "", "nan", "inf", "1e99", "４萬", "99999999999", None, [], {}):
    check(f"試算擋下薪資 {v!r}", "error" in call("/api/calc", {"kind": "premium", "salary": v, "as_of": "2026-12-27"}))
check("退休金擋下 as_of=2030-01-01", "error" in call("/api/calc", {**good[-1], "as_of": "2030-01-01"}))
# 三筆退休給付各自獨立：填錯的那一筆不給金額並說原因
for k, v, n in (("born_roc", "-5", 0), ("ins_years", "-3", 0), ("avg60", "abc", 0), ("avg_wage", "-1", 1), ("retire_date", "2027-13-01", 1), ("balance", "-1", 2), ("return_rate", "nan", 2)):
    b = call("/api/calc", {**good[-1], k: v})["blocks"][n]
    check(f"退休金擋下 {k}={v}", not b["amounts"] and b["reasons"], b["reasons"][:1])
# 4. 其他網站不能叫這個程式做事
def status(path, data=None, **head):
    try:
        return urllib.request.urlopen(urllib.request.Request(URL + path, data, head), timeout=60).status
    except urllib.error.HTTPError as e:
        return e.code


ask = json.dumps({"q": "加班費"}).encode()
check("其他網站送來的提問會擋下", status("/api/ask", ask, Origin="https://example.com") == 403 and status("/api/ask", ask, Origin="null") == 403)
check("其他網站送來的試算會擋下", status("/api/calc", b"{}", Origin="https://example.com") == 403)
check("換成別的網址名稱連進來會擋下", status("/", Host="example.com:8782") == 403 and status("/api/answers", Host="example.com") == 403)
check("自己的網頁可以用", status("/api/ask", ask, Origin=URL) == 200 and status("/") == 200)
# 5. 每題內容和標示
ans = call("/api/answers")
page = urllib.request.urlopen(URL).read().decode()
check("50 題都有資料日期、來源", len(ans) == 50 and all(a["data_date"] and a["laws"] + a["links"] for a in ans))
check("網頁有版本號和回報連結", re.search(r"版本 v\d+\.\d+\.\d+", page) and "/labor_query/issues/new/choose" in page and "__VERSION__" not in page)
check("答案頁和頁尾都標僅供參考", page.count("僅供參考，以勞保局核定") >= 2)
print("全部通過" if not bad else f"沒過：{bad}")
sys.exit(bool(bad))
