"""One registered sequential series. Only the explicit run command can dispatch."""
import argparse
import httpx
import hashlib
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

from token_arena.budget import BudgetStop, ceiling
from token_arena.engine import Engine, Gate, create
from token_arena.live_recovery import billing_get, key_funds
from token_arena.sandbox import runtime
from token_arena.schema import Challenge, config, digest, dump
from token_arena.storage import Store, now
from scripts.phase12_discovery import visible_answer, whole_fence

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / 'private'
OLD = Path('exports/token-arena-final-research.zip')
ORIGINAL = '05e04f299aacc6c1288fb6b365618388137a4ce20f7f0f51761431480ede5428'
MAXIMUM = Decimal('1500')
START_USED = Decimal('644.273088')
SERVER = Decimal('2300')
NAMES = config('configs/phase11.json').names
MODEL = dict(S1=0,S2=1,S3=2,N1=0,N2=2,Kcrit=0,Gcrit=1,C1=0,C2=2,C3=0,C4=2,H1=2)
CRITIC = dict(C1='Kcrit',C2='Kcrit',C3='Gcrit',C4='Gcrit',H1='Gcrit')
ORDER = ('S1','S2','S3','N1','N2','Kcrit','Gcrit','C1','C2','C3','C4','H1')
SYSTEM = {
    'solver':'Решите представленную задачу самостоятельно. Выполните требования к ответу и учитывайте все публичные материалы.',
    'critic':'Проверьте первоначальный ответ по публичным условиям задачи. Перечислите конкретные замечания отдельными строками, укажите проверяемое свидетельство и применимое исправление. Если ошибок не обнаружено, явно укажите, что следует сохранить. Инструменты в роли критика недоступны.',
    'synth':'Проверьте и при необходимости исправьте первоначальный ответ, сохраняя уже правильные части. Верните полное окончательное решение задачи.'
}
for role in SYSTEM:
    SYSTEM[role]+=' Верните один JSON-объект со строковым полем '+('critique' if role=='critic' else 'answer')+'. Вложенный JSON или исходный модуль поместите строкой в это поле.'
RESET = 'Исполнитель переработки получает отдельную копию исходной среды. Ни одно действие из первой копии в ней не выполнено. Начальные условия те же. Для достижения результата действия в новой копии необходимо выполнить инструментами.'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p):return json.loads(Path(p).read_bytes())
def write(p,x):
    tmp=p.with_suffix(p.suffix+'.tmp')
    tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    os.replace(tmp,p)
def role_for(cf):
    return 'solver' if cf in ('S1','S2','S3') else 'critic' if cf in ('Kcrit','Gcrit') else 'synth'
def arms(c):return ORDER if c.category=='control' else ORDER[:-1]
def turns(c,cf):return 8 if c.category=='control' and role_for(cf)!='critic' else 1

def env_id(c,cf):
    return c.challenge_id+'/'+digest([c.challenge_id,cf,'fresh-copy'])[:12]

def source_evidence(c,draft,cf):
    out={'первоначальный ответ':draft['answer']}
    if c.category=='control':
        out.update({'первая копия':env_id(c,'S1'),'чистая копия для исполнения':('назначается исполнителю' if role_for(cf)=='critic' else env_id(c,cf)),
                    'состояние новой копии':RESET,'наблюдаемые вызовы первой копии':draft['tools']})
    return out

def handoff(c,draft):
    log=draft['tools']
    actions=[{'номер':i,'функция':q['name'],'аргументы':q['args'],'ответ инструмента':q['result']} for i,q in enumerate(log,1)]
    return {'исходная среда':env_id(c,'S1'),'целевая среда':env_id(c,'H1'),
        'начало целевой среды':{'выполненные в ней действия':[],'перенесённые изменения':[],'публичные начальные условия':'см. поле «задача»'},
        'действия по наблюдаемому порядку':actions,
        'подтверждённые результаты':[{'номер':q['номер'],'результат':q['ответ инструмента']} for q in actions if not q['ответ инструмента'].get('error')],
        'ошибки инструментов':[{'номер':q['номер'],'сообщение':q['ответ инструмента']['error']} for q in actions if q['ответ инструмента'].get('error')]}
def extra(c,cf,draft=None,critic=None):
    if role_for(cf)=='solver':return {}
    obj=source_evidence(c,draft,cf)
    if critic is not None:obj['замечания']=critic['answer']
    if cf=='H1':obj['пакет состояния']=handoff(c,draft)
    return obj

class Series(Engine):
    def __init__(self,s,paid=False):
        super().__init__(s,paid=paid)
        # New registered phase cap. The historic configuration is kept for transport and tools.
        self.budget.limits['act3']=MAXIMUM
    def ask(self,key,ctx,messages,tools=None):
        task,cf,role,turn=key.split('/')
        c=self.challenge(task)
        if (ctx['round']!=3 or ctx['challenge']!=task or cf not in arms(c) or ctx['config']!=cf
            or role_for(cf)!=role or ctx['role']!=role or ctx['model']!=NAMES[MODEL[cf]]
            or turn not in [str(i) for i in range(turns(c,cf))] or self.s.get('meta','active_lane')!='/'.join([task,cf,role])):
            raise Gate('Отправка вне зарегистрированного слота')
        messages[0]={'role':'system','content':SYSTEM[role]}
        rec=super().ask(key,ctx,messages,tools)
        if rec['provider_error'] or rec['finish_reason']!='stop' or rec['tool_calls']:return rec
        text=rec['raw']['choices'][0]['message'].get('content')
        if not isinstance(text,str):return rec
        field='critique' if role=='critic' else 'answer'
        if role=='critic':
            try: obj=json.loads(whole_fence(text))
            except ValueError:obj=None
            body=obj.get(field) if isinstance(obj,dict) else None
        else:body=visible_answer(c.category,text)
        if not isinstance(body,str) or not body.strip():return {**rec,'error':rec['error'] or 'Пустой видимый ответ'}
        if c.category=='language' and role!='critic':
            body=re.sub(r'(?i)\b(?:moonshot(?:ai)?|kimi(?:[ -]?k3)?|qwen(?:[ -]?3\.8)?|glm(?:[ -]?5\.3)?|zhipu(?: ai)?|z-ai)\b','[название скрыто]',body)
        if rec['structured']!={field:body} or rec['error']:
            self.s.put('presentation',key,dict(raw_sha256=hashlib.sha256(text.encode()).hexdigest(),shown_sha256=hashlib.sha256(body.encode()).hexdigest(),as_received=rec['error']))
        return {**rec,'structured':{field:body},'error':None}

def tasks():
    return [Challenge.model_validate(x) for x in load(ROOT/'tasks'/'frozen.json')]

def prepare():
    if (ROOT/'registration.json').exists() or DB.exists():raise Gate('Регистрация уже существует')
    from code_archive import build as first
    from language_control import build as second
    from forecast import estimate
    from blind import mode_plan
    if sha(OLD)!=ORIGINAL:raise Gate('Исторический архив изменился')
    aa,ad=first();bb,bd=second()
    cases=sorted([*aa,*bb],key=lambda c:c.challenge_id)
    expected=[f'P13-{i:02d}' for i in range(1,17)]
    assert [c.challenge_id for c in cases]==expected
    for i,c in enumerate(cases):
        assert c.category==('code','archive','language','control')[i%4] and c.round_id==3 and c.success_threshold==1
        assert c.checksum()==c.content_hash and set(c.public())=={'условие','материалы'}
    assert sum(turns(c,arm) for c in cases for arm in arms(c))==460
    assert sum(role_for(arm)!='critic' for c in cases for arm in arms(c))==148
    pre=load(ROOT/'preflight.json');assert pre['models_http']==200 and {x['id'] for x in pre['models']}=={m.id for m in config('configs/phase11.json').models}
    assert key_funds(pre['balance'],SERVER)[1]==START_USED
    write(ROOT/'tasks'/'frozen.json',[c.model_dump(mode='json') for c in cases])
    write(ROOT/'tasks'/'oracle-checks.json',{**ad,**bd})
    write(ROOT/'estimate.json',estimate(cases))
    paths=[ROOT/'RESEARCH_PROTOCOL.md',ROOT/'METHODOLOGY.md',ROOT/'tasks'/'frozen.json',ROOT/'tasks'/'oracle-checks.json',ROOT/'estimate.json',ROOT/'preflight.json',ROOT/'provider-evidence.json',*sorted((ROOT/'implementation').glob('*.py'))]
    fixed=['configs/phase11.json','uv.lock','token_arena/engine.py','token_arena/providers.py','token_arena/storage.py','token_arena/schema.py','token_arena/budget.py','token_arena/live_recovery.py','token_arena/sandbox.py','token_arena/zones.py','token_arena/research/main_study.py','token_arena/research/design.py','token_arena/research/control.py','token_arena/research/code.py','token_arena/research/archive.py','token_arena/research/language.py','scripts/phase12_discovery.py']
    registration=dict(version='13.0',utc=now(),historical_sha256=ORIGINAL,files={str(Path(p).resolve().relative_to(Path.cwd())):sha(p) for p in paths+fixed},tasks={c.challenge_id:c.content_hash for c in cases},blocks=[expected[j:j+4] for j in range(0,16,4)],order=list(ORDER),prompts=SYSTEM,reset=RESET,rating_options=mode_plan(),hard_budget=str(MAXIMUM),max_posts=460,observations=148,runtime=runtime())
    s=create(DB,config('configs/phase11.json'),synthetic=False,manual=True)
    with s.atomic():
        s.put('meta','registration13',registration);s.put('meta','main_key',dict(used=str(START_USED),limit=str(SERVER)))
        Series(s).change(stage='final')
        for c in cases:s.put('challenge',c.challenge_id,c.model_dump())
        s.event('PHASE13_REGISTERED',sha256=digest(registration))
    s.sync_log();write(ROOT/'registration.json',registration);s.db.close()
    print('Зарегистрированы 16 задач, 148 наблюдений, максимум 460 POST.',flush=True)

def lock(s):
    reg=load(ROOT/'registration.json')
    if reg!=s.get('meta','registration13') or sha(OLD)!=ORIGINAL or not all(sha(p)==v for p,v in reg['files'].items()):
        raise Gate('Расхождение зарегистрированных файлов')
    assert all(c.checksum()==reg['tasks'][c.challenge_id] and c.model_dump()==s.get('challenge',c.challenge_id) for c in tasks())
    return reg
def execute_case(e,c):
    s=e.s
    for cf in arms(c):
        k=c.challenge_id+'/'+cf;role=role_for(cf);lane=k+'/'+role
        if s.get('outcome',k):continue
        draft=s.get('answer',c.challenge_id+'/S1/solver') if role!='solver' else None
        critique=s.get('answer',c.challenge_id+'/'+CRITIC[cf]+'/critic') if cf in CRITIC else None
        missing=role!='solver' and (not draft or not (draft['answer'].strip() or draft['tools']))
        if cf in CRITIC and (not critique or critique['status']!='critique'):missing=True
        if missing:
            if role!='critic':
                technical=any(x and x['status']=='infrastructure' for x in (draft,critique))
                s.put('outcome',k,dict(task=c.challenge_id,config=cf,terminal=None,status='infrastructure' if technical else 'dependency_failed'))
            continue
        additions=extra(c,cf,draft,critique)
        if cf=='H1':
            s.put('handoff',k,additions['пакет состояния'])
        s.put('meta','active_lane',lane)
        ans=e.respond(role,NAMES[MODEL[cf]],c,cf,additions)
        if c.category=='control' and role!='critic':
            if draft is not None and draft['initial_state']!=ans['initial_state']:
                raise Gate('Нарушена независимость исходного состояния')
            s.put('environment',k,dict(instance=env_id(c,cf),initial=ans['initial_state'],last=ans['final_state'],observed=ans['tools']))
        if role!='critic':
            s.put('outcome',k,dict(task=c.challenge_id,config=cf,terminal=ans['id'],status='infrastructure' if ans['status']=='infrastructure' else 'answer'))
        if ans['status']=='infrastructure':
            raise Gate('Сверенный инфраструктурный отказ. Серия остановлена.')
    s.sync_log()

def run():
    from blind import forms
    s=Store(DB);reg=lock(s)
    with s.worker():
        if s.get('meta','physical_closed'):raise Gate('Серия уже закрыта')
        if s.all('intent') or any(r['status']!='settled' for r in s.ledger()):raise Gate('Незавершённое финансовое обязательство. Отправки запрещены.')
        e=Series(s,paid=True);catalog={c.challenge_id:c for c in tasks()};expect=load(ROOT/'estimate.json')
        reason=None
        try:
            for n,block in enumerate(reg['blocks'],1):
                if s.get('block',str(n)):continue
                if not s.get('block_open',str(n)):
                    spent=sum(Decimal(r['actual']) for r in s.ledger())
                    if MAXIMUM-spent < Decimal(expect['blocks'][str(n)]['forecast_rub']):
                        raise BudgetStop('Остаток меньше заранее рассчитанного прогноза следующего блока')
                    s.put('block_open',str(n),dict(utc=now(),spent=str(spent)))
                for t in block:execute_case(e,catalog[t])
                balance=billing_get(e.provider,'/proxyapi/balance')
                _,used=key_funds(balance,SERVER);spent=sum(Decimal(r['actual']) for r in s.ledger())
                if used!=START_USED+spent:raise BudgetStop('Баланс в конце блока не совпал с журналом')
                s.put('block',str(n),dict(balance=balance,spent=str(spent),utc=now()))
                s.sync_log()
                print(f'Блок {n} сверён. POST {len(s.ledger())}, расход {spent} ₽.',flush=True)
        except (BudgetStop,Gate) as ex:reason=str(ex)
        except (httpx.HTTPError,OSError,ValueError,TypeError,KeyError,ArithmeticError) as ex:
            reason='Инфраструктурная остановка: '+type(ex).__name__
        if reason:s.put('meta','stop_reason',reason)
        with s.atomic():
            s.put('meta','physical_closed',True);s.event('PHASE13_PHYSICAL_CLOSED',reason=reason)
        s.sync_log();forms(s)
        print('Серия закрыта. Состояние очереди доступно в CHECKPOINT.md.',flush=True)
    s.db.close()
if __name__=='__main__':
    args=argparse.ArgumentParser();args.add_argument('action',choices=['prepare','run'])
    if args.parse_args().action=='prepare':prepare()
    else:run()
