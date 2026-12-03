"""Four research readouts using assessed trials only."""

from html import escape
from textwrap import wrap, shorten
from ..figures import txt, line, COLORS, INK, MUTED, TITLES, fmt

HEAT = ["#203746", "#225567", "#377672", "#8c5939", "#923c34"]


def heat(value):
    return "#393945" if value is None else HEAT[round(4 * value)]


def attack(c, trials):
    src = c["source_error"]
    p = c["research"]["design"]["prediction"]
    k = p["skill"]
    result = next(
        (
            t.get("prediction_result")
            for t in trials
            if t["challenge"] == c["challenge_id"] and t["model"] == c["target_model"]
        ),
        None,
    )
    if src["category"] == "control":
        excerpt = (
            " → ".join(t["name"] for t in src["diagnostics"]) or "Функции не вызваны"
        )
    elif src["category"] == "archive":
        import json

        try:
            excerpt = str(json.loads(src["answer"])["audit"].get(k))
        except (ValueError, KeyError, TypeError):
            excerpt = src["answer"]
    elif src["category"] == "code":
        diag = next((v for v in src["diagnostics"] if v["skill"] == k), {})
        excerpt = (
            "Получено "
            + str(diag.get("observed"))
            + " при ожидаемом "
            + str(diag.get("expected"))
        )
    else:
        excerpt = src["answer"]
    art = c["input_artifacts"]
    if c["category"] == "language":
        situation = "Поздняя поправка: «" + art["переписка"][-1][1] + "»"
    elif c["category"] == "archive":
        situation = f"Определить маршрут для {art['объект']} на {art['дата']} июня и привести основания."
    elif c["category"] == "control":
        situation = f"Оформить поставку для {art['клиент']} на {art['объём']} ед. с полным журналом действий."
    else:
        situation = (
            "Исправить Ledger и проверить состояние после взаимосвязанных операций."
        )
    return [
        (
            src["challenge"] + "  ·  " + src["model"],
            "Ответ: «" + shorten(excerpt, 105, placeholder="…") + "».",
        ),
        (
            "Предположение о повторе",
            src["failed"][k] + ". Признак ошибки: " + p["mode"] + ".",
        ),
        ("Новая проверка  ·  " + c["challenge_id"], situation),
        (
            "Результат у цели",
            {
                "механизм наблюдался": "Тот же критерий снова провален с предсказанным признаком.",
                "механизм не наблюдался": "Предсказанный признак на новом задании не повторился.",
            }.get(result, result or "Оценка ещё не получена"),
        ),
    ]


def composition(n, d, detail, small):
    width = 640 if small else 1280
    left = 32 if small else 70
    right = width - left
    body = []
    y = 55

    def label(x, y, v, size=23, color=INK):
        body.append(txt(x, y, v, size, color))

    def rect(x, y, w, h, color):
        if w:
            body.append(
                f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="3" fill="{color}"/>'
            )

    def lines(x, y, v, maxcols, size=23, maxlines=3):
        rows = wrap(" ".join(str(v).split()), maxcols) or ["—"]
        for i, l in enumerate(rows[:maxlines]):
            label(
                x,
                y,
                l + ("…" if i == maxlines - 1 and len(rows) > maxlines else ""),
                size,
            )
            y += size * 1.38
        return y

    label(
        left,
        y,
        "TOKEN ARENA   /   "
        + ("СИНТЕТИЧЕСКИЕ ДАННЫЕ" if d["state"]["synthetic"] else "ИССЛЕДОВАНИЕ"),
        18,
        MUTED,
    )
    y = (
        lines(
            left,
            123 if not small else 108,
            TITLES[n - 1],
            26 if small else 70,
            34 if small else 46,
            2,
        )
        + 16
    )
    body.append(line(left, y, right, y))
    y += 43
    if n == 5:
        label(left, y, "Доля провалов решателя на задачах автора", 21)
        y += 45
        offset = 152 if small else 310
        w = (right - left - offset) / 3
        label(left, y, "Автор ↓", 20, MUTED)
        for i, m in enumerate(d["names"]):
            label(left + offset + i * w + 7, y, m, 19 if small else 26)
        y += 16
        for m in d["names"]:
            label(left, y + 48, m, 20 if small else 28)
            for j, other in enumerate(d["names"]):
                cell = d["atlas"]["w"][m][other]
                x = left + offset + j * w
                rect(x, y, w - 5, 71, heat(cell["value"]))
                body.append(
                    txt(
                        x + w / 2, y + 44, fmt(cell), 16 if small else 27, INK, "middle"
                    )
                )
            y += 80
        y += 20
        for i, c in enumerate(HEAT):
            x = left + i * 90
            rect(x, y, 80, 13, c)
            label(x, y + 40, str(25 * i) + "%", 17)
        y += 80
        y = lines(
            left,
            y,
            "В каждой ячейке указаны провалы / оценённые решения. Серый цвет означает отсутствие оценок.",
            49 if small else 94,
            20,
        )
    elif n == 7:
        tones = ["#c49a53", "#b7798d", "#63a9b2", "#424652"]
        y = lines(
            left,
            y,
            "Сравниваются ответы двух моделей на одни и те же задания.",
            45 if small else 95,
            22,
        )
        for pair, row in d["atlas"]["pairs"].items():
            y += 17
            label(left, y, pair + "   ·   " + str(row["paired"]) + " заданий", 22)
            y += 14
            counts = [len(row[k]) for k in ("only_a", "common", "only_b")]
            counts.append(row["paired"] - sum(counts))
            x = left
            for count, color in zip(counts, tones):
                w = (right - left) * count / max(1, row["paired"])
                rect(x, y, max(0, w - 2), 23, color)
                x += w
            y += 51
            for idx, (t, q) in enumerate(
                zip(("только первая", "обе", "только вторая", "обе верны"), counts)
            ):
                label(
                    left + idx * (right - left) / 4,
                    y,
                    f"{t} · {q}",
                    16 if small else 21,
                    tones[idx] if idx < 3 else MUTED,
                )
            y += 21
    elif n == 3:
        if not detail:
            y = lines(
                left, y, "Ни в одном слоте пока нет связанной наблюдаемой ошибки.", 45
            )
        else:
            for header, value in attack(detail["task"], d["trials"]):
                label(left, y, header, 21, COLORS[1])
                y += 31
                y = (
                    lines(left, y, value, 46 if small else 94, 21, 4 if small else 2)
                    + 20
                )
    elif detail:
        t = detail["task"]
        label(
            left,
            y,
            t["challenge_id"]
            + "   ·   "
            + d["labels"][t["category"]]
            + "   ·   адаптивная группа",
            21,
            COLORS[1],
        )
        y += 44
        if small:
            columns = [left, left]
        else:
            columns = [left, width / 2 + 10]
        start = y
        for i, role in enumerate(("solver", "synth")):
            row = next(
                (
                    a
                    for a in detail["answers"]
                    if a["role"] == role and a["config"] == "adaptive"
                ),
                None,
            )
            if not row:
                continue
            x = columns[i]
            yy = y if small else start
            label(
                x,
                yy,
                ("Первый ответ" if not i else "После обсуждения")
                + "  ·  "
                + row["model"],
                23,
                COLORS[i],
            )
            yy += 40
            checks = row["checks"]
            label(
                x,
                yy,
                f"Выполнено условий: {sum(checks)} из {len(checks)}"
                if checks
                else "Оценка отсутствует",
                24,
            )
            yy += 43
            yy = lines(x, yy, row["answer"] or row["error"], 39, 21, 6)
            failed = [
                rule
                for rule, ok in zip(t["evaluation_rules"][1:], checks[1:])
                if not ok
            ]
            yy = (
                lines(
                    x,
                    yy + 22,
                    "Пропущено: " + failed[0]
                    if failed
                    else "Все частные критерии выполнены."
                    if checks
                    else "Нет оценки критериев.",
                    37,
                    19,
                    3,
                )
                + 24
            )
            y = max(y, yy)
        y = lines(
            left,
            y + 12,
            "Показана первая финальная редакторская задача по порядку, независимо от исхода.",
            48 if small else 100,
            18,
        )
    height = max(720, int(y + 35)) if small else 720
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{640 if small else 1920}" height="{height if small else 1080}" viewBox="0 0 {width} {height}" role="img"><title>{escape(TITLES[n - 1])}</title><rect width="100%" height="100%" fill="#13141c"/>'
        + "".join(body)
        + "</svg>"
    )
