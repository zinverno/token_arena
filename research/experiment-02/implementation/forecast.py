"""Price new messages and repeated histories using observed role-specific token densities."""
from collections import defaultdict
from decimal import Decimal as D
from statistics import median
import csv
import json
from pathlib import Path
from zipfile import ZipFile
from token_arena.budget import ceiling
from token_arena.research.control import TOOLS
from token_arena.schema import config,dump
from series import OLD,MODEL,CRITIC,SYSTEM,extra,role_for,arms,turns

def size(msg,tools):return len(dump([msg,tools]).encode())
def estimate(cases):
    models=config('configs/phase11.json').models
    with ZipFile(OLD) as z:
        calls=json.loads(z.read('raw/final/call.json'));answers=json.loads(z.read('raw/final/answer.json'))
        prior=json.loads(z.read('raw/final/challenge.json'));paid=json.loads(z.read('raw/final/finance.json'))['act3_confirmed']
    assert len(calls)==109 and D(paid)==D('351.766579')
    historic=D(0); projected=D(0);stress=D(0);bound=D(0);expected=0;slots=[]
    blocks=defaultdict(lambda:{'forecast_rub':D(0),'expected_posts':0,'max_posts':0})
    for i,c in enumerate(cases):
        peers=[k for k,v in prior.items() if v['category']==c.category]
        def public_bytes(t):
            v=prior[t]
            return len(dump({'условие':v['public_prompt'],'материалы':v['input_artifacts']}).encode())
        new_size=len(dump(c.public()).encode());peers.sort(key=lambda t:abs(public_bytes(t)-new_size))
        b=blocks[str(i//4+1)]
        for cf in arms(c):
            role=role_for(cf);model=models[MODEL[cf]]
            hist_cf=('solo-'+str(MODEL[cf]+1) if role=='solver' else 'fixed' if (role=='critic' and cf=='Gcrit') or (role=='synth' and MODEL[cf]==2) else 'self')
            incident=lambda t:[v for k,v in calls.items() if k.startswith(f'{t}/{hist_cf}/{role}/')]
            template=next(t for t in peers if incident(t))
            data=sorted(incident(template),key=lambda q:int(q['id'].rsplit('/',1)[1]))
            draft=answers[template+'/solo-1/solver']
            critic=None if cf not in CRITIC else answers[template+('/fixed/critic' if CRITIC[cf]=='Gcrit' else '/self/critic')]
            job={'задача':c.public(),**extra(c,cf,draft,critic)}
            initial=[{'role':'system','content':SYSTEM[role]},{'role':'user','content':dump(job)}]
            series_cost=D(0);sc_cost=D(0)
            for turn in range(turns(c,cf)):
                record=data[min(turn,len(data)-1)]
                msgs=initial+record['request']['messages'][2:]
                tools=record['request'].get('tools',[])
                density=D(record['input_tokens'])/size(record['request']['messages'],tools)
                estimated_input=int(round(size(msgs,tools)*density))
                forecast=(estimated_input*model.input+record['output_tokens']*model.output)/D(1000000)
                stress_input=estimated_input+max(0,turn-len(data)+1)*4106
                full=(stress_input*model.input+4106*model.output)/D(1000000)
                # With unknown shared drafts/critics or appended history use the absolute context ceiling.
                # The actual, usually much smaller byte bound is computed and persisted before every POST.
                if turn==0 and role=='solver':
                    actual_tools=TOOLS if c.category=='control' else []
                    upper=ceiling(model,initial,actual_tools,4106)
                else:
                    upper=((model.context_floor-4106)*model.input+4106*model.output)/D(1000000)
                slots.append(dict(task=c.challenge_id,config=cf,role=role,turn=turn,model=model.id,history_template=record['id'],forecast_rub=str(forecast) if turn<len(data) else None,stress_rub=str(full),permitted_upper_rub=str(upper)))
                if turn<len(data):series_cost+=forecast
                sc_cost+=full;bound+=upper
            expected+=len(data);projected+=series_cost;stress+=sc_cost
            b['forecast_rub']+=series_cost;b['expected_posts']+=len(data);b['max_posts']+=turns(c,cf)
            # Same eleven/twelve nodes on the two historical tasks/category, ignoring input length changes.
            historic+=sum((sum(D(q['actual']) for q in incident(t)) for t in peers),D(0))/len(peers)
    return dict(historical_actual_rub=paid,historical_actual_posts=109,historical_five_arms_scaled_to_16=str(D(paid)*2),historical_role_mix_rub=str(historic),forecast_rub=str(projected),expected_posts=expected,max_posts=len(slots),stress_rub=str(stress),absolute_upper_ignoring_budget_rub=str(bound),blocks={k:{**v,'forecast_rub':str(v['forecast_rub'])} for k,v in blocks.items()},per_call=slots)
