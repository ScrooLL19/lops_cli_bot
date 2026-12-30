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
sudo BOT_TOKEN=123456:ABC... ALLOWED_USERS=123456789 ADMIN_USER_ID=123456789 \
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

Заполните: `BOT_TOKEN`, `ALLOWED_USERS`, `ADMIN_USER_ID`, `TIMEZONE`.
`APP_DIR=/opt/lops_cli_bot`, `WEB_PORT=8080`. `WEBAPP_URL` при
`QUICK_TUNNEL_ENABLED=true` оставьте **пустым** (адрес выдаёт туннель; см. §4).
`APP_DIR=/opt/lops_cli_bot`, `WEB_PORT=8080`.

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
> **На действующей плате (`.115`) сервис работает под пользователем `tgbot`** —
> через drop-in `/etc/systemd/system/lops.service.d/tgbot-user.conf` (см. §8).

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

При старте LOPS проверяет готовность туннеля **по внутренним признакам**
(v0.25.1): установленное соединение `cloudflared` с эджем Cloudflare
(порт 7844) + ответ `/health` на `127.0.0.1:<WEB_PORT>`, а затем (v0.25.2)
**ждёт появления адреса в DNS** (`wait_dns_ready`, до ~7 мин): Cloudflare
регистрирует quick-tunnel-поддомен в DNS с задержкой до нескольких минут
после запуска, и кнопка, поставленная раньше, вела в NXDOMAIN
(`ERR_NAME_NOT_RESOLVED`). Только после этого ставятся кнопка меню и
стартовое сообщение (при таймауте DNS — публикуются всё равно, с warning).
Публичная проба адреса с самой платы сознательно **не** делается: ТСПУ
провайдера блокирует `*.trycloudflare.com`, из-за чего она давала ложные
«туннель мёртв» и бесконечную перегенерацию URL (кнопки вели на уже мёртвые
поддомены, `ERR_NAME_NOT_RESOLVED`). Функция `wait_until_ready()` осталась в
модуле (используется тестами и подошла бы для сетей без таких блокировок).

#### Постоянный адрес (именованный туннель)

Quick Tunnel даёт случайный адрес, который меняется при каждом рестарте. Для
постоянного адреса используйте **именованный туннель** с токеном (аккаунт
Cloudflare, бесплатный план): панель Zero Trust → Networks → Tunnels → Create.
В `.env`:

```ini
QUICK_TUNNEL_ENABLED=true
WEBAPP_URL=https://lops.example.com
CLOUDFLARED_TUNNEL_TOKEN=<токен из панели Zero Trust>
```

Тогда `cloudflared` запускается как `tunnel run --token …`, публичный адрес
берётся из `WEBAPP_URL` и **не меняется** при перезапусках. Токен также можно
передать в `deploy/install.sh` (переменная окружения `CLOUDFLARED_TUNNEL_TOKEN`).

> Этот режим проверено работает в Telegram на Android (в отличие от Tailscale
> Funnel, см. §7). Если раньше использовался Funnel — снимите его: `tailscale funnel reset`.

## 5. Обновление

- Вручную: `bash /opt/lops_cli_bot/deploy/update.sh` (бэкап БД → `git pull` → зависимости → рестарт).
- В `.env` нужны `GIT_BRANCH=main` и `APP_DIR=/opt/lops_cli_bot`.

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

## 8. Среда на плате (действующий прод, 2026-12-30)

Деплой-таргент — Orange Pi 3 LTS (`root@192.168.0.115`), плата живёт по своим
правилам (полный контекст — репозиторий проекта «Orange Pi», docs/issues.md
№10–12). Что нужно знать при обновлении:

- **Пользователь сервиса — `tgbot`** (uid 987), а не root/pi: drop-in
  `/etc/systemd/system/lops.service.d/tgbot-user.conf` (`User=tgbot`,
  `Group=tgbot`), всё дерево `/opt/lops_cli_bot` принадлежит `tgbot`
  (включая `cloudflared`-бинарь, `data/lops.db`, `logs/`).
- **Сеть ботов через VPN роутера**: сервис `tgbot-route` (НЕ из этого репо;
  исходники — репозиторий Orange Pi, `scripts/remote/tgbot-route.*`)
  маркирует трафик uid `tgbot` (`0x200`) и гонит его через `wlan0`
  (src `.116`) в VPN роутера (Wi-Fi MAC платы включён в «VPN Merge» на
  TP-Link, релей BLANKVPN **TG-only**). Исключения идут напрямую: DNS и все
  подсети Cloudflare (ipset `tgbot_cf`) — поэтому `cloudflared`/Mini App
  работают без VPN. Сеть платы в целом (`.115`, zapret-шлюз для ТВ) —
  прямой РФ-трафик, VPN её не касается.
  - Следствие: **Telegram-хосты с платы без метки недоступны** (заблокированы
    провайдером). Любые ручные проверки TG — только под `tgbot`:
    `runuser -u tgbot -- curl -4 -so /dev/null -w '%{http_code}' https://api.telegram.org` (ждём 302).
  - Релей пропускает только Telegram: GitHub/пакеты/прочее из-под `tgbot`
    через VPN не пройдут (RST) — обновления (`git pull`, `pip install`)
    ходят от root напрямую и работают.
  - Ловушка egress-тестов: `api.ipify.org` стоит на Cloudflare и под `tgbot`
    попадает в CF-исключение (покажет RU, хотя маршрут через VPN верный).
- **Mini App на постоянном адресе вашего домена** (с v0.25.4): режим
  именованного туннеля — в `.env` заданы `CLOUDFLARED_TUNNEL_TOKEN` (**с D**,
  pydantic-поле `cloudflared_tunnel_token`) и
  `WEBAPP_URL=https://<поддомен.вашдомен.тлд>`; ingress — `/etc/cloudflared/config.yml`
  (`<поддомен> → http://localhost:8080`, `protocol: http2`). Туннели создаются
  `cloudflared tunnel login/create/route dns` (для домена .ru/.рф — без
  верификации аккаунта; делегирование NS — 10–60 мин). **Quick Tunnel — только
  fallback** (если токен пуст, тогда `WEBAPP_URL` держат пустым; MagicDNS
  `*.ts.net` вне tailnet не резолвится → `ERR_NAME_NOT_RESOLVED`).
  Реальные имена туннелей/серверов/бэкапов — в рабочих заметках, не в git.
- **DNS платы статический** (`/etc/resolv.conf`: 77.88.8.8, 1.1.1.1;
  systemd-resolved выключен намеренно) — рекомендации §«не резолвится» про
  resolved drop-in к плате не применяются.
- **git на плате**: `safe.directory /opt/lops_cli_bot` уже добавлен в
  глобальный config root. Перед `update.sh` убедись, что дерево чистое:
  2026-12-30 файлы правились scp поверх клона (горячий фикс v0.25.1) — при
  появлении `M main.py`/`M core/tunnel.py` после пуша сделать
  `git checkout -- main.py core/tunnel.py` (или `reset --hard origin/main`)
  и только потом тянуть.
- Быстрая проверка связки после деплоя: `systemctl is-active lops zapret-yt
  tgbot-route`, TG-проба выше, `/health` локально = 200, `ss -tn | grep -c
  ':7844'` ≥ 1 (cloudflared к эджу), в `logs/lops.log` — «Кнопка меню
  установлена: https://<поддомен>» (в named-режиме ставится сразу при
  старте; для quick — за ~10 с, готовность по внутренним признакам, §4
  Вариант D). Наружная проверка после делегирования NS: `curl -4 -so
  /dev/null -w '%{http_code}' https://<поддомен>/health` = 200.
