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
# 每條規定：誰會問、問題一定要提到的事（避免含糊）、不能出現的事（避免問到別條）
HINT = [("要請事假的員工", "事假", "受傷|生病|發燒|小孩|照顧"), ("要請生理假的女性員工", "生理假|月經|生理期", "受傷|手腳"), ("平日（星期一到五）下班後加班的員工", "加班", "週末|假日|休息日|獎金|月薪"),
        ("要被公司資遣的員工，或要資遣員工的主管", "資遣|裁員|裁掉|不要我", "辭職|辭呈|離職信|自己走|找工作"), ("想知道加班時數上限的員工", "加班", "加班費|多少錢|調休"),
        ("想提前領勞保老年年金的人", "年金", "離職"), ("被公司裁員、要領失業給付的人", "失業", "辭職|自願"), ("適用勞退新制、被公司資遣的員工", "資遣費|遣散費", "調走|辭職"),
        ("在意勞工退休金提繳的員工或老闆", "退休金|勞退|提繳", "公積金|勞保"), ("正在領失業給付、剛找到新工作並開始上班的人", "新工作|上班|再就業|錄取|找到工作|到職", "管委會|人社|辭職")]
AVOID = re.compile("管委|人社|工作局|公積金|調休|社區|住戶|搬")

def traditional(t):
    try: t.encode("big5"); return True
    except UnicodeEncodeError: return False
bi = lambda t: {t[i:i + 2] for i in range(len(t) - 1)}
norm = lambda t: re.sub(r"\W", "", t)
def close(a, b, lim):
    a, b = norm(a), norm(b); return difflib.SequenceMatcher(None, a, b).ratio() >= lim or len(bi(a) & bi(b)) / max(1, min(len(bi(a)), len(bi(b)))) >= lim
m = L.LocalModel(L.BASE_MODEL); tok = m.tokenizer; tok.padding_side = "left"; m.torch.manual_seed(int(sys.argv[1]))
KEEP = json.loads((D / "keep.json").read_text())  # 前一輪 agy 審過可以留的
got, dropped = {i: list(KEEP.get(str(i), [])) for i in range(len(rules))}, {"太像測試題": 0, "重複": 0, "2B 判斷規定答不了": 0, "太含糊，分不出是哪條": 0}
for rnd in range(6):
    jobs = [(i, s) for i in got if len(got[i]) < WANT + 6 for s in STYLE]
    if not jobs: break
    for k in range(0, len(jobs), 12):
        b = jobs[k:k + 12]
        x = tok([tok.apply_chat_template([{"role": "system", "content": SYSTEM.format(s)}, *[y for q, a in SHOTS for y in ({"role": "user", "content": "規定：" + q}, {"role": "assistant", "content": a})], {"role": "user", "content": f"規定：{rules[i]['topic']}｜{rules[i]['rule']}\n（發問的人是{HINT[i][0]}。每個問題都要提到「{HINT[i][1].split('|')[0]}」。）"}],
                 tokenize=False, add_generation_prompt=True, enable_thinking=False) for i, s in b], return_tensors="pt", padding=True).to(m.model.device)
        with m.torch.no_grad(): out = m.model.generate(**x, max_new_tokens=220, do_sample=True, temperature=0.9, top_p=0.95, pad_token_id=tok.pad_token_id)
        cand = []
        for (i, _), row in zip(b, out):
            for q in tok.decode(row[x["input_ids"].shape[1]:], skip_special_tokens=True).split("\n"):
                q = re.sub(r"^[\s\d.、)）・*-]+", "", q).strip().strip("「」")
                if 8 <= len(q) <= 45 and q.endswith(("？", "?")) and not re.search(r"第 ?\d+ ?條", q) and traditional(q) and not re.search("[a-zA-Z]", q) and not AVOID.search(q) and re.search(HINT[i][1], q) and not re.search(HINT[i][2], q): cand.append((i, q))
        cand = list(dict.fromkeys(cand))
        ask = lambda q, r: f"問題：{q}\n規定：{r['topic']}｜{r['rule']}\n這段規定能不能直接回答問題？"
        own = m.yes_scores(RANK_PROMPT, [ask(q, rules[i]) for i, q in cand], 16) if cand else []
        ok = [(i, q, v) for (i, q), v in zip(cand, own) if v > 0]
        dropped["2B 判斷規定答不了"] += len(cand) - len(ok)
        # 和另外 9 條比，2B 要能認出是這一條，太含糊的不收
        rest = m.yes_scores(RANK_PROMPT, [ask(q, r) for i, q, _ in ok for j, r in enumerate(rules) if j != i], 16) if ok else []
        for n, (i, q, v) in enumerate(ok):
            if len(got[i]) >= WANT + 8: continue
            if max(rest[n * 9:n * 9 + 9]) >= v: dropped["太含糊，分不出是哪條"] += 1
            elif any(close(q, t, .75) for t in tests): dropped["太像測試題"] += 1
            elif any(close(q, o, .85) for o in got[i]): dropped["重複"] += 1
            else: got[i].append(q)
        print("  ", rnd, k, [len(v) for v in got.values()], flush=True)
    print(rnd, [len(v) for v in got.values()], dropped, flush=True)
(D / "pool.json").write_text(json.dumps(got, ensure_ascii=False, indent=1))  # 送 agy 審後，由 memo_pack.py 組成訓練檔
print("候選", sum(map(len, got.values())))
