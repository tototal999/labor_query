from __future__ import annotations

import re
import sqlite3
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from tokenizer import build_fts_or_query

DB_PATH = Path("db/labor_law.db")
LAW_ALIASES = {
    "勞基法": "勞動基準法",
    "請假規則": "勞工請假規則",
    "勞退條例": "勞工退休金條例",
    "性平法": "性別平等工作法",
    "性工法": "性別平等工作法",
    "勞保條例": "勞工保險條例",
    "就保法": "就業保險法",
    "災保法": "勞工職業災害保險及保護法",
    "職保法": "勞工職業災害保險及保護法",
    "職災保險法": "勞工職業災害保險及保護法",
    "職災保護法": "勞工職業災害保險及保護法",
    "最低工資法": "最低工資法",
    "育兒留職停薪辦法": "育兒留職停薪及育兒假實施辦法",
    "育嬰留職停薪實施辦法": "育嬰留職停薪實施辦法",
    "爭議審議辦法": "勞工保險爭議事項審議辦法",
}
ASK_WEIGHT = 0.5  # 口語問法的比重；規定本身是 1
CHANGE_WINDOW = 183  # 前後約 6 個月內有修法就要提醒
CN_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")}


def cn_to_int(text: str) -> str:
    """九百九十九以內的中文數字轉阿拉伯數字，已是阿拉伯數字則原樣傳回。"""
    if text.isdigit():
        return text
    total, digit = 0, 0
    for c in text.replace("兩", "二"):
        if c in "十百":
            total += (digit or 1) * (10 if c == "十" else 100)
            digit = 0
        else:
            digit = CN_DIGITS[c]
    return str(total + digit)


# 口語 → 法條用語，查詢時附加在問題後面
SYNONYMS = {
    "特休": "特別休假", "病假": "普通傷病假", "加班費": "延長工作時間工資", "加班": "延長工作時間",
    "資遣": "終止勞動契約 資遣費 另謀工作", "預告": "預告期間", "試用期": "試用期間", "兼職": "部分工時",
    "打工": "部分工時", "國定假日": "紀念日 節日 休假日", "補休": "補休時數", "謀職": "謀職假 另謀工作",
    "流產": "產假 妊娠", "陪產假": "陪產檢及陪產假", "週六": "休息日", "星期六": "休息日", "週日": "例假",
    "老闆": "雇主", "員工": "勞工", "開除": "終止契約", "月經": "生理假", "照顧": "家庭照顧假",
    "全勤": "全勤獎金", "考績": "不利處分", "責任制": "核定公告 責任制專業人員", "薪水": "工資",
    "失業": "失業給付 非自願離職", "等待期": "求職登記 推介就業 起算", "等幾天": "求職登記 起算", "提早領": "提前請領 減給", "早領": "提前請領 減給",
    "年領": "提前請領 延後請領", "晚領": "延後請領 增給", "勞保年金": "老年年金給付", "勞保退休": "老年給付", "勞退": "勞工退休金條例 勞工年滿 60 歲 請領退休金", "職訓": "職業訓練生活津貼",
    "育嬰": "育兒留職停薪", "育兒留停": "育兒留職停薪", "不服": "爭議審議 申請審議", "就服站": "公立就業服務機構", "裁員": "非自願離職 資遣", "孩子": "未成年子女 扶養眷屬", "小孩": "未成年子女 扶養眷屬", "多給": "加給",
}


class LaborRetriever:
    def __init__(self, db_path: Path = DB_PATH):
        self.conn = sqlite3.connect(db_path)
        self.conn.row_factory = sqlite3.Row

    def close(self) -> None:
        self.conn.close()

    @staticmethod
    def normalize_article_no(raw_no: str) -> str:
        """將 '24'、'第 84 條之 1'、'第八十四條之一' 正規化為 '第24條'、'第84-1條'。"""
        cleaned = re.sub(r"[\s第條]", "", unicodedata.normalize("NFKC", raw_no))
        parts = [cn_to_int(p) for p in re.split(r"[-之]", cleaned)]
        return f"第{'-'.join(parts)}條"

    def query_article(self, law_name: str, article_no: str, as_of: str | None = None) -> dict[str, Any] | None:
        """以法規名稱與條號查表，回傳 as_of（預設今天）當天有效的版本，並附主題編號。

        status：""＝有效；"pending"＝當天還沒施行；"later"＝查的日期早於收錄的版本，給的是後來的條文。
        """
        as_of = as_of or date.today().isoformat()
        law_name = LAW_ALIASES.get(law_name, law_name)
        norm_no = self.normalize_article_no(article_no)
        rows = [dict(r) for r in self.conn.execute(
            "SELECT law_name, article_no, article_text, promulgated, effective_date, effective_to, note "
            "FROM law_article WHERE law_name = ? AND article_no = ? ORDER BY effective_date",
            (law_name, norm_no),
        )]
        if not rows:
            return None
        started = [r for r in rows if r["effective_date"] <= as_of]
        hit = started[-1] if started else rows[0]
        status = "" if started else "pending" if hit["promulgated"] and as_of >= hit["promulgated"] else "later"
        topics = self.conn.execute(
            "SELECT source_id FROM article_topic WHERE law_name = ? AND article_no = ? ORDER BY source_id",
            (law_name, norm_no),
        ).fetchall()
        return hit | {"status": status, "source_ids": [t["source_id"] for t in topics]}

    def query_legal_amount(
        self, keyword: str = "最低工資", as_of: str | None = None
    ) -> list[dict[str, Any]]:
        """查指定日期（預設今天）有效的法定金額；next 是之後已公告的新金額。"""
        as_of = as_of or date.today().isoformat()
        rows = [dict(r) for r in self.conn.execute(
            "SELECT item, amount, effective_date, source_url, doc_no, source_id FROM legal_amount WHERE item LIKE ? ORDER BY item, effective_date",
            (f"%{keyword}%",),
        )]
        out = []
        for item in dict.fromkeys(r["item"] for r in rows):
            same = [r for r in rows if r["item"] == item]
            now = [r for r in same if r["effective_date"] <= as_of]
            if now:
                later = [r for r in same if r["effective_date"] > as_of]
                out.append(now[-1] | {"next": later[0] if later else None})
        return out

    def query_grade(self, table: str, salary: int, as_of: str) -> dict[str, Any] | None:
        """月薪屬於分級表的哪一級；回傳格式和 query_legal_amount 相同。"""
        r = self.conn.execute(
            "SELECT * FROM grade_table WHERE table_name LIKE ? AND low <= ? AND (high IS NULL OR high >= ?) "
            "AND effective_date <= ? AND (effective_to IS NULL OR effective_to >= ?)",
            (f"%{table}%", salary, salary, as_of, as_of)).fetchone()
        if not r:
            return None
        span = f"{r['low']:,} 元以上" if r["high"] is None else f"{r['high']:,} 元以下" if not r["low"] else f"{r['low']:,}～{r['high']:,} 元"
        return {"item": f"{r['table_name']}：月薪 {salary:,} 元", "amount": f"第 {r['grade']} 級（{span}），申報 {r['amount']:,} 元",
                "effective_date": r["effective_date"], "source_url": r["source_url"], "doc_no": r["doc_no"],
                "source_id": r["source_id"], "next": None}

    def lookup_numbers(self, question: str, as_of: str) -> list[dict[str, Any]]:
        """題目問到分級、費率、出生年對應年齡或物價調整時，直接查表。"""
        out: list[dict[str, Any]] = []
        if re.search(r"投保薪資|提繳|分級|哪一?級|第幾級", question):
            tables = [t for t, w in (("月提繳分級表", r"勞退|提繳|退休金"), ("職業災害保險投保薪資", r"災保|職災|職保"),
                                         ("勞工保險投保薪資", r"勞保|勞工保險|^(?!.*(災保|職災|職保)).*投保")) if re.search(w, question)]
            for m in re.finditer(r"(\d{1,3}(?:,\d{3})+|\d{4,6})\s*元?|(\d+(?:\.\d+)?)\s*萬", question):
                salary = int(m[1].replace(",", "")) if m[1] else round(float(m[2]) * 10000)
                if 2000 <= salary < 2100 and question[m.end():].startswith("年"):
                    continue
                out += [g for t in tables or ["勞工保險投保薪資", "月提繳分級表"] if (g := self.query_grade(t, salary, as_of))]
        if "費率" in question:
            out += self.query_legal_amount("就業保險費率" if re.search("就保|就業保險", question) and "勞保" not in question else "費率", as_of)
        if re.search("物價|調整", question) and "年金" in question:
            out += self.query_legal_amount("年金物價調整", as_of)
        if re.search("老年|勞保|退休", question) and re.search("幾歲|年齡|什麼時候|何時", question):
            ages = self.query_legal_amount("法定請領年齡", as_of)
            if m := re.search(r"(?:民國\s*)?(\d{2}|19\d\d)\s*年(?:次|出生|生)", question):
                year = int(m[1]) - (1911 if int(m[1]) > 1900 else 0)
                key = "46 年以前" if year <= 46 else "51 年以後" if year >= 51 else f"民國 {year} 年"
                ages = [a for a in ages if key in a["item"]]
            out += ages
        return out

    def changes(self, as_of: str, articles: list[tuple[str, str]], extract: Any, sources: set[str]) -> list[dict[str, str]]:
        """as_of 前後 6 個月內，這些條文在這些主題裡有沒有新舊規定交替。回傳要提醒的要點。

        extract 是抽條號的函式（rules.extract_articles），由呼叫端傳入，避免互相匯入。
        """
        base = date.fromisoformat(as_of)
        lo, hi = str(base - timedelta(days=CHANGE_WINDOW)), str(base + timedelta(days=CHANGE_WINDOW))
        out = []
        rows = self.conn.execute("SELECT source_id, content, valid_from, valid_to FROM topic_chunks "
                                 "WHERE heading = '適用要點' AND (valid_from != '' OR valid_to != '') ORDER BY chunk_id").fetchall()
        same = {r["content"] for r in rows if r["valid_from"] <= as_of and (not r["valid_to"] or as_of <= r["valid_to"])}
        for r in rows:
            if r["source_id"] not in sources or r["content"] in same:  # 新舊文字相同的不用提醒
                continue
            if not set(extract(r["content"])[0][:1]) & set(articles):  # 只看要點開頭那一條
                continue
            if as_of < r["valid_from"] <= hi:
                out.append({"kind": "future", "date": r["valid_from"], "text": r["content"], "source_id": r["source_id"]})
            elif lo <= r["valid_to"] < as_of:
                out.append({"kind": "past", "date": r["valid_to"], "text": r["content"], "source_id": r["source_id"]})
        return out

    def chunks_with(self, test: Any, limit: int = 3, as_of: str | None = None) -> list[dict[str, Any]]:
        """逐段檢查 memo，回傳符合條件、而且當天有效的段落。"""
        as_of = as_of or date.today().isoformat()
        rows = self.conn.execute(
            "SELECT chunk_id, source_id, title, heading, content, ask FROM topic_chunks "
            "WHERE valid_from <= ? AND (valid_to = '' OR valid_to >= ?) ORDER BY chunk_id", (as_of, as_of))
        return [dict(r) for r in rows if test(r["content"])][:limit]

    def search_memo(self, query: str, sources: int = 4, per_source: int = 3,
                    as_of: str | None = None) -> list[dict[str, Any]]:
        """只查當天有效的段落。先選最相關的主題（取各主題前 3 段分數合計），再從每個主題取最相關的幾段。"""
        as_of = as_of or date.today().isoformat()
        for alias, full in LAW_ALIASES.items():  # 「勞基法」只在少數段落出現，會把排序帶偏
            query = query.replace(alias, full)
        text = query + " " + " ".join(v for k, v in SYNONYMS.items() if k in query)
        fts_query = build_fts_or_query(text, max_terms=80)
        if not fts_query:
            return []
        rows = self.conn.execute(
            f"""
            SELECT c.chunk_id, c.source_id, c.title, c.heading, c.content, c.ask,
                   -bm25(topic_chunks_fts, 1.0, {ASK_WEIGHT}) AS score
            FROM topic_chunks_fts
            JOIN topic_chunks c ON c.chunk_id = topic_chunks_fts.rowid
            WHERE topic_chunks_fts MATCH ? AND c.valid_from <= ? AND (c.valid_to = '' OR c.valid_to >= ?)
            ORDER BY score DESC
            """,
            (fts_query, as_of, as_of),
        ).fetchall()
        by_source: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            by_source.setdefault(r["source_id"], []).append(dict(r))
        ranked = sorted(by_source.values(), key=lambda v: -sum(x["score"] for x in v[:3]))
        out = []
        for v in ranked[:sources]:  # 條文全文每個主題最多一段，名額留給整理過的要點
            first_text = next((c for c in v if c["heading"] == "主要規則"), None)
            out += [c for c in v if c["heading"] != "主要規則" or c is first_text][:per_source]
        return out


if __name__ == "__main__":
    retriever = LaborRetriever()
    print("條號查詢：", retriever.query_article("勞動基準法", "24"))
    print("金額查詢：", retriever.query_legal_amount("最低工資"))
    print("memo 查詢：", retriever.search_memo("星期六休息日加班前兩小時怎麼算"))
    retriever.close()
