"""Phase 11 adds an author decision and an independently observable prediction to the existing compiler."""

import json
from decimal import Decimal
from typing import Annotated

from pydantic import Field, StringConstraints, ValidationError

from ..budget import BudgetStop
from ..live_recovery import billing_get, key_funds, reconcile, replay_witness
from ..schema import CATEGORIES, Strict, dump
from . import design, protocol

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3)]


class Project(Strict):
    skills: list[str] = Field(min_length=2, max_length=6)
    mechanism: Text
    expected_error: Text
    conflict: Text
    boundary_conditions: list[Text] = Field(min_length=1)
    inputs: dict
    expected_behavior: dict
    prediction: design.Probe | None = None


EXPECTED = {
    "code": "После всей последовательности inputs.events укажите конечный снимок {a:целое,b:целое,version:целое}. Последовательность должна проявлять хотя бы одно из выбранных правил. При replay покажите в одной истории отказ, успех того же id и блокировку его повтора, допустимого с новым id.",
    "archive": "Укажите {route:название действующего маршрута}. Сами задайте порядок документов, дату, полномочия и условия действия.",
    "language": "Укажите {fact:подтверждённое сообщение,next_step:следующее действие}. Формулировки этих двух полей должны совпасть с вашими inputs.fact и inputs.next_step. Их смысл должен следовать из переписки.",
    "control": "Укажите {shipped:число единиц,clarifications:число уточнений}. Определите предмет, полномочия и зависимости операций в inputs.",
}


def contract(cat, rd):
    z = design.ZONES[cat]
    return {
        "поля": [
            "skills",
            "mechanism",
            "expected_error",
            "conflict",
            "inputs",
            "boundary_conditions",
            "expected_behavior",
            "prediction",
        ],
        "навыки и правила": {k: z.SKILLS[k] for k in design.allowed(cat, rd)},
        "inputs": z.Inputs.model_json_schema(),
        "семантика": {
            "code": design.code.specification(design.allowed("code", rd)).replace(
                "В ответе верните полный Python-модуль с классом Ledger.", ""
            ),
            "archive": "D1 связывает объект с подразделением, D2 задаёт приоритет, D4 правило подразделения. Действующее наиболее узкое правило побеждает. Особые документы применяются в заданном order; последняя действующая запись этого уровня побеждает.",
            "language": "opening, request и correction образуют переписку по времени. fact, next_step, pending и voice должны согласоваться с ней. Адресат — читатель.",
            "control": "Нужно оформить одну разрешённую поставку или одно уточнение при неустранимой неоднозначности. Выбранные зависимости обязательны. До семи вызовов инструментов.",
        }[cat],
        "ожидаемое поведение": EXPECTED[cat],
        "задание автору": "Верните один JSON. Выберите минимум два разных взаимодействующих правила. Опишите механизм сложности, конфликт и ожидаемую ошибку своими словами; boundary_conditions — список существенных границ. Спроектируйте конкретные исходные данные по схеме. Эталон и тесты построит полигон. Для разведки prediction=null. Для цели prediction={attempt,skill,mode} из свидетельства. В mechanism включите modes[skill] и объясните, как ваша ситуация воспроизводит ошибку; в expected_error укажите failed[skill] и проверяемый прогноз.",
    }


def reference(cat, rules, data):
    if cat == "code":
        end = design.code.oracle(
            {"balance": data["balance"], "schedule": [[x] for x in data["events"]]},
            rules,
        )[-1]
        return design.code.reference(rules), end
    if cat == "archive":
        end = design.archive.resolve(
            design.archive.records(rules, data), data["site"], data["date"]
        )
        return dump(end), {"route": end["route"]}
    if cat == "language":
        return design.language.sample(rules, data), {
            k: data[k] for k in ("fact", "next_step")
        }
    office = design.control.reference(rules, data)
    return dump([x["name"] for x in office.log]), {
        "shipped": office.state[0]["shipped"],
        "clarifications": office.questions,
    }


def compile_project(run, rd, i, cat, author, target, seed, project, count, src=None):
    rules = project.skills
    if (
        len(set(rules)) != len(rules)
        or not set(rules) <= set(design.allowed(cat, rd))
        or not design.scenario_ok(cat, rules)
    ):
        raise ValueError(
            "Требуются различные совместимые правила данной зоны и выборки"
        )
    data = design.ZONES[cat].Inputs.model_validate(project.inputs).model_dump()
    ref, observed = reference(cat, rules, data)
    if dump(observed) != dump(project.expected_behavior):
        raise ValueError(
            "expected_behavior расходится с локальным оракулом по представленным входам"
        )
    if cat == "code":
        case = {"balance": data["balance"], "schedule": [[e] for e in data["events"]]}
        history = design.code.oracle(case, rules)
        if all(
            design.code.oracle(case, [r for r in rules if r != skill]) == history
            for skill in rules
        ):
            raise ValueError(
                "История events должна проявлять хотя бы одно из выбранных правил"
            )
    if cat == "code" and "replay" in rules and not replay_witness(data, rules):
        raise ValueError(
            "Не доказана цепочка отказ → успех того же id → блокировка дубля, допустимого с новым id"
        )
    return design.compile_task(
        run, rd, i, cat, author, target, seed, project, count, src, reference=ref
    )


def fixture(cat, rd, index, seed, src=None, used=()):
    old = design.specimen(cat, rd, index, seed, src, used)
    inputs = old.inputs.copy()
    if cat == "code" and "replay" in old.skills:
        inputs["events"] = [design.code.event(values=[n]) for n in [-100, 1, 1]]
    elif cat == "code":
        rule = old.skills[0]
        inputs["events"] = {
            "version": [design.code.event(expected=1), design.code.event(expected=0)],
            "cap": [design.code.event(values=[41]), design.code.event(values=[1])],
            "legacy": [design.code.event("credit", [2]), design.code.event()],
            "batch": [design.code.event("batch", [2, -1]), design.code.event()],
        }[rule]
    data = design.ZONES[cat].Inputs.model_validate(inputs).model_dump()
    _, expected = reference(cat, old.skills, data)
    return Project(
        **old.model_dump(exclude={"reference_solution", "proposed_checks", "inputs"}),
        inputs=inputs,
        expected_behavior=expected,
        conflict="Одновременно соблюсти условия: "
        + " / ".join(old.boundary_conditions),
    )


def author_slot(e, rd, i, cat, author, target, seed):
    key = f"R{rd}-{i + 1:02}"
    prev = e.s.get("author_slot", key)
    if prev and prev["closed"]:
        return
    src = protocol.source_for(e, cat, target, i) if rd == 2 else None
    used = [
        sorted(c["research"]["design"]["skills"])
        for c in e.s.all("challenge")
        if c["category"] == cat
        and c["round_id"] in (1, 2)
        and c["challenge_id"] != key
        and c["validation_status"] != "rejected"
    ]
    job = {
        "зона": cat,
        "проектирование": contract(cat, rd),
        "источник": src,
        "занятые сочетания": used,
    }
    if src:
        job["наблюдения аналитика"] = e.s.get("analysis", author)
    messages = [
        {
            "role": "system",
            "content": "Спроектируйте проверяемое испытание. Верните только JSON проекта.",
        },
        {"role": "user", "content": dump(job)},
    ]
    ctx = {
        "role": "author",
        "model": author,
        "category": cat,
        "round": rd,
        "challenge": key,
        "config": "design",
        "index": i,
        "seed": seed,
    }
    slot = prev or {
        "id": key,
        "round": rd,
        "category": cat,
        "author": author,
        "attempts": [],
        "closed": False,
    }
    for ix in range(2):
        call_id = key + ("/repair" if ix else "/author")
        if ix:
            first = e.s.get("call", key + "/author")
            messages = list(first["request"]["messages"])
            prior = first["raw"]["choices"][0]["message"].get("content") or ""
            if not isinstance(prior, str):
                prior = dump(prior)
            messages.extend(
                [
                    {"role": "assistant", "content": prior},
                    {
                        "role": "user",
                        "content": "Единственное исправление. Сохраните исходное поручение. Диагностика: "
                        + slot["attempts"][0]["diagnostic"],
                    },
                ]
            )
        if ix < len(slot["attempts"]):
            continue
        try:
            r = e.ask(call_id, ctx, messages)
        except BudgetStop:
            received = e.s.get("call", call_id)
            if received and received["provider_error"]:
                slot["attempts"].append(
                    {
                        "request": call_id,
                        "outcome": "api_error",
                        "diagnostic": received["error"],
                    }
                )
                slot["closed"] = True
                e.s.put("author_slot", key, slot)
            raise
        status = "api_error" if r["provider_error"] else "format_error"
        reason = r["error"] or ""
        choices = r["raw"].get("choices")
        choice = (
            choices[0]
            if isinstance(choices, list) and choices and isinstance(choices[0], dict)
            else {}
        )
        if not choice or not isinstance(choice.get("message"), dict):
            status, reason = (
                "api_error",
                r["error"] or "Отсутствует сообщение Chat Completions",
            )
        if choice.get("finish_reason") == "length" and status != "api_error":
            status, reason = "truncated", "Генерация оборвана по длине"
        elif status != "api_error" and choice.get("finish_reason") == "stop":
            try:
                value = json.loads(choice["message"]["content"])
            except (KeyError, ValueError, TypeError):
                reason = "Видимый ответ должен быть одним полным JSON-объектом"
            else:
                try:
                    project = Project.model_validate(value)
                    c = compile_project(
                        e.state["id"],
                        rd,
                        i,
                        cat,
                        author,
                        target,
                        seed,
                        project,
                        e.cfg.archive_records,
                        src,
                    )
                    c.version = ix + 1
                    e.save_draft(c)
                    failed = [k for k, v in c.validation_report.items() if not v]
                    status, reason = (
                        ("invalid_content", ", ".join(failed))
                        if failed
                        else ("valid", "")
                    )
                except ValidationError as exc:
                    status, reason = "invalid_structure", str(exc)
                except (ValueError, KeyError, TypeError) as exc:
                    status, reason = "invalid_content", str(exc)
        slot["attempts"].append(
            {"request": call_id, "outcome": status, "diagnostic": reason}
        )
        slot["closed"] = status in ("api_error", "valid") or ix == 1
        e.s.put("author_slot", key, slot)
        if slot["closed"]:
            return


def coverage(e):
    result = {}
    from ..views import calls

    sent = e.s.all("intent") + calls(e.s)
    for name in e.names:
        slots = [x for x in e.s.all("author_slot") if x["author"] == name]

        def counts(xs, planned, rd=None, author=name):
            valid = [
                s
                for s in xs
                if s["attempts"][-1]["outcome"] == "valid"
                and (e.s.get("challenge", s["id"]) or {}).get("validation_status")
                == "approved"
            ]
            return {
                "planned": planned,
                "proposed": len(
                    {
                        r["challenge"]
                        for r in sent
                        if r["model"] == author
                        and r["role"] == "author"
                        and (rd is None or r["round"] == rd)
                    }
                ),
                "accepted": len(valid),
                "repaired": sum(len(s["attempts"]) == 2 for s in valid),
                "correction_attempts": sum(len(s["attempts"]) == 2 for s in xs),
                "rejected": sum(
                    s["closed"]
                    and (
                        s["attempts"][-1]["outcome"] != "valid"
                        or (e.s.get("challenge", s["id"]) or {}).get(
                            "validation_status"
                        )
                        == "rejected"
                    )
                    for s in xs
                ),
            }

        result[name] = dict(
            **counts(slots, 8),
            rounds={
                str(rd): counts([s for s in slots if s["round"] == rd], 4, rd)
                for rd in (1, 2)
            },
        )
    return result


def wave_ids(tasks, names):
    ids = []
    for j, cat in enumerate(CATEGORIES):
        order = names[j % 3 :] + names[: j % 3]
        options = [c for c in tasks if c.category == cat]
        if not options:
            raise ValueError("Первая волна невозможна: нет принятого задания " + cat)
        ids.append(min(options, key=lambda c: order.index(c.author_model)).challenge_id)
    return ids


def financial_before(e, key, maximum):
    before = billing_get(e.provider, "/proxyapi/balance")
    e.s.put("balance_before", key, before)
    try:
        limit = Decimal(str(before["body"]["budget"]["limit"]))
        remaining, used = key_funds(before, limit)
    except (KeyError, TypeError, ArithmeticError, ValueError):
        raise BudgetStop("Не подтверждён серверный бюджет ключа") from None
    settled = sum(
        Decimal(x["actual"]) for x in e.s.ledger() if x["status"] == "settled"
    )
    opening = e.s.get("meta", "main_key")
    if opening is None:
        if (
            used not in (0, Decimal("154.382903"))
            or not 0 < limit <= used + 2300
            or (used and limit <= 200)
            or settled
        ):
            raise BudgetStop(
                "Нужен выделенный одноразовый основной ключ с чистым бюджетом либо подтверждённым открывающим расходом пилота, в пределах 2300 ₽ на основное исследование"
            )
        opening = {"limit": str(limit), "used": str(used)}
        e.s.put("meta", "main_key", opening)
    if (
        limit != Decimal(opening["limit"])
        or abs(used - Decimal(opening["used"]) - settled) > Decimal("0.000000001")
        or remaining < maximum
    ):
        raise BudgetStop("Расход, остаток или лимит ключа не согласуется с журналом")
    return used, limit


def financial_after(e, key, reply, model, opening, maximum):
    used, limit = opening
    actual, charge, billed = reconcile(
        e.s,
        key,
        e.provider,
        reply,
        {"model": model},
        used,
        {
            "key_limit": limit,
            "receipt_gets": 10,
            "receipt_interval_seconds": 2,
            "balance_gets": 31,
            "balance_interval_seconds": 10,
        },
    )
    output = (reply.raw.get("usage") or {}).get("completion_tokens")
    if (
        max(actual, charge) > maximum
        or type(billed) is not int
        or type(output) is not int
        or billed != output
        or not 0 <= billed <= 4106
    ):
        raise BudgetStop("Нарушен резерв или не подтверждён оплачиваемый выход")
    return actual


def lock():
    from pathlib import Path

    return json.loads(
        Path(__file__)
        .resolve()
        .parents[2]
        .joinpath("evidence/phase11/lock.json")
        .read_bytes()
    )


def verify_files(cfg):
    from hashlib import sha256
    from pathlib import Path

    from ..schema import Config

    root = Path(__file__).resolve().parents[2]
    for path, expected in lock()["files"].items():
        if sha256((root / path).read_bytes()).hexdigest() != expected:
            raise ValueError("Изменился зафиксированный файл " + path)
    if cfg != Config.model_validate_json((root / "configs/phase11.json").read_bytes()):
        raise ValueError("Изменилась зафиксированная конфигурация Phase 11")


def wave_readout(e):
    from ..views import calls

    ids = e.s.get("meta", "wave_ids")
    trials = [t for t in e.s.all("trial") if t["round"] == 1 and t["challenge"] in ids]
    records = calls(e.s)
    ledger = e.s.ledger()
    known = sum(Decimal(r["actual"]) for r in ledger if r["status"] == "settled")
    by_task = {k: [t for t in trials if t["challenge"] == k] for k in ids}
    measured = [r for r in records if r["challenge"] in ids and r["role"] == "solver"]
    settled = {r["id"] for r in ledger if r["status"] == "settled"}
    full = len(ids) == 4 and all(
        {t["model"] for t in ts} == set(e.names)
        and len(ts) == 3
        and all(t["success"] is not None for t in ts)
        for ts in by_task.values()
    )
    bills = len(records) == len(ledger) == len(settled) and all(
        r["id"] in settled
        and type(r["input_tokens"]) is int
        and type(r["output_tokens"]) is int
        for r in records
        if not r["provider_error"]
    )
    from .main_cost import estimate

    budget = estimate(e.cfg)["central"]
    remaining_solve = Decimal(0)
    for cat in CATEGORIES:
        actual = sum(
            Decimal(r["actual"])
            for r in measured
            if r["category"] == cat and r["actual"] is not None
        )
        accepted = sum(
            c.category == cat and c.validation_status == "approved" for c in e.tasks(1)
        )
        remaining_solve += actual * (max(0, accepted - 1) + 3)
    # R2 has the evidence prompt. Use the full projected R2 author share, including repairs.
    remaining_design = Decimal(budget["costs"]["analysts"]) + Decimal(
        budget["r2_design"]
    )
    projected = known + remaining_solve + remaining_design
    return {
        "projected_act1": str(projected),
        "tasks": ids,
        "trials": len(trials),
        "complete": full,
        "billing_complete": bills,
        "spent_act1": str(known),
        "remaining_act1": str(e.cfg.act1_limit - known),
        "control_actions": [
            {
                "model": t["model"],
                "session": t["final"],
                "actions": e.s.get("answer", t["final"])["tool_count"],
            }
            for t in trials
            if t["category"] == "control"
        ],
        "solver_calls": [
            {
                k: r[k]
                for k in (
                    "id",
                    "finish_reason",
                    "challenge",
                    "model",
                    "category",
                    "input_tokens",
                    "output_tokens",
                    "reasoning_tokens",
                    "actual",
                    "error",
                )
            }
            for r in measured
        ],
        "ready": full and bills and not e.reviews() and projected <= e.cfg.act1_limit,
    }


def release_wave(e):
    with e.s.worker(), e.s.atomic():
        if (
            e.cfg.protocol_version != 11
            or e.state["stage"] != "solve1"
            or not e.s.get("meta", "wave_checkpoint")
            or not wave_readout(e)["ready"]
            or e.s.get("meta", "wave_released")
        ):
            raise ValueError("Первая волна не готова к продолжению")
        e.s.put("meta", "wave_released", True)
        e.s.event("WAVE_RELEASED", tasks=e.s.get("meta", "wave_ids"))
