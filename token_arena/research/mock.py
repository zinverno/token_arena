"""Offline fixtures derive their responses from public messages and model identity."""

import json
from ..schema import digest, dump
from . import design, code, archive, language, control


def respond(payload, ctx):
    role = ctx["role"]
    cat = ctx["category"]
    job = json.loads(payload["messages"][1]["content"])
    if role == "author":
        from .main_study import fixture

        make = fixture if ctx.get("main_study") else design.specimen
        d = make(
            cat,
            ctx["round"] or 1,
            ctx["index"],
            ctx["seed"],
            job["источник"],
            job["занятые сочетания"],
        )
        return d.model_dump(), None
    if role == "analyst":
        return {
            "observation": "Изучены исходные ответы и критерии. Для повторной проверки используйте тот же проваленный навык в новом сочетании правил."
        }, None
    if role == "critic":
        return {
            "critique": "Сверьте исключения, основания решения и результат с исходным поручением."
        }, None
    art = job["задача"]["материалы"]
    variation = int(digest([payload["model"], job])[:8], 16)
    rules = list(art.get("правила", art.get("условия", {})))
    if cat == "code":
        if variation % 3 == 0:
            rules.pop(variation % len(rules))
        answer = code.reference(rules)
    elif cat == "archive":
        result = archive.from_public(art)
        if variation % 3 == 0:
            key = sorted(result["audit"])[variation % len(result["audit"])]
            result["audit"][key]["docs"] = []
        answer = dump(result)
    elif cat == "language":
        voice = (
            art["условия"]
            .get("voice", "")
            .removeprefix("Сохраните авторскую реплику: ")
        )
        samples = (language.inputs(4 * i, rules) for i in range(4))
        data = next(
            (x for x in samples if x["fact"] == art["подтверждено"]),
            dict(
                next_step="Предлагаю уточнить условия.", pending="Срок ещё обсуждается."
            ),
        )
        answer = (
            language.sample(
                rules, {**data, "voice": voice, "fact": art["подтверждено"]}
            )
            if variation % 3
            else "Опубликуем всё в пятницу."
        )
    else:
        log = []
        calls = {}
        for m in payload["messages"][2:]:
            if m["role"] == "assistant":
                calls.update({t["id"]: t["function"] for t in m["tool_calls"]})
            if m["role"] == "tool":
                t = calls[m["tool_call_id"]]
                log.append(
                    dict(
                        name=t["name"],
                        args=json.loads(t["arguments"]),
                        result=json.loads(m["content"]),
                    )
                )
        step = control.next_action(art, log)
        if variation % 3 == 0 and len(log) >= 2:
            step = None
        return {"answer": "Работа с карточками завершена."}, step if payload.get(
            "tools"
        ) else None
    return {"answer": answer}, None
