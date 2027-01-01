#!/usr/bin/env bash
# LOPS — обновление по кнопке (pull on demand).
# Бэкап БД → git pull --ff-only → pip install → рестарт сервиса. При ошибке — rollback.

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/lops_cli_bot}"
BRANCH="${GIT_BRANCH:-main}"
SERVICE="${SERVICE:-lops}"

cd "$APP_DIR"
mkdir -p "$APP_DIR/logs" "$APP_DIR/backups"
exec >> "$APP_DIR/logs/update.log" 2>&1

echo "=== $(date '+%Y-%m-%d %H:%M:%S') update start ==="

PREV="$(git rev-parse HEAD)"
echo "Текущий коммит: $PREV"

# 1. Бэкап БД
python scripts/backup_db.py data/lops.db backups || echo "Бэкап пропущен"

# 2. Обновление кода
if ! git fetch origin "$BRANCH" --quiet; then
  echo "git fetch не удался"; exit 1
fi

if ! git pull --ff-only origin "$BRANCH"; then
  echo "git pull не удался — откат"; git reset --hard "$PREV"; exit 1
fi

# 3. Зависимости
if ! venv/bin/pip install -r requirements.txt; then
  echo "pip install не удался — откат"; git reset --hard "$PREV"; exit 1
fi

# 4. Перезапуск сервиса
if ! systemctl restart "$SERVICE"; then
  echo "systemctl restart не удался"; exit 1
fi

# Если обновление шло от root (sudo), вернуть владение дереву его владельцу.
if [ "$(id -u)" -eq 0 ]; then
  OWNER="$(stat -c '%U:%G' "$APP_DIR" 2>/dev/null || true)"
  [ -n "$OWNER" ] && chown -R "$OWNER" "$APP_DIR" 2>/dev/null || true
fi

echo "=== $(date '+%Y-%m-%d %H:%M:%S') update done ==="
