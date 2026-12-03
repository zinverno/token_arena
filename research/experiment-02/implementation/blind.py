"""Anonymous local human ballots. The exported HTML needs no network or private database."""
import argparse
import collections
import html
import json
import os
from pathlib import Path
from token_arena.engine import Engine
from token_arena.schema import digest
from token_arena.storage import Store, now

ROOT=Path(__file__).resolve().parents[1]
def mode_plan():
    return {'human_raters':1,'basis':'Оператор подтвердил одного человека до первого запроса','record_llm_help':True,'second_rating':False}
def forms(s):
    if not s.get('meta','physical_closed'):raise ValueError('Физические слоты не закрыты')
    dest=ROOT/'blind';dest.mkdir(exist_ok=True)
    views=[]
    for b in sorted(s.all('blind'),key=lambda v:v['id']):
        c=s.get('challenge',b['challenge']);a=s.get('answer',b['lane'])
        views.append(dict(id=b['id'],task=c['public_prompt'],materials=c['input_artifacts'],rules=c['evaluation_rules'],answer=a['answer']))
    checksum=digest(views)
    if s.get('meta','ballot_digest',checksum)!=checksum:raise ValueError('Состав очереди изменён')
    s.put('meta','ballot_digest',checksum)
    if not views:s.put('meta','blind_closed',True)
    content=[]
    for n,v in enumerate(views,1):
        materials=v['materials']
        def render(obj):
            if isinstance(obj,dict):return '\n'.join(str(k)+' — '+render(val) for k,val in obj.items())
            if isinstance(obj,list):return '\n'.join(' · '.join(map(str,x)) if isinstance(x,list) else render(x) for x in obj)
            return str(obj)
        fields=[]
        for i,rule in enumerate(v['rules']):
            name=v['id']+'_'+str(i)
            fields.append('<fieldset><legend>'+html.escape(rule)+'</legend>'+''.join('<label><input required type="radio" name="'+name+'" value="'+x+'">'+label+'</label>' for label,x in [('Да','1'),('Нет','0')])+'</fieldset>')
        content.append('<section data-id="'+v['id']+'" data-count="'+str(len(fields))+'"><h2>Бюллетень '+str(n)+'</h2><p>'+html.escape(v['task'])+'</p><pre>'+html.escape(render(materials))+'</pre><h3>Анонимный ответ</h3><pre>'+html.escape(v['answer'])+'</pre>'+''.join(fields)+'</section>')
    page="""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; form-action 'none'"><title>Phase 13 · Слепые бюллетени</title><style>body{max-width:49rem;margin:2rem auto;padding:0 1rem;font:18px/1.5 system-ui;color:#162e39;background:white}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf3f4;padding:1rem;font:inherit}section{border-top:2px solid #335765;margin-top:3rem}fieldset{margin:.8rem 0}label{margin-right:1rem}button,select{font:inherit;padding:.45rem}</style><h1>Слепое оценивание Language Lab</h1><p>Один оператор. Оцените каждое письмо отдельно по его критериям. Выбор сохраняется в этом браузере, если локальное хранилище доступно. В конце скачайте JSON и передайте его для регистрации голосов.</p><form id="votes">"""+''.join(content)+"""<p><label>Помощь LLM <select name="assistance" required><option value="">Выберите</option><option value="none">Оценивал самостоятельно</option><option value="ChatGPT">Использовал ChatGPT</option><option value="other">Использовал другую LLM</option></select></label></p><button>Скачать оценки</button><output id="message"></output></form><script>
const f=document.querySelector('form'),key='PHASE13_VOTES_'+TOKEN;
try{const saved=JSON.parse(localStorage.getItem(key)||'{}');for(const [k,v] of Object.entries(saved)){if(f.elements[k]) f.elements[k].value=v}}catch{}
f.addEventListener('change',()=>{try{localStorage.setItem(key,JSON.stringify(Object.fromEntries(new FormData(f))))}catch{}});
f.onsubmit=(e)=>{e.preventDefault();const rows={};for(const sec of document.querySelectorAll('section')){let a=[];for(let i=0;i<Number(sec.dataset.count);i++)a.push(f.elements[sec.dataset.id+'_'+i].value==='1');rows[sec.dataset.id]=a}
const obj={version:'13.0',ballots_sha256:TOKEN,operator:'оператор',assistance:f.elements.assistance.value,checks:rows};const url=URL.createObjectURL(new Blob([JSON.stringify(obj,null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download='phase13-votes.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),5000);document.querySelector('output').textContent=' Файл оценок подготовлен.'};
</script></html>""".replace('TOKEN',json.dumps(checksum))
    (dest/'ballots.html').write_text(page)
    (ROOT/'CHECKPOINT.md').write_text(f'# Phase 13 · контрольная точка\n\nФизическая серия закрыта. В слепой очереди {sum(not b["done"] for b in s.all("blind"))} бюллетеней. [Открыть форму](blind/ballots.html).\n')
def register(s,path):
    record=json.loads(Path(path).read_bytes());bs={b['id']:b for b in s.all('blind')}
    if not s.get('meta','physical_closed') or record.get('version')!='13.0' or record.get('ballots_sha256')!=s.get('meta','ballot_digest') or record.get('operator')!='оператор' or record.get('assistance') not in ('none','ChatGPT','other'):
        raise ValueError('Не совпадают серия, оператор, способ оценки или бюллетени')
    if set(record.get('checks',{}))!=set(bs):raise ValueError('Нужны решения по всем бюллетеням')
    if s.get('meta','vote_submission') not in (None,digest(record)):raise ValueError('Уже зарегистрировано другое голосование')
    e=Engine(s)
    for k,b in bs.items():
        marks=record['checks'][k]
        if not isinstance(marks,list) or len(marks)!=len(e.challenge(b['challenge']).evaluation_rules) or any(type(v)!=bool for v in marks):raise ValueError('Неполный вектор рубрики')
        if b['done'] and marks!=s.get('answer',b['lane'])['checks']:raise ValueError('Голос расходится с предыдущим')
    s.put('meta','vote_submission',digest(record))
    for k,b in bs.items():
        if not b['done']:e.mark(k,record['checks'][k],record['operator'])
    with s.atomic():
        s.put('meta','rating_method',dict(humans=1,assistance=record['assistance'],utc=now()))
        s.put('meta','blind_closed',True)
    s.sync_log()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('file',type=Path);path=p.parse_args().file
    s=Store(ROOT/'private')
    with s.worker():register(s,path)
    print('Все голоса зарегистрированы.')
