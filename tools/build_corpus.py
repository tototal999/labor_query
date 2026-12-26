"""由 data/topics/ 產生主題 memo（data/raw_md/）與種子檔（data/seed/）。

條文原文一律取自 data/law_source/（tools/law_fetch.py 抓的官方條文），人只寫「適用要點／常見誤區」。
要點有適用期間時，在行首標 [2027-01-01 起]、[至 2026-12-31] 或 [2026-08-01 至 2026-12-31]；
條文改過、但這一點沒變的，標 [新舊相同]。
執行：python tools/build_corpus.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from db_init import VALID_MARK, parse_mark, split_md  # noqa: E402
from rules import extract_articles  # noqa: E402

LAW_DIR = ROOT / "data/law_source"
TOPIC_DIR = ROOT / "data/topics"
MD_DIR = ROOT / "data/raw_md"
SEED_DIR = ROOT / "data/seed"

LAWS = {p.stem: json.loads(p.read_text(encoding="utf-8"))["versions"] for p in LAW_DIR.glob("*.json")}
NOTES = {(n["law_name"], n["article_no"]): n["note"] for n in json.loads((TOPIC_DIR / "notes.json").read_text(encoding="utf-8"))}


def refs(text: str, label: str) -> list[tuple[str, str]]:
    m = re.search(rf"(?m)^- {label}：(.+)$", text)
    if not m:
        return []
    out = []
    for group in m[1].split("；"):
        law, nos = group.strip().split(" ", 1)
        out += [(law, no.strip()) for no in nos.split("、")]
    return out


def mark(v: dict, multi: bool) -> str:
    if not multi:
        return ""
    if v["from"] and v["to"]:
        return f"[{v['from']} 至 {v['to']}] "
    return f"[至 {v['to']}] " if v["to"] else f"[{v['from']} 起] "


def when(v: dict) -> str:
    return f"施行日 {v['from']}" if v["from"] else f"{v['to']} 以前適用"


def in_force(versions: list[dict], start: str, end: str) -> str:
    """這段期間內有效的條文全文。"""
    return "\n".join(v["text"] for v in versions if (not end or v["from"] <= end) and (not v["to"] or v["to"] >= start))


def main() -> None:
    MD_DIR.mkdir(parents=True, exist_ok=True)
    SEED_DIR.mkdir(parents=True, exist_ok=True)
    articles: dict[tuple[str, str], list[dict]] = {}
    topics: list[dict] = []
    problems: list[str] = []
    unlisted: list[tuple[str, str, str]] = []  # 要點順帶提到、但沒列在該主題的條文

    for f in sorted(TOPIC_DIR.glob("LSA-*.md")):
        src = f.read_text(encoding="utf-8")
        title = re.search(r"^# (.+)", src)[1]
        quotes, related = refs(src, "條文"), refs(src, "關聯條文")
        body = src[src.index("## "):]
        extra = re.search(r"## 補充原文\n(.*?)(?=\n## )", body, re.S)
        rest = body[body.index("## 適用要點"):].rstrip()
        lines = [f"# {title}", "", f"- 來源編號：{f.stem}", "", "## 主要規則"]
        for law, no in quotes:
            versions = LAWS[law][no]
            for v in versions:
                multi = len(versions) > 1 or bool(v["to"]) or v["from"] > "2026-06-25"
                note = f"【注意】{NOTES[law, no]}" if (law, no) in NOTES else ""
                lines += [f"{mark(v, multi)}{law}第 {no} 條（{when(v)}）：「{v['text']}」{note}", ""]
        if extra:
            lines += [extra[1].strip(), ""]
        (MD_DIR / f.name).write_text("\n".join(lines) + "\n" + rest + "\n", encoding="utf-8")

        for law, no in quotes + related:
            articles[law, no] = LAWS[law][no]
            topics.append({"law_name": law, "article_no": f"第{no}條", "source_id": f.stem})
        listed = {(law, f"第{no}條") for law, no in quotes + related}
        for heading, unit in split_md(rest)[1]:
            start, end, text = parse_mark(unit)
            for law, art in extract_articles(text)[0]:
                if law not in LAWS:
                    continue
                if art[1:-1] not in LAWS[law]:
                    problems.append(f"{f.stem} 引用不存在的條號：{law}{art}")
                elif (law, art) not in listed:
                    unlisted.append((f.stem, law, art))
                elif not in_force(LAWS[law][art[1:-1]], start, end):
                    problems.append(f"{f.stem} 標示的期間沒有對應的條文版本：{unit[:40]}")
                elif not VALID_MARK.match(unit) and len(LAWS[law][art[1:-1]]) > 1:
                    problems.append(f"{f.stem} 這條有新舊兩版，要點沒標期間：{unit[:40]}")

    problems += [f"{sid} 提到的 {law}{art} 沒有任何主題收錄" for sid, law, art in dict.fromkeys(unlisted)
                 if (law, art[1:-1]) not in articles]
    rows = [{"law_name": law, "article_no": f"第{no}條", "article_text": v["text"], "promulgated": v["promulgated"],
             "effective_date": v["from"], "effective_to": v["to"], "note": NOTES.get((law, no), "")}
            for (law, no), versions in articles.items() for v in versions]
    for name, data in (("law_article", rows), ("article_topic", topics)):
        (SEED_DIR / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"主題 {len(list(TOPIC_DIR.glob('LSA-*.md')))} 份 | 條文 {len(articles)} 條、{len(rows)} 版 | 對應 {len(topics)} 筆")
    if problems:
        print("\n".join(["要修正："] + [f"  - {p}" for p in problems]))
        sys.exit(1)


if __name__ == "__main__":
    main()
