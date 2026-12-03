"""Verify the publication and reproduce the headline comparisons without dependencies."""
import csv
import hashlib
import json
import math
from collections import Counter
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read_json(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_manifest(study):
    paths = set()
    for line in (study / "SHA256SUMS").read_text().splitlines():
        expected, name = line.split("  ", 1)
        path = (study / name).resolve()
        require(path.is_relative_to(study) and path not in paths, name)
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected, name)
        paths.add(path)
    require(paths == {f for f in study.rglob("*") if f.is_file() and f != study / "SHA256SUMS"}, "manifest coverage")


def study_one(folder):
    rows = read_csv(folder / "RESULTS.csv")
    final = [r for r in rows if r["act"] == "III"]
    by_arm = Counter(r["configuration"] for r in final if r["success"] == "1")
    require(len(rows) == 64 and len({(r["task"], r["configuration"]) for r in final}) == len(final) == 40, "study 1 design")
    require(by_arm == {"Kimi": 4, "GLM": 2, "Qwen": 5, "Самокритика Kimi": 5, "Союз": 4}, "study 1 successes")
    scores = {(r["task"], r["configuration"]): float(r["score"]) for r in final}
    pairs = read_csv(folder / "raw/final/paired.csv")
    require(len({r["task"] for r in pairs}) == len(pairs) == 8, "study 1 pairs")
    for r in pairs:
        for field, arm in (("initial", "Kimi"), ("self", "Самокритика Kimi"), ("alliance", "Союз")):
            require(float(r[field]) == scores[r["task"], arm], r["task"])
    finance = read_json(folder / "raw/final/finance.json")
    calls = read_json(folder / "raw/final/call.json")
    costs = {r["key"]: Decimal(r["actual"]) for r in finance["rows"]}
    require(len(costs) == len(calls) == 109 and costs == {k: Decimal(v["actual"]) for k,v in calls.items()}, "study 1 charges")
    total = sum(costs.values()) + sum(map(Decimal, finance["before_final"].values()))
    require(total == Decimal(finance["global_confirmed"]) == Decimal("798.655991"), "study 1 total")
    print("Study 1:", len(final), "final observations;", dict(by_arm), "| RUB", total)


def study_two(folder):
    rows = read_csv(folder / "RESULTS.csv")
    index = {(r["task"], r["config"]): r for r in rows}
    by_arm = Counter(r["config"] for r in rows if r["success"] == "True")
    require(len(rows) == len(index) == 148 and len({r["task"] for r in rows}) == 16, "study 2 design")
    require(by_arm == {"S1":11, "S2":9, "S3":6, "N1":10, "N2":7, "C1":11, "C2":10, "C3":10, "C4":8, "H1":4}, "study 2 successes")
    pairs = read_csv(folder / "PAIRED_COMPARISONS.csv")
    require(len({(r["contrast"], r["task"]) for r in pairs}) == len(pairs) == 132, "study 2 pairs")
    for r in pairs:
        left, right = (index[r["task"], r[k]] for k in ("left", "right"))
        require(r["left_success"] == left["success"] and r["right_success"] == right["success"], r["task"])
        require(math.isclose(float(r["delta"]), float(left["score"]) - float(right["score"]), abs_tol=1e-12), r["contrast"])
    votes = read_json(folder / "raw/review.json")["votes"]
    marks = {r["answer_id"]: r["checks"] for r in votes}
    require(len(votes) == len(marks) == 36 and all(len(v) == 6 for v in marks.values()), "blind votes")
    for r in rows:
        if r["category"] == "language":
            require(json.loads(r["checks"]) == marks[r["answer_id"]], r["answer_id"])
    charges = read_csv(folder / "raw/financial.csv")
    calls = [json.loads(s) for s in (folder / "raw/call.jsonl").read_text().splitlines()]
    costs = {r["call_id"]: Decimal(r["actual"]) for r in charges}
    require(len(costs) == len(charges) == len(calls) == 390, "study 2 call count")
    require(costs == {c["id"]: Decimal(c["record"]["actual"]) for c in calls}, "study 2 cost reconciliation")
    require(sum(costs.values()) == Decimal("659.168419"), "study 2 total")
    print("Study 2:", len(rows), "observations;", dict(by_arm), "| RUB", sum(costs.values()))


if __name__ == "__main__":
    for directory, verify in (("experiment-01", study_one), ("experiment-02", study_two)):
        folder = ROOT / directory
        verify_manifest(folder)
        verify(folder)
