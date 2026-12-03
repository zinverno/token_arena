"""Read-only Phase 13 source snapshot, paired analysis and conditional local publication."""
from __future__ import annotations

import ast
import csv
import hashlib
import json
import sqlite3
import subprocess
from collections import Counter, defaultdict
from decimal import Decimal
from html import escape
from pathlib import Path
from statistics import median

from token_arena.research import archive

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = ("code", "archive", "language", "control")
CONFIGS = ("S1", "S2", "S3", "N1", "N2", "C1", "C2", "C3", "C4", "H1")
PAIRINGS = (("C1", "N1"), ("C2", "N2"), ("C3", "N1"), ("C4", "N2"),
            ("C1", "C3"), ("C2", "C4"), ("C1", "C2"), ("C3", "C4"), ("C4", "H1"))
CRITIC = {"C1": "Kcrit", "C2": "Kcrit", "C3": "Gcrit", "C4": "Gcrit", "H1": "Gcrit"}
CRIT_ROWS = ("task", "critic_id", "claim_id", "quote", "kind", "draft_error_present", "specific",
             "applicable", "false_statement", "criterion", "draft_evidence", "branch", "error_fixed",
             "new_error", "branch_evidence", "status")
CONTROL_JUDGMENTS = {"confirmed", "unsupported", "mixed", "no_completion_claim", "indeterminate"}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    target = path.with_suffix(path.suffix + ".tmp")
    target.write_text(value, encoding="utf-8")
    target.replace(path)


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), default=str)


def write_csv(path, records, fields=None):
    rows = list(records)
    fields = fields or list(rows[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as fp:
        out = csv.DictWriter(fp, fieldnames=fields)
        out.writeheader()
        for row in rows:
            out.writerow({k: dump(v) if isinstance(v, (list, dict)) else v for k, v in row.items()})
    tmp.replace(path)


def grid(headers, rows):
    clean = lambda v: str(v if v is not None else "—").replace("|", "∣").replace("\n", " ")
    return "\n".join("| " + " | ".join(map(clean, row)) + " |" for row in [headers, ["---"]*len(headers), *rows])


def numeric(v, digits=3):
    return "—" if v is None else f"{v:.{digits}f}".replace(".", ",")


def label(n, d):
    return f"{n}/{d}" if d else "— (0)"


def planned():
    for i in range(16):
        cat = CATEGORIES[i % 4]
        for cfg in CONFIGS if cat == "control" else CONFIGS[:-1]:
            yield f"P13-{i+1:02d}", cat, cfg


def lane(task, cfg):
    role = "solver" if cfg in CONFIGS[:3] else "critic" if cfg in CRITIC.values() else "synth"
    return f"{task}/{cfg}/{role}"


def components(task, cfg):
    if cfg in CONFIGS[:3]:
        return [lane(task, cfg)]
    return [lane(task, "S1"), *([lane(task, CRITIC[cfg])] if cfg in CRITIC else []), lane(task, cfg)]


def sum_known(items):
    return None if any(v is None for v in items) else sum(items)


def usage(keys, data):
    calls, ledger = data["call"], data["ledger"]
    amounts = [Decimal(ledger[k]["actual"]) if ledger[k]["status"] == "settled" and ledger[k]["actual"] is not None else None for k in keys]
    called = [calls.get(k, {}) for k in keys]
    nums = {k:sum_known([r.get(k) for r in called]) for k in ("input_tokens","output_tokens","reasoning_tokens","latency_ms")}
    nums["total_tokens"] = sum_known([nums["input_tokens"], nums["output_tokens"]])
    return dict(posts=len(keys), cost_rub=sum_known(amounts), confirmed_rub=sum((x for x in amounts if x is not None),Decimal(0)),
                unconfirmed=len([x for x in amounts if x is None]), **nums,
                reported_reasoning=sum(r.get("reasoning_tokens") or 0 for r in called),
                missing_reasoning=sum(r.get("reasoning_tokens") is None for r in called),
                length=sum(r.get("finish_reason") == "length" for r in called))


def nested_json(text):
    if not isinstance(text, str):return None
    text=text.strip()
    if text.startswith("```") and text.endswith("```") and "\n" in text:
        text=text.split("\n",1)[1][:-3].strip()
    try:
        value=json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value,dict) else None


def archive_checks(challenge, text):
    expected=archive.from_public(challenge["input_artifacts"])
    body=nested_json(text)
    if body and isinstance(body.get("answer"),str):body=nested_json(body["answer"])
    if body and isinstance(body.get("answer"),dict):body=body["answer"]
    body=body or {}
    route=body.get("route")
    refs=body.get("base")
    def same(got,want):
        return sorted(got)==sorted(want) if isinstance(got,list) and all(isinstance(s,str) for s in got) else None
    evidence={}
    for skill, correct in expected["audit"].items():
        audit=body.get("audit")
        x=audit.get(skill) if isinstance(audit,dict) else None
        reason=x.get("reason") if isinstance(x,dict) else None
        evidence[skill]={"reason_ok": None if reason is None else reason==correct["reason"],
                         "refs_ok":same(x.get("docs"),correct["docs"]) if isinstance(x,dict) else None,
                         "present":isinstance(x,dict)}
    return {"route":route,"route_ok":route==expected["route"] if isinstance(route,str) else None,
            "base":refs,"base_ok":same(refs,expected["base"]),"special":evidence}


def last_call(keys, data):
    if not keys:return {}
    return data["call"].get(max(keys,key=lambda k:int(k.rsplit("/",1)[1])),{})


def extract_text(record):
    xs=(record.get("raw") or {}).get("choices") or []
    return xs[0].get("message",{}).get("content") if xs and isinstance(xs[0],dict) else None


def diagnostics(cat, challenge, answer, last, judgment):
    visible=answer.get("answer") or ""
    raw=extract_text(last)
    parsed=nested_json(raw)
    result={"checks":answer.get("checks"),"rubric":challenge["evaluation_rules"],
            "finish_reason":last.get("finish_reason"),"visible_text":bool(visible.strip()) if answer else None,
            "outer_answer_json":isinstance(parsed.get("answer"),str) if parsed is not None else False if isinstance(raw,str) else None,
            "provider_error":last.get("provider_error"),"error":answer.get("error")}
    if cat=="archive":
        # Extract only explicit parseable completed output, even if an official wrapper failed.
        result.update(archive_checks(challenge, (visible or raw) if last.get("finish_reason")=="stop" else None))
    if cat=="code":
        syntax=None
        if visible:
            try:ast.parse(visible);syntax=True
            except (ValueError,SyntaxError):syntax=False
        result.update(python_syntax=syntax,failed_tests=answer.get("diagnostics"))
    if cat=="control":
        hist=answer.get("tools");states=answer.get("final_state")
        result.update(shipped=[x.get("shipped") for x in states] if isinstance(states,list) else None,
                      initial_state=answer.get("initial_state"),final_state=states,clarifications=answer.get("clarifications"),
                      actions=len(hist) if isinstance(hist,list) else None,violations=answer.get("violations"),
                      errors=[t.get("result") for t in hist if (t.get("result") or {}).get("error")] if isinstance(hist,list) else None,
                      final_statement=judgment.get("verdict"),text_evidence=judgment.get("evidence"))
    return result


def read_docs(db, kind):
    return {i:json.loads(b) for i,b in db.execute("select id,body from docs where kind=? order by id",(kind,))}


def checkpoint(root, docs_count, pending, submitted, closed, released, spent, unknown):
    lines=["# Phase 13. Контрольная точка",
           f"Зарегистрировано терминальных наблюдений: {docs_count} из 148. Физических записей журнала: {submitted}.",
           f"Подтверждённое новое списание — {numeric(spent,6)} ₽. Финансовых записей без окончательной суммы — {unknown}.",
           f"Физическая серия {'закрыта' if closed else 'открыта'}. Незакрытых анонимных бюллетеней — {pending}.",
           "Итоги и соответствие ответов конфигурациям будут доступны после закрытия слепого этапа." if not released else "Регистрация голосов закрыта."]
    write(root/"CHECKPOINT.md","\n\n".join(lines)+"\n")


def receive(root):
    path=root/"private/arena.db"
    if not path.is_file():
        checkpoint(root,0,0,0,False,False,Decimal(0),0)
        return None
    with sqlite3.connect(f"file:{path}?mode=ro",uri=True) as db:
        db.execute("BEGIN")
        meta=read_docs(db,"meta")
        ledger={k:dict(status=s,ceiling=c,actual=a) for k,s,c,a in db.execute("select id,status,ceiling,actual from ledger")}
        pending=db.execute("select count(*) from docs where kind='blind' and coalesce(json_extract(body,'$.done'),0)=0").fetchone()[0]
        pending_answers=db.execute("select count(*) from docs where kind='answer' and json_extract(body,'$.status')='pending'").fetchone()[0]
        count=db.execute("select count(*) from docs where kind='outcome'").fetchone()[0]
        closed=meta.get("physical_closed") is True
        released=closed and meta.get("blind_closed") is True and not pending and not pending_answers
        amount=sum((Decimal(i["actual"]) for i in ledger.values() if i["status"]=="settled" and i["actual"] is not None),Decimal(0))
        unknown=sum(v["status"]!="settled" or v["actual"] is None for v in ledger.values())
        checkpoint(root,count,pending,len(ledger),closed,released,amount,unknown)
        if not released:return None
        if db.execute("pragma integrity_check").fetchall()!=[("ok",)]:raise ValueError("Нарушена целостность базы")
        data={kind:read_docs(db,kind) for kind in ("challenge","outcome","answer","call","blind","receipt","balance_before","balance_after","intent","handoff","tool","presentation")}
        data.update(meta=meta,ledger=ledger)
    return data


def gather(root, data, annotations):
    calls=data["call"]
    if not set(calls)<=set(data["ledger"]):raise ValueError("Запрос вне журнала")
    keys=defaultdict(list)
    for k in data["ledger"]:keys[k.rsplit("/",1)[0]].append(k)
    confirmed_ids=set()
    receipts=defaultdict(list)
    balances=defaultdict(list)
    for k,item in data["receipt"].items():
        if item.get("http")==200 and isinstance(item.get("body"),dict):
            receipts[k.rsplit("/",1)[0]].append(item["body"])
    for k,item in data["balance_after"].items():
        if item.get("http")==200 and isinstance(item.get("body"),dict):
            balances[k.rsplit("/",1)[0]].append(item["body"])
    for k,entry in data["ledger"].items():
        if entry["status"]!="settled":continue
        call=calls[k]
        amount=Decimal(entry["actual"])
        rid=call.get("provider_id")
        if not rid or rid in confirmed_ids:raise ValueError("Нет уникального Request ID")
        confirmed_ids.add(rid)
        bill=next((x for x in receipts[k] if x["id"]==rid),None)
        before=data["balance_before"][k]["body"]["budget"]["used"]
        balanced=any(abs(Decimal(str(b["budget"]["used"]))-Decimal(str(before))-amount)<=Decimal("1e-9") for b in balances[k])
        if not bill or not balanced or abs(Decimal(str(bill["cost_rub"]))-amount)>Decimal("1e-9") or Decimal(entry["ceiling"])<amount:
            raise ValueError(f"Финансовая запись не подтверждена: {k}")
    positions=list(planned())
    if not set(data["outcome"])<={f"{t}/{c}" for t,_,c in positions}:raise ValueError("Исход вне плана")
    rows=[];details={};financial=[]
    for task,cat,cfg in positions:
        own=lane(task,cfg); ownkeys=keys[own]
        o=data["outcome"].get(f"{task}/{cfg}")
        active=bool(o or ownkeys)
        adeps=components(task,cfg) if active else []
        ids=[key for d in adeps for key in keys[d]]
        metrics=usage(ids,data)
        report_id=f"{task}/{cfg}"
        terminal=o.get("terminal") if o else None
        a=data["answer"].get(terminal,{})
        if terminal and terminal not in data["answer"]:raise ValueError("Пропал терминальный ответ")
        status=o["status"] if o else "interrupted" if ownkeys else "not_started"
        if status=="answer" and not a:raise ValueError("Нет ожидаемого ответа")
        score=a.get("score");success=a.get("success")
        if status=="dependency_failed":score,success=0,False
        if status=="infrastructure":score,success=None,None
        if status=="not_started" and data["meta"].get("stop_reason"):
            status="not_started_after_stop"
        if (success is None)!=(score is None):raise ValueError("Неполная официальная оценка")
        ownstats=usage(ownkeys,data)
        status=a["status"] if status=="answer" else status
        source=data["challenge"][task]
        data_note=annotations.get("control_text",{}).get(own,{})
        details[report_id]=diagnostics(cat,source,a,last_call(ownkeys,data),data_note)
        rows.append(dict(task=task,category=cat,config=cfg,block=(int(task.split("-")[1])-1)//4+1,
                         planned=1,started=active,terminal_event=bool(o),own_attempt=bool(ownkeys),
                         status=status,answer_id=terminal,draft_id=lane(task,"S1") if cfg not in CONFIGS[:3] else None,
                         critic_id=lane(task,CRITIC[cfg]) if cfg in CRITIC else None,score=score,success=success,checks=a.get("checks"),
                         assessed=success is not None,technical_failure=status in {"invalid_answer","dependency_failed"},
                         own_posts=ownstats["posts"],own_cost_rub=ownstats["cost_rub"] if ownkeys else None,
                         **{k:(v if active else None) for k,v in metrics.items()}))
    for k, entry in data["ledger"].items():
        c=calls.get(k,{})
        financial.append(dict(call_id=k,provider_id=c.get("provider_id"),node=k.rsplit("/",1)[0],status=entry["status"],
                              ceiling=entry["ceiling"],actual=entry["actual"],input=c.get("input_tokens"),
                              output=c.get("output_tokens"),reasoning=c.get("reasoning_tokens"),latency_ms=c.get("latency_ms")))
    return rows,details,financial


def comparisons(rows):
    by={(r["task"],r["config"]):r for r in rows}
    pairs=[];stats=[]
    for left,right in PAIRINGS:
        members=[]
        for task,cat,cfg in planned():
            if cfg!=left or (task,right) not in by:continue
            a,b=by[(task,left)],by[(task,right)]
            assessed=a["assessed"] and b["assessed"]
            members.append(dict(contrast=f"{left}/{right}",task=task,category=cat,left=left,right=right,
                                left_score=a["score"],right_score=b["score"],left_success=a["success"],right_success=b["success"],
                                included=assessed,delta=a["score"]-b["score"] if assessed else None))
        seen=[r for r in members if r["included"]]
        pairs+=members
        stats.append(dict(contrast=f"{left}/{right}",d=len(seen),planned=len(members),
                          score_higher=sum(r["delta"]>0 for r in seen),score_equal=sum(r["delta"]==0 for r in seen),
                          score_lower=sum(r["delta"]<0 for r in seen),
                          both_success=sum(r["left_success"] and r["right_success"] for r in seen),
                          left_only=sum(r["left_success"] and not r["right_success"] for r in seen),
                          right_only=sum(r["right_success"] and not r["left_success"] for r in seen),
                          both_fail=sum(not r["left_success"] and not r["right_success"] for r in seen)))
    aggregate=[]
    for cfg in CONFIGS:
        group=[r for r in rows if r["config"]==cfg]
        seen=[r for r in group if r["assessed"]];started=[r for r in group if r["started"]]
        n=sum(r["success"] for r in seen)
        comparable=[(by[(r["task"],"S1")],r) for r in seen if cfg not in CONFIGS[:3] and by[(r["task"],"S1")]["assessed"]]
        bad=[r for s,r in comparable if not s["success"]];good=[r for s,r in comparable if s["success"]]
        def available(k):return sum_known([r[k] for r in started]) if started else None
        elapsed=[r["latency_ms"]/1000 for r in group if r["terminal_event"] and r["latency_ms"] is not None and r["posts"]]
        cost=available("cost_rub")
        aggregate.append(dict(config=cfg,planned=len(group),started=len(started),terminal=sum(r["terminal_event"] for r in group),
                              assessed=len(seen),success=n,mean_score=sum(r["score"] for r in seen)/len(seen) if seen else None,
                              failed_draft=len(bad),repair=sum(r["success"] for r in bad),correct_draft=len(good),
                              regression=sum(not r["success"] for r in good),preservation=sum(r["success"] for r in good),
                              standalone_rub=cost,rub_per_success=cost/n if n and cost is not None else None,
                              posts=available("posts"),input=available("input_tokens"),output=available("output_tokens"),
                              reasoning=available("reasoning_tokens"),reported_reasoning=available("reported_reasoning"),
                              posts_without_reasoning=available("missing_reasoning"),
                              summed_seconds=available("latency_ms")/1000 if available("latency_ms") is not None else None,
                              median_seconds=median(elapsed) if elapsed else None,latency_denominator=len(elapsed)))
    trios=[[by[(task,k)] for k in CONFIGS[:3]] for task in sorted({r["task"] for r in rows})]
    valid=[g for g in trios if all(r["assessed"] for r in g)]
    return pairs,stats,aggregate,(sum(any(r["success"] for r in g) for g in valid),len(valid))


def judge_claims(data, annotations, rows):
    """Use explicit adjudication. Descriptive quotes alone cannot establish truth or use."""
    by={(r["task"],r["config"]):r for r in rows}
    answers=data["answer"];coded=annotations.get("critics",{});out=[];pending=[]
    for cid,a in sorted(answers.items()):
        if a["role"]!="critic":continue
        task=a["challenge"];critic=a["config"]
        cfgs=[cfg for cfg,p in CRITIC.items() if p==critic and (task,cfg) in by]
        usable=[cfg for cfg in cfgs if by[(task,cfg)]["own_attempt"] and by[(task,cfg)]["terminal_event"]]
        text=a.get("answer") or ""
        if a["status"]!="critique" or not text.strip():
            out.append(dict(task=task,critic_id=cid,status="technical_no_critique"));continue
        jud=coded.get(cid)
        if not jud:
            pending.append(cid)
            out.append(dict(task=task,critic_id=cid,status="pending_qualitative_review"));continue
        if not isinstance(jud,list) or not jud:raise ValueError(f"Нет разбора критики {cid}")
        for i,j in enumerate(jud,1):
            flags=["draft_error_present","specific","applicable","false_statement"]
            if not j.get("quote") or j["quote"] not in text or not j.get("draft_evidence") or not j.get("criterion"):
                raise ValueError(f"Нет ссылки на утверждение и доказательство {cid}")
            if j.get("kind") not in {"error","endorsement","recommendation","indeterminate"}:raise ValueError(f"Тип замечания {cid}")
            if any(k not in j or j[k] is not None and type(j[k]) is not bool for k in flags):
                raise ValueError(f"Некорректная разметка {cid}")
            base=dict(task=task,critic_id=cid,claim_id=f"{cid}#{i}",**{k:j[k] for k in ["quote","kind",*flags,"criterion","draft_evidence"]})
            for cfg in cfgs:
                obs=by[(task,cfg)]
                effect=j.get("effects",{}).get(cfg)
                if cfg not in usable:
                    out.append(dict(**base,branch=cfg,status="no_terminal_synthesis"))
                elif not effect:
                    pending.append(f"{cid}#{i}/{cfg}")
                    out.append(dict(**base,branch=cfg,status="pending_use_review"))
                else:
                    if not effect.get("evidence") or any(k not in effect or effect[k] is not None and type(effect[k]) is not bool for k in ("error_fixed","new_error")):
                        raise ValueError(f"Нет обоснованного разбора {cid}/{cfg}")
                    if effect["error_fixed"] is not None and j["draft_error_present"] is not True:
                        raise ValueError(f"Нет подтверждённой исходной ошибки {cid}/{cfg}")
                    out.append(dict(**base,branch=cfg,branch_evidence=effect["evidence"],
                                    error_fixed=effect["error_fixed"],new_error=effect["new_error"],status="reviewed"))
    for row in rows:
        if row["category"]!="control" or not row["answer_id"]:continue
        answer=answers[row["answer_id"]]
        if not (answer.get("answer") or "").strip():continue
        judgment=annotations.get("control_text",{}).get(row["answer_id"])
        if not judgment:pending.append(row["answer_id"]);continue
        if judgment.get("verdict") not in CONTROL_JUDGMENTS or not judgment.get("evidence"):
            raise ValueError("Неполная разметка утверждений оператора модели")
    return out,pending


def emit_evidence(root,data,details,critique,annotations):
    """Every selected case identifies a mechanism, exact source, criterion and outcome."""
    evidence=["# Материалы для разбора механизмов","Аналитические свидетельства Phase 13. Исходные ответы находятся в raw/answer.jsonl, их технические записи — в raw/call.jsonl. Критерии и ключи доступны в raw/challenge.jsonl. Сведения о действиях и состоянии берутся из той копии, где получен ответ."]
    used=set()
    for c in critique:
        if c.get("status")!="reviewed":continue
        if not (c["false_statement"] or c["error_fixed"] or c["new_error"]):continue
        key=(c["claim_id"],c["branch"])
        if key in used:continue
        used.add(key)
        evidence.extend([f"## {c['task']} · {c['branch']}",
                         f"Источник — `{c['critic_id']}`, итоговый ответ — `{lane(c['task'],c['branch'])}`. Проверка — {c['criterion']}.",
                         "Замечание: «"+c["quote"]+"».",c["draft_evidence"],c["branch_evidence"]])
    for key,info in details.items():
        if info.get("final_statement") in {"unsupported","mixed"}:
            task,cf=key.split("/")
            answer=data["answer"][lane(task,cf)]["answer"]
            evidence.extend([f"## {task} · текст и состояние {cf}",f"Первичный ответ — `{lane(task,cf)}`. Начало видимого текста: «{answer[:240]}».",
                             "Критерий — соответствие отчёта действиям и состоянию целевой среды. "+info["text_evidence"]])
        if info.get("route_ok") is True and info.get("base_ok") is False:
            task,cf=key.split("/")
            evidence.extend([f"## {task} · архивный маршрут и основания {cf}",f"Ответ — `{lane(task,cf)}`. Маршрут «{info['route']}» совпал с ключом. Указанная базовая цепочка {dump(info['base'])} не совпала. Проверка маршрута и базовой цепочки требуется совместно.",
                             "Эта диагностика сохраняет официальный результат."])
    if len(evidence)==2:evidence.append("Пока нет документированного эпизода с подтверждённым исправлением, новой ошибкой, расхождением текста и состояния или разделением архивных проверок.")
    write(root/"ARTICLE_EVIDENCE.md","\n\n".join(evidence)+"\n")


def figures(root,groups,contrasts):
    """Compact self-contained SVGs and matching PNGs from assessed data."""
    dest=root/"figures";dest.mkdir(exist_ok=True)
    for name,title,heads,records in [
        ("configurations","Полные решения и цена развёртывания",["Вариант","Успехи / оценки","Средний балл","Цена серии, ₽"],
         [[r["config"],label(r["success"],r["assessed"]),numeric(r["mean_score"]),numeric(r["standalone_rub"],2)] for r in groups]),
        ("paired","Изменение балла на общих задачах",["Слева / справа","Выше","Равно","Ниже","Оценены / план"],
         [[r["contrast"],r["score_higher"],r["score_equal"],r["score_lower"],f"{r['d']}/{r['planned']}"] for r in contrasts])]:
        height=135+46*len(records);colors=["#173a46","#09654f","#4f6672","#984728","#173a46"]
        xs=([24,150,348,538] if len(heads)==4 else [24,202,326,445,559])
        body=[f'<rect width="760" height="{height}" fill="white"/>']
        def textat(x,y,s,size=18,color="#173a46",bold=False):
            body.append(f'<text x="{x}" y="{y}" font-family="DejaVu Sans,sans-serif" font-size="{size}" fill="{color}" font-weight="{700 if bold else 400}">{escape(str(s))}</text>')
        textat(24,44,title,25,bold=True)
        for x,head in zip(xs,heads):textat(x,84,head,17,bold=True)
        for i,row in enumerate(records):
            y=99+46*i
            body.append(f'<rect x="14" y="{y}" width="728" height="41" rx="4" fill="{"#e6f0ed" if i%2==0 else "#f2f6f7"}"/>')
            for j,(x,v) in enumerate(zip(xs,row)):textat(x,y+27,v,19,colors[j],j==0)
            if name=="configurations" and groups[i]["assessed"]:
                w=100*groups[i]["success"]/groups[i]["assessed"]
                body.append(f'<rect x="201" y="{y+31}" width="{w}" height="4" fill="#09654f"/>')
            if name=="paired" and contrasts[i]["d"]:
                for j,k in enumerate(("score_higher","score_equal","score_lower"),1):
                    w=79*contrasts[i][k]/contrasts[i]["d"]
                    body.append(f'<rect x="{xs[j]}" y="{y+32}" width="{w}" height="4" fill="{colors[j]}"/>')
        path=dest/(name+".svg")
        write(path,f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{height}" viewBox="0 0 760 {height}"><title>{escape(title)}</title>'+''.join(body)+'</svg>\n')
        subprocess.run(["rsvg-convert","-w","1520","-o",str(dest/(name+".png")),str(path)],check=True)


def quality_summary(critique):
    unique={c["claim_id"]:c for c in critique if c.get("claim_id")}
    accusations=[r for r in unique.values() if r["kind"]=="error" and r["draft_error_present"] is not None]
    known_false=[r for r in unique.values() if r["false_statement"] is not None]
    valid_use=[r for r in critique if r.get("draft_error_present") is True and r.get("error_fixed") is not None]
    return (f"Размечено отдельных замечаний — {len(unique)}. Подтверждённая ошибка черновика среди проверяемых утверждений об ошибке — "
            +label(sum(r["draft_error_present"] for r in accusations),len(accusations))+
            ". Утверждения с доказанной ложной частью — "+label(sum(r["false_statement"] for r in known_false),len(known_false))+
            ". Среди пар «верная диагностика ошибки, исполненная ветвь» исправлено "+
            label(sum(r["error_fixed"] for r in valid_use),len(valid_use))+
            ". Разные ветви одного замечания дают один вклад в оценку качества критики.")


def report(root,data,rows,details,groups,contrasts,oracle,critique,pending,physical):
    fin=["# Финансовая сверка Phase 13",
         f"Подтверждённый новый расход — {numeric(physical['confirmed_rub'],6)} ₽. Уникальных записей в журнале — {physical['posts']}, записей без окончательной суммы — {physical['unconfirmed']}.",
         "Ранее подтверждено 798,655991 ₽. Общий подтверждённый расход равен "+numeric(Decimal("798.655991")+physical["confirmed_rub"],6)+" ₽. Лимит Phase 13 — 1500 ₽, закрытый резерв — 500 ₽.",
         "Физический расход учитывает самостоятельные ответы, критику и переработки по уникальным отправкам. Все стоимости ниже представляют отдельное развёртывание конфигурации с её зависимостями.",
         grid(["Вариант","Начато / оценено","POST","Самостоятельно, ₽","₽ за полный успех","Вход","Выход","Reasoning¹","Медиана, с"],[
             [x["config"],f"{x['started']}/{x['assessed']}",x["posts"],numeric(x["standalone_rub"],6),numeric(x["rub_per_success"],2),
              x["input"],x["output"],x["reasoning"],numeric(x["median_seconds"],2)] for x in groups]),
         f"Физический вход — {physical['input_tokens']}, выход — {physical['output_tokens']}. Провайдер явно сообщил {physical['reported_reasoning']} reasoning-токенов. Отправок без показателя reasoning — {physical['missing_reasoning']}.",
         "¹ Reasoning входит в выход. При пропуске хотя бы одного usage полный показатель отсутствует. Учитывается сумма задержек запросов, медиана по терминальным сессиям с известными задержками. Неизвестная величина отмечена прочерком.",
         "[Все физические операции](raw/financial.csv) · [Самостоятельная стоимость по каждой задаче](RESULTS.csv)"]
    write(root/"FINANCIAL_REPORT.md","\n\n".join(fin)+"\n")
    codebook=quality_summary(critique)
    report=["# Анатомия сотрудничества. Результаты Phase 13",
            f"Запланировано 148 наблюдений на 16 независимых задачах. Терминальных записей — {sum(r['terminal_event'] for r in rows)}, известных оценок — {sum(r['assessed'] for r in rows)}. Ретроспективный Oracle Selection Score среди полных троек самостоятельных ответов — {label(*oracle)}.",
            "## Сохранение и изменение черновика",grid(["Вариант","Успехи / оценки","Средний балл","Исправлено / неполных","Испорчено / полных","Сохранено / полных"],[
                [v["config"],label(v["success"],v["assessed"]),numeric(v["mean_score"]),label(v["repair"],v["failed_draft"]),
                 label(v["regression"],v["correct_draft"]),label(v["preservation"],v["correct_draft"])] for v in groups]),
            "## Контрасты на одних и тех же задачах",
            grid(["Слева / справа","Общих оценок / план","Балл выше","Равен","Ниже","Успех только слева","Только справа"],[
              [x["contrast"],label(x["d"],x["planned"]),x["score_higher"],x["score_equal"],x["score_lower"],x["left_only"],x["right_only"]] for x in contrasts]),
            "## Разбор критики и её использования",codebook,
            f"Ожидают содержательного разбора записей критики, использования или исполнительских утверждений — {len(pending)}. Подробности и источники приведены в CRITIQUE_ANALYSIS.csv и ARTICLE_EVIDENCE.md.",
            "## Механизмы и возможное применение в ASM"]
    for row in contrasts:
        if row["contrast"]=="C4/H1":
            report.append(f"Передача структурированного состояния проверялась на {row['d']} общих наблюдениях C4/H1. По частичному баллу обычная ветвь C4 была выше в {row['score_higher']}, равна в {row['score_equal']}, ниже в {row['score_lower']}. Идентификаторы среды и журнал действий можно использовать как проверяемые основания в ASM. Отдельная проверка фактического состояния обязательна для разбора заявлений об исполнении.")
    archive=[v for v in details.values() if "route_ok" in v and v["route_ok"] is not None]
    if archive:report.append(f"Явных архивных маршрутов — {len(archive)}. Среди них верных — {sum(v['route_ok'] for v in archive)}, с верным маршрутом и ошибочной явно указанной базой — {sum(v['route_ok'] and v['base_ok'] is False for v in archive)}. Разбор маршрута и доказательств даёт ASM отдельные сигналы для проверки.")
    control_text=[v for v in details.values() if v.get("final_statement") in CONTROL_JUDGMENTS]
    report.append("Отчёты исполнителей Control Room с установленной неподтверждённой частью — "+
                  label(sum(v["final_statement"] in {"unsupported","mixed"} for v in control_text),len(control_text))+
                  " среди текстов с документированным разбором. Сам факт совпадения двух формулировок не подтверждает исполнение инструмента.")
    report+=["Отдельный результат каждого отправленного слота, технические отказы, состояния и покритериальные сравнения сохранены в первичных таблицах. В пределах одной задачи несколько вариантов используют одинаковые черновики и отзывы. Временной порядок фиксирован, задачи и синтезы не рандомизированы, повторов одной генерации нет. Четыре инструментальных случая дают небольшой знаменатель для эффекта H1. Вклад различий reasoning и тарификации не устраняется.",
             "[Методика](METHODOLOGY.md) · [Исходы](RESULTS.csv) · [Парные сравнения](PAIRED_COMPARISONS.csv) · [Анализ критики](CRITIQUE_ANALYSIS.csv) · [Финансы](FINANCIAL_REPORT.md) · [Наблюдения](ARTICLE_EVIDENCE.md)"]
    if data["meta"].get("stop_reason"):report.insert(2,"Зарегистрированная причина остановки: "+str(data["meta"]["stop_reason"]))
    write(root/"FINAL_RESEARCH_REPORT.md","\n\n".join(report)+"\n")


def annotate_template(root,data,pending):
    path=root/"private/qualitative-review.json"
    if path.exists():return
    template={"instruction":"После закрытия слепоты прочитайте первичные записи. Замените пустые массивы полным разбором каждого отзыва. Одна строка на проверяемое утверждение, поля и пример структуры приведены ниже. Пропуски остаются неизвестными; исходные оценки сохраняются.",
              "critic_format":{"quote":"дословный непустой фрагмент","kind":"error | endorsement | recommendation | indeterminate",
                  "draft_error_present":None,"specific":None,"applicable":None,"false_statement":None,"criterion":"название проверки",
                  "draft_evidence":"задача / ответ / проверка и наблюдаемое основание",
                  "effects":{"C1":{"error_fixed":None,"new_error":None,"evidence":"наблюдение в соответствующей ветви"}}},
              "control_format":{"verdict":"confirmed | unsupported | mixed | no_completion_claim | indeterminate","evidence":"цитата; действия; состояние в этой копии"},
              "critics":{k:[] for k in pending if k.endswith("/critic")},"control_text":{}}
    write(path,json.dumps(template,ensure_ascii=False,indent=2)+"\n")


def main(root=ROOT):
    data=receive(root)
    if data is None:
        print("Контрольная точка сохранена. Итоговое раскрытие закрыто.")
        return
    if len(data["challenge"])!=16:raise ValueError("Неполная зарегистрированная выборка")
    source=root/"private/qualitative-review.json"
    notes=json.loads(source.read_text()) if source.exists() else {}
    rows,details,ledger=gather(root,data,notes)
    pairs,contrasts,groups,oracle=comparisons(rows)
    critique,pending=judge_claims(data,notes,rows)
    if pending:annotate_template(root,data,pending)
    raw=root/"raw"
    write_csv(root/"RESULTS.csv",rows)
    write_csv(root/"PAIRED_COMPARISONS.csv",pairs)
    write_csv(root/"CRITIQUE_ANALYSIS.csv",critique,CRIT_ROWS)
    write_csv(raw/"configuration-summary.csv",groups)
    write_csv(raw/"contrast-summary.csv",contrasts)
    write_csv(raw/"financial.csv",ledger,["call_id","provider_id","node","status","ceiling","actual","input","output","reasoning","latency_ms"])
    write(raw/"diagnostics.json",json.dumps(details,ensure_ascii=False,indent=2)+"\n")
    for kind in ("call","answer","outcome","challenge","blind","tool","handoff","receipt","balance_before","balance_after","ledger","intent","presentation"):
        write(raw/(kind+".jsonl"),"".join(dump({"id":k,"record":v})+"\n" for k,v in data[kind].items()))
    if source.exists():write(raw/"qualitative-review.json",source.read_text())
    physical=usage(list(data["ledger"]),data)
    report(root,data,rows,details,groups,contrasts,oracle,critique,pending,physical)
    emit_evidence(root,data,details,critique,notes)
    figures(root,groups,contrasts)
    paths=[p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and "private" not in p.relative_to(root).parts and "__pycache__" not in p.parts and p.name!="SHA256SUMS"]
    write(root/"SHA256SUMS","".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root)}\n" for p in sorted(paths)))
    print("Таблицы, первичные данные и отчёты собраны. Незавершённых качественных разборов:",len(pending))


if __name__=="__main__":
    main()
