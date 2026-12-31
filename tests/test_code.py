"""用法：python tests/test_code.py [src 目錄]，預設測 src/。不載入真實模型。"""
import json
import re
import io
import contextlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "src"))
import db_init
import retrieval
import rules
import local_qa
import synth

TMP = Path(tempfile.mkdtemp())
MD, SEED, OUT = TMP / "md", TMP / "seed", TMP / "synth"
for d in (MD, SEED, OUT):
    d.mkdir()
results = []


def _exit(func):
    try:
        func()
    except SystemExit as e:
        return e


def check(name, expected, func):
    try:
        actual = func()
    except (Exception, SystemExit) as e:
        actual = f"{type(e).__name__}: {str(e)[:60]}"
    ok = actual == expected
    results.append(ok)
    print(f"QA_RESULT|STATUS:{'PASS' if ok else 'FAIL'}|EXPECTED:{expected}|ACTUAL:{actual}|{name}")


# ---- 測試資料 ----
DOCS = {
    "LSA-003": "# 休息日加班費怎麼算\n\n來源編號：LSA-003\n\n## 主要規則\n勞工在休息日工作，2 小時以內者，按平日每小時工資額另再加給 1 又 1/3 以上；超過 2 小時的部分，另再加給 1 又 2/3 以上。\n\n## 常見誤區\n「做一算四」已取消，依實際工作時數計算。\n",
    "LSA-011": "# 普通傷病假\n\n來源編號：LSA-011\n\n## 主要規則\n勞工一年內請病假未超過 10 日，雇主不得為不利處分。\n",
    "LSA-013": "# 產假與陪產假\n\n來源編號：LSA-013\n\n## 主要規則\n雇主應給予女性勞工分娩產假 14 週。陪產檢及陪產假為 14 日，工資照給。\n",
}
for sid, text in DOCS.items():
    (MD / f"{sid}.md").write_text(text, encoding="utf-8")
SEEDS = {
    "law_article": [
        {"law_name": "勞動基準法", "article_no": "第24條", "article_text": "測試條文", "effective_date": "2018-03-01"},
        {"law_name": "勞動基準法", "article_no": "第84-1條", "article_text": "測試條文", "effective_date": "2018-03-01"},
    ],
    "article_topic": [
        {"law_name": "勞動基準法", "article_no": "第24條", "source_id": "LSA-002"},
        {"law_name": "勞動基準法", "article_no": "第24條", "source_id": "LSA-003"},
    ],
    "legal_amount": [
        {"item": "最低工資-月薪", "amount": "29,500 元", "effective_date": "2026-01-01", "source_url": "https://www.mol.gov.tw/"},
        {"item": "最低工資-月薪", "amount": "30,900 元", "effective_date": "2027-01-01", "source_url": "https://www.mol.gov.tw/"},
    ],
}
for name, rows in SEEDS.items():
    (SEED / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

conn = db_init.init_db(TMP / "t.db")


def import_twice():
    db_init.import_seed(conn, SEED)
    db_init.import_seed(conn, SEED)
    return conn.execute("SELECT COUNT(*) FROM article_topic").fetchone()[0]


check("種子檔重複匯入，條號對應不遺失", 2, import_twice)
if not results[-1]:
    db_init.import_seed(conn, SEED)
db_init.rebuild_md_index(conn, MD)
r = retrieval.LaborRetriever(TMP / "t.db")

# ---- 查表與檢索 ----
check("條號：84 條之 1", "第84-1條", lambda: r.normalize_article_no("第 84 條之 1"))
check("條號：中文數字", "第84-1條", lambda: r.normalize_article_no("第八十四條之一"))
check("條號：一般寫法", "第24條", lambda: r.normalize_article_no("24"))
check("法規簡稱與多主題", ["LSA-002", "LSA-003"], lambda: r.query_article("勞基法", "24")["source_ids"])
check("金額：2026-12-25", ["29,500 元"], lambda: [x["amount"] for x in r.query_legal_amount("月薪", "2026-12-25")])
check("金額：2027-01-01", ["30,900 元"], lambda: [x["amount"] for x in r.query_legal_amount("月薪", "2027-01-01")])
check("二字詞「病假」查得到", "LSA-011", lambda: r.search_memo("病假")[0]["source_id"])
check("同主題各段分開，標題區不占名額", ["主要規則", "常見誤區"],
      lambda: sorted(h["heading"] for h in r.search_memo("休息日加班費怎麼算", sources=1)))
check("中文數字：四十五、兩百", ["45", "200", "10"], lambda: [retrieval.cn_to_int(x) for x in ("四十五", "兩百", "十")])

# ---- 規則與出處核對 ----
BLOCKS = ["[LSA-003] 勞動基準法第 24 條：2 小時以內另再加給三分之一", "[LSA-011] 第 9 條相關說明，勞工請假規則第 9 條之 1：十日"]
SRC = {"LSA-003", "LSA-011"}
check("情境敘述的提告不攔", None, lambda: rules.LEGAL_ADVICE_PATTERN.search("員工提告後法院判雇主敗訴，資遣費怎麼算"))
check("求償建議要攔", True, lambda: bool(rules.LEGAL_ADVICE_PATTERN.search("我可以提告公司嗎")))
check("核對：正確答案通過", "", lambda: rules.check_answer("依勞基法第24條加給。[LSA-003]", BLOCKS, SRC))
check("核對：沒有來源要擋", True, lambda: bool(rules.check_answer("依勞基法第24條加給。", BLOCKS, SRC)))
check("核對：來源不在原文要擋", True, lambda: bool(rules.check_answer("依勞基法第24條加給。[LSA-013]", BLOCKS, SRC)))
check("核對：條號對但法規錯要擋", True, lambda: bool(rules.check_answer("依性平法第24條加給。[LSA-003]", BLOCKS, SRC)))
check("數字：中文與阿拉伯數字視為相同", [], lambda: rules.unsupported_numbers("10 日，加給 1/3", "", BLOCKS))
check("數字：原文沒有的要列出", ["30"], lambda: rules.unsupported_numbers("30 日", "", BLOCKS))

check("核對：編造其他法規的條號要擋", True, lambda: bool(rules.check_answer("依勞動基準法辦理，並適用民法第24條。[LSA-003]", BLOCKS, SRC)))
check("條號：同法沿用前面的法規", [("勞動基準法", "第16條"), ("勞動基準法", "第17條")], lambda: rules.extract_articles("依勞基法第16條及同法第17條")[0])
check("條號：其他法規帶出法名", [("民法", "第487條")], lambda: rules.extract_articles("依民法第四百八十七條")[0])
check("條號：其他法規不反問", None, lambda: local_qa.precheck("民法第 487 條規定什麼？"))
check("條號：其他法規列為查無", ["民法第487條"], lambda: local_qa.gather(r, "民法第 487 條規定什麼？").missing)
check("條號：只有條號仍要反問", "CLARIFY", lambda: local_qa.precheck("第 24 條規定什麼？").status)
check("金額：口語說法查得到", [True, True, False], lambda: [bool(rules.AMOUNT_PATTERN.search(q)) for q in ("最低時薪是多少", "月薪的下限多少", "加班費怎麼算")])
check("補來源：條號對得到就補", "依勞基法第24條加給。[LSA-003]", lambda: rules.add_missing_tags("依勞基法第24條加給。", BLOCKS))
check("補來源：對不到不補", "依勞基法第99條加給。", lambda: rules.add_missing_tags("依勞基法第99條加給。", BLOCKS))
check("補來源：沒寫條號不補", "要加給。", lambda: rules.add_missing_tags("要加給。", BLOCKS))


class FakeModel:
    def __init__(self, reply, draft=""):
        self.reply, self.draft, self.has_memory = reply, draft, bool(draft)

    def chat(self, messages, max_new_tokens=0, temperature=0, memory=False):
        self.last = messages
        return self.draft if memory else self.reply

    scope = 5.0
    fit = 1.0

    def fit_scores(self, texts, question, batch=16):
        return [float(len(set(question) & set(t))) for t in texts]

    def choice_scores(self, system, users, words, batch=8):
        return [0.0] * len(users)

    def yes_scores(self, system, users, batch=8):
        if system == local_qa.SCOPE_PROMPT:
            return [self.scope]
        return [self.fit if system == local_qa.QUOTE_PROMPT else 1.0] * len(users)


ask = lambda q, *a: local_qa.answer(q, r, FakeModel(*a))
check("拒答帶引號也認得", "INTERCEPT", lambda: ask("病假會扣薪嗎？", "「無直接相關規則」。", "草稿").status)
check("草稿的條號會拿去補查", ["第84-1條"], lambda: [a["article_no"] for a in local_qa.gather(r, "責任制怎麼約定？", draft="依勞動基準法第84條之1與第999條").hinted])
def rules_only(q, reply, **kw):
    m = FakeModel(reply)
    for k, v in kw.items():
        setattr(m, k, v)
    return local_qa.answer(q, r, m, "2027-01-01")


Q10 = "病假沒超過10日，雇主可以扣考績嗎？"
check("只用主模型：重點照抄規定原句並附來源", True, lambda: (lambda a: a.answer.startswith("最相關的規定：\n・") and "LSA-011" in a.cited_sources
      and all(any(local_qa.rule_text(c) in line for (c,) in r.conn.execute("SELECT content FROM topic_chunks")) for line in a.raw_answer.split("\n") if line.startswith("・")))(rules_only(Q10, "")))
check("只用主模型：重點最多三條", True, lambda: 1 <= rules_only(Q10, "").raw_answer.count("・") <= 3)
check("只用主模型：是非題不下結論，只列規定原句", [], lambda: [q for q in (Q10, "分娩產假只有 8 週，對嗎？", "勞工可以自願提繳退休金嗎？", "休息日出勤會不會算進加班上限？")
      if not all(line.startswith("・") for line in rules_only(q, "").raw_answer.split("\n"))])
check("只用主模型：某一問沒有合適規定就直說", True, lambda: (lambda a: "找不到能直接回答的規定" in a.reason and "最相關的規定" not in a.answer)(rules_only("特休有幾天？沒休完怎麼辦？", "", fit=-2.0)))
check("只用主模型：一句話問兩件事請對方分開問", True, lambda: "請分開問" in rules_only("資遣要提前預告並給資遣費嗎？", "").reason)
_rule = lambda content, total, source="A", rank=0.0: {"content": content, "total": total, "by_part": [total, total], "source_id": source, "rank": rank}
PICK = [_rule("「甲法第 5 條第 1 項」：一。", 5), _rule("誤區：以為二。「甲法第 5 條第 1 項」規定一。", 4), _rule("「乙法第 7 條」：三。", 3, "B"),
        _rule("「甲法第 5 條第 2 項」：四。", 1, rank=1.0)]
check("挑重點：重複的誤區不挑，同條另一項帶上", [0, 2, 3], lambda: local_qa.pick_quotes("怎麼算", PICK, []))
check("比較題拆成兩邊各自的問題", [["甲假可以請幾天", "乙假可以請幾天"], ["甲年金的年齡", "乙專戶的年齡"], []],
      lambda: [local_qa.two_sides(q) for q in ("甲假和乙假，分別可以請幾天？", "甲年金的年齡，和乙專戶的年齡一樣嗎？", "病假可以請幾天？")])
check("挑重點：比較題兩邊各挑一條", [0, 3], lambda: local_qa.pick_quotes("甲和乙一樣嗎", [PICK[0] | {"side": 0}, *PICK[1:3], PICK[3] | {"side": 1}], [], 2))
check("挑重點：被引用的那一項才是答案，要帶上", True, lambda: 1 in local_qa.pick_quotes("要多久前說", [_rule("依「甲法第 9 條第 1 項」規定預告。", 3), _rule("「甲法第 9 條第 1 項」：10 日前。", 2),
      _rule("「丙法第 1 條」：五。", 2.5, "C"), _rule("「丁法第 1 條」：六。", 2.4, "D")], []))
check("挑重點：問兩件事時每一問各挑一條", [0, 2], lambda: local_qa.pick_quotes("甲？乙？", PICK, [[3, 0, 0, 0], [0, 0, 3, 0]], 2))
check("只用主模型：範圍外攔下", "INTERCEPT", lambda: rules_only("護照過期怎麼換？", "x", scope=-9.0).status)
check("只用主模型：其他制度攔下", "INTERCEPT", lambda: rules_only("農民退休儲金要繳多少？", "x").status)
check("範圍判斷：範圍外不列任何規定", ("這個工具沒有收錄這類規定。", []), lambda: (lambda a: (a.answer, a.cited_sources))(rules_only("所得稅怎麼報？", "x")))
check("範圍判斷：還沒收錄的給付直說", True, lambda: all((lambda a: a.status == "INTERCEPT" and "還沒收錄" in a.answer)(rules_only(q, "x"))
      for q in ("流產可以申請勞保生育給付嗎？", "失能年金怎麼算？", "災保的投保薪資上限是多少？")))
check("範圍判斷：沒把握時標示並保留規定", ("UNSURE", True), lambda: (lambda a: (a.status, "換個說法" in a.reason and "・" in a.answer))(rules_only("流產以後可以在家多久？", "x", scope=-3.0)))
check("範圍判斷：有已收錄主題的用語就不問 2B", [], lambda: [q for q in ("失能年金和老年年金可以一起領嗎？", "傷病給付核定不服要怎麼申請審議？", "失業期間領創業貸款利息補貼，還能領失業給付嗎？",
      "補習班老師被資遣有資遣費嗎？", "勞工保險條例第 65-3 條說遺屬年金怎麼選？") if local_qa.scope_of(q, FakeModel("x")) != "in"])
check("只用主模型：勞保和國民年金併計不當成範圍外", False, lambda: "範圍" in rules_only("勞保年資可以和國民年金併計嗎？", "可以併計。").reason)
check("草稿拒答時不影響主模型", "ANSWER", lambda: ask("病假會扣考績嗎？", "不得為不利處分。[LSA-011]", "無直接相關規則").status)
check("草稿編造的條號仍會被擋", "SOURCE_ONLY", lambda: ask("休息日加班費？", "依勞動基準法第99條。[LSA-003]", "依勞動基準法第99條").status)

# ---- 評測 ----
import eval_runner

LOCK = TMP / "test_50b.jsonl"
LOCK.write_text("{}\n", encoding="utf-8")
check("驗收題庫：沒加 --final 要拒絕", True, lambda: "只留給最後驗收" in str(_exit(lambda: eval_runner.check_locked(LOCK, False))))
check("驗收題庫：雜湊不符要拒絕", True, lambda: "定案版本不同" in str(_exit(lambda: eval_runner.check_locked(LOCK, True))))
check("驗收題庫：定案檔通過", None, lambda: eval_runner.check_locked(ROOT / "data/eval/test_50b.jsonl", True))
check("漏條號會標示", "勞動基準法第17條", lambda: eval_runner.missing_articles("依勞動基準法第16條、第17條", "依勞基法第 16 條給假"))


def compare_out(a, b):
    row = lambda i, p: {"id": i, "type": "article", "status": "ANSWER", "human_pass": p, "seconds": 1, "memory": ""}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        eval_runner.compare({"A": [row(i, p) for i, p in enumerate(a)], "B": [row(i, p) for i, p in enumerate(b)]}, "A")
    return re.search(r"救回 (\d+)、帶偏 (\d+).*=> (.+)", buf.getvalue()).groups()


check("比較：救回 4 帶偏 1", ("4", "1", "有幫助，採用"), lambda: compare_out([0, 0, 0, 0, 1], [1, 1, 1, 1, 0]))
check("比較：淨增 1 不採用", ("1", "0", "看不出幫助，採用較簡單的一組"), lambda: compare_out([0, 1, 1], [1, 1, 1]))

# ---- 語料 ----


def errs(**kw):
    rec = {"id": "X-1", "source": ["LSA-003"], "version": "2027-01-01", "type": "direct",
           "question": "休息日加班費怎麼算？", "answer": "依實際工作時數計算。[LSA-003]"} | kw
    return len(synth.validate_record(rec, {"LSA-003", "LSA-011", "LSA-013"}, set()))


check("正常題通過", 0, lambda: errs())
check("「基本條件」不誤判為代名詞", 0, lambda: errs(answer="這是勞動契約的基本條件。[LSA-003]"))
check("「依本條規定」要擋", 1, lambda: errs(answer="依本條規定計算。[LSA-003]"))
check("跨文件題只有一個來源要擋", 1, lambda: errs(type="cross_doc"))
check("標記不在結尾要擋", 1, lambda: errs(answer="[LSA-003]依實際工作時數計算。"))
check("答案含金額要擋", 1, lambda: errs(answer="最低工資為 30,900 元。[LSA-003]"))
check("超範圍題通過", 0, lambda: errs(type="out_of_scope", source=[], answer="無直接相關規則"))

GEN_MD = TMP / "gen"
GEN_MD.mkdir()
(GEN_MD / "LSA-011.md").write_text(
    "# 普通傷病假\n\n## 適用要點\n- 「勞工請假規則第 9 條之 1」：未超過 10 日者，雇主不得為不利處分。\n"
    "\n## 常見誤區\n- 誤區：以為請病假一定扣考績。「勞工請假規則第 9 條之 1」規定未超過 10 日者不得為不利處分。\n", encoding="utf-8")
FACTS = synth.load_facts("LSA-011", GEN_MD)
check("答案由程式照原文組成", "依勞工請假規則第 9 條之 1，未超過 10 日者，雇主不得為不利處分。", lambda: FACTS[0]["answer"])
check("誤區變成辨正題", ("請病假一定扣考績，這樣對嗎？", True), lambda: (FACTS[1]["question"], FACTS[1]["answer"].startswith("不對。")))
check("問句洩漏數字要擋", True, lambda: "洩漏答案數字" in synth.question_errors("請病假沒超過 10 日會被扣考績嗎？", [FACTS[0]]))
CL = lambda t, title="失業給付": synth.cloze({"title": title}, t)
check("原題：最後一個數字改成幾", "失業給付最長發給幾個月？", lambda: CL("失業給付最長發給 6 個月"))
check("原題：不得改成可以", "領失業給付者，可以轉讓嗎？", lambda: CL("領失業給付者，不得轉讓"))
check("原題：比例", "失業給付按平均月投保薪資百分之幾發給？", lambda: CL("失業給付按平均月投保薪資 60%發給"))
check("改寫後問的東西不同要擋", True, lambda: "問的東西和原題不同" in synth.question_errors("我被資遣可以領失業給付嗎？", [FACTS[0]], "失業給付最長發給幾個月？"))
check("條件數字可以留在問句", [], lambda: synth.question_errors("超過 2 小時的部分怎麼加？", [{"answer": "工作 2 小時後，另再加給三分之二。", "title": ""}], "工作 2 小時後，另再加給多少？"))
check("「該條例」不算代名詞", 0, lambda: errs(answer="適用該條例之勞工。[LSA-003]"))
check("問句含簡體字要擋", ["含簡體字"], lambda: synth.question_errors("请病假会不會影響考績呢？", [FACTS[0]]))
check("模型輸出的編號會去掉", ["請病假會影響考績嗎？"], lambda: list(synth.ask_questions("", lambda *a, **k: "1. 請病假會影響考績嗎?\n"))[:1])

db_init.rebuild_md_index(conn, GEN_MD)
B = synth.Builder(retrieval.LaborRetriever(TMP / "t.db"), lambda *a, **k: "1", ["請病假太多天會被打考績嗎？"])
check("和題庫太像的題目不收", False, lambda: B.add("colloquial", "請病假太多天會被打考績嗎？", FACTS[0]["answer"], [FACTS[0]]))
check("記憶模型語料不附原文", False, lambda: B.add("colloquial", "請病假會不會影響考績？", FACTS[0]["answer"], [FACTS[0]]) and "context" in B.records[-1])
B0 = synth.Builder(retrieval.LaborRetriever(TMP / "t.db"), lambda *a, **k: "0", [])
check("模型反查選不到答案就不收", False, lambda: B0.add("colloquial", "請病假會不會影響考績？", FACTS[0]["answer"], [FACTS[0]]))
CALLS = []
CACHE = TMP / "c.jsonl"
for _ in range(2):  # 第二次重新讀檔，不應再呼叫模型
    synth.ChatCache(lambda m, **k: CALLS.append(1) or "好", CACHE)([{"role": "user", "content": "x"}], max_new_tokens=8)
check("產題中斷後可續跑", 1, lambda: len(CALLS))
check("換句話說的近似題要擋", True, lambda: synth.too_similar("婚假現在到底可以請幾天？", "現在婚假到底可以請幾天？"))
check("src 不含雲端模型呼叫", [], lambda: [p.name for p in (ROOT / "src").glob("*.py")
      if any(w in p.read_text(encoding="utf-8").lower() for w in ("openai", "deepseek", "llm_api_key"))])

# ---- 新舊版本（用正式資料庫） ----
R = retrieval.LaborRetriever(ROOT / "db/labor_law.db")
by_search = lambda q: local_qa.answer_by_search(q, R, "2027-01-01")
check("全文搜尋：前三條照抄規定原句", True, lambda: (lambda a: a.status == "ANSWER" and a.answer.startswith("最相關的規定：\n・") and "LSA-012" in a.cited_sources)(by_search("事假可以請幾天？")))
check("全文搜尋：範圍外、還沒收錄、沒把握", ["INTERCEPT", "INTERCEPT", "UNSURE"], lambda: [by_search(q).status for q in ("所得稅怎麼報？", "失能年金怎麼算？", "護照過期怎麼換？")])
check("全文搜尋：寫了條號就先列那一條", True, lambda: "第 53 條" in by_search("勞動基準法第 53 條在講什麼？").raw_answer.split("\n")[0])
check("全文搜尋：違法認定與缺法規名稱照舊處理", ["INTERCEPT", "CLARIFY"], lambda: [by_search(q).status for q in ("雇主是否違法要怎麼檢舉？", "第 38 條是什麼？")])
G = lambda q, day: local_qa.gather(R, q, day)
TEXT = lambda q, day: "\n".join(G(q, day).blocks)
OLD, NEW = "2026-12-31", "2027-01-01"
check("口語問法：每條規定都有", 0, lambda: sum(not c["ask"] for c in map(dict, R.conn.execute("SELECT * FROM topic_chunks")) if not local_qa.is_full_text(c)))
check("口語問法：不會出現在答案裡", True, lambda: (lambda text: not any(a in text for (t,) in R.conn.execute("SELECT ask FROM topic_chunks WHERE ask != ''") for a in t.split("\n")))(
    local_qa.answer(Q10, R, FakeModel(""), "2027-01-01").answer))
check("產假：12-31 是八星期、1-1 是十四星期", [True, False, False, True],
      lambda: [w in TEXT("性平法第 15 條產假幾週？", d) for d in (OLD, NEW) for w in ("產假八星期", "產假十四星期")])
check("產假：沒寫條號也依日期取要點", [True, False, False, True],
      lambda: [w in " ".join(c["content"] for c in R.search_memo("分娩產假可以請幾週？", 6, 30, d) if not local_qa.is_full_text(c))
               for d in (OLD, NEW) for w in ("分娩產假 8 星期", "產假 14 星期")])  # 和 select_rules 取一樣多
check("失業給付：等待期 14 日與 7 日", [True, False, False, True],
      lambda: [w in TEXT("就保法第 11 條失業給付", d) for d in (OLD, NEW) for w in ("十四日內仍無法推介", "七日內仍無法推介")])
check("最低工資：依日期取金額", [["29,500 元"], ["30,900 元"]], lambda: [[a["amount"] for a in G("最低工資月薪", d).amounts if "月薪" in a["item"]] for d in (OLD, NEW)])
check("12-31 會提醒 1-1 的新規定", True, lambda: any("2027-01-01" in n and "14 星期" in n for n in G("性平法第 15 條產假幾週？", OLD).notices))
check("1-1 會附上舊規定", True, lambda: any("2026-12-31 以前" in n and "8 星期" in n for n in G("性平法第 15 條產假幾週？", NEW).notices))
check("新舊文字相同的不提醒", False, lambda: any("第 20 條第 2 項" in n for n in G("就保法第 20 條", OLD).notices))
check("還沒施行的條文會標示", "pending", lambda: R.query_article("性平法", "16-1", OLD)["status"])
D = lambda q, today="2026-12-25": rules.question_date(q, today)
check("日期：到職年只是背景，用離職日", "2026-12-26", lambda: D("我 2024 年到職，明天離職，資遣費怎麼算？"))
check("日期：沒寫就用今天", "2026-12-25", lambda: D("產假幾週？"))
check("日期：明年 1 月", "2027-01-01", lambda: D("我明年1月生產，產假幾週？"))
check("日期：民國年", "2027-03-15", lambda: D("116 年 3 月 15 日分娩，產假幾週？"))
check("日期：西元年月日", "2026-12-31", lambda: D("2026-12-31 被資遣，失業給付要等幾天？"))
check("日期：出生年不算", "2026-12-25", lambda: D("我是 1965 年次，幾歲可以領勞保年金？"))
check("日期：只寫 2027 年", "2027-01-01", lambda: D("2027 年產假幾週？"))
check("日期：數量不誤認成日期", "2026-12-25", lambda: D("年資 110 個月可以領多少？"))
check("新法規的條號查得到", [], lambda: [q for q in ("勞保條例第 58 條", "就業保險法第 16 條", "最低工資法第 5 條", "災保法第 90 條", "就業保險法施行細則第 19-2 條", "育兒留職停薪及育兒假實施辦法第 2 條", "勞保條例第 58 條之 1") if not G(q, NEW).articles])
check("加註會帶進主模型的原文", True, lambda: "【注意】第 1 項寫的 60 歲" in TEXT("勞保條例第 58 條", NEW))
AMT = lambda q, day: [x["amount"] for x in G(q, day).amounts]
check("分級表：月薪 35,000 元屬於勞保第 5 級", ["第 5 級（34,801～36,300 元），申報 36,300 元"], lambda: AMT("月薪 35,000 元，勞保投保薪資屬於哪一級？", NEW))
check("分級表：同一月薪在 2026 年是第 6 級", ["第 6 級（34,801～36,300 元），申報 36,300 元"], lambda: AMT("月薪 35,000 元，勞保投保薪資屬於哪一級？", OLD))
check("分級表：勞退第 26 級改版", [["第 26 級（29,501～30,300 元），申報 30,300 元"], ["第 26 級（29,501～30,900 元），申報 30,900 元"]],
      lambda: [AMT("月薪 3 萬元，勞退提繳工資是哪一級？", d) for d in (OLD, NEW)])
check("對照表：民國 50 年次請領年齡", ["64 歲"], lambda: AMT("我是民國 50 年次，勞保老年年金幾歲可以領？", NEW))
check("費率：依日期取", [["11.5%", "11.5%"], ["12%", "12%"]], lambda: [sorted(x for x in AMT("勞保費率是多少？", d) if x != "1%") for d in (OLD, NEW)])
for q, want in (("勞保老年年金幾歲可以領", "LSA-101"), ("失業給付最長領幾個月", "LSA-203"), ("育兒留職停薪津貼雙親可以領幾個月", "LSA-207"),
                ("提早就業獎助津貼怎麼算", "LSA-205"), ("勞保老年年金提前請領會少多少", "LSA-103"), ("不服勞保局核定怎麼辦", "LSA-404")):
    check(f"檢索：{q}", True, lambda: want in G(q, NEW).sources)

# P9.3
RULE4 = ["每提前 1 年減給 4%，最多減給 20%"]
check("年數乘百分比：由程式先算，不超過上限", [["算式：提前 2 年，2 × 4% ＝ 減給 8%"], ["算式：提前 7 年，7 × 4% ＝ 減給 20%"], []],
      lambda: [local_qa.yearly_hint(q, RULE4) for q in ("想早兩年領", "提前 7 年領", "2027 年領")])
check("同一張對照表合併成一行", ["請領年齡：46 年以前：60 歲；47 年：61 歲（施行日 2009）[LSA-101]", "就保費率：1%（施行日 2003）[LSA-208]"],
      lambda: local_qa.merge_amounts([{"item": "請領年齡（46 年以前）", "amount": "60 歲", "effective_date": "2009", "source_id": "LSA-101"},
                                      {"item": "請領年齡（47 年）", "amount": "61 歲", "effective_date": "2009", "source_id": "LSA-101"},
                                      {"item": "就保費率", "amount": "1%", "effective_date": "2003", "source_id": "LSA-208"}]))


check("只排除條文全文，白話寫的主要規則要留", [True, False, False],
      lambda: [local_qa.is_full_text({"heading": h, "content": c}) for h, c in (
          ("主要規則", "勞動基準法第 54 條（施行日 2024-08-02）：「勞工非有下列情形"), ("主要規則", "依「僱用部分時間工作勞工應行注意事項」陸、勞動條件基準三、例假（三）：特別休假依"), ("適用要點", "「勞動基準法第 11 條」：非有"))])

# 試算（P7.4）
import retire_calc
CALC = lambda **d: retire_calc.calculate({"as_of": "2026-12-26"} | d)
B = lambda r, title: next((b for b in r["blocks"] if b["title"].startswith(title)), None)
A = lambda b, label: next((x["amount"] for x in b["amounts"] if x["label"].startswith(label)), None) if b else None
ERR = lambda **d: str(_err(lambda: CALC(**d)))


def _err(func):
    try:
        return func()
    except ValueError as e:
        return e


def _compare():
    sys.path.insert(0, str(ROOT / "tools"))
    import calc_compare
    table = calc_compare.rows()
    return [len(table), [k for k, *_, w, g in table if abs(g - w) / w > 0.01]]


check("試算：官網 38 筆都在 1% 內", [38, []], _compare)
RET = dict(born_roc=50, age=65, hire_date="1995-03-01", retire_date="2026-11-30", avg_wage=50000)
ONLY_NEW = dict(born_roc=50, age=65, balance=1000000, paid_years=20, avg60=40000, ins_years=20)
check("年資：只有舊制（31.75 年＝45 基數）", [2250000, None], lambda: [A(B(CALC(**RET), "勞基法舊制"), "舊制"), B(CALC(**RET), "勞退新制")])
check("年資：只有新制時不顯示舊制", [None, 1000000], lambda: [B(CALC(**ONLY_NEW), "勞基法舊制"), A(B(CALC(**ONLY_NEW), "勞退新制"), "一次退休金")])
check("年資：2005-07-01 後到職不顯示舊制", None, lambda: B(CALC(**RET | {"hire_date": "2005-07-01"}), "勞基法舊制"))
BOTH = CALC(**RET, switch_date="2005-07-01", balance=1000000, paid_years=21, avg60=40000, ins_years=30)
check("年資：兩段都有，舊制只算到改選前（10 年 4 個月＝10.5 年）", [1050000, 1000000], lambda: [A(B(BOTH, "勞基法舊制"), "舊制"), A(B(BOTH, "勞退新制"), "一次退休金")])
check("三筆分開並寫明誰給付", ["勞保局給付", "雇主給付", "勞保局從個人專戶發給"], lambda: [b["payer"] for b in BOTH["blocks"]])
NOT_YET = CALC(born_roc=70, age=50, hire_date="2004-01-01", retire_date="2031-06-30", switch_date="2005-07-01", avg_wage=50000, balance=500000, avg60=40000, ins_years=20)
check("不符合條件（50 歲）：年金與專戶不給金額", [[], []], lambda: [B(NOT_YET, "勞保老年")["amounts"], B(NOT_YET, "勞退新制")["amounts"]])
check("不符合條件：說明原因", True, lambda: all(B(NOT_YET, t)["reasons"] for t in ("勞保老年", "勞退新制")))
check("舊制：14 年 55 歲不符合退休條件", [[], True], lambda: (lambda b: [b["amounts"], "還沒符合退休條件" in b["reasons"][0]])(
    B(CALC(born_roc=50, age=55, hire_date="2003-01-01", retire_date="2016-12-30", avg_wage=40000), "勞基法舊制")))
check("舊制：滿半年算 1 年、不滿半年算半年", [160000, 120000], lambda: [A(B(CALC(born_roc=50, age=65, hire_date=h, retire_date="2026-11-30", switch_date="2005-07-01", avg_wage=40000), "勞基法舊制"), "舊制") for h in ("2004-01-01", "2004-01-02")])
PEN = lambda **d: A(B(CALC(**{"born_roc": 55, "avg60": 40000, "ins_years": 20} | d), "勞保老年"), "老年年金")
check("老年年金：59 歲太早不給金額，60 歲減 20%，65 歲足額", [None, 9920, 12400], lambda: [PEN(age=a) for a in (59, 60, 65)])
# 勞工保險條例施行細則第 79 條：延後從「符合請領條件」的次月起算，離職退保後沒有繼續加保也一樣
check("老年年金：60 歲前已滿 15 年，之後沒再加保，延後 5 年增 20%", [9300, 11160], lambda: [PEN(age=a, ins_years=15) for a in (65, 70)])
check("老年年金：60 歲前已滿 15 年，60 歲後又加保 6 個月，67 歲領延後 2 年", 10379, lambda: PEN(age=67, ins_years=15, ins_after_months=6))
check("老年年金：60 歲後才滿 15 年，延後最少從滿 15 年起算", 9802, lambda: PEN(age=67, ins_years=14, ins_after_years=1, ins_after_months=6))
check("老年一次金：年資不到 15 年", [None, 400000], lambda: [PEN(age=65, ins_years=10), A(B(CALC(born_roc=55, age=65, avg60=40000, ins_years=10), "勞保老年"), "老年一次金")])
check("勞保費：2026 年", [1002, 3509], lambda: [x["amount"] for x in CALC(kind="premium", salary=40000)["blocks"][0]["amounts"]])
check("勞保費：2027 年用新分級表和新費率", "2027-01-01", lambda: CALC(kind="premium", salary=30000, as_of="2027-01-01")["blocks"][0]["data_date"])
# 就業保險投保薪資分級表，勞動部 2026-12-30 勞動保1字第1150102990號令，2027-01-01 生效
PRE = lambda **d: [x["amount"] for x in CALC(kind="premium", **d)["blocks"][0]["amounts"]]
check("勞保費：2027 年起勞保和就保各用自己的分級表（45,800、47,000、50,000 元）", [[1191, 4168], [1195, 4184], [1200, 4201]], lambda: [PRE(salary=w, as_of="2027-01-01") for w in (45800, 47000, 50000)])
check("勞保費：2026 年就保上限還是 45,800 元；沒參加就保的不受影響", [True, [1099, 3847]], lambda: [PRE(salary=50000, as_of="2026-12-31") == PRE(salary=45800, as_of="2026-12-31"), PRE(salary=50000, as_of="2027-01-01", employment_insurance=False)])
check("日期：2028 年沒有官方資料就不算", True, lambda: "不能算" in ERR(kind="premium", salary=30000, as_of="2028-01-01"))
check("日期：月退休金利率過了檢討日就不沿用", [None, True], lambda: (lambda b: [A(b, "月退休金"), "沒有官方資料" in "".join(b["reasons"])])(
    B(CALC(**ONLY_NEW, as_of="2027-03-01"), "勞退新制")))
check("每筆金額都標「僅供參考」", {"僅供參考"}, lambda: {x["note"] for b in BOTH["blocks"] for x in b["amounts"]})
check("每筆都有條號和資料日期", True, lambda: all(b["basis"] and b["data_date"] and b["authority"] for b in BOTH["blocks"]))
check("輸入錯誤說明原因", [True, True], lambda: ["要填數字" in ERR(kind="premium", salary="abc"), "要在" in ERR(kind="premium", salary="NaN")])
check("試算模組不連網、不寫檔", [], lambda: re.findall(r"import (?:socket|urllib|http|requests)|\.write|INSERT|UPDATE|mode=rw", Path(retire_calc.__file__).read_text()))

print(f"\n{sum(results)}/{len(results)} PASS")
sys.exit(0 if all(results) else 1)
