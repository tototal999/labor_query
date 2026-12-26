import hashlib
import json
import re
import sqlite3
from pathlib import Path
from tokenizer import to_bigram_text

DB_PATH = Path("db/labor_law.db")
RAW_MD_DIR = Path("data/raw_md")
SEED_DIR = Path("data/seed")

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS law_article (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    law_name TEXT NOT NULL,
    article_no TEXT NOT NULL,
    article_text TEXT NOT NULL,
    promulgated TEXT NOT NULL DEFAULT '',
    effective_date TEXT NOT NULL,          -- 空字串：舊版，確切生效日沒查
    effective_to TEXT,                     -- NULL：現行，還沒有失效日
    note TEXT NOT NULL DEFAULT '',         -- 已停用、被別條改掉等提醒
    UNIQUE(law_name, article_no, effective_date)
);

CREATE TABLE IF NOT EXISTS article_topic (
    law_name TEXT NOT NULL,
    article_no TEXT NOT NULL,
    source_id TEXT NOT NULL,
    PRIMARY KEY (law_name, article_no, source_id)
);

CREATE TABLE IF NOT EXISTS legal_amount (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item TEXT NOT NULL,
    amount TEXT NOT NULL,
    effective_date TEXT NOT NULL,
    source_url TEXT NOT NULL,
    doc_no TEXT NOT NULL DEFAULT '',       -- 公文字號
    source_id TEXT NOT NULL DEFAULT 'LSA-001',
    checked TEXT NOT NULL DEFAULT '',      -- 查證日
    UNIQUE(item, effective_date)
);

CREATE TABLE IF NOT EXISTS grade_table (   -- 投保薪資、月提繳工資分級表
    table_name TEXT NOT NULL,
    source_id TEXT NOT NULL,
    grade INTEGER NOT NULL,
    low INTEGER NOT NULL,
    high INTEGER,                          -- NULL：以上
    amount INTEGER NOT NULL,
    effective_date TEXT NOT NULL,
    effective_to TEXT,
    doc_no TEXT NOT NULL,
    source_url TEXT NOT NULL,
    PRIMARY KEY (table_name, effective_date, grade)
);

CREATE TABLE IF NOT EXISTS topic_chunks (
    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    title TEXT NOT NULL,
    heading TEXT NOT NULL,
    content TEXT NOT NULL,
    valid_from TEXT NOT NULL DEFAULT '',
    valid_to TEXT NOT NULL DEFAULT '',
    ask TEXT NOT NULL DEFAULT ''           -- 本機 2B 寫的口語問法，只用來找規定，不會顯示給使用者
);

CREATE VIRTUAL TABLE IF NOT EXISTS topic_chunks_fts USING fts5(
    content_bigram,
    ask_bigram,
    tokenize='unicode61'
);
"""


DAY = r"\d{4}-\d{2}-\d{2}"
VALID_MARK = re.compile(rf"\[(?:({DAY}) 起|至 ({DAY})|({DAY}) 至 ({DAY})|新舊相同)\]\s*")


def parse_mark(unit: str) -> tuple[str, str, str]:
    """「[2027-01-01 起] 內容」→ (起日, 迄日, 內容)；沒標期間或標「新舊相同」時起迄是空字串。"""
    m = VALID_MARK.match(unit)
    if not m:
        return "", "", unit
    return m[1] or m[3] or "", m[2] or m[4] or "", unit[m.end():]


def init_db(db_path: Path = DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


def split_md(md_text: str) -> tuple[str, list[tuple[str, str]]]:
    """回傳 (文件標題, [(二級標題, 一段或一個要點), ...])。標題區本身不建索引。"""
    m = re.search(r"(?m)^#\s+(.+)$", md_text)
    title = m[1].strip() if m else ""
    units: list[tuple[str, str]] = []
    for sec in re.split(r"(?m)^(?=##\s+)", md_text.strip()):
        if not sec.startswith("##"):
            continue
        heading, _, body = sec.partition("\n")
        for unit in re.split(r"\n\s*\n|\n(?=- )", body):
            if unit.strip():
                units.append((heading.lstrip("#").strip(), unit.strip().removeprefix("- ")))
    return title, units


def ask_key(content: str) -> str:
    """口語問法用規定內容當鑰匙；規定改過字就要重新產生，不會配到舊的問法。"""
    return hashlib.sha256(content.encode()).hexdigest()[:16]


def rebuild_md_index(conn: sqlite3.Connection, md_dir: Path = RAW_MD_DIR) -> int:
    """清空並重建主題 md 的 bigram 索引，每段或每個要點一筆。"""
    cur = conn.cursor()
    cur.execute("DROP TABLE IF EXISTS topic_chunks")
    cur.execute("DROP TABLE IF EXISTS topic_chunks_fts")
    conn.executescript(SCHEMA_SQL)

    ask_file = md_dir.parent / "seed" / "ask.json"
    asks = json.loads(ask_file.read_text(encoding="utf-8")) if ask_file.exists() else {}
    count = 0
    for md_file in sorted(md_dir.glob("LSA-*.md")):
        title, units = split_md(md_file.read_text(encoding="utf-8"))
        if not units:
            raise ValueError(f"{md_file.name} 沒有「##」段落，無法建立索引")
        for heading, unit in units:
            start, end, content = parse_mark(unit)
            cur.execute(
                "INSERT INTO topic_chunks (source_id, title, heading, content, valid_from, valid_to, ask) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (md_file.stem, title, heading, content, start, end, ask := "\n".join(asks.get(ask_key(content), {}).get("keep", []))),
            )
            cur.execute(
                "INSERT INTO topic_chunks_fts (rowid, content_bigram, ask_bigram) VALUES (?, ?, ?)",
                (cur.lastrowid, to_bigram_text(f"{title}\n{content}"), to_bigram_text(ask)),
            )
            count += 1

    conn.commit()
    return count


def import_seed(conn: sqlite3.Connection, seed_dir: Path = SEED_DIR) -> None:
    """以 data/seed/ 的三個 JSON 檔整批取代三張表，種子檔就是唯一資料來源。"""
    rows = {
        name: json.loads((seed_dir / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("law_article", "article_topic", "legal_amount")
    }
    grades = seed_dir / "grade_table.json"
    rows["grade_table"] = json.loads(grades.read_text(encoding="utf-8")) if grades.exists() else []
    with conn:  # 任一筆失敗就全部復原；欄位可能改過，所以重建表格
        for name in ("article_topic", "law_article", "legal_amount", "grade_table"):
            conn.execute(f"DROP TABLE IF EXISTS {name}")
        for stmt in SCHEMA_SQL.split(";"):
            conn.execute(stmt)
        conn.executemany(
            "INSERT INTO law_article (law_name, article_no, article_text, promulgated, effective_date, effective_to, note) "
            "VALUES (:law_name, :article_no, :article_text, :promulgated, :effective_date, :effective_to, :note)",
            [{"promulgated": "", "effective_to": None, "note": ""} | x for x in rows["law_article"]],
        )
        conn.executemany(
            "INSERT INTO article_topic (law_name, article_no, source_id) "
            "VALUES (:law_name, :article_no, :source_id)",
            rows["article_topic"],
        )
        conn.executemany(
            "INSERT INTO legal_amount (item, amount, effective_date, source_url, doc_no, source_id, checked) "
            "VALUES (:item, :amount, :effective_date, :source_url, :doc_no, :source_id, :checked)",
            [{"doc_no": "", "source_id": "LSA-001", "checked": ""} | x for x in rows["legal_amount"]],
        )
        conn.executemany(
            "INSERT INTO grade_table VALUES (:table_name, :source_id, :grade, :low, :high, :amount, "
            ":effective_date, :effective_to, :doc_no, :source_url)", rows["grade_table"],
        )


if __name__ == "__main__":
    conn = init_db()
    import_seed(conn)
    n = rebuild_md_index(conn)
    print(f"SQLite 初始化完成，已建立 {n} 個 md 段落索引。")
    conn.close()
