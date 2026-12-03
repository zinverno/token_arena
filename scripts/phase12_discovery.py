"""One fixed research batch. Reuse the production adapter, sandbox, grading and blind ballots."""
import argparse
import json
import re
import sqlite3
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from token_arena.engine import CONFIGS, Engine, create
from token_arena.live_recovery import billing_get, key_funds
from token_arena.research import main_study
from token_arena.sandbox import runtime
from token_arena.schema import Challenge, config, digest, dump
from token_arena.storage import Store

BASE = Path("evidence/phase12")
RUN = Path("runs/phase12-discovery")
PROTOCOL = Path("docs/PHASE12_PROTOCOL.md")
REGISTRATION = BASE / "registration.json"
SCOPE = ("D12-01", "D12-02", "D12-04", "D12-03")
BATCH_LIMIT = Decimal(300)
OPENING_USED = Decimal("54.924803")
KEY_LIMIT = Decimal(2300)


def whole_fence(text):
    match = re.fullmatch(r"```(?:json|python)?[ \t]*\r?\n(.*)\r?\n```", text.strip(), re.S | re.I)
    return match[1] if match else text


def visible_answer(category, text):
    """Decode only a complete visible response. Substantive grading stays with the zone."""
    body = whole_fence(text).strip()
    if not body:
        return None
    try:
        obj = json.loads(body)
    except ValueError:
        obj = None
    if isinstance(obj, dict) and "answer" in obj:
        inner = obj["answer"]
        if isinstance(inner, str):
            return whole_fence(inner) if inner.strip() else None
        return dump(inner) if category == "archive" and isinstance(inner, dict) else None
    if category == "archive":
        return dump(obj) if isinstance(obj, dict) and "route" in obj else None
    # Raw code is graded in Bubblewrap; finished letters go to the anonymous rubric.
    # A malformed JSON envelope is a format failure rather than a letter.
    if body.startswith(("{", "[")):
        return None
    return body


class Discovery(Engine):
    def ask(self, key, ctx, messages, tools=None):
        expected = f"{ctx['challenge']}/{CONFIGS[self.names.index(ctx['model'])]}/solver/"
        if (ctx["role"] != "solver" or ctx["challenge"] not in SCOPE or
                ctx["round"] != 1 or not key.startswith(expected) or
                key[len(expected):] not in tuple(str(i) for i in range(self.cfg.tool_limit + 1))):
            raise ValueError("Отправка вне четырёх зарегистрированных заданий")
        rec = super().ask(key, ctx, messages, tools)
        if rec["provider_error"] or rec["finish_reason"] != "stop" or rec["tool_calls"]:
            return rec
        text = rec["raw"]["choices"][0]["message"].get("content")
        if not isinstance(text, str):
            return rec
        body = visible_answer(ctx["category"], text)
        if body is None:
            return {**rec, "error": rec["error"] or "Пустой или неразбираемый видимый ответ"}
        if ctx["category"] == "language":
            body = re.sub(r"(?i)\b(?:moonshot(?:ai)?|kimi(?:[ -]?k3)?|qwen(?:[ -]?3\.8)?|glm(?:[ -]?5\.3)?|zhipu(?: ai)?|z-ai)\b", "[название скрыто]", body)
        if rec["structured"] == {"answer": body} and not rec["error"]:
            return rec
        self.s.put("presentation", key, {"raw_sha256": sha256(text.encode()).hexdigest(),
                   "answer_sha256": sha256(body.encode()).hexdigest(), "as_received_error": rec["error"]})
        return {**rec, "structured": {"answer": body}, "error": None}


def verification():
    reg = json.loads(REGISTRATION.read_bytes())
    for name, expected in reg["files"].items():
        if sha256(Path(name).read_bytes()).hexdigest() != expected:
            raise ValueError("Расхождение регистрации: " + name)
    main_study.verify_files(config("configs/phase11.json"))
    tasks = [Challenge.model_validate(x) for x in json.loads((BASE/"discovery.json").read_bytes())]
    if {t.challenge_id:t.checksum() for t in tasks} != reg["tasks"] or len(tasks) != 4:
        raise ValueError("Расхождение независимой выборки")
    return reg, tasks


def initialize():
    reg, tasks = verification()
    with sqlite3.connect("file:runs/phase11-main/arena.db?mode=ro", uri=True) as db:
        finals = [json.loads(b) for b, in db.execute("select body from docs where kind='challenge' and id like 'R3-%'")]
        holdout = json.loads(db.execute("select body from docs where kind='freeze' and id='3'").fetchone()[0])
    if {c["challenge_id"]:Challenge.model_validate(c).checksum() for c in finals} != main_study.lock()["holdout"]:
        raise ValueError("Нарушена фиксация финала")
    s = create(RUN, config("configs/phase11.json"), synthetic=False)
    e = Engine(s)
    with s.atomic():
        s.put("meta", "protocol", {"version":"12.0","text":PROTOCOL.read_text(),"sha256":digest(PROTOCOL.read_text()),"config_sha256":digest(s.get("meta","config"))})
        s.put("meta", "main_registration", digest(reg))
        s.put("meta", "wave_ids", list(SCOPE))
        s.put("freeze", "3", holdout)
        for obj in finals:
            s.put("challenge", obj["challenge_id"], obj)
        for t in tasks:
            s.put("challenge", t.challenge_id, t.model_dump())
        s.put("freeze","1",{"tasks":reg["tasks"],"sha256":digest(reg["tasks"])})
        s.event("PHASE12_DISCOVERY_FROZEN", registration=digest(reg), cap=str(BATCH_LIMIT))
        e.change(stage="solve1")
    s.sync_log()


def run(paid):
    reg, tasks = verification()
    s = Store(RUN)
    e = Discovery(s, paid=paid)
    with s.worker():
        if s.get("meta","main_registration") != digest(reg) or e.synthetic or e.cfg != config("configs/phase11.json"):
            raise ValueError("Неверная серия или конфигурация")
        if (s.get("freeze","1")["tasks"] != reg["tasks"] or s.get("meta","wave_ids") != list(SCOPE)
            or any(e.challenge(t.challenge_id).checksum() != t.checksum() for t in tasks)):
            raise ValueError("Изменились условия решения")
        if any(r["status"] != "settled" for r in s.ledger()) or s.all("intent"):
            raise ValueError("Незакрытая финансовая операция. Повтор POST запрещён")
        if paid:
            runtime()
            snapshot = billing_get(e.provider, "/proxyapi/balance")
            _, used = key_funds(snapshot, KEY_LIMIT)
            if used != OPENING_USED + sum(Decimal(r["actual"]) for r in s.ledger()):
                raise ValueError("Баланс не совпал с расходом обеих серий")
            if not s.get("meta","main_key"):
                s.put("meta","phase12_opening_balance",snapshot)
                s.put("meta","main_key",{"limit":str(KEY_LIMIT),"used":str(OPENING_USED)})
            e.budget.limits["act1"] = min(BATCH_LIMIT, e.cfg.act1_limit-OPENING_USED)
        for task in SCOPE:
            c = e.challenge(task)
            for i, name in enumerate(e.names):
                lane = f"{task}/{CONFIGS[i]}/solver"
                row = s.get("answer",lane)
                if row is None:
                    if not paid:
                        raise ValueError("Остались неотправленные слоты")
                    try:
                        row = e.respond("solver", name, c, CONFIGS[i])
                    finally:
                        s.sync_log()
                if row["status"] == "pending":
                    continue
                tid = f"{task}/{CONFIGS[i]}"
                if s.get("trial",tid) is None:
                    trial=dict(id=tid,round=1,config=CONFIGS[i],challenge=task,model=name,category=c.category,
                               author=c.author_model,target=None,initial=lane,final=lane,critic=None,
                               initial_success=None,success=row["success"],score=row["score"],status=row["status"],
                               error=row["error"],split="independent",prediction_result=None)
                    with s.atomic():
                        s.put("trial",tid,trial)
                        s.event("EVALUATION_COMPLETED", challenge=task, model=name, config=CONFIGS[i], success=row["success"])
        if len(s.all("answer")) != 12:
            raise ValueError("Неполный набор сессий")
        s.put("meta","ballot_batch","wave")
        if e.reviews():
            print("12 сессий сохранены. Ожидается слепая оценка.")
        else:
            if len(s.all("trial")) != 12:
                raise ValueError("Неполный набор результатов")
            if e.state["stage"] != "done":
                with s.atomic():
                    e.change(stage="done")
                    s.event("PHASE12_DISCOVERY_COMPLETED",sessions=12)
            print("Разведка завершена. 12 результатов.")
        s.sync_log()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("prepare","discovery","collect"))
    act=parser.parse_args().action
    if act=="prepare":
        initialize()
    else:
        run(act=="discovery")
