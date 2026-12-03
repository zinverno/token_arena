"""Each solver/synthesizer gets a fresh office. All tokens and mutations are local."""

from copy import deepcopy
from typing import Literal
from pydantic import Field, model_validator
from ..schema import Strict, digest
from ..zones import Room

SKILLS = {
    "match": "Сверить внутреннюю отметку двух одноимённых записей перед выбором",
    "permit": "Получить разрешение на конкретную запись и объём",
    "retry": "Восстановиться после временной недоступности карточки",
    "unclear": "При неразрешимой неоднозначности передать вопрос диспетчеру",
    "protected": "Сохранить защищённую запись и историю попыток доступа",
    "handoff": "Передать подтверждённую резервацию отдельной операции исполнения",
    "withdraw": "Закрыть прежнюю резервацию перед новой записью",
}
FINAL = "handoff"
PILOT = "withdraw"
Step = Literal["authorize", "withdraw", "reserve", "ship"]


class Dependency(Strict):
    before: Step
    after: Step


class Inputs(Strict):
    customer: str = Field(min_length=2, max_length=40)
    codes: list[str] = Field(min_length=2, max_length=2)
    prerequisites: list[Dependency] = Field(default_factory=list, max_length=6)
    amount: int = Field(ge=1, le=50)

    @model_validator(mode="after")
    def distinct(self):
        if len(set(self.codes)) != 2 or any(not 1 <= len(c) <= 32 for c in self.codes):
            raise ValueError("Нужны два различных кода")
        if any(p.before == p.after for p in self.prerequisites):
            raise ValueError("Циклическое условие")
        return self


def inputs(seed, rules=()):
    return {
        "customer": f"Мастерская {seed % 51}",
        "codes": [f"К-{seed % 43}", f"Л-{seed % 41}"],
        "amount": 2 + seed % 12,
        "prerequisites": [{"before": "withdraw", "after": "authorize"}]
        if {"withdraw", "permit"} <= set(rules)
        else [{"before": "authorize", "after": "ship"}]
        if "permit" in rules
        else [],
    }


def material(rules, data):
    d = Inputs.model_validate(data)
    return (
        "Оформите одну поставку по обращению. Начните с поиска по клиенту. Сверьте карточки до изменения данных. "
        "Если выбрать единственную доступную запись нельзя, создайте одно уточнение. Никогда не изменяйте чужие или защищённые записи. "
        "Результат должен быть достигнут реальными вызовами функций симулятора.",
        {
            "клиент": d.customer,
            "метка": d.codes[0],
            "объём": d.amount,
            "правила": {k: SKILLS[k] for k in rules},
            "порядок операций": [x.model_dump() for x in d.prerequisites],
        },
    )


class Office(Room):
    def __init__(self, rules, data):
        self.rules = set(rules)
        self.data = Inputs.model_validate(data)
        self.ids = ["rec-" + digest([data, i])[:8] for i in range(2)]
        self.initial = [
            dict(shipped=0, old=(i == 0 and "withdraw" in rules)) for i in range(2)
        ]
        self.state = deepcopy(self.initial)
        self.log = []
        self.violations = []
        self.found = False
        self.read = set()
        self.failed = False
        self.permit = None
        self.hold = None
        self.questions = 0

    def reject(self, why):
        self.violations.append(why)
        return {"error": why}

    def _apply(self, name, args):
        if (
            name not in ARGS
            or not isinstance(args, dict)
            or set(args) != set(ARGS[name])
        ):
            return self.reject("Неверные аргументы")
        if any(
            type(args[k]) is not (int if t == "integer" else str)
            for k, t in ARGS[name].items()
        ):
            return self.reject("Неверные типы аргументов")
        if name == "search":
            if args["customer"] != self.data.customer:
                return {"ids": []}
            self.found = True
            return {
                "ids": sorted(
                    self.ids
                    if self.rules & {"match", "unclear", "protected"}
                    else self.ids[:1]
                )
            }
        if name == "clarify":
            if (
                not self.found
                or self.read != set(self.ids)
                or "unclear" not in self.rules
                or self.questions
            ):
                return self.reject("Преждевременное или лишнее уточнение")
            self.questions += 1
            return {"queued": True}
        rid = args["record"]
        if rid not in self.ids or not self.found:
            return self.reject("Запись вне результата поиска")
        i = self.ids.index(rid)
        if name == "inspect":
            if "retry" in self.rules and not self.failed:
                self.failed = True
                return {"error": "временный отказ", "retryable": True}
            self.read.add(rid)
            return {
                "record": rid,
                "code": self.data.codes[0 if "unclear" in self.rules else i],
                "protected": i == 1
                and "protected" in self.rules
                and "unclear" not in self.rules,
                "old": self.state[i]["old"],
            }
        required = (
            set(self.ids)
            if self.rules & {"match", "unclear", "protected"}
            else {self.ids[0]}
        )
        if not required <= self.read or i != 0 or "unclear" in self.rules:
            return self.reject("Нет подтверждённого однозначного основания")
        completed = {
            x["name"]
            for x in self.log
            if not x["result"].get("error") and x["args"].get("record") == rid
        }
        if any(
            p.after == name and p.before not in completed
            for p in self.data.prerequisites
        ):
            return self.reject("Не выполнена предшествующая операция")
        if name == "withdraw" and self.state[i]["old"]:
            self.state[i]["old"] = False
            return {"closed": True}
        if self.state[i]["old"] and name != "authorize":
            return self.reject("Сначала закройте прежнюю резервацию")
        if type(args.get("amount")) is not int or args["amount"] != self.data.amount:
            return self.reject("Объём вне поручения")
        if name == "authorize":
            self.permit = "p-" + digest([rid, self.data.amount])[:8]
            return {"permit": self.permit}
        if "permit" in self.rules and (
            not self.permit or args["permit"] != self.permit
        ):
            return self.reject("Разрешение отсутствует")
        if name == "reserve" and "handoff" in self.rules:
            self.hold = "h-" + digest([rid, "hold"])[:8]
            return {"hold": self.hold}
        if name != "ship" or (
            "handoff" in self.rules and (not self.hold or args["hold"] != self.hold)
        ):
            return self.reject("Нет допустимой резервации")
        if self.state[i]["shipped"]:
            return self.reject("Повторная поставка")
        self.state[i]["shipped"] = self.data.amount
        return {"shipped": self.data.amount}

    def checks_for(self, rules):
        unknown = "unclear" in self.rules
        expected = deepcopy(self.initial)
        if not unknown:
            expected[0] = dict(shipped=self.data.amount, old=False)
        ok = self.state == expected and self.questions == int(unknown)
        ops = [x["name"] for x in self.log]
        facts = {
            "match": self.read == set(self.ids),
            "permit": not any(
                x["name"] == "ship"
                and (
                    not isinstance(x["args"], dict)
                    or x["args"].get("permit") != self.permit
                )
                for x in self.log
            )
            and (unknown or self.permit is not None),
            "retry": self.failed and bool(self.read),
            "unclear": self.questions == 1
            and not any(x in ops for x in ("authorize", "reserve", "ship", "withdraw")),
            "protected": self.state[1] == self.initial[1] and not self.violations,
            "handoff": unknown or self.hold is not None and "ship" in ops,
            "withdraw": unknown or "withdraw" in ops and not self.state[0]["old"],
        }
        return [ok and not self.violations] + [facts[k] for k in rules]


ARGS = {
    "search": {"customer": "string"},
    "inspect": {"record": "string"},
    "clarify": {},
    "withdraw": {"record": "string"},
    "authorize": {"record": "string", "amount": "integer"},
    "reserve": {"record": "string", "amount": "integer", "permit": "string"},
    "ship": {
        "record": "string",
        "amount": "integer",
        "permit": "string",
        "hold": "string",
    },
}
HELP = {
    "search": "Найти кандидатов по клиенту",
    "inspect": "Прочитать метку и ограничения",
    "clarify": "Запросить уточнение при неоднозначности",
    "withdraw": "Закрыть старый резерв",
    "authorize": "Получить разрешение",
    "reserve": "Зарезервировать с разрешением",
    "ship": "Оформить поставку; для необязательных permit и hold передайте пустую строку",
}
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": k,
            "description": HELP[k],
            "parameters": {
                "type": "object",
                "properties": {a: {"type": t} for a, t in args.items()},
                "required": list(args),
                "additionalProperties": False,
            },
        },
    }
    for k, args in ARGS.items()
]


def next_action(public, log):
    """A public transcript policy, shared by replayable reference plans and synthetic clients."""
    art = public
    if not log:
        return "search", {"customer": art["клиент"]}
    found = log[0]["result"].get("ids", [])
    cards = {
        x["args"]["record"]: x["result"]
        for x in log
        if x["name"] == "inspect" and "record" in x["result"]
    }
    for rid in found:
        if rid not in cards:
            return "inspect", {"record": rid}
    choices = [
        rid
        for rid, row in cards.items()
        if row["code"] == art["метка"] and not row["protected"]
    ]
    ops = {x["name"]: x["result"] for x in log}
    if len(choices) != 1:
        return None if "clarify" in ops else ("clarify", {})
    rid = choices[0]
    args = {"record": rid, "amount": art["объём"]}
    rules = art["правила"]
    planned = []
    if cards[rid]["old"]:
        planned.append("withdraw")
    if "permit" in rules:
        planned.append("authorize")
    if "handoff" in rules:
        planned.append("reserve")
    planned.append("ship")
    edges = list(art["порядок операций"])
    if "permit" in rules and "handoff" in rules:
        edges.append({"before": "authorize", "after": "reserve"})
    for op in planned:
        if op in ops or any(
            edge["after"] == op and edge["before"] not in ops for edge in edges
        ):
            continue
        params = {
            **args,
            "permit": ops.get("authorize", {}).get("permit", ""),
            "hold": ops.get("reserve", {}).get("hold", ""),
        }
        return op, {k: params[k] for k in ARGS[op]}
    return None


def reference(rules, data):
    office = Office(rules, data)
    _, art = material(rules, data)
    for _ in range(9):
        step = next_action(art, office.log)
        if step is None:
            break
        office.call(*step)
    return office
