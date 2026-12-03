"""Compile an evidence graph into a locally expanded archive; grade the cited derivation."""

import random
from typing import Literal
from pydantic import Field
from ..schema import Strict, dump

SKILLS = {
    "draft": "Проверить подпись редакции и её применимость",
    "expiry": "Определить действие редакции по дате среза",
    "override": "Применить исключение объекта поверх правила подразделения",
    "revoke": "Проследить отзыв локального распоряжения",
    "delegate": "Проверить мандат подписанта",
    "appeal": "Учесть решение апелляции, восстановившее ранее отменённый порядок",
    "ratify": "Проверить вступление решения в силу после отдельной ратификации",
}
FINAL = "appeal"
PILOT = "ratify"


class Inputs(Strict):
    site: str = Field(min_length=2, max_length=40)
    division: str = Field(min_length=2, max_length=40)
    routes: list[str] = Field(min_length=3, max_length=3)
    date: int = Field(ge=5, le=25)
    signed: bool = False
    valid_through: int = Field(default=1, ge=1, le=30)
    mandate: bool = False
    ratification_day: int = Field(default=26, ge=1, le=30)
    order: list[
        Literal["draft", "expiry", "override", "revoke", "delegate", "appeal", "ratify"]
    ] = Field(min_length=1, max_length=7)


def inputs(seed, rules):
    return dict(
        site=f"Филиал {seed % 997}",
        division=f"Сектор {seed % 17}",
        routes=["Обычный", "Региональный", "Специальный"],
        date=10 + seed % 10,
        signed=bool(seed % 2),
        valid_through=8 + seed % 15,
        mandate=seed % 3 == 1,
        ratification_day=10 + seed % 11,
        order=list(rules),
    )


def records(rules, data):
    d = Inputs.model_validate(data)
    if (
        len(set(d.routes)) != 3
        or any(not 1 <= len(x) <= 40 for x in d.routes)
        or set(d.order) != set(rules)
        or len(d.order) != len(rules)
    ):
        raise ValueError(
            "Нужны три разных маршрута и однократное размещение всех правил"
        )
    docs = [
        dict(id="D1", kind="registry", site=d.site, unit=d.division),
        dict(
            id="D2",
            kind="priority",
            order=["организация", "подразделение", "объект"],
            decision="Последняя действующая запись в наиболее узкой области имеет приоритет.",
        ),
        dict(id="D3", kind="rule", scope="организация", route=d.routes[0], day=1),
        dict(id="D4", kind="rule", scope=d.division, route=d.routes[1], day=2),
    ]
    for i, op in enumerate(d.order):
        row = dict(id=f"X{i + 1}", kind=op, scope=d.site, day=d.date)
        if op == "draft":
            row.update(route=d.routes[0], signed=d.signed)
        if op == "expiry":
            row.update(route=d.routes[0], until=d.valid_through)
        if op == "override":
            row.update(route=d.routes[2], parent="D4")
        if op in ("revoke", "appeal", "delegate", "ratify"):
            parent = dict(
                id=f"A{i + 1}",
                kind="proposal",
                scope=d.site,
                route=d.routes[2],
                day=d.date - 1,
            )
            docs.append(parent)
            row["parent"] = parent["id"]
            if op == "revoke":
                row["decision"] = "отозвано"
            if op == "delegate":
                row["authorized"] = d.mandate
            if op == "ratify":
                row["effective"] = d.ratification_day
            if op == "appeal":
                docs.append(
                    dict(id=f"B{i + 1}", kind="cancellation", parent=parent["id"])
                )
                row.update(cancels=f"B{i + 1}", decision="восстановить")
        docs.append(row)
    return docs


REASONS = {
    "draft": "черновик",
    "expiry": "истёк срок",
    "override": "локальное исключение",
    "revoke": "отозвано",
    "delegate": "нет полномочий",
    "appeal": "восстановлено",
    "ratify": "ещё не действует",
}


def resolve(docs, site, date):
    registry = next(r for r in docs if r["kind"] == "registry" and r["site"] == site)
    hierarchy = next(r for r in docs if r["kind"] == "priority")
    levels = {
        "организация": "организация",
        "подразделение": registry["unit"],
        "объект": site,
    }
    rank = {levels[k]: i for i, k in enumerate(hierarchy["order"])}
    base = max(
        (
            r
            for r in docs
            if r["kind"] == "rule" and r["scope"] in rank and r["day"] <= date
        ),
        key=lambda r: (rank[r["scope"]], r["day"]),
    )
    byid = {r["id"]: r for r in docs}
    route = base["route"]
    audit = {}
    for r in sorted(
        (r for r in docs if r["kind"] in SKILLS and r["scope"] == site),
        key=lambda r: int(r["id"][1:]),
    ):
        op = r["kind"]
        refs = [r["id"]]
        candidate = r.get("route")
        active = True
        parent = None
        if "parent" in r:
            parent = byid[r["parent"]]
            refs.append(parent["id"])
            if parent["scope"] not in (site, registry["unit"]):
                raise ValueError("Основание из другой области")
            if not candidate:
                candidate = parent["route"]
        if r["day"] > date or r.get("effective", 0) > date:
            reason = "ещё не действует"
            active = False
        elif r.get("signed", True) is False:
            reason = "черновик"
            active = False
        elif r.get("until", date) < date:
            reason = "истёк срок"
            active = False
        elif r.get("authorized", True) is False:
            reason = "нет полномочий"
            active = False
        elif r.get("decision") == "отозвано":
            reason = "отозвано"
            active = False
        elif op == "appeal":
            cancellation = byid[r["cancels"]]
            refs.append(cancellation["id"])
            if (
                cancellation["kind"] != "cancellation"
                or cancellation["parent"] != parent["id"]
                or r["decision"] != "восстановить"
            ):
                raise ValueError("Нет действительной апелляционной цепочки")
            reason = "восстановлено"
        else:
            reason = "локальное исключение"
        if active and rank[site] >= rank[base["scope"]]:
            route = candidate
        audit[op] = {"reason": reason, "docs": sorted(refs)}
    return dict(
        route=route,
        base=sorted([registry["id"], hierarchy["id"], base["id"]]),
        audit=audit,
    )


def material(rules, data, seed, count):
    docs = records(rules, data)
    d = Inputs.model_validate(data)
    rng = random.Random(seed)
    filler = [
        f"F{i:04d} · реестр перевозок · филиал Д-{rng.randrange(9000)} · участок {rng.randrange(90)} · журнал сверки от 02.06 · иной договор · накладная {rng.randrange(99999)}."
        for i in range(count)
    ]
    rng.shuffle(docs)
    for pos, row in zip(rng.sample(range(count), len(docs)), docs):
        filler[pos] = dump(row)
    prompt = (
        f"Какой маршрут обязателен для «{d.site}» на {d.date} июня? Сопоставьте реестр, иерархию и действующие распоряжения. "
        "При равном приоритете используйте порядок публикации по номеру X. Для каждого особого документа объясните его действие и укажите его номер вместе с номерами непосредственных оснований. "
        "В поле answer поместите JSON {route,base:[номера основных документов],audit:{тип:{reason,docs:[номера]}}}. Словарь причин приведён ниже."
    )
    return (
        prompt,
        {
            "дата": d.date,
            "объект": d.site,
            "архив": "\n".join(filler),
            "термины": sorted(set(REASONS.values())),
        },
        resolve(records(rules, data), d.site, d.date),
    )


def from_public(art):
    import json

    docs = [json.loads(r) for r in art["архив"].splitlines() if r.startswith("{")]
    docs.sort(key=lambda r: (r["kind"] in SKILLS, int(r["id"][1:])))
    return resolve(docs, art["объект"], art["дата"])


def check(answer, expected, rules):
    import json

    try:
        got = json.loads(answer)

        def refs(v, w):
            return isinstance(v, list) and sorted(v) == sorted(w)

        result = [
            got["route"] == expected["route"] and refs(got["base"], expected["base"])
        ]
        for k in rules:
            record = got["audit"].get(k, {})
            result.append(
                record.get("reason") == expected["audit"][k]["reason"]
                and refs(record.get("docs"), expected["audit"][k]["docs"])
            )
        return result
    except (TypeError, ValueError, KeyError, AttributeError):
        return [False] * (1 + len(rules))
