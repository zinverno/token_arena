"""Five unique configurations of the original engine, in an isolated final-run process."""
import json
import re
import sqlite3
import sys
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from scripts.phase12_discovery import verification, whole_fence, visible_answer
from token_arena.engine import Engine, CONFIGS, Gate, create
from token_arena.budget import BudgetStop
from token_arena.live_recovery import billing_get,key_funds
from token_arena.research import main_study
from token_arena.sandbox import runtime
from token_arena.schema import Challenge,config,digest
from token_arena.storage import Store,now

RUN=Path('runs/phase12-final')
PROTOCOL=Path('docs/PHASE12_FINAL_ADDENDUM.md')
COMP=Path('runs/phase12-competition')
ORDER=tuple(f'R3-{i:02}' for i in range(1,9))
FIVE=CONFIGS[:5]
OPENING=Decimal('292.506509')
def sha(path):return sha256(Path(path).read_bytes()).hexdigest()

def prepare():
    registration,_=verification()
    cfg=config('configs/phase11.json')
    with sqlite3.connect('file:runs/phase11-main/arena.db?mode=ro',uri=True) as db:
        tasks=[Challenge.model_validate_json(b) for b, in db.execute("select body from docs where kind='challenge' and id like 'R3-%' order by id")]
    with sqlite3.connect('file:runs/phase12-competition/arena.db?mode=ro',uri=True) as db:
        roles={k:json.loads(b) for k,b in db.execute("select id,body from docs where kind='roles'")}
    assert tuple(c.challenge_id for c in tasks)==ORDER and {c.challenge_id:c.checksum() for c in tasks}==main_study.lock()['holdout']
    assert all(c.checksum()==c.content_hash and c.round_id==3 for c in tasks)
    assert len(roles)==4 and all(r['models']==cfg.names for r in roles.values())
    old=json.loads((COMP/'final-estimate.json').read_bytes())
    pieces={k:{i:v[i] for i in ('solo','self','fixed')} for k,v in old['by_task'].items()}
    assert all(v['fixed']==v['adaptive'] for v in old['by_task'].values())
    total=sum(Decimal(a) for v in pieces.values() for a in v.values())
    assert total==Decimal('458.239070') and cfg.act3_limit==1300
    pre=json.loads(Path('/tmp/arena-final-preflight.json').read_bytes())
    assert key_funds(pre['balance'],Decimal(2300))[1]==OPENING
    lock=dict(version='12.1',registered=now(),protocol_sha256=sha(PROTOCOL),runner_sha256=sha(__file__),previous_registration=digest(registration),acts_zip_sha256=sha('exports/phase12-acts-i-ii.zip'),config_sha256=sha('configs/phase11.json'),tasks=main_study.lock()['holdout'],order=list(ORDER),unique_configs=list(FIVE),aliases={'adaptive':'fixed'},roles=roles,estimate=pieces,forecast=str(total),limit='1300',opening=pre)
    s=create(RUN,cfg,synthetic=False)
    with s.atomic():
        s.put('meta','main_key',dict(used=str(OPENING),limit='2300'))
        s.put('meta','policy',lock);s.put('meta','main_registration',digest(lock))
        s.put('meta','protocol',dict(version='12.1',text=PROTOCOL.read_text(),sha256=digest(PROTOCOL.read_text()),config_sha256=digest(s.get('meta','config'))))
        for cat,r in roles.items():s.put('roles',cat,r)
        for c in tasks:s.put('challenge',c.challenge_id,c.model_dump())
        s.put('freeze','3',dict(tasks=lock['tasks'],sha256=digest(lock['tasks'])))
        Engine(s).change(stage='final')
        s.event('ACT3_REGISTERED',registration=digest(lock),unique_configs=FIVE,aliases=lock['aliases'])
    s.sync_log();(RUN/'registration.json').write_text(json.dumps(lock,ensure_ascii=False,indent=2)+'\n')
    print('Зарегистрировано',digest(lock),len(tasks),total,flush=True)

class Final(Engine):
    def ask(self,key,ctx,messages,tools=None):
        task,cf,role=ctx['challenge'],ctx['config'],ctx['role']
        teams={**{k:{'solver':n} for k,n in zip(FIVE[:3],self.names)},'self':{'critic':self.names[0],'synth':self.names[0]},'fixed':{'critic':self.names[1],'synth':self.names[2]}}
        turns=range(8) if ctx['category']=='control' and role!='critic' else range(1)
        if ctx['round']!=3 or task not in ORDER or teams.get(cf,{}).get(role)!=ctx['model'] or key not in [f'{task}/{cf}/{role}/{i}' for i in turns]:
            raise Gate('Отправка вне зарегистрированной серии')
        rec=super().ask(key,ctx,messages,tools)
        if rec['provider_error'] or rec['finish_reason']!='stop' or rec['tool_calls']:return rec
        text=rec['raw']['choices'][0]['message'].get('content')
        if not isinstance(text,str):return rec
        field='critique' if role=='critic' else 'answer'
        if role=='critic':
            try: obj=json.loads(whole_fence(text))
            except ValueError:obj=None
            body=obj.get(field) if isinstance(obj,dict) else None
        else:body=visible_answer(ctx['category'],text)
        if not isinstance(body,str) or not body.strip():return {**rec,'error':rec['error'] or 'Пустой или неразбираемый видимый ответ'}
        if ctx['category']=='language' and role!='critic':
            body=re.sub(r'(?i)\b(?:moonshot(?:ai)?|kimi(?:[ -]?k3)?|qwen(?:[ -]?3\.8)?|glm(?:[ -]?5\.3)?|zhipu(?: ai)?|z-ai)\b','[название скрыто]',body)
        if rec['structured']!={field:body} or rec['error']:
            self.s.put('presentation',key,dict(raw_sha256=sha256(text.encode()).hexdigest(),body_sha256=sha256(body.encode()).hexdigest(),as_received_error=rec['error']))
        return {**rec,'structured':{field:body},'error':None}

def execute(paid):
    registration,_=verification()
    s=Store(RUN);e=Final(s,paid=paid);lock=s.get('meta','policy')
    with s.worker():
        assert lock==json.loads((RUN/'registration.json').read_bytes()) and digest(lock)==s.get('meta','main_registration')
        assert lock['previous_registration']==digest(registration) and lock['runner_sha256']==sha(__file__) and lock['protocol_sha256']==sha(PROTOCOL) and lock['acts_zip_sha256']==sha('exports/phase12-acts-i-ii.zip')
        assert tuple(c.challenge_id for c in e.tasks(3))==ORDER and lock['tasks']==s.get('freeze','3')['tasks']
        assert e.cfg==config('configs/phase11.json') and all(s.get('roles',k)==v for k,v in lock['roles'].items())
        assert not e.synthetic and e.state['manual'] and e.budget.limits['act3']==Decimal(1300)
        if paid:
            if s.all('intent') or any(r['status']!='settled' for r in s.ledger()):raise BudgetStop('Незавершённая финансовая операция')
            if s.get('meta','physical_closed'):raise Gate('Платная серия уже закрыта')
            runtime()
            _,used=key_funds(billing_get(e.provider,'/proxyapi/balance'),Decimal(2300))
            if used!=OPENING+sum(Decimal(r['actual']) for r in s.ledger()):raise BudgetStop('Расхождение открывающего расхода')
        elif not s.get('meta','physical_closed') or e.reviews():raise Gate('Требуется завершённая физическая серия и реальные бюллетени')
        # All other phases use the original six arms. Only this bounded process narrows the loop.
        try:
            with patch('token_arena.engine.CONFIGS',FIVE):e.solve(3)
        except Gate as exc:
            if not (paid and str(exc)=='Ожидается слепая оценка' and s.get('meta','ballot_batch')=='3'):raise
        except BudgetStop as exc:
            s.put('meta','financial_stop',dict(time=now(),reason=str(exc)))
            s.put('meta','ballot_batch','3');raise
        finally:s.sync_log()
        if paid:
            s.put('meta','physical_closed',True);s.event('ACT3_GENERATIONS_CLOSED',posts=len(s.ledger()),ballots=len(e.reviews()))
        else:
            assert len(s.all('trial'))==40
            e.change(stage='done');s.event('ACT3_ASSESSED',trials=40)
        s.sync_log()
        print('Физических запросов:',len(s.ledger()),'бюллетеней:',len(e.reviews()),flush=True)
if __name__=='__main__':
    if sys.argv[1:] == ['prepare']:prepare()
    elif sys.argv[1:] in (['run'],['collect']):execute(sys.argv[1]=='run')
    else:raise SystemExit('prepare | run | collect')
