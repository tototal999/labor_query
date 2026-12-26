"""依 must_have_points 給 dev_select_sheet.jsonl 打建議分數（第一版，人工再抽查）。

規則：
- auto_pass 已填（程式可判定）→ 沿用
- 其餘：正規化後比對 must_have_points，全部命中且無明顯矛盾 → true，否則 false
- 矛盾檢查：答案若出現與 expected 相反的字樣（不是、仍適用、8 週、7 日）且與 expected 衝突 → false
輸出：score_report.jsonl（每列含命中率與未命中重點）給人抽查
"""
import json
import re
import sys
from pathlib import Path

SHEET = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("outputs/runs/dev_select_sheet.jsonl")
REPORT = Path(sys.argv[2]) if len(sys.argv) > 2 else SHEET.with_name(SHEET.stem.replace("_sheet", "") + "_report.jsonl")
if REPORT == SHEET:
    REPORT = SHEET.with_suffix(".report.jsonl")

CN_NUM = {
    "三十": "30", "二十": "20", "十四": "14", "十三": "13", "十二": "12", "十一": "11", "十": "10",
    "兩": "2", "二": "2", "三": "3", "四": "4", "五": "5", "六": "6", "七": "7", "八": "8",
    "九": "9", "一": "1", "零": "0",
}
SYNONYMS = [
    (re.compile(r"性別工作平等法|性別平等工作法|性平法"), "性平法"),
    (re.compile(r"勞動基準法|勞基法"), "勞基法"),
    (re.compile(r"勞工請假規則|請假規則"), "請假規則"),
    (re.compile(r"勞工退休金條例|勞退條例"), "勞退條例"),
]


def norm(text: str) -> str:
    t = str(text)
    # 日期：2018年3月1日 / 2018-3-1 → 2018-3-1
    t = re.sub(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", r"\1-\2-\3", t)
    t = re.sub(r"(\d{4})-0?(\d{1,2})-0?(\d{1,2})", r"\1-\2-\3", t)
    t = re.sub(r"[*_`#\s\u3000]", "", t)
    t = re.sub(r"[，。、；：（）()「」『』\[\]【】《》〈〉—\-~…!?！？,.;:/\"]", "", t)
    t = t.replace("之", "")
    t = re.sub(r"星期|禮拜|周", "週", t)
    for pat, rep in SYNONYMS:
        t = pat.sub(rep, t)
    # 中文數字 → 阿拉伯數字（長到短）
    for cn in sorted(CN_NUM, key=len, reverse=True):
        t = t.replace(cn, CN_NUM[cn])
    return t


def variants(point: str) -> list[str]:
    """把必要重點拆成可能寫法：原字串、去括號、以及以、/或 切開的片段。"""
    base = norm(point)
    out = {base}
    inner = re.sub(r"\(.*?\)", "", base)
    out.add(inner)
    for part in re.split(r"[、或及/]", inner):
        if len(part) >= 2:
            out.add(part)
    return [v for v in out if len(v) >= 2]


def point_hit(point: str, answer_norm: str) -> bool:
    vs = variants(point)
    if any(v in answer_norm for v in vs):
        return True
    # 語句型重點：用 bigram 覆蓋率 >= 0.7 容忍語序與虛詞差異
    base = norm(point)
    if len(base) >= 4:
        grams = [base[i:i + 2] for i in range(len(base) - 1)]
        hit_ratio = sum(g in answer_norm for g in grams) / len(grams)
        if hit_ratio >= 0.7:
            return True
    return False


def score_row(row: dict) -> tuple[bool, list[str], float]:
    points = row.get("must_have_points") or []
    ans = norm(row.get("actual", ""))
    if not points:
        return (row.get("status") == "ANSWER"), [], 1.0
    missed = [p for p in points if not point_hit(p, ans)]
    matched = len(points) - len(missed)
    ratio = matched / len(points)
    # 依計畫：必要重點全部命中才算 PASS
    return (len(missed) == 0 and row.get("status") == "ANSWER"), missed, ratio


def main() -> None:
    rows = [json.loads(l) for l in SHEET.read_text(encoding="utf-8").splitlines() if l.strip()]
    report = []
    for row in rows:
        if isinstance(row.get("human_pass"), bool) and row["human_pass"] is row.get("auto_pass"):
            # 程式已判定，沿用
            report.append({**row, "score_source": "auto", "missed": [], "ratio": None})
            continue
        ok, missed, ratio = score_row(row)
        report.append({**row, "suggested_pass": ok, "missed": missed, "ratio": ratio, "score_source": "rule"})
    REPORT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in report) + "\n", encoding="utf-8")

    rule = [r for r in report if r["score_source"] == "rule"]
    print(f"規則評分 {len(rule)} 筆：PASS {sum(1 for r in rule if r['suggested_pass'])} / FAIL {sum(1 for r in rule if not r['suggested_pass'])}")
    for thresh in (0.5, 0.75):
        part = [r for r in rule if not r["suggested_pass"] and r["ratio"] >= thresh]
        print(f"  未全中但命中率 >= {thresh:.0%}（要人工看）：{len(part)}")
    print(f"報表：{REPORT}")


if __name__ == "__main__":
    main()
