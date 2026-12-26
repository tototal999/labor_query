from __future__ import annotations

"""記憶模型微調（問題→答案，不附原文）：適配本機（Mac mini M4、16GB 統合記憶體、MPS，無 CUDA）。
- 沒有 CUDA → 不使用 Unsloth，改用 transformers + peft 的同一組 LoRA 設定
- optim 用 adamw_torch（bitsandbytes 8-bit 只有 CUDA 實作）
- 顯存以 torch.mps 的 API 量測
"""

import argparse
import json
import os
import random
import re
import time
from pathlib import Path
from typing import Any

# 基底模型用本機快取；新電腦第一次下載時自行設 HF_HUB_OFFLINE=0
# 模型放專案內：~/.cache/huggingface 每天 01:45 會被本機維護腳本清空
os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parent.parent / "outputs" / "hf_home"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")

import torch
from datasets import Dataset
from peft import LoraConfig, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    DataCollatorForSeq2Seq,
    Trainer,
    TrainingArguments,
)

from prompts import OOS_ANSWER, build_memory_messages

SMOKE_SIZE = 100
SMOKE_PASS_RATE = 0.8  # 試訓後，訓練題的來源標記至少要對八成

BASE_MODELS = {
    "A": "Qwen/Qwen2.5-0.5B-Instruct",
    "B": "Qwen/Qwen3.5-2B",
    "C": "Qwen/Qwen3.5-0.8B",
}

LORA_TARGETS = [
    "q_proj",
    "k_proj",
    "v_proj",
    "o_proj",
    "gate_proj",
    "up_proj",
    "down_proj",
    # Qwen3.5 每 4 層有 3 層是 Gated DeltaNet，沒有 q/k/v/o_proj，要另外列出
    "in_proj_qkv",
    "in_proj_z",
    "out_proj",
]


def pick_device() -> str:
    """CUDA 優先；macOS Apple Silicon 走 MPS；都沒有才用 CPU。"""
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def memory_report(device: str) -> str:
    if device == "cuda":
        alloc = torch.cuda.max_memory_allocated() / 1024**3
        resv = torch.cuda.max_memory_reserved() / 1024**3
        return f"cuda max_memory_allocated={alloc:.2f} GB, max_memory_reserved={resv:.2f} GB"
    if device == "mps":
        torch.mps.synchronize()
        cur = torch.mps.current_allocated_memory() / 1024**3
        drv = torch.mps.driver_allocated_memory() / 1024**3
        rec_max = torch.mps.recommended_max_memory() / 1024**3
        return (
            f"mps current_allocated={cur:.2f} GB, driver_allocated（含系統與快取）={drv:.2f} GB"
            f", 建議上限={rec_max:.2f} GB"
        )
    return "cpu（無顯存可量測）"


def load_base_model(model_id: str, dtype: torch.dtype):
    """Qwen3.5 是圖文模型：先試 CausalLM，再退回 ImageTextToText（只載文字部分照樣可訓練）。"""
    errors: list[str] = []
    for loader_name in ("AutoModelForCausalLM", "AutoModelForImageTextToText"):
        try:
            if loader_name == "AutoModelForCausalLM":
                return AutoModelForCausalLM.from_pretrained(model_id, dtype=dtype), loader_name
            from transformers import AutoModelForImageTextToText

            return AutoModelForImageTextToText.from_pretrained(model_id, dtype=dtype), loader_name
        except Exception as e:  # noqa: BLE001
            errors.append(f"{loader_name}: {type(e).__name__}: {str(e)[:120]}")
    raise RuntimeError("無法載入模型：" + " | ".join(errors))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def select_records(records: list[dict[str, Any]], smoke: bool) -> list[dict[str, Any]]:
    """試訓時隨機取 100 筆。檔案依類型與主題排序，取前 100 筆會偏向超範圍題。"""
    if not smoke or len(records) <= SMOKE_SIZE:
        return records
    return random.Random(42).sample(records, SMOKE_SIZE)


def make_run_name(plan: str, lr: float, max_length: int, lora_r: int, smoke: bool) -> str:
    rank = f"_r{lora_r}" if plan != "A" else ""
    return f"plan{plan}{rank}_lr{lr:.0e}_len{max_length}_{'smoke100' if smoke else 'full'}_{'mps' if not torch.cuda.is_available() else 'cuda'}"


def tags_match(rec: dict[str, Any], pred: str) -> bool:
    """超範圍題須完全相符，其他題比對來源編號。內容是否正確仍要人工看。"""
    if rec["type"] == "out_of_scope":
        return pred == OOS_ANSWER
    return set(re.findall(r"\[(LSA-\d+)\]", pred)) == set(rec["source"])


def build_dataset(
    records: list[dict[str, Any]], tokenizer: AutoTokenizer, max_length: int
) -> Dataset:
    """套用對話模板；system + user 區段的 labels 設 -100。思考模式一律關閉。"""
    features: list[dict[str, list[int]]] = []
    too_long: list[str] = []

    for rec in records:
        prompt_msgs = build_memory_messages(rec["question"])
        full_msgs = prompt_msgs + [{"role": "assistant", "content": rec["answer"]}]

        prompt_ids = tokenizer.apply_chat_template(
            prompt_msgs, tokenize=True, add_generation_prompt=True,
            enable_thinking=False, return_dict=False,
        )
        full_ids = tokenizer.apply_chat_template(
            full_msgs, tokenize=True, add_generation_prompt=False,
            enable_thinking=False, return_dict=False,
        )

        if len(full_ids) > max_length:
            too_long.append(rec["id"])
            continue

        # 提示必須是完整對話的開頭，否則 loss 遮罩會錯位（包含空的 <think></think> 區塊）
        if full_ids[: len(prompt_ids)] != prompt_ids:
            raise ValueError(f"{rec['id']}：對話模板的提示與完整對話開頭不一致，loss 遮罩會錯位")
        labels = [-100] * len(prompt_ids) + full_ids[len(prompt_ids) :]
        features.append(
            {
                "input_ids": full_ids,
                "attention_mask": [1] * len(full_ids),
                "labels": labels,
            }
        )

    if too_long:
        # 截斷會切掉結尾的來源標記，所以直接停止
        raise ValueError(f"{len(too_long)} 筆超過 {max_length} tokens，請縮短或拆題：{too_long}")
    return Dataset.from_list(features)


def run_sanity_check(
    model,
    tokenizer: AutoTokenizer,
    records: list[dict[str, Any]],
    out_file: Path,
) -> None:
    """試訓後對全部訓練題生成答案，自動比對來源標記，並存檔供人工檢查內容。"""
    model.eval()
    model.config.use_cache = True
    rows: list[dict[str, Any]] = []

    for rec in records:
        msgs = build_memory_messages(rec["question"])
        text = tokenizer.apply_chat_template(
            msgs, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        inputs = tokenizer(text, return_tensors="pt").to(model.device)

        with torch.no_grad():
            out_ids = model.generate(
                input_ids=inputs["input_ids"],
                attention_mask=inputs["attention_mask"],
                max_new_tokens=256,
                do_sample=False,
                repetition_penalty=1.0,  # 避免模型內建的重複懲罰影響編號與數字
                pad_token_id=tokenizer.pad_token_id,
            )
        pred = tokenizer.decode(
            out_ids[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True
        ).strip()
        rows.append(
            {
                "id": rec["id"],
                "question": rec["question"],
                "expected": rec["answer"],
                "actual": pred,
                "tags_ok": tags_match(rec, pred),
            }
        )

    out_file.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    rate = sum(r["tags_ok"] for r in rows) / len(rows)
    status = "PASS" if rate >= SMOKE_PASS_RATE else "FAIL"
    print(
        f"QA_RESULT|STATUS:{status}|EXPECTED:來源標記正確率 >= {SMOKE_PASS_RATE:.0%}"
        f"|ACTUAL:{rate:.0%}"
    )
    print(f"請人工檢查答案內容：{out_file}")


def main() -> None:
    parser = argparse.ArgumentParser(description="階段 5-6：記憶模型微調（本機 MPS 版）")
    parser.add_argument("--plan", choices=["A", "B", "C"], required=True,
                        help="A=Qwen2.5-0.5B 全參數, B=Qwen3.5-2B LoRA, C=Qwen3.5-0.8B LoRA")
    parser.add_argument("--data", type=Path, required=True, help="一定要寫明訓練檔，避免誤用舊語料")
    parser.add_argument("--lr", type=float, default=None, help="未指定時：A 預設 2e-5，B、C 預設 2e-4")
    parser.add_argument("--epochs", type=int, default=None, help="未指定時：全量 3，試訓 10")
    parser.add_argument("--max-length", type=int, default=512)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--smoke-test", action="store_true", help="隨機取 100 筆試訓並檢查")
    parser.add_argument("--out-root", type=Path, default=Path("outputs/models"))
    args = parser.parse_args()

    device = pick_device()
    print(f"訓練裝置：{device} | torch {torch.__version__}")

    model_id = BASE_MODELS[args.plan]
    if args.plan == "A":
        lr = args.lr if args.lr is not None else 2e-5
        optim = "adafactor"
    else:
        lr = args.lr if args.lr is not None else 2e-4
        optim = "adamw_bnb_8bit" if device == "cuda" else "adamw_torch"

    epochs = args.epochs if args.epochs is not None else (10 if args.smoke_test else 3)
    output_dir = args.out_root / make_run_name(
        args.plan, lr, args.max_length, args.lora_r, args.smoke_test
    )
    if output_dir.exists():
        raise SystemExit(f"{output_dir} 已存在，請先改名或刪除，避免新舊 checkpoint 混在一起。")

    records = select_records(load_jsonl(args.data), args.smoke_test)
    print(f"載入訓練資料：{len(records)} 筆 | 方案 {args.plan} | 模型：{model_id} | LR：{lr} | optim：{optim}")

    tokenizer = AutoTokenizer.from_pretrained(model_id)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    train_ds = build_dataset(records, tokenizer, args.max_length)

    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()

    dtype = torch.bfloat16 if device != "cpu" else torch.float32
    model, loader_name = load_base_model(model_id, dtype)
    print(f"載入方式：{loader_name} | 參數量 {sum(p.numel() for p in model.parameters()):,}")
    model.config.use_cache = False

    if args.plan != "A":
        model.enable_input_require_grads()
        lora_cfg = LoraConfig(
            r=args.lora_r,
            lora_alpha=args.lora_r * 2,
            lora_dropout=0,
            target_modules=LORA_TARGETS,
            bias="none",
            task_type="CAUSAL_LM",
        )
        model = get_peft_model(model, lora_cfg)
        model.print_trainable_parameters()
        vision = sum(p.numel() for n, p in model.named_parameters() if "visual" in n)
        print(f"視覺模組參數量：{vision:,}（應為 0，否則會多占顯存）")

    training_args = TrainingArguments(
        output_dir=str(output_dir),
        num_train_epochs=epochs,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        learning_rate=lr,
        optim=optim,
        bf16=device != "cpu",
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        dataloader_pin_memory=False,  # MPS 不支援 pin memory
        logging_steps=5,
        save_strategy="epoch",
        save_only_model=True,
        report_to="none",
        remove_unused_columns=False,
    )

    collator = DataCollatorForSeq2Seq(
        tokenizer=tokenizer,
        pad_to_multiple_of=8,
        label_pad_token_id=-100,
    )

    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=train_ds,
        data_collator=collator,
    )

    print(f"Trainer 實際裝置：{training_args.device}")
    t0 = time.time()
    trainer.train()
    elapsed = time.time() - t0

    losses = [h["loss"] for h in trainer.state.log_history if "loss" in h]
    steps = trainer.state.global_step
    print(f"\n訓練完成：{steps} 步，{elapsed:.1f} 秒，每步 {elapsed / steps:.2f} 秒（含存檔）")
    if losses:
        print(f"Loss：第一次紀錄 {float(losses[0]):.4f} → 最後一次紀錄 {float(losses[-1]):.4f}")
    print(f"記憶體峰值：{memory_report(device)}")

    if args.smoke_test:
        t1 = time.time()
        run_sanity_check(model, tokenizer, records, output_dir / "smoke_check.jsonl")
        print(f"生成檢查耗時 {time.time() - t1:.1f} 秒（{len(records)} 筆）")


if __name__ == "__main__":
    main()
