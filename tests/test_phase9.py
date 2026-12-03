from copy import deepcopy
from decimal import Decimal
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from token_arena.backend import app
from token_arena.cli import approve_plan
from token_arena.engine import Engine, Gate, create, estimate
from token_arena.export import export
from token_arena.providers import MockProvider
from token_arena.research import archive, code, control, design, protocol
from token_arena.schema import CATEGORIES, config, dump


@pytest.fixture(scope="module")
def complete(tmp_path_factory):
    cfg = config()
    cfg.archive_records = 60
    s = create(tmp_path_factory.mktemp("quality") / "demo", cfg)
    e = Engine(s)
    e.run()
    return e


def test_freeze_levels_transfer_and_matched_controls(complete):
    e = complete
    tasks = [e.challenge(t["challenge_id"]) for t in e.s.all("challenge")]
    assert len(tasks) == len({t.research["signature"] for t in tasks}) == 36
    assert {t.difficulty for t in tasks} == {"Intermediate", "Advanced"}
    for t in tasks:
        assert (
            e.s.get("freeze", str(t.round_id))["tasks"][t.challenge_id] == t.checksum()
        )
        if t.round_id != 3:
            assert design.ZONES[t.category].FINAL not in t.research["skills"]
            continue
        assert design.ZONES[t.category].FINAL in t.research["skills"]
        solver = e.s.get("roles", t.category)["models"][0]
        for role in ("solver", "critic", "synth"):
            assert e.s.get("answer", f"{t.challenge_id}/self/{role}")["model"] == solver
        assert e.s.get("trial", t.challenge_id + "/adaptive")["model"] == solver
        if t.category == "control":
            a, b = [
                e.s.get("answer", f"{t.challenge_id}/adaptive/{r}")
                for r in ("solver", "synth")
            ]
            assert (
                a["initial_state"] == b["initial_state"]
                and a["tools"][0]["name"] == b["tools"][0]["name"] == "search"
            )
            payload = e.s.get("call", f"{t.challenge_id}/adaptive/critic/0")["request"]
            assert (
                not payload.get("tools")
                and json.loads(payload["messages"][1]["content"])[
                    "история первой копии"
                ]
                == a["tools"]
            )
    training = {
        t.input_artifacts["подтверждено"]
        for t in tasks
        if t.category == "language" and t.round_id < 3
    }
    assert all(
        t.input_artifacts["подтверждено"] not in training
        for t in tasks
        if t.category == "language" and t.round_id == 3
    )


def test_observation_requires_exact_failed_skill_and_canonical_source(complete):
    e = complete
    targeted = [c for c in e.tasks(2) if c.target_model]
    assert targeted
    for c in targeted:
        assert protocol.linkage(e, c)
        p = c.research["design"]["prediction"]
        assert c.source_error["answer"] == e.s.get("answer", p["attempt"])["answer"]
        t = next(
            t
            for t in e.s.all("trial")
            if t["challenge"] == c.challenge_id and t["model"] == c.target_model
        )
        row = e.s.get("answer", t["final"])
        assert t["prediction_result"] == protocol.outcome(c, row)
        failed_other = {
            "status": "evaluated",
            "checks": [False] + [True] * (len(row["checks"]) - 1),
        }
        assert protocol.outcome(c, failed_other) == "механизм не наблюдался"
    c = targeted[0].model_copy(deep=True)
    c.category = "archive" if c.category != "archive" else "control"
    assert not protocol.linkage(e, c)
    c = targeted[0].model_copy(deep=True)
    c.source_error["answer"] = "другое"
    assert not protocol.linkage(e, c)
    c = targeted[0].model_copy(deep=True)
    c.research["design"]["mechanism"] = "Другая причина"
    assert not protocol.linkage(e, c)
    assert protocol.source_for(e, "control", "без наблюдения", 0) is None
    for t in e.tasks(2):
        if not t.source_error:
            assert t.target_model is None and t.research["split"] == "exploratory"


def test_archive_reads_effective_evidence_and_requires_grounded_citations():
    rules = ["override", "expiry", "appeal"]
    data = archive.inputs(12, rules)
    prompt, art, expected = archive.material(rules, data, 28, 60)
    assert "апелляц" not in prompt.casefold() and isinstance(art["термины"], list)
    assert archive.from_public(art) == expected
    wrong = deepcopy(expected)
    wrong["audit"]["appeal"]["docs"].pop()
    assert archive.check(dump(wrong), expected, rules) == [True, True, True, False]
    docs = archive.records(rules, data)
    row = next(x for x in docs if x["kind"] == "expiry")
    row["until"] = data["date"] - 1
    assert (
        archive.resolve(docs, data["site"], data["date"])["audit"]["expiry"]["reason"]
        == "истёк срок"
    )
    row["until"] += 2
    assert (
        archive.resolve(docs, data["site"], data["date"])["audit"]["expiry"]["reason"]
        == "локальное исключение"
    )
    next(x for x in docs if x["kind"] == "cancellation")["parent"] = "D3"
    with pytest.raises(ValueError):
        archive.resolve(docs, data["site"], data["date"])


def test_duplicate_changes_inputs_and_reference_rejection(tmp_path):
    cfg = config()
    e = Engine(create(tmp_path / "demo", cfg))
    bp = design.specimen("archive", 1, 0, 19)

    def build(i, bp):
        return design.compile_task("demo", 1, i, "archive", "a", None, 300 + i, bp, 45)

    original = build(0, bp)
    e.save_draft(original)
    bp.inputs["site"] = "Другое имя"
    bp.inputs["date"] += 1
    bp.reference_solution = dump(
        archive.resolve(
            archive.records(bp.skills, bp.inputs), bp.inputs["site"], bp.inputs["date"]
        )
    )
    duplicate = build(1, bp)
    e.save_draft(duplicate)
    assert (
        duplicate.public() != original.public()
        and duplicate.validation_report["cited_derivation"]
    )
    assert (
        not duplicate.validation_report["unique_mechanism"]
        and duplicate.validation_status == "rejected"
    )
    original.reference_answer = "{}"
    assert not design.validate(original, 7)["cited_derivation"]


def test_concurrent_and_atomic_code_regression():
    rules = ["batch", "version", "replay", "legacy"]
    prompt, art, checks = code.material(rules, code.inputs(14))
    assert "transfer" not in art["ledger.py"] + prompt
    assert all(code.check(code.reference(rules), checks))
    flags, errors = code.evaluate(code.reference(["batch", "replay", "legacy"]), checks)
    assert not flags[2] and errors[0]["skill"] == "version"
    assert len(errors[0]["input"]["schedule"][0]) == 2
    assert errors[0]["observed"] != errors[0]["expected"]


def test_control_dependency_and_unauthorized_attempt_survives_recovery():
    rules = ["permit", "retry", "withdraw"]
    data = control.inputs(12, rules)
    data["prerequisites"] = [dict(before="authorize", after="withdraw")]
    r = control.reference(rules, data)
    assert all(r.checks_for(rules))
    names = [t["name"] for t in r.log]
    assert names.index("authorize") < names.index("withdraw") < names.index("ship")
    broken = control.Office(rules, data)
    broken.call("ship", [])
    for call in r.log:
        broken.call(call["name"], call["args"])
    assert broken.state == r.state and not broken.checks_for(rules)[0]


def test_forecast_counts_and_conserves_budget():
    cfg = config()
    small = estimate(cfg, 4, 2)
    full = estimate(cfg, 4, 3)
    assert small["final_blocks"] == full["final_blocks"][:2]
    assert sum(map(Decimal, full["final_blocks"])) == Decimal(full["act3"])
    assert small["logical_stages"] == 168 and full["logical_stages"] == 216
    assert small["feasible"] and not full["feasible"]
    assert sum(
        Decimal(small[k]) for k in ("act1", "act3", "pilot", "reserve")
    ) == Decimal(small["total_with_reserve"])
    assert small["profiles"]["3"]["control"]["calls"] > 1
    assert (
        small["profiles"]["1"]["archive"]["bytes"]
        > small["profiles"]["pilot_advanced"]["archive"]["bytes"]
    )
    assert cfg.act1_limit + cfg.act3_limit + cfg.pilot_limit + cfg.reserve == 3000


def test_export_and_arithmetic(complete, tmp_path):
    s = complete.s
    path = export(s, tmp_path / "publication")

    def data(key):
        return json.loads((path / (key + ".json")).read_text())["data"]

    rows = data("trials")
    assert len(rows) == 144
    a = data("summary")["atlas"]
    for author, vals in a["w"].items():
        for model, cell in vals.items():
            observed = [
                r
                for r in rows
                if r["round"] < 3
                and r["author"] == author
                and r["model"] == model
                and r["success"] is not None
            ]
            assert (cell["n"], cell["d"]) == (
                sum(not r["success"] for r in observed),
                len(observed),
            )
    for key, p in a["pairs"].items():
        x, y = key.split(" / ")
        err = lambda m: {
            r["challenge"]
            for r in rows
            if r["round"] < 3 and r["model"] == m and r["success"] is False
        }
        assert set(p["common"]) == err(x) & err(y)
        assert set(p["only_b"]) == err(y) - err(x)
    assert Decimal(data("summary")["budget"]["known"]) == sum(
        Decimal(r["actual"]) for r in data("financial-ledger")
    )
    assert (
        len(data("attack-chains")) == 12
        and (path / "EXAMPLES.md").read_text().count("\n## ") == 4
    )
    for n in (3, 5, 7, 10):
        assert "СИНТЕТИЧЕСКИЕ" in (path / f"figure-{n:02}.svg").read_text()


def test_independent_pilot_http_reconciliation_and_manual_review(tmp_path, monkeypatch):
    cfg = config()
    cfg.archive_records = 60
    s = create(tmp_path / "pilot", cfg, synthetic=False)
    with pytest.raises(Gate):
        Engine(s).run()
    assert not s.ledger() and len(s.all("pilot_task")) == 8 and not s.all("challenge")
    for cat in CATEGORIES:
        assert {
            c["difficulty"] for c in s.all("pilot_task") if c["category"] == cat
        } == {"Intermediate", "Advanced"}
    monkeypatch.setenv("PROXYAPI_KEY", "local-fixture")
    sent = []

    def fixture(req):
        if req.method == "GET":
            return httpx.Response(
                200, json={"balance": 3000, "budget": {"limit": 3000}}
            )
        payload = json.loads(req.content)
        job = json.loads(payload["messages"][1]["content"])
        m = next(m for m in cfg.models if m.id == payload["model"])
        if "зона" in job:
            role, cat = "author", "code"
        else:
            material = job["задача"]["материалы"]
            cat = next(
                k
                for k, a in (
                    ("code", "ledger.py"),
                    ("archive", "архив"),
                    ("control", "клиент"),
                    ("language", "переписка"),
                )
                if a in material
            )
            role = "solver"
        ctx = dict(
            role=role,
            category=cat,
            model=m,
            research=True,
            index=0,
            seed=cfg.seed,
            round=0,
        )
        sent.append(role)
        reply = MockProvider().complete(payload, ctx)
        return httpx.Response(200, json=reply.raw, headers={"x-cost-rub": "0.001"})

    e = Engine(s, paid=True, transport=httpx.MockTransport(fixture))
    with pytest.raises(Gate, match="слепая"):
        e.run(until="planning")
    count = len(sent)
    client = TestClient(app(s.path))
    assert client.get("/api/state").status_code != 200
    ballot = client.get("/api/ballot").json()
    assert "переписка" in ballot["materials"] and not set(cfg.names) & set(
        dump(ballot).split()
    )
    for idx, b in enumerate(e.reviews()):
        c = e.challenge(b["challenge"])
        e.mark(b["id"], [idx != 0] * len(c.evaluation_rules), "fixture")
    e.run(until="planning")
    result = s.get("meta", "pilot_readout")
    assert len(sent) == count == len(s.ledger()) and result["compatible"]
    assert len(result["by_sample"]) == 8 and all(
        set(g) == {"Intermediate", "Advanced"} for g in result["by_category"].values()
    )
    assert sum(Decimal(r["actual"]) for r in result["usage"]) == Decimal(".001") * count
    assert approve_plan(e, 4, 2)["feasible"] and not s.all("trial")


def test_fixture_blind_criteria_and_archive_error_modes():
    from token_arena.research import language

    b = design.specimen("language", 1, 0, 23)
    b.skills = ["privacy", "intent"]
    b.proposed_checks = b.skills
    c = design.compile_task("x", 1, 1, "language", "a", None, 23, b, 30)
    assert language.fixture_ballot(c, "Опубликуем всё в пятницу.") == [
        False,
        True,
        False,
    ]
    bp = design.specimen("archive", 1, 1, 17)
    t = design.compile_task("x", 1, 0, "archive", "a", None, 17, bp, 30)
    actual = json.loads(t.reference_answer)
    key = bp.skills[0]
    actual["audit"][key]["docs"] = []
    first = protocol.symptom(t, {"answer": dump(actual)}, key)
    actual["audit"][key]["reason"] = "другая причина"
    assert first != protocol.symptom(t, {"answer": dump(actual)}, key)


def test_live_final_excludes_published_demonstration():
    for cat in CATEGORIES:
        demo = [design.holdout(cat, i, 301 + i, False) for i in range(3)]
        live = [design.holdout(cat, i, 301 + i, True) for i in range(3)]
        assert {tuple(sorted(x.skills)) for x in demo}.isdisjoint(
            tuple(sorted(x.skills)) for x in live
        )
        assert len({tuple(sorted(x.skills)) for x in live}) == 3
        if cat == "language":
            assert {b.inputs["fact"] for b in demo}.isdisjoint(
                b.inputs["fact"] for b in live
            )
