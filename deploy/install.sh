#!/usr/bin/env bash
# LOPS — установка и автозапуск на Orange Pi (Debian/Ubuntu, ARM64).
# Идемпотентно: повторный запуск обновляет код и перезапускает сервис.
#
# Запуск:
#   sudo bash deploy/install.sh
# С заполнением .env и постоянным туннелем Cloudflare:
#   sudo BOT_TOKEN=xxx ALLOWED_USERS=123 ADMIN_USER_ID=123 DOMAIN=lops.example.com bash deploy/install.sh
#
# Переменные окружения (все опциональны):
#   REPO_URL, APP_DIR, BRANCH, SERVICE, DOMAIN
#   BOT_TOKEN, ALLOWED_USERS, ADMIN_USER_ID, TIMEZONE, WEBAPP_URL
#   CLOUDFLARED_TUNNEL_TOKEN

set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/ScrooLL19/lops_cli_bot.git}"
APP_DIR="${APP_DIR:-/opt/lops_cli_bot}"
BRANCH="${BRANCH:-main}"
SERVICE="${SERVICE:-lops}"

log()  { printf '[LOPS] %s\n' "$*"; }
warn() { printf '[LOPS] ВНИМАНИЕ: %s\n' "$*" >&2; }

if [ "$(id -u)" -ne 0 ]; then
  warn "Запустите с правами root: sudo bash deploy/install.sh"
  exit 1
fi

log "1/7 Установка системных пакетов…"
apt-get update -y
apt-get install -y git python3 python3-venv python3-pip curl ca-certificates

log "2/7 Получение кода…"
INST_PATH="$APP_DIR/deploy/install.sh"
INST_OLD="$(sha256sum "$INST_PATH" 2>/dev/null | cut -d' ' -f1 || true)"
if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch origin "$BRANCH"
  git -C "$APP_DIR" pull --ff-only origin "$BRANCH"
elif [ -d "$APP_DIR" ] && [ -n "$(ls -A "$APP_DIR" 2>/dev/null || true)" ]; then
  warn "Каталог $APP_DIR не пуст и не является git-репозиторием."
  warn "Сделайте бэкап и удалите его, затем запустите скрипт снова."
  exit 1
else
  mkdir -p "$APP_DIR"
  git clone --branch "$BRANCH" "$REPO_URL" "$APP_DIR"
fi

cd "$APP_DIR"

# Если pull обновил сам install.sh — bash бы продолжал читать заменённый файл
# со смещения и пропустил шаги (так случилось при автообновлении). Перезапуск.
INST_NEW="$(sha256sum "$INST_PATH" 2>/dev/null | cut -d' ' -f1 || true)"
if [ -n "$INST_OLD" ] && [ "$INST_OLD" != "$INST_NEW" ]; then
  log "install.sh обновился из git — перезапускаю себя…"
  exec bash "$INST_PATH" "$@"
fi

log "3/7 Виртуальное окружение и зависимости…"
[ -d venv ] || python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt

log "4/7 Служебные каталоги…"
mkdir -p logs data backups
chmod +x deploy/update.sh 2>/dev/null || true

# Автообновление: cron от root раз в 5 минут (идемпотентно).
install -m 0755 "${APP_DIR}/deploy/auto-update.sh" /usr/local/bin/lops-auto-update.sh
CRON_LINE="*/5 * * * * /usr/local/bin/lops-auto-update.sh"
( crontab -l 2>/dev/null | grep -v 'lops-auto-update.sh'; echo "$CRON_LINE" ) | crontab -
log "Автообновление: cron раз в 5 минут (логи: ${APP_DIR}/logs/auto-update.log)"

log "5/7 Конфигурация .env…"
[ -f .env ] || { cp .env.example .env; log "Создан .env из шаблона."; }

set_env() {
  local key="$1" val="${2:-}"
  [ -z "$val" ] && return 0
  local esc
  esc="$(printf '%s' "$val" | sed 's/[&|]/\\&/g')"
  if grep -q "^${key}=" .env; then
    sed -i "s|^${key}=.*|${key}=${esc}|" .env
  else
    printf '%s=%s\n' "$key" "$val" >> .env
  fi
}

set_env APP_DIR "$APP_DIR"
set_env GIT_REPO_URL "$REPO_URL"
set_env GIT_BRANCH "$BRANCH"
set_env BOT_TOKEN "${BOT_TOKEN:-}"
set_env ALLOWED_USERS "${ALLOWED_USERS:-}"
set_env ADMIN_USER_ID "${ADMIN_USER_ID:-}"
set_env TIMEZONE "${TIMEZONE:-}"
set_env WEBAPP_URL "${WEBAPP_URL:-}"
set_env CLOUDFLARED_TUNNEL_TOKEN "${CLOUDFLARED_TUNNEL_TOKEN:-}"

if [ -z "${BOT_TOKEN:-}" ] && [ -t 0 ]; then
  read -rp "Введите BOT_TOKEN (Enter — пропустить): " ans || true
  [ -n "${ans:-}" ] && set_env BOT_TOKEN "$ans"
fi

log "6/7 systemd-сервис…"
SERVICE_USER="$(id -un)"
SERVICE_GROUP="$(id -gn)"
cat > "/etc/systemd/system/${SERVICE}.service" <<EOF
[Unit]
Description=LOPS — Life Ops Bot & Mini App
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${SERVICE_USER}
Group=${SERVICE_GROUP}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=${APP_DIR}/venv/bin/python ${APP_DIR}/main.py
Restart=always
RestartSec=5
TimeoutStopSec=10
KillMode=mixed
StandardOutput=append:${APP_DIR}/logs/lops.log
StandardError=append:${APP_DIR}/logs/lops.log

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE}"
systemctl restart "${SERVICE}"

log "7/7 Проверка…"
sleep 3
if curl -fsS "http://127.0.0.1:8080/health" >/dev/null 2>&1; then
  log "Веб-сервер отвечает: http://127.0.0.1:8080/health"
else
  warn "Веб-сервер пока не отвечает. Смотрите: journalctl -u ${SERVICE} -n 50 --no-pager"
fi

# ------------------- DNS: публичные резолверы вместо DNS роутера -------------------
# DHCP часто отдаёт DNS роутера, который ненадёжно резолвит внешние домены
# (в т.ч. домен Mini App), а per-link DNS перекрывает глобальный (в resolvectl
# видно DNS роутера на wlan0). Поэтому делаем два уровня: (1) глобальный drop-in
# systemd-resolved и (2) oneshot-сервис, который при загрузке ставит публичные
# DNS на интерфейс с маршрутом по умолчанию. Идемпотентно.
if command -v systemctl >/dev/null 2>&1 \
   && systemctl list-unit-files 2>/dev/null | grep -q '^systemd-resolved\.service'; then
  log "Настройка DNS (1.1.1.1/8.8.8.8) вместо DNS роутера…"
  mkdir -p /etc/systemd/resolved.conf.d
  printf '[Resolve]\nDNS=1.1.1.1 8.8.8.8\nFallbackDNS=1.0.0.1 8.8.4.4\n' \
    > /etc/systemd/resolved.conf.d/99-lops-dns.conf

  install -m 0755 "${APP_DIR}/deploy/lops-fix-dns.sh" /usr/local/bin/lops-fix-dns.sh
  install -m 0644 "${APP_DIR}/deploy/lops-dns.service" /etc/systemd/system/lops-dns.service

  systemctl daemon-reload
  systemctl enable lops-dns.service
  systemctl restart systemd-resolved || warn "Не удалось перезапустить systemd-resolved."
  systemctl restart lops-dns.service || warn "Не удалось применить DNS (lops-dns.service)."
fi

# ------------------- Опционально: туннель Cloudflare -------------------
if [ -n "${DOMAIN:-}" ]; then
  log "Настройка именованного туннеля Cloudflare для ${DOMAIN}…"
  if ! command -v cloudflared >/dev/null 2>&1; then
    curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64 \
      -o /usr/local/bin/cloudflared
    chmod +x /usr/local/bin/cloudflared
  fi
  if [ ! -f "$HOME/.cloudflared/cert.pem" ]; then
    warn "Нужен вход в Cloudflare — откроется ссылка для браузера."
    cloudflared tunnel login
  fi
  cloudflared tunnel create lops 2>/dev/null || true
  CRED="$(ls -1 "$HOME"/.cloudflared/*.json 2>/dev/null | head -n1 || true)"
  if [ -n "$CRED" ]; then
    TUNNEL_ID="$(basename "$CRED" .json)"
    cloudflared tunnel route dns lops "$DOMAIN" || true
    mkdir -p /etc/cloudflared
    cat > /etc/cloudflared/config.yml <<EOF
tunnel: ${TUNNEL_ID}
credentials-file: ${CRED}
ingress:
  - hostname: ${DOMAIN}
    service: http://localhost:8080
  - service: http_status:404
EOF
    cloudflared service install || true
    systemctl enable --now cloudflared || true
    set_env WEBAPP_URL "https://${DOMAIN}"
    systemctl restart "${SERVICE}"
    log "Mini App доступен по адресу: https://${DOMAIN}"
  else
    warn "Не удалось определить credentials туннеля — настройте вручную (см. deploy/README.md)."
  fi
else
  warn "DOMAIN не задан — туннель не настроен. Для постоянного адреса см. deploy/README.md."
fi

log "Готово!"
echo
echo "Дальше:"
echo "  1) Проверьте ${APP_DIR}/.env (BOT_TOKEN, ALLOWED_USERS, ADMIN_USER_ID, WEBAPP_URL)."
echo "  2) Логи:    journalctl -u ${SERVICE} -f"
echo "  3) Статус:  systemctl status ${SERVICE}"
echo "  4) Обновление: пуш в main подхватится cron'ом в течение ~5 минут"
echo "     (логи: ${APP_DIR}/logs/auto-update.log и logs/update.log)."
