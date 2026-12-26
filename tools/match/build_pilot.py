"""組出 10 題小試的訓練句：種子句、情況×問句、本機 2B 改寫。輸出 data/match/pilot/train.jsonl。"""
import json
import os
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("HF_HOME", str(ROOT / "outputs" / "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
import torch  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from seeds_pilot import IDS, NEG_ASK, NEG_TRAIN, SEED  # noqa: E402

PER, NEG_N = 60, 250
SYS = "把使用者的問題換一種說法，意思完全一樣，用台灣人聊天的口語。數字、天數、身分和情況都不能改，不要回答問題。只輸出一句問題。"


def rewrite(qs, bs=16):
    name = "Qwen/Qwen3.5-2B"
    tok = AutoTokenizer.from_pretrained(name, padding_side="left")
    model = AutoModelForCausalLM.from_pretrained(name, dtype=torch.float16).to("mps").eval()
    torch.manual_seed(42)
    out = []
    for i in range(0, len(qs), bs):
        texts = [tok.apply_chat_template([{"role": "system", "content": SYS}, {"role": "user", "content": q}],
                                         tokenize=False, add_generation_prompt=True, enable_thinking=False) for q in qs[i:i + bs]]
        x = tok(texts, return_tensors="pt", padding=True).to("mps")
        with torch.no_grad():
            y = model.generate(**x, max_new_tokens=48, do_sample=True, temperature=0.8, top_p=0.9)
        out += [t.strip().split("\n")[0] for t in tok.batch_decode(y[:, x["input_ids"].shape[1]:], skip_special_tokens=True)]
    return out


def ok(src, new):
    """改寫要是一句短問題，數字和原句一樣，沒有簡體常見字。"""
    nums = lambda s: sorted(re.findall(r"\d+", s))
    return 4 <= len(new) <= 60 and new != src and nums(src) == nums(new) and not set("吗问钱资给应谁还没领险发这个样时间会说为开从对办员单") & set(new)


def close(new, srcs):
    """2B 常把問題改成回答或換了意思，只留和種子句很像、沒有多加稱呼的。"""
    g = lambda s: {s[i:i + 2] for i in range(len(s) - 1)}
    c = lambda s: re.sub(r"\W", "", s)
    best = max(srcs, key=lambda q: len(g(c(q)) & g(c(new))) / len(g(c(q)) | g(c(new))))
    a, b = g(c(best)), g(c(new))
    extra = [w for w in ("您", "你", "老闆", "各位", "喔", "！", "「") if w in new and w not in best]
    return not extra and len(a & b) / len(a | b) >= 0.4


def main():
    rnd = random.Random(42)
    negs = [(t, q) for t, qs in NEG_TRAIN.items() for q in qs]
    src = [(i, q) for i in IDS for q in SEED[i]["S"]] + [("NONE", q) for _, q in negs]
    cache = ROOT / "data/match/pilot/rewrite_2b.jsonl"
    if not cache.exists():
        new = rewrite([q for _, q in src])
        cache.write_text("".join(json.dumps({"id": i, "q": n}, ensure_ascii=False) + "\n" for (i, q), n in zip(src, new) if ok(q, n)))
    raw = [tuple(json.loads(x).values()) for x in cache.read_text().splitlines()]
    good = [(i, n) for i, n in raw if close(n, [q for j, q in src if j == i])]
    rows, seen = [], set()

    def add(i, q, how):
        k = re.sub(r"\W", "", q)
        if k in seen:
            return False
        seen.add(k)
        rows.append({"id": i, "q": q, "from": how})
        return True

    for i in IDS:
        n = sum(add(i, q, "種子") for q in SEED[i]["S"])
        n += sum(add(i, q, "2B改寫") for j, q in good if j == i)
        combo = [f"{o}{rnd.choice(['，', ' ', '，請問', '，想問'])}{t}" for o in SEED[i]["O"] for t in SEED[i]["T"]]
        rnd.shuffle(combo)
        for q in combo:
            if n >= PER:
                break
            n += add(i, q, "組合")
    n = sum(add("NONE", q, "種子") for _, q in negs) + sum(add("NONE", q, "2B改寫") for j, q in good if j == "NONE")
    while n < NEG_N:
        n += add("NONE", rnd.choice(NEG_ASK).format(rnd.choice(negs)[1]), "組合")
    p = ROOT / "data/match/pilot/train.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    from collections import Counter
    print(Counter(r["id"] for r in rows), Counter(r["from"] for r in rows), "2B 改寫留用", len(good), "/", len(src))


main()
