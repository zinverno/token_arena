import json
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import httpx
import pytest

from token_arena.analytics import atlas, economics
from token_arena.budget import BudgetStop
from token_arena.engine import Engine, Gate, create
from token_arena.export import export
from token_arena.providers import MockProvider
from token_arena.research import design
from token_arena.research import main_study as study
from token_arena.research.main_cost import estimate
from token_arena.schema import CATEGORIES, config, dump
from token_arena.views import calls

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def cfg11():
    return config(ROOT / "configs/phase11.json")


@pytest.mark.parametrize("cat", CATEGORIES)
def test_author_builds_witness_only(cat):
    obj = json.loads((ROOT / "evidence/phase11/author-examples.json").read_bytes())[cat]
    obj["mechanism"] += " Подробное описание граничных условий." * 22
    project = study.Project.model_validate(obj)
    task = study.compile_project("test", 1, 0, cat, "Автор", None, 1, project, 720)
    assert all(design.validate(task, 7).values())
    assert (
        task.reference_answer
        and project.mechanism == task.research["design"]["mechanism"]
    )
    assert "reference_solution" not in obj and "proposed_checks" not in obj
    with pytest.raises(ValueError, match="expected_behavior"):
        study.compile_project(
            "test",
            1,
            0,
            cat,
            "Автор",
            None,
            1,
            project.model_copy(update={"expected_behavior": {}}),
            720,
        )


@pytest.mark.parametrize(
    "failure,category,expected_calls",
    [
        ("transport", "api_error", 1),
        ("envelope", "api_error", 1),
        ("length", "truncated", 2),
        ("json", "format_error", 2),
        ("structure", "invalid_structure", 2),
        ("witness", "invalid_content", 2),
    ],
)
def test_author_failures(failure, category, expected_calls, cfg11, tmp_path):
    e = Engine(create(tmp_path / "mock", cfg11))

    class Fault(MockProvider):
        def complete(self, payload, context):
            reply = super().complete(payload, context)
            choice = reply.raw["choices"][0]
            if failure == "transport":
                reply.error = "ReadTimeout"
            elif failure == "envelope":
                reply.raw.pop("choices")
            elif failure == "length":
                choice["finish_reason"] = "length"
            elif failure == "json":
                choice["message"]["content"] = "{"
            elif failure == "structure":
                choice["message"]["content"] = "[]"
            else:
                bp = json.loads(choice["message"]["content"])
                bp["expected_behavior"] = {}
                choice["message"]["content"] = dump(bp)
            return reply

    e.provider = Fault()
    for _ in range(2):
        study.author_slot(e, 1, 0, "code", e.names[0], None, 42)
    assert len(e.s.all("call")) == expected_calls
    slot = e.s.get("author_slot", "R1-01")
    assert (
        slot["closed"]
        and [a["outcome"] for a in slot["attempts"]] == [category] * expected_calls
    )
    assert not e.tasks(1)
    if expected_calls == 2:
        repaired = e.s.get("call", "R1-01/repair")["request"]["messages"]
        assert repaired[:2] == e.s.get("call", "R1-01/author")["request"]["messages"]
        assert slot["attempts"][0]["diagnostic"] in repaired[-1]["content"]


def test_end_to_end_wave_coverage_and_shared_drafts(cfg11, tmp_path):
    e = Engine(create(tmp_path / "mock", cfg11))

    class Mixed(MockProvider):
        def complete(self, payload, context):
            reply = super().complete(payload, context)
            if context["role"] == "author" and (
                context["challenge"] == "R1-01"
                or context["challenge"] == "R1-02"
                and len(payload["messages"]) == 2
            ):
                reply.raw["choices"][0]["message"]["content"] = "{}"
            return reply

    e.provider = Mixed()
    with pytest.raises(Gate, match="Контрольная точка"):
        e.run()
    before = calls(e.s)
    with pytest.raises(Gate, match="граница этапа уже пройдена"):
        e.run(until="review1")
    original = e.s.get("meta", "wave_ids")
    e.s.put("meta", "wave_ids", original[::-1])
    with pytest.raises(Gate, match="Изменились зафиксированные задания"):
        e.run()
    e.s.put("meta", "wave_ids", original)
    snapshot = e.s.get("meta", "wave_checkpoint")
    assert snapshot["ready"] and snapshot["trials"] == 12
    assert snapshot["tasks"] == ["R1-05", "R1-06", "R1-11", "R1-04"]
    assert (
        len(e.s.get("freeze", "1")["tasks"]) == 11
        and len(e.s.get("freeze", "3")["tasks"]) == 8
    )
    assert e.s.get("freeze", "3")["tasks"] == study.lock()["holdout"]
    for m in e.names:
        assert {r["challenge"] for r in e.s.all("trial") if r["model"] == m} == set(
            snapshot["tasks"]
        )
    with pytest.raises(Gate, match="Контрольная точка"):
        e.run()
    assert calls(e.s) == before
    cov = study.coverage(e)[e.names[0]]["rounds"]["1"]
    assert cov == {
        "planned": 4,
        "proposed": 4,
        "repaired": 1,
        "correction_attempts": 2,
        "rejected": 1,
        "accepted": 3,
    }
    study.release_wave(e)
    e.run()
    trials = e.s.all("trial")
    assert (
        e.state["stage"] == "done" and len([r for r in trials if r["round"] == 3]) == 48
    )
    assert all(r["challenge"] != "R1-01" for r in trials)
    assert atlas(e.names, trials, round_id=1)["w"][e.names[0]][e.names[0]]["d"] == 3
    for task in e.tasks(3):
        triple = {r["config"]: r for r in trials if r["challenge"] == task.challenge_id}
        assert triple["self"]["initial"] == triple["adaptive"]["initial"]
        assert triple["fixed"]["initial"] == triple["solo-1"]["initial"]
        if task.category == "control":
            first = e.s.get("answer", triple["self"]["final"])
            second = e.s.get("answer", triple["adaptive"]["final"])
            assert (
                first["id"] != second["id"]
                and first["initial_state"] == second["initial_state"]
            )
    all_calls = calls(e.s)
    assert not [
        r
        for r in all_calls
        if r["role"] == "solver" and r["config"] in ("fixed", "self", "adaptive")
    ]
    econ = economics(trials, all_calls)
    for name in ("self", "adaptive", "fixed"):
        rows = [r for r in trials if r["config"] == name]
        pairs = {(r["challenge"], r["initial_config"]) for r in rows}
        cost = sum(
            Decimal(r["actual"])
            for r in all_calls
            if r["round"] == 3
            and (r["config"] == name or (r["challenge"], r["config"]) in pairs)
        )
        assert Decimal(econ[name]["cost"]) == cost
    path = export(e.s, tmp_path / "export")
    assert (path / "author-slots.json").exists() and "Покрытие" in (
        path / "REPORT.md"
    ).read_text()
    assert len(e.s.all("author_slot")) == 24


@pytest.mark.parametrize("model_index", [0, 1, 2])
def test_real_adapter_main_finance_without_network(
    cfg11, tmp_path, monkeypatch, model_index
):
    monkeypatch.setenv("PROXYAPI_KEY", "offline-fixture")
    m = cfg11.models[model_index]
    rid = str(UUID(int=1))
    cost = (100 * m.input + 50 * m.output) / 1000000
    seen = []

    def handler(req):
        seen.append(req.method)
        if req.method == "POST":
            p = json.loads(req.content)
            specific = (
                {"thinking_budget": 1024}
                if model_index == 2
                else {"reasoning_effort": "low"}
            )
            assert set(p) == {
                "model",
                "messages",
                "stream",
                "max_completion_tokens",
                *specific,
            }
            assert (
                all(p[k] == v for k, v in specific.items())
                and p["max_completion_tokens"] == 4096
                and p["stream"] is False
            )
            assert req.extensions["timeout"]["read"] == 420
            return httpx.Response(
                200,
                headers={"x-request-id": rid},
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": '{"answer":"a"}'},
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 50,
                        "cost_rub": str(cost),
                    },
                },
            )
        if str(req.url).endswith("balance"):
            used = cost if "POST" in seen else Decimal(0)
            return httpx.Response(
                200,
                json={
                    "balance": str(2300 - used),
                    "budget": {"used": str(used), "limit": "2300"},
                },
            )
        return httpx.Response(
            200,
            json={
                "id": rid,
                "model": m.id,
                "cost_rub": str(cost),
                "usage": {"input_tokens": 100, "output_tokens": 50},
            },
        )

    e = Engine(
        create(tmp_path / "live-fixture", cfg11, synthetic=False),
        paid=True,
        transport=httpx.MockTransport(handler),
    )
    ctx = {
        "model": m.name,
        "round": 1,
        "role": "solver",
        "category": "archive",
        "challenge": "R1-02",
        "config": "solo",
    }
    for _ in range(2):
        e.ask("once", ctx, [{"role": "user", "content": "offline"}])
    assert seen == ["GET", "POST", "GET", "GET"]
    assert (
        Decimal(e.s.ledger()[0]["actual"]) == cost
        and e.s.get("receipt", "once/0")["body"]["id"] == rid
    )


def test_unknown_charge_blocks_resume(cfg11, tmp_path, monkeypatch):
    monkeypatch.setenv("PROXYAPI_KEY", "offline-fixture")
    posts = []

    def handler(req):
        if req.method == "GET":
            return httpx.Response(
                200, json={"balance": "2300", "budget": {"used": "0", "limit": "2300"}}
            )
        posts.append(1)
        raise httpx.ReadTimeout("fixture")

    e = Engine(
        create(tmp_path / "real-fixture", cfg11, synthetic=False),
        paid=True,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(BudgetStop):
        study.author_slot(e, 1, 0, "code", e.names[0], None, 42)
    with pytest.raises(BudgetStop):
        e.run()
    assert posts == [1] and e.s.ledger()[0]["status"] == "unknown"
    assert e.s.get("author_slot", "R1-01")["attempts"][0]["outcome"] == "api_error"


def test_plan_and_freeze(cfg11):
    study.verify_files(cfg11)
    actual = estimate(cfg11)
    assert actual == json.loads((ROOT / "evidence/phase11/estimate.json").read_bytes())
    for name in ("central", "stress"):
        s = actual[name]
        assert sum(Decimal(v) for v in s["costs"].values()) == Decimal(
            s["act1"]
        ) + Decimal(s["act3"])
    assert actual["stress"]["posts"]["repairs"] == 24
    assert Decimal(actual["act1_all_repairs"]) == Decimal(actual["act1"]) + Decimal(
        actual["central"]["costs"]["repairs"]
    )


def test_veto_before_freeze_and_no_operator_replacement(cfg11, tmp_path):
    e = Engine(create(tmp_path / "mock-review", cfg11, manual=True))
    e.change(stage="author1")
    study.author_slot(e, 1, 0, "code", e.names[0], None, cfg11.seed + 1000)
    first = e.s.get("call", "R1-01/author")["request"]["messages"]
    e.change(stage="review1")
    e.decision("R1-01", False, "Описание расходится с входной историей", "reviewer")
    slot = e.s.get("author_slot", "R1-01")
    assert not slot["closed"]
    study.author_slot(e, 1, 0, "code", e.names[0], None, cfg11.seed + 1000)
    assert e.s.get("call", "R1-01/repair")["request"]["messages"][:2] == first
    e.decision("R1-01", False, "Конфликт по-прежнему не показан", "reviewer")
    study.author_slot(e, 1, 0, "code", e.names[0], None, cfg11.seed + 1000)
    assert len(e.s.all("call")) == 2 and e.s.get("author_slot", "R1-01")["closed"]
    with pytest.raises(ValueError, match="Первая волна невозможна"):
        study.wave_ids([], e.names)


def test_untouched_dedicated_pilot_envelope(cfg11, tmp_path, monkeypatch):
    monkeypatch.setenv("PROXYAPI_KEY", "offline-fixture")

    def handler(req):
        assert req.method == "GET"
        return httpx.Response(
            200,
            json={
                "balance": "45.617097",
                "budget": {"used": "154.382903", "limit": "200"},
            },
        )

    e = Engine(
        create(tmp_path / "key-guard", cfg11, synthetic=False),
        paid=True,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(BudgetStop):
        study.financial_before(e, "test", Decimal(1))
    assert not e.s.ledger()
