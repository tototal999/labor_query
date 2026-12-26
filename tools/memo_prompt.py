"""P10.4 改提示：同樣 40 題舊題、同樣的正確規定（甲），比三種新提示。只用舊題，不碰 30 題鎖定題。"""
import json, re, sys, time
from pathlib import Path
sys.path.insert(0, "src")
import local_qa as L
from prompts import OOS_ANSWER
P1 = ("你是台灣勞動法規助手，根據「記憶」回答問題。第一句直接回答結論（是或不是、數字、期限、對象），接著寫出記憶裡支持結論的規定。"
      "問題問了幾件事，就逐件回答，相關的條件和例外都要寫。數字、期限、條號照抄記憶，不要換算、不要列算式、不要加上記憶沒有的內容。"
      f"用繁體中文，不要提到「記憶」兩個字。記憶和問題無關時，只回答「{OOS_ANSWER}」。")
SHOT = [("某圖書館規則第 8 條，逾期歸還者，每逾 1 日停止借閱權利 2 日，最長以 60 日為限；同條第 2 項規定因住院逾期者不停止借閱。\n某圖書館規則第 3 條，每人最多借 10 本。", "書晚三天還，還是可以馬上再借吧？",
         "不可以。依某圖書館規則第 8 條，逾期歸還每逾 1 日停止借閱 2 日，最長 60 日；同條第 2 項規定，因住院而逾期的不停止借閱。"),
        ("某社區規約第 5 條，住戶裝修應於 7 日前申請，並繳交保證金；違反者不得施工。", "社區裝修要多久前申請？還要做什麼？", "要在 7 日前申請，還要繳交保證金。依某社區規約第 5 條，沒有申請或沒繳保證金的，不得施工。")]
OUT = Path("outputs/runs/p10_4/prompts.jsonl")

def ask(m, kind, note, q):
    u = lambda n, x: {"role": "user", "content": f"記憶：\n{n}\n\n問題：{x}"}
    if kind == "V1": return m.chat([{"role": "system", "content": P1}, u(note, q)])
    msgs = [{"role": "system", "content": P1}, *[y for n, x, a in SHOT for y in (u(n, x), {"role": "assistant", "content": a})], u(note, q)]
    if kind == "V2": return m.chat(msgs)
    # V3：先讓 2B 逐條整理和問題有關的重點，再寫答案
    pts = m.chat([{"role": "system", "content": "逐件列出：問題問了哪幾件事；每一件在「記憶」裡的規定怎麼寫（照抄數字、期限、條號、條件）。一件一行，不要下結論，不要加記憶沒有的內容。"}, u(note, q)])
    return m.chat(msgs[:-1] + [{"role": "user", "content": f"記憶：\n{note}\n\n整理：\n{pts}\n\n問題：{q}"}])

if __name__ == "__main__":
    if OUT.exists(): raise SystemExit("已跑過")
    X = json.loads(Path("data/synth/p10_4/pick.json").read_text()); m = L.LocalModel(L.BASE_MODEL)
    with OUT.open("w") as f:
        for x in X:
            t = time.time(); a = {k: ask(m, k, "\n".join(x["ideal"]), x["question"]) for k in ("V1", "V2", "V3")}
            f.write(json.dumps({"id": x["id"], "type": "in", "question": x["question"], "expected": x["expected"], "answers": a}, ensure_ascii=False) + "\n"); f.flush()
            print(x["id"], round(time.time() - t, 1), flush=True)
