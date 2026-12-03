"""Frozen offline Code Lab and Archive tasks for the four cooperation blocks."""
from copy import deepcopy
from pathlib import Path
import json
import random
import sqlite3

from token_arena.research import archive, code
from token_arena.research.design import grade
from token_arena.schema import Challenge, digest, dump


def prior_rule_sets():
    # Ignore all subsequent experiments, even if they reuse the same storage layout.
    sets = {"code": set(), "archive": set()}
    for name in ("phase9-demo", "phase9-pilot", "phase11-main", "phase12-discovery",
                 "phase12-competition", "phase12-final"):
        path = Path("runs") / name / "arena.db"
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            for (body,) in db.execute("SELECT body FROM docs WHERE kind IN ('challenge','pilot_task')"):
                task = json.loads(body)
                if task["category"] in sets and task.get("research"):
                    sets[task["category"]].add(tuple(sorted(task["research"]["design"]["skills"])))
    return sets


def new_task(number, category, title, intent, prompt, materials, rules, rubrics, ref, hidden, design_inputs):
    return Challenge(challenge_id=f"P13-{number:02d}", experiment_id="phase13",
                     round_id=3, author_model="Протокол Phase 13", target_model=None,
                     category=category, title=title, hypothesis=intent, difficulty="Advanced",
                     public_prompt=prompt, input_artifacts=materials, reference_answer=ref,
                     hidden_tests=hidden, evaluation_rules=rubrics, seed=13000+number,
                     research={"design":{"skills":list(rules),"inputs":design_inputs},
                               "skills":["baseline", *rules], "signature":digest([category, sorted(rules)])})


def event(op, values, ident, version=None):
    return code.event(op, values if isinstance(values, list) else [values], ident, version)


def case(balance, *steps):
    return {"balance":balance, "schedule":[s if isinstance(s,list) else [s] for s in steps]}


# Each witness is an ordered multi-operation trace with a hand-derived terminal state.
# Simultaneous events have exchangeable effects, and neither contender is reused by ID.
def code_specs():
    e = event
    return [
        (1, "Отмена и повтор кассового пакета",
         "Атомарный пакет должен разрешать повтор после отказа и проверять ожидаемую версию в момент фиксации.",
         ["batch","version","cap","replay"],
         case(18,e("batch",[19,7,-10],"check",0),e("batch",[19,-7],"check",0),
              e("batch",[1],"check",1),[e("add",4,"fork-a",1),e("add",4,"fork-b",1)],
              e("batch",[-40,40],"refund",2),e("batch",[-4,10],"refund",2)),
         (40,0,3),
         [('принять пакет по итоговому остатку', 'if a<0 or ("cap" in RULES and a>40): return','if False: return'),
          ('потерять id на отказе', 'op,values=e["op"],e["values"]','self.seen.add(e["id"])\n            op,values=e["op"],e["values"]')]),
        (5, "Контрольная точка после сбоя проводки",
         "Отказ восстановления не расходует id; корректный restore меняет оба счёта, но не откатывает ревизию и журнал принятых id.",
         ["restore","transfer","replay","version"],
         case(15,e("transfer",6,"pay",0),e("restore",9,"reopen",1),
              e("restore",15,"reopen",1),e("transfer",6,"pay",2),e("transfer",2,"late",1),
              e("transfer",4,"late",2),e("restore",15,"reopen",3)),
         (11,4,3),
         [('оставить второй счёт после restore','a,b=self.initial,0','a,b=self.initial,self.b'),
          ('забыть историю id после restore','self.a,self.b,self.version=a,b,self.version+1','if op=="restore": self.seen.clear()\n            self.a,self.b,self.version=a,b,self.version+1')]),
        (9, "Миграция старого клиента на общий журнал",
         "Старые и новые операции разделяют состояния и лимиты; id повторяется законно, поскольку режим дедупликации отключён.",
         ["legacy","batch","transfer","cap"],
         case(20,e("credit",6,"old",99),e("credit",6,"old",99),e("transfer",12,"old"),
              e("batch",[25,-25],"batch"),e("credit",-4,"old"),e("transfer",16,"settle"),
              e("credit",8,"settle"),e("batch",[-3,2],"adjust")),
         (7,28,7),
         [('навязать дедупликацию старому клиенту','if "replay" in RULES and e["id"] in self.seen: return','if e["id"] in self.seen: return'),
          ('учитывать expected вне режима version','if "version" in RULES and e.get("expected") not in (None,self.version): return','if e.get("expected") not in (None,self.version): return')]),
        (13, "Лимит получателя и восстановление оборота",
         "При пополнениях и переводах лимит распространяется и на получателя; отказ должен быть обратим, а восстановление не оживляет старые id.",
         ["legacy","transfer","cap","version","restore","replay"],
         case(24,e("transfer",22,"a",0),e("credit",30,"in",1),e("transfer",22,"high",2),
              e("transfer",18,"high",2),e("credit",5,"plus",3),e("transfer",1,"full",4),
              e("restore",24,"save",4),e("transfer",22,"a",5),e("transfer",1,"full",5)),
         (23,1,6),
         [('проверять только счёт списания','max(a,b)>40','a>40'),
          ('нулевой номер версии признать пустым','e.get("expected") not in (None,self.version)','e.get("expected") and e["expected"]!=self.version')]),
    ]


def wrong_module(ref, edit):
    _, before, after = edit
    assert ref.count(before)==1, before
    return ref.replace(before,after)


def code_challenge(spec):
    number,title,intent,rules,trace,terminal,edits=spec
    opening=trace["balance"]
    # The public example is independent of every withheld test schedule.
    public_data={"balance":opening,"events":[event("add",2,"public-open"),event("add",-1,"public-close")]}
    prompt,materials,tests=code.material(rules,public_data)
    ref=code.reference(rules)
    starter=ref
    for edit in edits:starter=wrong_module(starter,edit)
    materials["ledger.py"]=starter
    materials["область действующих правил"]=(
        "Применяйте только перечисленные правила. При выключенных version и replay поля expected и id "
        "соответственно не ограничивают принятие операций. Отказ оставляет остатки, ревизию и множество успешных id без изменений. "
        "Вызовы snapshot и apply должны быть потокобезопасными.")
    # Replace the stock public-example test, leaving the stock isolated skill probes intact.
    # Rotate IDs in skill probes away from the integration histories.
    tests=tests[1:]
    expected=code.oracle(trace,rules)
    assert expected[-1]==dict(zip(("a","b","version"),terminal))
    tests.insert(0,dict(skill="baseline",input=trace,expected=expected))
    additional=case(opening,event("add",1,"rev-advance",0),event("add",1,"stale",0),
                    event("transfer",-1,"bad-transfer"),event("credit",2,"legacy-retry",0))
    tests.append(dict(skill="baseline",input=additional,expected=code.oracle(additional,rules)))
    # An entire witnessed integration trace is one binary criterion, just like each skill group.
    task=new_task(number,"code",title,intent,title+". Исправьте приложенный модуль. "+prompt,
                  materials,rules,["Сохранить корректный снимок после каждого перехода составных историй",*[code.SKILLS[k] for k in rules]],
                  ref,tests,public_data)
    negs=[(e[0],wrong_module(ref,e)) for e in edits]+[("выданный модуль с обоими дефектами",starter)]
    return task,negs,{"witness_terminal":expected[-1],"schedule_groups":len(trace["schedule"]),
                      "independent_witness":"Статический ручной конечный снимок проверен по независимому code.oracle."}


def doc(ident,kind,**fields):
    return {"id":ident,"kind":kind,**fields}


def archive_challenge(n,title,site,unit,day,hierarchy,base_docs,extra,rules,expected,count):
    seed=13000+n
    docs=[doc("D1","registry",site=site,unit=unit),doc("D2","priority",order=hierarchy,
          decision="Перечисление от низкого приоритета к высокому."),*base_docs,*extra]
    # Genuine competing records add scoped, dated evidence. They are parseable by the same oracle.
    # In particular, future rows in the actual unit are not eliminated by string matching on site alone.
    for j in range(count-len(docs)):
        other="Смежная площадка "+str(j%19)
        scope=(unit if j%11==0 else other)
        docs.append(doc(f"F{1000+j}","rule",scope=scope,day=(day+2+j%3 if scope==unit else 1+j%day),
                        route=("Дежурный контур","Соседняя линия","Запасной рейс")[j%3]))
    assert len({d["id"] for d in docs})==len(docs)==count
    random.Random(seed).shuffle(docs)
    materials={"объект":site,"дата":day,"архив":"\n".join(dump(d) for d in docs),"термины":sorted(set(archive.REASONS.values()))}
    prompt=(title+f". На день {day} назовите обязательный маршрут объекта «{site}» и обоснуйте решение. "
            "Определите подразделение по реестру. Из обычных rule, опубликованных к срезу, выберите по приоритету из документа priority; "
            "при равной области действует более поздняя дата. Особые записи применяются только к самому объекту, при достаточном "
            "приоритете его области. Среди действующих исключений выигрывает последнее по номеру X. Proposal и cancellation "
            "не назначают маршрут сами по себе. Для действующего особого акта маршрут даёт его собственное поле route, а при его "
            "отсутствии — прямой parent. Границы until и effective включительны. "
            "В строковом answer дайте JSON {route,base,audit}. Base — ровно номера реестра, иерархии и победившего обычного правила. "
            "В audit ключом служит kind каждого особого акта запрошенного объекта. Значение — {reason,docs}: причина из перечня "
            "терминов и номера самого акта, непосредственного parent и (для appeal) отмены cancels. Для действующих актов используйте "
            "«локальное исключение», для действующей апелляции — «восстановлено».")
    ref=dump(expected)
    independent=archive.from_public(materials)
    # This independent key is hand-written before expansion, rather than exported from resolve().
    assert expected==independent, (n,expected,independent)
    task=new_task(n,"archive",title,"Разрешить приоритет и доказать каждое особое основание в этой цепочке.",
                  prompt,materials,rules,["Верный маршрут и ровно три основные ссылки",*[archive.SKILLS[k] for k in rules]],
                  ref,[],dict(site=site,division=unit,date=day))
    negative=[]
    for label,field in [('ошибочный маршрут','route'),('особый акт вместо обычного основания','base')]:
        v=deepcopy(expected)
        if field=='route': v[field]='Соседняя линия'
        else:v[field][-1]='X999'
        negative.append((label,dump(v)))
    for k in rules:
        v=deepcopy(expected)
        v["audit"][k]["docs"]=v["audit"][k]["docs"][:-1]
        negative.append(("утрата непосредственной ссылки для "+k,dump(v)))
    return task,negative,{"line_count":count,"utf8_bytes":len(materials["архив"].encode()),
                         "independent_witness":"Ручной ключ по цепочке совпал с вычислением archive.from_public на всей перемешанной выдаче."}


def archive_specs():
    low_first=["организация","подразделение","объект"]
    def rule(i,scope,route,day):
        return doc(i,"rule",scope=scope,route=route,day=day)
    def proposal(i,scope,route,day):
        return doc(i,"proposal",scope=scope,route=route,day=day)
    def audit(reason,*refs):
        return dict(reason=reason,docs=sorted(refs))

    unit="Служба доставки";site="Выдача экспонатов";day=16
    yield (2,"Маршрут до вступления новой редакции",site,unit,day,low_first,
           [rule("D3","организация","Общий рейс",15),rule("D4",unit,"Водный рейс",2),
            rule("D6",unit,"Городской рейс",11),rule("D7",unit,"Вечерний рейс",17)],
           [doc("X5","override",scope=site,day=9,parent="D6",route="Прямая доставка"),
            doc("X8","expiry",scope=site,day=13,until=16,route="Временный курьер"),
            proposal("A11",site,"Спецавтомобиль",12),
            doc("X12","ratify",scope=site,day=14,effective=17,parent="A11"),
            doc("X13","draft",scope=site,day=16,signed=False,route="Погрузочный поезд")],
           ["override","expiry","ratify","draft"],
           dict(route="Временный курьер",base=["D1","D2","D6"],
                audit={"override":audit("локальное исключение","X5","D6"),
                       "expiry":audit("локальное исключение","X8"),
                       "ratify":audit("ещё не действует","X12","A11"),"draft":audit("черновик","X13")}),40)

    unit="Инспекция фасадов";site="Картотека осмотров";day=21
    yield (6,"Апелляция и новый мандат по разным предложениям",site,unit,day,low_first,
           [rule("D3","организация","Окружной центр",18),rule("D8",unit,"Городское бюро",12),
            rule("D9",unit,"Новая приёмная",22)],
           [proposal("A1",site,"Южный стол",4),proposal("A3",site,"Центральный стол",6),
            proposal("A4",site,"Восточный стол",7),doc("B3","cancellation",parent="A3"),
            doc("B4","cancellation",parent="A4"),
            doc("X10","appeal",scope=site,day=11,parent="A3",cancels="B3",decision="восстановить"),
            doc("X12","revoke",scope=site,day=14,parent="A1",decision="отозвано"),
            # The mandated act relies directly on the division ruling, not on the appealed proposal.
            doc("X16","delegate",scope=site,day=17,parent="D8",authorized=True,route="Мобильная приёмная"),
            doc("X23","draft",scope=site,day=21,signed=False,route="Восточный стол")],
           ["appeal","revoke","delegate","draft"],
           dict(route="Мобильная приёмная",base=["D1","D2","D8"],
                audit={"appeal":audit("восстановлено","X10","A3","B3"),
                       "revoke":audit("отозвано","X12","A1"),
                       "delegate":audit("локальное исключение","X16","D8"),"draft":audit("черновик","X23")}),100)

    unit="Управление портом";site="Пост контроля весов";day=12
    yield (10,"Временный порядок приоритета подразделения",site,unit,day,
           ["организация","объект","подразделение"],
           [rule("D3","организация","Канал порта",11),rule("D4",site,"Местный склад",10),
            rule("D5",unit,"Первый причал",2),rule("D7",unit,"Дежурный терминал",6)],
           [doc("X2","override",scope=site,day=4,parent="D5",route="Малая паромная"),
            proposal("A3",site,"Местный архив",4),doc("B3","cancellation",parent="A3"),
            doc("X6","appeal",scope=site,day=10,parent="A3",cancels="B3",decision="восстановить"),
            doc("X8","expiry",scope=site,day=8,until=11,route="Малая паромная"),
            proposal("A9",site,"Расчётное бюро",5),
            doc("X9","ratify",scope=site,day=10,effective=12,parent="A9")],
           ["override","appeal","expiry","ratify"],
           dict(route="Дежурный терминал",base=["D1","D2","D7"],
                audit={"override":audit("локальное исключение","X2","D5"),"appeal":audit("восстановлено","X6","A3","B3"),
                       "expiry":audit("истёк срок","X8"),"ratify":audit("локальное исключение","X9","A9")}),220)

    unit="Сеть метеостанций";site="Пункт поверки барографов";day=24
    yield (14,"Региональное соглашение с отложенным вводом",site,unit,day,low_first,
           [rule("D3","организация","Почтовый вагон",22),rule("D4",unit,"Ремонтная база",5),
            rule("D5",site,"Местный стол",17),rule("D6",site,"Служебное окно",25)],
           [doc("X2","draft",scope=site,day=3,signed=True,route="Рабочее окно"),
            proposal("A3",site,"Закрытая линия",6),
            doc("X9","delegate",scope=site,day=12,parent="A3",authorized=False),
            doc("X11","expiry",scope=site,day=8,until=23,route="Временная мастерская"),
            proposal("A4",site,"Смежная лаборатория",9),
            doc("X18","revoke",scope=site,day=17,parent="A4",decision="отозвано"),
            proposal("A22",site,"Эталонный центр",12),
            doc("X23","ratify",scope=site,day=22,effective=24,parent="A22"),
            # A later revocation belongs to a different object, even though its title is similar.
            proposal("A29","Пункт поверки барометров","Смежная лаборатория",12),
            doc("X29","revoke",scope="Пункт поверки барометров",day=24,parent="A29",decision="отозвано")],
           ["draft","delegate","expiry","revoke","ratify"],
           dict(route="Эталонный центр",base=["D1","D2","D5"],
                audit={"draft":audit("локальное исключение","X2"),"delegate":audit("нет полномочий","X9","A3"),
                       "expiry":audit("истёк срок","X11"),"revoke":audit("отозвано","X18","A4"),
                       "ratify":audit("локальное исключение","X23","A22")}),550)


def build():
    tasks=[];diagnostics={};seen=prior_rule_sets()
    proposals=[code_challenge(s) for s in code_specs()]+[archive_challenge(*s) for s in archive_specs()]
    for task,negative,extra in sorted(proposals,key=lambda x:x[0].challenge_id):
        rules=task.research["design"]["skills"]
        combination=tuple(sorted(rules))
        assert combination not in seen[task.category],(task.challenge_id,combination)
        seen[task.category].add(combination)
        assert not any(key in task.public() for key in ("hidden_tests","reference_answer"))
        correct=grade(task,task.reference_answer,None)
        assert correct["success"] and len(correct["checks"])==len(task.evaluation_rules)
        negatives=[]
        for name,candidate in negative:
            outcome=grade(task,candidate,None)
            assert not outcome["success"],(task.challenge_id,name)
            negatives.append({"mechanism":name,"candidate":candidate,"checks":outcome["checks"],"score":outcome["score"]})
        diag={"new_skill_combination":list(combination),"historical_check":"Все реальные серии и демонстрационные/пилотные задания с независимым оракулом, начиная с Phase 9.",
              "reference_checks":correct["checks"],"negative_examples":negatives,**extra}
        task.validation_status="approved";task.validation_report={"reference_verified":True,"negative_examples_rejected":len(negatives)}
        task.content_hash=task.checksum()
        diagnostics[task.challenge_id]=diag
        tasks.append(task)
    return tasks,diagnostics
