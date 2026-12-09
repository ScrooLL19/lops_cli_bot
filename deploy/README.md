# LOPS — деплой на Orange Pi 3 LTS

Инструкция для ARM64 Debian (Trixie) с автозапуском через `systemd` и HTTPS через `cloudflared`.

## 1. Подготовка системы

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git
```

## 2. Получение кода (git-клон — важно для обновления по кнопке)

```bash
sudo mkdir -p /opt/lops_cli_bot
sudo chown $USER:$USER /opt/lops_cli_bot
git clone https://github.com/ScrooLL19/LOPS.git /opt/lops_cli_bot
cd /opt/lops_cli_bot
```

## 3. Виртуальное окружение и зависимости

```bash
python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
```

## 4. Конфигурация

```bash
cp .env.example .env
nano .env   # заполните BOT_TOKEN, ALLOWED_USERS, WEBAPP_URL, ADMIN_USER_ID, APP_DIR
```

`APP_DIR=/opt/lops_cli_bot`, `WEB_PORT=8080`.

## 5. systemd-сервис

```bash
sudo cp deploy/lops.service /etc/systemd/system/lops.service
sudo systemctl daemon-reload
sudo systemctl enable --now lops
sudo systemctl status lops
```

## 6. HTTPS через cloudflared

```bash
cloudflared tunnel login
cloudflared tunnel create lops
cloudflared tunnel route dns lops lops.example.com
cp deploy/cloudflared-config.yml ~/.cloudflared/config.yml   # заполните tunnel-id и hostname
sudo cloudflared service install
sudo systemctl enable --now cloudflared
```

Полученный адрес укажите в `.env` как `WEBAPP_URL=https://lops.example.com` и перезапустите сервис:

```bash
sudo systemctl restart lops
```

## 7. Обновление по кнопке

- В `.env`: `SELF_UPDATE_ENABLED=true`, `GIT_REPO_URL`, `GIT_BRANCH=main`, `APP_DIR=/opt/lops_cli_bot`.
- В Mini App → «Настройки» → «Проверить обновление» → «Обновить и перезапустить».
- Скрипт `deploy/update.sh` делает бэкап БД, `git pull`, `pip install`, рестарт сервиса.

Проверка вручную:

```bash
bash /opt/lops_cli_bot/deploy/update.sh
```

## 8. Бэкапы БД

```bash
python scripts/backup_db.py data/lops.db backups
```

Ночной бэкап также отправляется админу в Telegram (см. `core/scheduler.py`).
