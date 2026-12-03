import json
import pytest
from fastapi.testclient import TestClient
from token_arena.engine import *
from token_arena.analytics import economics
from token_arena.backend import app
from token_arena.export import export
from token_arena.schema import digest
from token_arena.views import calls


def test_complete_design(full):
    s = full
    e = Engine(s)
    t = s.all("trial")
    ca = calls(s)
    assert e.state["stage"] == "done" and len(t) == 144
    assert (
        len(
            {
                (x["challenge"], x["config"], x["role"])
                for x in ca
                if x["role"] in ("solver", "critic", "synth")
            }
        )
        == 216
    )
    assert all(len(e.tasks(rd)) == 12 for rd in (1, 2, 3))
    assert len({digest(c.public()) for rd in (1, 2, 3) for c in e.tasks(rd)}) == 36
    assert len([r for r in t if r["round"] < 3 and r["success"] is None]) == 1
    assert all(
        sum(c.target_model == m for c in e.tasks(2) if c.author_model == a) == 2
        for a in e.names
        for m in e.names
        if m != a
    )
    for c in e.tasks(2):
        assert c.source_error and c.source_error["model"] == c.target_model
    a = s.get("meta", "atlas")
    assert a["selective"]["n"] > 0 and a["all_failed"]
    assert all(
        v["failed"] and v["own"]["n"] < v["own"]["d"] for v in a["diagonal"].values()
    )
    eco = economics(t, ca)
    assert (
        set(eco) == set(CONFIGS)
        and eco["adaptive"]["repaired"]
        and eco["adaptive"]["spoiled"]
    )
    records = s.events()
    assert {
        "BUDGET_BLOCKED",
        "ALLIANCE_CONFIGURED",
        "SOLUTION_REVISED",
        "TOOL_RESULT_RECEIVED",
        "EXPERIMENT_COMPLETED",
    } <= {r["type"] for r in records}
    assert [
        json.loads(x) for x in (s.path / "events.jsonl").read_text().splitlines()
    ] == records
    assert len(s.ledger()) == len(ca) and all(
        r["status"] == "settled" for r in s.ledger()
    )
    frozen = next(
        r["seq"]
        for r in records
        if r["type"] == "CHALLENGE_FROZEN" and r["data"]["challenge"].startswith("R3")
    )
    roles_at = next(r["seq"] for r in records if r["type"] == "ALLIANCE_CONFIGURED")
    assert frozen < roles_at
    for k in (1, 2, 3):
        manifest = s.get("freeze", str(k))
        assert digest(manifest["tasks"]) == manifest["sha256"]


def test_isolated_role_context(full):
    for c in full.all("call"):
        if c["role"] not in ("solver", "critic", "synth"):
            continue
        msgs = c["request"]["messages"]
        job = json.loads(msgs[1]["content"])
        assert set(job["задача"]) == {"условие", "материалы"}
        allowed = (
            {"задача"}
            | ({"первоначальный ответ"} if c["role"] != "solver" else set())
            | ({"замечания"} if c["role"] == "synth" else set())
        )
        assert set(job) == allowed
        assert len([m for m in msgs if m["role"] == "user"]) == 1


def test_review_state_resume_and_tamper(tmp_path, cfg):
    s = create(tmp_path / "interactive", cfg, manual=True)
    e = Engine(s)
    with pytest.raises(Gate, match="утверждение"):
        e.run()
    assert e.state["stage"] == "review3" and not s.all("call")
    c = e.tasks(3)[0]
    e.decision(c.challenge_id, False, "Проверка оператора", "оператор")
    for c in e.tasks(3):
        e.decision(c.challenge_id, True, "Проверено", "оператор")
    e.command("pause")
    with pytest.raises(Gate):
        e.run()
    e.command("resume")
    e.run(steps=1)
    assert e.state["stage"] == "author1"
    with pytest.raises(Gate):
        e.decision(c.challenge_id, False, "поздно", "оператор")
    with pytest.raises(Gate):
        e.run()
    for c in e.tasks(1):
        e.decision(c.challenge_id, True, "Проверено", "оператор")
    e.run(steps=1)
    with pytest.raises(Gate, match="слепая"):
        e.run()
    before = len(calls(s))
    ballots = e.reviews()
    assert ballots
    api = TestClient(app(s.path))
    h = {"X-Arena-Action": "local"}
    b = api.get("/api/ballot").json()
    assert not {"model", "lane", "challenge", "config"}.intersection(b)
    assert not any(m in dump(b) for m in e.names)
    for api_path in ("state", "atlas", "challenge/R1-07", "export", "figure/2"):
        assert api.get("/api/" + api_path).status_code == 409
    assert (
        api.post(
            "/api/ballot", json={"id": b["id"], "checks": [True, True]}
        ).status_code
        == 403
    )
    for b in ballots:
        assert api.post(
            "/api/ballot", json={"id": b["id"], "checks": [True, False]}, headers=h
        ).is_success
        assert (
            api.post(
                "/api/ballot", json={"id": b["id"], "checks": [True, True]}, headers=h
            ).status_code
            == 409
        )
    e.run(steps=1)
    assert len(calls(s)) == before and len(s.all("trial")) == 36
    with s.atomic():
        c = e.tasks(1)[0]
        c.public_prompt += "x"
        s.put("challenge", c.challenge_id, c.model_dump())
    with pytest.raises(Gate, match="Хеш"):
        e.solve(1)
    e.command("stop")
    with pytest.raises(Gate):
        e.command("resume")
    assert Engine(Store(s.path)).state["stopped"]


def test_export_roundtrip(full, tmp_path):
    path = export(full, tmp_path / "export")
    assert len(list(path.glob("*.svg"))) == 12 and (
        path / "REPORT.md"
    ).read_text().startswith("# От вражды")
    get = lambda k: json.loads((path / (k + ".json")).read_text())
    assert get("summary")["synthetic"] and get("trials")["data"] == full.all("trial")
    assert set(get("matrices")["data"]) == {"1", "2", *CATEGORIES}
    assert get("financial-ledger")["data"] == full.ledger()
    assert "СИНТЕТИЧЕСКИЕ ДАННЫЕ" in (path / "figure-10.svg").read_text()


def test_frozen_config_and_design_estimate(tmp_path, cfg):
    s = create(tmp_path / "s", cfg)
    data = s.get("meta", "config")
    data["seed"] += 1
    s.put("meta", "config", data)
    with pytest.raises(Gate):
        Engine(s).run()
    assert not estimate(cfg)["feasible"] and estimate(cfg, 2, 1)["feasible"]


def test_pilot_reaches_planning_only_using_http_fixture(tmp_path, cfg, monkeypatch):
    import httpx
    from token_arena.cli import approve_plan

    monkeypatch.setenv("PROXYAPI_KEY", "fixture-key")
    s = create(tmp_path / "research", cfg, synthetic=False)
    sent = []

    def fake(req):
        if req.method == "GET":
            return httpx.Response(
                200, json={"balance": 3000, "budget": {"limit": 3000}}
            )
        sent.append(json.loads(req.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": dump({"answer": "тест"})},
                    }
                ],
                "usage": {
                    "prompt_tokens": 500,
                    "completion_tokens": 70,
                    "cost_rub": "0.003",
                },
            },
        )

    e = Engine(s, paid=True, transport=httpx.MockTransport(fake))
    e.run(until="planning")
    assert len(sent) == 12 and not s.all("trial") and e.state["stage"] == "planning"
    assert not s.all("challenge")
    p = approve_plan(e, 4, 2)
    assert p["method"] == "pilot_plus_25pct" and p["logical_stages"] == 168
    with pytest.raises(Gate):
        approve_plan(e, 2, 1)
    e.run(steps=2)
    assert e.state["stage"] == "review3" and len(e.tasks(3)) == 8
    with pytest.raises(Gate):
        e.run()
    assert len(sent) == 12


def test_pause_mid_tool_session_resumes_without_duplicate_dispatch(tmp_path, cfg):
    from token_arena.zones import build, Blueprint

    s = create(tmp_path / "s", cfg)
    e = Engine(s)
    c = build(
        "s",
        1,
        1,
        "control",
        e.names[0],
        None,
        2001,
        Blueprint(trap="временный сбой", parameter=3, hypothesis="Проверка"),
        30,
    )
    send = e.provider.complete

    def interrupt(payload, ctx):
        e.command("pause")
        return send(payload, ctx)

    e.provider.complete = interrupt
    with pytest.raises(Gate):
        e.respond("solver", e.names[0], c, "solo-1")
    assert len(s.all("call")) == 1
    e = Engine(Store(s.path))
    e.command("resume")
    row = e.respond("solver", e.names[0], c, "solo-1")
    assert row["success"] and row["tool_count"] == 3 and len(e.s.ledger()) == 4
    assert len([r for r in e.s.events() if r["type"] == "TOOL_CALLED"]) == 3
