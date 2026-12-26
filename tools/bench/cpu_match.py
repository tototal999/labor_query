"""用原始 Qwen3.5-0.8B 量「只用 CPU」時配對一次要幾秒、佔多少記憶體。不看答得對不對。"""
import platform
import sys
import time

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

MODEL = "Qwen/Qwen3.5-0.8B"
REV = "2fc06364715b967f1860aea9cf38778875588b17"
SYS = "把問題配對到題號，只輸出題號或「沒收錄」。"
QS = ["老闆叫我明天不用來了，錢怎麼算", "我老公可以請陪產假幾天", "騎車上班被撞算公傷嗎", "房東不退押金怎麼辦"] * 3

print(platform.platform(), platform.processor(), "threads", torch.get_num_threads(), "torch", torch.__version__)
t = time.time()
tok = AutoTokenizer.from_pretrained(MODEL, revision=REV)
model = AutoModelForCausalLM.from_pretrained(MODEL, revision=REV, dtype=getattr(torch, sys.argv[1])).eval()
print("load+download", round(time.time() - t, 1))
secs = []
for q in QS:
    x = tok.apply_chat_template([{"role": "system", "content": SYS}, {"role": "user", "content": q}],
                                add_generation_prompt=True, enable_thinking=False, return_dict=True, return_tensors="pt")
    t = time.time()
    with torch.no_grad():
        model.generate(**x, max_new_tokens=5, do_sample=False)
    secs.append(round(time.time() - t, 2))
print(sys.argv[1], "seconds", secs, "max", max(secs))
try:
    import psutil
    m = psutil.Process().memory_info()
    print("peak GB", round(getattr(m, "peak_wset", m.rss) / 1e9, 2))
except ImportError:
    pass
