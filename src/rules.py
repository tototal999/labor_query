"""UI、評測、產題共用的前處理規則與出處核對。"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

from retrieval import LAW_ALIASES, LaborRetriever, cn_to_int

LEGAL_ADVICE_PATTERN = re.compile(
    r"(是否違法|是不是違法|有沒有違法|算不算違法|違不違法|違法嗎|合法嗎|合不合法|檢舉怎麼寫"
    # 只有問自己該不該、能不能提告或求償才攔；「員工提告後法院判…」這種情境敘述不攔
    r"|(我要|我想|可以|能不能|可否|可不可以|該不該|要不要|如何|怎麼|是否).{0,6}(提告|訴訟|告雇主|告公司|求償|民事賠償))"
)
AMOUNT_PATTERN = re.compile(r"(最低|基本)(工資|時薪|月薪|薪資|薪水)|(時薪|月薪|薪資|薪水)[^，。？]{0,4}(下限|最低|至少)")
TAG_PATTERN = re.compile(r"\[(LSA-\d+)\]")

LAW_NAMES_REGEX = "|".join(
    sorted(set(LAW_ALIASES.keys()) | set(LAW_ALIASES.values()), key=len, reverse=True)
)
# 同時涵蓋「第 84-1 條」「第 84 條之 1」「第八十四條之一」
ARTICLE_NO_REGEX = (
    r"第\s*[零一二三四五六七八九十百\d]+(?:\s*-\s*\d+)?\s*條"
    r"(?:\s*之\s*[零一二三四五六七八九十\d]+)?"
)
LAW_OR_ARTICLE_PATTERN = re.compile(
    rf"(?P<law>{LAW_NAMES_REGEX})(?P<rules>施行細則)?|(?P<art>{ARTICLE_NO_REGEX})"
    # 沒收錄的法名，只在後面緊接條號時才算，例如「民法第 487 條」
    rf"|(?P<other>[一-龥]{{1,16}}(?:法|條例|規則|辦法|細則))(?=[」\s]*{ARTICLE_NO_REGEX})"
)
OTHER_LAW_PREFIX = re.compile(r"^.*(依照|依據|根據|違反|適用|參照|依|及|與|或|和|按|是|的|在)(?=..)")
SAME_LAW = re.compile(r"(本|該|同|前|此|新|舊|母)(法|條例|規則|辦法|細則)$")
CN_NUM = "零一二兩三四五六七八九十百"
NUMBER_PATTERN = re.compile(rf"百分之([{CN_NUM}\d]+)|([{CN_NUM}\d]+)分之([{CN_NUM}\d]+)|(\d+/\d+|\d[\d,]*(?:\.\d+)?%?)|([{CN_NUM}]+)")


def extract_articles(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """回傳 ([(法規名, 條號)], [前面沒有法規名的條號])。後面的條號沿用最近一次的法規名。"""
    paired: list[tuple[str, str]] = []
    standalone: list[str] = []
    current_law = ""
    for m in LAW_OR_ARTICLE_PATTERN.finditer(text):
        if m["law"]:
            current_law = LAW_ALIASES.get(m["law"], m["law"]) + (m["rules"] or "")
            continue
        if m["other"]:
            known = re.search(rf"({LAW_NAMES_REGEX})(施行細則)?$", m["other"])
            if known:
                current_law = LAW_ALIASES.get(known[1], known[1]) + (known[2] or "")
            elif not SAME_LAW.search(m["other"]):  # 「同法」「該條例」沿用前面的法規
                current_law = OTHER_LAW_PREFIX.sub("", m["other"])
            continue
        art = LaborRetriever.normalize_article_no(m["art"])
        if current_law:
            paired.append((current_law, art))
        else:
            standalone.append(art)
    return list(dict.fromkeys(paired)), list(dict.fromkeys(standalone))


DATE_IN_QUESTION = re.compile(
    r"(?P<y>20\d\d|1[01]\d)\s*(?:年|[-/.](?=\d))\s*(?:(?P<m>\d{1,2})\s*(?:月|[-/.](?=\d)|(?!\d))\s*(?:(?P<d>\d{1,2})\s*[日號]?)?)?"
    r"|(?P<rel>今天|明天|後天|昨天|下週|下個?月|上個?月|明年|去年|今年)(?:(?P<rm>\d{1,2})月(?:(?P<rd>\d{1,2})[日號]?)?)?"
)
# 這些日期只是背景，不是決定適用哪一版的日期
BACKGROUND = re.compile(r"到職|入職|進公司|開始上班|受僱|任職|出生|生於|年次|懷孕|開始加保|投保到")


def question_date(question: str, today: str) -> str:
    """找出題目裡決定適用版本的日期；沒寫就用 today。

    「我 2024 年到職，明天離職」要用離職日。有好幾個日期時取最後一個非背景日期。
    """
    base = date.fromisoformat(today)
    found: list[str] = []
    for m in DATE_IN_QUESTION.finditer(question):
        left = re.split(r"[，。；？！,;?]", question[:m.start()])[-1]
        right = re.split(r"[，。；？！,;?]", question[m.end():])[0]
        if BACKGROUND.search(right[:12]) or (BACKGROUND.search(left[-8:]) and not re.search(r"離職|退休|分娩|請假|發生", right[:12])):
            continue
        day = None
        if m["rel"]:
            shift = {"今天": 0, "明天": 1, "後天": 2, "昨天": -1, "下週": 7}.get(m["rel"])
            if shift is not None:
                d = base + timedelta(days=shift)
            elif "月" in m["rel"]:
                n = base.year * 12 + base.month - 1 + (1 if m["rel"][0] == "下" else -1)
                d = date(n // 12, n % 12 + 1, 1)
            else:
                year = base.year + {"明年": 1, "去年": -1, "今年": 0}[m["rel"]]
                if m["rm"]:
                    y, mo, day = year, int(m["rm"]), int(m["rd"] or 1)
                    d = _safe_date(y, mo, day)
                else:
                    d = base if year == base.year else date(year, 1, 1) if year > base.year else date(year, 12, 31)
        else:
            year = int(m["y"]) + (1911 if int(m["y"]) < 1911 else 0)
            if m["m"]:
                d = _safe_date(year, int(m["m"]), int(m["d"] or 1))
            else:
                d = base if year == base.year else date(year, 1, 1) if year > base.year else date(year, 12, 31)
        if d:
            found.append(str(d))
    return found[-1] if found else today


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def numbers_in(text: str) -> set[str]:
    """抽出數字並統一寫法：十四→14、百分之六→6%、三分之一→1/3。條號與來源編號不算。"""
    text = re.sub(r"\s", "", unicodedata.normalize("NFKC", TAG_PATTERN.sub("", text)).replace("⁄", "/"))
    text = re.sub(ARTICLE_NO_REGEX + r"|第[零一二三四五六七八九十\d]+[項款目]|\d{4}-\d{2}-\d{2}|20\d\d年?", "", text)
    out: set[str] = set()
    for pct, den, num, arabic, cn in NUMBER_PATTERN.findall(text):
        if pct:
            out.add(cn_to_int(pct) + "%")
        elif den:
            out.add(f"{cn_to_int(num)}/{cn_to_int(den)}")
        elif arabic:
            out.add(arabic.replace(",", ""))
        elif cn not in ("一", "零"):  # 「一般」「一律」等用字太多，單獨的一不檢查
            out.add(cn_to_int(cn))
    return out


def add_missing_tags(answer: str, blocks: list[str]) -> str:
    """答案漏附來源時，用條號對回這次查到的原文；有任何條號對不到，就不補。"""
    if TAG_PATTERN.search(answer):
        return answer
    cited = extract_articles(answer)[0]
    tags: list[str] = []
    for pair in cited:
        source = next((TAG_PATTERN.search(b) or re.match(r"\[(LSA-\d+)", b) for b in blocks if pair in extract_articles(b)[0]), None)
        if not source:
            return answer
        tags.append(f"[{source[1]}]")
    return answer.rstrip() + "".join(dict.fromkeys(tags))


def check_answer(answer: str, blocks: list[str], valid_sources: set[str]) -> str:
    """回傳錯誤原因，通過則為空字串。來源與法規條號都必須出現在這次查到的原文。"""
    cited = TAG_PATTERN.findall(answer)
    if not cited:
        return "答案沒有附來源編號"
    bad = sorted(set(cited) - valid_sources)
    if bad:
        return f"來源不在這次查到的原文：{'、'.join(bad)}"
    pairs: set[tuple[str, str]] = set()
    for b in blocks:  # 逐段抽，避免法規名稱沿用到下一段
        pairs.update(extract_articles(b)[0])
    paired, standalone = extract_articles(answer)
    for law, art in paired:
        if (law, art) not in pairs:
            return f"條號不在這次查到的原文：{law}{art}"
    for art in standalone:
        if art not in {a for _, a in pairs}:
            return f"條號不在這次查到的原文：{art}"
    return ""


def unsupported_numbers(answer: str, question: str, blocks: list[str]) -> list[str]:
    """答案有、但原文和問題都沒有的數字。只記錄，不攔截。"""
    source = question + "\n" + "\n".join(blocks)
    return sorted(numbers_in(answer) - numbers_in(source) - ({"1"} if "一" in source else set()))  # numbers_in 不收單獨的「一」
