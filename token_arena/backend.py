from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from urllib.parse import urlsplit
import shutil
import threading
from fastapi import FastAPI, HTTPException
from fastapi.responses import Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from .engine import Engine, Store, Gate, create
from .schema import Config, config
from .views import summary, detail
from .analytics import atlas
from .export import composition, export
from .figures import TITLES


def app(default):
    default = Path(default).resolve()
    api = FastAPI(docs_url=None, redoc_url=None)
    api.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "testserver", "[::1]"],
    )

    @api.middleware("http")
    async def local(request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if (
                origin and urlsplit(origin).netloc != request.headers.get("host")
            ) or request.headers.get("x-arena-action") != "local":
                return Response(status_code=403)
        result = await call_next(request)
        result.headers["Cache-Control"] = "no-store"
        result.headers["X-Content-Type-Options"] = "nosniff"
        return result

    @api.exception_handler(ValueError)
    def invalid(req, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @contextmanager
    def get(run=None, blind=False, write=False):
        if run and (len(run) > 80 or Path(run).name != run or run in (".", "..")):
            raise ValueError("Недопустимый эксперимент")
        path = default.parent / run if run else default
        if path.resolve().parent != default.parent:
            raise ValueError("Недопустимый каталог")
        s = Store(path)
        try:
            if not write:
                s.db.execute("BEGIN")
            e = Engine(s)
            if not blind and (
                e.reviews()
                or (
                    e.state["stage"] == "pilot"
                    and not e.s.get("meta", "pilot_readout")
                    and e.cfg.protocol_version == 9
                    and e.s.db.execute("SELECT 1 FROM ledger LIMIT 1").fetchone()
                )
                or e.state["manual"]
                and e.state["stage"] in ("solve1", "solve2", "final")
            ):
                raise Gate("Во время слепого оценивания результаты закрыты")
            yield e
        finally:
            s.db.close()

    @api.get("/api/runs")
    def runs():
        dirs = sorted(
            p.name
            for p in default.parent.glob("*")
            if not p.is_symlink() and (p / "arena.db").is_file()
        )
        return {
            "runs": dirs,
            "default": default.name,
            "figures": TITLES,
            "config": config().model_dump(mode="json"),
        }

    @api.post("/api/create")
    def new(body: dict):
        cfg = Config.model_validate(body.get("config", {}))
        if body.get("mode") not in ("demo", "manual", "research"):
            raise ValueError("Неизвестный режим")
        id = ("research-" if body["mode"] == "research" else "demo-") + uuid4().hex[:10]
        s = create(
            default.parent / id,
            cfg,
            synthetic=body["mode"] != "research",
            manual=body["mode"] == "manual",
        )
        s.db.close()
        return {"id": id}

    @api.get("/api/progress")
    def progress(run: str | None = None):
        with get(run, True) as e:
            return {"seq": e.s.db.execute("SELECT MAX(seq) FROM events").fetchone()[0]}

    @api.get("/api/ballot")
    def ballot(run: str | None = None):
        with get(run, True) as e:
            pending = e.reviews()
            active = e.state["manual"] and e.state["stage"] in (
                "solve1",
                "solve2",
                "final",
            )
            if (
                e.state["stage"] == "pilot"
                and e.cfg.protocol_version == 9
                and e.s.db.execute("SELECT 1 FROM ledger LIMIT 1").fetchone()
            ):
                required = 3 * len(e.s.all("pilot_task"))
                if (
                    e.s.db.execute(
                        "SELECT COUNT(*) FROM docs WHERE kind='answer' AND id LIKE 'R0-%'"
                    ).fetchone()[0]
                    < required
                ):
                    return {"waiting": True, "synthetic": e.synthetic}
            if active and e.cfg.protocol_version == 11:
                batch = (
                    "wave"
                    if e.state["stage"] == "solve1"
                    and not e.s.get("meta", "wave_released")
                    else {"solve1": "1", "solve2": "2", "final": "3"}[e.state["stage"]]
                )
                if e.s.get("meta", "ballot_batch") != batch:
                    return {"waiting": True, "synthetic": e.synthetic}
            if not pending:
                return {"waiting": active, "synthetic": e.synthetic}
            b = pending[0]
            c = e.challenge(b["challenge"])
            return dict(
                id=b["id"],
                pending=len(pending),
                prompt=c.public_prompt,
                materials=c.input_artifacts if c.research else {},
                rules=c.evaluation_rules,
                answer=e.s.get("answer", b["lane"])["answer"],
                synthetic=e.synthetic,
            )

    @api.post("/api/ballot")
    def vote(body: dict, run: str | None = None):
        with get(run, True, True) as e:
            e.mark(body["id"], body["checks"], "оператор")
            e.s.sync_log()
        return {"ok": True}

    @api.get("/api/state")
    def state(run: str | None = None):
        with get(run) as e:
            return summary(e.s)

    @api.get("/api/atlas")
    def matrix(
        run: str | None = None, category: str | None = None, round_id: int | None = None
    ):
        with get(run) as e:
            return atlas(e.names, e.s.all("trial"), category, round_id)

    @api.get("/api/challenge/{key}")
    def task(key: str, run: str | None = None):
        with get(run) as e:
            return detail(e.s, key)

    @api.post("/api/review")
    def review(body: dict, run: str | None = None):
        with get(run, write=True) as e, e.s.worker():
            if type(body.get("approve")) is not bool:
                raise ValueError("Требуется решение оператора")
            e.decision(
                body["id"], body["approve"], str(body.get("note", "")), "оператор"
            )
            e.s.sync_log()
        return {"ok": True}

    @api.post("/api/control/{action}")
    def control(action: str, run: str | None = None):
        with get(run, True, True) as e:
            if action in ("pause", "stop"):
                e.command(action)
            elif action == "advance":
                if not e.synthetic:
                    raise Gate("Расходы разрешаются только отдельной командой CLI")
                if e.state["paused"]:
                    e.command("resume")
                path = e.s.path

                def work():
                    s = Store(path)
                    try:
                        Engine(s).run()
                    except (ValueError, RuntimeError) as ex:
                        s.event("OPERATOR_REQUIRED", reason=str(ex))
                        s.sync_log()
                    finally:
                        s.db.close()

                threading.Thread(target=work, daemon=True).start()
            else:
                raise ValueError("Неизвестное действие")
        return {"ok": True}

    @api.get("/api/figure/{n}")
    def svg(n: int, run: str | None = None, compact: bool = False):
        if not 1 <= n <= len(TITLES):
            raise HTTPException(404)
        with get(run) as e:
            return Response(
                composition(e.s, summary(e.s), n, compact), media_type="image/svg+xml"
            )

    @api.get("/api/export")
    def archive(run: str | None = None):
        with get(run) as e, TemporaryDirectory() as tmp:
            path = export(e.s, Path(tmp) / "materials")
            zipfile = shutil.make_archive(str(Path(tmp) / "export"), "zip", path)
            return Response(
                Path(zipfile).read_bytes(),
                media_type="application/zip",
                headers={
                    "Content-Disposition": 'attachment; filename="token-arena.zip"'
                },
            )

    api.mount("/", StaticFiles(directory=Path(__file__).with_name("ui"), html=True))
    return api
