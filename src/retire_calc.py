"""試算：勞保費、勞保老年給付、勞基法舊制退休金、勞退新制個人專戶。

全部由程式計算，不經過模型、不連網、不儲存輸入。費率和分級表讀本機資料庫；結果僅供參考，以勞保局核定為準。
公式依據：勞工保險條例第 13、15、19、58、58-1、58-2、59 條，就業保險法第 41 條，
勞動基準法第 53～55 條，勞工退休金條例第 11、14、23、24 條。
老年給付公式的寫法參考 supra126/taiwan-payroll（MIT License, Copyright (c) 2026 supra126）。
"""
from __future__ import annotations

import sqlite3
from calendar import monthrange
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal as D
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent.parent / "db" / "labor_law.db"
NOTE = "僅供參考"
AUTHORITY = "以勞保局核定為準"

# 月退休金的平均餘命與利率：勞保局試算頁現行公告值（頁面更新日 2026-08-07），至少每 3 年檢討一次
ANNUITY_RATE = D("0.011473")
ANNUITY_DATE = "2026-08-07"
ANNUITY_UNTIL = "2027-02-28"  # 現行值自 2024-03-01 起用，滿 3 年要檢討；之後沒有新公告就不換算
NEW_SYSTEM = date(2005, 7, 1)  # 勞退新制施行日
EMPLOYMENT_TABLE_FROM = "2027-01-01"  # 勞動部 2026-12-30 勞動保1字第1150102990號令
LAST_DATE = "2027-12-31"  # 2028 年的最低工資和分級表還沒公告
LIFE = dict(zip(range(60, 86), (23, 23, 22, 21, 20, 19, 19, 18, 17, 16, 16, 15, 14, 13, 13, 12, 11, 11, 10, 9, 9, 8, 8, 7, 6, 6)))


def half_up(x: D) -> int:
    return int(x.quantize(D(1), ROUND_HALF_UP))


def money(label: str, amount: int, detail: str = "", unit: str = "元") -> dict[str, Any]:
    return {"label": label, "amount": amount, "unit": unit, "detail": detail, "note": NOTE}


def block(title: str, payer: str, basis: str, data_date: str) -> dict[str, Any]:
    return {"title": title, "payer": payer, "basis": basis, "data_date": data_date, "authority": AUTHORITY,
            "amounts": [], "reasons": [], "notes": []}


def number(data: dict, key: str, name: str, low: float = 0, high: float = 10_000_000, default: Any = None) -> D:
    raw = data.get(key)
    if raw in (None, ""):
        if default is None:
            raise ValueError(f"請填寫「{name}」")
        raw = default
    try:
        value = D(str(raw).replace(",", ""))
    except ArithmeticError:
        raise ValueError(f"「{name}」要填數字") from None
    if not value.is_finite() or not low <= value <= high:
        raise ValueError(f"「{name}」要在 {low:,} 到 {high:,} 之間")
    return value


def whole(data: dict, key: str, name: str, low: int = 0, high: int = 10_000_000, default: Any = None) -> int:
    value = number(data, key, name, low, high, default)
    if value != int(value):
        raise ValueError(f"「{name}」要填整數")
    return int(value)


def grade(conn: sqlite3.Connection, table: str, salary: D, as_of: str) -> tuple[int, str, str]:
    """依薪資查分級表，回傳（級距金額, 施行日, 公文字號）。當天沒有官方分級表就不算。"""
    row = conn.execute(
        "SELECT amount, effective_date, doc_no FROM grade_table WHERE table_name=? AND effective_date<=?"
        " AND (effective_to IS NULL OR effective_to='' OR effective_to>=?) AND (high IS NULL OR high>=?) ORDER BY amount LIMIT 1",
        (table, as_of, as_of, float(salary))).fetchone()
    if not row:
        raise ValueError(f"{as_of} 沒有官方「{table}」資料，不能算")
    return row


def ordinary_rate(conn: sqlite3.Connection, as_of: str) -> tuple[D, str]:
    """勞保普通事故保險費率，已扣掉就保 1%。勞保局試算頁對沒參加就保的人也用這個費率（2026-12-26 核對）。"""
    row = conn.execute("SELECT amount, effective_date FROM legal_amount WHERE item LIKE '勞工保險普通事故保險費率（有參加%'"
                       " AND effective_date<=? ORDER BY effective_date DESC LIMIT 1", (as_of,)).fetchone()
    if not row:
        raise ValueError(f"{as_of} 沒有官方勞保費率資料，不能算")
    return D(row[0].rstrip("%")) / 100, row[1]


def premium(conn: sqlite3.Connection, data: dict) -> dict[str, Any]:
    as_of = data["as_of"]
    salary = number(data, "salary", "每月薪資", 1)
    insured, since, doc = grade(conn, "勞工保險投保薪資分級表", salary, as_of)
    rate, rate_date = ordinary_rate(conn, as_of)
    employment = bool(data.get("employment_insurance", True))
    out = block("勞保費（每月）", "勞工和雇主各自負擔", "勞工保險條例第 13、15 條；就業保險法第 9-1、41 條", max(since, rate_date))
    notes = [f"勞保分級表：{doc}，{since} 施行。"]
    # 就業保險從 2027-01-01 起有自己的分級表，之前準用勞保的
    ei = insured
    if employment and as_of >= EMPLOYMENT_TABLE_FROM:
        ei, ei_since, ei_doc = grade(conn, "就業保險投保薪資分級表", salary, as_of)
        notes.append(f"就業保險分級表：{ei_doc}，{ei_since} 施行。")
    # 勞保與就保分開四捨五入，再相加
    parts = [(insured, rate)] + ([(ei, D("0.01"))] if employment else [])
    pay = lambda share: sum(half_up(base * r * share) for base, r in parts)

    def how(share: str) -> str:
        if ei != insured:
            return f"勞保 {insured:,} 元 × {rate * 100:.1f}% × {share} ＋ 就保 {ei:,} 元 × 1.0% × {share}"
        return f"投保薪資 {insured:,} 元 × 費率 {sum(r for _, r in parts) * 100:.1f}%" + ("（勞保加就保 1%）" if employment else "（只有勞保）") + f" × {share}"

    out["amounts"] = [money("勞工負擔", pay(D("0.2")), how("20%")), money("雇主負擔", pay(D("0.7")), how("70%"))]
    out["notes"] = notes + ["一般受僱、整月在保的算法；不含職災保險和健保，也不適用部分工時的較低投保薪資等級。"]
    return out


def claim_age(born_roc: int) -> int:
    return min(max(born_roc - 46 + 60, 60), 65)


def old_age(data: dict) -> dict[str, Any]:
    born = whole(data, "born_roc", "出生年（民國）", 1, 130)
    age = whole(data, "age", "請領年齡", 45, 90) * 12 + whole(data, "age_months", "請領年齡的月數", 0, 11, 0)
    avg60 = number(data, "avg60", "最高 60 個月平均投保薪資", 1, 45800)
    before = whole(data, "ins_years", "60 歲前的勞保年資（年）", 0, 60) * 12 + whole(data, "ins_months", "60 歲前的勞保年資（月）", 0, 11, 0)
    after = whole(data, "ins_after_years", "60 歲後的勞保年資（年）", 0, 30, 0) * 12 + whole(data, "ins_after_months", "60 歲後的勞保年資（月）", 0, 11, 0)
    if after and age < 720:
        raise ValueError("請領時還沒滿 60 歲，不會有 60 歲後的年資")
    if after > max(age - 720, 0):
        raise ValueError("60 歲後的年資比滿 60 歲到請領的時間還長，請檢查")
    total, legal = before + after, claim_age(born) * 12
    out = block("勞保老年給付", "勞保局給付", "勞工保險條例第 19、58、58-1、58-2、59 條", "2009-01-01")
    # 延後從年齡和年資都符合的次月起算，到申請當月為止，之後有沒有再加保都一樣（勞工保險條例施行細則第 79 條）
    offset = max(-60, age - legal) if age < legal else min(60, age - legal)
    late = before < 180 <= total and offset > total - 180  # 60 歲後才滿 15 年，又沒問是哪個月滿的，先用最少的延後月數
    if late:
        offset = total - 180
    if total >= 180 and age >= legal - 60:
        factor = 1 + D(offset) / 12 * D("0.04")
        a = half_up((avg60 * total / 12 * D("0.00775") + 3000) * factor)
        b = half_up(avg60 * total / 12 * D("0.0155") * factor)
        adj = "" if not offset else f"，{'提前' if offset < 0 else '延後'} {abs(offset)} 個月，{'減' if offset < 0 else '增'}給 {abs(factor - 1) * 100:.2f}%"
        if late:
            out["notes"].append("60 歲後才滿 15 年年資：延後的月數從滿 15 年的次月起算。這裡假設加保到請領前，滿 15 年後有中斷的話，實際可能更多。")
        out["amounts"].append(money("老年年金（每月，兩式擇優）", max(a, b), f"平均投保薪資 {avg60:,} 元、年資 {total // 12} 年 {total % 12} 個月。第一式：平均 × 年資 × 0.775% + 3,000 ＝ {a:,} 元；第二式：平均 × 年資 × 1.55% ＝ {b:,} 元（都已計入增減給）{adj}", "元／月"))
    elif total >= 180:
        out["reasons"].append(f"老年年金：法定請領年齡是 {legal // 12} 歲，最多提前 5 年，要滿 {legal // 12 - 5} 歲才能請領。")
    elif age >= legal and total > 0:
        count = before + min(after, 60)
        out["amounts"].append(money("老年一次金", half_up(avg60 * count / 12), f"平均投保薪資 {avg60:,} 元 × {D(count) / 12:.2f} 個月（每滿 1 年發 1 個月，60 歲後最多算 5 年）"))
        out["reasons"].append("老年年金：年資未滿 15 年，不能按月領。有國民年金年資的人，可能可以併計，請洽勞保局。")
    else:
        out["reasons"].append(f"年資未滿 15 年，只能領老年一次金，而且要滿法定請領年齡 {legal // 12} 歲。")
    if data.get("before_2009"):
        woman, same = bool(data.get("female")), bool(data.get("same_unit_25"))
        ok = (total >= 12 and age >= (660 if woman else 720)) or (total >= 180 and age >= 660) or (total >= 300 and (age >= 600 or same))
        if ok:
            avg36 = number(data, "avg36", "退保前 3 年平均投保薪資", 1, 45800)
            first = min(before, 180) + 2 * max(before - 180, 0)
            # 60 歲前最高 45 個月；60 歲後的年資最多算 5 年，合併最高 50 個月。60 歲後的部分接著 60 歲前的年資累計
            extra = min(after, 60)
            tail = min(extra, max(180 - before, 0)) + 2 * (extra - min(extra, max(180 - before, 0)))
            months = min(min(first, 540) + tail, 600)
            out["amounts"].append(money("一次請領老年給付", half_up(avg36 * months / 12), f"平均投保薪資 {avg36:,} 元 × {D(months) / 12:.2f} 個月（前 15 年每年 1 個月，之後每年 2 個月）"))
            out["notes"].append("年金、一次金和一次請領只能選一種，核付後不能改。")
        else:
            out["reasons"].append("一次請領老年給付：年齡和年資還沒符合勞工保險條例第 58 條第 2 項任何一款。")
    out["notes"].append("從事危險、堅強體力等特殊工作的人另有規定，這裡沒有算。")
    out["notes"].append(f"民國 {born} 年出生，法定請領年齡 {legal // 12} 歲。請領前要先離職退保。")
    return out


def day(data: dict, key: str, name: str) -> date | None:
    raw = str(data.get(key) or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"「{name}」的日期格式不對") from None


def span(start: date, end: date) -> tuple[int, int, int]:
    """start 到 end 前一天是幾年、幾個月、幾天。"""
    months = (end.year - start.year) * 12 + end.month - start.month
    if end.day < start.day:
        months -= 1
    y, m = divmod(start.year * 12 + start.month - 1 + months, 12)
    mark = date(y, m + 1, min(start.day, monthrange(y, m + 1)[1]))
    return months // 12, months % 12, (end - mark).days


def old_system(data: dict) -> dict[str, Any] | None:
    """勞基法舊制退休金。沒填到職日，或 2005-07-01 以後才到職（沒有舊制年資）就回傳 None，不顯示這一筆。"""
    hired, switched = day(data, "hire_date", "到職日"), day(data, "switch_date", "改選新制的日期")
    if not hired or hired >= NEW_SYSTEM:
        return None
    retire = day(data, "retire_date", "預計退休日")
    if not retire:
        raise ValueError("請填寫「預計退休日」")
    if retire <= hired:
        raise ValueError("預計退休日要晚於到職日")
    if switched and not NEW_SYSTEM <= switched <= retire:
        raise ValueError("改選新制的日期要在 2005-07-01 到預計退休日之間")
    out = block("勞基法舊制退休金", "雇主給付", "勞動基準法第 53、54、55 條；勞工退休金條例第 11 條", "2024-08-02")
    out["authority"] = "以雇主依法核算、主管機關認定為準"
    age = whole(data, "age", "退休／請領年齡", 45, 90)
    if data.get("born_roc") and abs(retire.year - 1911 - whole(data, "born_roc", "出生年（民國）", 1, 130) - age) > 1:
        raise ValueError("退休／請領年齡和出生年、預計退休日對不起來，請檢查")
    after = retire + timedelta(days=1)  # 退休當天也算年資
    tenure = span(hired, after)[0]
    if not ((tenure >= 15 and age >= 55) or tenure >= 25 or (tenure >= 10 and age >= 60) or age >= 65):
        out["reasons"].append("還沒符合退休條件：同一雇主工作 15 年以上且滿 55 歲、25 年以上、10 年以上且滿 60 歲；或滿 65 歲由雇主強制退休。")
        return out
    wage = number(data, "avg_wage", "退休時的月平均工資", 1)
    y, m, d = span(hired, switched or after)
    years = D(y) + (1 if m >= 6 else D("0.5") if m or d else 0)
    bases = min(min(years, D(15)) * 2 + max(years - 15, D(0)), D(45))
    out["amounts"].append(money("舊制退休金（一次）", int((wage * bases).to_integral_value(ROUND_CEILING)),
                                f"舊制年資 {y} 年 {m} 個月 {d} 天，以 {years.normalize():f} 年計；{bases.normalize():f} 個基數 × 月平均工資 {wage:,} 元"))
    out["notes"].append("只算舊制年資，改選新制以後的年資不算在這裡。到職時公司還沒適用勞基法的人算法不同，請用勞動部的試算頁。")
    if tenure < 10:
        out["notes"].append("同一雇主年資未滿 10 年不能自請退休；這個金額是滿 65 歲由雇主強制退休時的算法。")
    return out


def monthly_pension(balance: D, age: int) -> tuple[int, int]:
    """個人專戶換算首期月退休金，回傳（每月金額, 發給年數）。公式同勞保局試算頁：期初發給、每月等額。"""
    n = LIFE[min(age, 85)]
    root = (1 + ANNUITY_RATE) ** (D(1) / 12)
    return half_up(balance * (root - 1) / ((1 - (1 + ANNUITY_RATE) ** -n) * root)), n


def new_system(conn: sqlite3.Connection, data: dict) -> dict[str, Any] | None:
    """勞退新制個人專戶。照勞動部試算表的做法，每年結算一次收益。"""
    balance = number(data, "balance", "個人專戶現有金額", 0, 100_000_000, 0)
    years = whole(data, "new_years", "還要提繳幾年", 0, 60, 0)
    if not balance and not years:
        return None
    out = block("勞退新制個人專戶", "勞保局從個人專戶發給", "勞工退休金條例第 14、23、24 條", ANNUITY_DATE)
    total = principal = balance
    if years:
        salary = number(data, "salary", "每月薪資", 1)
        rate = (6 + number(data, "self_rate", "自願提繳（%）", 0, 6, 0)) / 100
        gain = number(data, "return_rate", "預估年收益率（%）", 0, 20) / 100
        growth = number(data, "growth_rate", "預估薪資年成長率（%）", 0, 20, 0) / 100
        for i in range(years):
            wage, since, doc = grade(conn, "勞工退休金月提繳分級表", salary, data["as_of"])
            paid = half_up(wage * rate) * 12
            total = total * (1 + gain) + paid + wage * rate * D("5.5") * gain
            principal += paid
            salary += half_up(salary * growth)
        out["notes"].append(f"每年照 {since} 施行的月提繳分級表計算（{doc}）；收益率 {gain * 100:.2f}% 和薪資成長率 {growth * 100:.2f}% 是你填的假設，實際會不同。")
    balance_end = half_up(total)
    age = whole(data, "age", "請領年齡", 45, 90)
    if age < 60:
        out["reasons"].append("個人專戶要滿 60 歲才能請領，所以不列金額。")
        return out
    out["amounts"].append(money("一次退休金（預估）", balance_end, f"專戶累積金額，其中本金 {half_up(principal):,} 元"))
    joined = whole(data, "paid_years", "已提繳年資（年）", 0, 60, 0) + years
    if joined < 15:
        out["reasons"].append(f"月退休金：提繳年資 {joined} 年，未滿 15 年，只能一次領。")
    elif data["as_of"] > ANNUITY_UNTIL:
        out["reasons"].append(f"月退休金：{ANNUITY_UNTIL} 之後適用的平均餘命和利率還沒有官方資料，不能算。")
    else:
        month, n = monthly_pension(D(balance_end), age)
        out["amounts"].append(money("月退休金（預估，按季發）", month, f"以平均餘命 {n} 年、年利率 {ANNUITY_RATE * 100:.4f}% 換算；每季發 {month * 3:,} 元", "元／月"))
        out["notes"].append("一次退休金和月退休金只能選一種，核付後不能改。")
    return out


def calculate(data: dict, db_path: Path = DB_PATH) -> dict[str, Any]:
    """kind=premium 算勞保費；kind=retire 分開列出三筆退休給付。各筆獨立，一筆缺資料不影響其他筆。"""
    data = dict(data)
    data["as_of"] = str(data.get("as_of") or date.today().isoformat())
    try:
        as_of = date.fromisoformat(data["as_of"]).isoformat()
    except ValueError:
        raise ValueError("「計算基準日」格式要像 2027-01-01") from None
    if not "2026-01-01" <= as_of <= LAST_DATE:
        raise ValueError(f"只收錄 2026-01-01 到 {LAST_DATE} 的官方資料，{as_of} 不能算")
    data["as_of"] = as_of
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if data.get("kind") == "premium":
            blocks = [premium(conn, data)]
        else:
            blocks = []
            for title, payer, run in (("勞保老年給付", "勞保局給付", lambda: old_age(data)),
                                      ("勞基法舊制退休金", "雇主給付", lambda: old_system(data)),
                                      ("勞退新制個人專戶", "勞保局從個人專戶發給", lambda: new_system(conn, data))):
                try:
                    one = run()
                except ValueError as e:
                    one = block(title, payer, "", "") | {"reasons": [str(e)]}
                if one:
                    blocks.append(one)
    finally:
        conn.close()
    return {"as_of": as_of, "note": NOTE, "authority": AUTHORITY, "blocks": blocks}
