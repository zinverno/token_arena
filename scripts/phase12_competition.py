"""Bounded continuation of research 12.0. No Act III entry point."""
import json
import re
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys

from scripts.phase12_discovery import verification, visible_answer, PROTOCOL, BASE, KEY_LIMIT
from token_arena.engine import Engine, CONFIGS, create
from token_arena.live_recovery import billing_get, key_funds
from token_arena.schema import Challenge, config, digest
from token_arena.storage import Store
from token_arena.sandbox import runtime

RUN = Path("runs/phase12-competition")
OPENING = Decimal("138.423877")
CAP = Decimal("500")
RETRO = ("R1-03", "R1-05", "R1-07")
TARGET = tuple(f"R2-{i:02}" for i in range(1,7))


def value_hash(path):
    return sha256(path.read_bytes()).hexdigest()


class Competition(Engine):
    def ask(self, key, ctx, messages, tools=None):
        task = ctx["challenge"]
        if ctx["round"] == 2 and ctx["role"] == "author":
            slot = self.s.get("author_plan", task)
            if task not in TARGET or key != task+"/author" or not slot or slot["author"] != ctx["model"] or slot["message_hash"] != digest(messages):
                raise ValueError("Незарегистрированная авторская отправка")
            return super().ask(key, ctx, messages, tools)
        rd = ctx["round"]
        freeze = self.s.get("freeze", str(rd)) or {}
        if (rd not in (1,2) or task not in (RETRO if rd==1 else TARGET)
            or ctx["role"]!="solver" or freeze.get("tasks",{}).get(task)!=self.challenge(task).checksum()
            or key not in [f"{task}/{CONFIGS[self.names.index(ctx['model'])]}/solver/{turn}" for turn in range(self.cfg.tool_limit+1)]):
            raise ValueError("Незарегистрированная решательская отправка")
        rec=super().ask(key,ctx,messages,tools)
        if rec["provider_error"] or rec["finish_reason"]!="stop" or rec["tool_calls"]:
            return rec
        text=rec["raw"]["choices"][0]["message"].get("content")
        body=visible_answer(ctx["category"],text) if isinstance(text,str) else None
        if body is None:
            return {**rec,"error":rec["error"] or "Пустой или неразбираемый видимый ответ"}
        if ctx["category"]=="language":
            body=re.sub(r"(?i)\b(?:moonshot(?:ai)?|kimi(?:[ -]?k3)?|qwen(?:[ -]?3\.8)?|glm(?:[ -]?5\.3)?|zhipu(?: ai)?|z-ai)\b","[название скрыто]",body)
        if rec["structured"]!={"answer":body} or rec["error"]:
            self.s.put("presentation", key, {"raw_sha256":sha256(text.encode()).hexdigest(),
                       "answer_sha256":sha256(body.encode()).hexdigest(),"as_received_error":rec["error"]})
        return {**rec,"structured":{"answer":body},"error":None}


def setup():
    reg,_=verification()
    funds=json.loads(Path('/tmp/arena12-act1-opening.json').read_text())
    _,used=key_funds(funds["snapshot"],KEY_LIMIT)
    tasks=[Challenge.model_validate(x) for x in json.loads((BASE/"retrospective.json").read_bytes())]
    hashes={c.challenge_id:c.checksum() for c in tasks}
    assert used==OPENING and hashes==funds["retrospective"] and set(hashes)==set(RETRO)
    s=create(RUN,config("configs/phase11.json"),synthetic=False)
    policies={"version":"12.0","registration":digest(reg),"batch_cap":str(CAP),"key_opening":str(OPENING),
              "retro_tasks":hashes,"target_slots":TARGET,"runner_sha256":value_hash(Path(__file__)),
              "source_discovery_export_sha256":value_hash(Path("exports/phase12-discovery.zip")),
              "forecast_rub":json.loads(Path("runs/phase12-discovery/revised-estimate.json").read_text())}
    with s.atomic():
        s.put("meta","main_registration",digest(policies))
        s.put("meta","policy",policies)
        s.put("meta","protocol",{"version":"12.0","text":PROTOCOL.read_text(),"sha256":digest(PROTOCOL.read_text()),"config_sha256":digest(s.get("meta","config"))})
        s.put("meta","main_key",{"limit":str(KEY_LIMIT),"used":str(OPENING)})
        s.put("meta","opening_balance",funds["snapshot"])
        for c in tasks:
            c.validation_status="approved"
            assert c.content_hash==c.checksum()
            s.put("challenge",c.challenge_id,c.model_dump())
        s.put("freeze","1",{"tasks":hashes,"sha256":digest(hashes)})
        Engine(s).change(stage="solve1")
        s.event("PHASE12_RETROSPECTIVE_FROZEN",tasks=hashes,cap=str(CAP))
    (RUN/"opening.json").write_text(json.dumps({**funds,"policy":policies},ensure_ascii=False,indent=2))
    s.sync_log()


def record(e,c,i,row):
    key=f"{c.challenge_id}/{CONFIGS[i]}"
    if row["status"]=="pending" or e.s.get("trial",key):
        return
    t=dict(id=key,round=c.round_id,config=CONFIGS[i],challenge=c.challenge_id,model=e.names[i],
           category=c.category,author=c.author_model,target=c.target_model,initial=row["id"],final=row["id"],
           critic=None,initial_success=None,success=row["success"],score=row["score"],status=row["status"],
           error=row["error"],split=c.research["split"],prediction_result=None)
    with e.s.atomic():
        e.s.put("trial",key,t)
        e.s.event("EVALUATION_COMPLETED",challenge=c.challenge_id,model=e.names[i],config=CONFIGS[i],success=t["success"])


def run(action):
    reg,_=verification()
    s=Store(RUN)
    paid=action in ("retro","authors","target")
    e=Competition(s,paid=paid)
    with s.worker():
        policy=s.get("meta","policy")
        assert s.get("meta","main_registration")==digest(policy) and policy["registration"]==digest(reg)
        assert e.cfg==config("configs/phase11.json") and not e.synthetic and policy["runner_sha256"]==value_hash(Path(__file__))
        assert policy['source_discovery_export_sha256']==value_hash(Path('exports/phase12-discovery.zip'))
        assert s.get("freeze","1")["tasks"]==policy["retro_tasks"]
        if any(r["status"]!="settled" for r in s.ledger()) or s.all("intent"):
            raise ValueError("Открытая финансовая операция, повтор POST запрещён")
        if paid:
            runtime()
            _,used=key_funds(billing_get(e.provider,"/proxyapi/balance"),KEY_LIMIT)
            if used!=OPENING+sum(Decimal(r['actual']) for r in s.ledger()):
                raise ValueError("Баланс расходится с журналом")
            e.budget.limits["act1"]=min(e.cfg.act1_limit-OPENING,CAP)
        if action=="authors":
            assert len([a for a in s.all('answer') if a['challenge'] in RETRO])==9
            plans=s.get("freeze","authors")
            if not plans or len(plans["tasks"])>6: raise ValueError("Нужен зафиксированный план авторства")
            for key,expected in sorted(plans["tasks"].items()):
                slot=s.get("author_plan",key)
                assert digest(slot)==expected and key in TARGET
                if s.get("author_text",key): continue
                ctx=dict(challenge=key,role="author",category=slot["category"],model=slot["author"],config="design",round=2)
                r=e.ask(key+"/author",ctx,slot["messages"])
                choices=r["raw"].get("choices") or [{}]
                content=(choices[0].get("message") or {}).get("content")
                s.put("author_text",key,{"id":key,"text":content,"finish":r["finish_reason"],"provider_error":r["provider_error"],
                                         "request":r["id"],"author":slot["author"],"target":slot["target"]})
                s.sync_log()
            return
        rd=2 if action in ("target","collect2") else 1
        if rd==2:
            manifest=s.get('freeze','2')
            if not manifest or manifest['sha256']!=digest(manifest['tasks']):raise ValueError("Нет заморозки рецензированных задач")
            keys=sorted(manifest['tasks'])
            for k in keys:
                if not any(ev['type']=='CHALLENGE_APPROVED' and ev['data'].get('challenge')==k and ev['data'].get('actor')=='оператор' and ev['data'].get('hash')==e.challenge(k).checksum() for ev in s.events()):
                    raise ValueError("Нет независимой рецензии")
        else:keys=RETRO
        for key in keys:
            c=e.challenge(key)
            assert c.checksum()==s.get('freeze',str(rd))['tasks'][key]
            for i,name in enumerate(e.names):
                lane=f"{key}/{CONFIGS[i]}/solver"
                row=s.get("answer",lane)
                if row is None:
                    if not paid:raise ValueError("Нет сохранённого ответа")
                    try:row=e.respond("solver",name,c,CONFIGS[i])
                    finally:s.sync_log()
                record(e,c,i,row)
        s.put("meta","ballot_batch","wave" if rd==1 else "2")
        s.sync_log()
        print("Сессий в партии",3*len(keys),"ожидают бюллетеней",len(e.reviews()))


if __name__=="__main__":
    action=sys.argv[1]
    if action=="prepare": setup()
    elif action in ("retro","authors","target","collect1","collect2"):run(action)
    else:raise SystemExit("За пределами Акта I")
