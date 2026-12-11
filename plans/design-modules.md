# LOPS — Детальный дизайн модулей (Финансы, Привычки, Фронтенд, API)

Документ уточняет реализацию доменных модулей и интерфейсов до написания кода.

## 0. Общие контракты

- **Деньги** хранятся как `INTEGER` в минорных единицах (копейки). На границе API/UI конвертация в рубли (`value / 100`), ввод — `Decimal`, без float-арифметики.
- **Даты/время** — UTC ISO-8601 в БД; конвертация в TZ пользователя (`users.timezone`) при отображении и в планировщике. `habit_logs.log_date` — локальная дата `YYYY-MM-DD` пользователя.
- **Мягкое удаление** — `is_deleted = 1` для транзакций; архивация — `is_archived = 1` для категорий/привычек.
- **API-префикс** — `/api`, авторизация через заголовок `X-Telegram-Init-Data`.

---

## 1. `modules/finance.py`

### 1.1 Парсер быстрых сообщений

Вход: текст пользователя. Выход: `ParsedTransaction(type, amount_cents, comment, category_id | None)`.

| Ввод | Тип | Сумма | Комментарий |
|-----|-----|-------|-------------|
| `350 кофе` | expense | 35000 | кофе |
| `-350 кофе` | expense | 35000 | кофе |
| `+50000 аванс` | income | 5000000 | аванс |
| `1500.50 такси` | expense | 150050 | такси |
| `1 500 продукты` | expense | 150000 | продукты |
| `350` | expense | 35000 | — |

Правила:
- Ведущий `+` → `income`; иначе `expense` (ведущий `-` опционально).
- Разделители тысяч (пробел/`_`), десятичный — `.` или `,`.
- Остаток строки после суммы → `comment`.
- Если парсинг не удался → возврат `None`, бот подсказывает формат.

### 1.2 Категории и автоопределение

- Автоопределение: поиск подстроки из `categories.keywords` (через запятую) в `comment` (регистронезависимо). Первое совпадение выигрывает.
- Fallback: системная категория `Прочее` (seed при инициализации, `is_archived = 0`). Авто-создание категорий не выполняется.
- Категории без лимита (`monthly_limit = NULL`) — просто учёт.
- Тип категории (`expense`/`income`) учитывается при подборе.

### 1.3 CRUD и мягкое удаление

- `add_transaction(...)`, `soft_delete_transaction(id)`, `restore_transaction(id)`.
- Inline-кнопка «Отменить» в боте хранит `transaction_id` в `callback_data`, вызывая `soft_delete_transaction`.

### 1.4 Лимиты (конверты) и алерты

- Для категории с `monthly_limit`: считаем сумму расходов за текущий локальный месяц.
- При пересечении **80%** и **100%** — пуш в чат. Факт отправки фиксируется в `notification_log(user_id, key, period)` с `key = limit:{category_id}:{80|100}:{YYYY-MM}` — защита от дублей при рестарте.
- Прогресс-бар в UI: `spent / limit`.

### 1.5 Умный дневной лимит

- `остаток = monthly_budget - расходы_за_месяц`.
- `оставшиеся_дни = дней_в_месяце - сегодняшний_день + 1`.
- `дневной_лимит = остаток / оставшиеся_дни` (не менее 0).
- Отдельно — прогресс-бар общего бюджета месяца.

### 1.6 Регулярные платежи

- Поля: `title, amount, category_id, day_of_month, remind_days_before, last_paid_month, is_active, type`.
- Напоминание за `remind_days_before` дней; кнопка «Оплачено» → пишет транзакцию и ставит `last_paid_month`.
- Edge-case: `day_of_month = 31` в коротком месяце → трактуем как последний день месяца.
- Напоминания также идемпотентны через `notification_log` (`recurring:{id}:{YYYY-MM}`).
- `type` ∈ `income`/`expense` (регулярные доходы — зарплата, аванс).

### 1.7 Экспорт в Excel (openpyxl)

Лист «Операции»: Дата, Тип, Категория, Сумма, Комментарий. Лист «Сводка»: по категориям (план лимит / факт / остаток). Итоги доходов/расходов/баланса за месяц. Файл отдаётся через `StreamingResponse` и/или отправляется ботом в чат.

### 1.8 Сигнатуры (представительные)

```python
def parse_transaction(text: str) -> ParsedTransaction | None
async def add_transaction(user_id, type, amount_cents, category_id, comment, receipt_data=None) -> int
async def soft_delete_transaction(transaction_id, user_id) -> bool
async def get_categories(user_id, type=None) -> list[Category]
async def resolve_category(user_id, comment, type) -> int
async def category_spending(user_id, category_id, period) -> int
async def check_limits(user_id, period) -> list[LimitAlert]
async def daily_budget(user_id, period) -> DailyBudget
async def upcoming_recurring(user_id, days=3) -> list[Recurring]
async def build_month_xlsx(user_id, period) -> bytes
```

### 1.9 Подтверждённые расширения (MVP)

- **Прогноз конца месяца (burn rate)** — вычисляемое, без таблиц:
  `forecast = расходы_факт / прошедшие_дни * дней_в_месяце`; флаг риска перерасхода при `forecast > monthly_budget`.
- **Сравнение месяц-к-месяцу + тренд 6 мес.** — агрегат по месяцам, дельта в %, SVG-бары.
- **Быстрые шаблоны трат** — таблица `quick_templates(id, user_id, title, amount_cents, category_id, icon, sort)`; кнопки в боте и в Mini App.
- **Регулярные доходы** — расширение `recurring_payments` полем `type` (`income`/`expense`).
- **Повтор операции «ещё раз»** — `POST /api/transactions/{id}/repeat` (клон в текущую дату).

### 1.10 Распознавание чеков через Vision (GigaChat) — фундамент сейчас, реализация позже

- **Провайдер**: GigaChat (Сбер), мультимодальный ввод. OAuth2 `POST https://ngw.devices.sberbank.ru:9443/api/v2/oauth` (scope `GIGACHAT_API_PERS`) → `POST https://gigachat.devices.sberbank.ru/api/v1/chat/completions` с base64 изображения и промптом «извлеки позиции и итог, верни JSON». Чистый `httpx`, без тяжёлых SDK.
- **Абстракция** в `modules/media_stub.py`: протокол `ReceiptRecognizer` с реализациями `GigaChatVisionRecognizer` (lazy import, feature-flag) и `NullRecognizer` (заглушка).
- **Конфиг `.env`**: `VISION_ENABLED`, `GIGACHAT_CREDENTIALS`, `GIGACHAT_SCOPE`, `GIGACHAT_MODEL`, `GIGACHAT_TIMEOUT`.
- **Хранение результата**: `transactions.receipt_data` (JSON) — резерв из ТЗ уже есть.
- **Поток (при включении)**: пользователь шлёт фото → бот сохраняет → вызов Vision → предзаполненная транзакция с inline-подтверждением → запись.
- **Сейчас**: заглушка возвращает «недоступно», включается флагом `VISION_ENABLED=false` по умолчанию.

---

## 2. `modules/habits.py`

### 2.1 Типы и расписание

- `habit_type`: `boolean` | `counter` (`target_value`, `step_value`, `unit`) | `avoid` (негативная привычка).
- `schedule_type`:
  - `daily` — `schedule_value` = список дней недели (`0..6`), например `[0,1,2,3,4]`.
  - `weekly_target` — `schedule_value` = целое `X` (X раз в неделю в любые дни).
- Привычка «запланирована на сегодня»: для `daily` — текущий день недели в списке; для `weekly_target` — если ещё не набрано X выполнений на текущей неделе.

### 2.2 Логи и статусы

- `habit_logs`: `UNIQUE(habit_id, log_date)`; `status` ∈ `done | skipped | frozen | relapse`; `value` для counter; `note` — причина/журнал.
- Отметка `done` для counter: `value >= target_value`.
- Для counter с достигнутой целью напоминания на текущий день отключаются.

### 2.3 Серии (streak)

- Для `daily`: непрерывная последовательность локальных дней, где статус `done` (или `frozen` — не разрывает серию), до текущего дня.
- Для `weekly_target`: считаем выполнение недельной цели подряд (по ISO-неделям).
- Для `avoid`: серия = дни без `relapse`.
- `frozen` не увеличивает, но и не обнуляет серию; учитывается в календаре отдельным цветом.

### 2.4 Заморозка (freeze)

- Установка `status = frozen` + `note` (причина: болезнь/отпуск).
- Опционально (backlog): лимит заморозок в месяц.

### 2.5 Календарь дисциплины

- Месячная сетка: `done` — зелёный, `skipped` — серый, `frozen` — синий, `relapse`/`missed` — красный/пусто.
- **Редизайн (план, v0.19.0):** вместо трёх режимов («Замер / Галочка / Неделя») — один адаптивный список; карточка выбирает вид по `habit_type`: `boolean`/`avoid` → бинарная сетка (галочка), `counter` → числовая сетка со значениями и строкой «Итого». Сетка строится на несколько месяцев (агрегация `month_calendar`/`heatmap`), будущие дни — пустые плейсхолдеры. Детали — `plans/habits-redesign.md`.

### 2.6 Сигнатуры

```python
def is_scheduled_for(habit, local_date) -> bool
async def get_habits(user_id, include_archived=False) -> list[Habit]
async def create_habit(user_id, payload) -> int
async def log_habit(user_id, habit_id, log_date, status, value=None, note=None) -> HabitLog
async def increment_habit(user_id, habit_id, step=None, log_date=None) -> HabitLog
async def compute_streak(user_id, habit_id) -> int
async def month_calendar(user_id, period) -> dict
async def habits_due_now(user_id, local_dt) -> list[Habit]
```

### 2.7 Подтверждённые расширения (MVP)

- **Heatmap дисциплины + % выполнения** за период — вычисляемое, SVG.
- **Минимальная версия привычки** — поле `min_value`; достижение `min_value` засчитывает день в streak (для «плохих» дней).
- **Журнал/заметка к отметке** — UI поверх `note` (самочувствие, контекст).
- **Еженедельный отчёт** по привычкам — задача в `scheduler.py` (вечер воскресенья).
- **Негативные привычки** (`habit_type=avoid`) — лог срыва `status=relapse`; серия = дни без срыва.
- **Рутины / цепочки привычек** — таблицы `routines(id, user_id, title)` + `routine_items(routine_id, habit_id, sort)`.

---

## 3. `api/` — эндпоинты

| Метод | Путь | Назначение |
|-------|------|-----------|
| GET | `/api/me` | Профиль, бюджет, TZ, времена брифингов |
| PATCH | `/api/settings` | Обновление бюджета, TZ, времён |
| GET | `/api/today` | Сводка дня: привычки, дневной лимит, ближайшие платежи |
| POST | `/api/transactions` | Добавить операцию |
| GET | `/api/transactions` | Лента с фильтрами `month`, `category_id`, `type` |
| DELETE | `/api/transactions/{id}` | Мягкое удаление |
| POST | `/api/transactions/{id}/repeat` | Повтор операции |
| GET/POST | `/api/categories` | Список/создание |
| PATCH/DELETE | `/api/categories/{id}` | Изменение/архивация |
| GET | `/api/analytics/month` | Диаграмма по категориям + итоги |
| GET | `/api/analytics/forecast` | Прогноз конца месяца |
| GET | `/api/analytics/trend` | Тренд за 6 месяцев |
| GET | `/api/export/xlsx` | Отчёт за месяц |
| GET/POST | `/api/recurring` | Список/создание |
| PATCH/DELETE | `/api/recurring/{id}` | Изменение/удаление |
| POST | `/api/recurring/{id}/pay` | Быстрая фиксация оплаты |
| GET/POST | `/api/templates` | Быстрые шаблоны трат |
| GET/POST | `/api/habits` | Список/создание |
| PATCH/DELETE | `/api/habits/{id}` | Изменение/архивация |
| POST | `/api/habits/{id}/log` | Отметка (status/value/note) |
| POST | `/api/habits/{id}/step` | Инкремент counter |
| GET | `/api/habits/heatmap` | Heatmap + % выполнения |
| GET | `/api/habits/calendar` | Календарь за месяц |
| GET/POST | `/api/routines` | Рутины/цепочки |
| POST | `/api/receipt/recognize` | Распознавание чека (Vision, флаг) |
| GET | `/health` | Проверка живости |

Все ответы — Pydantic-модели; ошибки — единый JSON `{detail, code}`.

---

## 4. Фронтенд (`index.html`, `style.css`, `app.js`)

### 4.1 index.html
- Подключение `telegram-web-app.js`, вызов `tg.ready()` / `tg.expand()`.
- Нижняя таб-навигация: `🏠 Сегодня`, `💰 Финансы`, `✅ Привычки`, `⚙️ Настройки`.
- Контейнеры вкладок + контейнеры модалок (добавление операции/привычки).

### 4.2 style.css
- Тёмная CLI/Linear-эстетика: CSS-переменные (фон `#0d1117`, панели `#161b22`, акцент `#2f81f7`, успех `#3fb950`, опасность `#f85149`).
- Моноширинный шрифт для цифр, адаптив под ширину мобильного Telegram, safe-area insets.

### 4.3 app.js
- `fetch`-обёртка с `X-Telegram-Init-Data` из `tg.initData`, обработка 401.
- Роутер вкладок, рендер компонентов: прогресс-бары, чек-лист, лента операций, сетка календаря.
- **Графики без библиотек**: кольцевая диаграмма — inline SVG (дуги через `stroke-dasharray`), столбцы/бары — SVG-прямоугольники. Никаких тяжёлых чарт-либ.
- Обновление данных при входе на вкладку и после мутаций; опциональный pull-to-refresh.

### 4.4 Схема клиент-серверного потока

```mermaid
sequenceDiagram
  participant TG as Telegram WebApp
  participant API as FastAPI api package
  participant SEC as security.py
  participant DB as database.py
  TG->>API: GET /api/today with init data header
  API->>SEC: validate initData and whitelist
  SEC-->>API: user_id or 401
  API->>DB: select habits and transactions
  DB-->>API: rows
  API-->>TG: JSON summary
  TG->>TG: render bars checklist calendar
```

### 4.5 Подтверждённые UX-фишки (MVP)

- **Haptic feedback** (`tg.HapticFeedback`) на тапы/мутации.
- **Skeleton-загрузка** и состояния загрузки.
- **Toast-уведомления** об успехе/ошибке.
- **Bottom-sheet модалки** (нативный вид Telegram).
- **Swipe-действия** в ленте операций (удалить/повторить).
- **Пустые состояния** с подсказками.
- **Форматирование чисел** (пробелы, ₽, моноширинный).
- **Safe-area + `disableVerticalSwipes`**, корректный `expand`.
- **Не делаем**: светлую тему, тяжёлые чарт-библиотеки, SPA-фреймворки. В backlog: онбординг, offline-кэш.

### 4.6 Раздел «Привычки» — редизайн (план, v0.19.0)

- **Один экран вместо трёх режимов.** Референс предлагает «Замер / Галочка / Неделя»; сводим к **одному** адаптивному списку, режим «Неделя» (полоса 7 дней) отбрасываем — он дублирует heatmap.
- **Вид карточки по типу привычки:** `boolean`/`avoid` → «галочка» (бинарный статус дня + много-месячная heatmap); `counter` → «замер» (число за день в ячейке, строка «Итого», кнопки «↻» / «+» / «⋮»).
- **Данные:** уже есть (`month_calendar`, `compute_streak`, `value`/`target`/`unit`); нужны агрегация нескольких месяцев и строка «Итого» на клиенте.
- **Косметика:** круглая иконка-аватар, ринг прогресса, верхняя панель с датой «Сегодня, 11 Дек», нижняя навигация-пилюля, палитра ближе к референсу (почти чёрный фон + зелёный/персиковый акцент).
- **Ограничения:** без сборщика и фреймворка (vanilla JS/CSS), иконки — inline SVG/эмодзи. Полный план — `plans/habits-redesign.md`.

---

## 5. Утверждённые решения

1. Валюта — только **RUB** (мультивалютность не делаем).
2. При ненайденной категории — писать в системную **`Прочее`** (без авто-создания).
3. Парсер — **без** сокращений `к`/`тыс`.
4. `streak` для `weekly_target` — считать **по неделям**.
5. Тема — **строго тёмная**.
6. Обновление Mini App — **по действию/входу на вкладку** (без поллинга).
7. **Финансы**: без копилок, мульти-счетов и переводов. В MVP добавляем: прогноз burn rate, сравнение месяц-к-месяцу + тренд 6 мес., быстрые шаблоны трат, регулярные доходы, повтор операции.
8. **Распознавание чеков** — Vision через GigaChat: сейчас закладываем фундамент (абстракция `ReceiptRecognizer` + конфиг + заглушка), живой вызов реализуем позже.
9. **Привычки**: не делаем геймификацию, соцфичи, гео/wearables и интеграцию с календарём. В MVP добавляем: heatmap + % выполнения, минимальная версия привычки, журнал к отметке, еженедельный отчёт, негативные привычки, рутины/цепочки.
10. **UX**: не делаем светлую тему, чарт-либы, SPA. В MVP добавляем haptic, skeleton, toast, bottom-sheet, swipe, пустые состояния, форматирование, safe-area. В backlog: онбординг, offline-кэш.

> Структура проекта, деплой и автообновление — в `plans/architecture.md`. Отложенные идеи — в `BACKLOG.md`.
