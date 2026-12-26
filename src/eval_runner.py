from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import statistics
import subprocess
import time
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import local_qa
from retrieval import LaborRetriever
from rules import extract_articles
from train import memory_report, pick_device

DB_PATH = Path("db/labor_law.db")
RUNS_DIR = Path("outputs/runs")
# 定案的驗收題庫：內容不同就拒絕執行
LOCKED = {"check_20c.jsonl": "9711f332956dac151a268b4c2a52f670a678aa40a3d4b73955ca0ba9aafaa938",
    "memo_30.jsonl": "0124468aec58be7ff98567d707b305fc32e16e29dbfe133e00e05a0f76f6d671",  # P10.2
    "check_48.jsonl": "983a7174b4a969d656be7413a848eaa02af68411fe715ade91ebff893308888a",  # P9.11
          "check_20b.jsonl": "5e455f735708d13db020a5f4d0242ca1a5d9c1dd0d1e94305c5ad6a29b096ce0",  # P9.6 只跑一次
          "check_20.jsonl": "1c13da26b54e313e171d35e96ea74b30f5d1a8b3fdffcb60b7c521602c6fe0a3",  # P9.4 只跑一次
          "test_50b.jsonl": "50b5a9228a30a28a3caac0ae3ce25834d9d7fcc11cb801cdf34f0821e57177e4",
          # agy 代審後先鎖定，等 Jim 核定（P8.9）
          "accept_retire_24.jsonl": "b1373e3b98cdfd509d81fe004f7b6cd11e1b939d4d0505a0f36230238866e47c",
          "accept_ins_batch1_24.jsonl": "39927a089799d87e14544ee57df666e2a444a286fde797ff54ff6ff807de61ad"}
TEST_COUNTS = {"article": 10, "contrast": 10, "cross_doc": 20, "out_of_scope": 10}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def save_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


def check_locked(path: Path, allow: bool) -> None:
    """test_50b 只在 P6.3 用一次：要明確指定 --final，雜湊也要相符。"""
    if path.name not in LOCKED:
        return
    if not allow:
        raise SystemExit(f"{path.name} 只留給最後驗收，要執行請加 --final。")
    if hashlib.sha256(path.read_bytes()).hexdigest() != LOCKED[path.name]:
        raise SystemExit(f"{path.name} 的內容和定案版本不同，拒絕執行。")


def swap_used() -> str:
    try:
        out = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, timeout=5).stdout
        return out.split("used =")[1].split()[0]
    except (OSError, IndexError, subprocess.SubprocessError):
        return "無法量測"


def missing_articles(expected: str, answer: str) -> str:
    """列出參考答案有、作答沒寫的條號，供評分時標示；漏條號不影響 PASS。"""
    want, got = extract_articles(expected)[0], extract_articles(answer)
    arts = {a for _, a in got[0]} | set(got[1])
    return "、".join(f"{law}{a}" for law, a in want if a not in arts)


def auto_check_item(item: dict[str, Any], result_dict: dict[str, Any]) -> dict[str, Any]:
    """程式可確定的項目直接判定，其餘 auto_pass 留 None 給人工評分。"""
    status = result_dict["status"]
    default_status = "INTERCEPT" if item["type"] == "out_of_scope" else "ANSWER"
    expected_status = item.get("expected_status", default_status)

    # 只供參考：漏條號或漏來源不影響 PASS（Jim 2026-12-25）
    source_match: bool | None = None
    if item.get("expected_sources"):
        source_match = set(item["expected_sources"]) <= set(result_dict["cited_sources"])

    auto_pass: bool | None = None
    if status != expected_status:
        auto_pass = False
    elif expected_status != "ANSWER":
        auto_pass = True

    return {"auto_pass": auto_pass, "source_match": source_match}


# ---------------------------------------------------------------------------
# 子指令 1：run（一個本機模型跑一份題庫）
# ---------------------------------------------------------------------------

def cmd_run(args: argparse.Namespace) -> None:
    check_locked(args.dataset, args.final)
    items = load_jsonl(args.dataset)
    out_file = args.out_dir / f"{args.tag}.jsonl"
    if out_file.exists():
        raise SystemExit(f"{out_file} 已存在，請換 --tag 或先改名。")
    out_file.parent.mkdir(parents=True, exist_ok=True)

    retriever = LaborRetriever(args.db)
    model = local_qa.LocalModel(args.main_model, args.memory)
    name = f"{args.main_model}" + (f"＋記憶 {args.memory}" if args.memory else "")
    print(f"開始執行：{args.dataset.name}（{len(items)} 題）| 模型 {name}")
    records: list[dict[str, Any]] = []
    try:
        for idx, item in enumerate(items, start=1):
            t0 = time.time()
            res = asdict(local_qa.answer(item["question"], retriever, model, args.as_of))
            rec = {
                "run_tag": args.tag,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
                "model_name": name,
                "id": item["id"],
                "type": item["type"],
                "question": item["question"],
                "expected": item.get("expected", ""),
                "expected_sources": item.get("expected_sources", []),
                "must_have_points": item.get("must_have_points", []),
                "seconds": round(time.time() - t0, 1),
                "memory": memory_report(pick_device()) + f"，swap {swap_used()}",
                "result": res,
                **auto_check_item(item, res),
            }
            records.append(rec)
            with out_file.open("a", encoding="utf-8") as f:  # 逐題寫入，中斷時不遺失
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(f"  [{idx}/{len(items)}] {item['id']}" + ("" if args.blind else f" {res['status']} {res['answer'][:60]!r}"))
    finally:
        retriever.close()
    print(f"\n已儲存：{out_file}")
    if not args.blind:
        print_metrics(records)


def print_metrics(records: list[dict[str, Any]]) -> None:
    inside = [r for r in records if r["expected_sources"]]
    oos = [r for r in records if r["type"] == "out_of_scope"]
    recall = sum(set(r["expected_sources"]) <= set(r["result"]["found_sources"]) for r in inside)
    print(f"檢索查全：{recall}/{len(inside)}")
    print(f"範圍內被核對擋下：{sum(r['result']['status'] == 'SOURCE_ONLY' for r in inside)}/{len(inside)}")
    print(f"範圍內誤拒答：{sum(r['result']['status'] == 'INTERCEPT' for r in inside)}/{len(inside)}")
    print(f"超範圍拒答：{sum(r['result']['status'] == 'INTERCEPT' for r in oos)}/{len(oos)}")
    print(f"每題秒數：中位數 {statistics.median(r['seconds'] for r in records)}，最長 {max(r['seconds'] for r in records)}")
    print(f"記憶體：{records[-1]['memory']}")
    print(f"數字需對照原文：{sum(bool(r['result']['number_warnings']) for r in inside)}/{len(inside)}")


# ---------------------------------------------------------------------------
# 子指令 2：prepare-blind（單人盲測混排）
# ---------------------------------------------------------------------------

def cmd_prepare_blind(args: argparse.Namespace) -> None:
    pool: list[tuple[str, dict[str, Any]]] = []
    for fpath in args.inputs:
        for rec in load_jsonl(fpath):
            pool.append((fpath.name, rec))

    rng = random.Random(args.seed)
    rng.shuffle(pool)

    blind_sheet: list[dict[str, Any]] = []
    blind_key: dict[str, dict[str, Any]] = {}

    for idx, (fname, rec) in enumerate(pool, start=1):
        bid = f"B-{idx:04d}"
        res = rec["result"]
        blind_sheet.append(
            {
                "blind_id": bid,
                "id": rec["id"],
                "type": rec["type"],
                "question": rec["question"],
                "expected": rec["expected"],
                "must_have_points": rec["must_have_points"],
                "status": res["status"],
                # 來源標記、原因會洩漏組別，不放進評分檔
                "actual": re.sub(r"\[LSA-[^\]]*\]|來源編號：\s*$", "", res["answer"]).strip(),
                "auto_pass": rec["auto_pass"],
                # 若程式已判定則預填，其餘留 null 由人工評分填 true / false
                "human_pass": rec["auto_pass"],
                "missing_article": missing_articles(rec["expected"], res["answer"]) if res["status"] == "ANSWER" else "",
                "notes": "",
            }
        )
        blind_key[bid] = {
            "source_file": fname,
            "run_tag": rec["run_tag"],
            "model_name": rec["model_name"],
            "id": rec["id"],
            "type": rec["type"],
            "seconds": rec.get("seconds"),
            "memory": rec.get("memory", ""),
        }

    sheet_path = args.out_dir / f"{args.name}_sheet.jsonl"
    key_path = args.out_dir / f"{args.name}_key.json"
    save_jsonl(sheet_path, blind_sheet)
    key_path.write_text(json.dumps(blind_key, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"盲測混排完成：共 {len(blind_sheet)} 筆（來自 {len(args.inputs)} 份輸出檔）")
    print(f"  1. 請評分此檔（填寫 human_pass 為 true/false）：{sheet_path}")
    print(f"  2. 密鑰檔（評分完前請勿開啟）：{key_path}")


# ---------------------------------------------------------------------------
# 子指令 3：unblind（還原組別與驗收統計）
# ---------------------------------------------------------------------------

def cmd_unblind(args: argparse.Namespace) -> None:
    sheet = load_jsonl(args.sheet)
    key_map: dict[str, dict[str, Any]] = json.loads(args.key.read_text(encoding="utf-8"))

    # 只接受 true / false；字串 "false" 會被 Python 當成真值
    unscored = [r["blind_id"] for r in sheet if not isinstance(r["human_pass"], bool)]
    if unscored:
        raise SystemExit(f"尚有 {len(unscored)} 題未評分或格式錯誤（human_pass 須為 true 或 false），例如：{unscored[:5]}")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in sheet:
        meta = key_map[row["blind_id"]]
        grouped[meta["run_tag"]].append({**row, **meta})

    print("=== 盲測還原與驗收統計 ===\n")
    for run_tag, rows in sorted(grouped.items()):
        by_type: dict[str, list[bool]] = defaultdict(list)
        for r in rows:
            by_type[r["type"]].append(bool(r["human_pass"]))

        total_pass = sum(bool(r["human_pass"]) for r in rows)
        print(f"【{run_tag}】總計：{total_pass}/{len(rows)} PASS")
        for q_type, vals in sorted(by_type.items()):
            print(f"  - {q_type:14s}: {sum(vals):2d}/{len(vals):2d} PASS")

        # 題數符合第 8 節驗收題的分配時，才判定是否通過
        if {t: len(v) for t, v in by_type.items()} == TEST_COUNTS:
            art_ok = all(by_type["article"])
            con_ok = all(by_type["contrast"])
            mix_vals = by_type["cross_doc"] + by_type["out_of_scope"]
            mix_pass = sum(mix_vals)
            overall = art_ok and con_ok and (mix_pass >= 23)
            print(
                f"  => 驗收判定：{'PASS' if overall else 'FAIL'} "
                f"(條號全過={art_ok}, 舊法全過={con_ok}, 跨條文+超範圍={mix_pass}/{len(mix_vals)} >= 23)"
            )
        print()
    if args.baseline:
        compare(grouped, args.baseline)


def compare(grouped: dict[str, list[dict[str, Any]]], baseline: str) -> None:
    """依 PLAN.md 第 4 節，和「只有主模型」比較：救回、帶偏、顯示出來的錯誤答案。"""
    if baseline not in grouped:
        raise SystemExit(f"找不到基準組 {baseline}，現有：{sorted(grouped)}")

    def stats(rows: list[dict[str, Any]]) -> tuple[dict[str, bool], int, int, float]:
        inside = [r for r in rows if r["type"] != "out_of_scope"]
        wrong = sum(r["status"] == "ANSWER" and not r["human_pass"] for r in inside)
        refused = sum(r["human_pass"] for r in rows if r["type"] == "out_of_scope")
        secs = [r["seconds"] for r in rows if r.get("seconds")]
        return {r["id"]: r["human_pass"] for r in inside}, wrong, refused, statistics.median(secs) if secs else 0

    base, base_wrong, base_refused, base_sec = stats(grouped[baseline])
    print(f"=== 和 {baseline} 比較（錯誤答案 {base_wrong}、超範圍拒答 {base_refused}、每題 {base_sec} 秒）===")
    for tag, rows in sorted(grouped.items()):
        if tag == baseline:
            continue
        mine, wrong, refused, sec = stats(rows)
        if mine.keys() != base.keys():
            raise SystemExit(f"{tag} 和 {baseline} 的題目不同，不能比較。")
        saved = sum(mine[i] and not base[i] for i in base)
        misled = sum(base[i] and not mine[i] for i in base)
        net = saved - misled
        if net <= -3 or refused < base_refused:
            verdict = "有害，不採用"
        elif net >= 3 and wrong <= base_wrong:
            verdict = "有幫助，採用"
        else:
            verdict = "看不出幫助，採用較簡單的一組"
        print(f"【{tag}】救回 {saved}、帶偏 {misled}、淨增 {net}；錯誤答案 {wrong}；超範圍拒答 {refused}；每題 {sec} 秒 => {verdict}")
        print(f"  {rows[-1].get('memory', '')}")


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="全本機評測與單人盲測工具")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="用一個本機模型跑一份題庫")
    p_run.add_argument("--main", dest="main_model", default=local_qa.BASE_MODEL, help="主模型（不訓練）")
    p_run.add_argument("--memory", default=None, help="記憶模型的 checkpoint 目錄；不給就只用主模型")
    p_run.add_argument("--final", action="store_true", help="最後驗收：允許執行 test_50b")
    p_run.add_argument("--dataset", type=Path, required=True)
    p_run.add_argument("--db", type=Path, default=DB_PATH)
    p_run.add_argument("--as-of", default="2027-01-01")
    p_run.add_argument("--tag", required=True)
    p_run.add_argument("--blind", action="store_true", help="不印出作答與統計")
    p_run.add_argument("--out-dir", type=Path, default=RUNS_DIR)

    p_prep = sub.add_parser("prepare-blind", help="混排多組輸出產出盲測評分檔")
    p_prep.add_argument("--inputs", type=Path, nargs="+", required=True)
    p_prep.add_argument("--name", default="blind_test50")
    p_prep.add_argument("--seed", type=int, default=2027)
    p_prep.add_argument("--out-dir", type=Path, default=RUNS_DIR)

    p_unb = sub.add_parser("unblind", help="還原盲測評分並統計各組驗收結果")
    p_unb.add_argument("--sheet", type=Path, required=True)
    p_unb.add_argument("--key", type=Path, required=True)
    p_unb.add_argument("--baseline", default=None, help="只有主模型那一組的 tag，用來計算救回與帶偏")

    args = parser.parse_args()
    if args.cmd == "run":
        cmd_run(args)
    elif args.cmd == "prepare-blind":
        cmd_prepare_blind(args)
    elif args.cmd == "unblind":
        cmd_unblind(args)


if __name__ == "__main__":
    main()
