"""10 題小試：鎖定考題、去重、訓練、評測。標準見 docs/S3_PILOT.md。

lock：檢查考題格式、記雜湊，刪掉和考題或練習題太像的訓練句（只報數量，不印考題）。
第 2 輪加 --round 2：檔案放 data/match/pilot2，練習題是第 1 輪的練習題加第 1 輪考過的題目。第 1 輪的檔案不動。
train：用固定設定訓練 LoRA。  dev：四種做法用練習題定門檻並存檔。  exam：用存好的門檻考一次。
"""
import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("HF_HOME", str(ROOT / "outputs" / "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")

D1 = ROOT / "data/match/pilot"
ROUND = 2 if "--round" in sys.argv and sys.argv[sys.argv.index("--round") + 1] == "2" else 1
D = ROOT / "data/match/pilot2" if ROUND == 2 else D1
OUT = ROOT / ("outputs/models/pilot2_match_r16" if ROUND == 2 else "outputs/models/pilot_match_r16")
RESULT = ROOT / ("outputs/evidence/s3_pilot2_result.json" if ROUND == 2 else "outputs/evidence/s3_pilot_result.json")
TH = D / "thresholds.json"
BASE, REV = "Qwen/Qwen3.5-0.8B", "2fc06364715b967f1860aea9cf38778875588b17"
IDS = ["A01", "A04", "A06", "A08", "A09", "B04", "B05", "E03", "E04", "E05", "NONE"]
TITLE = {
    "A01": "被公司資遣，可以拿多少資遣費？", "A04": "公司說我犯大錯要直接開除我、不給資遣費，可以嗎？",
    "A06": "公司欠薪或違法，我可以馬上走並要資遣費嗎？", "A08": "我這樣離職，可以領失業給付嗎？",
    "A09": "失業給付可以領多少？領幾個月？", "B04": "生病住院不能上班，勞保可以領錢嗎？",
    "B05": "工作時受傷，可以領什麼？公司要給什麼？", "E03": "平日加班，加班費怎麼算？",
    "E04": "休息日去上班，加班費怎麼算？", "E05": "國定假日去上班，薪水怎麼算？", "NONE": "沒收錄（不屬於以上任何一題）",
}
MARK = "ABCDEFGHIJK"  # 11 個選項各用一個單一 token
SYS = "把問題配到題號，只輸出代號。"
SYS_LIST = "下面是題目清單。看使用者的問題最符合哪一題，只輸出代號；都不符合就輸出「沒收錄」的代號。\n" + "\n".join(
    f"{m}. {TITLE[i]}" for m, i in zip(MARK, IDS))
# 同義詞清單：不看練習題和考題，只照題目寫
WORDS = {
    "A01": "資遣費 遣散費 裁員 裁掉 資遣 多少", "A04": "開除 解僱 曠職 犯錯 重大過失 違規 革職", "A06": "欠薪 沒發薪水 違法 馬上走 立刻走 減薪 拖薪水",
    "A08": "失業給付 失業補助 失業金 可以領 資格 條件 非自願", "A09": "失業給付 失業補助 失業金 多少 幾個月 多久 幾成",
    "B04": "住院 生病 開刀 傷病給付 勞保", "B05": "職災 工傷 工作受傷 上班受傷 公傷 醫藥費 受傷", "E03": "平日 加班 加班費 下班後 小時",
    "E04": "休息日 星期六 禮拜六 週六 六日 排休 例假", "E05": "國定假日 過年 中秋 端午 元旦 國慶 勞動節 清明 初一",
}


def load(n):
    return [json.loads(x) for x in (D / n).read_text().splitlines()]


def norm(s):
    return re.sub(r"\W", "", s)


def grams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def sim(a, b):
    a, b = grams(a), grams(b)
    return len(a & b) / len(a | b)


def lock(raw):
    assert not (D / "lock.json").exists(), "已經鎖定過"
    for name in ("exam", "dev") if ROUND == 1 else ("exam",):
        rows = [ln.split("\t") for ln in Path(raw, f"{name}.raw").read_text().splitlines() if "\t" in ln]
        rows = [{"id": a.strip(), "q": b.strip()} for a, b in rows]
        c = Counter(r["id"] for r in rows)
        assert c == {**{i: 5 for i in IDS[:-1]}, "NONE": 30}, (name, c)
        assert len({norm(r["q"]) for r in rows}) == 80, name
        (D / f"{name}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    if ROUND == 2:
        old = [json.loads(x) for n in ("dev", "exam") for x in (D1 / f"{n}.jsonl").read_text().splitlines()]
        # 問「例假上班」卻標成 E05 的題目標法有爭議（E04 的答案才寫例假），不拿來調門檻
        old = [r for r in old if not (r["id"] == "E05" and "例假" in r["q"])]
        (D / "dev.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in old))
    exam, dev, train = load("exam.jsonl"), load("dev.jsonl"), load("train.jsonl")
    keep_dev = [r for r in dev if max(sim(r["q"], e["q"]) for e in exam) < 0.6]
    held = [r["q"] for r in exam + keep_dev]
    keep = [r for r in train if max(sim(r["q"], q) for q in held) < 0.6]
    for n, rows in (("dev.jsonl", keep_dev), ("train.jsonl", keep)):
        (D / n).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    info = {"locked_at": time.strftime("%F %T"), "exam_sha256": hashlib.sha256((D / "exam.jsonl").read_bytes()).hexdigest(),
            "exam": 80, "dev": len(keep_dev), "dev_removed": len(dev) - len(keep_dev), "train": len(keep), "train_removed": len(train) - len(keep)}
    (D / "lock.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
    print(info)


def setup(adapter, device, dtype):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(BASE, revision=REV)
    ids = [tok.encode(m, add_special_tokens=False) for m in MARK]
    assert all(len(i) == 1 for i in ids)
    model = AutoModelForCausalLM.from_pretrained(BASE, revision=REV, dtype=getattr(torch, dtype)).to(device)
    if adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, adapter).merge_and_unload()
    return tok, model, torch.tensor([i[0] for i in ids], device=device)


def encode(tok, system, q):
    return tok.apply_chat_template([{"role": "system", "content": system}, {"role": "user", "content": q}],
                                   add_generation_prompt=True, enable_thinking=False, return_dict=False)


def train():
    import torch
    from peft import LoraConfig, get_peft_model
    random.seed(42)
    torch.manual_seed(42)
    rows = load("train.jsonl")
    tok, model, marks = setup(None, "mps", "float32")
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, task_type="CAUSAL_LM", target_modules=[
        "q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj", "in_proj_qkv", "in_proj_z", "out_proj"]))
    cnt = Counter(r["id"] for r in rows)
    w = torch.tensor([len(rows) / len(IDS) / cnt[i] for i in IDS], device="mps")
    data = [(encode(tok, SYS, r["q"]), IDS.index(r["id"])) for r in rows]
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=1e-4, weight_decay=0.01)
    epochs, bs = 4, 8
    total = epochs * -(-len(data) // bs)
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min((s + 1) / 20, max(0.0, (total - s) / total)))
    model.train()
    t0, step = time.time(), 0
    for ep in range(epochs):
        random.shuffle(data)
        tot = 0.0
        for i in range(0, len(data), bs):
            b = data[i:i + bs]
            n = max(len(x) for x, _ in b)
            ids = torch.tensor([[tok.pad_token_id] * (n - len(x)) + x for x, _ in b], device="mps")
            mask = torch.tensor([[0] * (n - len(x)) + [1] * len(x) for x, _ in b], device="mps")
            y = torch.tensor([k for _, k in b], device="mps")
            z = model(input_ids=ids, attention_mask=mask, logits_to_keep=1).logits[:, -1, marks].float()
            loss = torch.nn.functional.cross_entropy(z, y, weight=w, label_smoothing=0.05)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            opt.step(); sched.step(); opt.zero_grad()
            tot += loss.item(); step += 1
            if step % 20 == 0:
                print(step, "/", total, round(loss.item(), 3), f"{(time.time() - t0) / step:.2f}s/step", flush=True)
        print("epoch", ep + 1, "loss", round(tot / -(-len(data) // bs), 3), flush=True)
    model.save_pretrained(OUT)
    print("done", round(time.time() - t0), "s")


def score_llm(rows, adapter, system, device="cpu"):
    import torch
    tok, model, marks = setup(adapter, device, "float32")
    model.eval()
    torch.set_num_threads(4)
    out, secs = [], []
    for r in rows:
        t = time.time()
        x = torch.tensor([encode(tok, system, r["q"])], device=device)
        with torch.no_grad():
            p = model(input_ids=x, logits_to_keep=1).logits[0, -1, marks].float().softmax(-1).tolist()
        secs.append(time.time() - t)
        out.append(p)
    return out, secs


def score_words(rows):
    out = []
    for r in rows:
        s = [sum(len(k) for k in WORDS[i].split() if k in r["q"]) for i in IDS[:-1]]
        out.append([x / 10 for x in s] + [0.0])
    return out, []


def score_bge(rows):
    import torch
    from transformers import AutoModel, AutoTokenizer
    n, v = "BAAI/bge-small-zh-v1.5", "7999e1d3359715c523056ef9478215996d62a620"
    tok, m = AutoTokenizer.from_pretrained(n, revision=v), AutoModel.from_pretrained(n, revision=v).eval()

    def emb(t):
        with torch.no_grad():
            return torch.nn.functional.normalize(m(**tok(t, return_tensors="pt", padding=True, truncation=True)).last_hidden_state[:, 0], dim=-1)
    return [[*x, 0.0] for x in (emb([r["q"] for r in rows]) @ emb([TITLE[i] for i in IDS[:-1]]).T).tolist()], []


METHODS = {"trained": lambda r: score_llm(r, OUT, SYS), "untrained": lambda r: score_llm(r, None, SYS_LIST), "words": score_words, "bge": score_bge}


def decide(p, th):
    k = max(range(len(p)), key=p.__getitem__)
    return IDS[k] if IDS[k] != "NONE" and p[k] >= th else "NONE"


def grade(rows, preds):
    good = sum(r["id"] == p for r, p in zip(rows, preds))
    wrong = sum(p != "NONE" and p != r["id"] for r, p in zip(rows, preds))
    false = sum(p != "NONE" and r["id"] == "NONE" for r, p in zip(rows, preds))
    return {"right": good, "hard": wrong, "none_answered": false, "missed": len(rows) - good - wrong, "n": len(rows)}


def dev(names):
    rows = load("dev.jsonl")
    res = json.loads(TH.read_text()) if TH.exists() else {}
    for n in names:
        ps, _ = METHODS[n](rows)
        best = None
        for th in sorted({round(max(p), 4) for p in ps} | {0.0}):
            g = grade(rows, [decide(p, th) for p in ps])
            # 硬答 2% 以內優先，再比答對題數；都達不到時，硬答越少越好
            key = (g["hard"] <= 0.02 * len(rows), g["right"] if g["hard"] <= 0.02 * len(rows) else -g["hard"], g["right"])
            if best is None or key > best[0]:
                best = (key, th, g)
        res[n] = {"th": best[1], "dev": best[2]}
        print(n, res[n], flush=True)
    TH.write_text(json.dumps(res, ensure_ascii=False, indent=1))


def exam():
    out = RESULT
    assert not out.exists(), "小考只能跑一次"
    info = json.loads((D / "lock.json").read_text())
    assert hashlib.sha256((D / "exam.jsonl").read_bytes()).hexdigest() == info["exam_sha256"]
    rows, th = load("exam.jsonl"), json.loads(TH.read_text())
    res = {}
    for n, f in METHODS.items():
        ps, secs = f(rows)
        preds = [decide(p, th[n]["th"]) for p in ps]
        res[n] = {**grade(rows, preds), "per_id": {i: sum(r["id"] == p == i for r, p in zip(rows, preds)) for i in IDS}, "th": th[n]["th"],
                  "sec_p95": round(sorted(secs)[int(len(secs) * .95) - 1], 2) if secs else None, "sec_max": round(max(secs), 2) if secs else None,
                  "items": [{**r, "pred": p, "p": round(max(s), 3)} for r, p, s in zip(rows, preds, ps)]}
        print(n, {k: v for k, v in res[n].items() if k != "items"}, flush=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("cmd")
    a.add_argument("args", nargs="*")
    a.add_argument("--round", default="1", choices=["1", "2"])
    a = a.parse_args()
    {"lock": lambda: lock(a.args[0]), "train": train, "dev": lambda: dev(a.args or list(METHODS)), "exam": exam}[a.cmd]()
