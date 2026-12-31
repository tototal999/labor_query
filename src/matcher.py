"""把一句口語問題配到題號。用訓練過的 Qwen3.5-0.8B，只選題號，不寫答案。"""
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("HF_HOME", str(ROOT / "outputs" / "hf_home"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
MODEL = ROOT / "models/match50"
CFG = json.loads((MODEL / "match.json").read_text(encoding="utf-8"))

# 常見錯字先改正再配對。照官方用詞，列同音或字形很像的寫法。放進句子會變成別的意思的不列，
# 例如「資淺」「給附（件）」「人頭保（單）」「教育應（該）」。只改錯字，不把口語換成法條用詞。
# 說明和測試見 outputs/evidence/s4_3_result.md
TYPOS = {right: wrong.split() for right, wrong in {
    "證": "証", "產": "産", "自願": "自愿",
    "資遣": "資譴 姿遣 茲遣", "資遣費": "資淺費 資遣廢 資遺費", "被資遣": "被資遺", "特休": "特修", "產檢": "產撿 產揀",
    "陪產": "培產", "育嬰": "育櫻", "育嬰假": "育英假", "育嬰留停": "育英留停", "留職停薪": "留職停新 留職停心 留值停薪 留置停薪 流職停薪",
    "失業": "失葉", "勞保": "勞寶", "勞退": "牢退 勞推", "提撥": "提播", "投保": "投寶", "離職": "離植", "曠職": "曠值 礦職 擴職",
    "加班": "加斑", "年資": "年姿", "薪資": "薪姿", "補償": "補嘗 補賞", "職災": "職栽 職哉", "退休金": "退修金 推休金"}.items()}


def fix(q: str) -> str:
    for right, wrongs in TYPOS.items():
        for w in wrongs:
            q = q.replace(w, right)
    return q


def download() -> None:
    """第一次使用時下載原始模型（約 1.7 GB），之後都不用連網。"""
    from huggingface_hub import snapshot_download
    try:
        snapshot_download(CFG["base"], revision=CFG["revision"], local_files_only=True)
    except Exception:  # 本機還沒有完整的模型
        print("第一次使用，下載模型（約 1.7 GB）…", flush=True)
        snapshot_download(CFG["base"], revision=CFG["revision"])


class Matcher:
    def __init__(self) -> None:
        download()
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer
        self.torch, self.lock = torch, threading.Lock()
        arg = {"revision": CFG["revision"], "local_files_only": True}
        self.tok = AutoTokenizer.from_pretrained(CFG["base"], **arg)
        base = AutoModelForCausalLM.from_pretrained(CFG["base"], dtype=torch.float32, **arg)
        self.model = PeftModel.from_pretrained(base, str(MODEL)).merge_and_unload().eval()
        self.marks = [self.tok.encode(m, add_special_tokens=False)[0] for m in CFG["marks"]]
        self.match("暖機")

    def match(self, q: str) -> str:
        """回傳題號；沒收錄或沒把握時回傳 NONE。"""
        x = self.tok.apply_chat_template([{"role": "system", "content": CFG["system"]}, {"role": "user", "content": fix(q)}],
                                         add_generation_prompt=True, enable_thinking=False, return_dict=False)
        with self.lock, self.torch.no_grad():
            z = self.model(input_ids=self.torch.tensor([x]), logits_to_keep=1).logits[0, -1, self.marks]
        p = z.float().softmax(-1).tolist()
        top, second = sorted(p, reverse=True)[:2]
        ok = top >= CFG["min_score"] and top - second >= CFG["min_gap"]
        return CFG["ids"][p.index(top)] if ok else "NONE"
