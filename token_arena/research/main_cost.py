"""Prospective physical charges. No credential, transport or database needed."""

import json
from decimal import Decimal as D
from functools import lru_cache
from itertools import permutations
from pathlib import Path

from ..schema import CATEGORIES, Config
from .control import TOOLS
from .main_study import contract
from .sizing import samples, tokens

ROOT = Path(__file__).resolve().parents[2]


def estimate(cfg):
    return calculate(cfg.model_dump_json())


@lru_cache(maxsize=4)
def calculate(cfg_json):
    cfg = Config.model_validate_json(cfg_json)
    profiles = samples(cfg_json)
    hist = json.loads((ROOT / "evidence/phase11/usage.json").read_bytes())
    old = hist["phase10_solver_aggregate"]
    short = {
        (r["model"], r["role"]): int(r["output_tokens"]) for r in hist["phase10_3"]
    }
    models = cfg.models

    def fee(m, inp, out):
        return (D(inp) * m.input + D(out) * m.output) / 1000000

    def scenario(stress):
        parts = dict.fromkeys(
            (
                "authors",
                "repairs",
                "analysts",
                "solvers",
                "final_solos",
                "final_fixed_followup",
                "final_paired_followup",
            ),
            D(0),
        )
        count = dict.fromkeys(parts, 0)
        r2_design = D(0)
        wave_solvers = D(0)
        for cat in CATEGORIES:
            for rd in (1, 2):
                for m in models:
                    inp = tokens(contract(cat, rd)) + 350 + (5000 if rd == 2 else 0)
                    out = 4106 if stress else max(1100, short[m.id, "author"])
                    parts["authors"] += fee(m, inp, out)
                    parts["repairs"] += fee(m, inp + out + 250, out) * (
                        1 if stress else D("0.5")
                    )
                    if rd == 2:
                        r2_design += fee(m, inp, out) + fee(m, inp + out + 250, out) * (
                            1 if stress else D("0.5")
                        )
                    count["authors"] += 1
                    count["repairs"] += 1 if stress else 0.5
        analyst_input = sum(
            max(
                profiles[1, c]["input"],
                old[c]["input"] * cfg.archive_records // (4 * 480)
                if c == "archive"
                else 0,
            )
            + 2300
            for c in CATEGORIES
        )
        for m in models:
            parts["analysts"] += fee(m, analyst_input, 4106 if stress else 1600)
            count["analysts"] += 1

        def session(m, cat, rd, role):
            p = profiles[rd, cat]
            # Archive tokenizers in the old live run measured up to a materially different density.
            inp = (
                max(
                    p["input"],
                    (old[cat]["input"] * cfg.archive_records + 4 * 480 - 1)
                    // (4 * 480),
                )
                if cat == "archive"
                else p["input"] + 100
            )
            tools = cat == "control"
            n = 8 if tools and stress else max(p["calls"], 7) if tools else 1
            out = (
                short[m.id, "solver"]
                if cat == "code"
                else max(
                    (old[cat]["output"] + old[cat]["posts"] - 1) // old[cat]["posts"],
                    1024 if m.id.startswith("qwen/") else 0,
                )
            )
            # Unknown outputs for truncated/archive and Russian sessions need headroom.
            if cat in ("archive", "language"):
                out = (out * 5 + 3) // 4
            if stress:
                out = 4106
            if role == "critic":
                return fee(
                    m, inp + out + (900 if tools else 0), 4106 if stress else 1200
                ), 1
            # Across n turns resend public context, tool schema, earlier results and (when provided) reasoning.
            history = (
                n * inp
                if not tools
                else max(p["tool_input"], n * (inp + tokens(TOOLS)))
                + n * (n - 1) // 2 * (out + 120)
            )
            if role == "synth":
                history += n * (
                    out + (4106 if stress else 1200) + (900 if tools else 0)
                )
            return fee(m, history, n * out), n

        for cat in CATEGORIES:
            for m in models:
                cost, n = session(m, cat, 1, "solver")
                wave_solvers += cost
                parts["solvers"] += 6 * cost
                count["solvers"] += 6 * n
            for rd in (3, 4):
                for m in models:
                    cost, n = session(m, cat, rd, "solver")
                    parts["final_solos"] += cost
                    count["final_solos"] += n

                def follow(critic, synth, cat=cat, rd=rd):
                    c, k = session(critic, cat, rd, "critic")
                    s, n = session(synth, cat, rd, "synth")
                    return c + s, k + n

                c, n = follow(models[1], models[2])
                parts["final_fixed_followup"] += c
                count["final_fixed_followup"] += n

                def paired(team):
                    a, n = follow(team[0], team[0])
                    b, k = follow(team[1], team[2])
                    return a + b, n + k

                c, n = max(paired(team) for team in permutations(models))
                parts["final_paired_followup"] += c
                count["final_paired_followup"] += n
        return {
            "costs": {k: str(v) for k, v in parts.items()},
            "r2_design": str(r2_design),
            "first_wave": str(
                parts["authors"] + parts["repairs"] - r2_design + wave_solvers
            ),
            "posts": count,
            "act1": str(sum(list(parts.values())[:4])),
            "act3": str(sum(list(parts.values())[4:])),
        }

    base = scenario(False)
    stress = scenario(True)
    return {
        "act1": base["act1"],
        "act3": base["act3"],
        "pilot": "154.382903",
        "reserve": "500",
        "central": base,
        "stress": stress,
        "act1_all_repairs": str(D(base["act1"]) + D(base["costs"]["repairs"])),
        "feasible": D(base["act1"]) <= cfg.act1_limit
        and D(base["act3"]) <= cfg.act3_limit,
        "logical_stages": 72 + 8 * 9,
        "method": "phase11_serialized_context_and_role_specific_scenarios",
    }
