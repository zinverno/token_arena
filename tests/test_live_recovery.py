import json
from decimal import Decimal

import httpx
import pytest

from token_arena.budget import BudgetStop
from token_arena.live_recovery import (
    close_stopped_slot,
    execute,
    frozen,
    replay_witness,
)
from token_arena.providers import ProxyAPI
from token_arena.research import code, design
from token_arena.storage import Store


@pytest.mark.parametrize(
    "failure,count,final",
    [
        (None, 6, False),
        ("invalid_author", 1, False),
        ("length", 1, False),
        ("timeout", 1, False),
        ("billing_mismatch", 1, False),
        ("invalid_solver", 6, False),
        ("invalid_author", 6, True),
        ("length", 6, True),
        ("empty", 6, True),
        ("malformed", 6, True),
        ("invalid_solver", 6, True),
        ("delayed_balance", 6, True),
        ("billing_mismatch", 1, True),
        ("unsafe_output", 1, True),
        ("timeout", 1, True),
    ],
)
def test_frozen_control(tmp_path, monkeypatch, failure, count, final):
    plan, oracle, cfg = frozen(final)
    monkeypatch.setattr("token_arena.live_recovery.sleep", lambda _: None)
    pending_reads = 0
    store = Store(tmp_path / "control", create=True)
    monkeypatch.setenv("PROXYAPI_KEY", "test-only")
    slots = []
    late_receipt = False
    cases = {c["id"]: c for c in plan["cases"]}
    project = design.specimen("code", 1, 0, plan["seed"]).model_dump()
    skills = ["replay", "legacy"]
    history = [
        code.event("credit", [-100]),
        code.event("credit", [2]),
        code.event("credit", [2]),
    ]
    project.update(
        skills=skills,
        proposed_checks=skills,
        inputs={"balance": 5, "events": history},
        reference_solution=code.reference(skills),
    )
    rid = "00000000-0000-4000-8000-000000000001"
    cost = Decimal("0.12")

    def handle(req):
        nonlocal pending_reads
        if req.method == "POST":
            idx = len(slots)
            row = plan["schedule"][idx]
            case = cases[row["probe"]]
            body = json.loads(req.content)
            wire = dict(plan["wire_parameters"])
            if final and row["model"].startswith("qwen/"):
                del wire["reasoning_effort"]
                wire["thinking_budget"] = 1024
            assert body == dict(model=row["model"], messages=case["messages"], **wire)
            assert pending_reads == 0
            pending_reads = 8 if failure == "delayed_balance" else 0
            assert req.extensions["timeout"] == plan["timeout_seconds"]
            assert (
                len(store.ledger()) == idx + 1
                and store.ledger()[-1]["status"] == "reserved"
            )
            assert len(store.all("receipt")) == idx
            slots.append(row)
            if failure == "timeout":
                raise httpx.ReadTimeout("fixture")
            content = (
                project
                if case["role"] == "author"
                else {"answer": oracle.reference_answer}
            )
            if failure == "invalid_author":
                content = dict(project, inputs={"balance": 5, "events": history[:2]})
            if failure == "invalid_solver" and case["role"] == "solver":
                content = {"other": ""}
            return httpx.Response(
                200,
                headers={"x-request-id": rid, "x-cost-rub": str(cost)},
                json={
                    "choices": [
                        {
                            "finish_reason": "length"
                            if failure == "length"
                            else "stop",
                            "message": {
                                "content": ""
                                if failure == "empty"
                                else "{"
                                if failure == "malformed"
                                else json.dumps(content)
                            },
                        }
                    ],
                    "usage": {
                        "completion_tokens": 4107 if failure == "unsafe_output" else 100
                    },
                },
            )
        if req.url.path == "/proxyapi/balance":
            used = (
                Decimal(plan["opening_account"]["confirmed_total"]) + len(slots) * cost
            )
            if pending_reads:
                pending_reads -= 1
                used -= cost
            return httpx.Response(
                200,
                json={
                    "balance": str(200 - used + Decimal("0.00000000000001")),
                    "budget": {"limit": 200, "used": str(used)},
                },
            )
        assert req.url.path == "/proxyapi/requests/" + rid
        return httpx.Response(
            200,
            json={
                "id": rid,
                "model": slots[-1]["model"],
                "cost_rub": "1"
                if failure == "billing_mismatch" and not late_receipt
                else str(cost),
            },
        )

    provider = ProxyAPI(
        authorized=True,
        transport=httpx.MockTransport(handle),
        timeout=httpx.Timeout(**plan["timeout_seconds"]),
    )
    for _ in range(2):
        if count == 6:
            execute(store, provider, plan, oracle, cfg)
        else:
            with pytest.raises(BudgetStop):
                execute(store, provider, plan, oracle, cfg)
    assert len(slots) == len(store.all("reply")) == count
    if failure in ("billing_mismatch", "timeout"):
        assert store.ledger()[-1]["status"] == "unknown"
    if failure == "billing_mismatch":
        late_receipt = True
        for _ in range(2):
            close_stopped_slot(store, provider, plan, oracle, cfg)
        assert store.ledger()[0]["status"] == "settled" and len(slots) == 1
        with pytest.raises(BudgetStop):
            execute(store, provider, plan, oracle, cfg)
    if final and count == 6:
        assert len(store.all("completed")) == len(store.all("validation")) == 6
        assert not store.all("passed")
    if failure == "invalid_author":
        assert store.all("validation")[0]["checks"]["replay_history"] is False
    store.db.close()


def test_replay_requires_a_single_history_and_a_valid_counterfactual():
    first = code.event("credit", [-10])
    good = code.event("credit", [2])
    assert not replay_witness(
        {"balance": 5, "events": [first, good], "proposed_history": [good]},
        ["legacy", "replay"],
    )
    assert not replay_witness(
        {"balance": 5, "events": [first, good, first]}, ["legacy", "replay"]
    )
