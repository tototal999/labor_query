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
        x = self.tok.apply_chat_template([{"role": "system", "content": CFG["system"]}, {"role": "user", "content": q}],
                                         add_generation_prompt=True, enable_thinking=False, return_dict=False)
        with self.lock, self.torch.no_grad():
            z = self.model(input_ids=self.torch.tensor([x]), logits_to_keep=1).logits[0, -1, self.marks]
        p = z.float().softmax(-1).tolist()
        top, second = sorted(p, reverse=True)[:2]
        ok = top >= CFG["min_score"] and top - second >= CFG["min_gap"]
        return CFG["ids"][p.index(top)] if ok else "NONE"
