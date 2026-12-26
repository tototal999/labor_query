import re

# 抓出連續中文字，或連續英數（含條號連字號如 84-1、9-1）
TOKEN_PATTERN = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)*")


def to_bigram_text(text: str) -> str:
    """將文字轉為空白分隔的 bigram 字串，供 SQLite FTS5 寫入與查詢。"""
    tokens: list[str] = []
    for match in TOKEN_PATTERN.findall(text):
        if "\u4e00" <= match[0] <= "\u9fff":
            if len(match) == 1:
                tokens.append(match)
            else:
                tokens.extend(match[i : i + 2] for i in range(len(match) - 1))
        else:
            tokens.append(match.lower())
    return " ".join(tokens)


def unique_tokens_of(text: str) -> list[str]:
    """去除 [LSA-xxx] 標記後切詞，去重並維持原順序。"""
    cleaned = re.sub(r"\[LSA-\d+\]", " ", text)
    return list(dict.fromkeys(to_bigram_text(cleaned).split()))


def build_fts_or_query(text: str, max_terms: int = 40) -> str:
    """將自然語言轉為 FTS5 OR 查詢字串，由 BM25 排序。"""
    unique_tokens = unique_tokens_of(text)[:max_terms]
    if not unique_tokens:
        return ""
    # 用雙引號包住每個 token，避免 84-1 的連字號被 FTS5 解析成 NOT
    return " OR ".join(f'"{t}"' for t in unique_tokens)
