"""P10.4：2B 的上限。給 2B 完全正確的記憶，看它用不用得對。甲＝正確規定、乙＝標準答案、丙＝別題的規定（不判定）。"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, "src"); sys.path.insert(0, "tools")
import local_qa as L
from prompts import OOS_ANSWER
BASE = ("你是台灣勞動法規查詢助手。用1～4句繁體中文回答，並寫出法規名稱與條號。問計算方式時只寫倍率與算式，不代算個人金額。沒寫日期的問題以 2027-01-01 的規定為準。")
PROMPT = (BASE + "使用者附上「記憶」，那是另一個學過這些法規的模型憑記憶寫的，可能有錯。請參考記憶和你知道的來回答，不要在答案裡提到記憶。"
          f"問題不屬於勞工的勞動條件、勞保、就保、勞退，或你不知道答案時，只回答「{OOS_ANSWER}」。")  # 和 P10.1 的 ② 相同
out = Path("outputs/runs/p10_4/ceiling.jsonl")
if out.exists(): raise SystemExit("已跑過")
out.parent.mkdir(parents=True, exist_ok=True)
X = json.loads(Path("data/synth/p10_4/pick.json").read_text()); m = L.LocalModel(L.BASE_MODEL)
with out.open("w") as f:
    for n, x in enumerate(X):
        other = X[(n + 20) % len(X)]
        note = {"甲": "\n".join(x["ideal"]), "乙": x["expected"], "丙": "\n".join(other["ideal"])}
        ans = {}; t = time.time()
        for k, v in note.items():
            ans[k] = m.chat([{"role": "system", "content": PROMPT}, {"role": "user", "content": f"記憶：\n{v}\n\n問題：{x['question']}"}])
        f.write(json.dumps({"id": x["id"], "type": "in", "question": x["question"], "expected": x["expected"], "answers": ans}, ensure_ascii=False) + "\n"); f.flush()
        print(x["id"], round(time.time() - t, 1), flush=True)
