"""用本機 2B 替每條規定寫幾種口語問法，存成 data/seed/ask.json（P9.8）。只看規定本身，不讀任何題庫。

    .venv312/bin/python tools/gen_ask.py [只做前幾條，試跑用]
"""
import json, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from db_init import ask_key as key
from local_qa import LocalModel, is_full_text, rule_text
from retrieval import LaborRetriever

OUT = ROOT / "data/seed/ask.json"
SYSTEM = (
    "你是一般上班族，不懂法律用詞。看完一條規定後，寫出 4 個會用這條規定來回答的問題，像平常跟朋友聊天那樣問。\n"
    "規則：用生活說法代替法律用詞，例如「終止契約」說成「離職」或「被開除」，「受僱者」說成「我」或「員工」，「雇主」說成「公司」或「老闆」；"
    "4 個問題的說法要不一樣；不要寫條號；不要寫答案；每行一個問題。"
)
SHOTS = [
    ("社區搬遷｜「某社區規約第 3 條」：住戶遷出時，應於 15 日前以書面通知管理委員會。",
     "我要搬走了，要提早多久跟管委會講？\n搬家前用口頭跟管委會說一聲就可以嗎？\n下個月要搬出社區，最晚哪天要通知？\n住戶搬出去之前要辦什麼手續？"),
    ("圖書館借閱｜「某圖書館規則第 8 條」：逾期歸還者，每逾 1 日停止借閱權利 2 日，最長以 60 日為限。",
     "書太晚還會怎麼樣？\n我晚了三天還書，會被停借幾天？\n忘記還書會被罰多久不能借？\n逾期很久的話，最多停借多久？"),
]


def clean(raw: str) -> list[str]:
    lines = [re.sub(r"^[\s\d.、)）・-]+", "", x).strip() for x in raw.split("\n")]
    return list(dict.fromkeys(x for x in lines if 6 <= len(x) <= 45 and not re.search(r"第 ?[\d-]+ ?條", x) and x.endswith(("？", "?"))))[:4]


def write(m: LocalModel, batch: list[tuple[str, str]], sample: bool = False) -> list[str]:
    tok = m.tokenizer
    tok.padding_side = "left"
    prompts = []
    for title, content in batch:
        msgs = [{"role": "system", "content": SYSTEM}]
        for q, a in SHOTS:
            msgs += [{"role": "user", "content": "規定：" + q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": f"規定：{title}｜{rule_text(content)}"})
        prompts.append(tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False))
    x = tok(prompts, return_tensors="pt", padding=True).to(m.model.device)
    with m.torch.no_grad():
        out = m.model.generate(**x, max_new_tokens=120, pad_token_id=tok.pad_token_id or tok.eos_token_id,
                               **({"do_sample": True, "temperature": 0.8, "top_p": 0.9} if sample else {"do_sample": False}))
    return [tok.decode(row[x["input_ids"].shape[1]:], skip_special_tokens=True) for row in out]


def main() -> None:
    rules = [c for c in map(dict, LaborRetriever().conn.execute("SELECT title, heading, content FROM topic_chunks ORDER BY chunk_id")) if not is_full_text(c)]
    texts = list(dict.fromkeys((c["title"], c["content"]) for c in rules))
    done = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if len(sys.argv) > 1:
        texts, done = texts[::max(1, len(texts) // int(sys.argv[1]))], {}
    todo = sorted((t for t in texts if key(t[1]) not in done), key=lambda t: len(t[1]))
    m = LocalModel()
    start = time.time()
    for k in range(0, len(todo), 8):
        batch = todo[k:k + 8]
        for (title, content), raw in zip(batch, write(m, batch)):
            done[key(content)] = {"rule": content[:40], "ask": clean(raw)}
        if len(sys.argv) == 1:
            OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{k + len(batch)}/{len(todo)} {time.time() - start:.0f} 秒", flush=True)
    if len(sys.argv) > 1:
        print(json.dumps(list(done.values()), ensure_ascii=False, indent=1))
    # 再由 2B 檢查：這條規定不能回答的問法丟掉；一句都沒留下的，換個說法重寫，最多再兩輪
    from prompts import RANK_PROMPT
    text = {key(c): f"{t}｜{rule_text(c)}" for t, c in texts}

    def check(pairs: list[tuple[str, str]]) -> None:
        scores = m.yes_scores(RANK_PROMPT, [f"問題：{q}\n規定：{text[k]}\n這段規定能不能直接回答問題？" for k, q in pairs], 16)
        for (k, q), s in zip(pairs, scores):
            done[k].setdefault("keep", []), done[k].setdefault("drop", [])
            done[k]["keep"].append(q) if s > 0 else done[k]["drop"].append(f"{s:.2f} {q}")

    check([(k, q) for k in text for q in done[k]["ask"] if "keep" not in done[k]])
    m.torch.manual_seed(42)
    for _ in range(2):
        again = [t for t in texts if not done[key(t[1])].get("keep")]
        for k in range(0, len(again), 8):
            for (title, content), raw in zip(again[k:k + 8], write(m, again[k:k + 8], sample=True)):
                old = {x.split(" ", 1)[1] for x in done[key(content)].get("drop", [])}
                check([(key(content), q) for q in clean(raw) if q not in old])
        print("重寫", len(again), "條", flush=True)
    for v in done.values():  # 還是沒有的，留分數最高的一句
        if not v.get("keep") and v.get("drop"):
            v["keep"] = [max(v["drop"], key=lambda x: float(x.split(" ", 1)[0])).split(" ", 1)[1]]
            v["weak"] = True
    if len(sys.argv) == 1:
        OUT.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
    print("問法", sum(len(v["ask"]) for v in done.values()), "留下", sum(len(v.get("keep", [])) for v in done.values()))
    print("沒有問法的規定：", sum(not v.get("keep") for v in done.values()))


main()
