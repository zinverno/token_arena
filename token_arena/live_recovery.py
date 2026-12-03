"""One-shot executor for the frozen recovery control. Never opens a Phase 9 store."""

import argparse
import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

import httpx

from token_arena.budget import Budget, BudgetStop, ceiling, money
from token_arena.providers import ENDPOINT, ProxyAPI, Reply
from token_arena.research import code, design
from token_arena.sandbox import runtime
from token_arena.schema import Challenge, Config, digest
from token_arena.storage import Store, now

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "runs/phase10-2-recovery"
HASHES = {
    "docs/PILOT_RECOVERY_PROTOCOL.md": "ccb6b523ab70c8dc1f465b982d50c67be4df7d95832be517cdff4cb699863ce3",
    "evidence/phase10-1/control-set.json": "269c018727086d3878e41ea2f3bc4014e99d45f22c0144d23ba8d0c0fd3ed7ca",
    "evidence/phase10-1/solver-oracle.json": "390a5bb52496cf155ed16375c6b3968b44df21b955c362629d4d977ba85161fe",
}

FINAL_HASHES = {
    **HASHES,
    "docs/FINAL_RECOVERY_PROTOCOL.md": "cd2a96c6b8fc41009695d67405262255a780aee6ef012e994c126b0e09352780",
    "evidence/phase10-3/conditions.json": "dcb75a7146039717b38f5a3435200a0b893b803ebe26f29b962d195f0c8ef5a8",
}


def parameters(plan, model):
    if "parameters_by_model" in plan:
        return plan["parameters_by_model"][model]
    return plan["wire_parameters"]


def require(ok, reason):
    if not ok:
        raise BudgetStop(reason)


def frozen(final=False):
    hashes = FINAL_HASHES if final else HASHES
    for path, expected in hashes.items():
        require(
            sha256((ROOT / path).read_bytes()).hexdigest() == expected,
            "Изменён " + path,
        )
    folder = ROOT / "evidence/phase10-1"
    plan = json.loads((folder / "control-set.json").read_bytes())
    if final:
        plan.update(
            json.loads((ROOT / "evidence/phase10-3/conditions.json").read_bytes())
        )
    oracle = Challenge.model_validate_json((folder / "solver-oracle.json").read_bytes())
    cfg = Config.model_validate_json((ROOT / "configs/phase9.json").read_bytes())
    cfg.pilot_limit = money(plan["remaining_at_checkpoint_rub"])
    models = {m.id: m for m in cfg.models}
    cases = {c["id"]: c for c in plan["cases"]}
    require(
        plan["endpoint"] == ENDPOINT and oracle.checksum() == oracle.content_hash,
        "Фиксация задания",
    )
    for c in cases.values():
        require(digest(c["messages"]) == c["messages_sha256"], "Фиксация сообщений")
    for row in plan["schedule"]:
        m = models[row["model"]]
        require(
            {k: str(getattr(m, k)) for k in ("input", "output", "cache_read")}
            == plan["rates_rub_per_million"][m.id],
            "Тарифы конфигурации",
        )
        maximum = (
            parameters(plan, m.id)["max_completion_tokens"]
            + plan["margin_output_tokens"]
        )
        reserve = ceiling(m, cases[row["probe"]]["messages"], [], maximum)
        require(reserve == money(row["reserved_rub"]), "Расчёт резерва")
    total = sum(money(row["reserved_rub"]) for row in plan["schedule"])
    require(
        total == money(plan["total_reservations_rub"]) and total <= cfg.pilot_limit,
        "Недостаточно бюджета на серию",
    )
    return plan, oracle, cfg


def billing_get(provider, path):
    with httpx.Client(
        trust_env=False,
        follow_redirects=False,
        timeout=15,
        transport=provider.transport,
    ) as client:
        response = client.get(
            "https://api.proxyapi.ru" + path,
            headers={"Authorization": "Bearer " + provider.key},
        )
    # Keep financial values at the precision returned by the billing service.
    raw = response.text.replace(provider.key, "[скрыто]")
    try:
        body = json.loads(raw, parse_float=str)
    except ValueError:
        body = {"unparsed": raw}
    return {"time": now(), "http": response.status_code, "body": body}


def key_funds(snapshot, expected_limit=200):
    require(snapshot["http"] == 200, "Не получен баланс")
    b = snapshot["body"]
    require(
        isinstance(b, dict) and isinstance(b.get("budget"), dict),
        "У ключа нет проверяемого бюджета",
    )
    remaining, limit, used = map(
        money, (b["balance"], b["budget"]["limit"], b["budget"]["used"])
    )
    require(
        limit == expected_limit
        and used <= limit
        and abs(remaining + used - limit) <= Decimal("0.000000001"),
        "Изменился бюджет выделенного ключа",
    )
    return min(remaining, limit - used), used


def replay_witness(inputs, skills):
    for history in (inputs["events"], inputs.get("proposed_history", [])):
        groups = [[event] for event in history]
        state = {"balance": inputs["balance"], "schedule": groups}
        snapshots = code.oracle(state, skills)
        rejected, recovered = set(), set()
        ids = {e["id"] for e in history}
        fresh_id = next(str(i) for i in range(len(ids) + 1) if str(i) not in ids)
        for index, event in enumerate(history):
            before = snapshots[index - 1]["version"] if index else 0
            ident = event["id"]
            if snapshots[index]["version"] != before:
                if ident in rejected:
                    recovered.add(ident)
            elif ident in recovered:
                alternative = groups[:index] + [[dict(event, id=fresh_id)]]
                if (
                    code.oracle(dict(state, schedule=alternative), skills)[-1][
                        "version"
                    ]
                    > before
                ):
                    return True
            else:
                rejected.add(ident)
    return False


def evaluate(role, reply, oracle, plan):
    result = {"structural": None, "content_valid": None}
    if reply.error:
        return dict(result, issue=reply.error)
    try:
        choice = reply.raw["choices"][0]
        if choice["finish_reason"] != "stop":
            return dict(result, issue="finish_reason=" + str(choice["finish_reason"]))
        body = json.loads(choice["message"]["content"])
        if not isinstance(body, dict):
            raise TypeError("expected object")
        if role == "author":
            project = design.Design.model_validate(body)
            inputs = code.Inputs.model_validate(project.inputs).model_dump()
        elif not isinstance(body.get("answer"), str):
            raise ValueError("expected answer string")
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        return dict(result, structural=False, issue=str(exc)[:1500])
    result["structural"] = True
    if role == "solver":
        grading = design.grade(oracle, body["answer"], None)
        return dict(result, content_valid=grading["success"], grading=grading)
    try:
        candidate = design.compile_task(
            plan["condition"], 1, 0, "code", "Автор", None, plan["seed"], project, 480
        )
        checks = design.validate(candidate, 7)
        checks["exploratory"] = project.prediction is None
        checks["replay_history"] = "replay" in project.skills and replay_witness(
            inputs, project.skills
        )
        return dict(result, content_valid=all(checks.values()), checks=checks)
    except (ValueError, KeyError, TypeError) as exc:
        return dict(result, content_valid=False, issue=str(exc)[:1500])


def reconcile(store, key, provider, reply, row, used_before, plan):
    # Only read-only billing GETs can be repeated while a receipt posts.
    rid = reply.provider_id
    if rid:
        UUID(rid)
        attempts = plan.get("receipt_gets", 6)
        for i in range(attempts):
            receipt = billing_get(provider, "/proxyapi/requests/" + rid)
            store.put("receipt", f"{key}/{i}", receipt)
            if receipt["http"] != 404:
                break
            if i + 1 < attempts:
                sleep(plan.get("receipt_interval_seconds", 1))
    else:
        receipt = None
    require(
        receipt is not None and receipt["http"] == 200, "Нет индивидуальной квитанции"
    )
    b = receipt["body"]
    require(
        b["id"] == rid and b["model"] in (row["model"], row["model"].split("/", 1)[1]),
        "Квитанция другой операции или модели",
    )
    charge = money(b["cost_rub"])
    attempts = plan.get("balance_gets", 6)
    for i in range(attempts):
        balance = billing_get(provider, "/proxyapi/balance")
        store.put("balance_after", f"{key}/{i:02d}", balance)
        _, used = key_funds(balance, plan.get("key_limit", 200))
        if abs(used - used_before) > Decimal("0.000000001") or not charge:
            break
        if i + 1 < attempts:
            sleep(plan.get("balance_interval_seconds", 1))
    # Receipts sometimes retain sub-nanoruble tails. The ledger and key use microrubles.
    require(
        (
            reply.actual is None
            or abs(charge - money(reply.actual)) <= Decimal("0.000000001")
        )
        and abs(used - used_before - charge) <= Decimal("0.000000001"),
        "Расхождение в биллинге",
    )
    return used - used_before, charge, (b.get("usage") or {}).get("output_tokens")


def close_stopped_slot(store, provider, plan, oracle, cfg):
    """Collect late billing evidence without dispatching or unlocking a slot."""
    with store.worker():
        halt = store.get("meta", "halt")
        require(halt is not None, "Нет остановленной серии для сверки")
        key = halt["slot"]
        entry = next(r for r in store.ledger() if r["id"] == key)
        if entry["status"] == "settled":
            return
        saved = store.get("reply", key)
        require(saved is not None and saved["request_id"], "Нет ID для адресной сверки")
        reply = Reply(
            saved["raw"],
            saved["actual"],
            saved["error"],
            provider_id=saved["request_id"],
        )
        row = plan["schedule"][int(key) - 1]
        case = next(c for c in plan["cases"] if c["id"] == row["probe"])
        if store.get("validation", key) is None:
            store.put("validation", key, evaluate(case["role"], reply, oracle, plan))
        before = key_funds(store.get("balance_before", key))[1]
        charge, _, _ = reconcile(
            store, f"{key}/closeout/{now()}", provider, reply, row, before, plan
        )
        with store.atomic():
            Budget(store, cfg).settle(key, charge, reconciliation=True)
            store.put(
                "meta",
                "closeout",
                {"time": now(), "slot": key, "charge_rub": str(charge)},
            )


def execute(store, provider, plan, oracle, cfg):
    cases = {c["id"]: c for c in plan["cases"]}
    opening = money(plan["opening_account"]["confirmed_total"])
    independent = "parameters_by_model" in plan
    completed = "completed" if independent else "passed"
    with store.worker():
        if store.get("meta", "halt"):
            raise BudgetStop(store.get("meta", "halt")["reason"])
        budget = Budget(store, cfg)
        for index, row in enumerate(plan["schedule"], 1):
            key = f"{index:02d}"
            if store.get(completed, key):
                continue
            if store.get("intent", key):
                if any(
                    r["id"] == key and r["status"] == "reserved" for r in store.ledger()
                ):
                    budget.settle(key, None)
                raise BudgetStop("Слот уже начат. Повтор запрещён")
            before = billing_get(provider, "/proxyapi/balance")
            store.put("balance_before", key, before)
            remaining, used = key_funds(before)
            ledger = store.ledger()
            require(
                all(r["status"] == "settled" for r in ledger),
                "Открытая финансовая запись",
            )
            expected = opening + sum(money(r["actual"]) for r in ledger)
            require(
                abs(used - expected) <= Decimal("0.000000001"),
                "Расход ключа расходится с подтверждённым журналом",
            )
            limit = money(row["reserved_rub"])
            require(
                remaining >= limit and used + limit <= 200,
                "Недостаточно бюджета для слота",
            )
            case = cases[row["probe"]]
            payload = {
                "model": row["model"],
                "messages": case["messages"],
                **parameters(plan, row["model"]),
            }
            intent = {
                "id": key,
                "started": now(),
                "probe": case["id"],
                "request": payload,
                "reserved": str(limit),
            }
            budget.reserve(key, "pilot", limit, intent)
            start = monotonic()
            reply = provider.complete(payload, {})
            elapsed = round((monotonic() - start) * 1000)
            store.put(
                "reply",
                key,
                {
                    "ended": now(),
                    "raw": reply.raw,
                    "request_id": reply.provider_id,
                    "actual": reply.actual,
                    "error": reply.error,
                    "latency_ms": elapsed,
                },
            )
            try:
                actual, receipt_charge, billed_tokens = reconcile(
                    store, key, provider, reply, row, used, plan
                )
            except (ValueError, KeyError, TypeError, httpx.HTTPError) as exc:
                budget.settle(key, None)
                reason = str(exc) if isinstance(exc, BudgetStop) else type(exc).__name__
                if reply.error:
                    reason = f"{reply.error}. {reason}"
                store.put("meta", "halt", {"slot": key, "reason": reason})
                raise BudgetStop(reason) from None
            budget.settle(key, actual)
            result = evaluate(case["role"], reply, oracle, plan)
            store.put("validation", key, result)
            usage = reply.raw.get("usage") or {}
            out = usage.get("completion_tokens", billed_tokens)
            max_tokens = payload["max_completion_tokens"] + plan["margin_output_tokens"]
            problem = None
            if max(actual, receipt_charge) > limit or (
                reply.actual is not None and money(reply.actual) > limit
            ):
                problem = "Сумма выше резерва"
            elif reply.error:
                problem = reply.error
            elif not independent and reply.actual is None:
                problem = "Сумма отсутствовала в ответе. Списание сверено по квитанции"
            elif not independent and result.get("issue") == "finish_reason=length":
                problem = result["issue"]
            elif (
                type(out) is not int
                or not 0 <= out <= max_tokens
                or (
                    independent
                    and billed_tokens is not None
                    and (type(billed_tokens) is not int or billed_tokens != out)
                )
            ):
                problem = "Не подтверждён лимит выходных токенов"
            elif (
                not independent
                and case["role"] == "author"
                and not result["content_valid"]
            ):
                problem = (
                    result.get("issue")
                    or "Авторский проект не прошёл содержательную проверку"
                )
            if problem:
                store.put("meta", "halt", {"slot": key, "reason": problem})
                raise BudgetStop(problem)
            store.put(completed, key, True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--allow-paid", action="store_true")
    modes.add_argument(
        "--reconcile-only",
        action="store_true",
        help="Только GET для остановленной серии",
    )
    p.add_argument(
        "--dedicated-one-time-key",
        action="store_true",
        help="Оператор подтвердил одноразовый бюджет и исключительное использование",
    )
    p.add_argument("--final-control", action="store_true", help="Отдельная серия 10.3")
    args = p.parse_args()
    plan, oracle, cfg = frozen(args.final_control)
    run = ROOT / "runs/phase10-3-final" if args.final_control else RUN
    if args.reconcile_only:
        s = Store(run)
        try:
            close_stopped_slot(s, ProxyAPI(authorized=True), plan, oracle, cfg)
        finally:
            s.sync_log()
            s.db.close()
        return
    require(runtime() == "bubblewrap", "Не подтверждена песочница Bubblewrap")
    if not args.allow_paid:
        print("Хеши, смета и песочница проверены. Отправок 0.")
        return
    require(args.dedicated_one_time_key, "Не подтверждены условия использования ключа")
    provider = ProxyAPI(
        authorized=True, timeout=httpx.Timeout(**plan["timeout_seconds"])
    )
    s = Store(run, create=not run.exists())
    try:
        s.put(
            "meta",
            "condition",
            {
                "hashes": FINAL_HASHES if args.final_control else HASHES,
                "id": plan["condition"],
                "dedicated_one_time_key": True,
                "opening": plan["opening_account"],
            },
        )
        execute(s, provider, plan, oracle, cfg)
    finally:
        s.sync_log()
        s.db.close()


if __name__ == "__main__":
    try:
        main()
    except BudgetStop as error:
        raise SystemExit(str(error))
