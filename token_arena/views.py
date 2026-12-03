from decimal import Decimal
import json
from .analytics import atlas, economics
from .engine import Engine, CONFIGS, estimate
from .zones import LABELS

STAGE_NAMES = dict(
    pilot="Пилот",
    planning="Планирование",
    holdout="Финальная выборка",
    review3="Проверка финала",
    author1="Разведка",
    review1="Проверка разведки",
    solve1="Решение разведки",
    analysis="Анализ соперников",
    author2="Целевые задания",
    review2="Проверка целевых заданий",
    solve2="Решение целевых заданий",
    atlas="Познание",
    alliance="Назначение ролей",
    final="Союз",
    done="Завершён",
)


def calls(s):
    return [
        json.loads(r[0])
        for r in s.db.execute("""SELECT json_remove(body,'$.raw','$.request','$.structured','$.tool_calls')
                                                     FROM docs WHERE kind='call' ORDER BY id""")
    ]


def summary(s):
    e = Engine(s)
    trials = s.all("trial")
    records = calls(s)
    tasks = [
        json.loads(r[0])
        for r in s.db.execute("""SELECT json_remove(body,'$.input_artifacts','$.hidden_tests','$.reference_answer')
                                                   FROM docs WHERE kind='challenge' ORDER BY id""")
    ]
    if e.cfg.protocol_version == 11:
        tasks = (
            [t for t in tasks if t["validation_status"] == "approved"]
            if e.state["stage"] not in ("review1", "review2", "review3")
            else tasks
        )
    ledger = s.ledger()
    known = sum(
        (Decimal(r["actual"]) for r in ledger if r["actual"] is not None), Decimal(0)
    )
    held = sum(
        (Decimal(r["ceiling"]) for r in ledger if r["actual"] is None), Decimal(0)
    )
    total = e.cfg.pilot_limit + e.cfg.act1_limit + e.cfg.act3_limit + e.cfg.reserve
    design = s.get("meta", "design")
    prep = [r for r in records if r["role"] in ("author", "analyst")]
    opening = (
        Decimal("154.382903")
        if not e.synthetic and e.cfg.protocol_version == 11
        else Decimal(0)
    )
    extra = {}
    if e.cfg.protocol_version == 11:
        from .research.main_study import coverage

        extra = dict(
            author_coverage=coverage(e),
            wave_checkpoint=s.get("meta", "wave_checkpoint"),
        )
    return dict(
        **extra,
        state=e.state,
        protocol_version=e.cfg.protocol_version,
        pilot_readout=s.get("meta", "pilot_readout"),
        names=e.names,
        stages=STAGE_NAMES,
        labels=LABELS,
        trials=trials,
        tasks=tasks,
        atlas=atlas(e.names, trials),
        roles=s.all("roles"),
        economics=economics(trials, records),
        requests=len(records),
        budget=dict(
            known=str(known + opening),
            held=str(held),
            total=str(total),
            remaining=str(total - opening - known - held),
            reserve=str(e.cfg.reserve),
            design_cost=None
            if any(x["actual"] is None for x in prep)
            else str(sum(Decimal(x["actual"]) for x in prep)),
            validation_cost="0",
        ),
        errors=[r for r in records if r["error"]],
        estimate=estimate(
            e.cfg,
            design["per_author"],
            design["final"],
            [r for r in records if r["round"] == 0],
        ),
        events=s.events(),
        categories=list(LABELS),
        configs=dict(
            zip(
                CONFIGS,
                [*e.names, "Самокритика", "Фиксированный союз", "Адаптивный союз"],
            )
        ),
    )


def detail(s, key):
    e = Engine(s)
    c = e.challenge(key)
    return dict(
        task=c.model_dump(),
        answers=[a for a in s.all("answer") if a["challenge"] == key],
        calls=[a for a in calls(s) if a["challenge"] == key],
    )
