from decimal import Decimal, InvalidOperation
from .schema import dump

D = Decimal
MILLION = D(1000000)


class BudgetStop(ValueError):
    pass


def money(value):
    try:
        amount = D(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("Неверная сумма") from None
    if not amount.is_finite() or amount < 0:
        raise ValueError("Неверная сумма")
    return amount


def ceiling(model, messages, tools, max_output):
    # UTF-8 byte bound plus framing margin. Resent history is included each time.
    size = len(dump([messages, tools]).encode()) + 512 + 32 * len(messages)
    if size + max_output > model.context_floor:
        raise BudgetStop("Консервативная оценка превышает контекст модели")
    return (
        size * max(model.input, model.cache_read) + max_output * model.output
    ) / MILLION


class Budget:
    def __init__(self, store, cfg):
        self.store = store
        self.limits = dict(
            pilot=cfg.pilot_limit, act1=cfg.act1_limit, act3=cfg.act3_limit
        )

    def reserve(self, key, phase, estimate, intent=None):
        estimate = money(estimate)
        with self.store.atomic():
            rows = self.store.ledger()
            if any(r["status"] == "unknown" for r in rows):
                raise BudgetStop(
                    "Неизвестна стоимость отправленного запроса. Требуется сверка"
                )
            used = sum(
                (
                    money(r["actual"] if r["actual"] is not None else r["ceiling"])
                    for r in rows
                    if r["phase"] == phase
                ),
                D(0),
            )
            if used + estimate > self.limits[phase]:
                raise BudgetStop("Запрос заблокирован лимитом этапа")
            self.store.db.execute(
                "INSERT INTO ledger VALUES(?,?,'reserved',?,NULL)",
                (key, phase, str(estimate)),
            )
            if intent is not None:
                self.store.put("intent", key, intent)
            self.store.event(
                "BUDGET_UPDATED",
                request=key,
                operation="reserved",
                amount=str(estimate),
            )

    def settle(self, key, actual, *, reconciliation=False):
        amount = None if actual is None else str(money(actual))
        prior = "unknown" if reconciliation else "reserved"
        status = "unknown" if amount is None else "settled"
        updated = self.store.db.execute(
            "UPDATE ledger SET actual=?, status=? WHERE id=? AND status=?",
            (amount, status, key, prior),
        )
        if not updated.rowcount:
            raise ValueError("Финансовая операция уже завершена или отсутствует")
        self.store.event(
            "BUDGET_UPDATED",
            request=key,
            operation="reconciled" if reconciliation else status,
            amount=amount,
        )
