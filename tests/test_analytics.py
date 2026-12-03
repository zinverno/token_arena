import pytest
from token_arena.analytics import atlas, roles, economics

M = ["A", "B", "C"]


def rows(vectors):
    return [
        dict(
            round=1,
            category="archive" if i % 2 else "code",
            author="A",
            target=None,
            model=m,
            challenge=str(i),
            success=v,
        )
        for m, vec in zip(M, vectors)
        for i, v in enumerate(vec)
    ]


def test_pairwise_hand_calculation():
    t = rows(
        [
            [False, True, True, None],
            [False, False, True, False],
            [True, False, False, False],
        ]
    )
    a = atlas(M, t)
    assert a["w"]["A"]["A"]["value"] == 1 / 3
    assert a["r"]["A"]["B"]["value"] == 0.5 and a["r"]["B"]["A"]["value"] == 0
    assert a["pairs"]["A / B"]["jaccard"] == {"n": 1, "d": 2, "value": 0.5}
    assert a["oracle"] == {"n": 3, "d": 3, "value": 1}
    assert a["incomplete"] == 1
    assert atlas(M, t, "archive")["w"]["A"]["B"]["n"] == 2
    assert atlas(M, t, round_id=2)["oracle"]["value"] is None


@pytest.mark.parametrize(
    "v,j,r",
    [
        ([[], [], []], None, None),
        ([[True], [True], [True]], None, None),
        ([[False], [False], [False]], 1, 0),
        ([[True, False], [False, True], [True, True]], 0, 1),
        ([[False, None], [None, False], []], None, None),
    ],
)
def test_edges(v, j, r):
    a = atlas(M, rows(v))
    assert a["pairs"]["A / B"]["jaccard"]["value"] == j
    assert a["r"]["A"]["B"]["value"] == r


def test_targeted_and_heldout_separation():
    t = rows([[False, False], [True, False], [False, False]])
    for row in t:
        row.update(target="A", round=2)
    t.append(dict(t[0], success=True, round=3))
    a = atlas(M, t)
    assert a["selective"]["ids"] == ["0"] and a["all_failed"] == ["1"]
    assert a["diagonal"]["A"]["failed"] == ["0", "1"]
    assert roles(M, [], "code")["models"] == M
    assert roles(M, t, "code")["models"][0] == "B"


def test_cost_includes_failure_and_missing():
    tr = [
        dict(config="team", round=3, initial_success=b, success=f, challenge=str(i))
        for i, (b, f) in enumerate(
            [(False, True), (True, False), (False, False), (True, True)]
        )
    ]
    cs = [
        dict(
            config="team",
            round=3,
            role="synth",
            actual="2",
            challenge=str(i),
            latency_ms=100 * i,
            input_tokens=10,
            output_tokens=4,
        )
        for i in range(4)
    ]
    x = economics(tr, cs)["team"]
    assert (
        x["per_success"] == "4"
        and x["cost_per_repair"] == "8"
        and x["median_ms"] == 150
    )
    assert [x[k] for k in ("repaired", "spoiled", "retained", "unresolved")] == [
        1,
        1,
        1,
        1,
    ]
    for row in tr:
        row["success"] = False
    cs[0]["actual"] = None
    cs[0]["output_tokens"] = None
    x = economics(tr, cs)["team"]
    assert x["per_success"] is None and x["cost"] is None and x["tokens"] is None
