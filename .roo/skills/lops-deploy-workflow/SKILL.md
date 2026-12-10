---
name: lops-deploy-workflow
description: Обязательный цикл изменений проекта LOPS (Telegram-бот @lops_cli_bot + Mini App) — правки локально, компиляция, бамп VERSION и версии кэша фронта, коммит и пуш в GitHub (агент делает сам), деплой на Orange Pi по SSH и проверка. Применяй при ЛЮБОМ изменении кода, конфигов или документации в этом репозитории.
---

# LOPS — цикл изменений, пуша и деплоя

Используй этот навык при любой задаче, которая меняет код, конфиги или документацию проекта LOPS.
Главный принцип: **правишь → проверяешь синтаксис → коммитишь и пушишь сам → деплоишь на Pi → проверяешь.**

## Контекст проекта

- **Проект:** LOPS — Telegram-бот `@lops_cli_bot` + встроенный Telegram Mini App.
- **Рабочая папка (локально):** `c:/Users/barab/Desktop/lops_cli_bot` (Windows 11, shell `cmd.exe`).
- **Целевая среда:** Orange Pi 3 LTS, `192.168.0.151`, ARM64 Debian, Python 3.13, root, служба systemd `lops`.
- **Репозиторий:** `https://github.com/ScrooLL19/lops_cli_bot` (ветка `main`).
- **Каталог на сервере:** `/opt/lops_cli_bot`; venv — `./venv`; логи — `logs/lops.log`.
- **Веб-сервер:** uvicorn на `127.0.0.1:8080`, health — `http://127.0.0.1:8080/health`.

## Критичные ограничения

- **git установлен и доступен на PATH** (`git`, `D:\Programs\Git\cmd\git.exe`, версия 2.56.x). Коммит и пуш в `main` агент делает **сам** — ждать ручного пуша пользователя не нужно.
- **Авторизация GitHub:** credential helper `manager` (Git Credential Manager), OAuth-токен сохранён в Windows Credential Manager. Если токен истечёт, GCM откроет **браузер** для входа — этот шаг агент выполнить не может. В таком случае сообщи пользователю и предложи: (а) войти вручную, либо (б) настроить Personal Access Token (см. раздел ниже).
- **Доступ к серверу — только по SSH-ключу** (без пароля):

  ```
  ssh -i "%USERPROFILE%\.ssh\lops_pi" -o BatchMode=yes root@192.168.0.151 "КОМАНДА"
  ```

- **Локальное окружение:** в рабочей папке есть `.venv` (Windows) с зависимостями из `requirements.txt` — тесты можно и нужно гонять **до пуша** (`.venv\Scripts\python -m pytest -q`). На Pi тесты прогоняются повторно при деплое.
- **Никогда не деплой до успешного пуша** — иначе `git pull` на Pi не принесёт новых коммитов.
- **Кавычки в `cmd.exe`:** снаружи двойные, внутри `$(...)` не использовать.

## Фаза 1 — Правки и коммит (делаешь сам, локально)

1. Внеси изменения в код.
2. Проверь синтаксис и **прогони тесты локально** (venv уже настроен):

   ```
   python -m py_compile <изменённые файлы> && echo COMPILE_OK
   .venv\Scripts\python -m pytest -q
   ```

3. Если менял фронтенд (`webapp/app.js` или `webapp/style.css`) — подними версию кэша в `webapp/index.html`: `?v=N` → `?v=N+1` (в двух местах: `style.css` и `app.js`).
4. Подними `VERSION` по смыслу:
   - **патч** — для багфиксов и мелкого UX (например `0.12.1` → `0.12.2`);
   - **минор** — для новых возможностей (например `0.12.2` → `0.13.0`).
5. Запиши изменение в журнал в конце `BACKLOG.md` — кратко: версия + что сделано.
6. **Закоммить только релевантные файлы** и **запушь** в `main`:

   ```
   git add <файлы>
   git commit -m "<type>: <краткое описание>"
   git push origin main
   ```

   Проверь результат: пуш должен вывести строку вида `... main -> main` без ошибок.
7. Если `git push` просит интерактивный вход (открылся браузер) — **не можешь** завершить его сам. Сообщи пользователю и попроси войти вручную либо настроить Personal Access Token.

## Фаза 2 — Деплой (только после успешного пуша)

Выполни **ОДНОЙ** командой (cmd.exe, двойные кавычки, внутри НЕ использовать `$(...)`):

```
ssh -i "%USERPROFILE%\.ssh\lops_pi" -o BatchMode=yes root@192.168.0.151 "cd /opt/lops_cli_bot && git pull --ff-only && ./venv/bin/python -m pytest -q && systemctl restart lops && sleep 30 && systemctl is-active lops && curl -s http://127.0.0.1:8080/health && echo '' && tail -n 8 logs/lops.log"
```

**Успех** = `N passed`, `active`, `/health` вернул `{"status":"ok","version":"<новая>"}` и в логах строка `LOPS запущен`.

Важно: `&&` означает fail-fast — если pytest упал, сервис **не** перезапустится. Это защита от выката сломанного кода.

## Фаза 3 — Проверка (после деплоя)

- **Схема БД.** Если менял схему — проверь таблицы. На Pi нет CLI `sqlite3`, поэтому через venv-python. Обход проблемы кавычек в cmd — передай скрипт на сервер в base64 через stdin:
  1. Создай временный `_probe.py`.
  2. Выполни:

     ```
     python -c "import base64,sys;sys.stdout.write(base64.b64encode(open('_probe.py','rb').read()).decode())" | ssh -i "%USERPROFILE%\.ssh\lops_pi" -o BatchMode=yes root@192.168.0.151 "cd /opt/lops_cli_bot && base64 -d | ./venv/bin/python -"
     ```

  3. После проверки удали: `del _probe.py`.
- **Новые REST-маршруты.** Проверь код ответа:

  ```
  curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/api/<path>
  ```

  `401` = маршрут есть и требует авторизации; `404` = маршрута нет.

## Personal Access Token (для надёжной автономной работы)

Нужен, чтобы push никогда не открывал браузер.

**Где взять:**
1. GitHub → **Settings** → **Developer settings** → **Personal access tokens**.
2. **Fine-grained tokens** → *Generate new token*:
   - Repository access → *Only select repositories* → `lops_cli_bot`;
   - Permissions → Repository permissions → **Contents: Read and write**;
   - Generate → скопировать токен (начинается с `github_pat_...`).
   Альтернатива — **Tokens (classic)** → *Generate new token (classic)* → scope `repo` → токен `ghp_...`.

**Как применить (хранить в Windows Credential Manager, не в репозитории):**
- **Вариант 1 (проще):** при следующем `git push` в окне GCM выбрать вход по токену и вставить PAT как пароль — GCM сохранит его.
- **Вариант 2 (скриптом, cmd.exe):** в cmd нельзя подавать ввод через `echo … | git credential approve` — оператор `|` применяется только к последней команде, и в git уйдёт одна строка `password=…` (ошибка `Invalid URI`). Подавай ввод через файл:

  ```
  > "%TEMP%\gc.txt" (echo protocol=https& echo host=github.com& echo username=ScrooLL19& echo password=<TOKEN>)
  git credential approve < "%TEMP%\gc.txt"
  del "%TEMP%\gc.txt"
  ```

**Безопасность:** токен **не** коммитить и не вписывать в URL remote (`.git/config`) — только в Credential Manager.

## Частые причины «не получается» и что делать

- **Деплой до пуша** → `git pull` на Pi не приносит коммитов. **Решение:** сначала `git push`, потом деплой.
- **`git` не найден в терминале** → VSCode был запущен до установки Git; после перезапуска `git` доступен (проверено). Если всё же нет — полный путь `D:\Programs\Git\cmd\git.exe`.
- **Push просит браузер** → истёк OAuth-токен GCM. Войти вручную либо настроить PAT (см. выше).
- **pytest локально** — не установлен; тесты только на Pi.
- **Ошибки кавычек в cmd** — внутри ssh-строки двойные кавычки снаружи, внутри избегай `$(...)`.
- **uvicorn стартует медленно** — после `restart` обязательно `sleep 30`.
- **Изменения фронта не видны** — забыли поднять `?v=N` в `index.html`.
- **Нужен режим с доступом к терминалу и правом правки файлов** (Code). В режимах без этого цикл не сработает.

## Откат

- **Локально (неверный коммит уже запушен):** `git revert <коммит>` → `git push origin main`, затем деплой.
- **На сервере (деплой сломал):**

  ```
  ssh -i "%USERPROFILE%\.ssh\lops_pi" -o BatchMode=yes root@192.168.0.151 "cd /opt/lops_cli_bot && git log --oneline -5 && systemctl restart lops && tail -n 40 logs/lops.log"
  ```

  Полный откат — `git reset --hard <предыдущий_коммит>`, затем `systemctl restart lops`.

## Чек-лист

- [ ] Код изменён, `python -m py_compile` прошёл (`COMPILE_OK`).
- [ ] При правке фронта поднят `?v=N` в `webapp/index.html` (два места).
- [ ] `VERSION` обновлён (патч или минор).
- [ ] Запись добавлена в журнал `BACKLOG.md`.
- [ ] `git add` → `git commit` → `git push origin main` прошли успешно (`main -> main`).
- [ ] Деплой на Pi выполнен, `/health` вернул новую версию, в логах «LOPS запущен».
