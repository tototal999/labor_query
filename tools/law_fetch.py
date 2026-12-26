"""從全國法規資料庫抓條文、沿革與前一版條文，輸出 data/law_source/<法規>.json
公報已發布、資料庫還沒更新的修正條文，放在 data/law_source/gazette/<法規>.txt，一併合併。
執行：python tools/law_fetch.py
"""
from __future__ import annotations

import html
import json
import re
import urllib.request
from datetime import date, timedelta
from pathlib import Path

LAWS = {
    "勞動基準法": "N0030001",
    "勞工請假規則": "N0030006",
    "性別平等工作法": "N0030014",
    "性別平等工作法施行細則": "N0030015",
    "勞工退休金條例": "N0030020",
    "勞工退休金條例施行細則": "N0030021",
    "最低工資法": "N0030028",
    "勞工保險條例": "N0050001",
    "勞工保險條例施行細則": "N0050002",
    "就業保險法": "N0050021",
    "就業保險法施行細則": "N0050022",
    "勞工保險爭議事項審議辦法": "N0050012",
    "勞工職業災害保險及保護法": "N0050031",
    "育嬰留職停薪實施辦法": "N0030018",
}
# 這天以後失效的舊條文要保留，讓「新制前」的問題查得到
KEEP_OLD_SINCE = "2026-06-25"
# 沿革寫「除第 X 條外」時，程式無法判斷，逐一列出：(法規, 條號) → 生效日
EFFECTIVE_OVERRIDE = {
    ("性別平等工作法", "12"): "2024-03-08", ("性別平等工作法", "13"): "2024-03-08", ("性別平等工作法", "13-1"): "2024-03-08",
    ("性別平等工作法", "34"): "2024-03-08", ("勞工退休金條例施行細則", "21"): "2026-08-01",
    ("勞工退休金條例施行細則", "38"): "2015-01-01",
} | {("性別平等工作法", no): "2024-03-08" for no in ("32-1", "32-2", "32-3", "38-1", "38-2", "38-3")}
# 整次修正另定施行日：(法規, 公布日) → 生效日
EFFECTIVE_BY_DATE = {("勞工保險條例", "2008-08-13"): "2009-01-01"}
OUT_DIR = Path("data/law_source")
CN = {c: i for i, c in enumerate("零一二三四五六七八九")}


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")


def cn_num(s: str) -> int:
    s = s.replace(" ", "")
    if s.isdigit():
        return int(s)
    total = 0
    if "百" in s:
        a, _, s = s.partition("百")
        total += (CN.get(a, 1) if a else 1) * 100
    if "十" in s:
        a, _, s = s.partition("十")
        total += (CN.get(a, 1) if a else 1) * 10
    s = s.lstrip("零")
    if s:
        total += CN.get(s[-1], 0)
    return total


def parse_articles(page: str) -> dict[str, str]:
    """每個 <div class="row"> 是一個條號；抓出 name="24" 與其 line-* 內文。"""
    arts: dict[str, str] = {}
    for row in page.split('<div class="row">')[1:]:
        m = re.search(r'name="(\d+(?:-\d+)?)">第\s*(\d+)(?:\s*條)?', row)
        if not m:
            continue
        body = re.findall(r'<div class="line-[\d\s]*[^"]*">(.*?)</div>', row, flags=re.S)
        text = "".join(html.unescape(re.sub(r"<[^>]+>", "", b)).strip() for b in body)
        arts[m.group(1)] = re.sub(r"\s+", " ", text).strip()
    return arts


def roc_date(text: str) -> str:
    m = re.search(r"(?:民國)?([^年民國]+)年([^月]+)月([^日]+)日", text)
    return f"{cn_num(m[1]) + 1911:04d}-{cn_num(m[2]):02d}-{cn_num(m[3]):02d}"


def expand(spec: str) -> list[str]:
    """「2、15～17、9-1」→ 每個條號"""
    out: list[str] = []
    for part in spec.split("、"):
        a, _, b = part.partition("～")
        if not b:
            out.append(a)
        elif "-" in a and a.split("-")[0] == b.split("-")[0]:
            head, x = a.split("-")
            out += [f"{head}-{i}" for i in range(int(x), int(b.split("-")[1]) + 1)]
        else:  # 「14～20-1」：中間的「之幾」條看不出來，只列得出頭尾
            out += [a, *(str(i) for i in range(int(a.split("-")[0]) + 1, int(b.split("-")[0]) + 1)), b]
    return out


def parse_history(page: str) -> dict[str, dict[str, str]]:
    """{條號: {"promulgated": 公布日, "effective": 生效日}}，同一條取最新一次；"*" 是最近一次全文發布。

    沒寫施行日的，依中央法規標準法第 13 條，自公布日起算第 3 日生效。
    """
    body = re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", page)))
    per: dict[str, dict[str, str]] = {}
    for entry in re.split(r"(?<!\d)(?=\d{1,2}\.中華民國)", body)[1:]:  # 新的在前
        entry = entry.split(":::")[0]
        promulgated = roc_date(entry)
        eff = re.search(r"(?:定自|並自|自)(?:中華民國)?([一二三四五六七八九十百零]+年[一二三四五六七八九十]+月[一二三四五六七八九十]+日)(?:起)?施行", entry)
        effective = roc_date(eff[1]) if eff and "除第" not in entry else str(date.fromisoformat(promulgated) + timedelta(days=2))
        info = {"promulgated": promulgated, "effective": effective}
        for spec in re.findall(r"(?:修正|增訂|公布|發布|及|名稱及)第([\d、～\-]+)條", entry.split("條條文；依第")[0] + "條"):
            for no in expand(spec):
                per.setdefault(no, info)
        if re.search(r"全文\d+條", entry):
            per.setdefault("*", info)
            break
    return per


def parse_old(page: str) -> dict[str, str]:
    """歷史條文頁的版面和現行條文不同。"""
    rows = re.findall(r'<div class="col-no">第\s*([\d\-]+)\s*條</div><div class="col-data[^"]*">(.*?)</div>', page, flags=re.S)
    return {no: re.sub(r"\s+", "", html.unescape(re.sub(r"<[^>]+>", "", t))) for no, t in rows}


def parse_gazette(text: str) -> tuple[str, str, dict[str, str]]:
    """公報文字 → (發布日, 施行日, {條號: 條文})。(刪除) 的條文內容為「（刪除）」。"""
    promulgated = re.search(r"中華民國(\d+)年(\d+)月(\d+)日", text)
    pub = f"{int(promulgated[1]) + 1911}-{int(promulgated[2]):02d}-{int(promulgated[3]):02d}"
    body = text[text.index("修正條文\n"):].split("總說明及對照表")[0]
    arts: dict[str, str] = {}
    no = None
    for line in body.split("\n")[1:]:
        m = re.match(r"第[\s　]*([一二三四五六七八九十百]+)[\s　]*條(?:之([一二三四五六七八九十]+))?[\s　]+(.*)", line)
        if m:
            no = str(cn_num(m[1])) + (f"-{cn_num(m[2])}" if m[2] else "")
            arts[no] = m[3]
        elif no and re.match(r"[\s　]", line) and not re.match(r"第.*章", line.strip()):
            arts[no] += line
    return pub, "2027-01-01", {k: re.sub(r"[\s　]+", "", v) for k, v in arts.items()}


def day_before(d: str) -> str:
    return str(date.fromisoformat(d) - timedelta(days=1))


def build(name: str, pcode: str) -> dict:
    url = f"https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode={pcode}"
    hist_page = fetch(f"https://law.moj.gov.tw/LawClass/LawHistory.aspx?pcode={pcode}")
    page = fetch(url)
    articles, hist = parse_articles(page), parse_history(hist_page)
    norm = lambda s: re.sub(r"\W", "", s)  # noqa: E731
    old_text: dict[str, str] = {}
    if any(h["effective"] > KEEP_OLD_SINCE for h in hist.values()):
        links = re.findall(r'LawOldVer\.aspx\?pcode=[^"\']+', html.unescape(page + hist_page))
        if links:  # 日期最大的是前一版；只有一版時網址不帶日期
            old_text = parse_old(fetch("https://law.moj.gov.tw/LawClass/" + max(links)))
    versions: dict[str, list[dict]] = {}
    for no, text in articles.items():
        info = hist.get(no) or hist["*"]
        eff = EFFECTIVE_OVERRIDE.get((name, no)) or EFFECTIVE_BY_DATE.get((name, info["promulgated"]), info["effective"])
        rows = [{"text": text, "promulgated": info["promulgated"], "from": eff, "to": None}]
        if eff > KEEP_OLD_SINCE and no in old_text and norm(old_text[no]) != norm(text):
            # 前一版的確切生效日不查，標空字串
            rows.insert(0, {"text": old_text[no], "promulgated": "", "from": "", "to": day_before(eff)})
        versions[no] = rows
    gz = OUT_DIR / "gazette" / f"{name}.txt"
    if gz.exists():
        merge_gazette(versions, gz)
    return {"law_name": name, "pcode": pcode, "source_url": url, "versions": versions}


def merge_gazette(versions: dict[str, list[dict]], path: Path) -> None:
    pub, eff, arts = parse_gazette(path.read_text(encoding="utf-8"))
    for no, text in arts.items():
        rows = versions.setdefault(no, [])
        if any(r["from"] == eff for r in rows):
            continue  # 資料庫已更新
        if rows:
            rows[-1]["to"] = day_before(eff)
        rows.append({"text": text, "promulgated": pub, "from": eff, "to": None})


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    laws = {n: build(n, p) for n, p in LAWS.items()}
    name = "育兒留職停薪及育兒假實施辦法"  # 2026-12-23 改名並全文修正，資料庫還沒更新
    versions: dict[str, list[dict]] = {}
    merge_gazette(versions, OUT_DIR / "gazette" / f"{name}.txt")
    laws[name] = {"law_name": name, "pcode": "", "versions": versions,
                  "source_url": "https://gazette.nat.gov.tw/egFront/detail.do?metaid=170336&log=detailLog"}
    for rows in laws["育嬰留職停薪實施辦法"]["versions"].values():
        rows[-1]["to"] = "2026-12-31"
    for n, payload in laws.items():
        payload["articles"] = {no: v[-1]["text"] for no, v in payload["versions"].items()}
        (OUT_DIR / f"{n}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        two = [k for k, v in payload["versions"].items() if len(v) > 1]
        print(f"{n}: {len(payload['versions'])} 條，有新舊兩版：{'、'.join(two) or '無'}")


if __name__ == "__main__":
    main()
