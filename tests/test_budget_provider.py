from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import httpx
import pytest
from token_arena.budget import Budget, BudgetStop, ceiling
from token_arena.engine import Engine, create, Gate
from token_arena.storage import Store
from token_arena.providers import ProxyAPI, MockProvider
from token_arena.schema import dump


def test_reservations_and_unknown(tmp_path, cfg):
    s = create(tmp_path / "s", cfg)

    def reserve(k):
        db = Store(s.path)
        try:
            Budget(db, cfg).reserve(str(k), "pilot", Decimal("100.01"))
            return True
        except BudgetStop:
            return False
        finally:
            db.db.close()

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(reserve, [1, 2])) == [False, True]
    b = Budget(s, cfg)
    key = s.ledger()[0]["id"]
    with s.atomic():
        b.settle(key, None)
    with pytest.raises(BudgetStop):
        b.reserve("x", "act3", 1)
    with s.atomic():
        b.settle(key, "0.0001", reconciliation=True)
    with pytest.raises(BudgetStop):
        b.reserve("y", "pilot", 200)
    b.reserve("z", "pilot", "199.9999")
    for invalid in ("-1", "NaN", "Infinity"):
        with pytest.raises(ValueError):
            b.reserve("invalid", "act1", invalid)
    assert ceiling(cfg.models[0], [{"content": "я" * 100}], [], 128) > ceiling(
        cfg.models[0], [], [], 128
    )


def test_proxy_adapter(monkeypatch):
    monkeypatch.setenv("PROXYAPI_KEY", "fixture-secret")

    def handle(req):
        assert req.headers["Authorization"] == "Bearer fixture-secret"
        assert str(req.url) == "https://api.proxyapi.ru/v1/chat/completions"
        return httpx.Response(
            200,
            json={"usage": {"cost_rub": 0.123456}, "echo": "fixture-secret"},
            headers={"x-request-id": "provider-1"},
        )

    with pytest.raises(ValueError):
        ProxyAPI()
    p = ProxyAPI(authorized=True, transport=httpx.MockTransport(handle))
    reply = p.complete({"model": "test", "messages": []}, {})
    assert reply.actual == "0.123456" and reply.provider_id == "provider-1"
    assert "fixture-secret" not in str(reply.raw)
    for status, body, cost in [
        (200, "broken", None),
        (200, '{"usage":{"cost":"1.00001"}}', "1.00001"),
        (503, "{}", None),
    ]:
        p.transport = httpx.MockTransport(
            lambda _: httpx.Response(status, content=body)
        )
        rep = p.complete({}, {})
        assert rep.actual == cost and bool(rep.error) == (status != 200)


@pytest.mark.parametrize("headers_received", [False, True])
def test_read_timeout_preserves_available_id_and_blocks_next_call(
    tmp_path, cfg, monkeypatch, headers_received
):
    monkeypatch.setenv("PROXYAPI_KEY", "test-only")
    store = create(tmp_path / "pilot", cfg, synthetic=False)
    posts = []

    class InterruptedBody(httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"choices":'
            raise httpx.ReadTimeout("partial body")

    def handle(req):
        if req.method == "GET":
            return httpx.Response(200, json={"balance": 200, "budget": {"limit": 200}})
        posts.append(req)
        if not headers_received:
            raise httpx.ReadTimeout("before headers")
        return httpx.Response(
            200,
            headers={"x-request-id": "receipt-id", "x-cost-rub": "0.0123"},
            stream=InterruptedBody(),
        )

    engine = Engine(store, paid=True, transport=httpx.MockTransport(handle))
    for _ in range(2):
        with pytest.raises(BudgetStop):
            engine.run()
    (call,) = store.all("call")
    (entry,) = store.ledger()
    assert len(posts) == 1 and call["error"] == "ReadTimeout"
    assert call["provider_id"] == ("receipt-id" if headers_received else None)
    assert call["raw"] == ({"headers": {"x-cost-rub": "0.0123"}} if headers_received else {})
    assert entry["status"] == "unknown" and entry["actual"] is None
    assert engine.state["paused"]


def test_real_pilot_defaults_to_no_send(tmp_path, cfg, monkeypatch):
    s = create(tmp_path / "pilot", cfg, synthetic=False)
    monkeypatch.delenv("PROXYAPI_KEY", raising=False)
    with pytest.raises(Gate):
        Engine(s).run()
    assert not s.ledger() and not s.all("call")
    with pytest.raises(ValueError):
        Engine(s, paid=True)


def test_paid_fixture_records_unknown_and_never_resends(tmp_path, cfg, monkeypatch):
    monkeypatch.setenv("PROXYAPI_KEY", "only-a-test")
    s = create(tmp_path / "research", cfg, synthetic=False)
    sent = []

    def handle(req):
        if req.method == "GET":
            return httpx.Response(200, json={"balance": 200, "budget": {"limit": 3000}})
        sent.append(1)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"answer":"тест"}'},
                    }
                ]
            },
        )

    e = Engine(s, paid=True, transport=httpx.MockTransport(handle))
    with pytest.raises(BudgetStop):
        e.run()
    assert len(sent) == 1 and s.ledger()[0]["status"] == "unknown" and e.state["paused"]
    with pytest.raises(BudgetStop):
        e.run()
    assert len(sent) == 1
    assert "only-a-test" not in dump(s.all("call"))


def test_crash_preserves_dispatched_intent(tmp_path, cfg):
    s = create(tmp_path / "s", cfg)
    e = Engine(s)
    e.budget.reserve("x", "pilot", 1, {"id": "x"})
    with pytest.raises(BudgetStop):
        e.run()
    assert s.get("call", "x")["provider_error"]
    assert s.ledger()[0]["actual"] is None


def test_mock_fault_contract(cfg):
    p = MockProvider()
    ctx = dict(model=cfg.models[0], role="critic")
    for fault in ["timeout", "api", "json"]:
        r = p.complete({"messages": []}, {**ctx, "fault": fault})
        if fault == "json":
            assert r.raw["choices"][0]["message"]["content"] == "{"
        else:
            assert r.error and r.actual == "0"


def test_provider_budget_preflight(monkeypatch):
    monkeypatch.setenv("PROXYAPI_KEY", "fixture")
    for value in [
        {"balance": 5000},
        {"balance": 3000, "budget": {"limit": 5000}},
        {"balance": -20, "budget": {"limit": 3000}},
    ]:
        p = ProxyAPI(
            authorized=True,
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=value)),
        )
        with pytest.raises(ValueError):
            p.key_budget(3000)
