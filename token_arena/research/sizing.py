"""Planning estimates in RUB. Authorization always uses the separate per-request byte ceiling."""

from decimal import Decimal as D
from itertools import permutations
from functools import lru_cache
from ..schema import CATEGORIES, dump, Config
from ..zones import SYSTEM
from . import design, control
from .protocol import pilot_archive_count


def tokens(value):
    return (len(dump(value).encode()) + 2) // 3


@lru_cache(maxsize=12)
def samples(cfg_json):
    cfg = Config.model_validate_json(cfg_json)
    profiles = {}
    for rd in (0, -1, 1, 3, 4, 5):
        for i, cat in enumerate(CATEGORIES):
            slot = i + (4 if rd == -1 else max(0, rd - 3) * 4)
            seed = cfg.seed + slot + (7000 if rd <= 0 else 3000 if rd >= 3 else 1000)
            bp = (
                design.holdout(cat, rd - 3, seed, live=True)
                if rd >= 3
                else design.specimen(cat, max(rd, 0), slot, seed)
            )
            c = design.compile_task(
                "sizing",
                min(3, max(rd, 0)),
                slot,
                cat,
                "Протокол",
                None,
                seed,
                bp,
                pilot_archive_count(cfg) if rd <= 0 else cfg.archive_records,
            )
            msg = [
                {"role": "system", "content": SYSTEM["solver"]},
                {"role": "user", "content": dump({"задача": c.public()})},
            ]
            base = tokens(msg)
            profile = {
                "input": base,
                "bytes": len(dump(msg).encode()),
                "author_input": tokens(design.contract(cat, 1)) + 350,
                "author_output": min(cfg.max_output, tokens(bp.model_dump()) + 360),
                "calls": 1,
                "tool_input": 0,
            }
            if cat == "control":
                log = control.reference(bp.skills, bp.inputs).log
                profile["calls"] = min(cfg.tool_limit, len(log)) + 1
                history = list(msg)
                total = 0
                for j in range(profile["calls"]):
                    total += tokens(
                        [history, control.TOOLS if j < cfg.tool_limit else []]
                    )
                    if j < len(log):
                        call = log[j]
                        tid = str(j)
                        history.extend(
                            [
                                dict(
                                    role="assistant",
                                    content=None,
                                    tool_calls=[
                                        {
                                            "id": tid,
                                            "type": "function",
                                            "function": {
                                                "name": call["name"],
                                                "arguments": dump(call["args"]),
                                            },
                                        }
                                    ],
                                ),
                                dict(
                                    role="tool",
                                    tool_call_id=tid,
                                    content=dump(call["result"]),
                                ),
                            ]
                        )
                profile["tool_input"] = total
            profiles[rd, cat] = profile
    return profiles


def estimate(cfg, per_author, final, pilot):
    profiles = samples(cfg.model_dump_json())
    models = cfg.models

    def fee(m, i, o):
        return (D(i) * m.input + D(o) * m.output) / 1000000

    def measured(m, cat, role):
        rows = [
            r
            for r in pilot
            if r["model"] == m.name and r["category"] == cat and r["role"] == role
        ]
        if not rows or any(r["actual"] is None or r["error"] for r in rows):
            return D(0)
        sessions = {
            key: sum(D(r["actual"]) for r in rows if r["challenge"] == key)
            for key in {row["challenge"] for row in rows}
        }
        scale = (
            D(cfg.archive_records) / pilot_archive_count(cfg)
            if cat == "archive"
            else D(1)
        )
        return max(sessions.values()) * D("1.25") * scale

    def unit(m, cat, rd, role="solver"):
        p = profiles[rd, cat]
        out = min(
            cfg.max_output,
            {"code": 1650, "archive": 790, "language": 640, "control": 340}[cat],
        )
        # Visible completion and reasoning share the provider's single output cap.
        if role == "author":
            return max(
                fee(
                    m, p["author_input"] + (2100 if rd != 0 else 0), p["author_output"]
                ),
                measured(m, cat, role),
            )
        if role == "critic":
            return fee(
                m,
                p["input"] + out + (720 if cat == "control" else 0),
                min(cfg.max_output, 600),
            )
        inp = p["tool_input"] or p["input"]
        turns = p["calls"]
        history = (
            (out + 600 + (720 if cat == "control" else 0)) * turns
            if role == "synth"
            else 0
        )
        return max(
            fee(m, inp + history, out * turns),
            measured(m, cat, "solver") + fee(m, history, 0),
        )

    p_cost = sum(
        unit(m, c, rd) for rd in (0, -1) for m in models for c in CATEGORIES
    ) + sum(unit(m, "code", 0, "author") for m in models)
    if pilot and all(r["actual"] is not None for r in pilot):
        p_cost = sum(D(r["actual"]) for r in pilot)
    # Two opponents, up to 12 discovery failures each; charge for original input excerpts and diagnostics.
    analyst_input = (
        sum(
            (profiles[1, c]["input"] if c != "archive" else 1800) + 1800
            for c in CATEGORIES
        )
        * 6
    )
    act1 = sum(fee(m, analyst_input, min(cfg.max_output, 800)) for m in models)
    for i, m in enumerate(models):
        for j in range(per_author):
            c = CATEGORIES[j if per_author == 4 else (j + i) % 4]
            act1 += 2 * (unit(m, c, 1, "author") + sum(unit(x, c, 1) for x in models))
    final_blocks = []
    for rd in range(3, 3 + final):
        block = D(0)
        for c in CATEGORIES:

            def group(team):
                return sum(
                    unit(m, c, rd, r)
                    for m, r in zip(team, ("solver", "critic", "synth"))
                )

            paired = max(
                group(team) + group([team[0]] * 3) for team in permutations(models)
            )
            block += sum(unit(m, c, rd) for m in models) + group(models) + paired
        final_blocks.append(block)
    act3 = sum(final_blocks)
    return dict(
        act1=str(act1),
        act3=str(act3),
        final_blocks=[str(b) for b in final_blocks],
        pilot=str(p_cost),
        reserve=str(cfg.reserve),
        pilot_limit=str(cfg.pilot_limit),
        total_with_reserve=str(act1 + act3 + p_cost + cfg.reserve),
        per_author=per_author,
        final_per_category=final,
        logical_stages=per_author * 18 + final * 48,
        feasible=act1 <= cfg.act1_limit
        and act3 <= cfg.act3_limit
        and p_cost <= cfg.pilot_limit,
        method="serialized_samples_and_pilot_floor"
        if pilot
        else "serialized_samples_no_live_usage",
        assumptions={
            "utf8_bytes_per_input_token": 3,
            "combined_completion_tokens": {
                "code": 1650,
                "archive": 790,
                "language": 640,
                "control_per_turn": 340,
                "critic": 600,
            },
            "reasoning_included": True,
            "cache_discount": False,
            "pilot_margin": "25%",
            "analyst_input_tokens": analyst_input,
        },
        profiles={
            (
                "pilot_intermediate"
                if rd == 0
                else "pilot_advanced"
                if rd == -1
                else str(rd)
            ): {cat: profiles[rd, cat] for cat in CATEGORIES}
            for rd in (0, -1, 1, 3, 4, 5)
        },
    )
