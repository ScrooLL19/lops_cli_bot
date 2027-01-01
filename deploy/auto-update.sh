#!/usr/bin/env bash
# LOPS — автообновление по cron: fetch → при новых коммитах запускает update.sh.
# Ставится в crontab root раз в 5 минут (см. install.sh / README §5).

APP_DIR="${APP_DIR:-/opt/lops_cli_bot}"
LOG="${APP_DIR}/logs/auto-update.log"
LOCK="/tmp/lops-auto-update.lock"

mkdir -p "${APP_DIR}/logs"

# Одна копия за раз: если прошлая проверка ещё идёт — молча выходим.
exec 9>"$LOCK"
flock -n 9 || exit 0

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG"; }

# Значения из .env (без вывода секретов), иначе — дефолты.
env_get() { grep -m1 "^$1=" "${APP_DIR}/.env" 2>/dev/null | cut -d= -f2- | tr -d '"'; }
BRANCH="$(env_get GIT_BRANCH)"; BRANCH="${BRANCH:-main}"
SERVICE="$(env_get SERVICE)"; SERVICE="${SERVICE:-lops}"

cd "$APP_DIR" || { log "нет каталога $APP_DIR"; exit 1; }

if ! git fetch origin "$BRANCH" --quiet >>"$LOG" 2>&1; then
  log "git fetch не удался — пропускаем цикл"
  exit 0
fi

LOCAL="$(git rev-parse HEAD 2>/dev/null)"
REMOTE="$(git rev-parse "origin/$BRANCH" 2>/dev/null)"
if [ -z "$REMOTE" ] || [ "$LOCAL" = "$REMOTE" ]; then
  exit 0  # обновлений нет
fi

# Грязное дерево (изменённые отслеживаемые файлы) — не трогаем: pull/rollback
# на нём сотрёт ручные правки. Пусть решает человек (README §8 про git).
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  log "есть новые коммиты ($LOCAL -> $REMOTE), но дерево грязное — обновление пропущено"
  exit 0
fi

log "новые коммиты $LOCAL -> $REMOTE, запускаю update.sh"
APP_DIR="$APP_DIR" BRANCH="$BRANCH" GIT_BRANCH="$BRANCH" SERVICE="$SERVICE" \
  bash "$APP_DIR/deploy/update.sh"
log "update.sh завершён (код выхода $?)"
