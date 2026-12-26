"""組出 10 題小試的訓練句：種子句、情況×問句、本機 2B 改寫。輸出 data/match/pilot/train.jsonl。

加參數 2 是第 2 輪：多用 seeds_pilot2.py 的句子，輸出 data/match/pilot2/train.jsonl。第 1 輪的檔案不動。
"""
import json
import os
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("HF_HOME", str(ROOT / "outputs" / "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
import torch  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from seeds_pilot import CTX, CTX_ASK, IDS, NEG_TRAIN, SEED  # noqa: E402

R2 = sys.argv[1:] == ["2"]
PER, NEG_N = (90, 9999) if R2 else (60, 250)
DST = ROOT / "data/match" / ("pilot2" if R2 else "pilot")
if R2:
    from seeds_pilot2 import BAN2, DROP2, FIX2, LEAD2, NEG2, S2, SWAP2
    CTX_ASK = {i: (sorted(set(b) | set(BAN2.get(i, []))), t) for i, (b, t) in CTX_ASK.items()}
WRAPS = ["請問{}", "想問一下{}", "{}，謝謝", "有人知道{}", "我想知道{}", "{}？"]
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
    if R2:  # 第 2 輪沿用第 1 輪留下的 2B 改寫，新句子不再改寫
        negs += [("第2輪" + t, q) for t, qs in NEG2.items() for q in qs]
        negs = [(t, q) for t, q in negs if q not in DROP2]
        good = [(i, q) for i, q in good if not ("勞保費" in q or "自付額" in q)]
        for i in IDS:
            SEED[i]["S"] = [SWAP2.get(q, q) for q in SEED[i]["S"] + S2[i] + FIX2[i]]
    rows, seen = [], set()

    def add(i, q, how):
        k = re.sub(r"\W", "", q)
        if k in seen:
            return False
        seen.add(k)
        rows.append({"id": i, "q": q, "from": how})
        return True

    def wrap(i):
        """每一類都把 45% 的句子加上同一批開頭或結尾，比例一樣，免得模型用「謝謝」這種字猜答案。"""
        mine = [r for r in rows if r["id"] == i]
        rnd.shuffle(mine)
        if R2:
            free = [r for r in mine if not re.search("請問|想問|想知道|有人知道|你好|哈囉|你是", r["q"])]
            free.sort(key=lambda r: i == "NONE" and len(r["q"]) > 11)
            for k, r in enumerate(free[:round(len(mine) * 0.13)]):
                r["q"] = LEAD2[k % 4].format(r["q"])
                mine.remove(r)
        for k, r in enumerate(mine[:round(len(mine) * (0.37 if R2 else 0.45))]):
            t = WRAPS[k % len(WRAPS)]
            q = re.sub("[？?，。 ]+$", "", r["q"])
            if R2 and t.startswith(("有人知道", "我想知道")) and q.startswith(("我", "公司", "老闆", "主管")):
                t = "{}，想問大家"
            if t.startswith(("請問", "想問", "我想知道", "有人知道")) and re.search("請問|想問|想知道|有人知道", q):
                t = "{}，謝謝"
            if R2 and "大家" in t and "想問" in q:
                t = "{}，謝謝"
            if t.startswith("有人知道") and not R2:
                q = re.sub("嗎$", "", q)
            r["q"] = t.format(q)

    used = Counter()
    for i in sorted(IDS, key=lambda i: -len(CTX_ASK[i][0])):
        n = sum(add(i, q, "種子") for q in SEED[i]["S"])
        n += sum(add(i, q, "2B改寫") for j, q in good if j == i)
        combo = [f"{o}{rnd.choice(['，', ' ', '，請問', '，想問'])}{t}" for o in SEED[i]["O"] for t in SEED[i]["T"]]
        rnd.shuffle(combo)
        ban, asks = CTX_ASK[i]
        for k in range(12):
            o = min((c for c in CTX if c not in ban), key=lambda c: (used[c], rnd.random()))
            used[o] += 1
            n += add(i, f"{o}{rnd.choice(['，', ' ', '，請問', '，想問'])}{asks[k % 4]}", "組合")
        for q in combo:
            if n >= PER:
                break
            n += add(i, q, "組合")
        wrap(i)
    n = sum(add("NONE", q, "種子") for _, q in negs) + sum(add("NONE", q, "2B改寫") for j, q in good if j == "NONE")
    # 和十題一樣用「情況＋問句」組合；情況也會提到資遣、薪水，問的事情才決定有沒有收錄
    more = [f"{o}{rnd.choice(['，', ' ', '，請問', '，想問'])}{q}" for o in CTX for t, q in negs if t not in ("無關", "情況加沒收錄", "工資墊償") and not t.startswith("第2輪")]
    rnd.shuffle(more)
    if R2:  # 情況開頭的比例和十題相近（約 15%）
        more = more[:45]
    for q in more:
        if n >= NEG_N:
            break
        n += add("NONE", q, "組合")
    wrap("NONE")
    DST.mkdir(exist_ok=True)
    p = DST / "train.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    print(Counter(r["id"] for r in rows), Counter(r["from"] for r in rows), "2B 改寫留用", len(good), "/", len(src))


main()
