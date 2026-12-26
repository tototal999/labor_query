"""P10.1 四組比較：有沒有記憶模型 × 有沒有原文。四組都由 2B 自己寫答案，不經程式攔截和核對。

用法：python tools/memo_compare.py 題庫.jsonl [題庫2.jsonl …] 輸出.jsonl
"""
import json, sys, time
from pathlib import Path

sys.path.insert(0, "src")
import local_qa as L
from prompts import OOS_ANSWER, build_memory_messages, build_messages
from retrieval import LaborRetriever

MEMORY = "outputs/models/b1/planC_r16_lr2e-04_len512_full_mps/checkpoint-1010"  # 最後一輪
AS_OF = "2027-01-01"
BASE = ("你是台灣勞動法規查詢助手。用1～4句繁體中文回答，並寫出法規名稱與條號。問計算方式時只寫倍率與算式，不代算個人金額。"
        f"沒寫日期的問題以 {AS_OF} 的規定為準。")
REFUSE = f"問題不屬於勞工的勞動條件、勞保、就保、勞退，或你不知道答案時，只回答「{OOS_ANSWER}」。"
ALONE = BASE + "請憑你知道的回答。" + REFUSE
WITH_MEMORY = (BASE + "使用者附上「記憶」，那是另一個學過這些法規的模型憑記憶寫的，可能有錯。"
               "請參考記憶和你知道的來回答，不要在答案裡提到記憶。" + REFUSE)


def main() -> None:
    *sets, out = map(Path, sys.argv[1:])
    if out.exists():
        raise SystemExit(f"{out} 已存在，不重跑")
    out.parent.mkdir(parents=True, exist_ok=True)
    r, m = LaborRetriever(), L.LocalModel(L.BASE_MODEL, MEMORY)
    say = lambda system, user: m.chat([{"role": "system", "content": system}, {"role": "user", "content": user}])
    for item in (json.loads(x) for f in sets for x in f.read_text(encoding="utf-8").splitlines() if x.strip()):
        q, sec = item["question"], {}

        def timed(name, fn):
            t = time.time(); v = fn(); sec[name] = round(time.time() - t, 1); return v

        note = timed("5", lambda: m.chat(build_memory_messages(q), max_new_tokens=256, memory=True))
        text = "\n\n".join(L.gather(r, q, AS_OF).blocks)
        hint = None if OOS_ANSWER in note else note  # 記憶說不知道時不給 ④，沿用原本的流程
        ans = {"1": timed("1", lambda: say(ALONE, f"問題：{q}")),
               "2": timed("2", lambda: say(WITH_MEMORY, f"記憶：\n{note}\n\n問題：{q}")),
               "3": timed("3", lambda: m.chat(build_messages(q, text))),
               "4": timed("4", lambda: m.chat(build_messages(q, text, hint))),
               "5": note}
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps({k: item.get(k) for k in ("id", "type", "question", "expected")} | {"answers": ans, "seconds": sec},
                               ensure_ascii=False) + "\n")
        print(item["id"], sec, flush=True)


main()
