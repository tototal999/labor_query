"""50 題正式訓練：和小試（pilot.py）用同一套訓練、評分程式，換成 50 題加「沒收錄」共 51 個選項。

lock <資料夾>：讀 agy 出的 exam.out、p1.out、p2.out，檢查格式、記雜湊，刪掉太像的練習題和訓練句（只報數量，不印考題）。
train：固定設定訓練 LoRA。  dev：四種做法用練習題定門檻。  exam：用存好的門檻考一次。
"""
import hashlib
import json
import string
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pilot as p  # noqa: E402
from words50 import WORDS  # noqa: E402

ROOT = p.ROOT
D = p.D = ROOT / "data/match/full"
p.OUT = ROOT / "outputs/models/match50_r16"
p.RESULT = ROOT / "outputs/evidence/s3_full_result.json"
TH = p.TH = D / "thresholds.json"
ANS = json.loads((ROOT / "data/answers/answers.json").read_text())
IDS = p.IDS = [a["id"] for a in ANS] + ["NONE"]
TITLE = p.TITLE = {**{a["id"]: a["question"] for a in ANS}, "NONE": "沒收錄（不屬於以上任何一題）"}
p.MARK = string.ascii_uppercase + string.ascii_lowercase[:25]
assert len(IDS) == len(p.MARK) == 51 and set(WORDS) == set(IDS[:-1])
p.SYS_LIST = p.SYS_LIST.split("\n")[0] + "\n" + "\n".join(f"{m}. {TITLE[i]}" for m, i in zip(p.MARK, IDS))
p.WORDS = WORDS


def dump(name, rows):
    (D / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


def lock(raw):
    assert not (D / "lock.json").exists(), "已經鎖定過"

    def read(n):
        rows = [ln.split("\t") for ln in Path(raw, n + ".out").read_text().splitlines() if "\t" in ln]
        return [{"id": r[0].strip(), "q": r[1].strip()} for r in rows]
    exam, dev = read("exam"), read("p1") + read("p2")
    c = Counter(r["id"] for r in exam)
    assert len(exam) == 100 and c["NONE"] == 25 and set(c) == set(IDS) and max(v for k, v in c.items() if k != "NONE") == 2, "考題格式不對"
    assert len({p.norm(r["q"]) for r in exam}) == 100, "考題重複"
    assert set(r["id"] for r in dev) == set(IDS), "練習題格式不對"
    train = p.load("train.jsonl")
    dev2 = [r for r in dev if max(p.sim(r["q"], e["q"]) for e in exam) < 0.6]
    held = [r["q"] for r in exam + dev2]
    train2 = [r for r in train if max(p.sim(r["q"], q) for q in held) < 0.6]
    dump("exam.jsonl", exam); dump("dev.jsonl", dev2); dump("train_locked.jsonl", train2)
    sha = lambda n: hashlib.sha256((D / n).read_bytes()).hexdigest()
    info = {"locked_at": time.strftime("%F %T"), "exam_sha256": sha("exam.jsonl"), "train_sha256": sha("train_locked.jsonl"), "exam": 100,
            "dev": len(dev2), "dev_removed": len(dev) - len(dev2), "train": len(train2), "train_removed": len(train) - len(train2),
            "train_min_per_id": min(Counter(r["id"] for r in train2).values())}
    (D / "lock.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
    print(info)


def decide(s, th):
    """最高分要夠高，而且要贏第二名夠多，才給題號。"""
    a, b = sorted(s, reverse=True)[:2]
    k = s.index(a)
    return IDS[k] if IDS[k] != "NONE" and a >= th[0] and a - b >= th[1] else "NONE"


def dev(names):
    rows = p.load("dev.jsonl")
    res = json.loads(TH.read_text()) if TH.exists() else {}
    for n in names:
        ps, _ = p.METHODS[n](rows)
        top = sorted({round(max(s), 4) for s in ps})
        ths = [0.0] + top[::max(1, len(top) // 60)]
        gaps = [0.0, .05, .1, .15, .2, .3, .4, .5, .6, .7, .8]
        lim, best = 0.012 * len(rows), None
        for th in ths:
            for gap in gaps:
                g = p.grade(rows, [decide(s, [th, gap]) for s in ps])
                ok = g["hard"] <= lim
                key = (ok, g["right"] if ok else -g["hard"], -g["hard"])
                if best is None or key > best[0]:
                    best = (key, [th, gap], g)
        res[n] = {"th": best[1], "dev": best[2], "dev_no_threshold": p.grade(rows, [decide(s, [0, 0]) for s in ps])}
        print(n, res[n], flush=True)
        if n == "trained":
            (D / "dev_scores.json").write_text(json.dumps([{**r, "pred": decide(s, best[1]), "top": IDS[s.index(max(s))], "p": round(max(s), 3)} for r, s in zip(rows, ps)], ensure_ascii=False, indent=0))
    TH.write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    p.decide = decide
    load = p.load
    p.load = lambda n: load("train_locked.jsonl" if n == "train.jsonl" and sys.argv[1] == "train" else n)
    cmd, args = sys.argv[1], sys.argv[2:]
    {"lock": lambda: lock(args[0]), "train": p.train, "dev": lambda: dev(args or list(p.METHODS)), "exam": p.exam}[cmd]()
