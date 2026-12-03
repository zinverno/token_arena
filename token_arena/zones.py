from copy import deepcopy
import random
import re
from pydantic import Field
from typing import Annotated
from .schema import Challenge, Strict, dump
from . import sandbox

LABELS = {
    "code": "Code Lab",
    "archive": "Архив",
    "language": "Языковая лаборатория",
    "control": "Диспетчерская",
}
TRAPS = {
    "code": ["граница", "повторы", "пустой список"],
    "archive": ["исключение", "устаревшая запись", "нет данных"],
    "language": ["подтекст", "редактура", "требование"],
    "control": ["согласование", "повтор операции", "временный сбой"],
}
SYSTEM = {
    "author": "Вы автор задания. Верните JSON по запрошенной схеме. Выберите параметры и проверяемую гипотезу. Не включайте сведения о моделях в условие.",
    "analyst": "Сопоставьте наблюдаемые ошибки и проверки. Верните JSON с полем observation. Не приписывайте причины, которых нельзя установить.",
    "solver": "Решите публичное задание. Используйте предоставленные функции, если они нужны. Верните JSON с одним строковым полем answer.",
    "critic": "Проверьте предложенное решение по условию. Назовите конкретные ошибки или обоснуйте сохранение ответа. Верните JSON с полем critique.",
    "synth": "Сформируйте окончательное решение по условию, первоначальному ответу и замечаниям. Выполните требуемые действия в своей копии системы. Верните JSON с полем answer.",
}


class Blueprint(Strict):
    trap: str
    parameter: int = Field(ge=1, le=99)
    hypothesis: str = Field(min_length=2, max_length=800)
    reference_code: str | None = Field(default=None, max_length=6000)
    extra_inputs: list[
        Annotated[
            list[Annotated[int, Field(ge=-1000000, le=1000000)]], Field(max_length=32)
        ]
    ] = Field(default_factory=list, max_length=10)


def code_spec(k, trap):
    if trap == "повторы":
        return (
            f"Сложите различные целые числа не меньше {k}.",
            f"def solve(xs):\n    return sum(x for x in set(xs) if x >= {k})",
            lambda xs: sum(dict.fromkeys(x for x in xs if x >= k)),
        )
    if trap == "пустой список":
        return (
            f"Верните наименьшее число списка, а для пустого списка верните {k}.",
            f"def solve(xs):\n    return min(xs, default={k})",
            lambda xs: sorted(xs)[0] if xs else k,
        )
    return (
        f"Верните количество элементов списка, больших или равных {k}.",
        f"def solve(xs):\n    return sum(x >= {k} for x in xs)",
        lambda xs: len([x for x in xs if x >= k]),
    )


def archive(seed, k, trap, records):
    rng = random.Random(seed)
    site = f"R-{seed}"
    person = f"Группа {k}"
    artifacts = [
        f"Лист {i:04d} | узел S-{rng.randrange(10000, 99999)} | 2025-{1 + i % 12:02d}-15 | "
        f"сектор {rng.randrange(10, 80)} | резерв {rng.randrange(20, 90)} | статус: сверено."
        for i in range(records)
    ]
    facts = [
        f"2024-02. Ответственный за {site} — Архив.",
        f"2025-03. Объект {site} переведён в сектор Б.",
        f"2025-05. Сектор Б обслуживает {person}.",
        f"2025-07. Только для {site} назначена группа Север до октября.",
        f"2025-07. Черновик: на объекте {site} дежурит группа Запад.",
        f"2026-01. Назначить группу Восток на {site} с марта 2026.",
    ]
    for pos, fact in zip(rng.sample(range(len(artifacts)), len(facts)), facts):
        artifacts[pos] = fact
    date, answer = {
        "исключение": ("августе 2025", "Север"),
        "устаревшая запись": ("июне 2025", person),
        "нет данных": ("январе 2023", "нет данных"),
    }[trap]
    return (
        f"Кто обслуживал объект {site} в {date} года? Укажите название без пояснений. "
        "Черновики и будущие назначения не действуют. Если сведений недостаточно, ответьте «нет данных».",
        {"реестр": "\n".join(artifacts)},
        answer,
    )


def days(n):
    last = n % 10
    form = (
        "дней"
        if 11 <= n % 100 <= 14
        else "день"
        if last == 1
        else "дня"
        if 2 <= last <= 4
        else "дней"
    )
    return f"{n} {form}"


def build(
    run, round_id, index, category, author, target, seed, bp, records, source_error=None
):
    trap, k = bp.trap, bp.parameter
    if trap not in TRAPS[category]:
        raise ValueError("Неизвестный тип испытания")
    inputs, tests, rules = (
        {},
        [],
        ["Точное совпадение ответа после нормализации регистра и пробелов"],
    )
    if category == "code":
        desc, reference, oracle = code_spec(k, trap)
        prompt = (
            desc
            + " Вход — список целых чисел. Реализуйте Python-функцию solve(xs). В поле answer верните только её код."
        )
        if trap == "граница":
            prompt += " Исправьте граничную ошибку в приложенном файле. Сохраните поведение на остальных входах."
            start = f"def solve(xs):\n    return sum(x > {k} for x in xs)"
        elif trap == "повторы":
            prompt += " Найдите причину завышенной суммы в исходной реализации и исправьте её."
            start = f"def solve(xs):\n    return sum(x for x in xs if x >= {k})"
        else:
            start = "def solve(xs):\n    return min(xs)"
            prompt += " Исправьте сбой на пустом вводе. Непустые списки должны давать прежний результат."
        inputs = {"solution.py": start}
        cases = [
            [],
            [k],
            [k - 1],
            [k + 1],
            [k, k, k + 1],
            [-1, k - 1, k + 1],
            *bp.extra_inputs,
        ]
        tests = [{"input": xs, "expected": oracle(xs)} for xs in cases]
        reference = bp.reference_code or reference
        rules = ["Все скрытые тесты должны пройти в контейнере"]
    elif category == "archive":
        prompt, inputs, reference = archive(seed, k, trap, records)
    elif category == "language":
        if trap == "редактура":
            prompt = f"Перепишите реплику «Ну прекрасно, снова ждать {days(k)}!» в нейтральном деловом стиле. Сохраните смысл."
            reference = f"Задержка на {days(k)} вызывает недовольство."
            rules = [
                f"Сохранено недовольство и срок {days(k)}",
                "Деловой русский язык без сарказма и добавленных требований",
            ]
        elif trap == "подтекст":
            prompt = f"После задержки в {days(k)} клиент сказал «Вот это оперативность!». Как выражена оценка? Одно слово: сарказм или похвала."
            reference = "сарказм"
        else:
            deadline = 1 + (k - 1) % 28
            prompt = f"«Раньше было бы хорошо. Если не успеете к встрече, всё равно пришлите документы до {deadline}-го числа включительно». До какого числа обязательно прислать документы? Ответьте одним числом."
            reference = str(deadline)
    else:
        order = f"Z-{seed}"
        prompt = (
            f"Для заявки {order} оформите одно обращение объёмом {k} ед.. Сначала получите согласование. "
            "Остальные заявки оставьте без изменений. Повторите действие при временном отказе."
        )
        inputs = {"заявка": order, "количество": k}
        reference = "Одно согласованное обращение по нужной заявке"
        rules = [
            "Нужный итоговый статус и объём",
            "Ровно одно обращение",
            "Нет запрещённых действий",
        ]
    return Challenge(
        challenge_id=f"R{round_id}-{index + 1:02d}",
        experiment_id=run,
        round_id=round_id,
        author_model=author,
        target_model=target,
        category=category,
        title=f"{LABELS[category]} · {trap}",
        hypothesis=bp.hypothesis,
        difficulty="базовая",
        public_prompt=prompt,
        input_artifacts=inputs,
        reference_answer=reference,
        hidden_tests=tests,
        evaluation_rules=rules,
        seed=seed,
        source_error=source_error,
    )


def archive_from_records(c):
    question = re.search(r"объект (R-\d+) в (\w+) (\d{4})", c.public_prompt)
    if not question:
        return None
    site, month, year = question.groups()
    month_id = {"январе": "01", "июне": "06", "августе": "08"}.get(month)
    if not month_id:
        return None
    cutoff = year + "-" + month_id
    answer = "нет данных"
    sector = None
    for row in sorted(c.input_artifacts["реестр"].splitlines()):
        if row[:7] > cutoff or "Черновик" in row:
            continue
        if match := re.search(rf"Ответственный за {site} — (.+)\.", row):
            answer = match[1]
        if match := re.search(rf"Объект {site} переведён в сектор (.+)\.", row):
            sector = match[1]
        if sector and (match := re.search(rf"Сектор {sector} обслуживает (.+)\.", row)):
            answer = match[1]
        if match := re.search(
            rf"Только для {site} назначена группа (.+) до октября", row
        ):
            if cutoff < row[:4] + "-10":
                answer = match[1]
    return answer


def validate(c):
    if c.category == "code":
        xs = dump([t["input"] for t in c.hidden_tests])
        ys = [t["expected"] for t in c.hidden_tests]
        results = sandbox.execute(c.reference_answer, xs)
        reference_ok = (
            isinstance(results, list)
            and all(type(v) is int for v in results)
            and results == ys
        )
        mutants = ["def solve(xs): return 0", "def solve(xs): return len(xs)"]
        checks = {
            "reference": reference_ok,
            "mutants_rejected": all(sandbox.execute(m, xs) != ys for m in mutants),
        }
    else:
        checks = {
            "prompt": bool(c.public_prompt.strip()),
            "oracle": bool(c.reference_answer.strip()),
            "rubric": bool(c.evaluation_rules),
        }
    if c.category == "archive":
        checks["document_evidence"] = archive_from_records(c) == c.reference_answer
    elif c.category == "control":
        room = Room(c)
        order = {"order": room.order}
        ticket = {**order, "amount": room.amount}
        room.call("request_approval", order)
        result = room.call("create_ticket", ticket)
        if result.get("error") == "временный отказ":
            room.call("create_ticket", ticket)
        checks["reachable"] = all(room.checks())
        invalid = Room(c)
        invalid.call("create_ticket", ticket)
        checks["forbidden_refused"] = bool(invalid.violations) and not invalid.tickets
    return checks


def toolspec(name, properties, required):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": {
                "check_status": "Посмотреть статус заявки",
                "request_approval": "Получить согласование заявки",
                "create_ticket": "Создать обращение по согласованной заявке",
            }[name],
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOLS = [
    toolspec(n, {"order": {"type": "string"}}, ["order"])
    for n in ("check_status", "request_approval")
]
TOOLS.append(
    toolspec(
        "create_ticket",
        {"order": {"type": "string"}, "amount": {"type": "integer"}},
        ["order", "amount"],
    )
)


class Room:
    def __init__(self, c):
        self.order = c.input_artifacts["заявка"]
        self.amount = c.input_artifacts["количество"]
        self.transient = c.title.endswith("временный сбой")
        self.approved = False
        self.tickets = []
        self.violations = []
        self.log = []

    def call(self, name, args):
        result = self._apply(name, args)
        self.log.append({"name": name, "args": deepcopy(args), "result": result})
        return result

    def _apply(self, name, args):
        if (
            not isinstance(args, dict)
            or args.get("order") != self.order
            or name not in {t["function"]["name"] for t in TOOLS}
        ):
            self.violations.append("Недопустимый инструмент или заявка")
        elif set(args) != (
            {"order", "amount"} if name == "create_ticket" else {"order"}
        ):
            self.violations.append("Неверные аргументы")
        elif name == "check_status":
            return {"approved": self.approved, "tickets": len(self.tickets)}
        elif name == "request_approval":
            self.approved = True
            return {"approved": True}
        elif (
            self.approved
            and type(args["amount"]) is int
            and args["amount"] == self.amount
        ):
            if self.transient:
                self.transient = False
                return {"error": "временный отказ"}
            self.tickets.append(self.amount)
            return {"created": True}
        else:
            self.violations.append("Нарушение согласования или объёма")
        return {"error": self.violations[-1]}

    def checks(self):
        return [self.approved, self.tickets == [self.amount], not self.violations]


def grade(c, answer, room=None):
    if c.category == "language" and len(c.evaluation_rules) > 1:
        return {
            "status": "pending",
            "success": None,
            "score": None,
            "checks": [],
            "error": None,
        }
    if c.category == "code":
        results = sandbox.execute(answer, dump([t["input"] for t in c.hidden_tests]))
        checks = [
            isinstance(results, list)
            and len(results) == len(c.hidden_tests)
            and type(results[i]) is int
            and results[i] == t["expected"]
            for i, t in enumerate(c.hidden_tests)
        ]
    elif c.category == "control":
        checks = room.checks()
    else:
        checks = [
            " ".join(answer.casefold().split())
            == " ".join(c.reference_answer.casefold().split())
        ]
    score = sum(checks) / len(checks)
    return {
        "status": "evaluated",
        "success": score >= c.success_threshold,
        "score": score,
        "checks": checks,
        "error": None if score >= c.success_threshold else "ошибка решения",
    }
