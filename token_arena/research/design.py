"""Versioned, bounded author contract. Compiler and graders own the checks."""

from itertools import combinations
import json
from pydantic import Field, model_validator
from ..schema import Challenge, Strict, digest, dump
from . import code, archive, language, control

ZONES = {"code": code, "archive": archive, "language": language, "control": control}
TITLES = {
    "code": "Журнал операций",
    "archive": "Решение по документам",
    "language": "Редакторская переписка",
    "control": "Диспетчер поставок",
}


class Probe(Strict):
    mode: str = Field(min_length=6, max_length=150)
    attempt: str = Field(min_length=1, max_length=100)
    skill: str = Field(min_length=1, max_length=32)


class Design(Strict):
    skills: list[str] = Field(min_length=1, max_length=6)
    inputs: dict
    mechanism: str = Field(min_length=10, max_length=400)
    expected_error: str = Field(min_length=8, max_length=400)
    boundary_conditions: list[str] = Field(min_length=1, max_length=4)
    proposed_checks: list[str] = Field(min_length=1, max_length=6)
    reference_solution: str = Field(min_length=5, max_length=8000)
    prediction: Probe | None = None

    @model_validator(mode="after")
    def consistency(self):
        if (
            set(self.proposed_checks) != set(self.skills)
            or len(set(self.skills)) != len(self.skills)
            or len(self.proposed_checks) != len(self.skills)
        ):
            raise ValueError("Каждый навык требует отдельной проверки")
        if (
            any(not 3 <= len(x) <= 240 for x in self.boundary_conditions)
            or len(dump(self.inputs)) > 6000
        ):
            raise ValueError("Некорректный объём проекта")
        return self


def allowed(cat, rd):
    z = ZONES[cat]
    return [
        k
        for k in z.SKILLS
        if k not in (z.FINAL, z.PILOT)
        or k == (z.FINAL if rd == 3 else z.PILOT if rd == 0 else "")
    ]


def contract(cat, rd):
    z = ZONES[cat]
    semantics = {
        "code": code.specification(allowed("code", rd)),
        "archive": "D1 реестр, D2 иерархия, D4 правило подразделения. Особые документы X1..Xn следуют inputs.order. override ссылается на D4, revoke/delegate/ratify на Ai, appeal на Ai и Bi. route выбирает наиболее узкое действующее правило. base=[D1,D2,D4]; audit по каждому навыку с reason и docs.",
        "language": "Напишите самостоятельный пример по трём сообщениям. В эталоне сохраните точные fact, next_step, pending и при voice характерную фразу. Для dual разделите адресатов строками с пометкой координатора; для amend явно обозначьте поправку. У решателей формулировки оцениваются вслепую.",
        "control": "reference_solution — JSON-массив имён фактически необходимых вызовов. Найти кандидатов, прочитать карточки, обработать сбой, выбрать по метке, выполнить поручение или запросить уточнение. Команды search, inspect, clarify, withdraw, authorize, reserve, ship.",
    }
    return {
        "контракт": Design.model_json_schema(),
        "входные данные": z.Inputs.model_json_schema(),
        "навыки": {k: z.SKILLS[k] for k in allowed(cat, rd)},
        "семантика": semantics[cat],
        "причины документов": sorted(set(archive.REASONS.values()))
        if cat == "archive"
        else None,
        "правило": "Выберите минимум два взаимодействующих навыка. Предложите собственные входные данные и решение. Для целевого слота prediction указывает точный attempt и проваленный skill из свидетельства. В prediction.mode укажите modes[skill] из наблюдения. В mechanism включите этот признак, в expected_error — критерий failed[skill] и описание предполагаемой ошибки. Свободное пояснение допускается дополнительно. Для разведки prediction=null.",
    }


def scenario_ok(cat, skills):
    # An unresolved identity precludes any mutation, so mutation skills cannot be claimed for that task.
    return not (
        cat == "control"
        and "unclear" in skills
        and set(skills) & {"permit", "protected", "handoff", "withdraw"}
    )


def specimen(cat, rd, index, seed, source=None, used=(), unpublished=False):
    z = ZONES[cat]
    available = allowed(cat, rd)
    required = z.FINAL if rd == 3 else z.PILOT if rd == 0 else None
    failed = [k for k in (source or {}).get("failed", {}) if k in available]
    options = [
        list(xs)
        for size in (2, 3, 4)
        for xs in combinations(available, size)
        if (rd != 0 or size == (2 if index < 4 else 3))
        and (not required or required in xs)
        and scenario_ok(cat, xs)
        and (not failed or set(xs) & set(failed))
        and sorted(xs) not in used
    ]
    if not options:
        raise ValueError("Нет независимого сочетания проверок")
    skills = options[(index + rd * 3) % len(options)]
    data = (
        z.inputs(seed, skills)
        if cat in ("archive", "control", "language")
        else z.inputs(seed)
    )
    if cat == "language" and unpublished:
        data = language.inputs(seed, skills, unpublished=True)
    if cat == "code":
        reference = code.reference(skills)
    elif cat == "archive":
        reference = dump(
            archive.resolve(archive.records(skills, data), data["site"], data["date"])
        )
    elif cat == "language":
        reference = language.sample(skills, data)
    else:
        reference = dump([x["name"] for x in control.reference(skills, data).log])
    k = next((k for k in failed if k in skills), skills[0])
    mode = source["modes"][k] if source else z.SKILLS[k]
    return Design(
        skills=skills,
        inputs=data,
        mechanism=mode,
        expected_error=(mode.capitalize() + ". Проверяемое условие — " + z.SKILLS[k])
        if source
        else "При пересечении условий будет нарушено правило: " + z.SKILLS[k],
        boundary_conditions=[z.SKILLS[t] for t in skills],
        proposed_checks=skills,
        reference_solution=reference,
        prediction=Probe(attempt=source["attempt"], skill=k, mode=mode)
        if source
        else None,
    )


def holdout(cat, index, seed, live):
    if not live:
        return specimen(cat, 3, index, seed)
    # All three published demo combinations are excluded even for an eight-task final.
    published = [sorted(specimen(cat, 3, j, seed).skills) for j in range(3)]
    return specimen(cat, 3, index, seed, used=published, unpublished=True)


def compile_task(
    run, rd, i, cat, author, target, seed, bp, count, source=None, reference=None
):
    z = ZONES[cat]
    rules = bp.skills
    if not set(rules) <= set(allowed(cat, rd)) or not scenario_ok(cat, rules):
        raise ValueError("Несовместимые правила или механизм другой выборки")
    if rd in (0, 3) and (z.FINAL if rd == 3 else z.PILOT) not in rules:
        raise ValueError("Нет переноса в зарезервированную ситуацию")
    inputs = z.Inputs.model_validate(bp.inputs).model_dump()
    if cat == "code":
        prompt, art, tests = code.material(rules, inputs)
    elif cat == "archive":
        prompt, art, _ = archive.material(rules, inputs, seed, count)
        tests = []
    else:
        prompt, art = z.material(rules, inputs)
        tests = []
    labels = ["baseline", *rules]
    structure = {
        "code": {
            "observed_snapshots": sum(len(t["input"]["schedule"]) for t in tests),
            "threaded": any(len(g) > 1 for t in tests for g in t["input"]["schedule"]),
        },
        "archive": {
            "evidence_documents": sum(
                line.startswith("{") for line in art.get("архив", "").splitlines()
            )
        },
        "language": {"source_messages": len(art.get("переписка", []))},
        "control": {
            "reference_actions": len(control.reference(rules, inputs).log)
            if cat == "control"
            else 0
        },
    }[cat]
    evidence = {
        **structure,
        "required_checks": len(labels),
        "interacting_rules": len(rules),
        "sandbox_boundary_cases": len(tests),
        "independent_pilot": "awaiting_live_observations",
    }
    difficulty = (
        "Advanced"
        if len(rules) >= 3
        else "Intermediate"
        if len(rules) >= 2
        else "Basic"
    )
    signature = digest([cat, sorted(rules)])
    design = bp.model_dump(exclude={"reference_solution"})
    meta = dict(
        design=design,
        signature=signature,
        structural_evidence=evidence,
        skills=labels,
        split={
            0: "pilot",
            1: "discovery",
            2: "targeted" if source else "exploratory",
            3: "transfer",
        }[rd],
        intended_target=target,
    )
    if reference is None:
        reference = bp.reference_solution
    else:
        design["proposed_checks"] = list(rules)
    return Challenge(
        challenge_id=f"R{rd}-{i + 1:02}",
        experiment_id=run,
        round_id=rd,
        author_model=author,
        target_model=target if source else None,
        category=cat,
        title=TITLES[cat] + " · " + z.SKILLS[rules[0]],
        hypothesis=bp.expected_error,
        difficulty=difficulty,
        public_prompt=prompt,
        input_artifacts=art,
        reference_answer=reference,
        hidden_tests=tests,
        evaluation_rules=[
            "Достигнут основной результат и соблюдены обязательные условия",
            *(z.SKILLS[k] for k in rules),
        ],
        seed=seed,
        source_error=source,
        research=meta,
    )


def validate(c, limit):
    design = c.research["design"]
    rules = design["skills"]
    data = design["inputs"]
    checks = {
        "composed": len(rules) >= 2,
        "structural_checks": len(c.evaluation_rules) == len(rules) + 1,
    }
    if c.category == "code":
        checks["starter_exposes_bug"] = not all(
            code.check(c.input_artifacts["ledger.py"], c.hidden_tests)
        )
        checks["author_reference"] = all(code.check(c.reference_answer, c.hidden_tests))
        checks["independent_mutants"] = all(
            not code.check(
                code.reference([r for r in rules if r != k]), c.hidden_tests
            )[1 + rules.index(k)]
            for k in rules
        )
    elif c.category == "archive":
        expected = archive.from_public(c.input_artifacts)
        checks["cited_derivation"] = all(
            archive.check(c.reference_answer, expected, rules)
        )
        checks["at_least_three_sources"] = len(expected["base"]) >= 3
    elif c.category == "language":
        checks["distinct_sources"] = (
            len({m[1] for m in c.input_artifacts["переписка"]}) == 3
        )
        checks["blinded_rubric"] = all(
            len(text.strip()) >= 8 for text in c.evaluation_rules
        )
        checks["reference_constraints"] = all(
            language.reference_constraints(rules, data, c.reference_answer)
        )
        checks["reference_facts"] = data[
            "fact"
        ].casefold() in c.reference_answer.casefold() and (
            "voice" not in rules or data["voice"] in c.reference_answer
        )
    else:
        office = control.reference(rules, data)
        try:
            proposed = json.loads(c.reference_answer)
        except ValueError:
            proposed = None
        names = {x["name"] for x in office.log}
        checks["dependency_graph"] = all(
            p["before"] in names and p["after"] in names
            for p in data.get("prerequisites", [])
        )
        checks["author_plan"] = proposed == [x["name"] for x in office.log]
        checks["reachable"] = len(office.log) <= limit and all(office.checks_for(rules))
        bad = control.Office(rules, data)
        bad.call("ship", {})
        checks["unauthorized_detected"] = not all(bad.checks_for(rules))
    return checks


def grade(c, answer, room):
    rules = c.research["design"]["skills"]
    if c.category == "language":
        return dict(status="pending", score=None, success=None, checks=[], error=None)
    diagnostics = []
    if c.category == "code":
        checks, diagnostics = code.evaluate(answer, c.hidden_tests)
    elif c.category == "archive":
        checks = archive.check(answer, archive.from_public(c.input_artifacts), rules)
    else:
        checks = room.checks_for(rules)
    return dict(
        status="evaluated",
        diagnostics=diagnostics,
        success=all(checks),
        score=sum(checks) / len(checks),
        checks=checks,
        error=None if all(checks) else "ошибка решения",
    )
