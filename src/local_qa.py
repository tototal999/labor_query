"""全本機問答：記憶模型先答 → 查 memo → 主模型對照原文寫答案 → 程式核對出處。不連任何雲端模型。

兩個模型共用同一份 Qwen3.5-2B：掛上 LoRA 是記憶模型，暫時關掉 LoRA 是主模型。
沒有指定 LoRA 時走 answer_by_rules：主模型只選規定，由程式原句引用，不寫結論（P9）。
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from prompts import (
    OOS_ANSWER, QUOTE_PROMPT, RANK_PROMPT, SCOPE_ABC_PROMPT, SCOPE_PROMPT, build_memory_messages, build_messages,
)
from retrieval import LaborRetriever, cn_to_int
from rules import (
    AMOUNT_PATTERN, LEGAL_ADVICE_PATTERN, TAG_PATTERN, add_missing_tags, check_answer, extract_articles, question_date, unsupported_numbers, numbers_in,
)

NOT_IN_TEXT = re.compile(r"原文[^，。]{0,6}(未|沒有)(直接)?(規定|說明|提及|提到|寫)")
BASE_MODEL = "Qwen/Qwen3.5-2B"


class LocalModel:
    """main 是主模型（不訓練）；memory 是記憶模型的 LoRA 目錄，不給就只用主模型。

    兩者的底模相同時共用一份權重，靠開關 LoRA 切換；不同時（0.8B＋2B）各載入一份。
    """

    def __init__(self, main: str = BASE_MODEL, memory: str | None = None):
        # 必須在載入 transformers 前設定。第一次下載模型時，自行設 HF_HUB_OFFLINE=0
        # 模型放專案內：~/.cache/huggingface 每天 01:45 會被本機維護腳本清空
        os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parent.parent / "outputs" / "hf_home"))
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from transformers import AutoTokenizer

        from train import load_base_model, pick_device

        self.torch = torch
        self.lock = threading.Lock()  # 一次只跑一題，避免記憶體不足
        self.has_memory = bool(memory)
        device = pick_device()
        dtype = torch.float32 if device == "cpu" else torch.bfloat16

        def load(name: str) -> Any:
            return load_base_model(name, dtype)[0]

        self.tokenizer = self.memory_tokenizer = AutoTokenizer.from_pretrained(main)
        self.model = load(main)
        self.shared = False
        self.memory_model = None
        if memory:
            adapter = Path(memory) / "adapter_config.json"
            base = json.loads(adapter.read_text(encoding="utf-8"))["base_model_name_or_path"] if adapter.exists() else memory
            self.shared = adapter.exists() and base == main
            self.memory_tokenizer = AutoTokenizer.from_pretrained(memory)
            self.memory_model = self.model if self.shared else load(base)
            if adapter.exists():
                from peft import PeftModel

                self.memory_model = PeftModel.from_pretrained(self.memory_model, memory)
            if self.shared:
                self.model = self.memory_model
        for m in {id(x): x for x in (self.model, self.memory_model) if x is not None}.values():
            m.to(device).eval()
            m.config.use_cache = True

    def chat(self, messages: list[dict[str, str]], max_new_tokens: int = 320, temperature: float = 0,
             memory: bool = False) -> str:
        """memory=True 用記憶模型，預設用主模型。"""
        if memory and not self.has_memory:
            raise ValueError("沒有載入記憶模型")
        model, tok = (self.memory_model, self.memory_tokenizer) if memory else (self.model, self.tokenizer)
        text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        with self.lock, self.torch.no_grad(), (model.disable_adapter() if self.shared and not memory else contextlib.nullcontext()):
            inputs = tok(text, return_tensors="pt").to(model.device)
            out = model.generate(
                input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"],
                max_new_tokens=max_new_tokens, repetition_penalty=1.0,
                **({"do_sample": True, "temperature": temperature, "top_p": 0.9} if temperature else {"do_sample": False}),
                pad_token_id=tok.pad_token_id or tok.eos_token_id,
            )
        return tok.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True).strip()

    def yes_scores(self, system: str, users: list[str], batch: int = 8) -> list[float]:
        """主模型對每個是非問題的傾向：「是」減「否」的分數，越大越肯定。"""
        return self.choice_scores(system, users, ("是", "否"), batch)

    def choice_scores(self, system: str, users: list[str], words: tuple[str, str], batch: int = 8) -> list[float]:
        """主模型偏向第一個選項、不選第二個的程度。只算一步，不生成文字。"""
        tok = self.tokenizer
        yes, no = (tok.encode(w, add_special_tokens=False)[0] for w in words)
        side, tok.padding_side = tok.padding_side, "left"
        out: list[float] = []
        try:
            for k in range(0, len(users), batch):
                texts = [tok.apply_chat_template([{"role": "system", "content": system}, {"role": "user", "content": u}],
                                                 tokenize=False, add_generation_prompt=True, enable_thinking=False)
                         for u in users[k:k + batch]]
                inputs = tok(texts, return_tensors="pt", padding=True).to(self.model.device)
                with self.lock, self.torch.no_grad():
                    logits = self.model(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"],
                                        logits_to_keep=1).logits[:, -1].float()
                out += (logits[:, yes] - logits[:, no]).tolist()
        finally:
            tok.padding_side = side
        return out


    def fit_scores(self, texts: list[str], question: str, batch: int = 16) -> list[float]:
        """讀完規定後，主模型覺得接著會出現這個問題的機率（對數），越大越吻合。只算分，不生成文字。"""
        tok = self.tokenizer
        asked = tok.encode(question, add_special_tokens=False)
        out = [0.0] * len(texts)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))  # 長度相近的放同一批，少補空白
        for k in range(0, len(order), batch):
            rows = [tok.encode(f"規定：{texts[i]}\n看完這段規定就能回答的問題：", add_special_tokens=False) + asked for i in order[k:k + batch]]
            width = max(map(len, rows))
            ids = self.torch.tensor([[tok.pad_token_id] * (width - len(x)) + x for x in rows]).to(self.model.device)
            mask = self.torch.tensor([[0] * (width - len(x)) + [1] * len(x) for x in rows]).to(self.model.device)
            with self.lock, self.torch.no_grad():
                logits = self.model(input_ids=ids, attention_mask=mask, logits_to_keep=len(asked) + 1).logits[:, :-1]
            probs = logits.float().log_softmax(-1)
            scores = probs[:, range(len(asked)), self.torch.tensor(asked).to(probs.device)].sum(-1).tolist()
            for i, x in zip(order[k:k + batch], scores):
                out[i] = x
        return out


@dataclass
class Evidence:
    articles: list[dict[str, Any]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    amounts: list[dict[str, Any]] = field(default_factory=list)
    chunks: list[dict[str, Any]] = field(default_factory=list)
    as_of: str = ""  # 用哪一天的規定回答
    notices: list[str] = field(default_factory=list)  # 新舊規定交替的提醒，由程式附在答案後面
    hinted: list[dict[str, Any]] = field(default_factory=list)  # 記憶模型草稿提到、條文表查得到的條文

    @staticmethod
    def article_block(a: dict[str, Any]) -> str:
        when = f"施行日 {a['effective_date']}" if a["effective_date"] else f"{a['effective_to']} 以前適用"
        if a.get("status") == "pending":
            when += "，查詢日還沒施行"
        note = f"【注意】{a['note']}" if a.get("note") else ""
        return f"[{'、'.join(a['source_ids'])}] {a['law_name']}{a['article_no']}（{when}）：{a['article_text']}{note}"

    @property
    def blocks(self) -> list[str]:
        out = [self.article_block(a) for a in self.articles]
        out += [f"[{a['source_id']}] {a['item']}：{a['amount']}（施行日 {a['effective_date']}）" for a in self.amounts]
        return out + [f"[{c['source_id']}] {c['title']}｜{c['content']}" for c in self.chunks] + [self.article_block(a) for a in self.hinted]

    @property
    def sources(self) -> set[str]:
        s = {x for a in self.articles + self.hinted for x in a["source_ids"]} | {c["source_id"] for c in self.chunks}
        return s | {a["source_id"] for a in self.amounts}


@dataclass
class Result:
    status: str  # ANSWER | INTERCEPT（查無或不提供）| UNSURE（可能不在範圍，規定先收起來）| CLARIFY（要補法規名）| SOURCE_ONLY（核對不過，只給原文）
    answer: str
    reason: str = ""
    raw_answer: str = ""
    memory_answer: str = ""  # 記憶模型的草稿，只供對照，不直接給使用者
    cited_sources: list[str] = field(default_factory=list)
    found_sources: list[str] = field(default_factory=list)
    number_warnings: list[str] = field(default_factory=list)
    as_of: str = ""
    notices: list[str] = field(default_factory=list)


def precheck(question: str) -> Result | None:
    if LEGAL_ADVICE_PATTERN.search(question):
        return Result("INTERCEPT", "本系統不提供雇主是否違法之認定、訴訟或求償建議，建議洽詢當地勞工局或專業人士。", "法律意見／訴訟建議")
    paired, standalone = extract_articles(question)
    if standalone and not paired:
        return Result("CLARIFY", f"「{'、'.join(standalone)}」是指哪一部法規？", "只有條號，沒有法規名稱")
    return None


def change_notices(retriever: LaborRetriever, ev: Evidence, cited: list[tuple[str, str]], sources: set[str]) -> list[str]:
    """新舊規定交替、還沒施行、早於收錄版本時的提醒。"""
    out: list[str] = []
    for c in retriever.changes(ev.as_of, cited, extract_articles, sources):
        if c["kind"] == "future":
            out.append(f"將自 {c['date']} 起改為：{c['text']}[{c['source_id']}]")
        else:
            out.append(f"{c['date']} 以前的舊規定：{c['text']}[{c['source_id']}]")
    for a in ev.articles:
        name = a["law_name"] + a["article_no"]
        if a["status"] == "pending":
            out.append(f"{name}要到 {a['effective_date']} 才施行，{ev.as_of} 還不適用。")
        elif a["status"] == "later":
            out.append(f"查詢日 {ev.as_of} 早於{name}現行版本的施行日 {a['effective_date']}，本系統沒有收錄更早的版本，請自行查證。")
    for a in ev.amounts:
        if a.get("next"):
            out.append(f"{a['item']}將自 {a['next']['effective_date']} 起改為 {a['next']['amount']}。")
    return list(dict.fromkeys(out))


def gather(retriever: LaborRetriever, question: str, as_of: str | None = None, draft: str = "") -> Evidence:
    """as_of 是「今天」的日期，預設取系統日期；題目自己有寫事件日期時，用題目的日期選版本。"""
    ev = Evidence(as_of=question_date(question, as_of or date.today().isoformat()))
    memo_hits: list[dict[str, Any]] = []
    for law, art in extract_articles(question)[0]:
        hit = retriever.query_article(law, art, ev.as_of)
        if hit:
            ev.articles.append(hit)
        elif hits := retriever.chunks_with(lambda c, p=(law, art): p in extract_articles(c)[0], as_of=ev.as_of):
            memo_hits += hits  # 條文表沒有，但 memo 有寫到
        else:
            ev.missing.append(law + art)
    if AMOUNT_PATTERN.search(question):
        ev.amounts = retriever.query_legal_amount("最低工資", as_of=ev.as_of)
    ev.amounts += retriever.lookup_numbers(question, ev.as_of)
    seen = {c["chunk_id"] for c in memo_hits}
    ev.chunks = memo_hits + [c for c in retriever.search_memo(question, as_of=ev.as_of) if c["chunk_id"] not in seen]
    have = {(a["law_name"], a["article_no"]) for a in ev.articles}
    for law, art in extract_articles(draft)[0]:
        if (law, art) not in have and len(ev.hinted) < 3 and (hit := retriever.query_article(law, art, ev.as_of)):
            ev.hinted.append(hit)
            have.add((law, art))
    top = [p for c in ev.chunks[:3] for p in extract_articles(c["content"])[0][:1]]
    asked = [(a["law_name"], a["article_no"]) for a in ev.articles]
    ev.notices = change_notices(retriever, ev, asked or top,
                                {s for a in ev.articles for s in a["source_ids"]} or {c["source_id"] for c in ev.chunks[:3]})
    return ev


# 問的是別的制度；題目同時提到勞保、就保、勞退或失業、留停時不算（例如勞保年資和國民年金併計）
OTHER_SCHEME = re.compile(r"公務人?員|公教|公保|教師|(?:學校|公校|私校).{0,3}(?:老師|教職員)|軍人|軍保|農民|農保|老農|漁民|國民年金|國保|健保|稅|貸款|補貼|育兒津貼")
OUR_SCHEME = re.compile(r"勞保|勞工保險|就保|就業保險|勞退|勞工|勞基法|勞動|失業|育嬰|留職|留停")
# 還沒收錄的給付；同時提到已收錄主題（例如擇一請領、爭議審議、病假補足）時不算
NOT_YET = re.compile(r"(?:生育|傷病|失能|殘廢|死亡|喪葬)(?:給付|津貼|補助|年金)|遺屬(?:年金|津貼)|職災保險|災保|職業災害保險")
NOT_YET_BUT = re.compile(r"老年|擇一|爭議|審議|失業|就保|就業保險|病假|抵充|補償")
# 已收錄主題的用語；有這些字就不必問 2B
TOPIC = re.compile(r"薪|工資|加班|工時|工作|上班|[請休放事病婚喪產特]假|[天日種麼]假|假日|休|產檢|離職|辭職|資遣|解僱|開除"
                   r"|復職|打卡|雇主|老闆|公司|員工|試用|就業|就服|求職|職訓|職業訓練|年資|投保")
SCOPE_OUT, SCOPE_IN = -5.0, -2.0  # 沒有上述用語時由 2B 判斷：低於前者不在範圍，兩者之間沒把握
NOT_COLLECTED = "這個工具沒有收錄這類規定。"
NOT_YET_TEXT = "還沒收錄：勞保的生育、傷病、失能、死亡給付，以及職災保險。請先查勞保局網站。"
UNSURE_TEXT = "這個問題可能不在收錄範圍，請換個說法，或寫出法規名稱再查一次。"


def scope_of(question: str, model: LocalModel | None) -> str:
    """in 範圍內｜other 別的制度｜not_yet 還沒收錄｜unsure 沒把握。指定條號而且查得到的，一律算範圍內。沒有模型時，看不出主題的就算沒把握。"""
    if extract_articles(question)[0]:
        return "in"
    if NOT_YET.search(question) and not NOT_YET_BUT.search(question):
        return "not_yet"
    if OTHER_SCHEME.search(question) and not OUR_SCHEME.search(question):
        return "other"
    if OUR_SCHEME.search(question) or TOPIC.search(question):
        return "in"
    if model is None:
        return "unsure"
    score = (model.yes_scores(SCOPE_PROMPT, [f"問題：{question}\n這個問題在範圍內嗎？"])[0]
             + model.choice_scores(SCOPE_ABC_PROMPT, [f"問題：{question}"], ("A", "C"))[0])
    return "other" if score < SCOPE_OUT else "unsure" if score < SCOPE_IN else "in"


QUOTE_LIMIT = 0.0  # 每一問最合適的規定分數低於 0，表示「不能回答」比「能回答」更可能
CITED_LIMIT = -2.3  # 被引用的條文，2B 評分低於這個值就不帶
WORD_WEIGHT = 0.3  # 檢索分數在排序裡的比重
MISCONCEPTION = re.compile(r"誤區：(?:以為)?(.+?)。(.+)$", re.S)


def split_questions(question: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[？?])", question) if p.strip()]
    return parts if len(parts) > 1 else [question]


SIDES = re.compile(r"^(.{2,30}?)[，,]?[和跟與及](.{2,24}?)(?:[，,](.*?))?(?:分別|各|一樣|相同|有什麼不同|差別|不同)(.*)$")


def two_sides(question: str) -> list[str]:
    """比較題拆成兩邊各自的小問題，例如「甲和乙，分別可以請幾天？」→「甲可以請幾天」「乙可以請幾天」。"""
    m = SIDES.match(question)
    if not m:
        return []
    tail = re.sub(r"[，,]?對嗎|嗎|[？?。]", "", (m[3] or "") + m[4]).strip("，, ")
    return [f"{side.strip('，, ')}{tail}" for side in m.group(1, 2)]


def is_full_text(chunk: dict[str, Any]) -> bool:
    """條文全文太長，不交給小模型；同一欄裡用白話寫的規則（注意事項、勞動部問答、勞保局說明）要留著。"""
    return chunk["heading"] == "主要規則" and re.search(r"條（[^）]+）：「", chunk["content"][:80]) is not None


def rule_text(content: str) -> str:
    """誤區改寫成一眼看得出對錯的句子，其他要點照原文。"""
    m = MISCONCEPTION.match(content)
    return f"「{m[1]}」是常見誤解，並不正確。{m[2]}" if m else content


def scale(values: list[float]) -> tuple[float, float]:
    """平均和標準差，讓兩種分數能放在一起比。"""
    mean = sum(values) / len(values)
    return mean, (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5 or 1.0


def select_rules(question: str, retriever: LaborRetriever, model: LocalModel, as_of: str) -> list[dict[str, Any]]:
    """檢索多取一些要點，主模型用「吻合度」和「能不能回答」兩種分數排序，每一問只留最相關的幾條。"""
    asked = set(extract_articles(question)[0])
    lead = lambda c: set(extract_articles(c["content"])[0][:1])
    # memo 的數字一律寫成「30 日」，題目的「三十日」先換成同樣寫法才對得上
    digits = re.sub(r"[二三四五六七八九十百]+(?=日|年|歲|個|倍|次|星期)", lambda m: f" {cn_to_int(m[0])} ", question)
    found = retriever.search_memo(digits, sources=6, per_source=30, as_of=as_of)
    pool = [c for c in found if not is_full_text(c)] or found  # 沒有整理過的要點時才用條文全文
    order = list(dict.fromkeys(c["source_id"] for c in pool))
    pool = sorted(pool, key=lambda c: -c["score"])[:32]
    have = {c["chunk_id"] for c in pool}
    if asked:
        pool += [c | {"score": 0.0} for c in retriever.chunks_with(lambda t: bool(set(extract_articles(t)[0][:1]) & asked), 8, as_of)
                 if c["chunk_id"] not in have and not is_full_text(c)]
    if not pool:
        return []
    parts = split_questions(question)
    text = lambda c: f"{c['title']}｜{c['content']}"
    cites = lambda c: set(extract_articles(c["content"])[0])
    current = [c for c in retriever.chunks_with(lambda t: True, 9999, as_of) if not is_full_text(c)]
    for side in (x for p in parts for x in two_sides(p)):  # 比較題：兩邊各自再查一次，免得只查到一邊
        have = {c["chunk_id"] for c in pool}
        pool += [c | {"score": 0.0} for c in sorted(retriever.search_memo(side, sources=3, per_source=30, as_of=as_of), key=lambda c: -c["score"])
                 if c["chunk_id"] not in have and not is_full_text(c)][:8]
    fit = [model.fit_scores([text(c) for c in pool], p) for p in parts]
    spread = [scale(f) for f in fit]
    # 吻合度最高的幾條，把它們的條文和引用的條文其他項也找來一起比（例如找到特休第 3 項，把寫天數的第 1 項也帶上）
    leading = {i for f in fit for i in sorted(range(len(pool)), key=lambda i: -f[i])[:3]}
    near = {a for i in leading for a in lead(pool[i]) | cites(pool[i])}
    have = {c["chunk_id"] for c in pool}
    extra = [c | {"score": 0.0} for c in current if c["chunk_id"] not in have and lead(c) & near][:16]
    if extra:
        fit = [f + model.fit_scores([text(c) for c in extra], p) for f, p in zip(fit, parts)]
        pool += extra
    # 檢索分數含規定的口語問法（topic_chunks.ask），一起算進排序；後來才補進來的沒有分數，算平均
    hits = [c["score"] for c in pool if c["score"] > 0]
    mid_hit, wide_hit = scale(hits or [0.0])
    word = [WORD_WEIGHT * (c["score"] - mid_hit) / wide_hit if c["score"] > 0 else 0.0 for c in pool]
    keep: dict[int, float] = {}
    totals: list[dict[int, float]] = []
    side_of: dict[int, int] = {}  # 比較題：每一邊最吻合的那一條
    best = [-99.0] * len(pool)
    for part, fits, (mean, sd) in zip(parts, fit, spread):
        near_top = sorted(range(len(pool)), key=lambda i: -fits[i])[:16]
        near_top += [i for i in range(min(5, len(pool))) if i not in near_top]  # 字面最像的五條也要評分
        same = {a for i in near_top[:3] for a in lead(pool[i])}  # 最吻合的幾條，同一條的其他項也要評分
        near_top += [i for i in range(len(pool)) if i not in near_top and lead(pool[i]) & (asked | same)]
        if COMPARE.search(part):  # 比較兩種制度時，兩個主題都要有規定可選
            near_top += [i for t in order[:2] for i in sorted((i for i in range(len(pool)) if pool[i]["source_id"] == t), key=lambda i: -fits[i])[:3]
                         if i not in near_top]
        q = question if len(parts) == 1 else f"{question}\n只看這一問：{part}"
        ask = lambda i: f"問題：{q}\n規定：{text(pool[i])}\n這段規定能不能直接回答問題？"
        scores = model.yes_scores(RANK_PROMPT, [ask(i) for i in near_top])
        m, d = scale(scores)
        value = lambda i, s: ((fits[i] - mean) / sd + 0.5 * (s - m) / d + word[i] + (1 if lead(pool[i]) & asked else 0)
                              - (0.8 if pool[i]["content"].startswith("誤區") and not YES_NO.search(part) else 0))  # 不是問對錯，優先引用條文
        total = {}
        for i, s in zip(near_top, scores):
            best[i] = max(best[i], s)
            total[i] = value(i, s)
        totals.append(total)
        def score(new: list[int]) -> None:
            for i, s in zip(new, model.yes_scores(RANK_PROMPT, [ask(i) for i in new]) if new else []):
                best[i] = max(best[i], s)
                total[i] = value(i, s)

        # 排第一的那一條，同一條的其他項如果還沒評分，補評
        top = max(total, key=lambda i: total[i])
        score([i for i in range(len(pool)) if i not in total and lead(pool[i]) & lead(pool[top])])
        sides = two_sides(part)
        for n, side in enumerate(sides):
            fit_side = model.fit_scores([text(c) for c in pool], side)
            mid, wide = scale(fit_side)
            few = sorted(range(len(pool)), key=lambda i: -fit_side[i])[:4]
            few += [i for c in sorted(retriever.search_memo(side, sources=3, per_source=30, as_of=as_of), key=lambda c: -c["score"])[:6]
                    for i in range(len(pool)) if pool[i]["chunk_id"] == c["chunk_id"] and i not in few]  # 字面最像的也要看
            says = model.yes_scores(RANK_PROMPT, [f"問題：{side}\n規定：{text(pool[i])}\n這段規定能不能直接回答問題？" for i in few])
            worth = {i: (fit_side[i] - mid) / wide + x - (0.8 if pool[i]["content"].startswith("誤區") else 0) for i, x in zip(few, says)}
            i = max(worth, key=lambda i: worth[i])
            score([i] if i not in total else [])
            side_of.setdefault(i, n)
        rank = sorted(total, key=lambda i: -total[i])
        chosen = [i for i in rank[:4 if len(parts) == 1 else 3] if total[i] >= total[rank[0]] - 2.5]
        # 比較兩種制度的題目，最相關的兩個主題各至少留一條
        if re.search(r"[和跟與及]", part) and len(parts) == 1:
            for source in order[:2]:
                if not any(pool[i]["source_id"] == source for i in chosen):
                    chosen += [i for i in rank if pool[i]["source_id"] == source][:2]
        for i in dict.fromkeys(chosen + [i for i in side_of if i in total]):
            keep[i] = max(total[i], keep.get(i, -99))
    picked = sorted(keep, key=lambda i: -keep[i])
    # 排第一的規定如果只是某條的一項，把同條其他項帶上（例如定義和金額分兩項）；誤區已自帶完整說明，不用補
    first = pool[picked[0]]
    if not first["content"].startswith("誤區") and lead(first):
        picked += [j for j in range(len(pool)) if j not in picked and not pool[j]["content"].startswith("誤區")
                   and lead(pool[j]) == lead(first)][:2]
    # 選到的規定如果寫「依第 16 條預告」，把第 16 條也帶上；2B 認為完全無關的不帶
    led = {a for i in picked for a in lead(pool[i])}
    cited = {a for i in picked for a in extract_articles(pool[i]["content"])[0]} - led
    seen: set[str] = set()
    for j in sorted(range(len(pool)), key=lambda j: -best[j]):
        text = pool[j]["content"]
        if (j not in picked and best[j] > CITED_LIMIT and lead(pool[j]) & cited and not text.startswith("算式")
                and text[:20] not in seen and len(seen) < 2):
            seen.add(text[:20])
            picked.append(j)
    return [pool[i] | {"rank": best[i], "by_part": (by := [t.get(i, -99.0) for t in totals]), "total": max(by), "side": side_of.get(i)} for i in picked]


OWN_CLAUSE = re.compile(r"「[^「」]*條[^「」]*」：")  # 開頭就是條文本身的要點
FIRST_CLAUSE = re.compile(r"「([^「」]*第 [\d-]+ 條(?:之 ?\d+)?(?: ?第 \d+ 項)?)")
CLAUSE = re.compile(r"「([^「」]*第 [\d-]+ 條(?:之 ?\d+)?(?: ?第 \d+ 項)?)」")
COMPARE = re.compile(r"[和跟與及]")


def pick_quotes(question: str, rules: list[dict[str, Any]], fits: list[list[float]], limit: int = 3) -> list[int]:
    """從選到的規定挑一到三條當「重點」：每一問先各挑最相關的一條，再補同條的另一項、另一個主題和次相關的。

    fits 是問好幾件事時，每一問對每條規定的「能不能完整回答」分數；只問一件事時給空的。
    """
    wrong = lambda i: rules[i]["content"].startswith("誤區")
    clause = lambda i: (m := FIRST_CLAUSE.search(rules[i]["content"])) and m[1]
    article = lambda i: re.sub(r" ?第 \d+ 項$", "", clause(i) or "")
    cites = lambda i: set(extract_articles(rules[i]["content"])[0])
    out: list[int] = []

    def add(i: int) -> None:
        # 誤區和它引用的那一項講的是同一件事，只留先挑到的；誤區另外還引用別條時兩個都留
        same = any(clause(i) and clause(i) == clause(j) and (wrong(i) or wrong(j)) and cites(i) <= cites(j) for j in out)
        if i not in out and not same and len(out) < limit:
            out.append(i)

    if not rules:
        return out
    sides = [i for i in range(len(rules)) if rules[i].get("side") is not None]
    if len(sides) > 1 and not fits:  # 比較題，兩邊都找到各自的規定
        for i in sides:
            add(i)
    for n, scores in enumerate(fits or [[0.0] * len(rules)]):
        add(max(range(len(rules)), key=lambda i: scores[i] + rules[i]["by_part"][n]))
    if not fits and len(sides) < 2 and COMPARE.search(question) and not extract_articles(question)[0]:  # 比較兩種制度：另一個主題也要有一條
        others = [i for i in range(len(rules)) if rules[i]["source_id"] != rules[out[0]]["source_id"]]
        if others:
            add(max(others, key=lambda i: (not wrong(i), rules[i]["rank"])))
    first = out[0]
    close = [i for i in range(len(rules)) if i not in out and OWN_CLAUSE.match(rules[i]["content"]) and rules[i]["total"] >= rules[first]["total"] - 4]
    # 最相關的兩條如果只是引用別項（例如「依第 16 條第 1 項預告」），真正的答案在被引用的那一項
    pointed = {c for i in (first, 1) if i < len(rules) for c in CLAUSE.findall(rules[i]["content"]) if c != clause(i) or not OWN_CLAUSE.match(rules[i]["content"])}
    pointed = [i for i in close if clause(i) in pointed]
    # 補進來的那一條，分數不能比本來要排進去的差太多
    rest = [rules[i]["total"] for i in range(len(rules)) if i not in out][:limit - len(out)]
    enough = lambda i: not rest or rules[i]["total"] >= rest[-1] - 1
    pointed = [i for i in pointed if enough(i)]
    if pointed:
        add(max(pointed, key=lambda i: rules[i]["total"]))
    siblings = [i for i in close if article(first) and article(i) == article(first) and enough(i)]
    if siblings:
        add(max(siblings, key=lambda i: (clause(i) == clause(first), rules[i]["total"])))  # 同一項被拆成兩條的優先
    for i in range(len(rules)):
        add(i)
    return sorted(out)


YES_NO = re.compile(r"嗎|吧[？?]?$|會不會|是不是|能不能|可不可以")
TWO_IN_ONE = re.compile(r"並(?=給|提|付|領|通知|申請|辦)|各依")  # 一句話問兩件事


def yearly_hint(question: str, rules: list[str]) -> list[str]:
    """規定寫「每…1 年…4%」、題目問兩年時，由程式先算好，不讓小模型心算。"""
    years = {int(cn_to_int(m)) for m in re.findall(r"[早晚前後]\s*([一二兩三四五六七八九]|\d)\s*年", question)}
    out = []
    for text in rules:
        for m in re.finditer(r"每(提前|延後)\s*1\s*年(減給|增給)\s*(\d+)%", text):
            cap = re.search(m[2][0] + r"給\s*(\d+)%", text[m.end():])
            for y in sorted(years):
                total = min(y * int(m[3]), int(cap[1]) if cap else 100)
                out.append(f"算式：{m[1]} {y} 年，{y} × {m[3]}% ＝ {m[2]} {total}%")
    return list(dict.fromkeys(out))


def merge_amounts(amounts: list[dict[str, Any]]) -> list[str]:
    """同一張對照表的各列（只有括號裡不同）合併成一行，免得一張表就佔掉六條規定。"""
    groups: dict[tuple[str, ...], list[tuple[str, str]]] = {}
    for a in amounts:
        m = re.fullmatch(r"(.+?)（(.+)）", a["item"])
        groups.setdefault((m[1] if m else a["item"], a["effective_date"], a["source_id"]), []).append((m[2] if m else "", a["amount"]))
    out = []
    for (name, day, source), rows in groups.items():
        text = "；".join(f"{k}：{v}" if k else v for k, v in rows) if len(rows) > 1 else rows[0][1]
        label = name if len(rows) > 1 or not rows[0][0] else f"{name}（{rows[0][0]}）"
        out.append(f"{label}：{text}（施行日 {day}）[{source}]")
    return out


def numbered(rules: list[str]) -> str:
    return "\n".join(f"{i}. {x}" for i, x in enumerate(rules, 1))


def blocked(scope: str) -> Result | None:
    if scope == "other":
        return Result("INTERCEPT", NOT_COLLECTED, "不在收錄範圍")
    if scope == "not_yet":
        return Result("INTERCEPT", NOT_COLLECTED + NOT_YET_TEXT, "還沒收錄")
    return None


def answer_by_search(question: str, retriever: LaborRetriever, as_of: str | None = None) -> Result:
    """不用模型（專案主人 2026-12-26 選定）：照全文搜尋的分數列規定，前三條放最上面，原句照抄。"""
    if early := precheck(question):
        return early
    ev = gather(retriever, question, as_of)
    if ev.missing:
        return Result("INTERCEPT", f"查無相關規則（memo 未收錄 {'、'.join(ev.missing)}）。", "指定的條文不在 memo")
    scope = scope_of(question, None)
    if stop := blocked(scope):
        return stop
    asked = {(a["law_name"], a["article_no"]) for a in ev.articles}
    hits = [c for c in retriever.search_memo(question, 6, 30, ev.as_of) if not is_full_text(c)]
    # 題目有寫條號時，那一條自己的規定排最前面，其次是有提到它的
    def order(c: dict[str, Any]) -> tuple[int, float]:
        named = extract_articles(c["content"])[0]
        return (0 if asked & set(named[:1]) else 1 if asked & set(named) else 2, -c["score"])

    hits.sort(key=order)
    best = max((c["score"] for c in hits), default=0)
    rules = hits[:3] + [c for c in hits[3:8] if c["score"] >= best / 2]  # 分數差太多的不列
    picked = {c["source_id"] for c in rules[:3]}
    amounts = merge_amounts([a for a in ev.amounts if not picked or a["source_id"] in picked])
    covered = {p for c in rules for p in extract_articles(c["content"])[0]}
    articles = [f"{a['law_name']}{a['article_no']}：{a['article_text']}" + "".join(f"[{s}]" for s in a["source_ids"][:1])
                for a in ev.articles if (a["law_name"], a["article_no"]) not in covered]
    lines = [f"{rule_text(c['content'])}[{c['source_id']}]" for c in rules]
    if not (amounts or lines or articles):
        return Result("INTERCEPT", "查無相關規則。", "memo 沒有相關段落", as_of=ev.as_of)
    show = lambda xs: "\n".join(f"・{x}" for x in xs)
    key, rest = show(amounts[:1] + articles[:1] + lines[:3]), show(amounts[1:] + articles[1:] + lines[3:])
    body = key + ("\n其他相關規定：\n" + rest if rest else "")
    cited = list(dict.fromkeys(TAG_PATTERN.findall(body)))
    return Result("UNSURE" if scope == "unsure" else "ANSWER", "最相關的規定：\n" + body, UNSURE_TEXT if scope == "unsure" else "",
                  raw_answer=key, cited_sources=cited, found_sources=sorted(ev.sources | set(cited)), as_of=ev.as_of,
                  notices=change_notices(retriever, ev, extract_articles(body)[0], set(cited)))


def answer_by_rules(question: str, retriever: LaborRetriever, model: LocalModel, as_of: str | None = None) -> Result:
    """只用主模型：判斷範圍 → 逐條評分選規定 → 挑一到三條當重點，由程式照抄，不替使用者下「可以／不可以」的結論。"""
    scope = scope_of(question, model)
    if stop := blocked(scope):
        return stop
    ev = gather(retriever, question, as_of)
    rules = select_rules(question, retriever, model, ev.as_of)
    # 金額只留和選到的規定同主題的，避免不相干的金額混進來
    picked = {c["source_id"] for c in rules}
    ev.amounts = [a for a in ev.amounts if not picked or a["source_id"] in picked]
    covered = {p for c in rules for p in extract_articles(c["content"])[0]}
    tag = lambda c: f"{rule_text(c['content'])}[{c['source_id']}]"
    amounts = merge_amounts(ev.amounts)
    # 題目指定的條文沒有整理成要點時，直接引用條文
    articles = [f"{a['law_name']}{a['article_no']}：{a['article_text']}" + "".join(f"[{s}]" for s in a["source_ids"][:1])
                for a in ev.articles if (a["law_name"], a["article_no"]) not in covered]
    if not (amounts or rules or articles):
        return Result("INTERCEPT", "查無相關規則。", "memo 沒有相關段落", as_of=ev.as_of)
    plain = lambda xs: [TAG_PATTERN.sub("", x) for x in xs]
    hint = yearly_hint(question, plain([tag(c) for c in rules]))
    head = (hint + amounts)[:2]  # 程式算好的算式和對照表，本來就是針對題目查的
    parts = split_questions(question)
    fits = [model.yes_scores(QUOTE_PROMPT, [f"規定：\n1. {rule_text(c['content'])}\n\n問題：{p}" for c in rules]) for p in parts] if len(parts) > 1 and rules else []
    missing = [p for p, f in zip(parts, fits) if max(f) < QUOTE_LIMIT and not YES_NO.search(p) and not head]
    quotes = head + [tag(rules[i]) for i in pick_quotes(question, rules, fits, 3 - len(head))] or articles[:1]
    everything = hint + amounts + [tag(c) for c in rules] + articles
    lines = lambda xs: "\n".join(f"・{x}" for x in xs)
    if missing or any(YES_NO.search(p) and TWO_IN_ONE.search(p) for p in parts):
        why = (f"「{missing[0]}」找不到能直接回答的規定，下面只列出相關規定。" if missing
               else "這一題一句話問了兩件事，請分開問比較準；下面只列出相關規定。")
        key, body = why + "\n" + lines(everything), "相關規定：\n" + lines(everything)
        text = why + "\n" + body
    else:
        why = ""
        key = lines(quotes)
        rest = [x for x in everything if x not in quotes]
        body = key + ("\n其他相關規定：\n" + lines(rest) if rest else "")
        text = "最相關的規定：\n" + body
    cited = list(dict.fromkeys(TAG_PATTERN.findall(body)))
    sources = set(cited)
    if scope == "unsure":
        why = UNSURE_TEXT
    return Result("UNSURE" if scope == "unsure" else "ANSWER", text, why, raw_answer=key,
                  cited_sources=cited, found_sources=sorted(ev.sources | sources), as_of=ev.as_of,
                  notices=change_notices(retriever, ev, extract_articles(body)[0], sources))


def answer(question: str, retriever: LaborRetriever, model: LocalModel, as_of: str | None = None) -> Result:
    early = precheck(question)
    if early:
        return early
    # 條號查無就不必動用模型
    if (missing := gather(retriever, question, as_of).missing):
        return Result("INTERCEPT", f"查無相關規則（memo 未收錄 {'、'.join(missing)}）。", "指定的條文不在 memo")
    if not model.has_memory:
        return answer_by_rules(question, retriever, model, as_of)
    draft = model.chat(build_memory_messages(question), max_new_tokens=256, memory=True)
    ev = gather(retriever, question, as_of, draft)
    found = sorted(ev.sources)
    if not ev.blocks:
        return Result("INTERCEPT", "查無相關規則。", "memo 沒有相關段落")

    # 記憶模型說不知道時不傳給主模型，免得原文明明有答案卻跟著拒答
    hint = None if not draft or OOS_ANSWER in draft else draft
    raw = model.chat(build_messages(question, "\n\n".join(ev.blocks), hint))
    answer_text = add_missing_tags(raw, ev.blocks)
    cited = list(dict.fromkeys(TAG_PATTERN.findall(answer_text)))
    common = {"raw_answer": raw, "memory_answer": draft, "cited_sources": cited, "found_sources": found,
              "as_of": ev.as_of}
    # 整句拒答，或明說原文沒寫，都算拒答；答案裡只是順帶提到這句話時，仍當一般答案核對
    if TAG_PATTERN.sub("", raw).strip(" 。.\n「」『』\"") == OOS_ANSWER or (OOS_ANSWER in raw and NOT_IN_TEXT.search(raw)):
        return Result("INTERCEPT", "查無相關規則。", "小模型判定原文沒有答案", **common)
    warn = unsupported_numbers(answer_text, question, ev.blocks)
    err = check_answer(answer_text, ev.blocks, ev.sources)
    if err:
        return Result("SOURCE_ONLY", "小模型的答案沒有通過出處核對，請直接看原文。", err, number_warnings=warn, **common)
    return Result("ANSWER", answer_text, number_warnings=warn,
                  notices=change_notices(retriever, ev, extract_articles(answer_text)[0], set(cited)), **common)
