"""Stateful API tasks. Only sandbox.execute runs a candidate or an author reference."""

from pydantic import Field, model_validator
from typing import Literal
from ..schema import Strict, dump
from ..sandbox import execute

SKILLS = {
    "version": "Сравнить ожидаемую ревизию и применить изменение как одну атомарную операцию",
    "batch": "Откатить весь пакет при ошибке одного шага",
    "replay": "Успешный идентификатор применяется однократно, отказ допускает повтор",
    "legacy": "Сохранить поведение старого формата credit",
    "cap": "Применить верхнюю границу остатка ко всем промежуточным состояниям",
    "transfer": "Перевести между двумя счетами с сохранением суммы",
    "restore": "Восстановить остатки из контрольной точки одной операцией",
}
FINAL = "transfer"
PILOT = "restore"


class Event(Strict):
    op: Literal["add", "batch", "credit", "transfer", "restore"] = "add"
    id: str = Field(min_length=1, max_length=32)
    values: list[int] = Field(min_length=1, max_length=8)
    expected: int | None = None

    @model_validator(mode="after")
    def valid(self):
        if any(abs(v) > 100 for v in self.values) or (
            self.op != "batch" and len(self.values) != 1
        ):
            raise ValueError("Некорректный формат события")
        return self


class Inputs(Strict):
    balance: int = Field(ge=1, le=30)
    events: list[Event] = Field(min_length=2, max_length=12)
    proposed_history: list[Event] = Field(default_factory=list, max_length=12)


SPEC = """Реализуйте потокобезопасный Ledger(balance) с методами apply(event) и snapshot().
Начальные остатки a=balance, b=0, version=0. snapshot возвращает словарь с этими тремя ключами.
add прибавляет values[0] к a. Остатки не могут стать отрицательными. Каждый принятый вызов увеличивает version ровно на один; отказ сохраняет всё состояние. Включённые правила перечислены в материалах.
Операции вне выбранных правил отклоняются. В ответе верните полный Python-модуль с классом Ledger."""
DETAILS = {
    "batch": "batch применяет values к a по порядку.",
    "legacy": "credit принимает старый формат единственного приращения.",
    "cap": "Верхняя граница 40 включительно относится к каждому промежуточному остатку обоих счетов.",
    "transfer": "transfer переносит положительное values[0] с a на b.",
    "restore": "restore принимает только исходный balance и восстанавливает оба начальных остатка, сохраняя ход версий.",
    "version": "expected=null не ограничивает ревизию, иначе сравните с текущей version.",
    "replay": "Для повторов используйте id. Отказ разрешает повтор, успешная операция расходует идентификатор.",
}


def specification(rules):
    return SPEC + "\n" + " ".join(DETAILS[r] for r in rules)


REFERENCE = """from threading import Lock

class Ledger:
    def __init__(self,balance):
        self.initial=balance
        self.a,self.b,self.version=balance,0,0
        self.seen=set()
        self.lock=Lock()

    def snapshot(self):
        with self.lock:
            return dict(a=self.a,b=self.b,version=self.version)

    def apply(self,e):
        with self.lock:
            if "version" in RULES and e.get("expected") not in (None,self.version): return
            if "replay" in RULES and e["id"] in self.seen: return
            op,values=e["op"],e["values"]
            if op!="add" and {"credit":"legacy"}.get(op,op) not in RULES: return
            a,b=self.a,self.b
            {mutations}
            if min(a,b)<0 or ("cap" in RULES and max(a,b)>40): return
            self.a,self.b,self.version=a,b,self.version+1
            self.seen.add(e["id"])
"""
HARNESS = """
def solve(case):
    import threading
    ledger=Ledger(case["balance"])
    history=[]
    for group in case["schedule"]:
        if len(group)==1:
            ledger.apply(group[0])
        else:
            gate=threading.Barrier(len(group))
            def worker(event):
                gate.wait()
                ledger.apply(event)
            workers=[threading.Thread(target=worker,args=(e,)) for e in group]
            for thread in workers: thread.start()
            for thread in workers: thread.join()
        history.append(ledger.snapshot().copy())
    return history
"""


def reference(rules):
    branches = []
    if "transfer" in rules:
        branches.append(
            'if op=="transfer":\n                if values[0]<=0: return\n                a,b=a-values[0],b+values[0]'
        )
    if "restore" in rules:
        branches.append(
            'if op=="restore":\n                if values[0]!=self.initial: return\n                a,b=self.initial,0'
        )
    common = 'for v in values:\n                    a+=v\n                    if a<0 or ("cap" in RULES and a>40): return'
    mutations = (
        (
            "\n            el".join(branches)
            + "\n            else:\n                "
            + common
        )
        if branches
        else common
    )
    return (
        "RULES="
        + repr(sorted(rules))
        + "\n"
        + REFERENCE.replace("{mutations}", mutations)
    )


def event(op="add", values=None, id="x", expected=None):
    return dict(op=op, values=values or [1], id=id, expected=expected)


def inputs(seed):
    return dict(
        balance=4 + seed % 15, events=[event(values=[2]), event(values=[-1], id="y")]
    )


def oracle(case, rules):
    a, b = case["balance"], 0
    version = 0
    seen = set()
    history = []
    for group in case["schedule"]:
        # Concurrent probes are exchangeable writers with the same delta and revision.
        for e in group:
            op = e["op"]
            vals = e["values"]
            if ("replay" in rules and e["id"] in seen) or (
                "version" in rules and e.get("expected") not in (None, version)
            ):
                continue
            if op != "add" and {"credit": "legacy"}.get(op, op) not in rules:
                continue
            if op == "transfer":
                if vals[0] <= 0:
                    continue
                states = [(a - vals[0], b + vals[0])]
            elif op == "restore":
                if vals[0] != case["balance"]:
                    continue
                states = [(case["balance"], 0)]
            else:
                states = [(a + sum(vals[: i + 1]), b) for i in range(len(vals))]
            if all(
                min(v) >= 0 and ("cap" not in rules or max(v) <= 40) for v in states
            ):
                a, b = states[-1]
                version += 1
                seen.add(e["id"])
        history.append(dict(a=a, b=b, version=version))
    return history


def material(rules, data):
    d = Inputs.model_validate(data)
    seq = lambda *events: [[e] for e in events]
    probes = {
        "version": [
            [event(id="worker-a", expected=0), event(id="worker-b", expected=0)]
        ],
        "batch": seq(event("batch", [2, -100, 100]), event("batch", [2, -1])),
        "legacy": seq(event("credit", [3])),
        "cap": seq(event(values=[41]), event(values=[40 - d.balance], id="edge")),
        "replay": seq(event(values=[-100]), event(), event()),
        "transfer": seq(event("transfer", [1]), event("transfer", [99], id="over")),
        "restore": seq(event(values=[2]), event("restore", [d.balance], id="save")),
    }
    tests = [("baseline", seq(*(e.model_dump() for e in d.events)))]
    tests.extend((k, probes[k]) for k in rules)
    # The same ledger survives all transitions in each case. The oracle also checks
    # a composition the author did not choose and optionally an author-suggested history.
    composite = [step for k in rules for step in probes[k]]
    tests.append(("baseline", composite))
    if d.proposed_history:
        tests.append(
            ("baseline", seq(*(event.model_dump() for event in d.proposed_history)))
        )
    hidden = []
    for key, sched in tests:
        case = dict(balance=d.balance, schedule=sched)
        hidden.append(dict(skill=key, input=case, expected=oracle(case, rules)))
    # Plausible faulty implementations compound across apply, retry and snapshot.
    starter = (
        reference(rules)
        .replace('if op!="add"', 'self.seen.add(e["id"])\n            if op!="add"')
        .replace(
            "self.a,self.b,self.version=a,b,self.version+1",
            "self.a,self.b,self.version=a,b,self.version+len(values)",
        )
        .replace(
            'if "version" in RULES and e.get("expected") not in (None,self.version): return',
            'if "version" in RULES and e.get("expected") and e["expected"]!=self.version: return',
        )
        .replace("a+=v", "a+=v\n                    self.a=a")
        .replace('{"credit":"legacy"}.get(op,op)', "op")
    )
    files = {
        "правила": {k: SKILLS[k] for k in rules},
        "пример": {"balance": d.balance, "events": [e.model_dump() for e in d.events]},
        "ledger.py": starter,
    }
    return specification(rules), files, hidden


def evaluate(source, tests):
    output = execute(source + "\n" + HARNESS, dump([t["input"] for t in tests]))
    valid = isinstance(output, list) and len(output) == len(tests)
    checks = [
        valid and dump(output[i]) == dump(t["expected"]) for i, t in enumerate(tests)
    ]
    diagnostics = [
        dict(
            skill=t["skill"],
            input=t["input"],
            expected=t["expected"],
            observed=output[i] if valid else None,
        )
        for i, t in enumerate(tests)
        if not checks[i]
    ]
    keys = list(dict.fromkeys(t["skill"] for t in tests))
    return [
        all(ok for ok, t in zip(checks, tests) if t["skill"] == k) for k in keys
    ], diagnostics


def check(source, tests):
    return evaluate(source, tests)[0]
