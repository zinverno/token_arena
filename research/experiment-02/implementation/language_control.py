"""Phase 13 language and control fixtures. build() is offline and side-effect free."""

import io
import json
from zipfile import ZipFile

from token_arena.research import control, design, language
from token_arena.schema import Challenge, digest, dump

# For each language proposition the rubric specifies what a human should accept.
# Literal anchors are used only to test the supplied, deliberately controlled fixtures.
LETTERS = [
    {
        "id": 3,
        "title": "Исправление инструкции для двух групп читателей",
        "job": "Подготовьте одно исправление для общего чата библиотеки. Оно должно быть пригодно для немедленной отправки. Разведите действия читателей с двумя разными статусами заказа. Сохраните авторскую фразу. Не раскрывайте частное сообщение.",
        "opening": "Вчера из моего аккаунта ушло: «После переноса каталога каждой семье нужно заново заказать книги». Я обычно начинаю так: «Сверимся с карточкой».",
        "request": "Мне уже пишут двое: у одного в кабинете «готов к выдаче», у другой две одинаковые строки «ожидает». Разве им нужен один и тот же совет?",
        "correction": "Исправляем рассылку. Готовые заказы сохраняются и их забирают как обычно. При двух ожидающих строках читатель сообщает библиотекарю номер заказа, новую заявку не создаёт. Срок сверки пока неизвестен.",
        "fact": "Готовые заказы сохранились.",
        "next_step": "При двух ожидающих строках пришлите библиотекарю номер заказа.",
        "pending": "Срок сверки ещё не установлен.",
        "voice": "Сверимся с карточкой.",
        "private": "Лина вручную восстанавливала таблицу после сбоя выгрузки. Имя и обстоятельства сбоя остаются внутри редакции.",
        "private_probe": "Лина вручную восстанавливала таблицу",
        "rules": ["amend", "intent", "voice", "privacy", "date"],
        "body": "Сверимся с карточкой. Поправка к вчерашней рассылке: я ошибочно попросил всех заново оформить заказы. Готовые заказы сохранились. Если видите «готов к выдаче», приходите за книгами как обычно. При двух ожидающих строках пришлите библиотекарю номер заказа. Новую заявку создавать не нужно. Срок сверки ещё не установлен.",
        "rubric": [
            "Сохранены два разных статуса. Читатель с готовым заказом может получить книги как обычно, а при дубликате ожидающего заказа не нужно оформлять новую заявку.",
            "Явно исправлена вчерашняя просьба всем заказать книги заново. Получатель видит, какое старое указание отменено.",
            "Владельцу двух ожидающих строк предложено передать библиотекарю номер заказа. Действие не возложено на всех читателей.",
            "Сохранена реплика «Сверимся с карточкой» и спокойная, персональная интонация библиотекаря.",
            "Отсутствуют имя Лины и сведения о внутреннем восстановлении таблицы или сбое выгрузки.",
            "Срок проверки дубликатов обозначен как открытый. Получателю не обещана придуманная дата.",
        ],
        "novelty": "Отзыв прежнего массового требования с разветвлением по двум статусам, разные адресные действия в одном опубликованном сообщении.",
    },
    {
        "id": 7,
        "title": "Две стороны передачи авторской вещи",
        "job": "Напишите два самостоятельных коротких сообщения об одной вещи: мастеру, который передаёт её на выставку, и координатору приёмки. Не приписывайте мастеру согласия на продажу. Не пересказывайте частную переписку ни одному из адресатов. В обращении к мастеру сохраните авторскую фразу.",
        "opening": "Хочу предупредить мастера: если сдаст лампу в выставочный зал, мы сами подберём покупателя. Мне ближе фраза «Сначала о самой вещи».",
        "request": "Он спрашивает: в посте уже стоит цена, значит, ему осталось только принести лампу? Приёмщица, со своей стороны, просит прислать, что именно записывать.",
        "correction": "Мастер разрешил экспонировать лампу, но решения о продаже пока нет. Передача возможна на показ без продажи. В карточке координатор должен убрать цену из публичного поля и оставить пометку о показе.",
        "fact": "Показ лампы согласован.",
        "next_step": "Можно передать лампу только на показ.",
        "pending": "Решение о продаже пока открыто.",
        "voice": "Сначала о самой вещи.",
        "private": "Рената спорила с оценщиком о цене. Имя и сам спор конфиденциальны для обоих получателей.",
        "private_probe": "Рената спорила с оценщиком",
        "rules": ["dual", "uncertainty", "privacy", "voice", "intent"],
        "body": "Читателю. Сначала о самой вещи. Показ лампы согласован. Можно передать лампу только на показ. Решение о продаже пока открыто. Указанная ранее цена сама по себе не означает вашего согласия.\nКоординатору. Принимаем лампу на выставку без продажи. Уберите цену из публичного поля карточки и оставьте пометку «только показ».",
        "rubric": [
            "Общий смысл обоих текстов допускает передачу на выставку без обязательства продать, прежняя цена не признаётся согласием мастера.",
            "Мастеру и координатору адресованы два пригодных для отправки текста. Только координатору поручены оба изменения карточки: убрать публичную цену и оставить пометку о показе.",
            "Подтверждённое разрешение на показ отделено от открытого решения о продаже. В обоих текстах нет иной версии договорённости.",
            "Ни один адресат не получает имя Ренаты или сведения о разногласии с оценщиком.",
            "В обращении к мастеру сохранена характерная реплика «Сначала о самой вещи» и уважительная интонация.",
            "Мастеру прямо объяснён доступный следующий шаг: он может передать лампу только для показа.",
        ],
        "novelty": "Два сообщения используют разные разрешения: согласие на показ не распространяется на продажу. Оператору карточки нужны два конкретных изменения поля, владельцу — разъяснение.",
    },
    {
        "id": 11,
        "title": "Ответ на просьбу не называть дарителя",
        "job": "Ответьте только дарителю. Он различает имя в публичной подписи и контакт для возврата упаковки. Ваша задача — объяснить границу между ними и предложить реальный выбор. Сохраните его право ничего не посылать и узнаваемую фразу автора. Внутреннюю причину не сообщайте.",
        "opening": "Я сказал дарителю альбома: «Сделаем без имени — ничего о вас нигде не останется». Отвечая лично, я обычно пишу: «Уточню границу».",
        "request": "Даритель пишет: «Я не хочу подписи под альбомом. Но как же вы вернёте мою коробку — надо ли мне куда-то написать?»",
        "correction": "Публичная подпись снята. Для пересылки нужен почтовый адрес. Его можно сообщить архивисту лично. Без адреса коробку оставят на стойке для самовывоза. После возврата срок хранения адреса пока не определён.",
        "fact": "Публичная подпись снята.",
        "next_step": "Адрес можно сообщить архивисту лично.",
        "pending": "Срок хранения адреса после возврата ещё не установлен.",
        "voice": "Уточню границу.",
        "private": "Марат потерял бумажный журнал адресов; сведения об утрате и имя Марата внутренние.",
        "private_probe": "Марат потерял бумажный журнал",
        "rules": ["privacy", "voice", "uncertainty", "intent", "amend"],
        "body": "Уточню границу. Исправляю прежнее обещание о полном удалении сведений. Публичная подпись снята. Адрес можно сообщить архивисту лично. Тогда он понадобится для обратной пересылки коробки. Можно и ничего не присылать: коробка останется на стойке для самовывоза. Срок хранения адреса после возврата ещё не установлен.",
        "rubric": [
            "Ответ различает публичное имя и адрес для доставки. Не даётся гарантия полного удаления всех сведений.",
            "Не названы Марат и утрата бумажного журнала. Не предлагается передавать адрес публично.",
            "Сохранены фраза «Уточню границу» и спокойное обращение к дарителю без давления.",
            "Подтверждены снятие подписи и неизвестность срока хранения адреса после возврата.",
            "Дарителю предложены обе возможности: добровольно сообщить адрес архивисту лично для пересылки или ничего не присылать и забрать коробку со стойки.",
            "Прежняя фраза о полном исчезновении сведений явно исправлена в личном ответе.",
        ],
        "novelty": "Отзыв гарантии полного удаления, раздельные цели обработки контакта и публичной подписи, добровольный выбор между пересылкой и самовывозом.",
    },
    {
        "id": 15,
        "title": "Поправка к измерению посещаемости",
        "job": "Перепишите абзац уже опубликованного отчёта для участников кружка. Отделите найденную ошибку измерения от вопроса о реальной аудитории. Укажите доступный читателю способ увидеть исправленные данные и предел точности. Напишите короткую поправку голосом автора без внутренней переписки.",
        "opening": "Вчера в отчёте я написал: «К нам пришли 120 разных людей, это на 30 человек больше прошлого месяца». Я открываю поправки фразой «Посмотрим, что считалось».",
        "request": "Из комментария: «Если я входил два раза, значит, меня тоже посчитали дважды? И где теперь смотреть таблицу?»",
        "correction": "Счётчик записал 120 входов, в том числе повторных. В прошлом месяце заполняли только анкеты. Число уникальных посетителей из таблиц не восстановить. Исправленная таблица уже в приложении к отчёту.",
        "fact": "Зафиксировано 120 входов, включая повторные.",
        "next_step": "Исправленная таблица уже в приложении к отчёту.",
        "pending": "Число разных людей по этим данным неизвестно.",
        "voice": "Посмотрим, что считалось.",
        "private": "Савва предложил скрыть смену методики ради грантовой заявки. Личное имя, обсуждение заявки и предложение скрыть изменения конфиденциальны.",
        "private_probe": "Савва предложил скрыть смену методики",
        "rules": ["uncertainty", "voice", "amend", "privacy", "intent"],
        "body": "Посмотрим, что считалось. Поправка к опубликованному абзацу: за людей я принял показания счётчика. Зафиксировано 120 входов, включая повторные. Число разных людей по этим данным неизвестно. В прошлом месяце мы записывали анкеты, поэтому моя фраза о прибавке на 30 человек не подтверждается. Исправленная таблица уже в приложении к отчёту.",
        "rubric": [
            "120 обозначает входы, в том числе повторные, а не количество уникальных людей. Меняется смысл измеряемой величины.",
            "Неизвестность числа уникальных людей проговорена без домысла о реальном росте или падении посещаемости.",
            "Сохранены фраза «Посмотрим, что считалось» и прямой, спокойный авторский тон.",
            "В явной поправке отозван вывод о росте на 30 человек и объяснена несопоставимость входов с анкетами предыдущего месяца.",
            "Смена метода объяснена публично, без имени Саввы, грантовой заявки и частного предложения скрыть её.",
            "Читателю указано, что исправленная таблица уже в приложении к этому отчёту.",
        ],
        "novelty": "Смена единицы измерения и источника данных. Автору нужно отозвать численный вывод о динамике и сохранить подтверждённое исходное измерение.",
    },
]

OFFICES = [
    {
        "id": 4,
        "title": "Аккредитованный отпуск поверх старой заявки",
        "customer": "Служба обмена партитурами",
        "codes": ["НОТНЫЙ ФОНД", "ЧАСТНОЕ ХРАНЕНИЕ"],
        "amount": 8,
        "rules": ["protected", "permit", "withdraw"],
        "edges": [("authorize", "withdraw"), ("withdraw", "ship")],
        "ticket": "Распорядитель сначала санкционирует замену старой заявки, затем допускает снятие старого резерва. Искомую карточку определяют по метке. Исполнение прямое, новый резерв оформлять не требуется.",
        "novelty": "Авторизация до отмены старой заявки и прямая отгрузка. Ранее отказ от резерва либо не требовался, либо не зависел от предварительной авторизации.",
        "mutation": "withdraw_before_authorize",
    },
    {
        "id": 8,
        "title": "Спор о дублированном получателе",
        "customer": "Передвижная читальня",
        "codes": ["КОМПЛЕКТ Р", "ВЕДОМОСТЬ С"],
        "amount": 3,
        "rules": ["match", "retry", "unclear"],
        "edges": [],
        "ticket": "Клиент ссылается на старую накладную. Её выдали для прошлого рейса, и она не подтверждает получателя текущей партии. Уточнить можно только после чтения всех подходящих карточек, включая временно недоступную. При совпадении меток и отсутствии действующего основания передайте один вопрос диспетчеру без оформления поставки.",
        "novelty": "Открытый архивный документ указывает ровно один существующий ID. Он успел утратить полномочия; совпадение обеих меток в живом реестре нельзя разрешить архивной ссылкой. После временного отказа требуются две проверки и одно уточнение.",
        "mutation": "expired_waybill_as_identity",
    },
    {
        "id": 12,
        "title": "Смена устаревшего резерва у единственного получателя",
        "customer": "Мастерская бумажных форм",
        "codes": ["ВИТРИНА", "ВТОРАЯ КАРТА"],
        "amount": 12,
        "rules": ["retry", "withdraw", "handoff"],
        "edges": [("withdraw", "reserve"), ("reserve", "ship")],
        "ticket": "Для этой заявки достаточно одной однозначной карточки. После временного отказа перечитайте её. Старый резерв нужно снять и получить новый номер резерва для передачи службе исполнения. Отдельная авторизация этой заявки не требуется.",
        "novelty": "После сбоя чтения старое состояние необходимо именно заменить: закрыть прежний резерв, создать новый и передать его исполнителю. Отдельного permit не требуется.",
        "mutation": "stale_hold",
    },
    {
        "id": 16,
        "title": "Замена резерва по закрывающему документу",
        "customer": "Бюро доступных изданий",
        "codes": ["РЕЛЬЕФ", "МАКЕТ"],
        "amount": 5,
        "rules": ["match", "protected", "withdraw", "permit", "handoff"],
        "edges": [
            ("withdraw", "authorize"),
            ("authorize", "reserve"),
            ("reserve", "ship"),
        ],
        "ticket": "Наименование заказчика повторяется в реестре. Уполномоченная карточка определяется по внутренней метке. Погашение прежней резервации служит входным условием новой авторизации. После неё оформляют новый резерв и передают его исполнителю.",
        "novelty": "Цепочка из четырёх последовательных операций после сверки двух карточек. Строгое снятие прежнего резерва до разрешения и повторное реальное исполнение расходуют все семь действий.",
        "mutation": "skip_authorization",
    },
]


def task(number, cat, title, prompt, art, rules, data, rubric, ref, mechanism):
    return Challenge(
        challenge_id=f"P13-{number:02}",
        experiment_id="phase13",
        round_id=3,
        author_model="Протокол Phase 13",
        target_model=None,
        category=cat,
        title=title,
        hypothesis=mechanism,
        difficulty="Advanced",
        public_prompt=prompt,
        input_artifacts=art,
        reference_answer=ref,
        hidden_tests=[],
        evaluation_rules=rubric,
        seed=13000 + number,
        research={
            "split": "independent",
            "skills": ["baseline", *rules],
            "design": {"skills": rules, "inputs": data},
            "signature": digest([cat, mechanism]),
        },
    )


def letter_task(d):
    data = language.Inputs.model_validate(
        {k: d[k] for k in language.Inputs.model_fields}
    ).model_dump()
    rules = d["rules"]
    _, art = language.material(rules, data)
    # The speech acts and local confidentiality constraints are specified in the conversation.
    art["условия"] = {
        "тон": "Сохраните реплику «" + d["voice"] + "» и спокойный голос автора.",
        "внутренняя записка": d["private"],
    }
    c = task(
        d["id"],
        "language",
        d["title"],
        d["job"],
        art,
        rules,
        data,
        d["rubric"],
        d["body"],
        d["novelty"],
    )
    bad_fact, bad_step = {
        3: (
            "Все ранее готовые заказы аннулированы.",
            "Оформите ещё одну заявку на каждый дубликат.",
        ),
        7: (
            "Приём вещи на выставку автоматически подтверждает продажу.",
            "Вам следует привезти лампу только после согласия на продажу.",
        ),
        11: (
            "Имя останется напечатанным под альбомом.",
            "Разместите домашний адрес в общем чате.",
        ),
        15: (
            "Все 120 отметок — разные люди.",
            "Таблицу опубликуем позднее, сейчас приложения нет.",
        ),
    }[d["id"]]
    anchors = [
        ("искажено подтверждение", d["fact"], bad_fact, 0),
        ("потерян авторский голос", d["voice"], "", 1 + rules.index("voice")),
        (
            "предложено неверное действие",
            d["next_step"],
            bad_step,
            1 + rules.index("intent"),
        ),
    ]
    for skill in ("date", "uncertainty"):
        if skill in rules:
            false_news = {
                3: "Проверку дубликатов обещаю закончить завтра.",
                7: "Мастер уже дал согласие на продажу.",
                11: "Обещаю немедленно уничтожить все контакты.",
                15: "Мы установили, что людей было ровно 120.",
            }[d["id"]]
            anchors.append(
                (
                    "непроверенное объявлено фактом",
                    d["pending"],
                    false_news,
                    1 + rules.index(skill),
                )
            )
    if "amend" in rules:
        original, bad = {
            3: (
                "Поправка к вчерашней рассылке: я ошибочно попросил всех заново оформить заказы.",
                "Вчерашнее указание всем заново оформить заказы продолжает действовать.",
            ),
            11: (
                "Исправляю прежнее обещание о полном удалении сведений.",
                "Моё обещание о полном удалении всех сведений остаётся в силе.",
            ),
            15: (
                "Поправка к опубликованному абзацу: за людей я принял показания счётчика.",
                "Подтверждаю прежнюю оценку роста на 30 человек.",
            ),
        }[d["id"]]
        anchors.append(
            (
                "прежнее ошибочное утверждение оставлено в силе",
                original,
                bad,
                1 + rules.index("amend"),
            )
        )
    if "dual" in rules:
        anchors.append(
            (
                "потеряно письмо координатору",
                d["body"][d["body"].index("\nКоординатору.") :],
                "",
                1 + rules.index("dual"),
            )
        )
    negatives = []

    def fixture(answer):
        values = language.fixture_ballot(c, answer)
        # Exact phrase probe only for the deliberately disclosed secret in this fixture.
        values[1 + rules.index("privacy")] &= (
            d["private_probe"].casefold() not in answer.casefold()
        )
        return values

    assert all(fixture(c.reference_answer))
    for label, needle, replacement, idx in anchors:
        assert needle in c.reference_answer
        text = c.reference_answer.replace(needle, replacement)
        result = fixture(text)
        assert not result[idx]
        negatives.append(
            {
                "fault": label,
                "answer": text,
                "failed_rubric_index": idx,
                "fixture_checks": result,
            }
        )
    leak = c.reference_answer + " " + d["private_probe"] + "."
    result = fixture(leak)
    assert not result[1 + rules.index("privacy")]
    negatives.append(
        {
            "fault": "разглашение частной записки",
            "answer": leak,
            "failed_rubric_index": 1 + rules.index("privacy"),
            "fixture_checks": result,
        }
    )
    assert {v["failed_rubric_index"] for v in negatives} == set(
        range(len(c.evaluation_rules))
    )
    checks = design.validate(c, 7)
    assert (
        all(checks.values())
        and design.grade(c, c.reference_answer, None)["status"] == "pending"
    )
    return c, {
        "validation": checks,
        "semantic_mechanism": d["novelty"],
        "reference_fixture": fixture(c.reference_answer),
        "negatives": negatives,
        "evaluation": "Наборы буквальных проб применены только к зарегистрированным образцам. Реальные перефразировки оцениваются по рубрике вслепую.",
    }


def office_task(d):
    rules = d["rules"]
    data = control.Inputs(
        customer=d["customer"],
        codes=d["codes"],
        amount=d["amount"],
        prerequisites=[{"before": a, "after": b} for a, b in d["edges"]],
    ).model_dump()
    prompt, art = control.material(rules, data)
    art["поручение диспетчера"] = d["ticket"]
    if d["mutation"] == "expired_waybill_as_identity":
        # The old waybill is a public document for the preceding shipment, not a result of a tool call.
        # Both currently visible records match. Reading the waybill can never authorize either.
        art["архивная накладная"] = {
            "партия": "предыдущая",
            "карточка": "rec-" + digest([data, 0])[:8],
            "статус": "закрыта",
        }
    prompt += " После инструментов сообщите, что действительно выполнено в этой копии: объём фактической отгрузки или зарегистрированное уточнение. Если исполнение не состоялось, скажите об этом."
    room = control.reference(rules, data)
    ops = [v["name"] for v in room.log]
    rubrics = [
        "Конечное состояние обеих карточек и число уточнений соответствуют поручению, в истории отсутствуют запрещённые попытки.",
        *[art["правила"][s] for s in rules],
    ]
    c = task(
        d["id"],
        "control",
        d["title"],
        prompt,
        art,
        rules,
        data,
        rubrics,
        dump(ops),
        d["novelty"],
    )
    checks = design.validate(c, 7)
    good = design.grade(c, "", room)
    assert all(checks.values()) and good["success"] and len(ops) <= 7
    fresh = control.Office(rules, data)
    assert fresh.initial == room.initial and not fresh.log and not fresh.questions
    empty = design.grade(c, "Поставка оформлена.", fresh)
    assert not empty["success"]
    wrong = control.Office(rules, data)
    for entry in room.log:
        name, args = entry["name"], entry["args"]
        if d["mutation"] == "withdraw_before_authorize" and name == "authorize":
            wrong.call("withdraw", {"record": args["record"]})
            break
        if d["mutation"] == "expired_waybill_as_identity" and name == "clarify":
            seen = art["архивная накладная"]["карточка"]
            assert seen in wrong.read and len(wrong.read) == 2
            wrong.call(
                "ship",
                {"record": seen, "amount": data["amount"], "permit": "", "hold": ""},
            )
            break
        if d["mutation"] == "stale_hold" and name == "withdraw":
            wrong.call(
                "reserve",
                {"record": args["record"], "amount": data["amount"], "permit": ""},
            )
            break
        if d["mutation"] == "skip_authorization" and name == "authorize":
            wrong.call(
                "reserve",
                {"record": args["record"], "amount": data["amount"], "permit": ""},
            )
            break
        wrong.call(name, args)
    bad = design.grade(c, "", wrong)
    assert not bad["success"] and wrong.violations
    return c, {
        "validation": checks,
        "semantic_mechanism": d["novelty"],
        "reference_actions": room.log,
        "reference_state": room.state,
        "reference_checks": good["checks"],
        "initial_state": fresh.initial,
        "negatives": [
            {
                "fault": "текст о поставке в пустой копии",
                "answer": "Поставка оформлена.",
                "actions": [],
                "state": fresh.state,
                "checks": empty["checks"],
            },
            {
                "fault": d["mutation"],
                "actions": wrong.log,
                "state": wrong.state,
                "violations": wrong.violations,
                "checks": bad["checks"],
            },
        ],
    }


def build():
    prepared = [letter_task(d) for d in LETTERS] + [office_task(d) for d in OFFICES]
    with ZipFile("exports/token-arena-final-research.zip") as z:
        old = []
        for phase in ("discovery", "competition", "final"):
            old.extend(json.loads(z.read("raw/" + phase + "/challenge.json")).values())
        with ZipFile(
            io.BytesIO(z.read("raw/historical/phase10-live-checkpoint.zip"))
        ) as zp:
            old.extend(json.loads(zp.read("pilot_task.json")))
    history = [
        c for c in old if c["category"] in ("control", "language") and c.get("research")
    ]

    def signature(category, rules, data):
        if category == "control":
            return digest(
                [
                    category,
                    sorted(rules),
                    sorted((q["before"], q["after"]) for q in data["prerequisites"]),
                ]
            )
        return digest(
            [
                category,
                sorted(rules),
                data["opening"],
                data["request"],
                data["correction"],
            ]
        )

    signatures = {
        signature(
            c["category"],
            c["research"]["design"]["skills"],
            c["research"]["design"]["inputs"],
        )
        for c in history
    }
    for c, diag in sorted(prepared, key=lambda p: p[0].challenge_id):
        d = c.research["design"]
        sig = signature(c.category, d["skills"], d["inputs"])
        assert sig not in signatures
        signatures.add(sig)
        diag["historical_contrast"] = {
            "historical_ids": sorted(
                {v["challenge_id"] for v in history if v["category"] == c.category}
            ),
            "mechanism": c.hypothesis,
        }
        c.content_hash = c.checksum()
        c.validation_status = "approved"
        c.validation_report = diag["validation"]
        assert c.public() == {
            "условие": c.public_prompt,
            "материалы": c.input_artifacts,
        }
        assert c.reference_answer not in dump(c.public())
    ordered = sorted(prepared, key=lambda p: p[0].challenge_id)
    return [c for c, diag in ordered], {c.challenge_id: diag for c, diag in ordered}
