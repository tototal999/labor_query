"""在本機重做訓練語料，不用雲端模型。

答案一律由程式從 data/raw_md 的要點組成，不讓模型改寫；Qwen3.5-2B 只負責把要點寫成口語問句。
格式是「問題→答案」，不附原文，給記憶模型學。

    .venv312/bin/python src/synth.py synth --out data/synth/local_sample.jsonl --topics LSA-003 LSA-011
    .venv312/bin/python src/synth.py synth --out data/synth/train.local.jsonl
    .venv312/bin/python src/synth.py validate --file data/synth/train.local.jsonl
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable, Iterator

import local_qa
from db_init import parse_mark, split_md
from prompts import OOS_ANSWER
from retrieval import LaborRetriever
from rules import ARTICLE_NO_REGEX, LAW_NAMES_REGEX, check_answer, extract_articles, numbers_in, unsupported_numbers

RAW_MD_DIR = Path("data/raw_md")
EVAL_DIR = Path("data/eval")
OOS_FILE = Path("data/synth/oos.jsonl")  # 人工撰寫的超範圍題
VERSION = "2027-01-01"
REJECTED = Path("data/synth/rejected.txt")  # 複審時標為有問題的口語題，每行一題
CONTEXT_FILE = Path("data/synth/need_context.txt")  # 複審指出「單看一句看不懂」的規定，每行一句
NEED_CONTEXT = set(CONTEXT_FILE.read_text(encoding="utf-8").splitlines()) if CONTEXT_FILE.exists() else set()
VALID_TYPES = {"direct", "cloze", "colloquial", "contrast", "cross_doc", "out_of_scope"}
REFUSE_TYPES = {"out_of_scope"}
CROSS_DOC_PAIRS = [
    ("LSA-003", "LSA-005"), ("LSA-003", "LSA-006"), ("LSA-008", "LSA-009"), ("LSA-009", "LSA-019"),
    ("LSA-015", "LSA-018"), ("LSA-017", "LSA-018"), ("LSA-018", "LSA-020"), ("LSA-011", "LSA-014"),
    ("LSA-011", "LSA-012"), ("LSA-018", "LSA-021"), ("LSA-011", "LSA-013"),
    ("LSA-101", "LSA-102"), ("LSA-102", "LSA-103"), ("LSA-101", "LSA-105"), ("LSA-021", "LSA-101"), ("LSA-021", "LSA-403"),
    ("LSA-018", "LSA-202"), ("LSA-202", "LSA-203"), ("LSA-203", "LSA-205"), ("LSA-203", "LSA-206"), ("LSA-202", "LSA-204"),
    ("LSA-013", "LSA-207"), ("LSA-207", "LSA-401"), ("LSA-012", "LSA-401"), ("LSA-001", "LSA-402"),
]
PRONOUN_PATTERN = re.compile(r"(前項|前[二三]項|前款|(?<![基版])本條(?!件)|本法|該假別|該規定|該條(?!例)|上述|此規定|此條文|前開)")
TAG_PATTERN = re.compile(r"\[(LSA-\d+)\]")
TAIL_TAG_PATTERN = re.compile(r"^[^\[\]]+(?:\[LSA-\d+\])+$")
AMOUNT_PATTERN = re.compile(r"(?<![\d,])(?!3,000 元)\d[\d,]*\s*元")  # 3,000 元寫在勞保條例第 58-1 條，不會每年變
LAW_REF = re.compile(rf"^「([^」]*?{ARTICLE_NO_REGEX}[^」]*)」(前段|後段)?[：:](.+)$", re.S)
# 已被新法取代適用的條文只出條號題；口語問「產假幾週」時，答案必須是性平法第 15 條
SUPERSEDED = ("勞動基準法第 50 條",)
SKIP_UNITS = ("算式", "以下為", "本主題", "最低工資")
MYTH = re.compile(r"^誤區：(以為)?(.+?)。(.+)$", re.S)
# 只列繁體文章不會出現的常見簡體字
SIMPLIFIED = set("几业东个为义习书买亚产们价会伤优传体余佣关务动劳区华单卖历压发变号员围国图场处备复够头夹奖妇孙学宁实对导将尔尽层岁师带帮广应开异当录忆态总恶惯愿战户护报担拥择换据数断无时显术机权条来标树样检楼欢毕汇没济灭灵点热爱状独环现电疗监盖离种积称稳竞笔签简类约级纪纳纸线组细终经结给络统继续维综缓编缩罢罚职联胜脑节药获营虑补观规视觉计订认讨让训议记讲许论设证评识诉词试话询该详误说请诸课谁调谈谋谓谢负财责败货质费资赔赶车转轮载较边达过运还这进远违连迟适选递针钟钱错长门问间闻阅队阶际陆陈随难页项顺须顾预领题额风饭馆验黄")

# 用來核對「問題講的是不是這條規定」：概念 → 問題或規定裡可能的寫法
CONCEPTS = {k: re.compile(v) for k, v in {
    "資遣費": "資遣費", "退休金": "退休金", "特休": "特別休假|特休", "產檢假": "產檢", "陪產假": "陪產",
    "產假": "(?<!陪)產假|分娩|生完|生小孩|生孩子|流產", "婚假": "婚", "喪假": "喪|過世|去世|往生",
    "病假": "病假|傷病|生病", "事假": "事假", "生理假": "生理假|月經", "家庭照顧假": "家庭照顧",
    "育嬰": "育嬰|育兒留職|育兒留停|育兒假", "謀職假": "謀職|另謀工作|找工作|找新工作|面試", "預告": "預告", "補休": "補休",
    "加班": "加班|延長工作時間|延長工時", "休息日": "休息日|[週周]六|星期六", "例假": "例假(?!日及)",
    "國定假日": "國定假日|紀念日|節日", "輪班": "輪班", "全勤": "全勤", "留職停薪": "留職停薪",
    "試用": "試用", "部分工時": "部分工時|兼職|打工|工讀", "職災": "職業災害|職災", "勞保": "勞工保險|勞保|保險金|傷病給付",
    "老年給付": "老年給付|老年年金|老年一次金|勞保年金|勞保.{0,6}退休|退休.{0,6}勞保", "失業給付": "失業",
    "提早就業": "提早就業|提早.{0,6}(工作|上班)", "職訓津貼": "職業訓練|職訓|受訓", "就保": "就業保險|就保",
    "最低工資": "最低工資|基本工資|最低薪資", "爭議審議": "審議|訴願|勞保局.{0,8}(核定|決定|結果)|不服",
    "勞退新舊制": "新制|舊制|勞退",
}.items()}
# 規定有左邊的概念時，問題提到右邊的概念也合理
IMPLIED = {"休息日": {"加班"}, "國定假日": {"加班"}, "預告": {"謀職假"}, "勞保": {"病假"}, "育嬰": {"留職停薪"}, "留職停薪": {"育嬰"},
           "失業給付": {"謀職假", "就保"}, "提早就業": {"謀職假", "失業給付", "就保"}, "職訓津貼": {"失業給付", "就保"},
           "老年給付": {"勞保"}, "退休金": {"勞退新舊制"}, "勞退新舊制": {"退休金"}, "資遣費": {"勞退新舊制"}}
BOOKISH = re.compile(r"喪亡|屆期|抵充|事業單位|為何？|有關係嗎|有什麼關係|標準(是|怎|為)|應給予|計給|者請假|妊娠|另外，|規定")
WITHIN = re.compile(r"([\d.]+|[一二兩三四五六七八九十半]+)\s*(年|個月|月|週|日|天|小時)(以?內)")

# 改寫時不能漏掉、也不能多出來的條件；漏了答案就會對不上
KEEP = [re.compile(x) for x in (
    "銷假", "遺屬|指定請領人", "育兒假", "留職停薪|留停", "減少.{0,4}(工作|工時|幾)|少工作", "提前|提早", "延後|晚點|延期", "自願", "舊制", "新制",
    "扶養|眷屬|受養", "再次|再領|又領|再申請|再請領", "流產", "強制", "屆滿|到期", "未滿|不滿|不到|沒滿|還沒滿", "懲戒|處罰|罰", "配偶", "工作年資|年資",
    "結清|結算", "時效|消滅|過期|失效|沒效", "投保|加保", "夜間|晚上", "平均工資", "危險|特殊性質", "津貼", "全勤")]

# 先由程式把法條用語換成平常說法，再交給模型改寫
PLAIN = [(re.compile(a), b) for a, b in (
    (r"(?<![月\d] \d)(?<!月 \d\d)(?<=[\d幾]) ?日(?![期起])", "天"), ("請領(?!條件|期間|年齡|規定|人)", "領"), ("事業單位|雇主|投保單位", "公司"), ("受僱者|受僱勞工|勞工(?!保險|退休金|職業|請假)|被保險人", "員工"),
    ("喪亡", "過世"), ("妊娠", "懷孕"), ("分娩", "生產"), ("(?<!年)未滿", "不滿"), ("(?<!不)得(?=請|不|申請|選擇|繼續|領|按|向|自|資遣)", "可以"), ("發給", "給"),
    ("應(?=於|給|向|自|由|以|按|在|依)", "要"), ("屆滿", "到期"), ("(?<=[0-9 年月日天])者", ""), ("給與", "給"), ("負擔提繳之", "提繳的"), ("(?<![分為])之(?!日|前|後|內|間|一)", "的"), ("逾", "超過"))]


def spoken(text: str) -> str:
    for a, b in PLAIN:
        text = a.sub(b, text)
    return text


# 原題有、改寫後一定要留著的對象（多出來無妨）
MUST = [re.compile(x) for x in ("天災|事變|突發|災害", "休息日", "家庭照顧", "再認定", "再就業|找到工作|找到新工作", "確定", "補休", "變形工時", "人以上",
                                "災保|災害保險", "就業保險|就保", "推介|介紹", "契約|合約|離職|資遣|解僱", "再延長|再繼續|再做|超過 2|後 2", "事故", "雇主|公司|老闆", "育兒|育嬰", "子女|孩子|小孩|寶寶", "產假|流產", "非自願|被資遣|被裁", "身心障礙", "定期契約", "離婚|死亡|過世|去世")]
# 2B 常寫壞的句型
BROKEN = re.compile(r"調整的？|年不滿|假日數|部分時工|同條|幾[天日].{0,12}對嗎|(可以|能|要|能不能|需要).{0,18}(幾|多少)[^，]{0,8}嗎？|該不[會給接]|生理期|發除|預告期後|積欠|傷病假與扣薪|依同條|領資格|調整例假|能調整幾|數是幾？|公司.{0,4}請(女|員|幾|多|產|婚|喪|病)|者幾[天日]|提額|預留|要多少天的?年資|年的年資和年齡|為的？|(能|可以|該)算免|領到幾歲|最高到幾歲|延遲.{0,4}繳|延繳|一個假期|申請期限|又有多少年資")
FULL_YEARS = re.compile(r"滿 ?(\d+) ?(年|個月)(?!以?內|之?內)")

REWRITE_PROMPT = (
    "你是台灣的上班族，要用平常講話的方式問人資。使用者會給一個寫得很像法條的問題，請改寫成 4 個口語問題，"
    "意思和原來的問題完全一樣，答案也要一樣。\n"
    "規則：只輸出問題，每行一題；用繁體中文，以「？」結尾，10～45 字；原題的條件（對象、情況、期限）都要保留，"
    "原題問幾天就還是問幾天；不要加入原題沒有的事，不要寫法條號碼，不要回答問題。"
)
REWRITE_SHOTS = [
    ("女性受僱者因生理日致工作有困難者，每月得請生理假幾日？",
     "生理期很不舒服沒辦法上班，一個月可以請幾天生理假？\n女生每個月的生理假有幾天？\n我每次月經都痛到沒辦法工作，一個月能請幾天生理假？\n生理假一個月最多請幾天？"),
    ("勞動契約終止時，勞工請求發給服務證明書，雇主可以拒絕嗎？",
     "我離職了想跟公司要服務證明書，公司可以不給嗎？\n前公司不肯開服務證明書給我，這樣可以嗎？\n離職時請公司開服務證明書，公司能拒絕嗎？\n合約結束後我要服務證明書，老闆可以說不嗎？"),
    ("工資由勞雇雙方議定，但低於最低工資時，以什麼為工資數額，對嗎？",
     "跟老闆講好的薪水比最低工資還低，那要用哪個算？\n我簽的薪水低於最低工資，公司應該付我多少才對？\n講好的薪資不到最低工資時，要照什麼標準給？\n老闆說我同意了就可以低於最低工資，薪水到底要照哪個算？"),
]
QUANTITY = re.compile(r"幾|多少|多久|比例|成數|怎麼|怎樣")
UNIT = re.compile(r"(?:百分之[一二三四五六七八九十]+|[二三四五六七八九十]+分之[一二三四五六七八九十]+|\d[\d,.]*)\s*(個月|個基數|年|日|星期|週|歲|%|倍|次|小時|萬元|元|公里|人|點|%?)")


# 條文用「依第幾項」「前項」帶過的條件，改成看得懂的說法；少了這些條件，問題會和答案對不上
SPELL_OUT = [(re.compile(a), b) for a, b in (
    (r"^(繼續工作 .*未滿者|1 年以上 3 年未滿者|3 年以上者)，於", r"勞工\1，雇主資遣時應於"), (r"^勞工(\d)", r"勞工年資 \1"),
    (r"於所定之勞工工資清冊", "於勞工工資清冊"), (r"依違反規定論處", "依未給付加班費的規定處罰"), (r"依補償者", "依勞工保險條例補償者"),
    (r"雇主已依給與職業災害", "雇主已依勞動基準法給與職業災害"), (r"得就同條規定", "得就勞動基準法規定"), (r"依同條計算之資遣費", "勞退新制之資遣費"),
    (r"適用該條例之勞工", "適用勞退新制之勞工"), (r"符合該項所定各款", "符合法定"), (r"^前款之外籍", "與國民結婚之外籍"), (r"除依第 1 項請領", "除請領"), (r"^經處以罰鍰者", "違反最低工資法經處以罰鍰者"), (r"^請領災保給付前", "發生職業災害，請領災保給付前"), (r"^施行後，其他", "最低工資法施行後，其他"),
    (r"^2026 年起為 65 歲", "老年年金之請領年齡 2026 年起為 65 歲"), (r"^(同條第 2 項規定)?(第 1 款)?年齡得由", "強制退休之年齡得由"), (r"個月平均工資之資遣費", "個月平均工資之舊制資遣費"),
    (r"^剩餘月數或", "舊制資遣費之剩餘月數或"), (r"^勞工請領退休金之權利", "勞工請領舊制退休金之權利"), (r"^勞工年滿 60 歲得請領退休金", "勞工年滿 60 歲得請領勞退新制退休金"),
    (r"依第 4 項規定延長工作時間者", "因天災、事變或突發事件延長工作時間者"),
    (r"計入第 2 項所定延長工作時間總數", "計入每月加班時數上限"),
    (r"第 36 條所定之例假、休息日、第 37 條所定之休假及第 38 條所定之特別休假", "例假、休息日、國定假日及特別休假"),
    (r"^未依規定發給工資者", "補休到期未休，雇主又未依規定發給工資者"),
    (r"依第 2 項但書延長工時者", "經工會或勞資會議同意提高每月加班上限者"),
    (r"依第 2 項變更正常工作時間者", "實施 2 週變形工時者"), (r"依第 3 項變更者", "實施 8 週變形工時者"),
    (r"不受、第 32 條、.*限制", "不受一般工時、例假、休假及女性夜間工作規定之限制"),
    (r"^勞雇雙方的另行約定應以書面為之，並應參考「」", "責任制工作的約定應以書面為之，並應參考勞動基準法"), (r"^第 1 項明定須", "責任制工作的約定須"),
    (r"請同條第 1 項第 2 款以外之普通傷病假", "除未請產假的流產病假外，請普通傷病假"),
    (r"^非有下列情事之一者，雇主不得預告勞工終止勞動契約：一、(.*)時$", r"雇主在\1時得資遣勞工"), (r"^[二三四]、(.*)時$", r"雇主在\1時得資遣勞工"),
    (r"^五、勞工對於所擔任之工作確不能勝任時$", "勞工對於所擔任之工作確不能勝任時，雇主得資遣勞工"),
    (r"^勞工有該項各款情形之一者，雇主得不經預告終止契約，包括：(.*)$", r"勞工\1者，雇主得不經預告解僱"),
    (r"^((對雇主、雇主家屬|受有期徒刑|違反勞動契約或|故意損耗|無正當理由繼續曠工).*)$", r"勞工\1者，雇主得不經預告解僱"),
    (r"^(\d[^，]* 年未滿者(每年)?|10 年以上者每 1 年加給)", r"工作年資 \1"), (r"^(工作年資 .*年未滿者)(每年)? (\d+) 日$", r"\1，特別休假\2 \3 日"), (r"^(工作年資 10 年以上者)", r"\1，特別休假"),
    (r"喪亡者 (\d+ 日)", r"喪亡者，喪假 \1"), (r"流產者 (\d+ (日|星期))", r"流產者，產假 \1"), (r"^未請畢之日數，雇主應合併產假", "產檢假未請畢之日數，雇主應合併產假"),
    (r"條文原寫的產假 8 星期，自 2027-01-01 起適用第 1 項，分娩產假", "2027 年起分娩產假"),
    (r"^並規定第 1 項關於產假之事項，適用本項規定", "2027 年起分娩產假適用性別平等工作法的規定"),
    (r"^的終止屬於預告終止，雇主須依第 1 項規定期間預告，並依發給資遣費", "雇主資遣勞工時須依規定期間預告，並發給資遣費"),
    (r"^第 1 項的終止不經預告.*", "雇主懲戒解僱勞工時不經預告，也不用發給資遣費"),
    (r"未依第 1 項規定期間預告", "未依規定期間預告"), (r"應準用第 1 項規定期間預告雇主", "應依年資所定期間預告雇主"),
    (r"^適用之退休金制度（新制）者.*終止契約時，", "適用勞退新制者被資遣時，"), (r"，不適用之規定$", ""),
    (r"^陸、勞動條件基準三、例假(（.）)?：", "部分工時勞工："), (r"事、病假依「」辦理", "事、病假依勞工請假規則辦理"), (r"產假依及規定辦理", "產假依法辦理"),
    (r"^試用期間仍有「」之適用：", "試用期間"), (r"應依第 5 款「不能勝任工作」終止契約，並依辦理預告、依或給付資遣費", "應以不能勝任工作為由終止契約，並辦理預告、給付資遣費"),
    (r"或因、第 13 條但書、.*離職$", "或因資遣、雇主違法等法定情事離職"), (r"仍以第 16 條規定之給付期間為限", "仍以失業給付的最長期間為限"),
    (r"^未能於 7 日內辦理時", "公立就業服務機構未能於 7 日內推介就業或安排職業訓練時"), (r"依辦理育兒留職停薪", "依性別平等工作法辦理育兒留職停薪"),
    (r"^爭議結果確定申請人不符", "離職事由的爭議結果確定申請人不符"),
    (r"^勞退新制施行前已適用，(.*)繼續適用之退休金", r"勞退新制施行前已適用勞動基準法，\1繼續適用勞動基準法之退休金"),
    (r"依、第 13 條但書、第 14 條、第 20 條、第 53 條、第 54 條等法定", "依法定"), (r"不低於及第 84-2 條規定之", "不低於勞動基準法之"),
    (r"符合或第 54 條退休規定", "符合勞動基準法退休規定"), (r"^選擇繼續適用舊制", "選擇繼續適用舊制"),
    (r"適用於適用之勞工", "適用於適用勞動基準法之勞工"), (r"依給付標準賠償", "依就業保險給付標準賠償"),
    (r"^投保單位違反經處以", "投保單位違反就業保險法經處以"), (r"家庭成員依請事假者", "家庭成員請事假者"), (r"得依前項規定請事假", "得請事假"),
    (r"^其請假日數併入事假", "家庭照顧假日數併入事假"), (r"^不服審議結果時", "不服災保審議結果時"), (r"^審議結果視同", "就業保險的審議結果視同"),
    (r"^撤回後不得", "爭議審議申請撤回後不得"))]


def cloze(fact: dict[str, Any], target: str) -> str:
    """把規定的一句話直接改成問句：最後一個數字換成「幾」；沒有數字的改成是非題。答案一定對得上。"""
    everything = targets(fact) if "answer" in fact else []
    before = everything[:everything.index(target)] if target in NEED_CONTEXT and target in everything else []
    for a, b in SPELL_OUT:
        target, before = a.sub(b, target), [a.sub(b, x) for x in before]
    text = re.sub(r"「[^」]*」|（[^）]*）", "", target).replace("；", "，").strip("，。 ")
    text = re.sub(r"(同條|同法)?(依|與|或|及|、)?\s*第 [\d-]+ (項|款|條)(但書)?((至|及|、|與)\s*第 [\d-]+ (項|款|條))*(規定|所定之|所定|所稱)?", "", text).lstrip("，、 ")
    hits = [m for m in UNIT.finditer(text) if not re.search(r"第\s*$|民國[^，]{0,12}$|20\d\d$|月 ?$|沒有 ?$|以 30 日為 ?$|歲起逐步提高，以 ?$|自 ?$", text[:m.start()]) and not re.match(r"20\d\d 年", text[m.start():])
            and not re.match(r"\s*(條|項|款|月)", text[m.end():])]
    if hits:
        m = hits[-1]
        ask = {"%": "百分之幾", "元": "多少元", "萬元": "多少萬元", "": "多少"}.get(m[1], "幾" + ("" if not m[1] else m[1]))
        text = text[:m.start()].rstrip() + ask + text[m.end():].lstrip()
    elif "不得" in text:
        text = text[::-1].replace("得不", "以可", 1)[::-1] + "嗎"
    else:
        text += "，對嗎"
    if before:  # 單看這一句不知道在講什麼，把前面幾句一起放進題目
        head = re.sub(r"「[^」]*」|（[^）]*）|(同條)?第 [\d-]+ (項|款)(規定|所定)?", "", "，".join(before)).replace("；", "，")
        text = f"{head}。{text}"
    elif not concepts(text) & concepts(fact["title"]) and "職業災害" not in text:
        text = f"{fact['title']}：{text}"
    return text + "？"


def shot_messages(system: str, shots: list[tuple[str, str]], user: str) -> list[dict[str, str]]:
    out = [{"role": "system", "content": system}]
    for q, a in shots:
        out += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
    return out + [{"role": "user", "content": user}]


ANSWER_PROMPT = (
    "只根據使用者給的規定回答問題，用一句話，照規定寫出數字。"
    "規定沒有寫到問題問的事，或問題沒講清楚是哪一種情況時，只輸出：沒寫到"
)


PICK_PROMPT = (
    "以下是幾條勞動規定和一個問題。請選出能直接、完整回答這個問題的那一條，只輸出編號。"
    "問題沒講清楚在問哪一種情況，或沒有一條能直接回答時，輸出 0。"
)


def plain(text: str) -> str:
    """拿掉引用法規名稱的引號：「勞動基準法第 24 條」→ 勞動基準法第 24 條。"""
    text = re.sub(rf"「([^」]*{ARTICLE_NO_REGEX}[^」]*)」", r"\1", text)
    return re.sub(r"該條(?!例)", "同條", text).strip()


def load_facts(sid: str, md_dir: Path = RAW_MD_DIR) -> list[dict[str, Any]]:
    """每個帶條號的要點是一個事實；每個誤區是一個辨正題。"""
    title, units = split_md((md_dir / f"{sid}.md").read_text(encoding="utf-8"))
    facts: list[dict[str, Any]] = []
    for heading, unit in units:
        start, end, unit = parse_mark(unit)
        if start > VERSION or (end and end < VERSION):  # 只教 VERSION 當天有效的規定
            continue
        if heading == "適用要點" and (m := LAW_REF.match(unit)):
            ref = m[1] + (m[2] or "")
            facts.append({"sid": sid, "title": title, "kind": "rule", "unit": unit, "ref": ref,
                          "answer": f"依{ref}，{plain(m[3])}"})
        elif heading == "適用要點" and re.search(ARTICLE_NO_REGEX + "|勞動部見解|應行注意事項", unit) and not unit.startswith(SKIP_UNITS):
            # 沒有「條號：」開頭的要點，整句當答案，不出條號題
            facts.append({"sid": sid, "title": title, "kind": "rule", "unit": unit, "ref": "",
                          "answer": plain(unit).replace("「僱用部分時間工作勞工應行注意事項」", "僱用部分時間工作勞工應行注意事項")})
        elif heading == "常見誤區" and (m := MYTH.match(unit)):
            claim = plain(m[2])
            facts.append({"sid": sid, "title": title, "kind": "myth", "unit": unit, "ref": "",
                          "question": f"{claim}，這樣對嗎？", "answer": f"不對。{plain(m[3])}"})
    return facts


def body_of(fact: dict[str, Any]) -> str:
    """答案去掉法規名稱和條號，避免「勞工退休金條例」被當成在講退休金。"""
    return re.sub(rf"({LAW_NAMES_REGEX}|僱用部分時間工作勞工應行注意事項)(施行細則)?(\s*{ARTICLE_NO_REGEX})?",
                  "", fact["answer"])


def concepts(text: str) -> set[str]:
    return {k for k, p in CONCEPTS.items() if p.search(text)}


def targets(fact: dict[str, Any]) -> list[str]:
    """一條規定有好幾句時，逐句出題，免得問題把兩句的條件混在一起。"""
    body = re.sub(r"^依[^，]{0,12}，", "", body_of(fact)).strip("，。 ")
    parts = [x.strip("，。 ") for x in re.split(r"[；。]", body)]
    return [x for x in parts if len(x) >= 8] or [body]


def normal_within(text: str) -> set[str]:
    return {f"{'/'.join(sorted(map(str, numbers_in(m[0])))) or m[1].replace('一', '1')}{m[2].replace('天', '日')}" for m in WITHIN.finditer(text)}


def question_errors(question: str, facts: list[dict[str, Any]], base: str = "", max_len: int = 60) -> list[str]:
    """base 是程式改出來的原題；改寫後不能多出數字、換掉問的東西或問到別的假別。"""
    errs = []
    if not question.endswith("？") or not 8 <= len(question) <= max_len:
        errs.append("長度或結尾不符")
    if extract_articles(question) != ([], []):
        errs.append("寫出條號或法規名稱")
    asked, told = numbers_in(question), set().union(*(numbers_in(f["answer"]) for f in facts))
    if asked - numbers_in(base) and (asked - numbers_in(base)) & told:
        errs.append("洩漏答案數字")
    elif base and asked - numbers_in(base) - told:
        errs.append("多出原題沒有的數字")
    if base and bool(QUANTITY.search(base)) != bool(QUANTITY.search(question)):
        errs.append("問的東西和原題不同")
    if re.search(r"這條|該條|此條|該項|這項|規定裡|上述", question):
        errs.append("使用代稱")
    if re.search(r"幾多|點樣|唔|咩", question):
        errs.append("不是台灣用語")
    if set(question) & SIMPLIFIED:
        errs.append("含簡體字")
    if m := BOOKISH.search(question):
        errs.append(f"不像口語（{m[0]}）")
    mine, allowed = concepts(question), set()
    for f in facts:
        have = concepts(body_of(f)) | concepts(f["title"])
        have |= {y for x in have for y in IMPLIED.get(x, ())}
        allowed |= have
    need = concepts(base)
    if need and not need & mine:
        errs.append("沒講是哪一種假、費用或情況")
    if extra := mine - allowed:
        errs.append(f"問到規定沒講的事（{'、'.join(sorted(extra))}）")
    core = base.split("：", 1)[-1]
    if base and (numbers_in(core) - {"1"}) - asked:
        errs.append("漏掉原題的數字條件")
    if lost := [k.pattern.split("|")[0] for k in KEEP if base and bool(k.search(core)) != bool(k.search(question))]:
        errs.append(f"條件和原題不同（{'、'.join(lost)}）")
    if lost := [k.pattern.split("|")[0] for k in MUST if base and k.search(base) and not k.search(question)]:
        errs.append(f"漏掉對象（{'、'.join(lost)}）")
    if base and not set(FULL_YEARS.findall(question)) <= set(FULL_YEARS.findall(core)):
        errs.append("期間條件和規定不同")
    if base and re.search(r"(幾|多少) ?歲", question) and not re.search(r"(幾|多少) ?歲", core):
        errs.append("問的東西和原題不同")
    if BROKEN.search(question):
        errs.append("句子不通")
    if base and normal_within(question) != normal_within(core):
        errs.append("期間條件和規定不同")
    return errs


def clean_lines(raw: str) -> list[str]:
    lines = [re.sub(r"^(\d+[.、)）]|[\s\-•*]+)+\s*", "", x).strip(" 「」\"").replace("?", "？") for x in raw.splitlines()]
    return [x for x in dict.fromkeys(lines) if x]


def ask_questions(base: str, chat: Callable[..., str], rounds: int = 4) -> Iterator[str]:
    """把程式改出來的原題交給模型改寫成口語；還不夠時再抽，最後才用程式換過用語的原題。"""
    msgs, seen = shot_messages(REWRITE_PROMPT, REWRITE_SHOTS, spoken(base)), set()
    for n in range(rounds):
        for q in clean_lines(chat(msgs, max_new_tokens=160, **({"temperature": round(0.7 + 0.1 * n, 1)} if n else {}))):
            if q not in seen:
                seen.add(q)
                yield q
    title, _, core = spoken(base).rpartition("：")
    yield core if not title or concepts(core) else f"關於{title}，{core}"


def answerable(question: str, fact: dict[str, Any], target: str, chat: Callable[..., str]) -> bool:
    """回答測試：只看這條規定，模型要答得出來；問數量時，答的數字要出自想問的那一句。"""
    raw = chat([{"role": "system", "content": ANSWER_PROMPT},
                {"role": "user", "content": f"規定：{plain(fact['answer'])}\n\n問題：{question}"}], max_new_tokens=80)
    if "沒寫到" in raw:
        return False
    want = numbers_in(target)
    if want and re.search(r"幾|多少|多久", question):
        return bool((numbers_in(raw) - numbers_in(question)) & want)
    return True


def too_similar(a: str, b: str) -> bool:
    """字面相似，或兩字詞重疊超過六成，都算近似題。"""
    if difflib.SequenceMatcher(None, a, b).ratio() >= 0.85:
        return True
    x, y = ({t[i:i + 2] for i in range(len(t) - 1)} for t in (re.sub(r"\W", "", a), re.sub(r"\W", "", b)))
    return len(x & y) / max(1, len(x | y)) >= 0.6


class ChatCache:
    """把模型輸出逐次存檔；中斷後重跑同一指令，會從斷掉的地方接著做。"""

    def __init__(self, chat: Callable[..., str], path: Path):
        self.chat, self.path = chat, path
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        self.seen: dict[str, str] = {}
        for x in lines:
            try:
                key, value = json.loads(x)
            except ValueError:  # 寫到一半中斷的那一行，重新產生就好
                continue
            self.seen[key] = value

    def __call__(self, messages: list[dict[str, str]], **kw: Any) -> str:
        key = hashlib.sha256(json.dumps([messages, kw], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        if key not in self.seen:
            self.seen[key] = self.chat(messages, **kw)
            with self.path.open("a", encoding="utf-8") as f:
                f.write("\n" + json.dumps([key, self.seen[key]], ensure_ascii=False))
        return self.seen[key]


class Builder:
    def __init__(self, retriever: LaborRetriever, chat: Callable[..., str], eval_questions: list[str]):
        self.retriever, self.chat, self.eval_questions = retriever, chat, eval_questions
        self.records: list[dict[str, Any]] = []
        self.dropped: list[dict[str, str]] = []
        self.rejected = set(REJECTED.read_text(encoding="utf-8").splitlines()) if REJECTED.exists() else set()

    def drop(self, question: str, reason: str) -> None:
        self.dropped.append({"question": question, "reason": reason})

    def add(self, rtype: str, question: str, answer: str, facts: list[dict[str, Any]]) -> bool:
        """記憶模型不看原文，所以不要求檢索排得到；只檢查重複、問題有沒有歧義、答案有沒有出處。"""
        if question in self.rejected:
            self.drop(question, "複審標為有問題")
            return False
        if any(too_similar(question, q) for q in self.eval_questions):
            self.drop(question, "和題庫太像")
            return False
        limit = 1.0 if rtype in ("direct", "cloze") else 0.85  # 這兩種由程式照規定改寫，不同規定才會相近
        if any(difflib.SequenceMatcher(None, question, r["question"]).ratio() >= limit for r in self.records if r["type"] == rtype):
            self.drop(question, "和已產生的題目太像")
            return False
        sources = list(dict.fromkeys(f["sid"] for f in facts))
        if rtype == "colloquial" and not self.picks(question, facts[0]):
            self.drop(question, "模型反查時選不到這條規定")
            return False
        if facts:
            answer += "".join(f"[{s}]" for s in sources)
            units = [f["unit"] for f in facts]
            err = check_answer(answer, units, set(sources))
            if err or unsupported_numbers(answer, question, units):
                self.drop(question, err or "數字不在原文")
                return False
        self.records.append({
            "id": f"{rtype}-{sum(r['type'] == rtype for r in self.records) + 1:03d}", "source": sources,
            "version": VERSION, "type": rtype, "question": question, "answer": answer,
        })
        return True

    def picks(self, question: str, fact: dict[str, Any]) -> bool:
        """反查：把同主題的規定、檢索到的相近規定和答案混在一起，讓模型從問句選規定，選回答案才算問得清楚。"""
        near = [c["content"] for c in self.retriever.search_memo(question) if c["heading"] == "適用要點"]
        same = [f["unit"] for f in load_facts(fact["sid"]) if f["kind"] == "rule"] if (RAW_MD_DIR / f"{fact['sid']}.md").exists() else []
        options = sorted({plain(u) for u in near + same + [fact["unit"]]})
        listing = "\n".join(f"{i}. {o}" for i, o in enumerate(options, start=1))
        raw = self.chat([{"role": "system", "content": PICK_PROMPT},
                         {"role": "user", "content": f"{listing}\n\n問題：{question}"}], max_new_tokens=8)
        m = re.search(r"\d+", raw)
        return bool(m) and m[0] == str(options.index(plain(fact["unit"])) + 1)

    def cross(self, a: str, b: str, by_topic: dict[str, list[tuple[dict[str, Any], str]]], limit: int = 4) -> None:
        """把兩個主題各一個已通過檢查的口語問題合成一題，答案是兩條規定；每條規定在同一配對只用一次。"""
        first, second = ({f["unit"]: (f, q) for f, q in by_topic.get(s, [])} for s in (a, b))
        for (fa, qa), (fb, qb) in list(zip(first.values(), second.values()))[:limit]:
            self.add("cross_doc", f"{qa}另外，{qb}", f"{fa['answer'].rstrip('。')}。{fb['answer']}", [fa, fb])

    def run(self, topics: list[str], per_fact: int = 3, oos_limit: int | None = None) -> None:
        by_topic: dict[str, list[tuple[dict[str, Any], str]]] = {}
        endings = ("規定了什麼？", "怎麼規定？", "的內容是什麼？")
        for sid in topics:
            for n, fact in enumerate(load_facts(sid)):
                if fact["kind"] == "myth":
                    self.add("contrast", fact["question"], fact["answer"], [fact])
                    continue
                if fact["ref"]:
                    self.add("direct", fact["ref"] + endings[n % 3], fact["answer"], [fact])
                if fact["ref"].startswith(SUPERSEDED):
                    continue
                goals = targets(fact)
                for goal in goals:
                    base = cloze(fact, goal)
                    self.add("cloze", base, fact["answer"], [fact])
                    kept = 0
                    for q in ask_questions(base, self.chat):
                        if kept >= max(1, per_fact - len(goals) + 1):
                            break
                        if errs := question_errors(q, [fact], base):
                            self.drop(q, "、".join(errs))
                        elif not answerable(q, fact, goal, self.chat):
                            self.drop(q, "只看規定答不出這個問題")
                        elif self.add("colloquial", q, fact["answer"], [fact]):
                            kept += 1
                            by_topic.setdefault(sid, []).append((fact, q))
        for a, b in CROSS_DOC_PAIRS:
            self.cross(a, b, by_topic)
        oos = [json.loads(x)["question"] for x in OOS_FILE.read_text(encoding="utf-8").splitlines() if x.strip()]
        kept_oos = 0
        for q in oos:
            if oos_limit is None or kept_oos < oos_limit:
                kept_oos += self.add("out_of_scope", q, OOS_ANSWER, [])


def validate_record(rec: dict[str, Any], valid_sources: set[str], seen_ids: set[str]) -> list[str]:
    missing = {"id", "source", "version", "type", "question", "answer"} - rec.keys()
    if missing:
        return [f"缺少欄位 {sorted(missing)}"]
    errors: list[str] = []
    if rec["id"] in seen_ids:
        errors.append("重複的 id")
    seen_ids.add(rec["id"])
    if rec["type"] not in VALID_TYPES:
        errors.append(f"無效 type {rec['type']}")
    if hits := PRONOUN_PATTERN.findall(rec["question"] + rec["answer"]):
        errors.append(f"殘留代名詞 {sorted(set(hits))}")
    if rec["type"] in REFUSE_TYPES:
        if rec["source"] or rec["answer"] != OOS_ANSWER:
            errors.append("拒答題的 source 須為空、answer 須為固定句")
        return errors
    if not set(rec["source"]) <= valid_sources or not rec["source"]:
        errors.append("來源不存在")
    if not TAIL_TAG_PATTERN.match(rec["answer"]):
        errors.append("來源標記必須全部放在結尾")
    if set(TAG_PATTERN.findall(rec["answer"])) != set(rec["source"]):
        errors.append("標記與 source 不一致")
    if rec["type"] == "cross_doc" and len(set(rec["source"])) < 2:
        errors.append("跨文件題至少要有兩個來源")
    if AMOUNT_PATTERN.search(rec["answer"]):
        errors.append("含具體金額，應查 legal_amount")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="本機產生訓練語料與格式檢查")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("synth")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--topics", nargs="*", help="只跑指定主題，例如 LSA-003")
    s.add_argument("--oos-limit", type=int, default=None)
    v = sub.add_parser("validate")
    v.add_argument("--file", type=Path, required=True)
    args = parser.parse_args()
    all_topics = [p.stem for p in sorted(RAW_MD_DIR.glob("LSA-*.md"))]

    if args.cmd == "validate":
        seen: set[str] = set()
        rows = [json.loads(x) for x in args.file.read_text(encoding="utf-8").splitlines() if x.strip()]
        bad = [(r.get("id"), e) for r in rows if (e := validate_record(r, set(all_topics), seen))]
        for item in bad:
            print("  -", *item)
        print(f"檢查 {len(rows)} 筆，{len(bad)} 筆有問題")
        raise SystemExit(1 if bad else 0)

    if args.out.exists():
        raise SystemExit(f"{args.out} 已存在，請換檔名或先改名。")
    eval_questions = [json.loads(x)["question"] for p in EVAL_DIR.glob("*.jsonl")
                      for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]
    builder = Builder(LaborRetriever(), ChatCache(local_qa.LocalModel().chat, args.out.with_suffix(".cache.jsonl")), eval_questions)
    builder.run(args.topics or all_topics, oos_limit=args.oos_limit)
    seen = set()
    good = []
    for r in builder.records:
        if errs := validate_record(r, set(all_topics), seen):
            builder.drop(r["question"], "、".join(errs))
        else:
            good.append(r)
    for path, rows in ((args.out, good), (args.out.with_suffix(".dropped.jsonl"), builder.dropped)):
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    counts = {t: sum(r["type"] == t for r in good) for t in sorted(VALID_TYPES)}
    print(f"已輸出 {len(good)} 筆 {counts}；淘汰 {len(builder.dropped)} 筆")


if __name__ == "__main__":
    main()
