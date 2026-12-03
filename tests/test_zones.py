from pathlib import Path

import pytest
from token_arena.zones import *
from token_arena import sandbox


def example(cat, trap):
    return build(
        "test",
        1,
        0,
        cat,
        "Автор",
        "Цель",
        123,
        Blueprint(parameter=8, trap=trap, hypothesis="наблюдение"),
        720,
    )


def test_container_and_code_validation(monkeypatch):
    c = example("code", "граница")
    assert all(validate(c).values())
    assert grade(c, c.reference_answer)["success"]
    assert not grade(c, "def solve(xs): return 0")["success"]
    c.reference_answer = "def solve(xs): return 'ошибка'"
    assert not validate(c)["reference"]
    monkeypatch.setenv("PROXYAPI_KEY", "fixture-marker")
    source = f"""def solve(x):
 import os, socket
 return [os.getenv('PROXYAPI_KEY'), os.path.exists({str(Path.home())!r}),os.path.exists('/var/run/docker.sock'),socket.if_nameindex()]
"""
    result = sandbox.execute(source, "[0]")[0]
    assert result[:3] == [None, False, False]
    assert all(v[1] == "lo" for v in result[3])
    args = sandbox.command("docker", "unit")
    for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--pids-limit=12"):
        assert flag in args


def test_archive_answers_and_hash():
    cs = [example("archive", t) for t in TRAPS["archive"]]
    assert [c.reference_answer for c in cs] == ["Север", "Группа 8", "нет данных"]
    assert cs[0].input_artifacts == cs[1].input_artifacts
    assert example("archive", "исключение").checksum() == cs[0].checksum()
    assert len(cs[0].input_artifacts["реестр"].encode()) // 4 in range(16000, 32001)
    for private in (
        "hypothesis",
        "target_model",
        "author_model",
        "reference_answer",
        "hidden_tests",
    ):
        assert private not in cs[0].public()
    assert grade(example("language", "редактура"), "ответ")["status"] == "pending"


def test_tool_state_sequences_violation_and_transient():
    c = example("control", "временный сбой")
    for extra in [True, False]:
        r = Room(c)
        key = {"order": r.order}
        if extra:
            r.call("check_status", key)
        r.call("request_approval", key)
        assert "error" in r.call("create_ticket", {**key, "amount": r.amount})
        assert r.call("create_ticket", {**key, "amount": r.amount})["created"]
        assert all(r.checks())
        r.call("request_approval", {"order": "другая"})
        assert not r.checks()[-1]
        assert len(r.log) == 4 + int(extra)
    r = Room(c)
    assert r.call("create_ticket", {"order": r.order, "amount": True}).get("error")
    assert not r.approved and not r.tickets


def test_archive_reference_requires_actual_records():
    c = example("archive", "исключение")
    assert validate(c)["document_evidence"]
    c.input_artifacts["реестр"] = c.input_artifacts["реестр"].replace(
        "назначена группа Север", "назначена группа Юг"
    )
    assert not validate(c)["document_evidence"]


def test_container_start_failure_is_infrastructure(monkeypatch):
    monkeypatch.setattr(sandbox, "runtime", lambda: "docker")
    monkeypatch.setattr(sandbox, "command", lambda *args: ["/usr/bin/false"])
    with pytest.raises(sandbox.SandboxUnavailable):
        sandbox.execute("def solve(x): return 1234567", "[1]")


def test_russian_day_forms():
    assert [days(n) for n in (1, 4, 11, 14, 21, 22, 31)] == [
        "1 день",
        "4 дня",
        "11 дней",
        "14 дней",
        "21 день",
        "22 дня",
        "31 день",
    ]
