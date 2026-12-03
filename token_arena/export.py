import csv
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil
from .schema import dump, CATEGORIES
from .analytics import atlas
from .views import summary, detail
from .figures import TITLES, figure, fmt, compact_figure


def composition(s, d, n, compact=False):
    rows = d["trials"]
    if d.get("protocol_version") in (9, 11) and n in (3, 5, 7, 10):
        from .research.figures import composition as research_figure

        key = None
        if n == 3:
            targeted = [r for r in rows if r["round"] == 2 and r.get("target")]
            chosen = min(
                targeted,
                key=lambda t: (t["category"] != "language", t["challenge"]),
                default=None,
            )
            key = chosen["challenge"] if chosen else None
        if n == 10:
            key = next(
                (
                    r["challenge"]
                    for r in rows
                    if r["config"] == "adaptive" and r["category"] == "language"
                ),
                None,
            )
        return research_figure(n, d, detail(s, key) if key else None, compact)

    key = None
    if n == 3:
        key = next((r["challenge"] for r in rows if r["target"]), None)
    if n == 4:
        key = next((r["challenge"] for r in rows if r["round"] == 1), None)
    if n == 10:
        key = next(
            (
                r["challenge"]
                for r in rows
                if r["config"] == "adaptive"
                and r["initial_success"] is False
                and r["success"]
            ),
            None,
        )
        key = key or next(
            (r["challenge"] for r in rows if r["config"] == "adaptive"), None
        )
    renderer = compact_figure if compact else figure
    return renderer(n, d, detail(s, key) if key else None)


def report(d):
    a = d["atlas"]
    lines = [
        "# От вражды до дружбы — один токен",
        "",
        "**Синтетические данные демонстрации.**"
        if d["state"]["synthetic"]
        else "**Данные зарегистрированного эксперимента.**",
        "",
        "## Пролог. Три соперника",
        "",
        ", ".join(d["names"]) + ".",
        "",
        "## Акт I. Вражда",
        "",
        f"Заданий в двух раундах — {sum(t['round_id'] in (1, 2) for t in d['tasks'])}. "
        f"Избирательность целевых заданий — {fmt(a['selective'])}. Полные совместные провалы — "
        + (", ".join(a["all_failed"]) or "нет")
        + ".",
        "",
        "## Акт II. Познание",
        "",
        "| Автор / решатель | " + " | ".join(d["names"]) + " |",
        "|---|---|---|---|",
    ]
    for m in d["names"]:
        lines.append(
            "| "
            + m
            + " | "
            + " | ".join(
                (
                    "0/0 · нет оценок"
                    if d.get("protocol_version") == 11 and not a["w"][m][j]["d"]
                    else fmt(a["w"][m][j])
                )
                for j in d["names"]
            )
            + " |"
        )
    lines += [
        "",
        f"Oracle — {fmt(a['oracle'])}. Заданий без полной тройки оценок — {a['incomplete']}.",
        "",
        "Собственные провалы по моделям",
        "",
        "\n".join(
            "- " + m + " — " + (", ".join(a["diagonal"][m]["failed"]) or "нет")
            for m in d["names"]
        ),
        "",
        "## Акт III. Союз",
        "",
        "| Конфигурация | Успех | Исправлено | Испорчено |",
        "|---|---|---|---|",
    ]
    for k, v in d["economics"].items():
        lines.append(
            f"| {d['configs'][k]} | {fmt(v['quality'])} | {v['repaired']} | {v['spoiled']} |"
        )
    lines += [
        "",
        "## Эпилог. Цена дружбы",
        "",
        "| Конфигурация | Всего, ₽ | ₽ за успех | Медиана, мс | Запросы |",
        "|---|---|---|---|---|",
    ]
    for k, v in d["economics"].items():
        unit = (
            f"{Decimal(v['per_success']):.3f}"
            if v["per_success"] is not None
            else "N/A"
        )
        lines.append(
            f"| {d['configs'][k]} | {v['cost']} | {unit} | {v['median_ms']} | {v['requests']} |"
        )
    lines += [
        "",
        f"Создание и анализ заданий — {d['budget']['design_cost']} ₽. Локальная валидация — 0 ₽ расходов API.",
        "",
        "## Методология и ограничения",
        "",
        "Парные метрики используют только пересечение оценённых задач. "
        "Ошибки инфраструктуры исключены из знаменателей. Ручные оценки и сценарная демонстрация помечены в журнале. "
        "Потенциальная компенсация проверяется отдельно на финальной выборке. Размер выборки ограничивает обобщение.",
        "",
        "Полные матрицы, знаменатели, журнал расходов и исходные ответы находятся в экспорте.",
        "",
    ]
    if d.get("protocol_version") == 11:
        lines.extend(
            [
                "## Покрытие модельного авторства",
                "",
                "| Автор | План | Предложено | Принято | Из них исправлено | Попыток исправления | Отклонено |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for m, v in d["author_coverage"].items():
            lines.append(
                "| "
                + m
                + " | "
                + " | ".join(
                    str(v[k])
                    for k in (
                        "planned",
                        "proposed",
                        "accepted",
                        "repaired",
                        "correction_attempts",
                        "rejected",
                    )
                )
                + " |"
            )
        lines.extend(
            [
                "",
                "Матрица условна на принятии проекта. Различия покрытия и состава задач ограничивают сопоставимость строк. Пустая ячейка имеет знаменатель 0. Стоимость каждой коллективной конфигурации включает полную цену её общего черновика. Физический расход считается по уникальным запросам журнала.",
            ]
        )
    if d.get("protocol_version") == 9:
        from collections import Counter

        levels = Counter(t["difficulty"] for t in d["tasks"])
        splits = Counter(t["research"]["split"] for t in d["tasks"])
        lines.extend(
            [
                "## Проверяемость Phase 9",
                "",
                f"Структурные уровни: Intermediate — {levels['Intermediate']}, Advanced — {levels['Advanced']}, Basic — {levels['Basic']}.",
                f"Во втором раунде {splits['targeted']} слотов со связанной ошибкой и {splits['exploratory']} разведочных.",
                "Самокритика использует решателя адаптивной группы в данной зоне. В диспетчерской критик получает историю первой копии, а синтезатор начинает с исходного состояния.",
                "Примеры с эталонами находятся в EXAMPLES.md, исходные ошибки и исход каждой гипотезы — в attack-chains.json. Обе сметы включены в research-design.json.",
                "",
            ]
        )
        if d["state"]["synthetic"]:
            lines.append(
                "Живые показатели совместимости, затрат и различимости уровней пока отсутствуют. Результаты и расходы этого прогона сгенерированы Mock Provider."
            )
    return "\n".join(lines)


def export(s, path, png=False, compact=False):
    path = Path(path)
    d = summary(s)
    if d["state"]["stage"] != "done":
        raise ValueError("Требуется завершённый эксперимент")
    if path.exists():
        raise ValueError("Каталог экспорта уже существует")
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent, prefix=".export-") as tmp:
        staged = Path(tmp) / "materials"
        staged.mkdir(mode=0o700)
        write_materials(s, d, staged, png, compact)
        staged.rename(path)
    return path


def write_materials(s, d, path, png, compact):
    answers = {r["id"]: r for r in s.all("answer")}
    requests = s.all("call")
    cases = []
    for r in d["trials"]:
        if (
            r["config"] in ("self", "fixed", "adaptive")
            and r["success"] is not None
            and r["initial_success"] is not None
            and r["success"] != r["initial_success"]
        ):
            cases.append(
                {
                    "case": "исправление" if r["success"] else "ухудшение",
                    "trial": r["id"],
                }
            )
    for c in requests:
        answer = answers.get(c["id"].rsplit("/", 1)[0])
        c["evaluation"] = (
            {k: answer[k] for k in ("id", "success", "score", "checks", "error")}
            if answer
            else None
        )
        if c["role"] == "author":
            candidate = s.get(
                "version",
                c["challenge"] + ("/2" if c["id"].endswith("/repair") else "/1"),
            )
            if candidate:
                c["evaluation"] = candidate["validation_report"]
            if d.get("protocol_version") == 11:
                slot = s.get("author_slot", c["challenge"]) or {}
                c["author_outcome"] = next(
                    (a for a in slot.get("attempts", []) if a["request"] == c["id"]),
                    None,
                )
    assets = {
        "summary": d,
        "financial-ledger": s.ledger(),
        "requests": requests,
        "cases": {
            "changes": cases,
            "self_failures": {
                m: v["failed"] for m, v in d["atlas"]["diagonal"].items()
            },
            "selective": d["atlas"]["selective"]["ids"],
            "all_failed": d["atlas"]["all_failed"],
        },
        "answers": s.all("answer"),
        "challenges": s.all("challenge"),
        "versions": s.all("version"),
        "trials": d["trials"],
        "ballots": s.all("blind"),
        "manifests": s.all("freeze"),
        "protocol": s.get("meta", "protocol"),
        "config": s.get("meta", "config"),
        "matrices": {
            str(k): atlas(
                d["names"],
                d["trials"],
                round_id=k if isinstance(k, int) else None,
                category=k if isinstance(k, str) else None,
            )
            for k in [1, 2, *CATEGORIES]
        },
    }
    if d.get("protocol_version") == 11:
        assets["author-slots"] = s.all("author_slot")
        for k in ("receipt", "balance_before", "balance_after"):
            assets[k] = [
                {"id": r[0], "snapshot": json.loads(r[1])}
                for r in s.db.execute(
                    "SELECT id,body FROM docs WHERE kind=? ORDER BY id", (k,)
                )
            ]
    if d.get("protocol_version") in (9, 11):
        from .research.protocol import export_quality

        assets.update(export_quality(s, d))
        (path / "EXAMPLES.md").write_text(assets.pop("examples_markdown"))
    for key, data in assets.items():
        (path / (key + ".json")).write_text(
            dump({"synthetic": d["state"]["synthetic"], "data": data})
        )
    for key in ("trials", "financial-ledger"):
        rows = assets[key]
        if rows:
            with (path / (key + ".csv")).open("w", newline="") as fp:
                writer = csv.DictWriter(fp, fieldnames=["synthetic", *rows[0]])
                writer.writeheader()
                writer.writerows(
                    dict(synthetic=d["state"]["synthetic"], **r) for r in rows
                )
    (path / "REPORT.md").write_text(report(d))
    s.sync_log()
    shutil.copyfile(s.path / "events.jsonl", path / "events.jsonl")
    for n in range(1, len(TITLES) + 1):
        (path / f"figure-{n:02}.svg").write_text(composition(s, d, n, compact))
    if png:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
            size = {
                "width": 960 if compact else 1920,
                "height": 540 if compact else 1080,
            }
            page = browser.new_page(viewport=size)
            for svg in sorted(path.glob("*.svg")):
                page.set_content(
                    "<style>*{margin:0}svg{display:block;width:100%;height:auto}</style>"
                    + svg.read_text()
                )
                page.locator("svg").screenshot(path=svg.with_suffix(".png"))
            browser.close()
    return path
