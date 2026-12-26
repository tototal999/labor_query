"""把網頁和 50 題答案包成一個可以直接開的草稿檔。試算例子的結果由 src/retire_calc.py 算好放進去。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import retire_calc  # noqa: E402

SAMPLE = {
    "premium": {"salary": "40000", "as_of": "2026-12-26", "employment_insurance": True},
    "retire": {"born_roc": "51", "age": "65", "as_of": "2026-12-26", "avg60": "45800", "ins_years": "30", "before_2009": True, "avg36": "45800",
               "hire_date": "1997-01-01", "switch_date": "2005-07-01", "retire_date": "2027-06-30", "avg_wage": "50000",
               "balance": "900000", "paid_years": "21", "new_years": "1", "salary": "50000", "return_rate": "3"},
}
calc = {k: {"input": v, "result": retire_calc.calculate({"kind": k, **v})} for k, v in SAMPLE.items()}
answers = json.loads((ROOT / "data/answers/answers.json").read_text())
data = json.dumps({"answers": answers, "calc": calc}, ensure_ascii=False).replace("<", "\\u003c")
page = (ROOT / "src/answers_web/index.html").read_text()
assert page.count("<!--DRAFT-->") == 1
out = ROOT / "outputs/ui_draft/index.html"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(page.replace("<!--DRAFT-->", f"<script>window.DRAFT={data}</script>").replace("<title>勞保小助手</title>", "<title>勞保小助手畫面草稿</title>"))
for k, v in calc.items():
    print(k, [(b["title"], [(a["label"], a["amount"]) for a in b["amounts"]], b["reasons"]) for b in v["result"]["blocks"]])
print(out, out.stat().st_size)
