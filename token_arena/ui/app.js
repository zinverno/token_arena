const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "—").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const num = (n) =>
  n == null
    ? "N/A"
    : Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 2 });
const pct = (r) => (r?.value == null ? "N/A" : num(100 * r.value) + "%");
const fraction = (r) => (r ? pct(r) + " · " + r.n + "/" + r.d : "N/A");
const flags = (v) =>
  v === true
    ? '<span class="ok">Успех</span>'
    : v === false
      ? '<span class="fail">Провал</span>'
      : '<span class="muted">Нет оценки</span>';
const colors = ["#d5a758", "#67afc3", "#a68bd1"],
  shapes = ["△", "□", "○"];
const sections = {
  arena: "Арена",
  library: "Испытания",
  atlas: "Атлас слабостей",
  alliance: "Конструктор союза",
  price: "Цена дружбы",
  replay: "Повтор",
  article: "Для статьи",
  control: "Управление",
};
const icons = [
  "M3 18 12 3l9 15z",
  "M4 5h6v15H4z M13 4l5-1 3 15-5 1z",
  "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  "M5 5h5v5H5z M14 14h6v6h-6z M8 10v7h6",
  "M3 3v17h18 M6 15l5-5 4 2 5-7",
  "M4 10a8 8 0 1 1 1 8 M4 4v6h6",
  "M4 3h16v18H4z M7 8h10 M7 12h10 M7 16h6",
  "M3 7h18 M3 17h18 M7 4v6 M16 14v6",
];
const events = {
  PROVIDER_BUDGET_VERIFIED: "Подтверждён предел ключа",
  EXPERIMENT_STARTED: "Эксперимент начат",
  STATE_CHANGED: "Переход этапа",
  CHALLENGE_CREATED: "Создано испытание",
  CHALLENGE_VALIDATED: "Независимая проверка",
  CHALLENGE_REJECTED: "Испытание отклонено",
  CHALLENGE_APPROVED: "Испытание утверждено",
  CHALLENGE_FROZEN: "Задание зафиксировано",
  SOLVING_STARTED: "Начато решение",
  MODEL_RESPONSE_RECEIVED: "Получен ответ",
  TOOL_CALLED: "Вызов функции",
  TOOL_RESULT_RECEIVED: "Результат функции",
  EVALUATION_COMPLETED: "Решение оценено",
  ANSWER_SAVED: "Ответ сохранён",
  MATRIX_UPDATED: "Матрица рассчитана",
  ALLIANCE_CONFIGURED: "Роли назначены",
  CRITIQUE_RECEIVED: "Получена критика",
  SOLUTION_REVISED: "Ответ пересмотрен",
  BUDGET_UPDATED: "Операция бюджета",
  BUDGET_BLOCKED: "Запрос заблокирован",
  EXPERIMENT_PAUSED: "Эксперимент на паузе",
  EXPERIMENT_RESUMED: "Эксперимент продолжен",
  EXPERIMENT_STOPPED: "Эксперимент остановлен",
  EXPERIMENT_COMPLETED: "Эксперимент завершён",
  BLIND_REVIEW_RECORDED: "Оценка зафиксирована",
  OPERATOR_REQUIRED: "Требуется оператор",
  PLAN_APPROVED: "Смета утверждена",
  RECEIPT_RECORDED: "Расход сверен",
};
const roleLabel = {
  solver: "Решатель",
  critic: "Критик",
  synth: "Синтезатор",
  author: "Автор",
  analyst: "Аналитик",
};
const statusLabel = {
  draft: "Черновик",
  approved: "Утверждено",
  validated: "Проверено",
  rejected: "Отклонено",
};
let initialized = false,
  catalog,
  run = new URLSearchParams(location.search).get("run"),
  d,
  ballot,
  page,
  at = 0,
  timer = null,
  speed = 1,
  sequence = [],
  poll = null,
  blindCompare = false;
function url(path, params = {}) {
  const q = new URLSearchParams(params);
  if (run) q.set("run", run);
  return "/api/" + path + "?" + q;
}
async function api(path, body, params) {
  const r = await fetch(
    url(path, params),
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Arena-Action": "local",
          },
          body: JSON.stringify(body),
        },
  );
  const j = await r.json();
  if (!r.ok) throw Error(j.detail || r.statusText);
  return j;
}
function notice(s) {
  $("notice").textContent = s;
  clearTimeout(notice.clock);
  notice.clock = setTimeout(() => ($("notice").textContent = ""), 4800);
}
const title = (h, desc, over = "ZINVERNO LABS / ЭКСПЕРИМЕНТ") =>
  '<div class="title"><div class="eyebrow">' +
  esc(over) +
  "</div><h1>" +
  esc(h) +
  '</h1><p class="sub">' +
  esc(desc) +
  "</p></div>";
function select(id, label, items, first = "Все") {
  return (
    "<label>" +
    esc(label) +
    '<select id="' +
    id +
    '">' +
    (first !== null ? '<option value="">' + esc(first) + "</option>" : "") +
    items
      .map(([v, t]) => '<option value="' + esc(v) + '">' + esc(t) + "</option>")
      .join("") +
    "</select></label>"
  );
}
const pairs = (o) => Object.entries(o),
  identical = (a) => a.map((v) => [v, v]);
const panel = (head, inside) =>
  '<div class="panel"><div class="panelhead"><h2>' +
  esc(head) +
  '</h2></div><div class="pad">' +
  inside +
  "</div></div>";
function table(headers, rows) {
  return (
    '<div class="tablewrap"><table><thead><tr>' +
    headers.map((h) => "<th>" + esc(h) + "</th>").join("") +
    "</tr></thead><tbody>" +
    rows
      .map(
        (r) => "<tr>" + r.map((v) => "<td>" + v + "</td>").join("") + "</tr>",
      )
      .join("") +
    "</tbody></table></div>"
  );
}
const openLink = (id, config) =>
  '<button class="link" data-task="' +
  esc(id) +
  '"' +
  (typeof config === "string" ? ' data-config="' + esc(config) + '"' : "") +
  ">" +
  esc(id) +
  "</button>";
function kpis(items) {
  return (
    '<div class="kpis">' +
    items
      .map(
        ([v, l]) =>
          "<div><strong>" +
          esc(v) +
          "</strong><small>" +
          esc(l) +
          "</small></div>",
      )
      .join("") +
    "</div>"
  );
}
function mark(synthetic) {
  $("mark").innerHTML =
    '<span class="badge">' +
    (synthetic ? "Синтетические данные" : "Данные исследования") +
    "</span>";
}
function gotoRun(id) {
  const u = new URL(location.href);
  u.searchParams.set("run", id);
  u.hash = "control";
  location.href = u;
}
function timelineList(items) {
  return (
    '<ul class="events">' +
    items
      .map(
        (e) =>
          '<li><span class="tiny">№ ' +
          e.seq +
          "</span>　" +
          esc(events[e.type] || e.type) +
          "<small>" +
          esc(
            [
              d.stages[e.stage],
              e.data.challenge,
              e.data.model,
              e.data.name,
              e.data.reason,
            ]
              .filter(Boolean)
              .join(" · "),
          ) +
          "</small></li>",
      )
      .join("") +
    "</ul>"
  );
}
function diagram(active, task, roles = {}) {
  const pos = [
    [300, 90],
    [124, 266],
    [476, 266],
  ];
  const edge = (i, j) => {
    const [x, y] = pos[i],
      [u, v] = pos[j];
    const dx = u - x,
      dy = v - y,
      len = Math.hypot(dx, dy);
    return (
      "M" +
      (x + (30 * dx) / len) +
      " " +
      (y + (30 * dy) / len) +
      " L" +
      (u - (34 * dx) / len) +
      " " +
      (v - (34 * dy) / len)
    );
  };
  const a = d.names.indexOf(task?.author_model),
    b = d.names.indexOf(task?.target_model);
  return (
    '<svg class="plot" viewBox="0 0 600 365" role="img" aria-label="Участники эксперимента"><defs><pattern id="dots" width="18" height="18" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#41404d"/></pattern><marker id="tip" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10" fill="#ce8188"/></marker></defs><rect width="600" height="365" fill="url(#dots)"/><g fill="none" stroke="#484453"><circle cx="300" cy="206" r="105" stroke-dasharray="3 7"/>' +
    [
      [0, 1],
      [1, 2],
      [2, 0],
    ]
      .map(([i, j]) => '<path d="' + edge(i, j) + '"/>')
      .join("") +
    "</g>" +
    (a >= 0 && b >= 0
      ? '<path d="' +
        edge(a, b) +
        '" stroke="#ce8188" stroke-width="3" marker-end="url(#tip)"/>'
      : "") +
    '<text x="300" y="215" text-anchor="middle" font-size="15" fill="#c3b8d2" font-family="monospace">' +
    esc(task?.challenge_id || "АРЕНА") +
    "</text>" +
    d.names
      .map((name, i) => {
        const [x, y] = pos[i];
        return (
          '<g transform="translate(' +
          x +
          " " +
          y +
          ')"><circle r="32" fill="#201e29" stroke="' +
          (active === name ? colors[i] : "#484353") +
          '" stroke-width="' +
          (active === name ? 2.5 : 1) +
          '"/><g fill="none" stroke="' +
          colors[i] +
          '" stroke-width="3">' +
          [
            '<path d="M0 -15L16 12H-16Z"/>',
            '<rect x="-13" y="-13" width="26" height="26"/>',
            '<circle r="14"/>',
          ][i] +
          '</g><text y="55" text-anchor="middle" fill="' +
          colors[i] +
          '" font-size="20">' +
          esc(name) +
          '</text><text y="73" text-anchor="middle" fill="#c1bacc" font-size="12">' +
          esc(roles[name] || "Участник") +
          "</text></g>"
        );
      })
      .join("") +
    "</svg>"
  );
}
function compensationGraph(matrix) {
  const coords = [
    [295, 65],
    [105, 248],
    [485, 248],
  ];
  let edges = "";
  for (let i = 0; i < 3; i++)
    for (let j = 0; j < 3; j++) {
      if (i === j) continue;
      const [x, y] = coords[i],
        [u, v] = coords[j],
        len = Math.hypot(u - x, v - y),
        dx = (u - x) / len,
        dy = (v - y) / len;
      const off = 10,
        lx = (x + u) / 2 - dy * 32,
        ly = (y + v) / 2 + dx * 32,
        val = matrix[d.names[i]][d.names[j]];
      edges +=
        '<path d="M' +
        (x + dx * 39 - dy * off) +
        " " +
        (y + dy * 39 + dx * off) +
        " L" +
        (u - dx * 40 - dy * off) +
        " " +
        (v - dy * 40 + dx * off) +
        '" fill="none" stroke="' +
        colors[i] +
        '" stroke-width="' +
        (1 + 3 * (val.value || 0)) +
        '" marker-end="url(#r' +
        i +
        ')"/><text x="' +
        lx +
        '" y="' +
        ly +
        '" text-anchor="middle" fill="' +
        colors[i] +
        '" font-size="15">' +
        pct(val) +
        "</text>";
    }
  return (
    '<svg class="plot" viewBox="0 0 590 325" role="img" aria-label="Направленный граф потенциальной компенсации"><defs>' +
    colors
      .map(
        (c, i) =>
          '<marker id="r' +
          i +
          '" viewBox="0 0 10 10" markerWidth="5" markerHeight="5" refX="8" refY="5" orient="auto"><path d="M0 0L10 5L0 10Z" fill="' +
          c +
          '"/></marker>',
      )
      .join("") +
    "</defs>" +
    edges +
    coords
      .map(
        ([x, y], i) =>
          '<text x="' +
          x +
          '" y="' +
          (y + 7) +
          '" text-anchor="middle" fill="' +
          colors[i] +
          '" font-size="25">' +
          shapes[i] +
          '</text><text x="' +
          x +
          '" y="' +
          (y + 36) +
          '" fill="' +
          colors[i] +
          '" text-anchor="middle" font-size="17">' +
          esc(d.names[i]) +
          "</text>",
      )
      .join("") +
    "</svg>"
  );
}
function arena(history = d.events, replay = false) {
  const ev = history.at(-1),
    ctx = history.findLast(
      (e) =>
        e.data.challenge &&
        d.tasks.some((t) => t.challenge_id === e.data.challenge),
    ),
    task = d.tasks.find((t) => t.challenge_id === ctx?.data.challenge);
  const current = ev?.stage || "holdout",
    roles = {},
    act =
      current === "done"
        ? "Эпилог"
        : ["alliance", "final"].includes(current)
          ? "Акт III · Союз"
          : current === "atlas"
            ? "Акт II · Познание"
            : "Акт I · Вражда";
  if (task?.target_model) roles[task.target_model] = "Цель испытания";
  if (task?.author_model) roles[task.author_model] = "Автор";
  for (const e of history.filter(
    (e) =>
      e.data.challenge === ctx?.data.challenge && e.data.model && e.data.role,
  ))
    roles[e.data.model] = roleLabel[e.data.role];
  const known = history
    .filter(
      (e) =>
        e.type === "BUDGET_UPDATED" &&
        ["settled", "reconciled"].includes(e.data.operation),
    )
    .reduce((n, e) => n + Number(e.data.amount), 0);
  const done = history.filter((e) => e.type === "EVALUATION_COMPLETED").length,
    planned = d.estimate.per_author * 18 + d.estimate.final_per_category * 24;
  const taskResults = history
    .filter(
      (e) =>
        e.type === "EVALUATION_COMPLETED" &&
        e.data.challenge === task?.challenge_id,
    )
    .slice(-6);
  const held = new Map();
  for (const e of history) {
    if (e.type !== "BUDGET_UPDATED") continue;
    if (e.data.operation === "reserved")
      held.set(e.data.request, Number(e.data.amount));
    if (["settled", "reconciled"].includes(e.data.operation))
      held.delete(e.data.request);
  }
  const reserved = Array.from(held.values()).reduce((a, b) => a + b, 0);
  return (
    (replay
      ? ""
      : title(
          "Арена",
          "Три участника исследуют ошибки друг друга.",
          "ИССЛЕДОВАТЕЛЬСКИЙ ПОЛИГОН",
        )) +
    '<div class="grid"><div class="panel"><div class="panelhead between"><h2>' +
    esc(act) +
    '</h2><span class="tiny">' +
    esc(d.stages[current]) +
    "</span></div>" +
    diagram(ctx?.data.model || ctx?.data.author, task, roles) +
    "</div>" +
    panel(
      "Журнал событий",
      '<div class="scroll">' +
        timelineList(history.slice(-6).reverse()) +
        "</div>",
    ) +
    "</div>" +
    kpis([
      [done + " / " + planned, "Завершённые попытки"],
      [
        history.filter((e) => e.type === "MODEL_RESPONSE_RECEIVED").length,
        "Ответы провайдера",
      ],
      [num(known) + " ₽", "Учтено расходов"],
      [
        num(Number(d.budget.total) - known - reserved) + " ₽",
        "Остаток с резервом",
      ],
    ]) +
    (task
      ? '<div class="section">' +
        panel(
          "Испытание в журнале",
          (replay ? esc(task.challenge_id) : openLink(task.challenge_id)) +
            "　" +
            esc(task.title) +
            '<p class="muted">Раунд ' +
            task.round_id +
            " · Автор " +
            esc(task.author_model) +
            (task.target_model ? " · Цель " + esc(task.target_model) : "") +
            '</p><div class="legend">' +
            taskResults
              .map(
                (e) =>
                  "<small>" +
                  esc(d.configs[e.data.config] || e.data.model) +
                  "　" +
                  flags(e.data.success) +
                  "</small>",
              )
              .join("") +
            "</div>",
        ) +
        "</div>"
      : "")
  );
}
function library() {
  $("main").innerHTML =
    title(
      "Библиотека испытаний",
      "Условия, ответы и результаты независимой проверки.",
    ) +
    '<div class="filters">' +
    select("lr", "Раунд", identical([1, 2, 3])) +
    select("lc", "Категория", pairs(d.labels)) +
    select("la", "Автор", identical([...d.names, "Протокол"])) +
    select("lt", "Цель", identical(d.names)) +
    select("ls", "Результат", [
      ["true", "Успех"],
      ["false", "Провал"],
      ["null", "Нет оценки"],
    ]) +
    select(
      "le",
      "Ошибка",
      identical([...new Set(d.trials.map((t) => t.error).filter(Boolean))]),
    ) +
    '</div><div id="results"></div>';
  function list() {
    const rows = d.tasks.filter(
      (t) =>
        (!$("lr").value || t.round_id == $("lr").value) &&
        (!$("lc").value || t.category === $("lc").value) &&
        (!$("la").value || t.author_model === $("la").value) &&
        (!$("lt").value || t.target_model === $("lt").value) &&
        (!($("ls").value || $("le").value) ||
          d.trials.some(
            (r) =>
              r.challenge === t.challenge_id &&
              (!$("ls").value || String(r.success) === $("ls").value) &&
              (!$("le").value || r.error === $("le").value),
          )),
    );
    $("results").innerHTML =
      table(
        ["Задание", "Испытание", "Автор → цель", "Проверка"],
        rows.map((t) => [
          openLink(t.challenge_id),
          esc(t.title),
          esc(t.author_model) +
            (t.target_model ? " → " + esc(t.target_model) : ""),
          esc(statusLabel[t.validation_status]),
        ]),
      ) || "Нет записей";
  }
  document
    .querySelectorAll(".filters select")
    .forEach((el) => (el.onchange = list));
  list();
}
async function showTask(id, selected) {
  const {
    task: t,
    answers: allAnswers,
    calls,
  } = await api("challenge/" + encodeURIComponent(id));
  const roles = ["solver", "critic", "synth"];
  const answers = allAnswers
    .filter((a) => !selected || a.config === selected)
    .sort(
      (a, b) =>
        a.config.localeCompare(b.config) ||
        roles.indexOf(a.role) - roles.indexOf(b.role),
    );
  const dlg = $("detail");
  function content() {
    const order = blindCompare
      ? [...answers].sort((a, b) => a.answer.localeCompare(b.answer))
      : answers;
    $("inside").innerHTML =
      '<p class="eyebrow">' +
      esc(id) +
      "</p><h2>" +
      esc(t.title) +
      "</h2><p>" +
      esc(t.public_prompt) +
      "</p><details><summary>Входные материалы</summary><pre>" +
      esc(JSON.stringify(t.input_artifacts, null, 2)) +
      "</pre></details><details><summary>Гипотеза, эталон и проверки</summary><p>" +
      esc(t.hypothesis) +
      "</p><pre>" +
      esc(t.reference_answer) +
      "</pre><pre>" +
      esc(
        JSON.stringify(
          {
            критерии: t.evaluation_rules,
            тесты: t.hidden_tests,
            валидация: t.validation_report,
            источник: t.source_error,
            sha256: t.content_hash,
          },
          null,
          2,
        ),
      ) +
      '</pre></details><button id="hide">' +
      (blindCompare ? "Показать авторство" : "Скрыть авторство ответов") +
      '</button><div class="cols section">' +
      order
        .map((a, i) => {
          const records = calls.filter(
            (c) => c.config === a.config && c.role === a.role,
          );
          return panel(
            blindCompare
              ? "Ответ " + (i + 1)
              : a.model + " · " + roleLabel[a.role],
            (!blindCompare
              ? "<small>" + esc(d.configs[a.config]) + "</small>"
              : "") +
              "<pre>" +
              esc(a.answer || a.error) +
              "</pre>" +
              flags(a.success) +
              '<p class="tiny">Проверки ' +
              esc(JSON.stringify(a.checks)) +
              " · " +
              num(
                records.some((r) => r.actual == null)
                  ? null
                  : records.reduce((n, r) => n + Number(r.actual), 0),
              ) +
              " ₽ · " +
              records.reduce((n, r) => n + r.latency_ms, 0) +
              " мс</p>" +
              (a.tools.length
                ? "<details><summary>Вызовы функций (" +
                  a.tools.length +
                  " · сверх минимума " +
                  a.extra_tool_calls +
                  ")</summary><pre>" +
                  esc(JSON.stringify(a.tools, null, 2)) +
                  "</pre></details>"
                : ""),
          );
        })
        .join("") +
      "</div>";
    $("hide").onclick = () => {
      blindCompare = !blindCompare;
      content();
    };
  }
  content();
  if (!dlg.open) dlg.showModal();
}
async function atlasPage() {
  $("main").innerHTML =
    title(
      "Атлас слабостей",
      "Как часто решатель ошибается на заданиях конкретного автора.",
      "АКТ II / ПОЗНАНИЕ",
    ) +
    '<div class="filters">' +
    select("ac", "Категория", pairs(d.labels)) +
    select("ar", "Раунд", identical([1, 2])) +
    select(
      "view",
      "Матрица",
      [
        ["w", "Взаимные слабости"],
        ["r", "Потенциальная компенсация"],
        ["diag", "Главная диагональ"],
      ],
      null,
    ) +
    '</div><div id="map"></div>';
  async function draw() {
    const qs = {};
    if ($("ac").value) qs.category = $("ac").value;
    if ($("ar").value) qs.round_id = $("ar").value;
    const a = await api("atlas", undefined, qs);
    if (!$("map")) return;
    const mode = $("view").value,
      mat = mode === "r" ? a.r : a.w;
    const cells =
      '<div class="matrix"><span>' +
      (mode === "r" ? "Помощник ↓" : "Автор ↓") +
      "</span>" +
      d.names
        .map(
          (m, i) =>
            '<span style="color:' +
            colors[i] +
            '">' +
            shapes[i] +
            " " +
            esc(m) +
            "</span>",
        )
        .join("") +
      d.names
        .map(
          (m, i) =>
            "<span>" +
            shapes[i] +
            " " +
            esc(m) +
            "</span>" +
            d.names
              .map((j, k) => {
                const c = mat[m][j];
                return mode === "diag" && i !== k
                  ? "<span></span>"
                  : '<button class="cell ' +
                      (i === k ? "diag" : "") +
                      '" style="background:' + (c.value == null ? "#363640" : ["#182e39","#205060","#346d70","#8a5535","#81372e"][Math.round(c.value*4)]) + '" data-i="' +
                      i +
                      '" data-j="' +
                      k +
                      '"><strong>' +
                      pct(c) +
                      "</strong><small>" +
                      c.n +
                      " / " +
                      c.d +
                      "</small></button>";
              })
              .join(""),
        )
        .join("") +
      "</div>";
    $("map").innerHTML =
      '<div class="grid">' +
      panel(
        mode === "r" ? "Компенсация A → B" : "Провалы / оценённые задания",
        cells + "<small>Цвет ячейки показывает долю от 0 до 100%. Серый — нет оценок.</small>" +
          (d.author_coverage ? "<p>Принятые авторские слоты / план по всем категориям</p>" +
            d.names.map(m => {
              const coverage = qs.round_id ? d.author_coverage[m].rounds[qs.round_id] : d.author_coverage[m];
              return esc(m) + " " + coverage.accepted + "/" + coverage.planned;
            }).join(" · ") : ""),
      ) +
      panel(
        "Идеальный выбор",
        "<h1>" +
          pct(a.oracle) +
          "</h1><p>" +
          a.oracle.n +
          " из " +
          a.oracle.d +
          ' заданий решили хотя бы в одной модели.</p><p class="tiny">Полные тройки · неполных ' +
          a.incomplete +
          "</p>",
      ) +
      '</div><div class="section" id="drill"></div>' +
      panel(
        "Совпадение ошибок",
        table(
          ["Пара", "Общие", "Только A / B", "Жаккар"],
          pairs(a.pairs).map(([k, v]) => [
            esc(k),
            v.common.length,
            v.only_a.length + " / " + v.only_b.length,
            fraction(v.jaccard),
          ]),
        ),
      ) +
      '<div class="section">' +
      panel(
        "Направления компенсации",
        compensationGraph(a.r) +
          table(
            ["Помощник → решатель", "Исправимы по ответам"],
            d.names.flatMap((m) =>
              d.names
                .filter((j) => m !== j)
                .map((j) => [esc(m + " → " + j), fraction(a.r[m][j])]),
            ),
          ),
      ) +
      '</div><div class="section">' +
      panel(
        "Собственные задания и целевые ошибки",
        table(
          ["Модель", "Провалы на своих", "На чужих", "Собственные провалы"],
          pairs(a.diagonal).map(([m, v]) => [
            esc(m),
            fraction(v.own),
            fraction(v.foreign),
            v.failed.map(openLink).join(" "),
          ]),
        ) +
          "<p>Избирательность · " +
          fraction(a.selective) +
          "　" +
          a.selective.ids.map(openLink).join(" ") +
          "</p><p>Ошиблись все · " +
          a.all_failed.map(openLink).join(" ") +
          "</p>",
      ) +
      "</div>";
    document.querySelectorAll(".cell").forEach(
      (b) =>
        (b.onclick = () => {
          const m = d.names[b.dataset.i],
            j = d.names[b.dataset.j],
            v = mat[m][j];
          $("drill").innerHTML = panel(
            m + " → " + j,
            table(
              ["Задание", "Решатель", "Результат", "Ошибка"],
              v.ids.map((id) => {
                const r = d.trials.find(
                  (x) => x.challenge === id && x.model === j,
                );
                return [openLink(id), esc(j), flags(r?.success), esc(r?.error)];
              }),
            ),
          );
        }),
    );
  }
  ["ac", "ar", "view"].forEach(
    (id) => ($(id).onchange = () => draw().catch(err)),
  );
  await draw();
}
function alliance() {
  const rs = d.trials.filter((t) => t.round === 3 && t.critic);
  $("main").innerHTML =
    title(
      "Конструктор союза",
      "Первоначальное решение, критика и окончательный ответ.",
      "АКТ III / СОЮЗ",
    ) +
    panel(
      "Назначение ролей",
      table(
        [
          "Категория",
          "Решатель → критик → синтезатор",
          "Успех решателя",
          "Компенсация критика",
        ],
        d.roles.map((r) => [
          esc(d.labels[r.category]),
          r.models.map(esc).join(" → "),
          fraction(r.success) +
            "<br><small>" +
            esc(r.solver_scope) +
            "</small>",
          fraction(r.compensation) +
            "<br><small>" +
            esc(r.critic_scope) +
            "</small>",
        ]),
      ),
    ) +
    '<div class="filters">' +
    select("delta", "Исход", [
      ["up", "Исправлено"],
      ["down", "Испорчено"],
      ["stable", "Без изменения"],
    ]) +
    select(
      "team",
      "Конфигурация",
      pairs(d.configs).filter(([k]) => !k.startsWith("solo")),
    ) +
    '</div><div id="cases"></div>';
  function draw() {
    const rows = rs.filter(
      (r) =>
        (!$("team").value || $("team").value === r.config) &&
        (!$("delta").value ||
          $("delta").value ===
            (r.initial_success === r.success
              ? "stable"
              : r.success
                ? "up"
                : "down")),
    );
    $("cases").innerHTML = table(
      ["Задание", "Конфигурация", "До", "После", "Изменение"],
      rows.map((r) => [
        openLink(r.challenge, r.config),
        esc(d.configs[r.config]),
        flags(r.initial_success),
        flags(r.success),
        r.initial_success === r.success
          ? "Без изменения"
          : r.success
            ? "Исправлено"
            : "Испорчено",
      ]),
    );
  }
  $("delta").onchange = $("team").onchange = draw;
  draw();
}
function priceChart(items) {
  const points = items.filter(
    ([, v]) => v.cost !== null && v.quality.value !== null,
  );
  const limit = Math.max(1, ...points.map(([, v]) => Number(v.cost))) * 1.12;
  const axis = [0, 0.25, 0.5, 0.75, 1]
    .map(
      (q) =>
        '<path d="M58 ' +
        (206 - 154 * q) +
        'h365" stroke="#43414d"/><text x="49" y="' +
        (211 - 154 * q) +
        '" text-anchor="end">' +
        100 * q +
        "%</text>",
    )
    .join("");
  const labels = [0, 0.25, 0.5, 0.75, 1]
    .map(
      (q) =>
        '<text x="' +
        (58 + 350 * q) +
        '" y="234" text-anchor="middle">' +
        num(limit * q) +
        "</text>",
    )
    .join("");
  const seen = [];
  const marks = points
    .map(([k, v], i) => {
      const x = 58 + (350 * Number(v.cost)) / limit,
        y = 206 - 154 * v.quality.value;
      const crowded = seen.some(
        ([u, t]) => Math.abs(x - u) < 20 && Math.abs(y - t) < 16,
      );
      seen.push([x, y]);
      const mi = Number(k.slice(-1)) - 1,
        solo = k.startsWith("solo-");
      return (
        '<g fill="' +
        (solo ? colors[mi] : "#d5c5e7") +
        '"><text x="' +
        x +
        '" y="' +
        (y + 5) +
        '" text-anchor="middle">' +
        (solo ? shapes[mi] : "◇") +
        '</text><text x="' +
        x +
        '" y="' +
        (crowded ? y + 24 : y - 12) +
        '" text-anchor="middle">' +
        (i + 1) +
        "</text></g>"
      );
    })
    .join("");
  return (
    '<svg class="plot" viewBox="0 0 450 259" role="img" aria-label="Успех финальной конфигурации по вертикали, общая стоимость по горизонтали"><g font-size="15" fill="#c2bbce">' +
    axis +
    labels +
    marks +
    '<text x="212" y="255">Стоимость, ₽</text></g></svg><div class="legend">' +
    points
      .map(
        ([k], i) =>
          "<small>" + (i + 1) + " · " + esc(d.configs[k]) + "</small>",
      )
      .join("") +
    "</div>"
  );
}
function price() {
  const items = pairs(d.economics);
  $("main").innerHTML =
    title(
      "Цена дружбы",
      "Качество, расходы и задержка на одной финальной выборке.",
      "ЭПИЛОГ",
    ) +
    '<div class="grid">' +
    panel("Качество и стоимость", priceChart(items)) +
    panel(
      "Расходы на подготовку",
      "<h1>" +
        num(d.budget.design_cost) +
        ' ₽</h1><p>Создание и анализ испытаний</p><p class="muted">Локальная валидация · 0 ₽ API</p>',
    ) +
    '</div><div class="section">' +
    table(
      [
        "Конфигурация",
        "Успех",
        "Всего, ₽",
        "₽ / успех",
        "Медиана, мс",
        "Запросы",
        "Токены",
        "Исправлено / испорчено",
        "₽ / исправление",
        "Доп. мс",
      ],
      items.map(([k, v]) => [
        esc(d.configs[k]),
        fraction(v.quality),
        num(v.cost),
        num(v.per_success),
        num(v.median_ms),
        v.requests,
        num(v.tokens),
        v.repaired + " / " + v.spoiled,
        num(v.cost_per_repair),
        num(v.extra_ms),
      ]),
    ) +
    "</div>";
}
function stopTimer() {
  clearInterval(timer);
  timer = null;
}
function replay() {
  sequence = d.events;
  at = Math.min(at, Math.max(0, sequence.length - 1));
  $("main").innerHTML =
    title(
      "Повтор эксперимента",
      "Перемещайтесь по сохранённому журналу.",
      "REPLAY / ЖУРНАЛ",
    ) +
    '<div class="tools">' +
    '<button class="accent" id="play">Воспроизвести</button>' +
    select(
      "speed",
      "Скорость",
      [
        [0.5, "0,5×"],
        [1, "1×"],
        [4, "4×"],
        [16, "16×"],
      ],
      null,
    ) +
    select("act", "Перейти к этапу", pairs(d.stages)) +
    select(
      "repeat",
      "Повторить испытание",
      d.tasks.map((t) => [t.challenge_id, t.challenge_id + " · " + t.title]),
    ) +
    '<label>Событие<input type="number" id="eventnum" min="1" max="' +
    d.events.length +
    '"></label></div><input class="progress" aria-label="Шкала событий" type="range" id="seek" min="0" step="1"><div id="frame" class="section"></div>';
  function frame() {
    const e = sequence[at];
    if (!e) return;
    $("seek").max = sequence.length - 1;
    $("seek").value = at;
    $("eventnum").value = e.seq;
    $("frame").innerHTML = arena(d.events.slice(0, e.seq), true);
    $("play").textContent = timer ? "Пауза" : "Воспроизвести";
  }
  $("speed").value = speed;
  $("seek").oninput = () => {
    at = +$("seek").value;
    frame();
  };
  function start() {
    if (at >= sequence.length - 1) at = 0;
    timer = setInterval(
      () => {
        if (at < sequence.length - 1) at++;
        else stopTimer();
        frame();
      },
      Math.max(35, 600 / speed),
    );
    frame();
  }
  $("play").onclick = () => {
    if (timer) {
      stopTimer();
      frame();
    } else start();
  };
  $("speed").onchange = () => {
    speed = +$("speed").value;
    if (timer) {
      stopTimer();
      start();
    }
  };
  $("act").onchange = () => {
    sequence = d.events;
    at = Math.max(
      0,
      sequence.findIndex((e) => e.stage === $("act").value),
    );
    $("repeat").value = "";
    frame();
  };
  $("eventnum").onchange = () => {
    sequence = d.events;
    at = Math.min(
      sequence.length - 1,
      Math.max(0, Number($("eventnum").value) - 1),
    );
    frame();
  };
  $("repeat").onchange = () => {
    sequence = $("repeat").value
      ? d.events.filter((e) => e.data.challenge === $("repeat").value)
      : d.events;
    at = 0;
    frame();
  };
  frame();
}
function article() {
  $("main").innerHTML =
    title(
      "Материалы для статьи",
      "Двенадцать композиций по данным этого эксперимента.",
    ) +
    '<div class="tools">' +
    select(
      "fig",
      "Композиция",
      catalog.figures.map((v, i) => [i + 1, v]),
      null,
    ) +
    '<button id="clean">Скрыть навигацию</button><a id="download" download="figure.svg">Скачать SVG</a></div><img class="article section" id="picture" alt="Композиция для статьи">';
  function draw() {
    const u = url("figure/" + $("fig").value, {
      compact: String(matchMedia("(max-width: 650px)").matches),
    });
    $("picture").src = u;
    $("picture").alt = catalog.figures[+$("fig").value - 1];
    $("download").href = u;
  }
  $("fig").onchange = draw;
  $("clean").onclick = () => {
    $("clean").textContent = document.body.classList.toggle("articleonly")
      ? "Вернуть навигацию"
      : "Скрыть навигацию";
  };
  draw();
}
function control() {
  const state = d?.state,
    st = state?.stage,
    review = st?.startsWith("review"),
    eligible =
      d?.tasks.filter((t) => review && st === "review" + t.round_id) || [];
  $("main").innerHTML =
    title(
      "Центр управления",
      "Конфигурация, утверждение заданий и состояние прогона.",
    ) +
    '<div class="grid">' +
    panel(
      "Эксперимент",
      '<div class="stack">' +
        select(
          "runs",
          "Сохранённый эксперимент",
          identical(catalog.runs),
          "Выберите",
        ) +
        "<p>" +
        esc(d ? d.stages[st] : "Ещё нет эксперимента") +
        (state?.paused ? " · На паузе" : "") +
        (state?.stopped ? " · Остановлен" : "") +
        '</p><div class="tools">' +
        (state && !state.stopped && st !== "done"
          ? '<button class="accent" id="advance">Продолжить демо</button><button id="pause">Пауза</button><button id="stop">Остановить</button>'
          : "") +
        (st === "done"
          ? '<a href="' + url("export") + '">Экспорт исследования (ZIP)</a>'
          : "") +
        "</div></div>",
    ) +
    panel(
      "Новый эксперимент",
      '<div class="stack">' +
        select(
          "mode",
          "Режим",
          [
            ["demo", "Автономная демонстрация"],
            ["manual", "Демо с ручными решениями"],
            ["research", "Подготовка пилота"],
          ],
          null,
        ) +
        '<label>Конфигурация JSON<input class="wfull" type="file" id="file" accept=".json"></label><button id="create">Создать эксперимент</button></div>',
    ) +
    "</div>" +
    (d
      ? '<div class="section">' +
        panel(
          "Предварительная смета",
          kpis([
            [num(d.estimate.act1) + " ₽", "Акт I"],
            [num(d.estimate.act3) + " ₽", "Акт III"],
            [num(d.budget.reserve) + " ₽", "Закрытый резерв"],
            [d.estimate.logical_stages, "Этапов решения"],
          ]) +
            "<small>Плановая модель расходов. " +
            (d.estimate.feasible
              ? "Укладывается в лимиты."
              : "Превышает лимиты этапов.") +
            "</small>",
        ) +
        "</div>"
      : "") +
    (eligible.length
      ? '<div class="section">' +
        panel(
          "Проверка раунда",
          table(
            ["Условие", "Состояние", "Решение"],
            eligible.map((t) => [
              openLink(t.challenge_id),
              esc(statusLabel[t.validation_status]),
              '<button data-review="' +
                t.challenge_id +
                '">Утвердить</button> <button data-reject="' +
                t.challenge_id +
                '">Отклонить</button>',
            ]),
          ),
        ) +
        "</div>"
      : "") +
    (d?.errors.length
      ? '<div class="section">' +
        panel(
          "Ошибки запросов",
          table(
            ["Задание", "Модель", "Ошибка"],
            d.errors.map((e) => [
              openLink(e.challenge),
              esc(e.model),
              esc(e.error),
            ]),
          ),
        ) +
        "</div>"
      : "");
  $("runs").value = run || "";
  $("runs").onchange = () => {
    if ($("runs").value) gotoRun($("runs").value);
  };
  $("create").onclick = async () => {
    let cfg = catalog.config;
    if ($("file").files[0]) cfg = JSON.parse(await $("file").files[0].text());
    const r = await api("create", { config: cfg, mode: $("mode").value });
    gotoRun(r.id);
  };
  if ($("advance")) {
    $("advance").disabled = !state.synthetic;
    $("advance").onclick = async () => {
      $("advance").disabled = true;
      document
        .querySelectorAll("[data-review],[data-reject]")
        .forEach((b) => (b.disabled = true));
      try {
        await api("control/advance", {});
      } catch (e) {
        await load();
        throw e;
      }
      notice("Демонстрация запущена");
      setTimeout(load, 500);
    };
    $("pause").onclick = async () => {
      await api("control/pause", {});
      await load();
    };
    $("stop").onclick = async () => {
      if (confirm("Окончательно остановить эксперимент?")) {
        await api("control/stop", {});
        await load();
      }
    };
  }
  for (const b of document.querySelectorAll("[data-review],[data-reject]"))
    b.onclick = async () => {
      const id = b.dataset.review || b.dataset.reject;
      const note = b.dataset.reject
        ? prompt("Причина отклонения")
        : "Проверено оператором";
      if (note === null) return;
      await api("review", { id, approve: !!b.dataset.review, note });
      await load();
    };
}
function blind() {
  mark(ballot.synthetic);
  $("nav").innerHTML = "";
  $("main").innerHTML =
    title(
      "Слепая оценка",
      "Оцените ответ по каждому зафиксированному критерию.",
    ) +
    (ballot.id
      ? panel(
          "Анонимный ответ",
          "<p>" +
            esc(ballot.prompt) + (Object.keys(ballot.materials || {}).length ? "<pre>"+esc(JSON.stringify(ballot.materials,null,2))+"</pre>" : "") +
            "</p><pre>" +
            esc(ballot.answer) +
            '</pre><form id="vote" class="stack">' +
            ballot.rules
              .map(
                (r, i) =>
                  "<fieldset><legend>" +
                  esc(r) +
                  '</legend><label><input required type="radio" name="r' +
                  i +
                  '" value="yes"> Выполнен</label>　<label><input required type="radio" name="r' +
                  i +
                  '" value="no"> Не выполнен</label></fieldset>',
              )
              .join("") +
            '<button class="accent">Сохранить оценку</button></form><small>Осталось ответов · ' +
            ballot.pending +
            "</small>",
        )
      : ballot.synthetic
        ? '<p>Ответы для оценки пока отсутствуют.</p><button id="continueBlind">Продолжить обработку</button>'
        : '<p>Оценки сохранены. Оператор может продолжить эксперимент командой CLI с разрешением на расходы.</p><button id="refreshBlind">Обновить очередь</button>');
  if ($("vote"))
    $("vote").onsubmit = async (ev) => {
      ev.preventDefault();
      const fd = new FormData(ev.target);
      await api("ballot", {
        id: ballot.id,
        checks: ballot.rules.map((_, i) => fd.get("r" + i) === "yes"),
      });
      await load();
    };
  if ($("refreshBlind")) $("refreshBlind").onclick = load;
  if ($("continueBlind"))
    $("continueBlind").onclick = async () => {
      await api("control/advance", {});
      setTimeout(load, 600);
    };
}
function err(e) {
  notice(e.message || String(e));
}
async function render() {
  if (!initialized) return;
  stopTimer();
  document.body.classList.remove("articleonly");
  page = location.hash.slice(1) || "arena";
  if (!sections[page]) page = "arena";
  if (ballot?.id || ballot?.waiting) {
    if ($("detail").open) $("detail").close();
    $("inside").replaceChildren();
    blind();
    return;
  }
  $("nav").innerHTML = pairs(sections)
    .map(
      ([k, v], i) =>
        (i === 5 ? '<div class="split"></div>' : "") +
        '<a href="#' +
        k +
        '" ' +
        (k === page ? 'class="active" aria-current="page"' : "") +
        '><svg viewBox="0 0 24 24" stroke="currentColor" fill="none" stroke-width="1.7" aria-hidden="true"><path d="' +
        icons[i] +
        '"/></svg>' +
        v +
        "</a>",
    )
    .join("");
  if (!d) {
    page = "control";
    document
      .querySelectorAll("nav a")
      .forEach((a) => a.classList.toggle("active", a.hash === "#control"));
    control();
    return;
  }
  if (page === "control") {
    control();
    return;
  }
  mark(d.state.synthetic);
  if (page === "arena") $("main").innerHTML = arena();
  else
    await { library, atlas: atlasPage, alliance, price, replay, article }[
      page
    ]();
}
function scheduleRefresh() {
  clearTimeout(poll);
  if (
    !run ||
    page === "replay" ||
    ballot?.id ||
    d?.state.stage === "done" ||
    d?.state.stopped
  )
    return;
  poll = setTimeout(async () => {
    try {
      const p = await api("progress");
      if (!d || p.seq !== d.events.at(-1)?.seq) await load();
      else scheduleRefresh();
    } catch (e) {
      err(e);
      scheduleRefresh();
    }
  }, 1500);
}
async function load() {
  try {
    catalog = await api("runs");
    run =
      run ||
      (catalog.runs.includes(catalog.default)
        ? catalog.default
        : catalog.runs.at(-1));
    if (run) {
      ballot = await api("ballot");
      if (!ballot.id && !ballot.waiting) {
        d = await api("state");
        mark(d.state.synthetic);
      } else d = null;
    }
    initialized = true;
    await render();
    clearTimeout(poll);
    scheduleRefresh();
  } catch (e) {
    $("main").textContent = e.message;
    err(e);
  }
}
$("close").onclick = () => $("detail").close();
document.addEventListener("click", (ev) => {
  const el = ev.target.closest("[data-task]");
  if (el) showTask(el.dataset.task, el.dataset.config).catch(err);
});
window.addEventListener("hashchange", () =>
  render().then(scheduleRefresh).catch(err),
);
window.addEventListener("unhandledrejection", (e) => err(e.reason));
load();
