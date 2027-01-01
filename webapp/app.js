/* LOPS — фронтенд Mini App (Vanilla JS, SVG-графики, UX-фишки) */

let tg = window.Telegram?.WebApp || null;
const state = { tab: "today", me: null, categories: [], habits: [], calMonth: null, templates: [], txPage: 0, selectedDate: null, dayItems: [] };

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

function fmtDate(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }) + " " +
    d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
}

function fmtDayMonth(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" });
}

function fmtNum(n, digits = 0) {
  return (Number(n) || 0).toLocaleString("ru-RU", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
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

// Тост с действием «Отменить» (оптимистичное удаление с восстановлением).
function toastUndo(msg, onUndo) {
  const el = $("#toast");
  el.classList.remove("error");
  el.innerHTML = `<span>${esc(msg)}</span><button type="button" class="undo">Отменить</button>`;
  el.classList.remove("hidden");
  const done = () => { clearTimeout(toastTimer); el.classList.add("hidden"); };
  el.querySelector(".undo").addEventListener("click", async () => {
    done();
    try { await onUndo(); } catch (_) {}
  });
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 5000);
}

function confirmDialog(message, onConfirm) {
  // В WebView Telegram нативный confirm() часто недоступен — используем tg.showConfirm.
  if (tg?.showConfirm) {
    tg.showConfirm(message, (ok) => { if (ok) onConfirm(); });
  } else if (window.confirm(message)) {
    onConfirm();
  }
}

function initDataFromHash() {
  // Запасной путь: Telegram кладёт initData в хэш URL (#tgWebAppData=...).
  try {
    return new URLSearchParams(location.hash.slice(1)).get("tgWebAppData") || "";
  } catch (_) {
    return "";
  }
}

const CACHE_PREFIX = "lops_cache:";

function readCache(path) {
  try {
    const raw = localStorage.getItem(CACHE_PREFIX + path);
    return raw ? JSON.parse(raw) : null;
  } catch (_) { return null; }
}

function writeCache(path, data) {
  try { localStorage.setItem(CACHE_PREFIX + path, JSON.stringify(data)); } catch (_) {}
}

// In-memory кэш на время сессии: убирает повторные сетевые запросы при
// переключении вкладок (раньше каждый switchTab перезагружал всё заново).
// TTL небольшой — данные остаются актуальными; мутации сбрасывают кэш целиком.
const MEM_TTL_MS = 20000;
const memCache = new Map();

function memGet(path) {
  const hit = memCache.get(path);
  if (!hit) return undefined;
  if (Date.now() - hit.ts > MEM_TTL_MS) { memCache.delete(path); return undefined; }
  return hit.data;
}

function memSet(path, data) { memCache.set(path, { data, ts: Date.now() }); }

function memClear() { memCache.clear(); }

async function api(path, options = {}) {
  const initData = tg?.initData || initDataFromHash();
  const headers = { "X-Telegram-Init-Data": initData, ...(options.headers || {}) };
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";
  const method = (options.method || "GET").toUpperCase();
  if (method === "GET") {
    const fresh = memGet(path);
    if (fresh !== undefined) return fresh;
  }
  let res;
  try {
    res = await fetch(path, { ...options, headers });
  } catch (err) {
    // Нет сети: для GET отдаём последние сохранённые данные (offline-заглушка).
    if (method === "GET") {
      const cached = readCache(path);
      if (cached !== null) {
        toast("Нет сети — показаны сохранённые данные", true);
        return cached;
      }
    }
    throw err;
  }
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
  if (res.status === 204) {
    if (method !== "GET") memClear();
    return null;
  }
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    const data = await res.json();
    if (method === "GET") { memSet(path, data); writeCache(path, data); }
    else memClear();
    return data;
  }
  if (method !== "GET") memClear();
  return res.blob();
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
  // Показываем только месяцы, где были операции: пустые «−0,00 / +0,00» создают шум.
  const meaningful = points.filter((p) => (p.expense || 0) > 0 || (p.income || 0) > 0);
  if (!meaningful.length) { $("#trend").innerHTML = '<div class="muted">Нет данных за последние месяцы</div>'; return; }
  const max = Math.max(1, ...meaningful.map((p) => Math.max(p.expense || 0, p.income || 0)));
  const lastMonth = points[points.length - 1].month;
  const rows = meaningful.map((p) => {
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
  const totalExp = meaningful.reduce((s, p) => s + (p.expense || 0), 0);
  const totalInc = meaningful.reduce((s, p) => s + (p.income || 0), 0);
  $("#trend").innerHTML = `
    <div class="trend">${rows}</div>
    <div class="trend-total muted">За ${meaningful.length} мес.:
      <span class="amount-expense">−${fmt(totalExp)}</span> ·
      <span class="amount-income">+${fmt(totalInc)}</span></div>`;
}

const MONTHS_FULL_RU = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
const WEEKDAYS_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

function shiftMonth(ym, delta) {
  const base = ym || new Date().toISOString().slice(0, 7);
  const [y, m] = base.split("-").map(Number);
  const d = new Date(y, m - 1 + delta, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/* --------------------------- Привычки: карточки и единая сетка --------------------------- */

const HABIT_AVATAR_COLORS = ["#2f81f7", "#3fb950", "#d29922", "#a371f7", "#39c5cf", "#db6d28", "#f85149", "#8b949e"];

// Цвет аватара — детерминированно из id/названия (одинаков между рендерами).
function habitAvatarColor(habit) {
  const key = String(habit.id ?? habit.title ?? "");
  let h = 0;
  for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) % 997;
  return HABIT_AVATAR_COLORS[h % HABIT_AVATAR_COLORS.length];
}

// Круглый ринг прогресса для счётчика (тап — добавить шаг).
function ringHTML(habit, value, target) {
  const r = 18;
  const c = 2 * Math.PI * r;
  const pct = Math.max(0, Math.min(1, target ? value / target : 0));
  const off = c * (1 - pct);
  return `<button class="ring-btn" data-step="${habit.id}" aria-label="Добавить шаг">
    <svg class="ring-svg" viewBox="0 0 46 46" aria-hidden="true">
      <circle class="ring-bg" cx="23" cy="23" r="${r}"></circle>
      <circle class="ring-fg" cx="23" cy="23" r="${r}" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"></circle>
    </svg>
    <span class="ring-plus">＋</span>
  </button>`;
}

// Единая адаптивная сетка: boolean/avoid → цвет по статусу, counter → число + интенсивность.
function habitGridHTML(habit, calHabit, cal) {
  const isCounter = habit.habit_type === "counter";
  const target = Number(habit.target_value || 1);
  const isDaily = habit.schedule_type === "daily";
  const sched = Array.isArray(habit.schedule_value) ? habit.schedule_value : [0, 1, 2, 3, 4, 5, 6];
  const logs = (calHabit && calHabit.logs) || {};
  const now = new Date();
  const todayMid = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const todayKey = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const first = new Date(cal.year, cal.month - 1, 1);
  const lead = (first.getDay() + 6) % 7; // Пн = 0
  let cells = "";
  for (let i = 0; i < lead; i++) cells += '<div class="hgrid-cell empty"></div>';
  let total = 0, scheduled = 0, done = 0;
  for (let d = 1; d <= cal.days; d++) {
    const dt = new Date(cal.year, cal.month - 1, d);
    const key = `${cal.year}-${String(cal.month).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const log = logs[key];
    const scheduledDay = !isDaily || sched.includes((dt.getDay() + 6) % 7);
    const future = dt > todayMid;
    let cls = "";
    let style = "";
    let inner = "";
    if (isCounter) {
      const value = Number((log && log.value) || 0);
      if (scheduledDay && !future) { scheduled++; total += value; }
      if (value > 0) {
        const alpha = (0.18 + 0.6 * Math.min(1, value / target)).toFixed(2);
        style = ` style="background:rgba(63,185,80,${alpha});border-color:var(--success)"`;
        cls = value >= target ? " done" : " partial";
        inner = `<span class="hv">${value}</span>`;
      } else if (scheduledDay && !future) {
        cls = " missed";
      }
      if (scheduledDay && value >= target) done++;
    } else {
      const status = log ? log.status : null;
      const isAvoid = habit.habit_type === "avoid";
      let st = status;
      // Для негативных привычек отсутствие лога — «чистый» день, а не пропуск.
      if (!st && scheduledDay && !future && !isAvoid) st = "missed";
      if (scheduledDay && !future) scheduled++;
      if (st === "done" || st === "frozen") done++;
      cls = st ? " " + st : "";
      inner = `<span class="hd">${d}</span>`;
    }
    const todayCls = key === todayKey ? " today" : "";
    cells += `<div class="hgrid-cell${cls}${todayCls}"${style}>${inner}</div>`;
  }
  const pct = scheduled ? Math.round((done / scheduled) * 100) : 0;
  const head = `<div class="hgrid-head">${WEEKDAYS_RU.map((w) => `<span>${w[0]}</span>`).join("")}</div>`;
  const unit = habit.unit ? " " + esc(habit.unit) : "";
  // Для счётчиков показываем цель — иначе непонятно, почему серия/прогресс нулевые.
  let totalLine = isCounter
    ? `<div class="habit-total">🎯 Цель: <b>${target}</b>${unit} · Итого: <b>${total}</b>${unit} · ${done}/${scheduled} (${pct}%)</div>`
    : "";
  if (habit.schedule_type === "weekly_target" && habit.week_target) {
    totalLine += `<div class="habit-total">📅 На этой неделе: <b>${Number(habit.week_done || 0)}</b>/${Number(habit.week_target)}</div>`;
  }
  return head + `<div class="habit-grid">${cells}</div>` + totalLine;
}

function habitCardHTML(habit, calHabit, cal, curHabit, todayKey, isCurrentMonth) {
  const isCounter = habit.habit_type === "counter";
  const target = Number(habit.target_value || 1);
  // Состояние «сегодня» и действие (ринг/галочка) актуальны только для текущего месяца:
  // в других месяцах карточка показывает историю (сетку) без отметки на «сегодня».
  const curLog = isCurrentMonth && curHabit && curHabit.logs ? curHabit.logs[todayKey] : null;
  const todayValue = Number((curLog && curLog.value) || 0);
  const todayStatus = curLog ? curLog.status : null;
  const isDone = isCurrentMonth
    && (isCounter ? todayValue >= target : ["done", "frozen"].includes(todayStatus));
  const streak = Number(habit.streak || 0);
  const streakIcon = habit.habit_type === "avoid" ? "🛡" : "🔥";
  const streakText = `${streakIcon} Серия: ${streak}`;
  // В шапке карточки — серия и запасные дни (если накоплены).
  const spareBadge = habit.spare && habit.spare.available ? ` · 🛟 ${habit.spare.available}` : "";
  const meta = streakText + spareBadge;
  const action = !isCurrentMonth
    ? ""
    : isCounter
      ? ringHTML(habit, todayValue, target)
      : `<button class="check-btn${isDone ? " done" : ""}" data-log="${habit.id}" data-done="${isDone ? 1 : 0}" aria-label="${isDone ? "Выполнено" : "Отметить"}">${isDone ? "✓" : ""}</button>`;
  const color = habitAvatarColor(habit);
  return `<div class="habit-card${isDone ? " done" : ""}">
    <div class="habit-top">
      <div class="habit-avatar" style="--av:${color}22;color:${color}">${esc(habit.icon || "✅")}</div>
      <div class="grow"><div class="title">${esc(habit.title)}</div><div class="sub">${meta}</div></div>
      ${action}
      <button class="icon habit-menu" data-menu="${habit.id}" aria-label="Действия">⋮</button>
    </div>
    ${habitGridHTML(habit, calHabit, cal)}
  </div>`;
}

/* --------------------------- Дневной вид «Сегодня» --------------------------- */

function todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function isoOfDate(d) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const KIND_LABELS = { habit: "Привычка", recurring_task: "Периодическая задача", task: "Задача" };

// Выполнена ли запись в свой день (счётчик — по достижению цели).
function isItemDone(item) {
  const log = item.log || {};
  if (item.habit_type === "counter") return Number(log.value || 0) >= Number(item.target_value || 1);
  return ["done", "frozen"].includes(log.status);
}

// Лента дней недели, содержащей выбранный день (Пн→Вс).
function weekStripHTML(selected) {
  const sel = new Date(`${selected}T00:00:00`);
  const monday = new Date(sel);
  monday.setDate(sel.getDate() - ((sel.getDay() + 6) % 7));
  const tKey = todayISO();
  let cells = "";
  for (let i = 0; i < 7; i++) {
    const d = new Date(monday);
    d.setDate(monday.getDate() + i);
    const key = isoOfDate(d);
    const cls = key === tKey ? " is-today" : "";
    const act = key === selected ? " active" : "";
    cells += `<button class="wday${cls}${act}" data-day="${key}">
      <span class="wd-name">${WEEKDAYS_RU[(d.getDay() + 6) % 7]}</span>
      <span class="wd-num">${d.getDate()}</span>
    </button>`;
  }
  return cells;
}

// Карточка записи в дневном списке «Сегодня».
function dayCardHTML(item) {
  const isCounter = item.habit_type === "counter";
  const isAvoid = item.habit_type === "avoid";
  const log = item.log || {};
  const value = Number(log.value || 0);
  const target = Number(item.target_value || 1);
  const isDone = isItemDone(item);
  const color = habitAvatarColor(item);
  const tag = KIND_LABELS[item.kind] || "Привычка";
  const progress = isCounter ? `<span class="tag">${value}/${target}${item.unit ? " " + esc(item.unit) : ""}</span>` : "";
  const streak = item.streak ? `<span class="tag">${isAvoid ? "🛡" : "🔥"} ${item.streak}</span>` : "";
  const clock = (Array.isArray(item.remind_times) && item.remind_times.length) ? `<span class="day-clock" title="Напоминания">🕒</span>` : "";
  const action = isCounter
    ? `<button class="day-action" data-step="${item.id}" aria-label="Добавить шаг">＋</button>`
    : `<button class="day-action check${isDone ? " done" : ""}" data-log="${item.id}" data-done="${isDone ? 1 : 0}" aria-label="${isDone ? "Снять" : "Отметить"}">${isDone ? "✓" : ""}</button>`;
  return `<div class="day-card${isDone ? " done" : ""}">
    <div class="habit-avatar" style="--av:${color}22;color:${color}">${esc(item.icon || "✅")}</div>
    <div class="grow">
      <div class="title">${esc(item.title)}</div>
      <div class="day-tags"><span class="tag">${tag}</span>${progress}${streak}</div>
    </div>
    ${clock}
    ${action}
    <button class="icon habit-menu" data-menu="${item.id}" aria-label="Действия">⋮</button>
  </div>`;
}

/* --------------------------- Вкладки --------------------------- */

function financeOn() {
  // undefined (me ещё не загружен) считаем включённым — дефолт схемы = 1.
  return !state.me || state.me.finance_enabled !== false;
}

// Скрыть/показать всё, что связано с финансами: вкладку и финансовые карточки.
function applyFinanceVisibility() {
  const on = financeOn();
  document
    .querySelector('.tabbtn[data-tab="finance"]')
    ?.classList.toggle("hidden", !on);
  $("#today-budget")?.classList.toggle("hidden", !on);
  $("#today-recurring")?.closest(".card")?.classList.toggle("hidden", !on);
  $("#budget-row")?.classList.toggle("hidden", !on);
  if (!on && state.tab === "finance") switchTab("today");
}

function switchTab(tab) {
  state.tab = tab;
  $$(".tab").forEach((el) => el.classList.add("hidden"));
  $(`#tab-${tab}`).classList.remove("hidden");
  $$(".tabbtn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  // Переключатель месяца в шапке виден только на вкладке «Привычки».
  $("#habits-month-nav")?.classList.toggle("hidden", tab !== "habits");
  haptic("light");
  loadTab(tab);
}

async function loadTab(tab) {
  try {
    if (tab === "today") await renderToday();
    if (tab === "finance") await renderFinance();
    if (tab === "habits") await renderHabits();
    if (tab === "nutrition") await renderNutrition();
    if (tab === "settings") await renderSettings();
  } catch (e) {
    toast(e.message, true);
  }
}

/* --------------------------- Сегодня --------------------------- */

async function renderToday() {
  const sel = state.selectedDate || todayISO();
  state.selectedDate = sel;
  const data = await api(`/api/today?date=${sel}`);
  const isToday = !!data.is_today;
  const dayWord = isToday ? "сегодня" : "за " + fmtDayMonth(sel);

  // Лента дней недели (выбор дня; по умолчанию — сегодня).
  const strip = $("#today-weekstrip");
  if (strip) {
    strip.innerHTML = weekStripHTML(sel);
    $$("#today-weekstrip [data-day]").forEach((btn) => btn.addEventListener("click", () => {
      state.selectedDate = btn.dataset.day;
      haptic("light");
      renderToday();
    }));
  }

  // Карточка бюджета: факт выбранного дня против дневного лимита + месяц.
  const b = data.budget || {};
  const st = data.spent_today || { expense: 0, income: 0, count: 0 };
  const dayLimit = b.per_day;
  const daySpent = st.expense;
  const dayLeft = Math.max(dayLimit - daySpent, 0);
  const dayPct = dayLimit ? Math.min(Math.round((daySpent / dayLimit) * 100), 100) : 0;
  const dayCls = dayPct >= 100 ? "danger" : dayPct >= 80 ? "warn" : "success";
  const monthCls = b.percent >= 100 ? "danger" : b.percent >= 80 ? "warn" : "success";
  $("#today-budget").classList.toggle("hidden", !financeOn());
  if (financeOn()) {
    $("#today-budget").classList.remove("skeleton");
    $("#today-budget").innerHTML = `
      <h2>Траты ${dayWord}</h2>
      <div class="big">${fmt(daySpent)}</div>
      <div class="muted">дневной лимит ${fmt(dayLimit)} · остаток ${fmt(dayLeft)}</div>
      <div class="progress ${dayCls}"><span style="width:${dayPct}%"></span></div>
      <div class="muted" style="margin-top:8px">За месяц: ${fmt(b.spent)} из ${fmt(b.budget)} (${b.percent}%)</div>
      <div class="progress ${monthCls}"><span style="width:${Math.min(b.percent, 100)}%"></span></div>`;
  }

  // Карточка питания: КБЖУ выбранного дня против нормы + вода.
  const n = data.nutrition || {};
  const t = n.totals || {};
  const tg = n.targets || {};
  const w = data.water || { total_ml: 0, target_ml: 0, percent: 0 };
  const kcal = Math.round(Number(t.calories || 0));
  const kcalTarget = Math.round(Number(tg.calories || 0));
  const kcalPct = Math.min(Number((n.percent || {}).calories || 0), 100);
  $("#today-nutrition").classList.remove("skeleton");
  $("#today-nutrition").innerHTML = `
    <h2>Питание ${dayWord}</h2>
    <div class="row" style="justify-content:space-between">
      <span class="muted">Калории</span>
      <span class="mono">${kcal}${kcalTarget ? " / " + kcalTarget : ""} ккал</span>
    </div>
    <div class="progress ${kcalPct >= 100 ? "danger" : ""}"><span style="width:${kcalPct}%"></span></div>
    <div class="muted" style="margin-top:6px">Б ${fmtNum(t.protein, 1)} · Ж ${fmtNum(t.fat, 1)} · У ${fmtNum(t.carbs, 1)} г</div>
    <div class="row" style="justify-content:space-between;margin-top:10px">
      <span class="muted">💧 Вода</span>
      <span class="mono">${w.total_ml}${w.target_ml ? " / " + w.target_ml : ""} мл</span>
    </div>
    <div class="progress"><span style="width:${Math.min(w.percent, 100)}%"></span></div>`;

  // Дневной список: общий прогресс + карточки записей (привычки и задачи).
  const items = data.habits || [];
  state.dayItems = items;
  const doneCount = items.filter(isItemDone).length;
  const total = items.length;
  const pct = total ? Math.round((doneCount / total) * 100) : 0;
  const header = `<div class="day-progress">
      <div class="row" style="justify-content:space-between"><span class="muted">ПРОГРЕСС</span><span class="mono">${pct}%</span></div>
      <div class="progress ${pct >= 100 ? "success" : ""}"><span style="width:${pct}%"></span></div>
    </div>`;
  const body = total
    ? items.map((it) => dayCardHTML(it)).join("")
    : `<div class="empty-state">
        <div class="empty-ic">🗓</div>
        <b>На этот день ничего не запланировано</b>
        <div class="muted">Привычки и задачи, которые вы добавите, появятся здесь в те дни, когда они запланированы.</div>
        <button class="primary" id="day-add-btn">Добавить</button>
      </div>`;
  $("#today-habits").innerHTML = header + body;

  $("#day-add-btn")?.addEventListener("click", openQuickActionsSheet);
  $$("#today-habits [data-log]").forEach((btn) => btn.addEventListener("click", async () => {
    const id = btn.dataset.log;
    if (btn.dataset.done === "1") {
      await api(`/api/habits/${id}/log?log_date=${sel}`, { method: "DELETE" });
    } else {
      await api(`/api/habits/${id}/log`, { method: "POST", body: JSON.stringify({ status: "done", log_date: sel }) });
    }
    haptic("medium"); toast("Готово"); renderToday();
  }));
  $$("#today-habits [data-step]").forEach((btn) => btn.addEventListener("click", async () => {
    await api(`/api/habits/${btn.dataset.step}/step`, { method: "POST", body: JSON.stringify({ log_date: sel }) });
    haptic("light"); toast("Шаг добавлен"); renderToday();
  }));
  $$("#today-habits [data-menu]").forEach((btn) => btn.addEventListener("click", () => {
    const item = (state.dayItems || []).find((x) => String(x.id) === btn.dataset.menu);
    if (item) openDayItemSheet(item, sel);
  }));

  // Долги со сроком: показываем карточку только при наличии ближайших/просроченных.
  const debts = (data.debts || []) ;
  const debtsCard = $("#today-debts");
  if (!financeOn()) {
    debtsCard.classList.add("hidden");
  } else if (debts.length) {
    debtsCard.classList.remove("hidden");
    debtsCard.innerHTML = `<h2>Долги со сроком</h2>` + debts.map((d) => {
      const dir = d.direction === "i_owe" ? "я должен" : "мне должны";
      const dl = d.days_left;
      let when = "";
      if (dl === null || dl === undefined) when = "";
      else if (dl < 0) when = `просрочено ${Math.abs(dl)} дн.`;
      else if (dl === 0) when = "сегодня";
      else when = `через ${dl} дн.`;
      const overdue = dl !== null && dl !== undefined && dl < 0;
      return `<div class="list-item"><div class="grow"><div class="title">${esc(d.counterparty)}</div>
        <div class="sub">${dir}${when ? " · " + when : ""}</div></div>
        <span class="${overdue ? "amount-expense" : ""}">${fmt(d.amount)}</span></div>`;
    }).join("");
  } else {
    debtsCard.classList.add("hidden");
  }

  const recCard = $("#today-recurring").closest(".card");
  if (financeOn()) {
    recCard?.classList.remove("hidden");
    $("#today-recurring").innerHTML = `<h2>Ближайшие платежи</h2>` + (data.recurring.length ? data.recurring.map((r) => `
    <div class="list-item"><div class="grow"><div class="title">${esc(r.title)}</div>
    <div class="sub">${r.days_left === 0 ? "сегодня" : "через " + r.days_left + " дн."}</div></div>
    <span class="amount-expense">${fmt(r.amount)}</span></div>`).join("") : '<div class="muted">Платежей нет</div>');
  } else {
    recCard?.classList.add("hidden");
  }

  setTopDate(sel);
}

/* --------------------------- Финансы --------------------------- */

const TX_PAGE = 10;

async function renderFinance() {
  if (!financeOn()) return;
  const month = new Date().toISOString().slice(0, 7);
  const page = state.txPage || 0;
  const [analytics, forecast, trend, txs, templates, debts] = await Promise.all([
    api(`/api/analytics/month?month=${month}`),
    api(`/api/analytics/forecast?month=${month}`),
    api("/api/analytics/trend?months=6"),
    api(`/api/transactions?month=${month}&limit=${TX_PAGE}&offset=${page * TX_PAGE}`),
    api("/api/templates"),
    api("/api/debts"),
  ]);

  renderDonut(analytics.by_category);
  renderForecast(forecast);
  renderTrend(trend);
  renderLimits(analytics.limits);
  renderTemplates(templates);
  renderDebts(debts);

  $("#transactions").innerHTML = txs.length ? txs.map((t) => `
    <div class="list-item">
      <div class="grow"><div class="title">${esc(t.category_icon || "❔")} ${esc(t.category_name || "Без категории")}</div>
      <div class="sub">${fmtDate(t.created_at)}${t.comment ? " · " + esc(t.comment) : ""}</div></div>
      <span class="amount ${t.type === "income" ? "amount-income" : "amount-expense"}">${t.type === "income" ? "+" : "-"}${fmt(t.amount)}</span>
      <button class="icon" data-txmenu="${t.id}" aria-label="Действия">⋯</button>
    </div>`).join("") : '<div class="muted">Операций за этот месяц нет</div>';

  // Пагинация операций: по 10 на страницу (offset уже поддержан на бэке).
  const hasPrev = page > 0;
  const hasNext = txs.length === TX_PAGE;
  const pager = $("#tx-pager");
  if (pager) {
    pager.classList.toggle("hidden", !hasPrev && !hasNext);
    pager.innerHTML = `
      <button class="mini" data-page="prev"${hasPrev ? "" : " disabled"}>‹</button>
      <span class="muted">Страница ${page + 1}</span>
      <button class="mini" data-page="next"${hasNext ? "" : " disabled"}>›</button>`;
    pager.querySelector("[data-page='prev']")?.addEventListener("click", () => { state.txPage = Math.max(0, page - 1); renderFinance(); });
    pager.querySelector("[data-page='next']")?.addEventListener("click", () => { state.txPage = page + 1; renderFinance(); });
  }

  $$("#transactions [data-txmenu]").forEach((b) => b.addEventListener("click", () => {
    const tx = txs.find((x) => x.id === Number(b.dataset.txmenu));
    if (tx) openTxActionsSheet(tx);
  }));
}

function openTxActionsSheet(tx) {
  $("#sheet-title").textContent = "Операция";
  $("#sheet-content").innerHTML = `
    <div class="col">
      <div class="list-item">
        <div class="grow"><div class="title">${esc(tx.category_icon || "❔")} ${esc(tx.category_name || "Без категории")}</div>
        <div class="sub">${fmtDate(tx.created_at)}${tx.comment ? " · " + esc(tx.comment) : ""}</div></div>
        <span class="amount ${tx.type === "income" ? "amount-income" : "amount-expense"}">${tx.type === "income" ? "+" : "-"}${fmt(tx.amount)}</span>
      </div>
      <button class="ghost" data-act="repeat">🔁 Повторить</button>
      <button class="ghost danger" data-act="delete">🗑 Удалить</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#sheet-content [data-act='repeat']").addEventListener("click", async () => {
    await api(`/api/transactions/${tx.id}/repeat`, { method: "POST" });
    $("#sheet").classList.add("hidden");
    haptic("light"); toast("Повторено"); renderFinance();
  });
  $("#sheet-content [data-act='delete']").addEventListener("click", async () => {
    $("#sheet").classList.add("hidden");
    await api(`/api/transactions/${tx.id}`, { method: "DELETE" });
    haptic("medium");
    toastUndo("Удалено", async () => {
      await api("/api/transactions", {
        method: "POST",
        body: JSON.stringify({ amount: tx.amount / 100, comment: tx.comment || "", type: tx.type, category_id: tx.category_id }),
      });
      toast("Восстановлено"); renderFinance();
    });
    renderFinance();
  });
}

// Шторка «Быстрые действия» на вкладке «Финансы»: что добавить.
function openFinanceQuickActionsSheet() {
  $("#sheet-title").textContent = "Быстрые действия";
  $("#sheet-content").innerHTML = `
    <div class="col quick-actions">
      <button class="qa-item" data-fin="expense">
        <span class="qa-ic">🧾</span>
        <span class="grow"><b>Добавить расход</b><small>Еда, покупки, счета.</small></span>
        <span class="qa-chev">›</span>
      </button>
      <button class="qa-item" data-fin="income">
        <span class="qa-ic">💰</span>
        <span class="grow"><b>Добавить доход</b><small>Зарплата, бонусы, поступления.</small></span>
        <span class="qa-chev">›</span>
      </button>
      <button class="qa-item" data-fin="recurring">
        <span class="qa-ic">🔁</span>
        <span class="grow"><b>Регулярные платежи</b><small>Аренда, подписки, коммуналка.</small></span>
        <span class="qa-chev">›</span>
      </button>
      <button class="qa-item" data-fin="debt">
        <span class="qa-ic">🤝</span>
        <span class="grow"><b>Долг или заём</b><small>Деньги, которые даёте в долг или занимаете.</small></span>
        <span class="qa-chev">›</span>
      </button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $$("#sheet-content [data-fin]").forEach((b) => b.addEventListener("click", () => {
    haptic("light");
    const v = b.dataset.fin;
    if (v === "recurring") openRecurringManageSheet();
    else if (v === "debt") openDebtsManageSheet();
    else openTxSheet(v);
  }));
}

// Форма новой операции (расход/доход) — вместо inline-блока «Быстрое добавление».
async function openTxSheet(type = "expense") {
  const cats = state.categories.length ? state.categories : await api("/api/categories");
  state.categories = cats;
  const typeCats = cats.filter((c) => c.type === type);
  const tpls = type === "expense" ? (state.templates || []) : [];
  $("#sheet-title").textContent = type === "income" ? "Новый доход" : "Новый расход";
  $("#sheet-content").innerHTML = `
    <form id="tx-form" class="col">
      ${tpls.length ? `<div class="field-label">Из шаблона</div>
      <div class="chips">${tpls.map((t) => `<button type="button" class="chip" data-tpl="${t.id}">${esc(t.icon)} ${esc(t.title)} · ${fmt(t.amount)}</button>`).join("")}</div>` : ""}
      <label>Сумма, ₽
        <input id="tx-amount" type="number" step="0.01" inputmode="decimal" required>
      </label>
      <label>Комментарий
        <input id="tx-comment" type="text" placeholder="Напр. кофе">
      </label>
      <div class="field-label">Категория</div>
      ${ddHTML("tx-cat", [{ v: "", label: "Без категории" }, ...typeCats.map((c) => ({ v: String(c.id), label: `${esc(c.icon)} ${esc(c.name)}` }))], "")}
      <button type="submit" class="primary">${type === "income" ? "Добавить доход" : "Добавить расход"}</button>
      ${type === "expense" ? '<button type="button" id="tx-manage-tpl" class="ghost">⚙️ Управление шаблонами</button>' : ""}
    </form>`;
  $("#sheet").classList.remove("hidden");
  ddInit("tx-cat"); // Без инициализации дропдаун «мертв»: категория не выбирается кликом.
  $$("#sheet-content [data-tpl]").forEach((b) => b.addEventListener("click", () => {
    const t = (state.templates || []).find((x) => String(x.id) === b.dataset.tpl);
    if (!t) return;
    $("#tx-amount").value = (t.amount / 100).toFixed(2);
    $("#tx-comment").value = t.title || "";
    if (t.category_id) ddSet("tx-cat", String(t.category_id));
  }));
  $("#tx-manage-tpl")?.addEventListener("click", openTemplatesManageSheet);
  $("#tx-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const catId = parseInt(ddValue("tx-cat"), 10);
    await api("/api/transactions", {
      method: "POST",
      body: JSON.stringify({
        amount: parseFloat($("#tx-amount").value),
        comment: $("#tx-comment").value,
        type,
        category_id: Number.isNaN(catId) ? null : catId,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Добавлено");
    state.txPage = 0;
    await renderFinance();
  });
}

/* --------------------------- Лимиты и шаблоны --------------------------- */

function renderLimits(limits) {
  const withLimit = (limits || []).filter((l) => l.limit > 0);
  if (!withLimit.length) {
    $("#limits").innerHTML = '<div class="muted">Лимиты не заданы. Установите их в «Категории и лимиты».</div>';
    return;
  }
  $("#limits").innerHTML = withLimit.map((l) => {
    const cls = l.percent >= 100 ? "danger" : l.percent >= 80 ? "warn" : "success";
    return `<div class="limit-row">
      <div class="limit-head"><span>${esc(l.icon)} ${esc(l.name)}</span>
      <span class="mono">${fmt(l.spent)} / ${fmt(l.limit)}</span></div>
      <div class="progress ${cls}"><span style="width:${Math.min(l.percent, 100)}%"></span></div>
      <div class="muted">${l.percent}%</div>
    </div>`;
  }).join("");
}

function renderTemplates(templates) {
  // Блок «Быстрые шаблоны» убран с экрана — шаблоны показываются чипами внутри формы добавления.
  state.templates = templates;
}

async function openCategoriesSheet() {
  const cats = await api("/api/categories");
  state.categories = cats;
  $("#sheet-title").textContent = "Категории";
  $("#sheet-content").innerHTML = `
    <div class="col">
      ${cats.length ? cats.map((c) => `
        <div class="list-item">
          <div class="grow"><div class="title">${esc(c.icon)} ${esc(c.name)}</div>
          <div class="sub">${c.type === "income" ? "доход" : "расход"}${c.monthly_limit ? " · лимит " + fmt(c.monthly_limit) : ""}</div></div>
          <button class="icon" data-catedit="${c.id}" aria-label="Изменить">✏️</button>
          <button class="icon danger" data-catdel="${c.id}" aria-label="Удалить">🗑</button>
        </div>`).join("") : '<div class="muted">Категорий нет</div>'}
      <button id="cat-add" class="primary">➕ Добавить категорию</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#cat-add").addEventListener("click", () => openCategorySheet());
  $$("#sheet-content [data-catedit]").forEach((b) => b.addEventListener("click", () => {
    const c = cats.find((x) => x.id === Number(b.dataset.catedit));
    if (c) openCategorySheet(c);
  }));
  $$("#sheet-content [data-catdel]").forEach((b) => b.addEventListener("click", () => {
    const c = cats.find((x) => x.id === Number(b.dataset.catdel));
    if (!c) return;
    confirmDialog(`Удалить категорию «${c.name}»?`, async () => {
      await api(`/api/categories/${c.id}`, { method: "DELETE" });
      haptic("medium"); toast("Категория удалена"); openCategoriesSheet(); renderFinance();
    });
  }));
}

function openCategorySheet(cat = null) {
  const c = cat || {};
  const isEdit = !!cat;
  const ICONS = ["🍔", "🚌", "🏠", "🛍", "💊", "🎬", "📱", "📦", "💼", "💰", "🎁", "✈️"];
  let chosenIcon = c.icon || "📦";
  $("#sheet-title").textContent = isEdit ? "Изменить категорию" : "Новая категория";
  $("#sheet-content").innerHTML = `
    <form id="cat-form" class="col">
      <label>Название
        <input id="cat-name" type="text" value="${esc(c.name || "")}" required>
      </label>
      <div class="field-label">Тип</div>
      ${segHTML("cat-type", [
        { v: "expense", label: "Расход" },
        { v: "income", label: "Доход" },
      ], c.type || "expense")}
      <div class="field-label">Иконка</div>
      <div class="icon-picker">
        ${ICONS.map((ic) => `<button type="button" class="icon-opt${ic === chosenIcon ? " active" : ""}" data-icon="${ic}">${ic}</button>`).join("")}
      </div>
      <label>Месячный лимит, ₽ (пусто — без лимита)
        <input id="cat-limit" type="number" step="0.01" min="0" value="${c.monthly_limit ? c.monthly_limit / 100 : ""}">
      </label>
      <label>Ключевые слова (через запятую)
        <input id="cat-keywords" type="text" value="${esc(c.keywords || "")}" placeholder="кофе, еда, продукты">
      </label>
      <button type="submit" class="primary">${isEdit ? "Сохранить" : "Создать"}</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  segInit("cat-type"); // Без инициализации сегменты Расход/Доход не переключаются.
  $$("#cat-form .icon-opt").forEach((b) => b.addEventListener("click", () => {
    chosenIcon = b.dataset.icon;
    $$("#cat-form .icon-opt").forEach((x) => x.classList.toggle("active", x === b));
  }));
  $("#cat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const limitRaw = $("#cat-limit").value;
    const payload = {
      name: $("#cat-name").value,
      type: segValue("cat-type"),
      icon: chosenIcon,
      keywords: $("#cat-keywords").value,
      monthly_limit: limitRaw === "" ? null : parseFloat(limitRaw),
    };
    if (isEdit) {
      await api(`/api/categories/${cat.id}`, { method: "PATCH", body: JSON.stringify(payload) });
    } else {
      await api("/api/categories", { method: "POST", body: JSON.stringify(payload) });
    }
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast(isEdit ? "Категория обновлена" : "Категория создана");
    await renderFinance();
  });
}

async function openTemplatesManageSheet() {
  const templates = await api("/api/templates");
  $("#sheet-title").textContent = "Быстрые шаблоны";
  $("#sheet-content").innerHTML = `
    <div class="col">
      ${templates.length ? templates.map((t) => `
        <div class="list-item">
          <div class="grow"><div class="title">${esc(t.icon)} ${esc(t.title)}</div>
          <div class="sub">${fmt(t.amount)}</div></div>
          <button class="icon danger" data-tpldel="${t.id}" aria-label="Удалить">🗑</button>
        </div>`).join("") : '<div class="muted">Шаблонов нет. Создайте шаблон частой траты для добавления одним тапом.</div>'}
      <button id="tpl-add" class="primary">➕ Добавить шаблон</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#tpl-add").addEventListener("click", openTemplateSheet);
  $$("#sheet-content [data-tpldel]").forEach((b) => b.addEventListener("click", () => {
    confirmDialog("Удалить шаблон?", async () => {
      await api(`/api/templates/${b.dataset.tpldel}`, { method: "DELETE" });
      haptic("medium"); toast("Удалено"); openTemplatesManageSheet();
    });
  }));
}

async function openTemplateSheet() {
  const cats = state.categories.length ? state.categories : await api("/api/categories");
  state.categories = cats;
  const ICONS = ["☕", "🍔", "🚌", "🛒", "💊", "📱", "🎬", "⛽", "🍕", "💳"];
  let chosenIcon = "☕";
  $("#sheet-title").textContent = "Новый шаблон";
  $("#sheet-content").innerHTML = `
    <form id="tpl-form" class="col">
      <label>Название
        <input id="tpl-title" type="text" placeholder="Напр. Кофе" required>
      </label>
      <label>Сумма, ₽
        <input id="tpl-amount" type="number" step="0.01" min="0.01" required>
      </label>
      <div class="field-label">Категория</div>
      ${ddHTML("tpl-cat", cats.map((c) => ({ v: String(c.id), label: `${esc(c.icon)} ${esc(c.name)}` })), cats[0] ? String(cats[0].id) : "")}
      <div class="field-label">Иконка</div>
      <div class="icon-picker">
        ${ICONS.map((ic) => `<button type="button" class="icon-opt${ic === chosenIcon ? " active" : ""}" data-icon="${ic}">${ic}</button>`).join("")}
      </div>
      <button type="submit" class="primary">Создать</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  ddInit("tpl-cat"); // Без инициализации категория шаблона не выбирается кликом.
  $$("#tpl-form .icon-opt").forEach((b) => b.addEventListener("click", () => {
    chosenIcon = b.dataset.icon;
    $$("#tpl-form .icon-opt").forEach((x) => x.classList.toggle("active", x === b));
  }));
  $("#tpl-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const catId = parseInt(ddValue("tpl-cat"), 10);
    await api("/api/templates", {
      method: "POST",
      body: JSON.stringify({
        title: $("#tpl-title").value,
        amount: parseFloat($("#tpl-amount").value),
        category_id: Number.isNaN(catId) ? null : catId,
        icon: chosenIcon,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Шаблон создан");
    await renderFinance();
  });
}

/* --------------------------- Привычки --------------------------- */

function habitSubtitle(h) {
  const parts = [];
  if (h.habit_type === "counter") parts.push(`цель ${h.target_value}${h.unit ? " " + h.unit : ""}`);
  else if (h.habit_type === "avoid") parts.push("негативная");
  else parts.push("да / нет");
  if (h.schedule_type === "weekly_target") parts.push(`${h.schedule_value}×/нед`);
  if (h.part_of_day === "morning") parts.push("🌅 утро");
  else if (h.part_of_day === "evening") parts.push("🌙 вечер");
  if (h.streak) parts.push(h.habit_type === "avoid" ? `🛡 ${h.streak}` : `🔥${h.streak}`);
  return parts.join(" · ");
}

async function renderHabits() {
  const curMonthStr = new Date().toISOString().slice(0, 7);
  const shownMonthStr = state.calMonth || curMonthStr;
  // Показываемый месяц — для сетки; текущий — для состояния сегодняшнего действия.
  const [habits, calendar, curCal] = await Promise.all([
    api("/api/habits"),
    api(`/api/habits/calendar?month=${shownMonthStr}`),
    shownMonthStr === curMonthStr ? Promise.resolve(null) : api(`/api/habits/calendar?month=${curMonthStr}`),
  ]);
  state.habits = habits;
  const curCalendar = curCal || calendar;
  const calById = {};
  (calendar.habits || []).forEach((h) => { calById[h.id] = h; });
  const curById = {};
  (curCalendar.habits || []).forEach((h) => { curById[h.id] = h; });

  const now = new Date();
  const todayKey = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;

  $("#habits-month").textContent = `${MONTHS_FULL_RU[calendar.month - 1]} ${calendar.year}`;
  const legend = `<div class="legend cal-legend">
    <span class="item"><span class="dot" style="background:var(--success)"></span>выполнено</span>
    <span class="item"><span class="dot" style="background:rgba(63,185,80,.45)"></span>частично</span>
    <span class="item"><span class="dot" style="background:var(--accent)"></span>заморожено</span>
    <span class="item"><span class="dot" style="background:var(--muted)"></span>пропущено</span>
    <span class="item"><span class="dot" style="background:var(--danger)"></span>срыв</span>
  </div>`;
  $("#habits-list").innerHTML = habits.length
    ? habits.map((h) => habitCardHTML(h, calById[h.id], calendar, curById[h.id], todayKey, shownMonthStr === curMonthStr)).join("") + legend
    : '<div class="muted">Привычек пока нет. Добавьте первую — бот напомнит и поможет не сбиться.</div>';

  $$("#habits-list [data-menu]").forEach((b) => b.addEventListener("click", () => {
    const h = state.habits.find((x) => x.id === Number(b.dataset.menu));
    if (h) openHabitActionsSheet(h);
  }));
  $$("#habits-list [data-step]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/habits/${b.dataset.step}/step`, { method: "POST", body: JSON.stringify({}) });
    haptic("light"); toast("Шаг добавлен"); renderHabits();
  }));
  $$("#habits-list [data-log]").forEach((b) => b.addEventListener("click", async () => {
    const id = b.dataset.log;
    if (b.dataset.done === "1") {
      await api(`/api/habits/${id}/log`, { method: "DELETE" });
      haptic("light"); toast("Отметка снята"); renderHabits();
    } else {
      await api(`/api/habits/${id}/log`, { method: "POST", body: JSON.stringify({ status: "done" }) });
      haptic("medium"); toast("Отмечено"); renderHabits();
    }
  }));
}

/* --------------------------- Настройки --------------------------- */

async function renderSettings() {
  const me = await api("/api/me");
  state.me = me;
  $("#set-finance").checked = me.finance_enabled !== false;
  $("#budget-row").classList.toggle("hidden", !$("#set-finance").checked);
  $("#set-budget").value = (me.monthly_budget / 100).toFixed(2);
  $("#set-tz").value = me.timezone;
  $("#set-morning").value = me.morning_time;
  $("#set-evening").value = me.evening_time;
  applyFinanceVisibility();

  const ver = await api("/api/system/version");
  $("#about").textContent = `Версия ${ver.version} · ${ver.commit || "—"}`;
  $("#version").textContent = "v" + ver.version;

  const adminCard = $("#admin-card");
  if (adminCard) {
    adminCard.classList.toggle("hidden", !me.is_admin);
    if (me.is_admin) {
      try {
        const data = await api("/api/admin/users");
        const userCount = (data.users || []).length;
        const reqCount = (data.requests || []).length;
        $("#admin-users").textContent =
          `Разрешено: ${userCount}` + (reqCount ? ` · заявок: ${reqCount}` : "");
      } catch (_) {}
    }
  }
}

/* --------------------------- Обработчики --------------------------- */

/* --------------------------- Генератор напоминаний --------------------------- */

function hhmmToMin(t) {
  const [hh, mm] = String(t || "").split(":").map((x) => parseInt(x, 10) || 0);
  return hh * 60 + mm;
}

function minToHhmm(m) {
  const norm = ((Math.round(m) % 1440) + 1440) % 1440;
  return String(Math.floor(norm / 60)).padStart(2, "0") + ":" + String(norm % 60).padStart(2, "0");
}

// N равномерных напоминаний в окне [from, to] (первое — в начале окна), округление до получаса.
function generateRemindersEven(count, from, to) {
  const start = hhmmToMin(from);
  const end = hhmmToMin(to);
  const n = Math.max(1, Math.min(24, count | 0));
  if (end <= start) return [];
  const step = (end - start) / n;
  const out = [];
  for (let i = 0; i < n; i++) out.push(minToHhmm(Math.round((start + step * i) / 30) * 30));
  return Array.from(new Set(out)).sort();
}

// Напоминания с фиксированным интервалом (минуты) в окне [from, to].
function generateRemindersEvery(minutes, from, to) {
  const start = hhmmToMin(from);
  const end = hhmmToMin(to);
  const stepMin = Math.max(30, minutes | 0);
  if (end <= start) return [];
  const out = [];
  for (let m = start; m <= end; m += stepMin) out.push(minToHhmm(m));
  return Array.from(new Set(out)).sort();
}

// Шторка «Быстрые действия»: выбор типа записи перед созданием.
function openQuickActionsSheet() {
  $("#sheet-title").textContent = "Быстрые действия";
  $("#sheet-content").innerHTML = `
    <div class="col quick-actions">
      <button class="qa-item" data-kind="habit">
        <span class="qa-ic">⚽</span>
        <span class="grow"><b>Привычка</b><small>Повторяющееся действие с детальным отслеживанием и аналитикой.</small></span>
        <span class="qa-chev">›</span>
      </button>
      <button class="qa-item" data-kind="recurring_task">
        <span class="qa-ic">🔁</span>
        <span class="grow"><b>Периодическая задача</b><small>Повторяющееся действие без отслеживания и статистики.</small></span>
        <span class="qa-chev">›</span>
      </button>
      <button class="qa-item" data-kind="task">
        <span class="qa-ic">➕</span>
        <span class="grow"><b>Задача</b><small>Разовое событие без постоянного отслеживания.</small></span>
        <span class="qa-chev">›</span>
      </button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $$("#sheet-content [data-kind]").forEach((b) => b.addEventListener("click", () => {
    haptic("light");
    openHabitSheet(null, b.dataset.kind);
  }));
}

// Действия над записью в дневном списке (с учётом выбранной даты).
function openDayItemSheet(item, dateKey) {
  $("#sheet-title").textContent = `${item.icon || ""} ${item.title}`.trim();
  const isCounter = item.habit_type === "counter";
  const isAvoid = item.habit_type === "avoid";
  $("#sheet-content").innerHTML = `
    <div class="col">
      <button class="ghost" data-act="done">✅ Отметить выполнение</button>
      ${isCounter ? '<button class="ghost" data-act="step">➕ Добавить шаг</button>' : ""}
      ${isAvoid ? '<button class="ghost danger" data-act="relapse">🔴 Отметить срыв</button>' : ""}
      <button class="ghost" data-act="clear">↩️ Снять отметку</button>
      <button class="ghost" data-act="edit">✏️ Изменить</button>
      <button class="ghost danger" data-act="delete">🗑 Удалить</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $$("#sheet-content [data-act]").forEach((btn) => btn.addEventListener("click", async () => {
    const act = btn.dataset.act;
    if (act === "edit") { $("#sheet").classList.add("hidden"); openHabitSheet(item); return; }
    if (act === "delete") {
      confirmDialog(`Удалить «${item.title}»?`, async () => {
        await api(`/api/habits/${item.id}`, { method: "DELETE" });
        $("#sheet").classList.add("hidden");
        haptic("medium"); toast("Удалено"); renderToday();
      });
      return;
    }
    if (act === "clear") {
      await api(`/api/habits/${item.id}/log?log_date=${dateKey}`, { method: "DELETE" });
    } else if (act === "step") {
      await api(`/api/habits/${item.id}/step`, { method: "POST", body: JSON.stringify({ log_date: dateKey }) });
    } else {
      const status = act === "relapse" ? "relapse" : "done";
      await api(`/api/habits/${item.id}/log`, { method: "POST", body: JSON.stringify({ status, log_date: dateKey }) });
    }
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Готово"); renderToday();
  }));
}

// Кольцо запасных дней (статичное, без действия).
function spareRingHTML(value, max) {
  const r = 22, c = 2 * Math.PI * r;
  const pct = max ? Math.min(1, value / max) : 0;
  const off = c * (1 - pct);
  return `<div class="spare-ring">
    <svg class="ring-svg" viewBox="0 0 54 54" aria-hidden="true">
      <circle class="ring-bg" cx="27" cy="27" r="${r}"></circle>
      <circle class="ring-fg" cx="27" cy="27" r="${r}" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}"></circle>
    </svg>
    <span class="spare-num">${value}/${max}</span>
  </div>`;
}

// Шторка «Запасные дни»: ринг N/M, прогресс до следующего, тумблер авто-серии.
async function openSpareSheet(h) {
  const s = await api(`/api/habits/${h.id}/spares`).catch(() => null);
  if (!s) { toast("Не удалось загрузить запасные дни", true); return; }
  $("#sheet-title").textContent = "Запасные дни";
  const nextLine = s.at_max ? "Максимум запасных достигнут" : `До следующего — ${s.to_next} активных дней`;
  $("#sheet-content").innerHTML = `
    <div class="col">
      <div class="spare-head">
        ${spareRingHTML(s.available, s.max)}
        <div class="muted">${nextLine}</div>
      </div>
      <label class="check-row">
        <input id="spare-auto" type="checkbox" ${s.auto_freeze ? "checked" : ""}>
        <span>Автоматически сохранять серии</span>
      </label>
      <div class="muted">За ${s.every} активных дней — один запасной (макс. ${s.max}). При пропуске запасной автоматически сохраняет серию.</div>
      <button class="ghost" id="spare-close">Закрыть</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#spare-auto").addEventListener("change", async (e) => {
    await api(`/api/habits/${h.id}`, { method: "PATCH", body: JSON.stringify({ auto_freeze: e.target.checked ? 1 : 0 }) });
    haptic("medium");
    toast(e.target.checked ? "Авто-сохранение серий включено" : "Авто-сохранение серий выключено");
  });
  $("#spare-close").addEventListener("click", () => $("#sheet").classList.add("hidden"));
}

function openHabitActionsSheet(h) {
  $("#sheet-title").textContent = `${h.icon} ${h.title}`;
  const isAvoid = h.habit_type === "avoid";
  $("#sheet-content").innerHTML = `
    <div class="col">
      <button class="ghost" data-act="done">✅ Отметить выполнение</button>
      ${h.habit_type === "counter" ? '<button class="ghost" data-act="step">➕ Добавить шаг</button>' : ""}
      <button class="ghost" data-act="freeze">❄️ Заморозить сегодня (не рвёт серию)</button>
      <button class="ghost" data-act="skip">⏭ Пропустить сегодня</button>
      ${isAvoid ? '<button class="ghost danger" data-act="relapse">🔴 Отметить срыв</button>' : ""}
      <button class="ghost" data-act="clear">↩️ Снять отметку за сегодня</button>
      <button class="ghost" data-act="spares">🛟 Запасные дни</button>
      <button class="ghost" data-act="edit">✏️ Изменить</button>
      <button class="ghost danger" data-act="delete">🗑 Удалить</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $$("#sheet-content [data-act]").forEach((b) => b.addEventListener("click", async () => {
    const act = b.dataset.act;
    if (act === "edit") { $("#sheet").classList.add("hidden"); openHabitSheet(h); return; }
    if (act === "spares") { $("#sheet").classList.add("hidden"); openSpareSheet(h); return; }
    if (act === "delete") {
      confirmDialog(`Удалить привычку «${h.title}»?`, async () => {
        await api(`/api/habits/${h.id}`, { method: "DELETE" });
        $("#sheet").classList.add("hidden");
        haptic("medium"); toast("Привычка удалена"); renderHabits();
      });
      return;
    }
    if (act === "clear") {
      await api(`/api/habits/${h.id}/log`, { method: "DELETE" });
    } else if (act === "step") {
      await api(`/api/habits/${h.id}/step`, { method: "POST", body: JSON.stringify({}) });
    } else {
      const status = { done: "done", freeze: "frozen", skip: "skipped", relapse: "relapse" }[act];
      await api(`/api/habits/${h.id}/log`, { method: "POST", body: JSON.stringify({ status }) });
    }
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Готово");
    renderHabits();
  }));
}

/* --------------------------- UI-контролы (замена нативных <select>) --------------------------- */

// Сегмент-контрол: ряд кнопок для 2–3 вариантов.
function segHTML(id, options, current) {
  return `<div class="seg" id="${id}">${options.map((o) =>
    `<button type="button" class="seg-opt${String(o.v) === String(current) ? " active" : ""}" data-val="${o.v}">${o.label}</button>`
  ).join("")}</div>`;
}
function segValue(id) {
  const el = document.querySelector(`#${id} .seg-opt.active`);
  return el ? el.dataset.val : "";
}
function segSet(id, val) {
  const root = document.getElementById(id);
  if (!root) return;
  root.querySelectorAll(".seg-opt").forEach((x) => x.classList.toggle("active", x.dataset.val === String(val)));
}
function segInit(id, onChange) {
  const root = document.getElementById(id);
  if (!root) return;
  root.querySelectorAll(".seg-opt").forEach((b) => b.addEventListener("click", () => {
    root.querySelectorAll(".seg-opt").forEach((x) => x.classList.toggle("active", x === b));
    if (onChange) onChange(b.dataset.val);
  }));
}

// Кастомный дропдаун: стилизованный список для длинных наборов (шаблоны, таймзоны).
function ddHTML(id, options, current) {
  const cur = options.find((o) => String(o.v) === String(current)) || options[0] || { label: "" };
  return `<div class="dd" id="${id}" data-value="${current}">
    <button type="button" class="dd-toggle"><span class="dd-label">${cur.label}</span><span class="dd-caret">▾</span></button>
    <div class="dd-menu hidden">
      ${options.map((o) => `<button type="button" class="dd-opt${String(o.v) === String(current) ? " active" : ""}" data-val="${o.v}">${o.label}</button>`).join("")}
    </div>
  </div>`;
}
function ddValue(id) {
  const el = document.getElementById(id);
  return el ? el.dataset.value : "";
}
function ddSet(id, val) {
  const root = document.getElementById(id);
  if (!root) return;
  root.dataset.value = val;
  const opt = root.querySelector(`.dd-opt[data-val="${val}"]`);
  if (opt) {
    root.querySelector(".dd-label").textContent = opt.textContent;
    root.querySelectorAll(".dd-opt").forEach((x) => x.classList.toggle("active", x === opt));
  }
}
function ddInit(id, onChange) {
  const root = document.getElementById(id);
  if (!root) return;
  const toggle = root.querySelector(".dd-toggle");
  const menu = root.querySelector(".dd-menu");
  const label = root.querySelector(".dd-label");
  toggle.addEventListener("click", (e) => {
    e.stopPropagation();
    document.querySelectorAll("#sheet-content .dd-menu").forEach((m) => { if (m !== menu) m.classList.add("hidden"); });
    menu.classList.toggle("hidden");
  });
  menu.querySelectorAll(".dd-opt").forEach((b) => b.addEventListener("click", (e) => {
    e.stopPropagation();
    root.dataset.value = b.dataset.val;
    label.textContent = b.textContent;
    menu.querySelectorAll(".dd-opt").forEach((x) => x.classList.toggle("active", x === b));
    menu.classList.add("hidden");
    if (onChange) onChange(b.dataset.val);
  }));
}

async function openHabitSheet(habit = null, kindArg = "habit") {
  const h = habit || {};
  const isEdit = !!habit;
  const kind = isEdit ? (h.kind || "habit") : (kindArg || "habit");
  const isHabit = kind === "habit";
  const isRecurring = kind === "recurring_task";
  const isTask = kind === "task";
  const templates = (isEdit || !isHabit) ? [] : await api("/api/habits/templates").catch(() => []);
  const ICONS = ["✅", "💧", "🏃", "📚", "🧘", "😴", "🥗", "🚭", "💪", "🎯", "🎸", "🧹",
                 "🤸", "🚶", "🏋️", "🚫", "🇬🇧", "📝", "📌", "🔁", "🧺", "🛒"];
  const WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
  let chosenIcon = h.icon || (isTask ? "📌" : isRecurring ? "🔁" : "✅");
  let selectedWd = (Array.isArray(h.schedule_value) ? h.schedule_value : [0, 1, 2, 3, 4, 5, 6]).slice();
  let remindTimes = Array.isArray(h.remind_times) ? h.remind_times.slice() : [];
  const singleOn = remindTimes.length > 0;
  const singleTime = remindTimes[0] || "09:00";
  const monthlyDay = (h.schedule_type === "monthly" && h.schedule_value) ? Number(h.schedule_value) : 1;
  const titles = { habit: "Новая привычка", recurring_task: "Новая периодическая задача", task: "Новая задача" };
  const submitLabels = { habit: "Создать привычку", recurring_task: "Создать периодическую задачу", task: "Создать задачу" };

  // Поля собираем по типу записи: каждый тип показывает только релевантные настройки.
  const titleField = `
      <label>Название
        <input id="hb-title" type="text" value="${esc(h.title || "")}" placeholder="${isTask ? "Например, Позвонить в банк" : isRecurring ? "Например, Оплатить аренду" : "Например, Выпить воды"}" required>
      </label>`;
  const iconField = `
      <div class="field-label">Иконка</div>
      <div class="icon-picker">
        ${ICONS.map((ic) => `<button type="button" class="icon-opt${ic === chosenIcon ? " active" : ""}" data-icon="${ic}">${ic}</button>`).join("")}
      </div>`;
  const partOfDayField = `
      <div class="field-label">Когда отмечать</div>
      ${segHTML("hb-part", [
        { v: "anytime", label: "Любое" },
        { v: "morning", label: "Утро" },
        { v: "evening", label: "Вечер" },
      ], h.part_of_day || "anytime")}`;
  const weekdaysField = `
      <div class="field-label">Дни недели</div>
      <div class="weekday-picker">
        ${WD.map((d, i) => `<button type="button" class="wd-opt${selectedWd.includes(i) ? " active" : ""}" data-wd="${i}">${d}</button>`).join("")}
      </div>`;
  const singleRemindField = `
      <div class="field-label">Напоминание</div>
      <label class="switch-row"><span>Напоминать</span><input id="hb-single-on" type="checkbox"${singleOn ? " checked" : ""}></label>
      <label id="hb-single-time-wrap"${singleOn ? "" : ' class="hidden"'}>Время
        <input id="hb-single-time" type="time" value="${singleTime}">
      </label>`;

  let body = titleField + iconField;
  if (isHabit) {
    body += `
      <div class="field-label">Тип</div>
      ${segHTML("hb-type", [
        { v: "boolean", label: "Да / Нет" },
        { v: "counter", label: "Счётчик" },
        { v: "avoid", label: "Избегать" },
      ], h.habit_type || "boolean")}
      <div id="hb-counter" class="col">
        <label>Цель за день
          <input id="hb-target" type="number" min="1" value="${h.target_value || 1}">
        </label>
        <label>Единица измерения
          <input id="hb-unit" type="text" value="${esc(h.unit || "")}" placeholder="напр. раз, мл, стр">
        </label>
        <label>Шаг за одно нажатие
          <input id="hb-step" type="number" min="1" value="${h.step_value || 1}">
        </label>
      </div>
      ${partOfDayField}
      <div class="field-label">Расписание</div>
      ${segHTML("hb-schedule", [
        { v: "daily", label: "По дням недели" },
        { v: "weekly_target", label: "N раз в неделю" },
      ], h.schedule_type || "daily")}
      <div id="hb-daily" class="col">${weekdaysField}</div>
      <label id="hb-weekly" class="hidden">Сколько раз в неделю
        <input id="hb-weekly-val" type="number" min="1" max="7" value="${typeof h.schedule_value === "number" ? h.schedule_value : 3}">
      </label>
      <div class="field-label">Напоминания</div>
      <div class="chips">
        <button type="button" class="chip" data-preset="clear">🚫 Без напоминаний</button>
        <button type="button" class="chip" data-preset="interval:120">Каждые 2 ч</button>
        <button type="button" class="chip" data-preset="interval:180">Каждые 3 ч</button>
        <button type="button" class="chip" data-preset="count:3">3×/день</button>
        <button type="button" class="chip" data-preset="count:8">8×/день</button>
        <button type="button" id="hb-remind-goal" class="chip hidden">🎯 По цели</button>
      </div>
      <div class="row">
        <label>Раз в день
          <input id="hb-remind-count" type="number" min="1" max="24" value="3">
        </label>
        <label>Окно с
          <input id="hb-remind-from" type="time" value="09:00">
        </label>
        <label>по
          <input id="hb-remind-to" type="time" value="21:00">
        </label>
      </div>
      <button type="button" id="hb-remind-gen" class="ghost">🪄 Распределить по окну</button>
      <div id="hb-remind-chips" class="chips"></div>
      <div class="row">
        <input id="hb-remind-input" type="time" value="08:00">
        <button type="button" id="hb-remind-add" class="ghost">➕ Добавить</button>
      </div>`;
  } else if (isRecurring) {
    body += `${partOfDayField}
      <div class="field-label">Расписание</div>
      ${segHTML("hb-schedule", [
        { v: "daily", label: "По дням недели" },
        { v: "monthly", label: "Раз в месяц" },
      ], h.schedule_type === "monthly" ? "monthly" : "daily")}
      <div id="hb-daily" class="col">${weekdaysField}</div>
      <label id="hb-monthly" class="hidden">День месяца
        <input id="hb-monthly-day" type="number" min="1" max="31" value="${monthlyDay}">
      </label>
      ${singleRemindField}`;
  } else {
    body += `
      <label>Дата
        <input id="hb-date" type="date" value="${(h.schedule_type === "once" && h.schedule_value) ? String(h.schedule_value) : todayISO()}">
      </label>
      ${singleRemindField}`;
  }

  $("#sheet-title").textContent = isEdit ? "Изменить" : (titles[kind] || "Новая запись");
  $("#sheet-content").innerHTML = `
    <form id="habit-form" class="col">
      ${!isEdit ? '<button type="button" class="sheet-back" id="hb-back">‹ Назад</button>' : ""}
      ${(!isEdit && isHabit && templates.length) ? `
      <div class="field-label">Из шаблона</div>
      ${ddHTML("hb-template", [{ v: "", label: "— начать с нуля —" }, ...templates.map((t, i) => ({ v: String(i), label: `${esc(t.icon)} ${esc(t.title)}` }))], "")}` : ""}
      ${body}
      <button type="submit" class="primary">${isEdit ? "Сохранить" : (submitLabels[kind] || "Создать")}</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  $("#hb-back")?.addEventListener("click", openQuickActionsSheet);

  // Иконки.
  const setIcon = (ic) => {
    chosenIcon = ic;
    $$("#habit-form .icon-opt").forEach((x) => x.classList.toggle("active", x.dataset.icon === ic));
  };
  $$("#habit-form .icon-opt").forEach((b) => b.addEventListener("click", () => setIcon(b.dataset.icon)));

  // Дни недели (привычка и периодическая задача).
  const setWeekdays = (days) => {
    selectedWd = (Array.isArray(days) ? days : [0, 1, 2, 3, 4, 5, 6]).slice();
    $$("#habit-form .wd-opt").forEach((b) => b.classList.toggle("active", selectedWd.includes(Number(b.dataset.wd))));
  };
  $$("#habit-form .wd-opt").forEach((b) => b.addEventListener("click", () => {
    const wd = Number(b.dataset.wd);
    if (selectedWd.includes(wd)) selectedWd = selectedWd.filter((x) => x !== wd);
    else selectedWd = [...selectedWd, wd].sort((a, c) => a - c);
    b.classList.toggle("active");
  }));

  if (isHabit) {
    const syncType = () => {
      const t = segValue("hb-type");
      $("#hb-counter").classList.toggle("hidden", t !== "counter");
      $("#hb-remind-goal").classList.toggle("hidden", t !== "counter");
    };
    const syncSched = () => {
      const s = segValue("hb-schedule");
      $("#hb-daily").classList.toggle("hidden", s !== "daily");
      $("#hb-weekly").classList.toggle("hidden", s !== "weekly_target");
    };
    segInit("hb-type", syncType);
    segInit("hb-schedule", syncSched);
    syncType(); syncSched();

    // Предзаполнение формы из шаблона.
    const applyTemplate = (t) => {
      if (!t) return;
      $("#hb-title").value = t.title || "";
      setIcon(t.icon || chosenIcon);
      segSet("hb-type", t.habit_type || "boolean");
      $("#hb-target").value = t.target_value || 1;
      $("#hb-unit").value = t.unit || "";
      $("#hb-step").value = t.step_value || 1;
      segSet("hb-schedule", t.schedule_type || "daily");
      if (segValue("hb-schedule") === "weekly_target") $("#hb-weekly-val").value = t.schedule_value || 3;
      else setWeekdays(t.schedule_value);
      syncType(); syncSched();
    };
    ddInit("hb-template", (val) => {
      applyTemplate(val === "" ? null : templates[Number(val)]);
    });

    // Напоминания: генератор «N раз в день + окно», пресеты и ручное добавление.
    const renderRemind = () => {
      const box = $("#hb-remind-chips");
      box.innerHTML = remindTimes.length
        ? remindTimes.map((t) => `<button type="button" class="chip" data-remdel="${t}">🕒 ${t} ✕</button>`).join("")
        : '<span class="muted">Напоминаний нет</span>';
      $$("#hb-remind-chips [data-remdel]").forEach((b) => b.addEventListener("click", () => {
        remindTimes = remindTimes.filter((x) => x !== b.dataset.remdel);
        renderRemind();
      }));
    };
    const addRemind = () => {
      const val = ($("#hb-remind-input").value || "").trim();
      if (!/^\d{1,2}:\d{2}$/.test(val)) return;
      const norm = val.padStart(5, "0");
      if (!remindTimes.includes(norm)) { remindTimes.push(norm); remindTimes.sort(); renderRemind(); }
    };
    const genFromWindow = (count) => {
      remindTimes = generateRemindersEven(count, $("#hb-remind-from").value, $("#hb-remind-to").value);
      renderRemind();
    };
    renderRemind();
    $("#hb-remind-add").addEventListener("click", addRemind);
    $("#hb-remind-input").addEventListener("change", addRemind);
    $("#hb-remind-gen").addEventListener("click", () => genFromWindow(parseInt($("#hb-remind-count").value, 10) || 1));
    $("#hb-remind-goal").addEventListener("click", () => genFromWindow(parseInt($("#hb-target").value, 10) || 1));
    $$("#habit-form [data-preset]").forEach((b) => b.addEventListener("click", () => {
      const [presetKind, val] = b.dataset.preset.split(":");
      if (presetKind === "clear") { remindTimes = []; renderRemind(); return; }
      const from = $("#hb-remind-from").value, to = $("#hb-remind-to").value;
      remindTimes = presetKind === "count"
        ? generateRemindersEven(Number(val), from, to)
        : generateRemindersEvery(Number(val), from, to);
      renderRemind();
    }));
  } else {
    // Периодическая и разовая задача: одно напоминание в конкретное время.
    if (isRecurring) {
      const syncSched = () => {
        const s = segValue("hb-schedule");
        $("#hb-daily").classList.toggle("hidden", s !== "daily");
        $("#hb-monthly").classList.toggle("hidden", s !== "monthly");
      };
      segInit("hb-schedule", syncSched);
      syncSched();
    }
    const onBox = $("#hb-single-on");
    const timeWrap = $("#hb-single-time-wrap");
    timeWrap.classList.toggle("hidden", !onBox.checked);
    onBox.addEventListener("change", () => {
      timeWrap.classList.toggle("hidden", !onBox.checked);
      if (onBox.checked) timeWrap.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  }

  // «Когда отмечать» (anytime/morning/evening) — сегмент есть у привычек и периодических задач.
  // Без segInit кнопки не получают обработчик клика и визуально «мертвы».
  segInit("hb-part");

  $("#habit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = { title: $("#hb-title").value, icon: chosenIcon, kind };
    if (isHabit) {
      const habitType = segValue("hb-type");
      payload.habit_type = habitType;
      if (habitType === "counter") {
        payload.target_value = parseInt($("#hb-target").value, 10) || 1;
        payload.unit = $("#hb-unit").value;
        payload.step_value = parseInt($("#hb-step").value, 10) || 1;
      }
      payload.part_of_day = segValue("hb-part");
      const schedType = segValue("hb-schedule");
      payload.schedule_type = schedType;
      payload.schedule_value = schedType === "daily"
        ? (selectedWd.length ? selectedWd : [0, 1, 2, 3, 4, 5, 6])
        : (parseInt($("#hb-weekly-val").value, 10) || 1);
      const pendingRemind = ($("#hb-remind-input")?.value || "").trim();
      if (/^\d{1,2}:\d{2}$/.test(pendingRemind)) {
        const norm = pendingRemind.padStart(5, "0");
        if (!remindTimes.includes(norm)) remindTimes.push(norm);
      }
      payload.remind_times = remindTimes.slice().sort();
    } else {
      payload.habit_type = "boolean";
      const singleOnNow = $("#hb-single-on")?.checked;
      const singleTimeNow = ($("#hb-single-time")?.value || "").trim();
      payload.remind_times = (singleOnNow && /^\d{1,2}:\d{2}$/.test(singleTimeNow))
        ? [singleTimeNow.padStart(5, "0")]
        : [];
      if (isTask) {
        payload.schedule_type = "once";
        payload.schedule_value = ($("#hb-date")?.value) || todayISO();
      } else {
        payload.part_of_day = segValue("hb-part");
        if (segValue("hb-schedule") === "monthly") {
          payload.schedule_type = "monthly";
          payload.schedule_value = Math.min(Math.max(parseInt($("#hb-monthly-day")?.value, 10) || 1, 1), 31);
        } else {
          payload.schedule_type = "daily";
          payload.schedule_value = selectedWd.length ? selectedWd : [0, 1, 2, 3, 4, 5, 6];
        }
      }
    }
    if (isEdit) {
      await api(`/api/habits/${habit.id}`, { method: "PATCH", body: JSON.stringify(payload) });
    } else {
      await api("/api/habits", { method: "POST", body: JSON.stringify(payload) });
    }
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast(isEdit ? "Обновлено" : "Создано");
    if (state.tab === "today") await renderToday(); else await renderHabits();
  });
}

// Экран управления задачами и повторениями (разовые и периодические).
function taskScheduleLabel(item) {
  if (item.kind === "task") return "📅 " + fmtDate(item.schedule_value);
  if (item.schedule_type === "monthly") return `🔁 ${item.schedule_value}-го числа`;
  const WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
  const days = Array.isArray(item.schedule_value) ? item.schedule_value.slice().sort((a, b) => a - b) : [];
  if (days.length === 7) return "🔁 Ежедневно";
  if (!days.length) return "🔁 —";
  return "🔁 " + days.map((d) => WD[d]).join(", ");
}

async function openTasksManageSheet() {
  const items = await api("/api/tasks").catch(() => []);
  const recs = items.filter((x) => x.kind === "recurring_task");
  const tasks = items.filter((x) => x.kind === "task");
  // Разовые задачи делим на активные и «Архив» (выполненные / просроченные).
  const activeTasks = tasks.filter((x) => !x.is_done && !x.is_overdue);
  const archivedTasks = tasks.filter((x) => x.is_done || x.is_overdue);
  const row = (it) => `<button class="qa-item" data-task="${it.id}">
      <span class="qa-ic">${it.icon || "📌"}</span>
      <span class="grow"><b>${esc(it.title)}</b><small>${taskScheduleLabel(it)}</small></span>
      <span class="qa-chev">›</span>
    </button>`;
  const archiveRow = (it) => {
    const badge = it.is_done
      ? '<span class="task-badge done">✅ выполнено</span>'
      : `<span class="task-badge overdue">⏰ просрочено ${it.days_overdue} дн.</span>`;
    return `<button class="qa-item" data-task="${it.id}">
      <span class="qa-ic">${it.icon || "📌"}</span>
      <span class="grow"><b>${esc(it.title)}</b><small>${taskScheduleLabel(it)} · ${badge}</small></span>
      <span class="qa-chev">›</span>
    </button>`;
  };
  $("#sheet-title").textContent = "Задачи и повторения";
  $("#sheet-content").innerHTML = `
    <div class="col">
      ${recs.length ? `<div class="field-label">Периодические задачи</div>${recs.map(row).join("")}` : ""}
      ${activeTasks.length ? `<div class="field-label">Разовые задачи</div>${activeTasks.map(row).join("")}` : ""}
      ${(!recs.length && !activeTasks.length && !archivedTasks.length) ? '<div class="muted">Задач пока нет. Добавьте их кнопкой ниже.</div>' : ""}
      <button class="primary" id="tasks-add-btn">➕ Добавить задачу</button>
      ${archivedTasks.length ? `
      <details class="archive">
        <summary>📦 Архив (${archivedTasks.length})</summary>
        ${archivedTasks.map(archiveRow).join("")}
      </details>` : ""}
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#tasks-add-btn").addEventListener("click", openQuickActionsSheet);
  $$("#sheet-content [data-task]").forEach((b) => b.addEventListener("click", () => {
    const it = items.find((x) => String(x.id) === b.dataset.task);
    if (it) openTaskActionsSheet(it);
  }));
}

function openTaskActionsSheet(item) {
  $("#sheet-title").textContent = `${item.icon || ""} ${item.title}`.trim();
  $("#sheet-content").innerHTML = `
    <div class="col">
      <div class="muted">${taskScheduleLabel(item)}</div>
      <button class="ghost" data-act="edit">✏️ Изменить</button>
      <button class="ghost danger" data-act="delete">🗑 Удалить</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $$("#sheet-content [data-act]").forEach((btn) => btn.addEventListener("click", async () => {
    if (btn.dataset.act === "edit") {
      $("#sheet").classList.add("hidden");
      openHabitSheet(item);
      return;
    }
    confirmDialog(`Удалить «${item.title}»?`, async () => {
      await api(`/api/habits/${item.id}`, { method: "DELETE" });
      haptic("medium"); toast("Удалено");
      openTasksManageSheet();
    });
  }));
}

async function openRecurringManageSheet() {
  const items = await api("/api/recurring");
  $("#sheet-title").textContent = "Регулярные платежи";
  $("#sheet-content").innerHTML = `
    <div class="col">
      ${items.length ? items.map((r) => `
        <div class="list-item">
          <div class="grow"><div class="title">${esc(r.title)}</div>
          <div class="sub">${r.day_of_month} числа · ${r.type === "income" ? "доход" : "расход"}${r.is_active ? "" : " · выключен"}</div></div>
          <span class="${r.type === "income" ? "amount-income" : "amount-expense"}">${fmt(r.amount)}</span>
          <button class="icon danger" data-recdel="${r.id}" aria-label="Удалить">🗑</button>
        </div>`).join("") : '<div class="muted">Платежей пока нет. Добавьте первый — бот напомнит о нём автоматически.</div>'}
      <button id="rec-add" class="primary">➕ Добавить платёж</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#rec-add").addEventListener("click", openRecurringSheet);
  $$("#sheet-content [data-recdel]").forEach((b) => b.addEventListener("click", () => {
    confirmDialog("Удалить платёж?", async () => {
      await api(`/api/recurring/${b.dataset.recdel}`, { method: "DELETE" });
      haptic("medium"); toast("Удалено"); openRecurringManageSheet();
    });
  }));
}

function openRecurringSheet() {
  $("#sheet-title").textContent = "Новый платёж";
  $("#sheet-content").innerHTML = `
    <form id="rec-form" class="col">
      <label>Название
        <input id="rec-title" type="text" placeholder="Напр. Аренда" required>
      </label>
      <label>Сумма, ₽
        <input id="rec-amount" type="number" step="0.01" min="0.01" required>
      </label>
      <label>День месяца (1–31)
        <input id="rec-day" type="number" min="1" max="31" value="1">
      </label>
      <div class="field-label">Тип</div>
      ${segHTML("rec-type", [
        { v: "expense", label: "Расход" },
        { v: "income", label: "Доход" },
      ], "expense")}
      <button type="submit" class="primary">Добавить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  segInit("rec-type"); // Без инициализации регулярный доход создать нельзя.
  $("#rec-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/recurring", {
      method: "POST",
      body: JSON.stringify({
        title: $("#rec-title").value,
        amount: parseFloat($("#rec-amount").value),
        day_of_month: parseInt($("#rec-day").value, 10) || 1,
        type: segValue("rec-type"),
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Платёж добавлен");
    await renderToday();
  });
}

/* --------------------------- Питание / КБЖУ --------------------------- */

const MEAL_LABELS = { breakfast: "Завтрак", lunch: "Обед", dinner: "Ужин", snack: "Перекус", other: "Прочее" };

async function renderNutrition() {
  const [data, water, weekly, weight] = await Promise.all([
    api("/api/nutrition"),
    api("/api/nutrition/water"),
    api("/api/nutrition/weekly?days=7"),
    api("/api/nutrition/weight"),
  ]);
  const t = data.totals, tg = data.targets, p = data.percent;
  const rows = [
    ["🔥", "Калории", t.calories, tg.calories, p.calories, "ккал"],
    ["🥩", "Белки", t.protein, tg.protein, p.protein, "г"],
    ["🧈", "Жиры", t.fat, tg.fat, p.fat, "г"],
    ["🍞", "Углеводы", t.carbs, tg.carbs, p.carbs, "г"],
  ];
  $("#nutrition-summary").innerHTML = rows.map(([icon, label, val, tgt, pct, unit]) => {
    const cls = tgt ? (pct >= 100 ? "danger" : pct >= 80 ? "warn" : "success") : "";
    const target = tgt ? ` / ${Math.round(tgt)}` : "";
    const bar = tgt
      ? `<div class="progress ${cls}"><span style="width:${Math.min(pct, 100)}%"></span></div><div class="muted">${pct}%</div>`
      : "";
    return `<div class="limit-row"><div class="limit-head"><span>${icon} ${label}</span>
      <span class="mono">${Math.round(val)}${target} ${unit}</span></div>${bar}</div>`;
  }).join("");

  const entries = data.entries || [];
  $("#nutrition-list").innerHTML = entries.length ? entries.map((e) => `
    <div class="list-item">
      <div class="grow"><div class="title">${esc(e.name)}</div>
      <div class="sub">${MEAL_LABELS[e.meal] || "Прочее"} · 🔥${Math.round(e.calories)} ккал · Б${Math.round(e.protein)} Ж${Math.round(e.fat)} У${Math.round(e.carbs)}</div></div>
      <button class="icon" data-nutmenu="${e.id}" aria-label="Действия">⋯</button>
    </div>`).join("") : '<div class="muted">Записей за сегодня нет</div>';

  $$("#nutrition-list [data-nutmenu]").forEach((b) => b.addEventListener("click", () => {
    const e = entries.find((x) => x.id === Number(b.dataset.nutmenu));
    if (e) openMealActionsSheet(e);
  }));

  renderWater(water);
  renderWeekly(weekly.days || [], tg.calories);
  renderWeight(weight.items || []);
}

function openMealActionsSheet(e) {
  $("#sheet-title").textContent = e.name;
  $("#sheet-content").innerHTML = `
    <div class="col">
      <div class="muted">${MEAL_LABELS[e.meal] || "Прочее"} · 🔥${Math.round(e.calories)} ккал · Б${Math.round(e.protein)} Ж${Math.round(e.fat)} У${Math.round(e.carbs)}</div>
      <button class="ghost danger" data-act="delete">🗑 Удалить</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#sheet-content [data-act='delete']").addEventListener("click", async () => {
    $("#sheet").classList.add("hidden");
    await api(`/api/nutrition/${e.id}`, { method: "DELETE" });
    haptic("medium");
    toastUndo("Удалено", async () => {
      await api("/api/nutrition", {
        method: "POST",
        body: JSON.stringify({
          name: e.name, meal: e.meal, weight: e.weight || 0,
          calories: e.calories, protein: e.protein, fat: e.fat, carbs: e.carbs,
        }),
      });
      toast("Восстановлено"); renderNutrition();
    });
    renderNutrition();
  });
}

function renderWater(w) {
  const pct = w.percent || 0;
  const cls = pct >= 100 ? "success" : "";
  const hint = (w.total_ml || 0) === 0
    ? '<div class="muted" style="margin-top:6px">Добавьте первый стакан — «+250» или «+500 мл».</div>'
    : "";
  $("#water-summary").innerHTML = `
    <div class="limit-row"><div class="limit-head"><span>💧 Выпито</span>
      <span class="mono">${w.total_ml} / ${w.target_ml} мл</span></div>
      <div class="progress ${cls}"><span style="width:${Math.min(pct, 100)}%"></span></div>
      <div class="muted">${pct}%</div>${hint}</div>`;
}

function renderWeekly(days, targetCal) {
  if (!days.length) { $("#nutrition-weekly").innerHTML = '<div class="muted">Нет данных</div>'; return; }
  const todayKey = new Date().toISOString().slice(0, 10);
  const max = Math.max(1, ...days.map((d) => Number(d.calories) || 0));
  const rows = days.map((d) => {
    const cal = Number(d.calories) || 0;
    const w = cal > 0 ? Math.max(6, Math.round((cal / max) * 100)) : 0;
    const over = targetCal && cal > targetCal;
    const fill = cal > 0 ? `<div class="trend-fill ${over ? "over" : "cal"}" style="width:${w}%"></div>` : "";
    const isToday = d.date === todayKey;
    return `
      <div class="trend-row${isToday ? " today" : ""}">
        <span class="trend-month">${fmtDayMonth(d.date)}</span>
        <div class="trend-track">${fill}</div>
        <span class="trend-nums"><span class="cal-val">${cal > 0 ? Math.round(cal) : "—"}</span></span>
      </div>`;
  }).join("");
  $("#nutrition-weekly").innerHTML = `<div class="trend">${rows}</div>`;
}

function renderWeight(items) {
  if (!items.length) {
    $("#weight-summary").innerHTML = '<div class="muted">Нет записей</div>';
    $("#weight-chart").innerHTML = "";
    return;
  }
  const sorted = [...items].sort((a, b) => a.log_date.localeCompare(b.log_date));
  const latest = sorted[sorted.length - 1];
  const first = sorted[0];
  const delta = Number(latest.weight_kg) - Number(first.weight_kg);
  const arrow = delta > 0 ? "↑" : delta < 0 ? "↓" : "→";
  $("#weight-summary").innerHTML = `
    <div class="stat-grid">
      <div class="stat"><span class="muted">Текущий</span><b>${fmtNum(latest.weight_kg, 1)} кг</b></div>
      <div class="stat"><span class="muted">Изменение</span><b>${arrow} ${fmtNum(Math.abs(delta), 1)} кг</b></div>
    </div>`;
  const pts = sorted.slice(-30);
  const ws = pts.map((p) => Number(p.weight_kg));
  const min = Math.min(...ws), max = Math.max(...ws);
  const span = (max - min) || 1;
  const W = 300, H = 100, pad = 10;
  const step = pts.length > 1 ? (W - 2 * pad) / (pts.length - 1) : 0;
  const xy = pts.map((p, i) => {
    const x = pad + i * step;
    const y = H - pad - ((Number(p.weight_kg) - min) / span) * (H - 2 * pad);
    return [x, y];
  });
  const coords = xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const dots = xy.map(([x, y]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.5" fill="#2f81f7"></circle>`).join("");
  $("#weight-chart").innerHTML = `
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="100" preserveAspectRatio="none">
      <polyline points="${coords}" fill="none" stroke="#2f81f7" stroke-width="2"></polyline>
      ${dots}
    </svg>
    <div class="muted" style="display:flex;justify-content:space-between">
      <span>${fmtDayMonth(first.log_date)}</span><span>${fmtDayMonth(latest.log_date)}</span></div>`;
}

async function openNutritionAddSheet() {
  const products = await api("/api/nutrition/products");
  $("#sheet-title").textContent = "Добавить еду";
  $("#sheet-content").innerHTML = `
    <form id="nut-form" class="col">
      <div class="field-label">Из справочника</div>
      ${ddHTML("nut-product", [{ v: "", label: "— выбрать —" }, ...products.map((p) => ({ v: String(p.id), label: esc(p.name) }))], "")}
      <label>Название
        <input id="nut-name" type="text" placeholder="Напр. Овсянка" required>
      </label>
      <div class="field-label">Приём пищи</div>
      ${segHTML("nut-meal", [
        { v: "breakfast", label: "Завтрак" },
        { v: "lunch", label: "Обед" },
        { v: "dinner", label: "Ужин" },
        { v: "snack", label: "Перекус" },
        { v: "other", label: "Прочее" },
      ], "breakfast")}
      <label>Вес, г
        <input id="nut-weight" type="number" step="1" min="0" value="">
      </label>
      <div class="row">
        <label>Ккал<input id="nut-cal" type="number" step="1" min="0" value="0"></label>
        <label>Белки<input id="nut-p" type="number" step="0.1" min="0" value="0"></label>
      </div>
      <div class="row">
        <label>Жиры<input id="nut-f" type="number" step="0.1" min="0" value="0"></label>
        <label>Углеводы<input id="nut-c" type="number" step="0.1" min="0" value="0"></label>
      </div>
      <button type="submit" class="primary">Добавить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");

  const applyProduct = () => {
    const id = ddValue("nut-product");
    const p = products.find((x) => String(x.id) === id);
    if (!p) return;
    const weight = parseFloat($("#nut-weight").value) || 0;
    const factor = weight > 0 ? weight / 100 : 1;
    $("#nut-name").value = p.name;
    $("#nut-cal").value = Math.round(p.calories * factor);
    $("#nut-p").value = (p.protein * factor).toFixed(1);
    $("#nut-f").value = (p.fat * factor).toFixed(1);
    $("#nut-c").value = (p.carbs * factor).toFixed(1);
  };
  ddInit("nut-product", applyProduct);
  segInit("nut-meal"); // Без инициализации вся еда пишется как «Завтрак».
  $("#nut-weight").addEventListener("input", applyProduct);

  $("#nut-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/nutrition", {
      method: "POST",
      body: JSON.stringify({
        name: $("#nut-name").value,
        meal: segValue("nut-meal"),
        weight: parseFloat($("#nut-weight").value) || 0,
        calories: parseFloat($("#nut-cal").value) || 0,
        protein: parseFloat($("#nut-p").value) || 0,
        fat: parseFloat($("#nut-f").value) || 0,
        carbs: parseFloat($("#nut-c").value) || 0,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Добавлено");
    await renderNutrition();
  });
}

async function openNutritionTargetsSheet() {
  const tg = await api("/api/nutrition/targets");
  $("#sheet-title").textContent = "Норма КБЖУ";
  $("#sheet-content").innerHTML = `
    <form id="nut-targets-form" class="col">
      <label>Калории, ккал<input id="tg-cal" type="number" step="1" min="0" value="${tg.calories || ""}"></label>
      <div class="row">
        <label>Белки, г<input id="tg-p" type="number" step="1" min="0" value="${tg.protein || ""}"></label>
        <label>Жиры, г<input id="tg-f" type="number" step="1" min="0" value="${tg.fat || ""}"></label>
      </div>
      <label>Углеводы, г<input id="tg-c" type="number" step="1" min="0" value="${tg.carbs || ""}"></label>
      <button type="submit" class="primary">Сохранить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  $("#nut-targets-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/nutrition/targets", {
      method: "PATCH",
      body: JSON.stringify({
        calories: parseFloat($("#tg-cal").value) || 0,
        protein: parseFloat($("#tg-p").value) || 0,
        fat: parseFloat($("#tg-f").value) || 0,
        carbs: parseFloat($("#tg-c").value) || 0,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Норма сохранена");
    await renderNutrition();
  });
}

async function addWater(amount) {
  await api("/api/nutrition/water", {
    method: "POST",
    body: JSON.stringify({ amount_ml: amount }),
  });
  haptic("medium"); toast(`+${amount} мл`);
  await renderNutrition();
}

async function openWaterTargetSheet() {
  const t = await api("/api/nutrition/water/target");
  $("#sheet-title").textContent = "Норма воды";
  $("#sheet-content").innerHTML = `
    <form id="water-target-form" class="col">
      <label>Норма, мл
        <input id="water-target" type="number" step="50" min="0" value="${t.amount_ml || 2000}">
      </label>
      <button type="submit" class="primary">Сохранить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  $("#water-target-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/nutrition/water/target", {
      method: "PATCH",
      body: JSON.stringify({ amount_ml: parseInt($("#water-target").value, 10) || 0 }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Сохранено");
    await renderNutrition();
  });
}

function openWeightSheet() {
  $("#sheet-title").textContent = "Записать вес";
  $("#sheet-content").innerHTML = `
    <form id="weight-form" class="col">
      <label>Дата
        <input id="weight-date" type="date" value="${new Date().toISOString().slice(0, 10)}">
      </label>
      <label>Вес, кг
        <input id="weight-kg" type="number" step="0.1" min="1" required>
      </label>
      <button type="submit" class="primary">Сохранить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  $("#weight-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/nutrition/weight", {
      method: "POST",
      body: JSON.stringify({
        weight_kg: parseFloat($("#weight-kg").value),
        log_date: $("#weight-date").value || null,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Вес записан");
    await renderNutrition();
  });
}

async function openProductsManageSheet() {
  const products = await api("/api/nutrition/products");
  $("#sheet-title").textContent = "Продукты";
  $("#sheet-content").innerHTML = `
    <div class="col">
      <input id="prod-search" type="search" placeholder="Поиск продукта…">
      <div id="prod-list" class="col"></div>
      <button id="product-add-btn" class="primary">➕ Добавить продукт</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#product-add-btn").addEventListener("click", openProductSheet);

  const renderList = (filter) => {
    const q = (filter || "").trim().toLowerCase();
    const list = products.filter((p) => !q || p.name.toLowerCase().includes(q));
    $("#prod-list").innerHTML = list.length ? list.map((p) => `
      <div class="list-item">
        <div class="grow"><div class="title">${esc(p.name)}</div>
        <div class="sub">🔥${Math.round(p.calories)} · Б${Math.round(p.protein)} Ж${Math.round(p.fat)} У${Math.round(p.carbs)} (на 100 г)</div></div>
        <button class="icon danger" data-proddel="${p.id}" aria-label="Удалить">🗑</button>
      </div>`).join("") : '<div class="muted">Ничего не найдено</div>';
    $$("#prod-list [data-proddel]").forEach((b) => b.addEventListener("click", () => {
      confirmDialog("Удалить продукт?", async () => {
        await api(`/api/nutrition/products/${b.dataset.proddel}`, { method: "DELETE" });
        haptic("medium"); toast("Удалено"); openProductsManageSheet();
      });
    }));
  };
  renderList("");
  $("#prod-search").addEventListener("input", (e) => renderList(e.target.value));
}

function openProductSheet() {
  $("#sheet-title").textContent = "Новый продукт";
  $("#sheet-content").innerHTML = `
    <form id="product-form" class="col">
      <label>Название
        <input id="prod-name" type="text" placeholder="Напр. Овсянка" required>
      </label>
      <div class="row">
        <label>Ккал / 100 г<input id="prod-cal" type="number" step="1" min="0" value="0"></label>
        <label>Белки / 100 г<input id="prod-p" type="number" step="0.1" min="0" value="0"></label>
      </div>
      <div class="row">
        <label>Жиры / 100 г<input id="prod-f" type="number" step="0.1" min="0" value="0"></label>
        <label>Углеводы / 100 г<input id="prod-c" type="number" step="0.1" min="0" value="0"></label>
      </div>
      <button type="submit" class="primary">Добавить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  $("#product-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/nutrition/products", {
      method: "POST",
      body: JSON.stringify({
        name: $("#prod-name").value,
        calories: parseFloat($("#prod-cal").value) || 0,
        protein: parseFloat($("#prod-p").value) || 0,
        fat: parseFloat($("#prod-f").value) || 0,
        carbs: parseFloat($("#prod-c").value) || 0,
      }),
    });
    haptic("medium"); toast("Продукт добавлен");
    openProductsManageSheet();
  });
}

/* --------------------------- Долги --------------------------- */

function renderDebts(data) {
  const summary = data.summary || { owed_to_me: 0, i_owe: 0 };
  $("#debts-summary").innerHTML =
    `Мне должны: <b>${fmt(summary.owed_to_me)}</b> · Я должен: <b>${fmt(summary.i_owe)}</b>`;
  const items = (data.items || []).filter((d) => d.status === "open");
  $("#debts-list").innerHTML = items.length ? items.map((d) => `
    <div class="list-item">
      <div class="grow"><div class="title">${esc(d.counterparty)}</div>
      <div class="sub">${d.direction === "i_owe" ? "я должен" : "мне должны"}${d.due_date ? " · до " + esc(d.due_date) : ""}</div></div>
      <span class="${d.direction === "i_owe" ? "amount-expense" : "amount-income"}">${fmt(d.amount)}</span>
      <button class="icon" data-debtsettle="${d.id}" title="Закрыть" aria-label="Закрыть">✅</button>
      <button class="icon danger" data-debtdel="${d.id}" aria-label="Удалить">🗑</button>
    </div>`).join("") : '<div class="muted">Открытых долгов нет</div>';

  $$("#debts-list [data-debtsettle]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/debts/${b.dataset.debtsettle}/settle`, { method: "POST" });
    haptic("medium"); toast("Долг закрыт"); renderFinance();
  }));
  $$("#debts-list [data-debtdel]").forEach((b) => b.addEventListener("click", () => {
    confirmDialog("Удалить долг?", async () => {
      await api(`/api/debts/${b.dataset.debtdel}`, { method: "DELETE" });
      haptic("medium"); toast("Удалено"); renderFinance();
    });
  }));
}

async function openDebtsManageSheet() {
  const data = await api("/api/debts");
  $("#sheet-title").textContent = "Долги";
  $("#sheet-content").innerHTML = `
    <div class="col">
      ${(data.items || []).length ? data.items.map((d) => `
        <div class="list-item">
          <div class="grow"><div class="title">${esc(d.counterparty)}</div>
          <div class="sub">${d.direction === "i_owe" ? "я должен" : "мне должны"} · ${d.status === "closed" ? "закрыт" : "открыт"}${d.due_date ? " · до " + esc(d.due_date) : ""}</div></div>
          <span class="${d.direction === "i_owe" ? "amount-expense" : "amount-income"}">${fmt(d.amount)}</span>
          ${d.status === "open" ? `<button class="icon" data-settle="${d.id}" aria-label="Закрыть">✅</button>` : ""}
          <button class="icon danger" data-debtdel="${d.id}" aria-label="Удалить">🗑</button>
        </div>`).join("") : '<div class="muted">Долгов нет</div>'}
      <button id="debt-add" class="primary">➕ Добавить долг</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  $("#debt-add").addEventListener("click", openDebtSheet);
  $$("#sheet-content [data-settle]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/debts/${b.dataset.settle}/settle`, { method: "POST" });
    haptic("medium"); toast("Закрыт"); openDebtsManageSheet();
  }));
  $$("#sheet-content [data-debtdel]").forEach((b) => b.addEventListener("click", () => {
    confirmDialog("Удалить долг?", async () => {
      await api(`/api/debts/${b.dataset.debtdel}`, { method: "DELETE" });
      haptic("medium"); toast("Удалено"); openDebtsManageSheet();
    });
  }));
}

function openDebtSheet() {
  $("#sheet-title").textContent = "Новый долг";
  $("#sheet-content").innerHTML = `
    <form id="debt-form" class="col">
      <label>Контрагент
        <input id="debt-who" type="text" placeholder="Напр. Иван" required>
      </label>
      <label>Сумма, ₽
        <input id="debt-amount" type="number" step="0.01" min="0.01" required>
      </label>
      <div class="field-label">Направление</div>
      ${segHTML("debt-dir", [
        { v: "owed_to_me", label: "Мне должны" },
        { v: "i_owe", label: "Я должен" },
      ], "owed_to_me")}
      <label>Срок (необязательно)
        <input id="debt-due" type="date">
      </label>
      <label>Заметка
        <input id="debt-note" type="text" placeholder="необязательно">
      </label>
      <button type="submit" class="primary">Добавить</button>
    </form>`;
  $("#sheet").classList.remove("hidden");
  segInit("debt-dir"); // Без инициализации долг «Я должен» создать нельзя.
  $("#debt-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    await api("/api/debts", {
      method: "POST",
      body: JSON.stringify({
        counterparty: $("#debt-who").value,
        amount: parseFloat($("#debt-amount").value),
        direction: segValue("debt-dir"),
        due_date: $("#debt-due").value || null,
        note: $("#debt-note").value,
      }),
    });
    $("#sheet").classList.add("hidden");
    haptic("medium"); toast("Долг добавлен");
    await renderFinance();
  });
}

/* --------------------------- Доступ (админ) --------------------------- */

async function openUsersManageSheet() {
  if (!state.me) { try { state.me = await api("/api/me"); } catch (_) {} }
  const myId = state.me ? state.me.user_id : null;
  const data = await api("/api/admin/users");
  const users = data.users || [];
  const requests = data.requests || [];
  $("#sheet-title").textContent = "Доступ";
  $("#sheet-content").innerHTML = `
    <div class="col">
      <h3>Заявки на доступ</h3>
      ${requests.length ? requests.map((r) => `
        <div class="list-item">
          <div class="grow"><div class="title">${r.username ? "@" + esc(r.username) : "ID " + r.user_id}</div>
          <div class="sub">id ${r.user_id} · ${esc((r.last_seen || "").slice(0, 16).replace("T", " "))}</div></div>
          <button class="icon" data-approve="${r.user_id}" aria-label="Одобрить">✅</button>
          <button class="icon danger" data-reject="${r.user_id}" aria-label="Отклонить">✖️</button>
        </div>`).join("") : '<div class="muted">Новых заявок нет</div>'}
      <h3>Разрешённые</h3>
      ${users.length ? users.map((u) => {
        const isSelf = myId != null && u.user_id === myId;
        return `
        <div class="list-item">
          <div class="grow"><div class="title">${u.username ? "@" + esc(u.username) : "ID " + u.user_id}</div>
          <div class="sub">${u.user_id ? "id " + u.user_id : "только по @username"}${u.is_active ? "" : " · отключён"}${isSelf ? " · администратор" : ""}</div></div>
          ${isSelf ? '<span class="muted" title="Администратора нельзя удалить">🔒</span>' : `<button class="icon danger" data-remove="${u.id}" aria-label="Удалить">🗑</button>`}
        </div>`;
      }).join("") : '<div class="muted">Пусто — доступ открыт всем</div>'}
      <form id="user-add-form" class="col">
        <label>Telegram ID
          <input id="user-add-id" type="number" inputmode="numeric" placeholder="напр. 123456789">
        </label>
        <label>или @username
          <input id="user-add-name" type="text" placeholder="напр. @ivan">
        </label>
        <button type="submit" class="primary">Добавить</button>
      </form>
    </div>`;
  $("#sheet").classList.remove("hidden");

  const reloadSheet = () => openUsersManageSheet();
  $$("#sheet-content [data-approve]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/admin/requests/${b.dataset.approve}/approve`, { method: "POST" });
    haptic("medium"); toast("Доступ выдан"); reloadSheet();
  }));
  $$("#sheet-content [data-reject]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/admin/requests/${b.dataset.reject}/reject`, { method: "POST" });
    haptic("medium"); toast("Отклонено"); reloadSheet();
  }));
  $$("#sheet-content [data-remove]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/admin/users/${b.dataset.remove}`, { method: "DELETE" });
    haptic("medium"); toast("Удалено"); reloadSheet();
  }));
  $("#user-add-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const rawId = $("#user-add-id").value.trim();
    const uid = rawId ? parseInt(rawId, 10) : null;
    const name = $("#user-add-name").value.trim() || null;
    if (!uid && !name) { toast("Укажите ID или @username", true); return; }
    try {
      await api("/api/admin/users", {
        method: "POST",
        body: JSON.stringify({ user_id: uid, username: name }),
      });
      haptic("medium"); toast("Добавлено"); reloadSheet();
    } catch (e) { toast(e.message, true); }
  });
}

function setupHandlers() {
  $$(".tabbtn").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
  // Переключение месяца в разделе «Привычки» (общее для всех карточек).
  const shiftCal = (delta) => {
    const base = state.calMonth || new Date().toISOString().slice(0, 7);
    state.calMonth = shiftMonth(base, delta);
    haptic("light"); renderHabits();
  };
  $("#habits-month-nav [data-calprev]")?.addEventListener("click", () => shiftCal(-1));
  $("#habits-month-nav [data-calnext]")?.addEventListener("click", () => shiftCal(1));
  $("#add-habit-btn").addEventListener("click", openQuickActionsSheet);
  $("#tasks-btn")?.addEventListener("click", openTasksManageSheet);
  // Закрытие кастомных дропдаунов по клику вне меню.
  document.addEventListener("click", () => $$("#sheet-content .dd-menu").forEach((m) => m.classList.add("hidden")));
  $("#manage-categories-btn").addEventListener("click", openCategoriesSheet);
  $("#finance-add-btn")?.addEventListener("click", openFinanceQuickActionsSheet);
  $("#nutrition-add-btn").addEventListener("click", openNutritionAddSheet);
  $("#nutrition-targets-btn").addEventListener("click", openNutritionTargetsSheet);
  $("#water-add-250").addEventListener("click", () => addWater(250));
  $("#water-add-500").addEventListener("click", () => addWater(500));
  $("#water-target-btn").addEventListener("click", openWaterTargetSheet);
  $("#weight-add-btn").addEventListener("click", openWeightSheet);
  $("#manage-products-btn").addEventListener("click", openProductsManageSheet);
  $("#manage-debts-btn").addEventListener("click", openDebtsManageSheet);
  $("#manage-users-btn").addEventListener("click", openUsersManageSheet);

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
        finance_enabled: $("#set-finance").checked,
      }),
    });
    if (state.me) state.me.finance_enabled = $("#set-finance").checked;
    $("#budget-row").classList.toggle("hidden", !$("#set-finance").checked);
    applyFinanceVisibility();
    haptic("medium"); toast("Настройки сохранены");
  });

  $("#set-finance").addEventListener("change", () =>
    $("#budget-row").classList.toggle("hidden", !$("#set-finance").checked)
  );

  $$("#sheet [data-close]").forEach((el) => el.addEventListener("click", () => $("#sheet").classList.add("hidden")));
}

/* --------------------------- Инициализация --------------------------- */

function setTopDate(sel) {
  const el = $("#today-label");
  if (!el) return;
  const d = sel ? new Date(`${sel}T00:00:00`) : new Date();
  const mon = MONTHS_RU[d.getMonth()];
  const prefix = (sel && sel !== todayISO()) ? "" : "Сегодня, ";
  el.textContent = `${prefix}${d.getDate()} ${mon.charAt(0).toUpperCase() + mon.slice(1)}`;
}

async function init() {
  tg = (await loadTelegramSdk()) || tg;
  try {
    tg?.ready?.();
    tg?.expand?.();
    tg?.disableVerticalSwipes?.();
  } catch (_) {}

  setTopDate();
  setupHandlers();
  if (!(tg?.initData || initDataFromHash())) {
    toast("Откройте дашборд кнопкой в боте", true);
  }
  // Заранее подтягиваем профиль: от него зависит видимость финансового раздела.
  try { state.me = await api("/api/me"); } catch (_) {}
  applyFinanceVisibility();
  await loadTab("today");
  maybeOnboard();
}

function maybeOnboard() {
  try {
    if (localStorage.getItem("lops_onboarded")) return;
    // Флаг ставим сразу при показе: закрытие шторки крестиком/фоном тоже
    // считается «показали один раз» и не должно повторять онбординг.
    localStorage.setItem("lops_onboarded", "1");
  } catch (_) { return; }
  $("#sheet-title").textContent = "Добро пожаловать в LOPS 👋";
  $("#sheet-content").innerHTML = `
    <div class="col">
      <div class="onb"><b>🏠 Сегодня</b> — дневной лимит и привычки на сегодня.</div>
      <div class="onb"><b>💰 Финансы</b> — траты, категории и лимиты, шаблоны, экспорт в Excel.</div>
      <div class="onb"><b>✅ Привычки</b> — выполнение и шаги отмечаются прямо на карточке, редактирование и прочие действия — по кнопке «⋮».</div>
      <div class="onb"><b>🍽 Питание</b> — дневник КБЖУ, вода и вес: следите за нормой и прогрессом.</div>
      <div class="onb"><b>⚙️ Настройки</b> — бюджет, таймзона, время брифингов.</div>
      <div class="muted">Быстрый ввод трат — прямо в чат бота: <code>350 кофе</code>.</div>
      <button id="onb-ok" class="primary">Понятно</button>
      <button id="onb-skip" class="ghost">Пропустить</button>
    </div>`;
  $("#sheet").classList.remove("hidden");
  const finishOnboard = () => {
    $("#sheet").classList.add("hidden");
  };
  $("#onb-ok").addEventListener("click", finishOnboard);
  $("#onb-skip")?.addEventListener("click", finishOnboard);
}

document.addEventListener("DOMContentLoaded", init);
