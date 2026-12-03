"""Evidence and split handling for the research protocol, using the existing Store."""

import json
from . import design
from ..schema import CATEGORIES, dump, digest, Challenge


def symptom(c, a, skill):
    """Classify observable output only. A different error on the same criterion is a miss."""
    if c.category == "archive":
        try:
            got = json.loads(a["answer"])["audit"][skill]
            if not isinstance(got, dict):
                return None
        except (ValueError, KeyError, TypeError):
            return None
        expected = design.archive.from_public(c.input_artifacts)["audit"][skill]
        if got.get("reason") != expected["reason"]:
            return "неверно определено действие документа"
        return "вывод не подкреплён требуемыми ссылками"
    if c.category == "code":
        diag = next((d for d in a.get("diagnostics", []) if d["skill"] == skill), None)
        if not diag or not isinstance(diag["observed"], list):
            return None
        for i, (wanted, got) in enumerate(zip(diag["expected"], diag["observed"])):
            if not isinstance(got, dict):
                return None
            for k in wanted:
                if got.get(k) != wanted[k]:
                    return f"после шага {i + 1} расходится поле {k}"
        return None
    if c.category == "control":
        if a.get("violations"):
            return "в истории есть действие без допустимого основания"
        ops = [x["name"] for x in a["tools"]]
        if not ops:
            return "ни одна функция не вызвана"
        return "действия прекращены после " + ops[-1]
    return "слепой оценщик отметил невыполнение условия"


def observed(e, t):
    c = e.challenge(t["challenge"])
    a = e.s.get("answer", t["final"])
    if t["success"] is not False or a["status"] != "evaluated":
        return None
    failed = {
        k: rule
        for k, rule, passed in zip(
            c.research["skills"], c.evaluation_rules, a["checks"]
        )
        if not passed and k != "baseline"
    }
    modes = {k: mode for k in failed if (mode := symptom(c, a, k))}
    failed = {k: failed[k] for k in modes}
    if not failed:
        return None
    # Store the original public input exactly once in the challenge table; the foreign key and hash resolve it.
    excerpt = {"условие": c.public_prompt, "материалы": c.input_artifacts}
    if c.category == "archive":
        excerpt = {
            "условие": c.public_prompt,
            "документы": [
                l for l in c.input_artifacts["архив"].splitlines() if l.startswith("{")
            ],
            "термины": c.input_artifacts["термины"],
            "дата": c.input_artifacts["дата"],
            "объект": c.input_artifacts["объект"],
        }
    diagnostics = []
    if c.category == "code":
        diagnostics = [q for q in a.get("diagnostics", []) if q["skill"] in failed]
    if c.category == "control":
        diagnostics = a["tools"]
    if c.category == "archive":
        diagnostics = [{"эталон": c.reference_answer}]
    if c.category == "language":
        diagnostics = [{"рубрика": c.evaluation_rules, "отметки": a["checks"]}]
    return dict(
        challenge=c.challenge_id,
        hash=c.content_hash,
        category=c.category,
        model=t["model"],
        attempt=a["id"],
        prompt=excerpt,
        answer=a["answer"],
        checks=a["checks"],
        failed=failed,
        modes=modes,
        diagnostics=diagnostics,
        error=t["error"],
    )


def source_for(e, cat, target, slot):
    pool = [
        observed(e, t)
        for t in e.s.all("trial")
        if t["round"] == 1
        and t["model"] == target
        and t["category"] == cat
        and t["success"] is False
    ]
    choices = [x for x in pool if x]
    return choices[slot % len(choices)] if choices else None


def linkage(e, c):
    src = c.source_error
    prediction = c.research["design"]["prediction"]
    if src is None:
        return c.target_model is None and prediction is None
    t = next(
        (
            r
            for r in e.s.all("trial")
            if r["final"] == src.get("attempt") and r["round"] == 1
        ),
        None,
    )
    return bool(
        t
        and src == observed(e, t)
        and src["model"] == c.target_model
        and src["category"] == c.category
        and prediction
        and prediction["attempt"] == src["attempt"]
        and prediction["skill"] in src["failed"]
        and prediction["mode"] == src["modes"][prediction["skill"]]
        and prediction["mode"] in c.research["design"]["mechanism"]
        and src["failed"][prediction["skill"]] in c.hypothesis
        and prediction["skill"] in c.research["skills"]
        and prediction["skill"] in c.research["design"]["proposed_checks"]
    )


def outcome(c, a):
    p = c.research["design"]["prediction"]
    if not p:
        return None
    keys = c.research["skills"]
    if a["status"] != "evaluated" or len(a["checks"]) != len(keys):
        return "нет оценки"
    return (
        "механизм наблюдался"
        if not a["checks"][keys.index(p["skill"])]
        and symptom(c, a, p["skill"]) == p["mode"]
        else "механизм не наблюдался"
    )


def prepare(e, rd, i, cat, author, target, seed):
    src = source_for(e, cat, target, i) if rd == 2 else None
    used = [
        sorted(t["research"]["design"]["skills"])
        for t in e.s.all("challenge")
        if t["category"] == cat and t["round_id"] in (1, 2)
    ]
    key = f"R{rd}-{i + 1:02}"
    if rd == 3:
        bp = design.holdout(
            cat, i // 4, seed, live=not e.synthetic or e.cfg.protocol_version == 11
        )
    else:
        job = {
            "зона": cat,
            "проектирование": design.contract(cat, rd),
            "источник": src,
            "занятые сочетания": used,
        }
        if src:
            job["наблюдения аналитика"] = e.s.get("analysis", author)
        ctx = dict(
            role="author",
            model=author,
            category=cat,
            round=rd,
            challenge=key,
            config="design",
            index=i,
            seed=seed,
        )
        rec = e.ask(
            key + "/author",
            ctx,
            [
                {
                    "role": "system",
                    "content": "Спроектируйте испытание. Верните JSON по контракту. Каждое предположение об ошибке должно опираться на указанный провал проверки.",
                },
                {"role": "user", "content": dump(job)},
            ],
        )
        try:
            bp = design.Design.model_validate(rec["structured"])
            c = design.compile_task(
                e.state["id"],
                rd,
                i,
                cat,
                author,
                target,
                seed,
                bp,
                e.cfg.archive_records,
                src,
            )
        except (ValueError, KeyError, TypeError):
            # Rejected placeholder preserves the slot and original call for manual revision.
            bp = design.specimen(cat, rd, i, seed, src)
            c = design.compile_task(
                e.state["id"],
                rd,
                i,
                cat,
                author,
                target,
                seed,
                bp,
                e.cfg.archive_records,
                src,
            )
            e.save_draft(c, "author_contract")
            return
        e.save_draft(c)
        return
    e.save_draft(
        design.compile_task(
            "phase11-transfer"
            if e.cfg.protocol_version == 11 and rd == 3
            else e.state["id"],
            rd,
            i,
            cat,
            author,
            target,
            seed,
            bp,
            e.cfg.archive_records,
            src,
        )
    )


def pilot_archive_count(cfg):
    return min(480, cfg.archive_records)


def pilot_tasks(run, cfg):
    return [
        design.compile_task(
            run,
            0,
            i,
            cat,
            "Независимый пилот",
            None,
            cfg.seed + 7000 + i,
            design.specimen(cat, 0, i, cfg.seed + 7000 + i),
            pilot_archive_count(cfg),
        )
        for i, cat in enumerate(CATEGORIES * 2)
    ]


def prepare_pilot(s, cfg):
    tasks = pilot_tasks(s.path.name, cfg)
    for c in tasks:
        checks = design.validate(c, cfg.tool_limit)
        if not all(checks.values()):
            raise ValueError("Невалидный независимый пилот: " + c.category)
        c.validation_report = checks
        c.content_hash = c.checksum()
        c.validation_status = "approved"
    with s.atomic():
        for c in tasks:
            s.put("pilot_task", c.challenge_id, c.model_dump())
        manifest = {c.challenge_id: c.content_hash for c in tasks}
        s.put("meta", "pilot_manifest", {"tasks": manifest, "sha256": digest(manifest)})
        s.event("PILOT_FROZEN", sha256=digest(manifest))


def pilot(e):
    manifest = e.s.get("meta", "pilot_manifest")
    tasks = [Challenge.model_validate(x) for x in e.s.all("pilot_task")]
    if (
        not manifest
        or {c.challenge_id: c.checksum() for c in tasks} != manifest["tasks"]
        or digest(manifest["tasks"]) != manifest["sha256"]
    ):
        raise ValueError("Нарушена фиксация пилота")
    for ix, m in enumerate(e.names):
        # Same design probe for each participant; no pilot material is used in model selection.
        ctx = dict(
            role="author",
            model=m,
            category="code",
            round=0,
            challenge="pilot-author",
            config=f"probe-{ix}",
            index=ix,
            seed=e.cfg.seed,
        )
        request = {
            "зона": "code",
            "проектирование": design.contract("code", 1),
            "источник": None,
            "занятые сочетания": [],
        }
        rec = e.ask(
            f"pilot-author/{ix}",
            ctx,
            [
                {"role": "system", "content": "Верните авторский проект по контракту."},
                {"role": "user", "content": dump(request)},
            ],
        )
        valid = False
        if not rec["error"]:
            try:
                proposed = design.Design.model_validate(rec["structured"])
                candidate = design.compile_task(
                    e.state["id"],
                    1,
                    0,
                    "code",
                    m,
                    None,
                    e.cfg.seed,
                    proposed,
                    e.cfg.archive_records,
                )
                valid = all(design.validate(candidate, e.cfg.tool_limit).values())
            except (ValueError, TypeError, KeyError):
                pass
        e.s.put("pilot_author", m, {"model": m, "valid": valid, "request": rec["id"]})
        for c in tasks:
            e.respond("solver", m, c, f"solo-{ix + 1}")
    e.ballot_gate()
    summary = pilot_readout(e)
    e.s.put("meta", "pilot_readout", summary)
    if not summary["compatible"]:
        raise ValueError("Пилот требует разбора совместимости, оценок или списаний")
    return True


def pilot_readout(e):
    tasks = e.s.all("pilot_task")
    answers = e.s.all("answer")
    calls = [x for x in e.s.all("call") if x["round"] == 0]
    ledger = {r["id"]: r for r in e.s.ledger()}
    groups = {}
    for c in tasks:
        rs = [x for x in answers if x["challenge"] == c["challenge_id"]]
        scores = {x["model"]: x["score"] for x in rs}
        groups[c["challenge_id"]] = {
            "category": c["category"],
            "sample": c["challenge_id"],
            "structural_level": c["difficulty"],
            "criteria": c["evaluation_rules"],
            "scores": scores,
            "observed_spread": max(scores.values()) - min(scores.values())
            if len(scores) == 3 and None not in scores.values()
            else None,
        }
    billed = bool(calls) and all(
        r["actual"] is not None
        and ledger.get(r["id"], {}).get("actual") == r["actual"]
        and ledger[r["id"]]["status"] == "settled"
        for r in calls
    )
    measured = bool(calls) and all(
        all(type(r[k]) is int and r[k] >= 0 for k in ("input_tokens", "output_tokens"))
        for r in calls
    )
    billed = billed and set(ledger) == {r["id"] for r in calls}
    structured = bool(calls) and all(not x["error"] for x in calls)
    tools = [x for x in answers if x["challenge"] in ("R0-04", "R0-08")]
    func = len(tools) == 6 and all(
        any(t["result"].get("ids") for t in x["tools"]) for x in tools
    )
    authors = e.s.all("pilot_author")
    compatible = (
        billed
        and structured
        and measured
        and func
        and len(authors) == 3
        and all(x["valid"] for x in authors)
        and all(g["observed_spread"] is not None for g in groups.values())
    )
    usage = [
        {
            k: r[k]
            for k in (
                "id",
                "model",
                "role",
                "category",
                "input_tokens",
                "output_tokens",
                "reasoning_tokens",
                "actual",
            )
        }
        for r in calls
    ]
    return dict(
        usage=usage,
        compatible=compatible,
        billing_reconciled=billed,
        usage_observed=measured,
        structured=structured,
        function_calling=func,
        authors=authors,
        by_sample=groups,
        by_category={
            cat: {
                c["structural_level"]: c["scores"]
                for c in groups.values()
                if c["category"] == cat
            }
            for cat in CATEGORIES
        },
        limitation="В каждой зоне одна пара Intermediate/Advanced. Разброс и парные изменения описывают только эти примеры.",
    )


def export_quality(s, d):
    from collections import Counter
    from ..engine import estimate, Engine
    from .figures import attack

    e = Engine(s)
    tasks = s.all("challenge")
    chains = []
    for c in tasks:
        if c["round_id"] != 2 or (
            e.cfg.protocol_version == 11 and c["validation_status"] != "approved"
        ):
            continue
        src = c["source_error"]
        prediction = c["research"]["design"]["prediction"]
        chains.append(
            {
                "challenge": c["challenge_id"],
                "kind": c["research"]["split"],
                "target": c["target_model"],
                "source_attempt": src["attempt"] if src else None,
                "prediction": prediction,
                "chain": attack(c, d["trials"]) if prediction else [],
                "source": src,
            }
        )
    sections = [
        "# Примеры из замороженной выборки",
        "Приведено по одному финальному заданию каждой зоны. Для архива показаны документы дела. Полный корпус, эталоны и проверки доступны по идентификатору в challenges.json.",
    ]
    for cat in CATEGORIES:
        c = next(t for t in tasks if t["category"] == cat and t["round_id"] == 3)
        art = c["input_artifacts"].copy()
        if cat == "archive":
            art["архив"] = "\n".join(
                q for q in art["архив"].splitlines() if q.startswith("{")
            )
        import json

        sections.extend(
            [
                "## " + d["labels"][cat] + " · " + c["challenge_id"],
                c["public_prompt"],
                "```json\n" + json.dumps(art, ensure_ascii=False, indent=2) + "\n```",
                "Проверяемые критерии\n\n"
                + "\n".join("- " + r for r in c["evaluation_rules"]),
                "Структурный уровень — " + c["difficulty"] + ".",
                "Эталон\n\n```\n" + c["reference_answer"] + "\n```",
            ]
        )
    return {
        "examples_markdown": "\n\n".join(sections) + "\n",
        "attack-chains": chains,
        "research-design": {
            "difficulty": dict(Counter(c["difficulty"] for c in tasks)),
            "split": dict(Counter(c["research"]["split"] for c in tasks)),
            "pilot": s.get("meta", "pilot_readout"),
            "matched_self": {r["category"]: r["models"][0] for r in s.all("roles")},
            "forecast": {
                str(n * 4): estimate(
                    e.cfg, 4, n, [r for r in s.all("call") if r["round"] == 0]
                )
                for n in ((2,) if e.cfg.protocol_version == 11 else (2, 3))
            },
        },
    }
