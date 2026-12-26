import json,random,sys,re; sys.path.insert(0,'src')
import local_qa as L
from prompts import build_memory_messages
f=sys.argv[1]; R=[json.loads(l) for l in open(f)]; print(len(R),list(R[0]),str(R[0])[:500])
get=lambda x:(x.get('question') or next(m['content'] for m in x['messages'] if m['role']=='user'), x.get('answer') or next(m['content'] for m in x['messages'] if m['role']=='assistant'))
R=[x for x in R if '無直接相關規則' not in get(x)[1]]
random.Random(3).shuffle(R)
m=L.LocalModel(L.BASE_MODEL,'outputs/models/b1/planC_r16_lr2e-04_len512_full_mps/checkpoint-1010')
import difflib; n=0; T=0
for x in R[:24]:
    q,a=get(x); o=m.chat(build_memory_messages(q),max_new_tokens=256,memory=True); s=difflib.SequenceMatcher(None,a,o).ratio(); n+=s>.95; T+=s
    if s<=.95 and T<30: print(round(s,2),'問',q,'\n  應',a[:160],'\n  答',o[:160])
print('幾乎一字不差',n,'/24 平均相似',round(T/24,2))
