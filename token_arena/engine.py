"""Single writer, bounded sessions, persisted checkpoints and immutable round manifests."""

from decimal import Decimal
from pathlib import Path
from time import monotonic
from uuid import uuid4
import json
import httpx
from .schema import Challenge, Config, CATEGORIES, dump, digest
from .storage import Store, now
from .sandbox import runtime
from .providers import MockProvider, ProxyAPI
from .budget import Budget, BudgetStop, ceiling
from .zones import Blueprint, Room, TOOLS, TRAPS, SYSTEM, build, grade, validate
from .analytics import roles, atlas
from .research import design as research, protocol as quality, control, main_study

STAGES = (
    "pilot",
    "planning",
    "holdout",
    "review3",
    "author1",
    "review1",
    "solve1",
    "analysis",
    "author2",
    "review2",
    "solve2",
    "atlas",
    "alliance",
    "final",
    "done",
)
CONFIGS = ("solo-1", "solo-2", "solo-3", "self", "fixed", "adaptive")


class Gate(ValueError):
    pass


def create(path, cfg, synthetic=True, manual=False):
    if cfg.protocol_version == 11:
        main_study.verify_files(cfg)
    s = Store(path, create=True)
    policy = (
        Path(__file__)
        .with_name(
            {9: "protocol.md", 11: "main-protocol.md"}.get(
                cfg.protocol_version, "legacy-protocol.md"
            )
        )
        .read_text()
    )
    with s.atomic():
        s.put("meta", "config", cfg.model_dump(mode="json"))
        if cfg.protocol_version == 11:
            s.put("meta", "main_registration", digest(main_study.lock()))
        s.put(
            "meta",
            "state",
            dict(
                id=s.path.name,
                stage="holdout" if synthetic or cfg.protocol_version == 11 else "pilot",
                synthetic=synthetic,
                manual=manual or not synthetic,
                paused=False,
                stopped=False,
            ),
        )
        s.put(
            "meta",
            "protocol",
            dict(
                text=policy,
                sha256=digest(policy),
                config_sha256=digest(cfg.model_dump(mode="json")),
            ),
        )
        s.put("meta", "design", dict(per_author=4, final=cfg.final_per_category))
        s.event("EXPERIMENT_STARTED", synthetic=synthetic)
    if cfg.protocol_version == 9 and not synthetic:
        quality.prepare_pilot(s, cfg)
    s.sync_log()
    return s


def estimate(cfg, per_author=4, final=None, pilot=None):
    if cfg.protocol_version == 11:
        from .research.main_cost import estimate as main_estimate

        return main_estimate(cfg)
    if cfg.protocol_version == 9:
        from .research.sizing import estimate as size

        return size(cfg, per_author, final or cfg.final_per_category, pilot or [])
    final = final or cfg.final_per_category
    # Model-specific planning estimates. Caps at dispatch use the full serialized messages.
    pilot = pilot or []
    costs = {}
    direct = {}
    for m in cfg.models:
        for cat in CATEGORIES:
            unit = (
                Decimal(24000 if cat == "archive" else 1100) * m.input
                + cfg.max_output * m.output
            ) / 1000000
            direct[m.name, cat] = unit
            session = [
                r for r in pilot if r["model"] == m.name and r["category"] == cat
            ]
            if session and all(
                r["actual"] is not None and not r.get("error") for r in session
            ):
                costs[m.name, cat] = sum(
                    Decimal(r["actual"]) for r in session
                ) * Decimal("1.25")
            else:
                costs[m.name, cat] = unit * (
                    cfg.tool_limit + 1 if cat == "control" else 1
                )
    act1 = Decimal(0)
    for i, author in enumerate(cfg.models):
        act1 += direct[author.name, "code"]  # opponent analysis
        for slot in range(per_author):
            cat = CATEGORIES[slot if per_author == 4 else (slot + i) % 4]
            act1 += 2 * (
                direct[author.name, "code"]
                + sum(costs[m.name, cat] for m in cfg.models)
            )
    act3 = Decimal(0)
    for cat in CATEGORIES:
        solo = sum(costs[m.name, cat] for m in cfg.models)

        def group(members):
            solver, critic, synth = members
            # Critic has no tools. Charge for transmitting one draft and two messages to synthesis.
            critique = min(costs[critic.name, cat], direct[critic.name, cat])
            history = cfg.max_output * (critic.input + 2 * synth.input) / 1000000
            return costs[solver.name, cat] + critique + costs[synth.name, cat] + history

        from itertools import permutations

        adaptive = max(group(team) for team in permutations(cfg.models))
        act3 += final * (
            solo + group([cfg.models[0]] * 3) + group(cfg.models) + adaptive
        )
    pilot_cost = sum(costs.values())
    return dict(
        act1=str(act1),
        act3=str(act3),
        pilot=str(pilot_cost),
        pilot_limit=str(cfg.pilot_limit),
        reserve=str(cfg.reserve),
        method="pilot_plus_25pct" if pilot else "planning_token_caps",
        logical_stages=per_author * 18 + final * 48,
        per_author=per_author,
        final_per_category=final,
        feasible=act1 <= cfg.act1_limit and act3 <= cfg.act3_limit,
    )


class Engine:
    def __init__(self, s, paid=False, transport=None):
        self.s = s
        self.cfg = Config.model_validate(s.get("meta", "config"))
        self.names = self.cfg.names
        self.budget = Budget(s, self.cfg)
        self.synthetic = self.state["synthetic"]
        self.key_budget = None
        self.provider = (
            MockProvider()
            if self.synthetic
            else (
                ProxyAPI(
                    authorized=True,
                    transport=transport,
                    timeout=httpx.Timeout(420, connect=10, write=30, pool=10)
                    if self.cfg.protocol_version == 11
                    else 90,
                )
                if paid
                else None
            )
        )

    @property
    def state(self):
        return self.s.get("meta", "state")

    def change(self, **updates):
        st = self.state
        st.update(updates)
        self.s.put("meta", "state", st)

    def command(self, action):
        with self.s.atomic():
            st = self.state
            if st["stopped"] or st["stage"] == "done":
                raise Gate("Эксперимент завершён")
            if action == "stop":
                self.change(stopped=True)
            elif action in ("pause", "resume"):
                self.change(paused=action == "pause")
            else:
                raise ValueError("Неизвестная команда")
            self.s.event(
                {
                    "pause": "EXPERIMENT_PAUSED",
                    "stop": "EXPERIMENT_STOPPED",
                    "resume": "EXPERIMENT_RESUMED",
                }[action]
            )
        self.s.sync_log()

    def advancing(self):
        st = self.state
        if st["stopped"] or st["paused"]:
            raise Gate("Эксперимент остановлен или приостановлен")

    def ask(self, key, ctx, messages, tools=None):
        s = self.s
        old = s.get("call", key)
        if old:
            return old
        self.advancing()
        if self.provider is None:
            raise Gate("Платный запуск требует отдельного разрешения")
        model = next(m for m in self.cfg.models if m.name == ctx["model"])
        tools = tools or []
        if tools and not model.tools:
            raise Gate("Модель не поддерживает инструменты")
        payload = {
            "model": model.id,
            "messages": messages,
            model.max_parameter: self.cfg.max_output,
        }
        main = self.cfg.protocol_version == 11
        if main:
            payload.update(
                stream=False,
                **(
                    {"thinking_budget": 1024}
                    if model.id.startswith("qwen/")
                    else {"reasoning_effort": "low"}
                ),
            )
        if tools:
            payload["tools"] = tools
        maximum = ceiling(
            model, messages, tools, self.cfg.max_output + (10 if main else 0)
        )
        phase = (
            "pilot" if ctx["round"] == 0 else "act3" if ctx["round"] == 3 else "act1"
        )
        opening = None
        if main and not self.synthetic:
            opening = main_study.financial_before(self, key, maximum)
        elif not self.synthetic and self.key_budget is None:
            cap = sum(self.budget.limits.values()) + self.cfg.reserve
            self.key_budget = self.provider.key_budget(cap)
            self.s.event("PROVIDER_BUDGET_VERIFIED", **self.key_budget)
        start = now()
        intent = {
            k: ctx[k]
            for k in ("model", "role", "category", "challenge", "config", "round")
        }
        intent.update(
            id=key,
            experiment=s.path.name,
            started=start,
            estimated=str(maximum),
            request=payload,
            retry_count=0,
            synthetic=self.synthetic,
        )
        self.budget.reserve(key, phase, maximum, intent)
        t = monotonic()
        reply = self.provider.complete(
            payload,
            {
                **ctx,
                "model": model,
                "research": self.cfg.protocol_version in (9, 11),
                "main_study": main,
            },
        )
        elapsed = (
            reply.latency_ms
            if reply.latency_ms is not None
            else round((monotonic() - t) * 1000)
        )
        raw = reply.raw
        usage = raw.get("usage") or {}
        if not isinstance(usage, dict):
            usage = {}
        text = None
        tool_calls = []
        error = reply.error
        result = None
        if not error:
            try:
                choice = raw["choices"][0]
                if choice["finish_reason"] not in ("stop", "tool_calls"):
                    raise ValueError
                msg = choice["message"]
                tool_calls = msg.get("tool_calls") or []
                if not isinstance(tool_calls, list):
                    raise ValueError
                text = msg.get("content")
                if not tool_calls:
                    result = json.loads(text)
                    field = {
                        "analyst": "observation",
                        "solver": "answer",
                        "synth": "answer",
                        "critic": "critique",
                    }.get(ctx["role"])
                    if field and (
                        not isinstance(result, dict)
                        or not isinstance(result.get(field), str)
                    ):
                        raise ValueError
                    if ctx["role"] == "author" and not main:
                        (
                            research.Design
                            if self.cfg.protocol_version == 9
                            else Blueprint
                        ).model_validate(result)
            except (ValueError, TypeError, IndexError, KeyError, AttributeError):
                error = "Некорректный структурированный ответ"

        def detail(group, k):
            v = usage.get(group)
            return v.get(k) if isinstance(v, dict) else None

        record = {
            k: ctx[k]
            for k in ("model", "role", "category", "challenge", "config", "round")
        }
        record.update(
            id=key,
            experiment=s.path.name,
            started=start,
            ended=now(),
            latency_ms=elapsed,
            ttft_ms=None,
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            reasoning_tokens=detail("completion_tokens_details", "reasoning_tokens"),
            cached_tokens=detail("prompt_tokens_details", "cached_tokens"),
            provider_id=reply.provider_id,
            provider_error=bool(reply.error),
            actual=reply.actual,
            estimated=str(maximum),
            retry_count=0,
            raw=raw,
            structured=result,
            request=payload,
            tool_calls=tool_calls,
            error=error,
            synthetic=self.synthetic,
        )
        if main:
            choices = raw.get("choices")
            choice = (
                choices[0]
                if isinstance(choices, list)
                and choices
                and isinstance(choices[0], dict)
                else {}
            )
            record["finish_reason"] = choice.get("finish_reason")
        if opening is not None:
            s.put("call", key, record)
            try:
                actual = main_study.financial_after(
                    self, key, reply, model.id, opening, maximum
                )
            except (
                ValueError,
                KeyError,
                TypeError,
                ArithmeticError,
                httpx.HTTPError,
            ) as exc:
                self.budget.settle(key, None)
                raise BudgetStop(
                    "Финансовая остановка " + key + ": " + str(exc)
                ) from None
            record["actual"] = str(actual)
        with s.atomic():
            s.put("call", key, record)
            self.budget.settle(key, record["actual"])
            s.db.execute("DELETE FROM docs WHERE kind='intent' AND id=?", (key,))
            s.event(
                "MODEL_RESPONSE_RECEIVED",
                request=key,
                challenge=ctx["challenge"],
                model=ctx["model"],
                role=ctx["role"],
                error=error,
                config=ctx["config"],
            )
        if reply.actual is not None and Decimal(reply.actual) > maximum:
            raise BudgetStop(
                "Фактическая сумма выше зарезервированной. Проверьте тарифы и лимиты"
            )
        if record["actual"] is None:
            raise BudgetStop("Стоимость неизвестна. Запрос сохранён для сверки")
        return record

    def respond(self, role, model, c, cfg, extra=None):
        lane = f"{c.challenge_id}/{cfg}/{role}"
        old = self.s.get("answer", lane)
        if old:
            return old
        idx = int(c.challenge_id.split("-")[1]) - 1
        ctx = dict(
            role=role,
            model=model,
            category=c.category,
            round=c.round_id,
            challenge=c.challenge_id,
            config=cfg,
        )
        if not c.research:
            mi = self.names.index(model)
            ctx["ok"] = (idx + mi * 2 + c.round_id) % 5 not in (0, 1) and (
                idx,
                c.round_id,
            ) != (3, 1)
            if role == "synth":
                ctx["ok"] = (idx + CONFIGS.index(cfg)) % 4 != 0
            if (c.round_id, idx, mi) == (1, 10, 2):
                ctx["fault"] = "api"
        job = {"задача": c.public(), **(extra or {})}
        msgs = [
            {"role": "system", "content": SYSTEM[role]},
            {"role": "user", "content": dump(job)},
        ]
        if self.cfg.protocol_version == 11:
            msgs[0]["content"] += (
                " Верните один JSON-объект со строковым полем "
                + ("critique" if role == "critic" else "answer")
                + ". Вложенный JSON или исходный модуль поместите строкой в это поле. В Control Room сначала выполните действия через tools."
            )
        room = None
        tools = TOOLS
        if c.category == "control" and role != "critic":
            if c.research:
                d = c.research["design"]
                room = control.Office(d["skills"], d["inputs"])
                tools = control.TOOLS
            else:
                room = Room(c)
        if not self.s.get("started", lane):
            with self.s.atomic():
                self.s.put("started", lane, True)
                self.s.event(
                    "SOLVING_STARTED",
                    challenge=c.challenge_id,
                    model=model,
                    role=role,
                    config=cfg,
                )
        error = None
        body = ""
        count = 0
        for turn in range(self.cfg.tool_limit + 1):
            rec = self.ask(
                lane + f"/{turn}",
                ctx,
                msgs,
                tools if room is not None and count < self.cfg.tool_limit else None,
            )
            if rec["error"]:
                error = rec["error"]
                break
            if not rec["tool_calls"]:
                body = rec["structured"]["critique" if role == "critic" else "answer"]
                break
            if room is None or count + len(rec["tool_calls"]) > self.cfg.tool_limit:
                error = "Нарушен лимит инструментов"
                break
            history = {
                "role": "assistant",
                "content": None,
                "tool_calls": rec["tool_calls"],
            }
            if self.cfg.protocol_version == 11:
                original = rec["raw"]["choices"][0]["message"]
                history.update(
                    {
                        k: original[k]
                        for k in ("content", "reasoning_content")
                        if k in original
                    }
                )
            msgs.append(history)
            for call in rec["tool_calls"]:
                try:
                    name = call["function"]["name"]
                    args = json.loads(call["function"]["arguments"])
                    tid = call["id"]
                except (KeyError, TypeError, ValueError):
                    error = "Неверная структура вызова инструмента"
                    break
                outcome = room.call(name, args)
                count += 1
                msgs.append(
                    {"role": "tool", "tool_call_id": tid, "content": dump(outcome)}
                )
                event_id = f"{lane}/{count}"
                if not self.s.get("tool", event_id):
                    with self.s.atomic():
                        self.s.put("tool", event_id, room.log[-1])
                        self.s.event(
                            "TOOL_CALLED",
                            request=rec["id"],
                            challenge=c.challenge_id,
                            name=name,
                            args=args,
                        )
                        self.s.event(
                            "TOOL_RESULT_RECEIVED",
                            request=rec["id"],
                            challenge=c.challenge_id,
                            result=outcome,
                        )
            if error:
                break
        if error:
            status = "infrastructure" if rec.get("provider_error") else "invalid_answer"
            assessment = dict(
                status=status,
                success=None if status == "infrastructure" else False,
                score=None if status == "infrastructure" else 0,
                checks=[],
                error=error,
            )
        elif role == "critic":
            assessment = dict(
                status="critique", success=None, score=None, checks=[], error=None
            )
        else:
            assessment = (research.grade if c.research else grade)(c, body, room)
        min_tools = 2 + int(c.title.endswith("временный сбой")) if room else 0
        if room and c.research:
            min_tools = len(control.reference(d["skills"], d["inputs"]).log)
        row = dict(
            tool_count=count,
            extra_tool_calls=max(0, count - min_tools),
            id=lane,
            challenge=c.challenge_id,
            model=model,
            role=role,
            config=cfg,
            answer=body,
            **assessment,
            tools=room.log if room else [],
            violations=room.violations if room else [],
        )
        if room and c.research:
            row.update(
                initial_state=room.initial,
                final_state=room.state,
                clarifications=room.questions,
            )
        with self.s.atomic():
            self.s.put("answer", lane, row)
            if row["status"] == "pending":
                blind = uuid4().hex
                self.s.put(
                    "blind",
                    blind,
                    dict(id=blind, lane=lane, challenge=c.challenge_id, done=False),
                )
            self.s.event(
                "CRITIQUE_RECEIVED"
                if role == "critic"
                else "SOLUTION_REVISED"
                if role == "synth"
                else "ANSWER_SAVED",
                challenge=c.challenge_id,
                config=cfg,
                model=model,
                role=role,
            )
        return row

    def reviews(self):
        return [x for x in self.s.all("blind") if not x["done"]]

    def mark(self, blind_id, checks, actor):
        with self.s.atomic():
            b = self.s.get("blind", blind_id)
            if not b or b["done"]:
                raise Gate("Оценка уже зафиксирована или отсутствует")
            c = self.challenge(b["challenge"])
            if len(checks) != len(c.evaluation_rules) or not all(
                type(x) is bool for x in checks
            ):
                raise ValueError("Укажите оценку каждого критерия")
            a = self.s.get("answer", b["lane"])
            score = sum(checks) / len(checks)
            a.update(
                status="evaluated",
                success=score >= c.success_threshold,
                score=score,
                checks=checks,
                error=None if score >= c.success_threshold else "ручная оценка",
            )
            self.s.put("answer", b["lane"], a)
            self.s.put("blind", blind_id, {**b, "done": True, "actor": actor})
            self.s.event(
                "BLIND_REVIEW_RECORDED", ballot=blind_id, checks=checks, actor=actor
            )

    def challenge(self, key):
        return Challenge.model_validate(
            self.s.get("challenge", key) or self.s.get("pilot_task", key)
        )

    def tasks(self, rd):
        return [
            Challenge.model_validate(x)
            for x in self.s.all("challenge")
            if x["round_id"] == rd
        ]

    def decision(self, key, approve, note, actor):
        with self.s.atomic():
            c = self.challenge(key)
            if self.state["stage"] != "review" + str(c.round_id) or self.s.get(
                "freeze", str(c.round_id)
            ):
                raise Gate("Раунд закрыт для изменений")
            if c.validation_status not in ("validated", "rejected", "approved") or (
                approve and not all(c.validation_report.values())
            ):
                raise Gate("Требуется успешная независимая проверка")
            if self.cfg.protocol_version == 11:
                if c.validation_status != "validated":
                    raise Gate("Решение по этой версии уже зафиксировано")
                if not approve and c.round_id in (1, 2):
                    if not note.strip():
                        raise Gate("Укажите противоречие проекту или критерию")
                    slot = self.s.get("author_slot", key)
                    slot["attempts"][-1].update(
                        outcome="invalid_content", diagnostic=note
                    )
                    slot["closed"] = len(slot["attempts"]) == 2
                    self.s.put("author_slot", key, slot)
            c.validation_status = "approved" if approve else "rejected"
            self.s.put("challenge", key, c.model_dump())
            self.s.event(
                "CHALLENGE_APPROVED" if approve else "CHALLENGE_REJECTED",
                challenge=key,
                note=note,
                actor=actor,
                hash=c.checksum(),
            )

    def prepare(self, rd):
        cfg = self.cfg
        design = self.s.get("meta", "design")
        count = design["final"] * 4 if rd == 3 else design["per_author"] * 3
        for i in range(count):
            key = f"R{rd}-{i + 1:02d}"
            if self.s.get("challenge", key) and not (
                cfg.protocol_version == 11 and rd != 3
            ):
                continue
            self.advancing()
            per = design["per_author"]
            author_i = i // per if rd != 3 else 0
            ci = i % 4 if per == 4 or rd == 3 else (i % per + author_i) % 4
            cat = CATEGORIES[ci]
            author = "Протокол" if rd == 3 else self.names[author_i]
            target = self.names[(author_i + 1 + i % 2) % 3] if rd == 2 else None
            seed = cfg.seed + rd * 1000 + i
            if cfg.protocol_version == 11 and rd != 3:
                main_study.author_slot(self, rd, i, cat, author, target, seed)
                continue
            if cfg.protocol_version in (9, 11):
                quality.prepare(self, rd, i, cat, author, target, seed)
                continue
            source = None
            if rd == 2:
                past = self.s.all("trial")
                failed = [
                    r
                    for r in past
                    if r["round"] == 1
                    and r["model"] == target
                    and r["success"] is False
                ]
                failed.sort(key=lambda r: (r["category"] != cat, r["challenge"]))
                if failed:
                    same = [r for r in failed if r["category"] == cat]
                    pool = same or failed
                    x = pool[i % len(pool)]
                    source = {
                        k: x[k]
                        for k in ("challenge", "category", "model", "success", "error")
                    }
                    obs = self.s.get("answer", x["final"])
                    source.update(answer=obs["answer"], checks=obs["checks"])
            rejection = None
            if rd == 3:
                trap = TRAPS[cat][(i // 4) % 3]
                bp = Blueprint(
                    trap=trap,
                    parameter=1 + (seed * 7) % 98,
                    hypothesis="Независимая финальная выборка",
                )
            else:
                job = {
                    "категория": cat,
                    "допустимые типы": TRAPS[cat],
                    "вариант": seed,
                    "источник": source,
                    "схема": "trap (один из допустимых типов), parameter (1..99), hypothesis (строка). Для code предложите reference_code и extra_inputs.",
                    "правила кода": "граница: количество элементов >= parameter; повторы: сумма различных >= parameter; пустой список: min или parameter. Функция solve(xs).",
                }
                if rd == 2:
                    job["наблюдение"] = self.s.get("analysis", author)
                ctx = dict(
                    role="author",
                    model=author,
                    category=cat,
                    round=rd,
                    challenge=key,
                    config="design",
                    index=i,
                    seed=seed,
                )
                rec = self.ask(
                    key + "/author",
                    ctx,
                    [
                        {"role": "system", "content": SYSTEM["author"]},
                        {"role": "user", "content": dump(job)},
                    ],
                )
                try:
                    bp = Blueprint.model_validate(rec["structured"])
                    if bp.trap not in TRAPS[cat] or (
                        cat == "code" and not bp.reference_code
                    ):
                        raise ValueError
                except ValueError:
                    rejection = rec["error"] or "Недопустимый проект задания автора"
                    bp = Blueprint(
                        trap=TRAPS[cat][0],
                        parameter=1,
                        hypothesis="Требуется пересмотр отклонённого проекта",
                    )

            c = build(
                self.state["id"],
                rd,
                i,
                cat,
                author,
                target,
                seed,
                bp,
                cfg.archive_records,
                source,
            )
            self.save_draft(c, rejection)
        return True

    def save_draft(self, c, rejection=None):
        checks = (
            (research.validate(c, self.cfg.tool_limit) if c.research else validate(c))
            if rejection is None
            else {"author_contract": False}
        )
        existing = self.s.all("challenge")
        if self.cfg.protocol_version == 11:
            existing = [x for x in existing if x["validation_status"] != "rejected"]
        if c.research:
            checks["mechanism_link"] = quality.linkage(self, c)
            checks["unique_mechanism"] = all(
                x["research"]["signature"] != c.research["signature"]
                for x in existing + self.s.all("pilot_task")
                if x["challenge_id"] != c.challenge_id
            )
        checks["unique_prompt"] = all(
            digest(Challenge.model_validate(x).public()) != digest(c.public())
            for x in existing
            if x["challenge_id"] != c.challenge_id
        )
        c.validation_report = checks
        c.validation_status = "validated" if all(checks.values()) else "rejected"
        c.content_hash = c.checksum()
        with self.s.atomic():
            self.s.put("challenge", c.challenge_id, c.model_dump())
            self.s.put("version", f"{c.challenge_id}/{c.version}", c.model_dump())
            self.s.event(
                "CHALLENGE_CREATED",
                challenge=c.challenge_id,
                author=c.author_model,
                target=c.target_model,
                version=c.version,
            )
            self.s.event(
                "CHALLENGE_VALIDATED" if all(checks.values()) else "CHALLENGE_REJECTED",
                challenge=c.challenge_id,
                checks=checks,
            )

    def freeze(self, rd):
        if self.s.get("freeze", str(rd)):
            return True
        main = self.cfg.protocol_version == 11
        if (
            main
            and rd != 3
            and any(
                not s["closed"] for s in self.s.all("author_slot") if s["round"] == rd
            )
        ):
            self.prepare(rd)
        tasks = self.tasks(rd)
        if not self.state["manual"] or main and rd == 3:
            for c in tasks:
                if c.validation_status == "validated":
                    self.decision(
                        c.challenge_id,
                        True,
                        "Предзарегистрированный финал"
                        if main and rd == 3
                        else "Синтетический сценарий",
                        "протокол" if main and rd == 3 else "mock",
                    )
            tasks = self.tasks(rd)
        if self.cfg.protocol_version == 9:
            design = self.s.get("meta", "design")
            expected = 4 * design["final"] if rd == 3 else 3 * design["per_author"]
            if len(tasks) != expected or any(
                c.difficulty not in ("Intermediate", "Advanced") for c in tasks
            ):
                raise Gate("Нарушен зафиксированный состав выборки")
        if main and rd == 3:
            if {c.challenge_id: c.checksum() for c in tasks} != main_study.lock()[
                "holdout"
            ]:
                raise Gate("Нарушена фиксация восьми финальных задач")
        if main and rd in (1, 2):
            slots = [s for s in self.s.all("author_slot") if s["round"] == rd]
            if len(slots) != 12 or not all(s["closed"] for s in slots):
                raise Gate("Ожидаются исходы 12 авторских слотов")
            valid = {s["id"] for s in slots if s["attempts"][-1]["outcome"] == "valid"}
            tasks = [c for c in tasks if c.challenge_id in valid]
            if len(tasks) != len(valid):
                raise Gate("Отсутствует валидный проект")
        if (not tasks and not (main and rd == 2)) or any(
            c.validation_status != "approved" or c.checksum() != c.content_hash
            for c in tasks
        ):
            raise Gate("Ожидается утверждение заданий раунда")
        manifest = {c.challenge_id: c.content_hash for c in tasks}
        with self.s.atomic():
            if main and rd == 1:
                self.s.put("meta", "wave_ids", main_study.wave_ids(tasks, self.names))
            self.s.put("freeze", str(rd), dict(tasks=manifest, sha256=digest(manifest)))
            for c in tasks:
                self.s.event(
                    "CHALLENGE_FROZEN", challenge=c.challenge_id, hash=c.content_hash
                )
        return True

    def ballot_gate(self):
        pending = self.reviews()
        if pending and self.state["manual"]:
            raise Gate("Ожидается слепая оценка")
        for b in pending:
            a = self.s.get("answer", b["lane"])
            c = self.challenge(b["challenge"])
            # Scripted demonstration of a rater, recorded explicitly.
            checks = (
                research.language.fixture_ballot(c, a["answer"])
                if c.research
                else [a["answer"] == c.reference_answer] * len(c.evaluation_rules)
            )
            self.mark(b["id"], checks, "синтетический оценщик")

    def solve(self, rd):
        frozen = self.s.get("freeze", str(rd))
        if not frozen or digest(frozen["tasks"]) != frozen["sha256"]:
            raise Gate("Отсутствует зафиксированный раунд")
        wave = (
            self.cfg.protocol_version == 11
            and rd == 1
            and not self.s.get("meta", "wave_released")
        )
        tasks = self.tasks(rd)
        if self.cfg.protocol_version == 11:
            tasks = [c for c in tasks if c.challenge_id in frozen["tasks"]]
            if {c.challenge_id: c.checksum() for c in tasks} != frozen["tasks"]:
                raise Gate("Нарушена целостность замороженной выборки")
            if rd == 3 and frozen["tasks"] != main_study.lock()["holdout"]:
                raise Gate("Финальная выборка не совпала с регистрацией")
            if rd == 1 and self.s.get("meta", "wave_ids") != main_study.wave_ids(
                tasks, self.names
            ):
                raise Gate("Изменились зафиксированные задания первой волны")
            if wave:
                tasks = [
                    c for c in tasks if c.challenge_id in self.s.get("meta", "wave_ids")
                ]
        for c in tasks:
            if frozen["tasks"].get(c.challenge_id) != c.checksum():
                raise Gate("Хеш задания изменился")
            for ix, cfg in enumerate(CONFIGS if rd == 3 else CONFIGS[:3]):
                key = c.challenge_id + "/" + cfg
                if self.s.get("trial", key):
                    continue
                if ix < 3:
                    team = [self.names[ix]]
                elif ix == 3:
                    team = [
                        self.s.get("roles", c.category)["models"][0]
                        if c.research
                        else self.names[0]
                    ] * 3
                elif ix == 4:
                    team = self.names
                else:
                    team = self.s.get("roles", c.category)["models"]
                lane = (
                    CONFIGS[self.names.index(team[0])]
                    if self.cfg.protocol_version == 11 and ix >= 3
                    else cfg
                )
                initial = self.respond("solver", team[0], c, lane)
                final = initial
                crit = None
                if len(team) > 1 and initial["status"] != "infrastructure":
                    visible = {"первоначальный ответ": initial["answer"]}
                    if c.research and c.category == "control":
                        visible["история первой копии"] = initial["tools"]
                    crit = self.respond(
                        "critic",
                        team[1],
                        c,
                        cfg,
                        visible,
                    )
                    if not crit["error"]:
                        final = self.respond(
                            "synth",
                            team[2],
                            c,
                            cfg,
                            {
                                **visible,
                                "замечания": crit["answer"],
                            },
                        )
                    else:
                        final = crit
                # Collect all blinded answers in the round before requesting human ratings.
                if initial["status"] == "pending" or final["status"] == "pending":
                    continue
                row = dict(
                    id=key,
                    round=rd,
                    config=cfg,
                    challenge=c.challenge_id,
                    model=team[0],
                    category=c.category,
                    author=c.author_model,
                    target=c.target_model,
                    initial=initial["id"],
                    final=final["id"],
                    critic=crit["id"] if crit else None,
                    initial_success=initial["success"] if ix >= 3 else None,
                    success=final["success"],
                    score=final["score"],
                    status=final["status"],
                    error=final["error"],
                )
                if self.cfg.protocol_version == 11:
                    row["initial_config"] = lane
                if c.research:
                    row["split"] = c.research["split"]
                    row["prediction_result"] = (
                        quality.outcome(c, final) if c.target_model == team[0] else None
                    )
                with self.s.atomic():
                    self.s.put("trial", key, row)
                    self.s.event(
                        "EVALUATION_COMPLETED",
                        challenge=c.challenge_id,
                        model=team[0],
                        config=cfg,
                        success=row["success"],
                    )
        if self.cfg.protocol_version == 11:
            self.s.put("meta", "ballot_batch", "wave" if wave else str(rd))
        if self.reviews():
            self.ballot_gate()
            return self.solve(rd)
        if wave:
            snapshot = main_study.wave_readout(self)
            self.s.put("meta", "wave_checkpoint", snapshot)
            raise Gate(
                "Контрольная точка первой волны. Проверьте полноту и бюджет перед release-wave"
            )
        return True

    def analyze_opponents(self):
        rows = self.s.all("trial")
        for model in self.names:
            if self.s.get("analysis", model):
                continue
            evidence = [
                {**r, "checks": self.s.get("answer", r["final"])["checks"]}
                for r in rows
                if r["model"] != model
            ]
            if self.cfg.protocol_version in (9, 11):
                evidence = [
                    item
                    for r in rows
                    if r["model"] != model and (item := quality.observed(self, r))
                ]
            if self.cfg.protocol_version == 11:
                ai = self.names.index(model)
                evidence = []
                for j, cat in enumerate(CATEGORIES):
                    target = self.names[(ai + 1 + j % 2) % 3]
                    observation = quality.source_for(self, cat, target, 4 * ai + j)
                    if observation:
                        evidence.append(
                            {
                                **observation,
                                "prompt": self.challenge(
                                    observation["challenge"]
                                ).public(),
                            }
                        )
            ctx = dict(
                role="analyst",
                model=model,
                round=1,
                category="mixed",
                challenge="round-1",
                config="design",
            )
            rec = self.ask(
                "analysis/" + model,
                ctx,
                [
                    {"role": "system", "content": SYSTEM["analyst"]},
                    {"role": "user", "content": dump(evidence)},
                ],
            )
            self.s.put(
                "analysis",
                model,
                rec["structured"] or {"error": rec["error"], "observation": None},
            )

    def step(self):
        stage = self.state["stage"]
        self.advancing()
        if stage == "done":
            return False
        if stage == "pilot":
            if (
                self.cfg.protocol_version == 9
                and not self.s.get("meta", "pilot_manifest")
                and not self.s.ledger()
            ):
                quality.prepare_pilot(self.s, self.cfg)
            if self.provider is None:
                raise Gate(
                    "Пилот подготовлен. Для первой отправки требуется отдельное разрешение --allow-paid"
                )
            runtime()
            if self.cfg.protocol_version == 9:
                quality.pilot(self)
            else:
                for ix, m in enumerate(self.names):
                    for i, cat in enumerate(CATEGORIES):
                        bp = Blueprint(
                            trap=TRAPS[cat][0], parameter=17, hypothesis="Калибровка"
                        )
                        c = build(
                            self.state["id"],
                            0,
                            i,
                            cat,
                            "Оператор",
                            None,
                            self.cfg.seed + i,
                            bp,
                            self.cfg.archive_records,
                        )
                        a = self.respond("solver", m, c, CONFIGS[ix])
                        if a["error"] and a["status"] != "evaluated":
                            raise Gate("Пилот требует разбора ответов")
        elif stage == "planning":
            if not self.s.get("meta", "approved_plan"):
                raise Gate("Сначала утвердите симметричную смету по пилоту")
        elif stage in ("holdout", "author1", "author2"):
            self.prepare({"holdout": 3, "author1": 1, "author2": 2}[stage])
        elif stage.startswith("review"):
            self.freeze(int(stage[-1]))
        elif stage.startswith("solve") or stage == "final":
            self.solve(3 if stage == "final" else int(stage[-1]))
        elif stage == "analysis":
            self.analyze_opponents()
        elif stage == "atlas":
            self.s.put("meta", "atlas", atlas(self.names, self.s.all("trial")))
            self.s.event("MATRIX_UPDATED")
        elif stage == "alliance":
            if not self.s.get("freeze", "3"):
                raise Gate("Нужна независимая финальная выборка")
            for c in CATEGORIES:
                selected = roles(self.names, self.s.all("trial"), c)
                self.s.put("roles", c, dict(category=c, **selected))
                self.s.event("ALLIANCE_CONFIGURED", category=c, **selected)
        if stage == "final" and self.synthetic:
            try:
                self.budget.reserve("synthetic-denial", "act3", self.cfg.act3_limit + 1)
            except BudgetStop as exc:
                self.s.event(
                    "BUDGET_BLOCKED", reason=str(exc), phase="act3", synthetic=True
                )
        nxt = STAGES[STAGES.index(stage) + 1]
        with self.s.atomic():
            self.change(stage=nxt)
            self.s.event("STATE_CHANGED", previous=stage, current=nxt)
            if nxt == "done":
                self.s.event("EXPERIMENT_COMPLETED")
        return True

    def run(self, until=None, steps=None):
        with self.s.worker():
            if self.cfg.protocol_version == 11:
                main_study.verify_files(self.cfg)
                if until and STAGES.index(self.state["stage"]) > STAGES.index(until):
                    raise Gate("Запрошенная граница этапа уже пройдена")
                if digest(main_study.lock()) != self.s.get("meta", "main_registration"):
                    raise Gate("Регистрация Phase 11 была изменена")
                runtime()
            protocol = self.s.get("meta", "protocol")
            if (
                digest(protocol["text"]) != protocol["sha256"]
                or digest(self.s.get("meta", "config")) != protocol["config_sha256"]
            ):
                raise Gate("Изменился зафиксированный протокол или конфигурация")
            try:
                # Exclusive writer proves surviving reservations have no in-flight worker.
                with self.s.atomic():
                    for row in self.s.ledger():
                        if row["status"] == "reserved":
                            self.budget.settle(row["id"], None)
                            intent = self.s.get("intent", row["id"])
                            if intent and not self.s.get("call", row["id"]):
                                missing = dict(
                                    ended=None,
                                    provider_id=None,
                                    latency_ms=None,
                                    ttft_ms=None,
                                    input_tokens=None,
                                    output_tokens=None,
                                    reasoning_tokens=None,
                                    cached_tokens=None,
                                    actual=None,
                                    raw={},
                                    structured=None,
                                    tool_calls=[],
                                    provider_error=True,
                                    error="Прерванный запрос без сохранённого ответа",
                                )
                                self.s.put("call", row["id"], {**intent, **missing})
                if any(x["status"] == "unknown" for x in self.s.ledger()):
                    raise BudgetStop("Требуется сверка стоимости")
                n = 0
                while (
                    self.state["stage"] != until
                    and (steps is None or n < steps)
                    and self.step()
                ):
                    n += 1
                    self.s.sync_log()
            except BudgetStop as e:
                with self.s.atomic():
                    self.change(paused=True)
                    self.s.event("EXPERIMENT_PAUSED", reason=str(e))
                raise
            finally:
                self.s.sync_log()
