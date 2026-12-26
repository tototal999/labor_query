"""逐點對照：每個要點旁邊放同一期間的官方條文，並列出條文裡找不到的數字。

    PYTHONPATH=src .venv312/bin/python tools/memo_check.py --out outputs/evidence/memo_check.md [LSA-101 ...]
"""
import argparse, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from db_init import parse_mark, split_md  # noqa: E402
from rules import extract_articles, numbers_in  # noqa: E402

LAWS = {p.stem: json.loads(p.read_text(encoding="utf-8"))["versions"] for p in (ROOT / "data/law_source").glob("*.json")}
ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("sids", nargs="*")
args = ap.parse_args()
out, flags, n = [], [], 0
for f in sorted((ROOT / "data/topics").glob("LSA-*.md")):
    if args.sids and f.stem not in args.sids:
        continue
    src = f.read_text(encoding="utf-8")
    title, units = split_md(src[src.index("## 適用要點"):])
    out.append(f"\n## {f.stem} {re.search(r'^# (.+)', src)[1]}")
    for heading, unit in units:
        start, end, text = parse_mark(unit)
        refs = [(l, a) for l, a in extract_articles(text)[0] if l in LAWS and a[1:-1] in LAWS[l]]
        laws = [f"{l}{a}（{v['from'] or '舊版'}～{v['to'] or '現行'}）：{v['text']}" for l, a in refs for v in LAWS[l][a[1:-1]]
                if (not end or v["from"] <= end) and (not v["to"] or v["to"] >= (start or end or "2027-01-01"))]
        n += 1
        extra = sorted(numbers_in(text) - numbers_in("\n".join(laws)) - ({"1"} if "一" in "".join(laws) else set()))
        if not refs or extra:
            flags.append(f"{f.stem}｜{'沒有條號' if not refs else '條文沒有的數字 ' + '、'.join(extra)}｜{unit[:90]}")
        out += [f"- {unit}", *[f"  - 條文：{x}" for x in laws]]
Path(args.out).write_text(f"# 逐點對照表\n\n共 {n} 點。程式標出 {len(flags)} 點要人工看：\n\n" + "\n".join(f"- {x}" for x in flags) + "\n" + "\n".join(out), encoding="utf-8")
print(n, len(flags)); print("\n".join(flags))
