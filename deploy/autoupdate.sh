#!/usr/bin/env bash
# LOPS — автообновление по таймеру: обновляет только если появился новый коммит.
# В отличие от update.sh, при отсутствии изменений сервис НЕ перезапускается.
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/lops_cli_bot}"
BRANCH="${GIT_BRANCH:-main}"

cd "$APP_DIR"
mkdir -p "$APP_DIR/logs"
exec >> "$APP_DIR/logs/autoupdate.log" 2>&1

if ! git fetch origin "$BRANCH" --quiet; then
  echo "$(date '+%F %T') git fetch не удался"; exit 1
fi

LOCAL="$(git rev-parse HEAD)"
REMOTE="$(git rev-parse "origin/$BRANCH")"

if [ "$LOCAL" = "$REMOTE" ]; then
  echo "$(date '+%F %T') уже актуально ($LOCAL)"
  exit 0
fi

echo "$(date '+%F %T') найдено обновление $LOCAL -> $REMOTE"
exec bash deploy/update.sh
