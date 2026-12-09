/* LOPS — фронтенд Mini App (Vanilla JS, SVG-графики, UX-фишки) */

let tg = window.Telegram?.WebApp || null;
const state = { tab: "today", me: null, categories: [], habits: [] };

// telegram-web-app.js хостится локально (webapp/telegram-web-app.js) и подключается
// синхронно в index.html — это убирает зависимость от доступности telegram.org.
// Функция ниже — страховка: если SDK по какой-то причине не загрузился из тега,
// догружаем локальную копию с коротким таймаутом.
function loadTelegramSdk(timeoutMs = 1500) {
  return new Promise((resolve) => {
    if (window.Telegram?.WebApp) { resolve(window.Telegram.WebApp); return; }
    let done = false;
    const finish = () => { if (!done) { done = true; resolve(window.Telegram?.WebApp || null); } };
    const s = document.createElement("script");
    s.src = "/static/telegram-web-app.js";
    s.async = true;
    s.onload = finish;
    s.onerror = finish;
    document.head.appendChild(s);
    setTimeout(finish, timeoutMs);
  });
}

/* --------------------------- Утилиты --------------------------- */

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => document.querySelectorAll(sel);

function fmt(cents) {
  const v = (Number(cents) || 0) / 100;
  return v.toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " ₽";
}

function esc(s) {
  return String(s ?? "")
    .replace(/&/g, "\u0026amp;")
    .replace(/</g, "\u0026lt;")
    .replace(/>/g, "\u0026gt;")
    .replace(/"/g, "\u0026quot;");
}

function haptic(type = "light") {
  try { tg?.HapticFeedback?.impactOccurred(type); } catch (_) {}
}

let toastTimer = null;
function toast(msg, isError = false) {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 2600);
}

function initDataFromHash() {
  // Запасной путь: Telegram кладёт initData в хэш URL (#tgWebAppData=...).
  try {
    return new URLSearchParams(location.hash.slice(1)).get("tgWebAppData") || "";
  } catch (_) {
    return "";
  }
}

async function api(path, options = {}) {
  const initData = tg?.initData || initDataFromHash();
  const headers = { "X-Telegram-Init-Data": initData, ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { ...options, headers });
  if (res.status === 401) {
    let detail = "Требуется вход через Telegram";
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    toast(detail, true);
    throw new Error(detail);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    throw new Error(detail);
  }
  if (res.status === 204) return null;
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.blob();
}

/* --------------------------- Графики --------------------------- */

const PALETTE = ["#2f81f7", "#3fb950", "#d29922", "#f85149", "#a371f7", "#39c5cf", "#db6d28", "#8b949e"];

function renderDonut(items) {
  const total = items.reduce((s, i) => s + i.amount, 0) || 1;
  const r = 54, c = 2 * Math.PI * r;
  let offset = 0;
  const arcs = items.map((item, i) => {
    const len = (item.amount / total) * c;
    const seg = `<circle r="${r}" cx="70" cy="70" fill="none" stroke="${PALETTE[i % PALETTE.length]}"
      stroke-width="18" stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-offset}"
      transform="rotate(-90 70 70)"></circle>`;
    offset += len;
    return seg;
  }).join("");

  $("#donut").innerHTML = `
    <svg viewBox="0 0 140 140" width="180" height="180" class="donut-svg">
      <circle r="${r}" cx="70" cy="70" fill="none" stroke="#1c2230" stroke-width="18"></circle>
      ${arcs}
      <text x="70" y="66" text-anchor="middle" fill="#e6edf3" font-size="12">Расход</text>
      <text x="70" y="84" text-anchor="middle" fill="#e6edf3" font-size="14" font-family="monospace">${fmt(total)}</text>
    </svg>`;
  $("#donut-legend").innerHTML = items.map((item, i) => `
    <span class="item"><span class="dot" style="background:${PALETTE[i % PALETTE.length]}"></span>
    ${esc(item.icon)} ${esc(item.name)} — ${item.share}%</span>`).join("");
}

const MONTHS_RU = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];

function renderForecast(f) {
  const rows = [
    `<div class="stat"><span class="muted">Потрачено</span><b>${fmt(f.spent)}</b></div>`,
    `<div class="stat"><span class="muted">Прогноз до конца</span><b>${fmt(f.projected)}</b></div>`,
  ];
  let note = "Задайте бюджет в настройках, чтобы видеть отклонение.";
  if (f.budget) {
    const delta = f.projected - f.budget;
    const over = f.projected > f.budget;
    rows.push(`<div class="stat"><span class="muted">Бюджет</span><b>${fmt(f.budget)}</b></div>`);
    rows.push(`<div class="stat"><span class="muted">${over ? "Перерасход" : "Запас"}</span>
      <b class="${over ? "amount-expense" : "amount-income"}">${over ? "−" : "+"}${fmt(Math.abs(delta))}</b></div>`);
    note = over
      ? "⚠️ При текущем темпе бюджет будет превышен."
      : "✅ При текущем темпе вы укладываетесь в бюджет.";
  }
  $("#forecast").innerHTML =
    `<div class="stat-grid">${rows.join("")}</div><div class="muted" style="margin-top:8px">${note}</div>`;
}

function renderTrend(points) {
  if (!points || !points.length) { $("#trend").innerHTML = '<div class="muted">Нет данных</div>'; return; }
  const max = Math.max(1, ...points.map((p) => Math.max(p.expense || 0, p.income || 0)));
  const lastMonth = points[points.length - 1].month;
  const rows = points.map((p) => {
    const m = Number(p.month.slice(5));
    const isLast = p.month === lastMonth;
    const eW = Math.round(((p.expense || 0) / max) * 100);
    const iW = Math.round(((p.income || 0) / max) * 100);
    return `
      <div class="trend-row${isLast ? " current" : ""}">
        <span class="trend-month">${MONTHS_RU[m - 1]}</span>
        <div class="trend-track">
          <div class="trend-fill expense" style="width:${eW}%"></div>
          <div class="trend-fill income" style="width:${iW}%"></div>
        </div>
        <span class="trend-nums">
          <span class="amount-expense">−${fmt(p.expense || 0)}</span>
          <span class="amount-income">+${fmt(p.income || 0)}</span>
        </span>
      </div>`;
  }).join("");
  const totalExp = points.reduce((s, p) => s + (p.expense || 0), 0);
  const totalInc = points.reduce((s, p) => s + (p.income || 0), 0);
  $("#trend").innerHTML = `
    <div class="trend">${rows}</div>
    <div class="trend-total muted">За ${points.length} мес.:
      <span class="amount-expense">−${fmt(totalExp)}</span> ·
      <span class="amount-income">+${fmt(totalInc)}</span></div>`;
}

function renderCalendar(cal) {
  const statusClass = { done: "done", skipped: "skipped", frozen: "frozen", relapse: "relapse" };
  const habit = cal.habits[0];
  if (!habit) { $("#calendar").innerHTML = '<div class="muted">Нет привычек</div>'; return; }
  const logs = habit.logs || {};
  let cells = "";
  for (let d = 1; d <= cal.days; d++) {
    const key = `${cal.year}-${String(cal.month).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const st = logs[key];
    cells += `<div class="cal-cell ${statusClass[st] || ""}">${d}</div>`;
  }
  $("#calendar").innerHTML = `
    <div class="muted" style="margin-bottom:6px">${esc(habit.icon)} ${esc(habit.title)}</div>
    <div class="calendar">${cells}</div>`;
}

/* --------------------------- Вкладки --------------------------- */

function switchTab(tab) {
  state.tab = tab;
  $$(".tab").forEach((el) => el.classList.add("hidden"));
  $(`#tab-${tab}`).classList.remove("hidden");
  $$(".tabbtn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  haptic("light");
  loadTab(tab);
}

async function loadTab(tab) {
  try {
    if (tab === "today") await renderToday();
    if (tab === "finance") await renderFinance();
    if (tab === "habits") await renderHabits();
    if (tab === "settings") await renderSettings();
  } catch (e) {
    toast(e.message, true);
  }
}

/* --------------------------- Сегодня --------------------------- */

async function renderToday() {
  const data = await api("/api/today");
  const b = data.budget;
  const cls = b.percent >= 100 ? "danger" : b.percent >= 80 ? "warn" : "success";
  $("#today-budget").classList.remove("skeleton");
  $("#today-budget").innerHTML = `
    <h2>Дневной лимит</h2>
    <div class="big">${fmt(b.per_day)}</div>
    <div class="muted">осталось ${fmt(b.remaining)} на ${b.days_left} дн.</div>
    <div class="progress ${cls}"><span style="width:${Math.min(b.percent, 100)}%"></span></div>
    <div class="muted">Потрачено ${fmt(b.spent)} из ${fmt(b.budget)} (${b.percent}%)</div>`;

  $("#today-habits").innerHTML = `<h2>Привычки на сегодня</h2>` + (data.habits.length ? data.habits.map((h) => {
    const done = h.log && ["done", "frozen"].includes(h.log.status);
    return `<div class="list-item">
      <span>${done ? "✅" : "⬜"}</span>
      <div class="grow"><div class="title">${esc(h.icon)} ${esc(h.title)}</div>
      ${h.streak ? `<div class="sub streak">🔥 ${h.streak}</div>` : ""}</div>
      <button class="icon" data-habit="${h.id}" data-done="${done ? 1 : 0}">${done ? "↩️" : "✔️"}</button>
    </div>`;
  }).join("") : '<div class="muted">Привычек на сегодня нет</div>');

  $("#today-recurring").innerHTML = `<h2>Ближайшие платежи</h2>` + (data.recurring.length ? data.recurring.map((r) => `
    <div class="list-item"><div class="grow"><div class="title">${esc(r.title)}</div>
    <div class="sub">${r.days_left === 0 ? "сегодня" : "через " + r.days_left + " дн."}</div></div>
    <span class="amount-expense">${fmt(r.amount)}</span></div>`).join("") : '<div class="muted">Платежей нет</div>');

  $$("#today-habits [data-habit]").forEach((btn) => btn.addEventListener("click", async () => {
    const id = btn.dataset.habit;
    if (btn.dataset.done === "1") return;
    await api(`/api/habits/${id}/log`, { method: "POST", body: JSON.stringify({ status: "done" }) });
    haptic("medium"); toast("Отмечено"); renderToday();
  }));
}

/* --------------------------- Финансы --------------------------- */

async function renderFinance() {
  const month = new Date().toISOString().slice(0, 7);
  const [analytics, forecast, trend, txs] = await Promise.all([
    api(`/api/analytics/month?month=${month}`),
    api(`/api/analytics/forecast?month=${month}`),
    api("/api/analytics/trend?months=6"),
    api(`/api/transactions?month=${month}&limit=50`),
  ]);

  renderDonut(analytics.by_category);
  renderForecast(forecast);
  renderTrend(trend);

  $("#transactions").innerHTML = txs.length ? txs.map((t) => `
    <div class="list-item">
      <div class="grow"><div class="title">${esc(t.category_icon || "❔")} ${esc(t.category_name || "Без категории")}</div>
      <div class="sub">${esc(t.comment || "")}</div></div>
      <span class="${t.type === "income" ? "amount-income" : "amount-expense"}">${t.type === "income" ? "+" : "-"}${fmt(t.amount)}</span>
      <button class="icon" data-repeat="${t.id}">🔁</button>
      <button class="icon danger" data-del="${t.id}">🗑</button>
    </div>`).join("") : '<div class="muted">Операций пока нет</div>';

  $$("#transactions [data-del]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/transactions/${b.dataset.del}`, { method: "DELETE" });
    haptic("medium"); toast("Удалено"); renderFinance();
  }));
  $$("#transactions [data-repeat]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/transactions/${b.dataset.repeat}/repeat`, { method: "POST" });
    haptic("light"); toast("Повторено"); renderFinance();
  }));
}

/* --------------------------- Привычки --------------------------- */

async function renderHabits() {
  const [habits, calendar] = await Promise.all([api("/api/habits"), api("/api/habits/calendar")]);
  state.habits = habits;
  $("#habits-list").innerHTML = habits.length ? habits.map((h) => `
    <div class="list-item">
      <div class="grow"><div class="title">${esc(h.icon)} ${esc(h.title)}</div>
      <div class="sub">${h.habit_type}${h.unit ? " · " + esc(h.unit) : ""} ${h.streak ? `· 🔥${h.streak}` : ""}</div></div>
      ${h.habit_type === "counter" ? `<button class="icon" data-step="${h.id}">➕</button>` : ""}
      <button class="icon" data-log="${h.id}">✔️</button>
    </div>`).join("") : '<div class="muted">Привычек пока нет</div>';
  renderCalendar(calendar);

  $$("#habits-list [data-log]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/habits/${b.dataset.log}/log`, { method: "POST", body: JSON.stringify({ status: "done" }) });
    haptic("medium"); toast("Отмечено"); renderHabits();
  }));
  $$("#habits-list [data-step]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/habits/${b.dataset.step}/step`, { method: "POST", body: JSON.stringify({}) });
    haptic("light"); toast("Шаг добавлен"); renderHabits();
  }));
}

/* --------------------------- Настройки --------------------------- */

async function renderSettings() {
  const me = await api("/api/me");
  state.me = me;
  $("#set-budget").value = (me.monthly_budget / 100).toFixed(2);
  $("#set-tz").value = me.timezone;
  $("#set-morning").value = me.morning_time;
  $("#set-evening").value = me.evening_time;

  const ver = await api("/api/system/version");
  $("#about").textContent = `Версия ${ver.version} · ${ver.commit || "—"}`;
  $("#version").textContent = "v" + ver.version;
}

/* --------------------------- Обработчики --------------------------- */

function openHabitSheet() {
  $("#sheet-title").textContent = "Новая привычка";
  $("#sheet-content").innerHTML = `
    <form id="habit-form" class="col">
      <label>Название
        <input id="hb-title" type="text" placeholder="Например, Чтение" required>
      </label>
      <label>Иконка (эмодзи)
        <input id="hb-icon" type="text" value="✅" maxlength="4">
      </label>
      <label>Тип
        <select id="hb-type">
          <option value="boolean">Да / Нет</option>
          <option value="counter">Счётчик</option>
          <option value="avoid">Избегать (негативная)</option>
        </select>
      </label>
      <label>Цель за день
        <input id="hb-target" type="number" min="1" value="1">
      </label>
      <label>Единица измерения
        <input id="hb-unit" type="text" placeholder="напр. раз, стр, мл">
      </label>
      <button type="submit" class="primary">Создать привычку</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  $("#habit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/habits", {
      method: "POST",
      body: JSON.stringify({
        title: $("#hb-title").value,
        icon: $("#hb-icon").value || "✅",
        habit_type: $("#hb-type").value,
        target_value: parseInt($("#hb-target").value, 10) || 1,
        unit: $("#hb-unit").value,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Привычка создана");
    await renderHabits();
  });
}

function setupHandlers() {
  $$(".tabbtn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  $("#add-habit-btn").addEventListener("click", openHabitSheet);

  $("#quick-add").addEventListener("submit", async (e) => {
    e.preventDefault();
    const amount = parseFloat($("#qa-amount").value);
    if (!amount) return;
    await api("/api/transactions", {
      method: "POST",
      body: JSON.stringify({ amount, comment: $("#qa-comment").value, type: $("#qa-type").value }),
    });
    $("#qa-amount").value = ""; $("#qa-comment").value = "";
    haptic("medium"); toast("Операция добавлена");
    await renderFinance();  // сразу обновляем диаграмму, прогноз и ленту
  });

  $("#export-btn").addEventListener("click", async () => {
    const month = new Date().toISOString().slice(0, 7);
    // В WebView Mini App скачивание файла недоступно — просим бота прислать его в чат.
    await api(`/api/export/xlsx/send?month=${month}`, { method: "POST" });
    haptic("medium"); toast("Отчёт отправлен в чат с ботом");
  });

  $("#settings-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({
        monthly_budget: parseFloat($("#set-budget").value),
        timezone: $("#set-tz").value,
        morning_time: $("#set-morning").value,
        evening_time: $("#set-evening").value,
      }),
    });
    haptic("medium"); toast("Настройки сохранены");
  });

  $("#check-update-btn").addEventListener("click", async () => {
    try {
      const info = await api("/api/system/update/check", { method: "POST" });
      if (!info.has_update) { toast("Обновлений нет"); return; }
      $("#update-info").innerHTML = `Доступна версия <b>${esc(info.latest)}</b>. ` +
        `<button id="apply-update" class="primary">Обновить и перезапустить</button>`;
      $("#apply-update").addEventListener("click", async () => {
        await api("/api/system/update/apply", { method: "POST" });
        toast("Обновление запущено, перезагрузка…");
        setTimeout(() => location.reload(), 8000);
      });
    } catch (e) { toast(e.message, true); }
  });

  $$("#sheet [data-close]").forEach((el) => el.addEventListener("click", () => $("#sheet").classList.add("hidden")));
}

/* --------------------------- Инициализация --------------------------- */

async function init() {
  tg = (await loadTelegramSdk()) || tg;
  try {
    tg?.ready?.();
    tg?.expand?.();
    tg?.disableVerticalSwipes?.();
  } catch (_) {}

  setupHandlers();
  if (!(tg?.initData || initDataFromHash())) {
    toast("Откройте дашборд кнопкой в боте", true);
  }
  await loadTab("today");
}

document.addEventListener("DOMContentLoaded", init);
