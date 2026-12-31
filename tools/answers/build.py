"""把 data/answers/answers_*.py 檢查後，產生 data/answers/answers.json 和 docs/ANSWERS.md。

用法：python tools/answers/build.py          只做本機檢查並產生檔案
      python tools/answers/build.py --links  另外連網檢查每個官網連結和條號
有任何一項不過就回傳 1。結果寫到 outputs/evidence/s2_checks.md。
"""
import ast
import html
import json
import operator
import re
import runpy
import sqlite3
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import retire_calc as rc  # noqa: E402

DATE = "2026-12-26"
CATS = {"A": "離職和失業", "B": "生病和受傷", "C": "生小孩和育嬰", "D": "退休", "E": "日常"}
GAZETTE = "https://gazette.nat.gov.tw/egFront/detail.do?metaid=170336&log=detailLog"
# 2027 新條文，全國法規資料庫的單條頁還是舊版，改連行政院公報
NEW_2027 = {("性別平等工作法施行細則", "6"): "https://gazette.nat.gov.tw/egFront/detail.do?metaid=170329&log=detailLog", ("性別平等工作法施行細則", "7"): "https://gazette.nat.gov.tw/egFront/detail.do?metaid=170329&log=detailLog",
            ("就業保險法施行細則", "19-5"): "https://gazette.nat.gov.tw/egFront/detail.do?metaid=170332&log=detailLog", ("就業保險法施行細則", "19-3"): "https://gazette.nat.gov.tw/egFront/detail.do?metaid=170332&log=detailLog"}
# data/law_source 沒收的兩部法規
EXTRA = {"勞動基準法施行細則": "N0030002", "勞工職業災害保險職業傷病審查準則": "N0050008"}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def calc(expr):
    def go(n):
        if isinstance(n, ast.BinOp):
            return OPS[type(n.op)](go(n.left), go(n.right))
        return Decimal(ast.get_source_segment(expr, n))
    return int(go(ast.parse(expr, mode="eval").body).quantize(Decimal(1), ROUND_HALF_UP))


def fetch(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return getattr(e, "code", 0) or str(e), ""


def main():
    links = "--links" in sys.argv
    fails, notes = [], []
    raw = {}
    for f in sorted((ROOT / "data/answers").glob("answers_*.py")):
        raw.update(runpy.run_path(str(f))["ANSWERS"])
    titles = dict(re.findall(r"^\| ([A-E]\d\d) \| (.+?) \|", (ROOT / "docs/S1_QUESTIONS.md").read_text(), re.M))
    if sorted(raw) != sorted(titles) or len(raw) != 50:
        fails.append(f"題號和 S1 清單不一致：{sorted(set(raw) ^ set(titles))}")

    src = {}
    for f in (ROOT / "data/law_source").glob("*.json"):
        d = json.loads(f.read_text())
        src[d["law_name"]] = d
    conn = sqlite3.connect(ROOT / "db/labor_law.db")
    known = {(a, b) for a, b in conn.execute("select law_name, article_no from law_article")}
    out, urls, n_calc = [], {}, 0
    for qid in sorted(raw):
        a = raw[qid]
        if not (a["s"] and a["c"] and a["h"] and a["law"]):
            fails.append(f"{qid} 五項內容不齊")
        body = "\n".join([a["s"], *a["c"], *a.get("n", []), *a["h"]])
        for ref in re.findall(r"(?<![A-Za-z0-9])[A-E]\d\d(?!\d)", body):
            if ref not in raw or ref == qid:
                fails.append(f"{qid} 引用不存在或指向自己的題號 {ref}")
        if re.search("目前|明年|今年", body):
            fails.append(f"{qid} 用了「目前」「今年」「明年」，跨年就會說錯，要寫日期")
        if re.search("草案", body):
            fails.append(f"{qid} 提到草案")
        for expr, want in a.get("calc", []):
            n_calc += 1
            if calc(expr) != want:
                fails.append(f"{qid} 算例 {expr} 應為 {calc(expr)}，寫成 {want}")
            if f"{want:,}" not in body:
                fails.append(f"{qid} 算例結果 {want:,} 沒有出現在答案裡")
        laws = []
        for name, arts in a["law"]:
            for no in arts.split("、"):
                pcode = EXTRA.get(name) or src[name]["pcode"]
                if name not in EXTRA and (name, f"第{no}條") not in known and no not in src[name]["articles"] and f"第{no}條" not in src[name]["articles"]:
                    fails.append(f"{qid} 找不到 {name} 第 {no} 條")
                url = f"https://law.moj.gov.tw/LawClass/LawSingle.aspx?pcode={pcode}&flno={no}" if pcode else GAZETTE
                url = NEW_2027.get((name, no), url)
                laws.append({"law": name, "article": no, "url": url})
                urls.setdefault(url, set()).add(qid)
        web = []
        for w in a["web"]:
            title, url = ("", f"https://www.bli.gov.tw/{w}.html") if isinstance(w, str) else w
            web.append({"title": title, "url": url})
            urls.setdefault(url, set()).add(qid)
        out.append({"id": qid, "category": CATS[qid[0]], "question": titles.get(qid, ""), "summary": a["s"], "conditions": a["c"],
                    "changes_2027": a.get("n", []), "how": a["h"], "laws": laws, "links": web, "data_date": DATE})

    # 和資料庫的官方金額比對
    text = {o["id"]: json.dumps(o, ensure_ascii=False) for o in out}
    amount = {(i, d): v for i, v, d in conn.execute("select item, amount, effective_date from legal_amount")}
    for (item, day), v in amount.items():
        if item.startswith("最低工資-"):
            if v not in text["E08"]:
                fails.append(f"E08 沒有 {day} 的 {item} {v}")
    for table, want, qs in (("勞工保險投保薪資分級表", "45,800", ["D02", "E02"]), ("就業保險投保薪資分級表", "50,600", ["A09", "C07", "E02"]),
                            ("勞工職業災害保險投保薪資分級表", "72,800", ["E02"]), ("勞工退休金月提繳分級表", "150,000", ["E02"])):
        top = conn.execute("select max(amount) from grade_table where table_name=? and effective_date=(select max(effective_date) from grade_table where table_name=?)", (table, table)).fetchone()[0]
        if f"{top:,}" != want or any(want not in text[q] for q in qs):
            fails.append(f"{table} 最高級 {top:,} 和答案不一致")
    # 和 retire_calc 比對
    for name, data, want in CALC_CASES:
        r = json.dumps(rc.calculate(data), ensure_ascii=False)
        nums = {int(x) for x in re.findall(r'"amount": (\d+)', r)}
        if want not in nums:
            fails.append(f"試算比對 {name}：答案 {want:,}，試算 {sorted(nums)}")
        else:
            notes.append(f"試算比對 {name}：{want:,} 元一致")

    if links:
        def check(url):
            for _ in range(3):
                st, page = fetch(url)
                if st == 200:
                    break
            return url, st, page
        with ThreadPoolExecutor(12) as ex:
            for url, st, page in ex.map(check, sorted(urls)):
                ok = st == 200 and len(page) > 1500
                m = re.search(r"pcode=(\w+)&flno=([\d-]+)", url)
                if ok and m:
                    ok = re.search(rf"第\s*{m[2]}\s*條", html.unescape(page)) is not None
                if not ok:
                    fails.append(f"連結打不開或找不到條文（{st}）：{url} 用在 {sorted(urls[url])}")
                for o in out:
                    for w in o["links"]:
                        if w["url"] == url:
                            t = re.search(r'<meta[^>]+(?:property="og:title"|name="DC\.Title")[^>]+content="([^"]+)"', page) or re.search(r"<title>([^<]+)", page)
                            upd = re.search(r"最後更新日期[：:]\s*(\d{4}-\d\d-\d\d)", re.sub(r"<[^>]+>", "", page))
                            w["title"] = w["title"] or re.sub(r"\s+", " ", html.unescape(t[1])).strip().replace("勞動部勞工保險局全球資訊網-", "") if t else w["title"]
                            w["page_updated"] = upd[1] if upd else ""
        notes.append(f"連結：{len(urls)} 個不同網址，全部重新開過")
    else:
        old = ROOT / "data/answers/answers.json"
        if old.exists():
            keep = {w["url"]: w for o in json.loads(old.read_text()) for w in o["links"]}
            for o in out:
                o["links"] = [dict(keep.get(w["url"], w), **({"title": w["title"]} if w["title"] else {})) for w in o["links"]]

    (ROOT / "data/answers/answers.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    (ROOT / "docs/ANSWERS.md").write_text(render(out))
    rep = ["# S2 自動檢查結果", "", f"- 執行日期：{date.today()}；答案資料日期：{DATE}；{'含' if links else '不含'}連網檢查",
           f"- 題數：{len(out)}；有 2027 新舊制說明：{sum(bool(o['changes_2027']) for o in out)}；條號引用：{sum(len(o['laws']) for o in out)}；官網頁引用：{sum(len(o['links']) for o in out)}",
           f"- 算例重算：{n_calc} 個", *[f"- {n}" for n in notes], "", "## 沒過的項目" if fails else "## 沒過的項目：無", *[f"- {f}" for f in fails]]
    (ROOT / "outputs/evidence/s2_checks.md").write_text("\n".join(rep) + "\n")
    print("\n".join(rep))
    return 1 if fails else 0


def render(out):
    L = ["# 勞保標準答案庫：50 題", "", f"資料日期：{DATE}。僅供參考，以勞保局核定和主管機關的說明為準。",
         "由 `tools/answers/build.py` 產生，不要直接改這個檔案。", ""]
    for c, name in CATS.items():
        L += [f"- **{c} {name}**：" + "、".join(f"[{o['id']}](#{o['id'].lower()})" for o in out if o["id"][0] == c)]
    for c, name in CATS.items():
        L += ["", f"## {c} {name}"]
        for o in (o for o in out if o["id"][0] == c):
            L += ["", f'<a id="{o["id"].lower()}"></a>', f"### {o['id']} {o['question']}", "", f"**{o['summary']}**", "", "條件和例外", *[f"- {x}" for x in o["conditions"]]]
            if o["changes_2027"]:
                L += ["", "新舊制差別", *[f"- {x}" for x in o["changes_2027"]]]
            L += ["", "準備什麼、去哪辦", *[f"- {x}" for x in o["how"]], "", "依據"]
            by = {}
            for x in o["laws"]:
                by.setdefault(x["law"], []).append(f"[第 {x['article']} 條]({x['url']})")
            L += [f"- {k}：" + "、".join(v) for k, v in by.items()]
            L += [f"- 官網：[{w['title'] or w['url']}]({w['url']})" for w in o["links"]]
            L += ["", f"資料日期：{o['data_date']}"]
    return "\n".join(L) + "\n"


_OLD = {"kind": "retire", "as_of": "2027-01-01", "born_roc": 52, "avg60": 40100, "ins_years": 30, "avg36": 40100, "before_2009": True}
CALC_CASES = [
    ("D02 老年年金 65 歲", {**_OLD, "age": 65}, 18647),
    ("D03 提前 5 年", {**_OLD, "age": 60}, 14917),
    ("D03 延後 5 年", {**_OLD, "age": 70}, 22376),
    ("D04 一次請領", {**_OLD, "age": 65}, 1804500),
    ("D08 舊制 20 年", {"kind": "retire", "as_of": "2027-01-01", "age": 60, "hire_date": "1985-07-01", "switch_date": "2005-07-01",
                     "retire_date": "2027-01-01", "avg_wage": 50000}, 1750000),
]
if __name__ == "__main__":
    sys.exit(main())
