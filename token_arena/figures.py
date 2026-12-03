"""Publication SVGs share the same denominators and model glyphs as the dashboard."""

from html import escape
from textwrap import wrap

TITLES = [
    "Схема эксперимента",
    "Три соперника",
    "Целевое испытание",
    "Три ответа",
    "Матрица взаимных слабостей",
    "Главная диагональ",
    "Совпадение ошибок",
    "Потенциальная компенсация",
    "Коллективное решение",
    "Ответ до и после",
    "Качество и стоимость",
    "Итоги эксперимента",
]
COLORS = ["#D5A758", "#67AFC3", "#A68BD1"]
INK = "#E8E2F0"
MUTED = "#aaa5b9"


def txt(x, y, s, size=26, color=INK, anchor="start"):
    return f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" text-anchor="{anchor}" font-family="DejaVu Sans,sans-serif">{escape(str(s))}</text>'


def line(x, y, u, v, color="#535363", dash="", arrow=False):
    return (
        f'<path d="M{x} {y}L{u} {v}" stroke="{color}" stroke-width="2" fill="none" stroke-dasharray="{dash}" '
        + ('marker-end="url(#arrow)"' if arrow else "")
        + "/>"
    )


def glyph(i, x, y, r):
    if i == 0:
        shape = f'<path d="M0 {-r} L{r} {r * 0.74} H{-r} Z"/>'
    elif i == 1:
        shape = f'<rect x="{-r * 0.8}" y="{-r * 0.8}" width="{r * 1.6}" height="{r * 1.6}"/>'
    else:
        shape = f'<circle r="{r * 0.9}"/>'
    return f'<g transform="translate({x} {y})" fill="#1d1e28" stroke="{COLORS[i]}" stroke-width="3">{shape}</g>'


def fmt(r):
    return (
        f"{100 * r['value']:.0f}% · {r['n']}/{r['d']}"
        if r["value"] is not None
        else "N/A"
    )


def figure(n, d, detail=None):
    names = d["names"]
    a = d["atlas"]
    body = []

    def add(x, y, s, size=26, col=INK):
        body.append(txt(x, y, s, size, col))

    def paragraphs(x, y, strings, width=56):
        for s in strings:
            for part in wrap(str(s), width=width)[:5]:
                add(x, y, part, 23)
                y += 34
            y += 20

    if n in (1, 9):
        labels = (
            ["Вражда", "Познание", "Союз"]
            if n == 1
            else ["Решатель", "Критик", "Синтезатор"]
        )
        subs = (
            ["Два раунда", "Карта ошибок", "Шесть конфигураций"]
            if n == 1
            else (d["roles"][0]["models"] if d["roles"] else ["—"] * 3)
        )
        for i, (lab, sub) in enumerate(zip(labels, subs)):
            x = 195 + 410 * i
            body.extend(
                [
                    glyph(names.index(sub), x, 315, 62)
                    if sub in names
                    else txt(
                        x,
                        342,
                        ("I", "II", "III")[i],
                        79,
                        ("#c76f76", "#d4a35e", "#66aa96")[i],
                        "middle",
                    ),
                    txt(x, 444, lab, 38, INK, "middle"),
                    txt(x, 495, sub, 24, MUTED, "middle"),
                ]
            )
            if i < 2:
                body.append(line(x + 84, 315, x + 313, 315, arrow=True))
        if n == 9 and d["roles"]:
            add(70, 585, "Категория · " + d["labels"][d["roles"][0]["category"]])
    elif n in (2, 8):
        pos = [(640, 226), (265, 520), (1015, 520)]
        labels_xy = {
            (0, 1): (342, 318),
            (1, 0): (500, 397),
            (0, 2): (938, 318),
            (2, 0): (780, 397),
            (1, 2): (640, 577),
            (2, 1): (640, 481),
        }
        for i, (x, y) in enumerate(pos):
            for j, (u, v) in enumerate(pos):
                if i == j:
                    continue
                if n == 2:
                    if j > i:
                        body.append(line(x, y, u, v))
                    continue
                length = ((u - x) ** 2 + (v - y) ** 2) ** 0.5
                dx, dy = (u - x) / length, (v - y) / length
                body.append(
                    line(
                        x + 46 * dx - 10 * dy,
                        y + 46 * dy + 10 * dx,
                        u - 50 * dx - 10 * dy,
                        v - 50 * dy + 10 * dx,
                        COLORS[i],
                        arrow=True,
                    )
                )
                p = a["r"][names[i]][names[j]]
                body.append(
                    txt(
                        *labels_xy[i, j],
                        fmt(p),
                        22,
                        COLORS[i],
                        "middle",
                    )
                )
        for i, (x, y) in enumerate(pos):
            body.extend(
                [glyph(i, x, y, 40), txt(x, y + 82, names[i], 28, COLORS[i], "middle")]
            )
    elif n in (5, 6):
        for j, m in enumerate(names):
            add(490 + 235 * j, 230, m, 24, COLORS[j])
        for i, m in enumerate(names):
            y = 264 + i * 110
            add(100, y + 60, m, 34, COLORS[i])
            for j, model in enumerate(names):
                x = 455 + 235 * j
                cell = a["w"][m][model]
                body.append(
                    f'<rect x="{x}" y="{y}" width="218" height="95" rx="5" fill="{("#493e54" if i == j else "#23242f")}" stroke="{COLORS[i] if i == j else "#30313d"}"/>'
                )
                body.append(
                    txt(
                        x + 109,
                        y + 60,
                        fmt(cell),
                        27,
                        INK if i == j or n == 5 else MUTED,
                        "middle",
                    )
                )
        add(
            100,
            635,
            "Строка — автор. Столбец — решатель. Числитель — провалы.",
            23,
            MUTED,
        )
    elif n == 7:
        for i, (pair, v) in enumerate(a["pairs"].items()):
            y = 235 + i * 125
            add(75, y, pair, 32)
            add(
                75,
                y + 46,
                f"Общих {len(v['common'])} · только у первого {len(v['only_a'])} · у второго {len(v['only_b'])}",
                21,
                MUTED,
            )
            add(890, y, fmt(v["jaccard"]), 32, COLORS[i])
    elif n == 11:
        eco = d["economics"]
        pts = [
            (k, float(v["cost"]), v["quality"]["value"])
            for k, v in eco.items()
            if v["cost"] is not None and v["quality"]["value"] is not None
        ]
        mx = max([c for _, c, _ in pts] + [1]) * 1.1
        for q in (0, 0.25, 0.5, 0.75, 1):
            y = 565 - 320 * q
            body.extend(
                [
                    line(135, y, 810, y, "#30313d"),
                    txt(115, y + 6, f"{q:.0%}", 20, MUTED, "end"),
                ]
            )
        plotted = []
        for i, (label, c, q) in enumerate(pts):
            x, y = 135 + 650 * c / mx, 565 - 320 * q
            near = any(abs(x - u) < 27 and abs(y - v) < 27 for u, v in plotted)
            plotted.append((x, y))
            ly = y + 29 if near else y - 19
            if label.startswith("solo-"):
                body.append(glyph(int(label[-1]) - 1, x, y, 10))
            else:
                body.append(
                    f'<path d="M{x} {y - 9}l9 9-9 9-9-9z" fill="#1d1e28" stroke="#aaa5b9" stroke-width="2"/>'
                )
            body.append(txt(x, ly, str(i + 1), 19, INK, "middle"))
            add(850, 235 + i * 56, f"{i + 1}. {d['configs'][label]}", 20)
        for i in range(5):
            add(120 + 163 * i, 610, f"{mx * i / 4:.0f}", 19, MUTED)
        add(400, 650, "Стоимость, ₽", 22, MUTED)
    elif n in (3, 4, 10) and detail:
        c = detail["task"]
        add(75, 215, c["challenge_id"] + "  /  " + c["title"], 30)
        if n == 3:
            source = c["source_error"]
            paragraphs(
                75,
                290,
                [
                    f"Автор — {c['author_model']}. Цель — {c['target_model']}.",
                    f"Исходное наблюдение — {source['challenge']} · {source['error']}"
                    if source
                    else "Исходная ошибка отсутствует",
                    c["hypothesis"],
                    c["public_prompt"],
                ],
                84,
            )
        elif n == 4:
            rows = [
                v
                for v in detail["answers"]
                if v["role"] == "solver" and v["config"].startswith("solo")
            ]
            for i, row in enumerate(rows[:3]):
                x = 70 + i * 405
                add(x, 315, row["model"], 31, COLORS[i])
                paragraphs(
                    x,
                    375,
                    [
                        row["answer"] or row["error"],
                        "Успех" if row["success"] else "Нет успеха",
                    ],
                    24,
                )
        else:
            rows = [v for v in detail["answers"] if v["config"] == "adaptive"]
            for i, role in enumerate(("solver", "synth")):
                row = next((v for v in rows if v["role"] == role), None)
                if row:
                    add(
                        75 + i * 610,
                        325,
                        "До обсуждения" if not i else "После обсуждения",
                        31,
                        COLORS[i],
                    )
                    paragraphs(
                        75 + i * 610,
                        385,
                        [
                            row["model"],
                            row["answer"],
                            "Успех" if row["success"] else "Ошибка",
                        ],
                        34,
                    )
    else:
        paragraphs(
            75,
            245,
            [
                f"Заданий — {len(d['tasks'])}. Попыток и конфигураций — {len(d['trials'])}.",
                f"Oracle на общей выборке — {fmt(a['oracle'])}.",
                f"Избирательность — {fmt(a['selective'])}.",
                f"Расход по журналу — {d['budget']['known']} ₽.",
            ],
            75,
        )
    label = "СИНТЕТИЧЕСКИЕ ДАННЫЕ" if d["state"]["synthetic"] else "ДАННЫЕ ЭКСПЕРИМЕНТА"
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080" viewBox="0 0 1280 720" role="img">'
        + "<title>"
        + escape(TITLES[n - 1])
        + '</title><defs><marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="8" markerHeight="8" orient="auto"><path d="M0 0L10 5L0 10" fill="#aaa5b9"/></marker></defs>'
        + '<rect width="1280" height="720" fill="#13141c"/>'
        + txt(70, 61, "ZINVERNO LABS   /   TOKEN ARENA", 19, MUTED)
        + txt(1210, 61, label, 17, COLORS[2], "end")
        + txt(70, 141, TITLES[n - 1], 49)
        + line(70, 170, 1210, 170)
        + "".join(body)
        + "</svg>"
    )


def compact_figure(n, d, detail=None):
    """Narrow editorial layout with legible labels at a 360 px placement."""
    body = []
    y = 57

    def write(value, size=23, color=INK, width=42):
        nonlocal y
        for part in wrap(str(value), width=width) or [""]:
            body.append(txt(32, y, part, size, color))
            y += size * 1.45

    def item(label, value):
        nonlocal y
        write(label, 22, MUTED)
        write(value, 26, INK, 36)
        y += 13

    write("TOKEN ARENA  /  ZINVERNO LABS", 18, MUTED)
    write(
        "СИНТЕТИЧЕСКИЕ ДАННЫЕ" if d["state"]["synthetic"] else "ДАННЫЕ ИССЛЕДОВАНИЯ",
        19,
        COLORS[2],
    )
    y += 16
    write(TITLES[n - 1], 35, INK, 27)
    y += 15
    a = d["atlas"]
    names = d["names"]
    if n == 1:
        for title, sub in [
            ("Вражда", "Разведка и целевые задания"),
            ("Познание", "Совпадение и компенсация ошибок"),
            ("Союз", "Проверка шести конфигураций"),
        ]:
            item(title, sub)
    elif n == 2:
        for i, m in enumerate(names):
            body.append(glyph(i, 55, y, 15))
            body.append(txt(88, y + 8, m, 29, COLORS[i]))
            y += 70
    elif n in (3, 4, 10) and detail:
        c = detail["task"]
        write(c["challenge_id"] + " · " + c["title"], 23, COLORS[1])
        if n == 3:
            item("Автор → цель", c["author_model"] + " → " + str(c["target_model"]))
            item("Исходная ошибка", (c["source_error"] or {}).get("challenge", "N/A"))
            item("Гипотеза", c["hypothesis"])
            item("Новое условие", c["public_prompt"])
        else:
            for v in detail["answers"]:
                if (
                    n == 4 and v["role"] == "solver" and v["config"].startswith("solo")
                ) or (
                    n == 10
                    and v["config"] == "adaptive"
                    and v["role"] in ("solver", "synth")
                ):
                    item(
                        v["model"]
                        + " · "
                        + ("До" if v["role"] == "solver" else "После")
                        if n == 10
                        else v["model"],
                        v["answer"] or v["error"],
                    )
                    write(
                        "Нет оценки"
                        if v["success"] is None
                        else "Успех"
                        if v["success"]
                        else "Ошибка",
                        21,
                        MUTED,
                    )
    elif n in (5, 6):
        if n == 5:
            for i, m in enumerate(names):
                write("Автор · " + m, 25, COLORS[i])
                for other in names:
                    write(other + "   " + fmt(a["w"][m][other]))
                y += 13
        else:
            for i, m in enumerate(names):
                item(m, fmt(a["w"][m][m]))
    elif n == 7:
        for pair, v in a["pairs"].items():
            item(
                pair,
                "Жаккар " + fmt(v["jaccard"]) + " · общих " + str(len(v["common"])),
            )
    elif n == 8:
        for i, m in enumerate(names):
            write(m, 25, COLORS[i])
            for other in names:
                if other != m:
                    write("→ " + other + "   " + fmt(a["r"][m][other]))
            y += 14
    elif n == 9:
        selected = d["roles"][0] if d["roles"] else None
        if selected:
            write(d["labels"][selected["category"]], 22, MUTED)
            for r, m in zip(("Решатель", "Критик", "Синтезатор"), selected["models"]):
                item(r, m)
    elif n == 11:
        for k, v in d["economics"].items():
            price = f"{float(v['cost']):.2f} ₽" if v["cost"] is not None else "N/A"
            item(d["configs"][k], fmt(v["quality"]) + "  ·  " + price)
    else:
        item("Задания / попытки", f"{len(d['tasks'])} / {len(d['trials'])}")
        item("Oracle", fmt(a["oracle"]))
        item("Избирательность", fmt(a["selective"]))
        item("Расходы", str(d["budget"]["known"]) + " ₽")
    height = int(y + 22)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 {height}" width="640" height="{height}"><title>{escape(TITLES[n - 1])}</title><rect width="100%" height="100%" fill="#13141c"/>'
        + "".join(body)
        + "</svg>"
    )
