import argparse
from pathlib import Path
import sys
from .schema import config, dump
from .engine import create, Engine, Store, Gate, estimate
from .views import summary, calls
from .export import report, export
from .budget import money
from . import sandbox


def approve_plan(e, n, f):
    if e.state["stage"] != "planning" or e.s.get("meta", "approved_plan"):
        raise Gate("План фиксируется один раз по завершении пилота")
    if e.cfg.protocol_version == 9:
        pilot = e.s.get("meta", "pilot_readout") or {}
        if not pilot.get("compatible") or not any(
            g["observed_spread"] for g in pilot["by_sample"].values()
        ):
            raise Gate(
                "Пилот не подтвердил совместимость или различимость. Нужен новый независимо зафиксированный протокол."
            )
        if n != 4 or f < 2:
            raise Gate(
                "Phase 9 сохраняет 24 задания и минимум два финальных на категорию"
            )
    plan = estimate(e.cfg, n, f, [r for r in calls(e.s) if r["round"] == 0])
    if not plan["feasible"]:
        raise Gate("Смета превышает лимит. Сократите дизайн симметрично")
    with e.s.atomic():
        e.s.put("meta", "design", dict(per_author=n, final=f))
        e.s.put("meta", "approved_plan", plan)
        e.s.event("PLAN_APPROVED", **plan)
    e.s.sync_log()
    return plan


def main():
    parser = argparse.ArgumentParser(
        description="Token Arena · локальная исследовательская лаборатория"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    for name in (
        "prepare-main",
        "release-wave",
        "checkpoint",
        "demo",
        "pilot",
        "run",
        "resume",
        "estimate",
        "report",
        "export",
        "serve",
        "pause",
        "stop",
        "approve-plan",
        "reconcile",
        "revise",
    ):
        p = sub.add_parser(name)
        p.add_argument(
            "--dir",
            default="runs/phase11-main"
            if name in ("prepare-main", "release-wave", "checkpoint")
            else "runs/phase9-pilot"
            if name == "pilot"
            else "runs/phase9-demo",
        )
        if name in ("demo", "pilot", "estimate"):
            p.add_argument("--config", default="configs/phase9.json")
        if name in ("pilot", "run", "resume"):
            p.add_argument(
                "--allow-paid",
                action="store_true",
                help="Разрешить расходы подтверждённого ключа",
            )
        if name in ("run", "resume"):
            p.add_argument(
                "--until",
                choices=(
                    "review1",
                    "solve1",
                    "analysis",
                    "review2",
                    "solve2",
                    "final",
                    "done",
                ),
            )
            p.add_argument(
                "--dedicated-one-time-key",
                action="store_true",
                help="Основной ключ с разовым лимитом используется только для этого запуска",
            )
        if name == "demo":
            p.add_argument("--manual", action="store_true")
        if name == "estimate" or name == "approve-plan":
            p.add_argument("--per-author", type=int, choices=(2, 4), default=4)
            p.add_argument("--final", type=int, choices=(1, 2, 3), default=3)
        if name == "export":
            p.add_argument("--out", required=True)
            p.add_argument("--png", action="store_true")
            p.add_argument("--compact", action="store_true")
        if name == "reconcile":
            p.add_argument("request")
            p.add_argument("rub")
            p.add_argument("--receipt", required=True)
        if name == "revise":
            p.add_argument("challenge")
            p.add_argument("blueprint", type=Path)
        if name == "serve":
            p.add_argument("--port", type=int, default=8765)
    a = parser.parse_args()
    try:
        if a.cmd == "doctor":
            print(
                "Python",
                sys.version.split()[0],
                "· SQLite · контейнер",
                sandbox.runtime(),
            )
            return
        path = Path(a.dir)
        if a.cmd == "estimate":
            if (path / "arena.db").is_file():
                e = Engine(Store(path))
                print(
                    dump(
                        estimate(
                            e.cfg,
                            a.per_author,
                            a.final,
                            [r for r in calls(e.s) if r["round"] == 0],
                        )
                    )
                )
            else:
                print(dump(estimate(config(a.config), a.per_author, a.final)))
            return
        if a.cmd == "serve":
            from .backend import app
            import uvicorn

            uvicorn.run(app(path), host="127.0.0.1", port=a.port)
            return
        if a.cmd == "prepare-main":
            from .research.main_study import verify_files

            cfg = config("configs/phase11.json")
            verify_files(cfg)
            s = create(path, cfg, synthetic=False)
            e = Engine(s)
            e.run(until="author1")
            print(
                dump(
                    {
                        "stage": e.state["stage"],
                        "holdout": s.get("freeze", "3"),
                        "paid_requests": 0,
                    }
                )
            )
            return
        if a.cmd == "demo":
            s = create(path, config(a.config), manual=a.manual)
        elif a.cmd == "pilot" and not path.exists():
            s = create(path, config(a.config), synthetic=False)
        else:
            s = Store(path)
        e = Engine(s, paid=getattr(a, "allow_paid", False))
        if e.cfg.protocol_version == 11:
            if a.cmd in ("revise", "reconcile", "approve-plan"):
                raise Gate(
                    "Ручная подмена, изменение плана и ручная сумма недоступны в Phase 11"
                )
            if a.cmd == "pilot":
                raise Gate("Используйте prepare-main в новом каталоге")
            if getattr(a, "allow_paid", False) and not getattr(
                a, "dedicated_one_time_key", False
            ):
                raise Gate("Подтвердите одноразовый выделенный основной ключ")
        if a.cmd == "release-wave":
            from .research.main_study import release_wave

            release_wave(e)
            print("Первая волна принята")
            return
        if a.cmd == "checkpoint":
            print(dump(e.s.get("meta", "wave_checkpoint")))
            return
        if a.cmd == "pilot" and (e.synthetic or e.state["stage"] != "pilot"):
            raise Gate("Нужен реальный эксперимент на этапе пилота")
        if a.cmd in ("demo", "pilot", "resume", "run"):
            if a.cmd == "run" and e.state["stage"] == "pilot":
                raise Gate("Сначала выполните отдельный пилот")
            if a.cmd == "resume" and e.state["paused"]:
                e.command("resume")
            e.run(until="planning" if a.cmd == "pilot" else getattr(a, "until", None))
            print(dump(e.state))
        elif a.cmd in ("pause", "stop"):
            e.command(a.cmd)
        elif a.cmd == "approve-plan":
            with s.worker():
                print(dump(approve_plan(e, a.per_author, a.final)))
        elif a.cmd == "reconcile":
            with s.worker(), s.atomic():
                e.budget.settle(a.request, money(a.rub), reconciliation=True)
                record = s.get("call", a.request)
                if record:
                    record["actual"] = str(money(a.rub))
                    s.put("call", a.request, record)
                s.event("RECEIPT_RECORDED", request=a.request, receipt=a.receipt)
            s.sync_log()
        elif a.cmd == "revise":
            from .zones import Blueprint, build

            with s.worker():
                c = e.challenge(a.challenge)
                if (
                    e.state["stage"] != "review" + str(c.round_id)
                    or c.validation_status != "rejected"
                ):
                    raise Gate("Пересмотр доступен для отклонённого черновика")
                if c.research:
                    from .research.design import (
                        Design as Blueprint,
                        compile_task as build,
                    )
                bp = Blueprint.model_validate_json(a.blueprint.read_bytes())
                new = build(
                    c.experiment_id,
                    c.round_id,
                    int(c.challenge_id.split("-")[1]) - 1,
                    c.category,
                    c.author_model,
                    c.research["intended_target"] if c.research else c.target_model,
                    c.seed,
                    bp,
                    e.cfg.archive_records,
                    c.source_error,
                )
                new.version = c.version + 1
                e.save_draft(new)
            s.sync_log()
        elif a.cmd == "report":
            print(report(summary(s)))
        elif a.cmd == "export":
            print(export(s, a.out, a.png, a.compact))
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
