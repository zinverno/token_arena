"""Descriptive statistics over persisted, independently evaluated trials."""

from decimal import Decimal
from statistics import median
from .schema import CATEGORIES


def ratio(n, d):
    return {"n": n, "d": d, "value": n / d if d else None}


def atlas(names, trials, category=None, round_id=None):
    rows = [
        r
        for r in trials
        if r["round"] in (1, 2)
        and (category is None or r["category"] == category)
        and (round_id is None or r["round"] == round_id)
    ]
    by = {
        m: {
            r["challenge"]: r
            for r in rows
            if r["model"] == m and r["success"] is not None
        }
        for m in names
    }
    success = {
        m: ratio(sum(r["success"] for r in rs.values()), len(rs))
        for m, rs in by.items()
    }
    w, comp, pairs, diagonal = {}, {}, {}, {}
    for a in names:
        w[a], comp[a] = {}, {}
        for b in names:
            tasks = [r for r in by[b].values() if r["author"] == a]
            w[a][b] = dict(
                **ratio(sum(not r["success"] for r in tasks), len(tasks)),
                ids=[r["challenge"] for r in tasks],
            )
            common = by[a].keys() & by[b].keys()
            fa = {t for t in common if not by[a][t]["success"]}
            fb = {t for t in common if not by[b][t]["success"]}
            comp[a][b] = dict(**ratio(len(fb - fa), len(fb)), ids=sorted(fb - fa))
            if names.index(a) < names.index(b):
                pairs[a + " / " + b] = {
                    "common": sorted(fa & fb),
                    "only_a": sorted(fa - fb),
                    "only_b": sorted(fb - fa),
                    "jaccard": ratio(len(fa & fb), len(fa | fb)),
                    "paired": len(common),
                }
        own = [r for r in by[a].values() if r["author"] == a]
        others = [r for r in by[a].values() if r["author"] != a]
        diagonal[a] = {
            "own": w[a][a],
            "foreign": ratio(sum(not r["success"] for r in others), len(others)),
            "failed": [r["challenge"] for r in own if not r["success"]],
            "categories": {
                c: ratio(
                    sum(not r["success"] for r in own if r["category"] == c),
                    sum(r["category"] == c for r in own),
                )
                for c in CATEGORIES
            },
        }
    complete = set.intersection(*(set(rs) for rs in by.values()))
    targeted = [t for t in sorted(complete) if by[names[0]][t].get("target")]
    selective = [
        t
        for t in targeted
        if not by[by[names[0]][t]["target"]][t]["success"]
        and any(by[m][t]["success"] for m in names)
    ]
    return dict(
        w=w,
        r=comp,
        pairs=pairs,
        success=success,
        diagonal=diagonal,
        selective=dict(**ratio(len(selective), len(targeted)), ids=selective),
        all_failed=sorted(
            t for t in complete if not any(by[m][t]["success"] for m in names)
        ),
        oracle=ratio(
            sum(any(by[m][t]["success"] for m in names) for t in complete),
            len(complete),
        ),
        incomplete=len({r["challenge"] for r in rows} - complete),
    )


def roles(names, trials, category):
    local = atlas(names, trials, category)
    total = atlas(names, trials)

    def rank(v):
        return v["value"] if v["value"] is not None else -1

    solver_local = all(local["success"][m]["d"] >= 3 for m in names)
    source = local if solver_local else total
    solver = max(names, key=lambda n: rank(source["success"][n]))
    rest = [n for n in names if n != solver]
    critic_local = all(local["r"][m][solver]["d"] >= 2 for m in rest)
    comp = local if critic_local else total
    critic = max(rest, key=lambda n: rank(comp["r"][n][solver]))
    return {
        "models": [solver, critic, next(m for m in rest if m != critic)],
        "solver_scope": "категория" if solver_local else "общая выборка",
        "critic_scope": "категория" if critic_local else "общая выборка",
        "success": source["success"][solver],
        "compensation": comp["r"][critic][solver],
    }


def economics(trials, calls):
    out = {}
    for cfg in sorted({r["config"] for r in trials if r["round"] == 3}):
        rows = [r for r in trials if r["round"] == 3 and r["config"] == cfg]
        records = [x for x in calls if x["config"] == cfg and x["round"] == 3]
        shared = {
            (r["challenge"], r["initial_config"])
            for r in rows
            if r.get("initial_config", cfg) != cfg
        }
        records += [
            x
            for x in calls
            if x["round"] == 3
            and x["role"] == "solver"
            and (x["challenge"], x["config"]) in shared
        ]
        paired = [
            r
            for r in rows
            if r["initial_success"] is not None and r["success"] is not None
        ]
        known = [r for r in rows if r["success"] is not None]
        cost = (
            None
            if any(x["actual"] is None for x in records)
            else sum((Decimal(x["actual"]) for x in records), Decimal(0))
        )
        n = sum(r["success"] for r in known)
        repaired = sum(not r["initial_success"] and r["success"] for r in paired)
        extra = [x for x in records if x["role"] in ("critic", "synth")]
        extra_cost = (
            None
            if any(x["actual"] is None for x in extra)
            else sum((Decimal(x["actual"]) for x in extra), Decimal(0))
        )
        times = (
            [
                sum(
                    x["latency_ms"] for x in records if x["challenge"] == r["challenge"]
                )
                for r in rows
            ]
            if all(x["latency_ms"] is not None for x in records)
            else []
        )
        out[cfg] = dict(
            quality=ratio(n, len(known)),
            cost=str(cost) if cost is not None else None,
            per_success=str(cost / n) if n and cost is not None else None,
            requests=len(records),
            tokens=sum(x["input_tokens"] + x["output_tokens"] for x in records)
            if all(
                x["input_tokens"] is not None and x["output_tokens"] is not None
                for x in records
            )
            else None,
            median_ms=median(times) if times else None,
            extra_ms=sum(x["latency_ms"] for x in extra)
            if all(x["latency_ms"] is not None for x in extra)
            else None,
            repaired=repaired,
            spoiled=sum(r["initial_success"] and not r["success"] for r in paired),
            retained=sum(r["initial_success"] and r["success"] for r in paired),
            unresolved=sum(
                not r["initial_success"] and not r["success"] for r in paired
            ),
            cost_per_repair=str(extra_cost / repaired)
            if repaired and extra_cost is not None
            else None,
        )
    return out
