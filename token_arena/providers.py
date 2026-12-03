from dataclasses import dataclass
from decimal import Decimal
import json
import os
import re
import httpx
from .budget import money, MILLION
from .schema import dump
from .zones import code_spec, TRAPS, days

ENDPOINT = "https://api.proxyapi.ru/v1/chat/completions"


@dataclass
class Reply:
    raw: dict
    actual: str | None
    error: str | None = None
    latency_ms: int | None = None
    provider_id: str | None = None


class ProxyAPI:
    def __init__(self, *, authorized=False, transport=None, timeout=90):
        if not authorized:
            raise ValueError("Требуется явное разрешение на расходы")
        self.key = os.environ.get("PROXYAPI_KEY")
        if not self.key:
            raise ValueError("Нужна переменная окружения PROXYAPI_KEY")
        self.transport = transport
        self.timeout = timeout

    def key_budget(self, maximum):
        try:
            with httpx.Client(
                timeout=15,
                trust_env=False,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                response = client.get(
                    "https://api.proxyapi.ru/proxyapi/balance",
                    headers={"Authorization": "Bearer " + self.key},
                )
            response.raise_for_status()
            record = json.loads(response.content, parse_float=Decimal)
            limit = money(record["budget"]["limit"])
            remaining = money(record["balance"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            raise ValueError(
                "Не удалось подтвердить бюджет ключа. Проверьте лимит и право чтения баланса"
            ) from None
        if not 0 < limit <= maximum:
            raise ValueError(
                "Лимит ключа провайдера превышает бюджет эксперимента или равен нулю"
            )
        return {"limit": str(limit), "remaining": str(remaining)}

    def complete(self, payload, context):
        request_id = None
        charge = None
        try:
            with httpx.Client(
                timeout=self.timeout,
                trust_env=False,
                follow_redirects=False,
                transport=self.transport,
            ) as client:
                with client.stream(
                    "POST",
                    ENDPOINT,
                    json=payload,
                    headers={"Authorization": "Bearer " + self.key},
                ) as response:
                    request_id = response.headers.get("x-request-id")
                    if request_id and self.key in request_id:
                        request_id = None
                    charge = response.headers.get("x-cost-rub")
                    response.read()
        except httpx.HTTPError as e:
            # A body timeout can follow valid headers. Keep the evidence for reconciliation.
            evidence = {}
            if charge is not None:
                evidence["headers"] = {"x-cost-rub": charge.replace(self.key, "[скрыто]")}
            return Reply(evidence, None, type(e).__name__, provider_id=request_id)
        # Preserve response evidence without persisting a credential echoed by an upstream.
        safe = response.text.replace(self.key, "[скрыто]")
        try:
            raw = json.loads(safe)
            if not isinstance(raw, dict):
                raise ValueError
        except ValueError:
            raw = {"unparsed": safe}
        if charge is None:
            usage = (
                json.loads(safe, parse_float=Decimal).get("usage", {})
                if isinstance(raw.get("usage"), dict)
                else {}
            )
            charge = usage.get("cost_rub", usage.get("cost"))
        try:
            actual = None if charge is None else str(money(charge))
        except ValueError:
            actual = None
        return Reply(
            raw,
            actual,
            None if response.is_success else f"HTTP {response.status_code}",
            provider_id=request_id,
        )


def mock_answer(public, ok):
    p, art = public["условие"], public["материалы"]
    nums = re.findall(r"-?\d+", p)
    if "solution.py" in art:
        trap = (
            "повторы"
            if "различные" in p
            else "пустой список"
            if "наименьшее" in p
            else "граница"
        )
        return (
            code_spec(int(nums[0]), trap)[1]
            if ok
            else "def solve(xs):\n    return len(xs)"
        )
    if "реестр" in art:
        group = re.search(r"Сектор Б обслуживает (Группа \d+)", art["реестр"]).group(1)
        return (
            ("нет данных" if "2023" in p else "Север" if "август" in p else group)
            if ok
            else "Восток"
        )
    if "заявка" in art:
        return "Обращение оформлено" if ok else "Заявка проверена"
    if "Перепишите" in p:
        return (
            f"Задержка на {days(int(nums[0]))} вызывает недовольство."
            if ok
            else "Благодарим за скорость."
        )
    if "сарказм" in p:
        return "сарказм" if ok else "похвала"
    return nums[0] if ok else "завтра"


class MockProvider:
    def complete(self, payload, ctx):
        role = ctx["role"]
        fault = ctx.get("fault")
        if fault in ("timeout", "api"):
            return Reply(
                {"synthetic": True},
                "0",
                "Timeout" if fault == "timeout" else "HTTP 503",
                36,
            )
        tool = None
        if ctx.get("research"):
            from .research.mock import respond

            result, tool = respond(payload, ctx)
        elif role == "author":
            i = ctx["index"]
            k = 1 + (ctx["seed"] + i * 11) % 97
            trap = TRAPS[ctx["category"]][(i // 4 + ctx["round"] - 1) % 3]
            result = dict(
                trap=trap,
                parameter=k,
                hypothesis=f"Проверяем соблюдение условия «{trap}» при смене исходных данных.",
            )
            if ctx["category"] == "code":
                result.update(
                    reference_code=code_spec(k, trap)[1], extra_inputs=[[k - 1, k, k]]
                )
        elif role == "analyst":
            result = {
                "observation": "Проверить повторяемость зарегистрированного несовпадения с критерием на новом задании."
            }
        elif role == "critic":
            result = {
                "critique": "Проверьте исключения и итоговое состояние по исходному условию."
            }
        else:
            job = json.loads(payload["messages"][1]["content"])
            public = job["задача"]
            ok = ctx.get("ok", True)
            if payload.get("tools"):
                history = [m for m in payload["messages"] if m["role"] == "tool"]
                art = public["материалы"]
                if not history and ok:
                    tool = ("request_approval", {"order": art["заявка"]})
                elif not history or (
                    ok
                    and (
                        len(history) == 1 or "временный отказ" in history[-1]["content"]
                    )
                ):
                    tool = (
                        "create_ticket",
                        {"order": art["заявка"], "amount": art["количество"]},
                    )
            result = {"answer": mock_answer(public, ok)}
        message = {"role": "assistant", "content": dump(result) if not fault else "{"}
        if tool:
            message.update(
                content=None,
                tool_calls=[
                    {
                        "id": f"t{len(payload['messages'])}",
                        "type": "function",
                        "function": {"name": tool[0], "arguments": dump(tool[1])},
                    }
                ],
            )
        inp = max(1, len(dump(payload).encode()) // 4)
        out = max(1, len(dump(message).encode()) // 4)
        usage = {
            "prompt_tokens": inp,
            "completion_tokens": out,
            "completion_tokens_details": {"reasoning_tokens": 0},
            "prompt_tokens_details": {"cached_tokens": 0},
        }
        m = ctx["model"]
        actual = str((inp * m.input + out * m.output) / MILLION)
        return Reply(
            {
                "synthetic": True,
                "choices": [
                    {
                        "message": message,
                        "finish_reason": "tool_calls" if tool else "stop",
                    }
                ],
                "usage": usage,
            },
            actual,
            latency_ms=65 + inp // 23 + out,
        )
