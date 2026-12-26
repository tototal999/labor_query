"""P10.2：本機 2B 替 10 條規定各寫約 20 種問法，組成實驗組與對照組訓練檔。只用測試題來排除太像的問法。"""
import json, random, re, sys, difflib
from pathlib import Path
sys.path.insert(0, "src")
import local_qa as L
from prompts import RANK_PROMPT
D = Path("data/synth/p10_2"); WANT = 20
rules = json.loads((D / "rules.json").read_text()); tests = [json.loads(l)["question"] for l in open("data/eval/memo_30.jsonl")]
STYLE = ["簡短直接地問", "先講自己的情況（年資、天數、年紀可以自己編），再問", "用「可以嗎」「對嗎」「是不是」來問", "只問其中一個數字、期限或比例",
         "換一種說法，少用規定裡的原詞", "像家人或同事替別人問"]
SYSTEM = ("你是一般台灣上班族。看完一條規定後，寫出 6 個會用這條規定來回答的問題，像平常跟朋友聊天那樣問。\n問法：{}。\n"
          "規則：每個問題都要讓人一看就知道在問哪件事（例如要講出是哪種假、哪種錢）；問的內容規定裡要有答案；6 個問題問不同的地方；"
          "不要寫條號；不要寫答案；每行一個問題。")
SHOTS = [("搬家通知｜住戶遷出時，應於 15 日前以書面通知管理委員會。",
          "我要搬走了，要提早多久跟管委會講？\n搬家前口頭跟管委會說一聲就可以嗎？\n我月底要搬，十天前才通知管委會來得及嗎？\n搬出社區要通知誰？\n搬家通知一定要寫成書面嗎？\n我媽下個月要搬出社區，最晚幾天前要通知？")]
SIMPLE = re.compile(r"[a-zA-Z们这请吗经难时长发给费资员应该让还说话对间会产业险务单动]")  # 英文或簡體字
bi = lambda t: {t[i:i + 2] for i in range(len(t) - 1)}
norm = lambda t: re.sub(r"\W", "", t)
def close(a, b, lim):
    a, b = norm(a), norm(b); return difflib.SequenceMatcher(None, a, b).ratio() >= lim or len(bi(a) & bi(b)) / max(1, min(len(bi(a)), len(bi(b)))) >= lim
m = L.LocalModel(L.BASE_MODEL); tok = m.tokenizer; tok.padding_side = "left"; m.torch.manual_seed(102)
got, dropped = {i: [] for i in range(len(rules))}, {"太像測試題": 0, "重複": 0, "2B 判斷規定答不了": 0, "太含糊，分不出是哪條": 0}
for rnd in range(6):
    jobs = [(i, s) for i in got if len(got[i]) < WANT for s in STYLE]
    if not jobs: break
    for k in range(0, len(jobs), 12):
        b = jobs[k:k + 12]
        x = tok([tok.apply_chat_template([{"role": "system", "content": SYSTEM.format(s)}, *[y for q, a in SHOTS for y in ({"role": "user", "content": "規定：" + q}, {"role": "assistant", "content": a})], {"role": "user", "content": f"規定：{rules[i]['topic']}｜{rules[i]['rule']}"}],
                 tokenize=False, add_generation_prompt=True, enable_thinking=False) for i, s in b], return_tensors="pt", padding=True).to(m.model.device)
        with m.torch.no_grad(): out = m.model.generate(**x, max_new_tokens=220, do_sample=True, temperature=0.9, top_p=0.95, pad_token_id=tok.pad_token_id)
        cand = []
        for (i, _), row in zip(b, out):
            for q in tok.decode(row[x["input_ids"].shape[1]:], skip_special_tokens=True).split("\n"):
                q = re.sub(r"^[\s\d.、)）・*-]+", "", q).strip().strip("「」")
                if 8 <= len(q) <= 45 and q.endswith(("？", "?")) and not re.search(r"第 ?\d+ ?條", q) and not SIMPLE.search(q): cand.append((i, q))
        cand = list(dict.fromkeys(cand))
        ask = lambda q, r: f"問題：{q}\n規定：{r['topic']}｜{r['rule']}\n這段規定能不能直接回答問題？"
        own = m.yes_scores(RANK_PROMPT, [ask(q, rules[i]) for i, q in cand], 16) if cand else []
        ok = [(i, q, v) for (i, q), v in zip(cand, own) if v > 0]
        dropped["2B 判斷規定答不了"] += len(cand) - len(ok)
        # 和另外 9 條比，2B 要能認出是這一條，太含糊的不收
        rest = m.yes_scores(RANK_PROMPT, [ask(q, r) for i, q, _ in ok for j, r in enumerate(rules) if j != i], 16) if ok else []
        for n, (i, q, v) in enumerate(ok):
            if len(got[i]) >= WANT + 4: continue
            if max(rest[n * 9:n * 9 + 9]) >= v: dropped["太含糊，分不出是哪條"] += 1
            elif any(close(q, t, .75) for t in tests): dropped["太像測試題"] += 1
            elif any(close(q, o, .85) for o in got[i]): dropped["重複"] += 1
            else: got[i].append(q)
        print("  ", rnd, k, [len(v) for v in got.values()], flush=True)
    print(rnd, [len(v) for v in got.values()], dropped, flush=True)
rng = random.Random(102); big, small = [], []
for i, qs in got.items():
    r = rules[i]; ans = f"依{r['article']}，{r['rule']}"; rng.shuffle(qs); qs = qs[:WANT]
    rec = lambda q, n: {"id": f"p{i:02d}-{n:02d}", "type": "colloquial", "question": q, "answer": ans}
    big += [rec(q, n) for n, q in enumerate(qs)]; small += [rec(q, n) for n, q in enumerate(qs[:3 if i % 2 == 0 else 2])]
for n, v in (("many", big), ("few", small)): (D / f"{n}.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in v) + "\n")
print("實驗組", len(big), "對照組", len(small))
