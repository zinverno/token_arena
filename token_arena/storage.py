import contextlib
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import sqlite3
from .schema import dump


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, directory, create=False):
        self.path = Path(directory)
        if create:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=False)
        if not self.path.is_dir() or (
            not create and not (self.path / "arena.db").is_file()
        ):
            raise ValueError("Эксперимент не найден")
        self.db = sqlite3.connect(
            self.path / "arena.db", timeout=30, isolation_level=None
        )
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS docs(kind TEXT, id TEXT, body TEXT NOT NULL, PRIMARY KEY(kind,id));
            CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, time TEXT, stage TEXT, type TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS ledger(id TEXT PRIMARY KEY, phase TEXT, status TEXT, ceiling TEXT, actual TEXT);
        """)

    @contextlib.contextmanager
    def atomic(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    @contextlib.contextmanager
    def worker(self):
        with (self.path / ".worker").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as e:
                raise ValueError("Оркестратор уже работает") from e
            yield

    def get(self, kind, key, default=None):
        row = self.db.execute(
            "SELECT body FROM docs WHERE kind=? AND id=?", (kind, key)
        ).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, kind, key, body):
        self.db.execute(
            "INSERT INTO docs VALUES (?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body",
            (kind, key, dump(body)),
        )

    def all(self, kind):
        return [
            json.loads(r[0])
            for r in self.db.execute(
                "SELECT body FROM docs WHERE kind=? ORDER BY id", (kind,)
            )
        ]

    def event(self, typ, **data):
        self.db.execute(
            "INSERT INTO events VALUES(NULL,?,?,?,?)",
            (
                now(),
                self.get("meta", "state", {}).get("stage", "init"),
                typ,
                dump(data),
            ),
        )

    def events(self):
        return [
            dict(seq=r[0], time=r[1], stage=r[2], type=r[3], data=json.loads(r[4]))
            for r in self.db.execute("SELECT * FROM events ORDER BY seq")
        ]

    def sync_log(self):
        # SQLite is canonical. Rebuild atomically, including after a crash.
        with (self.path / ".journal-lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            tmp = self.path / "events.jsonl.tmp"
            with tmp.open("w") as out:
                for event in self.events():
                    out.write(dump(event) + "\n")
            os.replace(tmp, self.path / "events.jsonl")

    def ledger(self):
        return [dict(r) for r in self.db.execute("SELECT * FROM ledger ORDER BY rowid")]
