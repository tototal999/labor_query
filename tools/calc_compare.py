"""把本機試算和官網試算逐筆比對，產生對照表。官網金額存在 outputs/evidence/p7_4/official_*.json（虛構案例）。"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from retire_calc import calculate  # noqa: E402

DIR = ROOT / "outputs" / "evidence" / "p7_4"


def roc(s: str) -> str:
    return f"{int(s[:3]) + 1911}-{s[3:5]}-{s[5:]}" if s else ""


def amount(data: dict, title: str, label: str) -> int:
    for b in calculate(data)["blocks"]:
        if b["title"].startswith(title):
            for a in b["amounts"]:
                if a["label"].startswith(label):
                    return a["amount"]
    raise AssertionError(f"沒有算出 {title}／{label}")


def rows() -> list[tuple]:
    out = []
    load = lambda n: json.loads((DIR / n).read_text())
    plain = lambda s: int("".join(c for c in str(s) if c.isdigit()))
    for k, v in load("official_bli.json").items():
        i, o = v["in"], v["out"]
        if k[0] == "A":
            d = dict(born_roc=i[0], age=i[1], age_months=i[2], avg36=i[3], avg60=i[4], ins_years=i[5], ins_months=i[6],
                     ins_after_years=i[7], ins_after_months=i[8], before_2009=True, as_of="2026-12-26")
            desc = f"民國 {i[0]} 年生，{i[1]} 歲 {i[2]} 個月請領，60 歲前 {i[5]} 年 {i[6]} 個月、後 {i[7]} 年 {i[8]} 個月，最高 60 個月平均 {i[4]:,}、前 3 年平均 {i[3]:,}"
            out.append((k, "勞保老年年金（擇優）", desc, max(plain(o["c1"]), plain(o["c2"])), amount(d, "勞保老年給付", "老年年金")))
            out.append((k, "勞保一次請領", "同上", plain(o["one"]), amount(d, "勞保老年給付", "一次請領")))
        else:
            d = dict(age=i[1], balance=i[0], paid_years=20, as_of="2026-12-26")
            out.append((k, "新制月退休金", f"專戶 {i[0]:,} 元，{i[1]} 歲請領", plain(o["m"]), amount(d, "勞退新制", "月退休金")))
    for k, v in load("official_mol.json").items():
        if k[0] != "B":
            continue
        i = v["in"]
        d = dict(born_roc=int(i[0][:3]), age=2026 - 1911 - int(i[0][:3]), hire_date=roc(i[1]), retire_date=roc(i[2]),
                 switch_date=roc(i[3]), avg_wage=i[4], as_of="2026-12-26")
        want = plain(v["out"]["res"].split("退休金合計")[1].split("元")[0])
        out.append((k, "舊制退休金", f"{roc(i[1])} 到職、{roc(i[2])} 退休、{roc(i[3]) or '沒有'}改選新制，月平均工資 {i[4]:,}", want, amount(d, "勞基法舊制", "舊制退休金")))
    for k, v in load("official_trial.json").items():
        a, z, sal, self_rate, gain, grow, old = v["in"]
        d = dict(age=z, balance=old, new_years=z - a, salary=sal, self_rate=self_rate, return_rate=gain, growth_rate=grow, as_of="2026-12-26")
        out.append((k, "新制專戶累積", f"{a}～{z} 歲提繳，月薪 {sal:,}，自提 {self_rate}%，收益 {gain}%，成長 {grow}%，現有 {old:,}", plain(v["out"]["annuity"]), amount(d, "勞退新制", "一次退休金")))
    for k, v in (load("official_premium.json") | load("official_premium2.json")).items():
        role, year, sal = v["in"]
        if role not in (1, 2):
            continue  # 職業工會、職訓學員只拿來核對費率
        who = v["out"].split("「個人」")
        d = dict(kind="premium", salary=sal, employment_insurance=role == 1, as_of=f"{year}-06-01")
        num = lambda t, name: plain(t.split(name)[1].split("\n")[0].split()[0]) if name in t else 0
        clean = [t.replace("\t", " ").replace(",", "") for t in who]
        pick = lambda t: num(t, "勞工保險費") + num(t, "就業保險費")
        desc = f"{year} 年，投保薪資 {sal:,}，{'有' if role == 1 else '沒有'}參加就保"
        out.append((k, "勞保費勞工負擔", desc, pick(clean[1]), amount(d, "勞保費", "勞工負擔")))
        out.append((k, "勞保費雇主負擔", desc, pick(clean[0]), amount(d, "勞保費", "雇主負擔")))
    return out


if __name__ == "__main__":
    table = rows()
    lines = ["# 本機試算與官網對照（虛構案例，2026-12-26 取得官網金額）", "",
             "標準：每筆相差 1% 以內，不取平均。官網截圖為同資料夾 `official_<案例>.png`。", "",
             "| 案例 | 項目 | 輸入 | EXPECTED（官網） | ACTUAL（本機） | 差額 | 百分比 | 結果 |", "|---|---|---|---:|---:|---:|---:|---|"]
    bad = 0
    for k, item, desc, want, got in table:
        pct = abs(got - want) / want * 100
        bad += pct > 1
        lines.append(f"| {k} | {item} | {desc} | {want:,} | {got:,} | {got - want:+,} | {pct:.3f}% | {'通過' if pct <= 1 else '超過 1%'} |")
    lines += ["", f"共 {len(table)} 筆，超過 1% 的 {bad} 筆，最大差 {max(abs(g - w) / w * 100 for *_, w, g in table):.3f}%。"]
    (DIR / "compare.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    sys.exit(bad > 0)
