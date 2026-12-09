# LOPS — деплой на Orange Pi 3 LTS

Инструкция для ARM64 Debian (Trixie) с автозапуском через `systemd` и HTTPS через `cloudflared`.

## Быстрая установка (одной командой)

Скрипт [`deploy/install.sh`](install.sh) сам: ставит пакеты, клонирует/обновляет репозиторий, создаёт venv, устанавливает зависимости, создаёт `.env`, ставит и запускает systemd-сервис `lops` (с автозапуском). Запускать от root.

```bash
# минимально — только приложение (туннель настроите позже):
sudo bash /opt/lops_cli_bot/deploy/install.sh
```

Если репозитория ещё нет на Pi, одной строкой (репозиторий публичный):

```bash
curl -fsSL https://raw.githubusercontent.com/ScrooLL19/lops_cli_bot/main/deploy/install.sh | sudo bash
```

Сразу заполнить `.env` и поднять постоянный туннель Cloudflare (нужен домен в Cloudflare):

```bash
sudo BOT_TOKEN=123456:ABC... ALLOWED_USERS=210754903 ADMIN_USER_ID=210754903 \
     DOMAIN=lops.example.com bash /opt/lops_cli_bot/deploy/install.sh
```

Скрипт идемпотентен — повторный запуск обновляет код и перезапускает сервис.

## 1. Ручная установка (если не используете скрипт)

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git

sudo mkdir -p /opt/lops_cli_bot
sudo chown $USER:$USER /opt/lops_cli_bot
git clone https://github.com/ScrooLL19/lops_cli_bot.git /opt/lops_cli_bot
cd /opt/lops_cli_bot

python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
mkdir -p logs data backups
chmod +x deploy/update.sh
```

## 2. Конфигурация

```bash
cp .env.example .env
nano .env
```

Заполните: `BOT_TOKEN`, `ALLOWED_USERS`, `ADMIN_USER_ID`, `WEBAPP_URL`, `TIMEZONE`.
`APP_DIR=/opt/lops_cli_bot`, `WEB_PORT=8080`, `SELF_UPDATE_ENABLED=true`.

## 3. systemd-сервис

```bash
sudo cp deploy/lops.service /etc/systemd/system/lops.service
sudo nano /etc/systemd/system/lops.service   # при необходимости поправьте User=/Group=
sudo systemctl daemon-reload
sudo systemctl enable --now lops
sudo systemctl status lops
journalctl -u lops -f
```

> Скрипт `install.sh` делает это автоматически и сам подставляет вашего пользователя.

## 4. HTTPS через cloudflared

### Вариант A — постоянный именованный туннель (нужен домен в Cloudflare)

```bash
cloudflared tunnel login
cloudflared tunnel create lops
cloudflared tunnel route dns lops lops.example.com
cp deploy/cloudflared-config.yml /etc/cloudflared/config.yml   # заполните tunnel-id и hostname
cloudflared service install
sudo systemctl enable --now cloudflared
```

В `.env` укажите `WEBAPP_URL=https://lops.example.com` и `sudo systemctl restart lops`.

### Вариант B — временный туннель (только для теста, адрес меняется)

```bash
cloudflared tunnel --url http://localhost:8080
```
Скопируйте выданный `https://<random>.trycloudflare.com` в `WEBAPP_URL` и перезапустите `lops`. Работает, пока открыт терминал; адрес меняется при каждом запуске.

### Вариант C — без домена (стабильный адрес): Tailscale Funnel

```bash
curl -fsSL https://tailscale.com/install.sh | sh
tailscale up
tailscale funnel 8080
```
Даёт постоянный `https://<host>.<tailnet>.ts.net` и работает как сервис.

### Вариант D — без аккаунта и без своего домена: cloudflared Quick Tunnel

Встроенный режим LOPS: адрес `https://<random>.trycloudflare.com` выдаётся
автоматически, аккаунт Cloudflare не нужен. В `.env`:

```ini
QUICK_TUNNEL_ENABLED=true
# QUICK_TUNNEL_PROTOCOL=http2
```

Бинарь `cloudflared` скачивается автоматически при старте (путь — `CLOUDFLARED_PATH`,
по умолчанию `/opt/lops_cli_bot/cloudflared`). Адрес меняется при каждом
перезапуске сервиса, поэтому кнопка меню бота обновляется на лету. `WEBAPP_URL`
при этом не нужен (можно оставить пустым).

При старте LOPS **дожидается**, пока публичный адрес ответит на `/health`
(Cloudflare предупреждает, что туннель «may take some time to be reachable»), и
только потом ставит кнопку меню и шлёт стартовое сообщение — чтобы кнопка не
вела на ещё «мёртвый» адрес.

#### Постоянный адрес (именованный туннель)

Quick Tunnel даёт случайный адрес, который меняется при каждом рестарте. Для
постоянного адреса используйте **именованный туннель** с токеном (аккаунт
Cloudflare, бесплатный план): панель Zero Trust → Networks → Tunnels → Create.
В `.env`:

```ini
QUICK_TUNNEL_ENABLED=true
WEBAPP_URL=https://lops.example.com
CLOUDFLARE_TUNNEL_TOKEN=<токен из панели Zero Trust>
```

Тогда `cloudflared` запускается как `tunnel run --token …`, публичный адрес
берётся из `WEBAPP_URL` и **не меняется** при перезапусках. Токен также можно
передать в `deploy/install.sh` (переменная окружения `CLOUDFLARE_TUNNEL_TOKEN`).

> Этот режим проверено работает в Telegram на Android (в отличие от Tailscale
> Funnel, см. §7). Если раньше использовался Funnel — снимите его: `tailscale funnel reset`.

## 5. Обновление по кнопке

- В `.env`: `SELF_UPDATE_ENABLED=true`, `GIT_REPO_URL=https://github.com/ScrooLL19/lops_cli_bot`, `GIT_BRANCH=main`, `APP_DIR=/opt/lops_cli_bot`.
- В Mini App → «Настройки» → «Проверить обновление» → «Обновить и перезапустить».
- Вручную: `bash /opt/lops_cli_bot/deploy/update.sh`.

## 6. Бэкапы БД

```bash
python scripts/backup_db.py data/lops.db backups
```

Ночной бэкап также отправляется админу в Telegram (см. `core/scheduler.py`).

## 7. Mini App не открывается на телефоне (Android), а на ПК/в браузере — работает

**Симптом:** при открытии Mini App в Telegram на Android — `ERR_CONNECTION_RESET`
(или бесконечная загрузка), при этом на ПК, в браузере и на iOS всё открывается,
бот в чате отвечает.

Это не код приложения (TLS-рукопожатие происходит до запроса страницы), а
особенность **Android WebView + конкретного HTTPS-фронта**. Сначала определите,
как именно опубликован Mini App:

```bash
grep -E '^WEBAPP_URL=' /opt/lops_cli_bot/.env   # какой URL открывает Telegram
tailscale funnel status                          # Tailscale Funnel?
systemctl is-active cloudflared                  # cloudflared?
```

### Вариант A — публикация через Tailscale Funnel (`*.ts.net`)

Известная проблема: Funnel отдаёт TLS-цепочку Tailscale, и **клиенты, не
запускающие Tailscale, могут получать SSL/connection-reset** (см. tailscale/
tailscale#6972). ПК, скорее всего, открывает `.ts.net` **внутри tailnet** (через
MagicDNS) и поэтому работает, а телефон — через публичный Funnel-ingress и падает.

**Решение:**
- **Рекомендуется перейти на cloudflared Quick Tunnel** — встроенный режим LOPS
  (`QUICK_TUNNEL_ENABLED=true`), аккаунт не нужен, URL `trycloudflare.com`
  выдаётся автоматически. См. раздел 4 «Вариант D». Перед этим снимите Funnel:
  `tailscale funnel reset`.
- Либо установить **Tailscale на телефон** и открывать через tailnet.
- Либо поднять прямой HTTPS (Caddy/nginx + Let's Encrypt) при наличии публичного IP.

### Вариант B — публикация через cloudflared (edge Cloudflare)

Тогда причина — несовместимость TLS 1.3 на edge Cloudflare с WebView Telegram для
Android (браузеры/Desktop её не воспроизводят).

**Решение (по приоритету):**
1. **Отключить TLS 1.3 для домена** в Cloudflare:
   Dashboard → SSL/TLS → Edge Certificates → **TLS 1.3 → Off**.
   Заодно проверьте **Minimum TLS Version = 1.2** и **SSL/TLS mode = Full (strict)**.
2. Убедиться, что сертификат отдаётся **с полной цепочкой**.
3. На время диагностики — **DNS only** (серое облако) вместо прокси.

> Если у вас несколько ботов и один на телефоне работает — сравните их тип туннеля
> и TLS/сертификат: у рабочего домена TLS 1.3, вероятно, уже отключён, либо он
> публикуется иначе (cloudflared вместо Funnel).

### Если адрес `*.trycloudflare.com` не резолвится («Could not resolve host»)

Локальный резолвер (systemd-resolved → роутер) может не отдавать A-запись для
поддомена быстрого туннеля, хотя публичный DNS её видит. Проверка в обход кэша:

```bash
curl --doh-url https://1.1.1.1/dns-query -fsS https://<name>.trycloudflare.com/health
```

Если через DoH отвечает `200`, а локально — «Could not resolve host», задайте
надёжные upstream-DNS на устройстве:

```bash
sudo mkdir -p /etc/systemd/resolved.conf.d
printf '[Resolve]\nDNS=1.1.1.1 8.8.8.8\nFallbackDNS=1.0.0.1 8.8.4.4\n' \
  | sudo tee /etc/systemd/resolved.conf.d/99-lops-dns.conf
sudo systemctl restart systemd-resolved
sudo resolvectl flush-caches
```

> `deploy/install.sh` выполняет эти настройки **автоматически**, если используется
> systemd-resolved: создаёт drop-in `/etc/systemd/resolved.conf.d/99-lops-dns.conf`
> и ставит oneshot-сервис `lops-dns.service` (`deploy/lops-dns.service` +
> `deploy/lops-fix-dns.sh`). Сервис при загрузке принудительно выставляет
> `1.1.1.1/8.8.8.8` на интерфейс с маршрутом по умолчанию — это важно, потому что
> **per-link DNS от DHCP (роутера) перекрывает** глобальный `DNS=` из drop-in.
> Проверка: `resolvectl status wlan0 | grep 'DNS Servers'`.

> Важно: на открытие Mini App в Telegram влияет DNS **телефона**, а не Pi. Проблема
> резолвера на Pi сказывается только на самом сервере (prechecks cloudflared,
> собственные запросы приложения).
