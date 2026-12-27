"""組出 50 題的訓練句，輸出 data/match/full/train.jsonl。種子句都由 Claude 寫，不用模型改寫。

每題 70 句：種子句，加上「同一組情況 × 不同問句」的分辨句。沒收錄用同樣的方法組，情況相同、問的事情不同。
"""
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import seeds50_a, seeds50_c, seeds50_d  # noqa: E401,E402
from seeds50_g import GROUPS, LEADS, NEG  # noqa: E402
from seeds50_o import BAD, MORE, OT  # noqa: E402
from seeds_pilot import CTX, CTX_ASK, NEG_TRAIN, SEED  # noqa: E402
from seeds_pilot2 import BAN2, DROP2, FIX2, NEG2, S2, SWAP2  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PER, NEG_CTX = 70, 230
rnd = random.Random(42)
norm = lambda s: re.sub(r"\W", "", s)
join = lambda o, t: f"{o}{rnd.choice(['，', '，', ' ', '，請問', '，想問'])}{t}"
S = {**seeds50_a.S, **seeds50_c.S, **seeds50_d.S}
for i in SEED:
    S[i] = [SWAP2.get(q, q) for q in SEED[i]["S"] + S2[i] + FIX2[i]]
for i in MORE:
    S[i] = MORE[i] + S[i]
IDS = sorted(S)
assert len(IDS) == 50


def lead(rows):
    """每一類都有一半的句子加上同一批開頭或結尾，比例相同；沒收錄先加在短句，拉近長度。"""
    free = [r for r in rows if not re.search("請問|想問|想知道|有人知道|你好|哈囉|你是|早安|謝謝", r["q"])]
    rnd.shuffle(free)
    if rows[0]["id"] == "NONE":
        free.sort(key=lambda r: len(r["q"]) > 9)
    for k, r in enumerate(free[:round(len(rows) * 0.45)]):
        t = LEADS[k % len(LEADS)]
        q = re.sub("[？?，。 ]+$", "", r["q"])
        if "朋友" in t and re.search("我|老婆|太太|先生|爸|媽|小孩", q):
            t = "{}？"
        if t == "{}啊" and q.endswith("嗎"):
            t = "{} 急"
        if t.startswith(("我想知道", "有人知道")) and q.startswith(("我", "公司", "老闆", "主管")):
            t = "{}，想問大家"
        r["q"] = t.format(q)


def main():
    out, seen = [], set()

    def add(rows, i, q, how):
        k = norm(q)
        if k in seen:
            return 0
        seen.add(k)
        rows.append({"id": i, "q": q, "from": how})
        return 1

    for i in IDS:
        rows = []
        seeds = S[i][:]
        rnd.shuffle(seeds)
        group = [(o, t) for ctx, asks in GROUPS for t in asks.get(i, []) for o in ctx]
        if i in OT:
            group += [(o, t) for o in OT[i][0] for t in OT[i][1]]
        if i in CTX_ASK:
            ban = set(CTX_ASK[i][0]) | set(BAN2.get(i, []))
            group += [(o, t) for o in CTX if o not in ban for t in CTX_ASK[i][1]]
            group += [(o, t) for o in SEED[i]["O"] for t in SEED[i]["T"]]
            seeds = seeds[:46]
        for q in seeds:
            add(rows, i, q, "種子")
        group = [(o, t) for o, t in group if (i, o, t) not in BAD]
        rnd.shuffle(group)
        used = Counter()
        while len(rows) < PER and group:
            # 每個情況、每個問句平均用
            o, t = min(group, key=lambda x: used[x[0]] + used[x[1]])
            group.remove((o, t))
            used[o] += 1
            used[t] += 1
            add(rows, i, join(o, t), "組合")
        lead(rows)
        out += rows
    rows = []
    asks = [q for d in (NEG_TRAIN, NEG2, NEG) for qs in d.values() for q in qs if q not in DROP2]
    for q in asks:
        add(rows, "NONE", q, "種子")
    for ctx, a in GROUPS:
        for t in a.get("NONE", []):
            for o in rnd.sample(ctx, min(3, len(ctx))):
                add(rows, "NONE", join(o, t), "組合")
    near = [q for d in (NEG_TRAIN, NEG) for t, qs in d.items() if t not in ("無關", "生活", "情況加沒收錄") for q in qs if q not in DROP2]
    allctx = CTX + [o for c, _ in GROUPS for o in c]
    for q in rnd.sample(near, NEG_CTX):
        add(rows, "NONE", join(rnd.choice(allctx), q), "組合")
    lead(rows)
    out += rows
    # 審稿後的逐句修正：null 是刪除，其他是 [題號, 改寫後的句子]
    fix = json.loads((Path(__file__).parent / "review_fixes50.json").read_text())
    miss = set(fix) - {r["q"] for r in out}
    assert not miss, miss
    done, seen = [], set()
    for r in out:
        if r["q"] in fix:
            if fix[r["q"]] is None:
                continue
            r["id"], r["q"] = fix[r["q"]]
        if norm(r["q"]) not in seen:
            seen.add(norm(r["q"]))
            done.append(r)
    out = done
    d = ROOT / "data/match/full"
    d.mkdir(parents=True, exist_ok=True)
    (d / "train.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in out))
    c = Counter(r["id"] for r in out)
    print(len(out), "句；沒收錄", c["NONE"], "；每題最少最多", min(c[i] for i in IDS), max(c[i] for i in IDS), Counter(r["from"] for r in out))
    print("不到", PER, "句：", {i: c[i] for i in IDS if c[i] < PER})


main()
