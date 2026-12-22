"""Конфигурация приложения через pydantic-settings (.env)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Настройки LOPS. Значения читаются из .env и переменных окружения."""

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --------------------- Telegram ---------------------
    bot_token: str = ""
    allowed_users: str = ""
    admin_user_id: int | None = None

    # --------------------- Web / Mini App ---------------------
    webapp_url: str = ""
    web_host: str = "0.0.0.0"
    web_port: int = 8080

    # --------------------- cloudflared Quick Tunnel ---------------------
    # Публичный HTTPS-адрес Mini App без аккаунта Cloudflare (trycloudflare.com).
    # URL меняется при каждом запуске — бот обновляет кнопку меню на лету.
    quick_tunnel_enabled: bool = False
    quick_tunnel_protocol: str = "http2"
    # IPv4-адреса edge (*.v2.argotunnel.com) доступны напрямую из РФ; h2.cftunnel.com
    # отдаёт только AAAA и через IPv4-канал sing-box недостижим.
    quick_tunnel_edge_ip_version: str = "4"
    cloudflared_path: str = ""  # пусто = BASE_DIR/cloudflared(.exe)
    # Именованный туннель (постоянный адрес): токен Cloudflare Tunnel.
    # Если задан — cloudflared запускается в режиме `tunnel run --token`,
    # а публичный адрес берётся из WEBAPP_URL (не меняется при рестарте).
    cloudflared_tunnel_token: str = ""

    # --------------------- Common ---------------------
    timezone: str = "UTC"
    database_path: str = "data/lops.db"
    log_level: str = "INFO"

    morning_time: str = "10:00"
    evening_time: str = "23:00"
    backup_time: str = "03:00"
    # Слать ночной бэкап БД в чат админу (по умолчанию выключено — бэкап не в чате).
    backup_to_telegram: bool = False

    # --------------------- Обновление (deploy/update.sh) ---------------------
    git_branch: str = "main"
    app_dir: str = "/opt/lops_cli_bot"

    # --------------------- Доступ ---------------------
    access_requests_enabled: bool = True  # принимать заявки на доступ от незнакомцев

    # --------------------- GigaChat Vision ---------------------
    vision_enabled: bool = False
    gigachat_credentials: str = ""  # ключ авторизации = base64(client_id:client_secret)
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-3-Ultra"  # vision-модель (freemium)
    gigachat_base_url: str = "https://api.giga.chat/v1"
    gigachat_timeout: int = 180

    # --------------------- Dev ---------------------
    dev_mode: bool = False

    @field_validator("admin_user_id", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: object) -> object:
        if value in ("", None):
            return None
        return value

    @property
    def allowed_user_ids(self) -> set[int]:
        """Множество числовых Telegram ID из ALLOWED_USERS."""
        ids: set[int] = set()
        for part in self.allowed_users.split(","):
            part = part.strip()
            if part.isdigit():
                ids.add(int(part))
        return ids

    @property
    def allowed_usernames(self) -> set[str]:
        """Множество @username (в нижнем регистре) из ALLOWED_USERS."""
        names: set[str] = set()
        for part in self.allowed_users.split(","):
            part = part.strip().lstrip("@").lower()
            if part and not part.isdigit():
                names.add(part)
        return names

    @property
    def db_path(self) -> Path:
        """Абсолютный путь к файлу БД."""
        path = Path(self.database_path)
        if not path.is_absolute():
            path = BASE_DIR / path
        return path

    @property
    def cloudflared_bin(self) -> Path:
        """Путь к бинарю cloudflared (по умолчанию — в каталоге приложения)."""
        name = "cloudflared.exe" if os.name == "nt" else "cloudflared"
        path = Path(self.cloudflared_path) if self.cloudflared_path else Path(name)
        if not path.is_absolute():
            path = BASE_DIR / path
        return path

    @property
    def admin_id(self) -> int | None:
        """ID администратора (для кнопки обновления): явный или первый из белого списка."""
        if self.admin_user_id is not None:
            return self.admin_user_id
        ids = sorted(self.allowed_user_ids)
        return ids[0] if ids else None

    def is_user_allowed(self, user_id: int, username: str | None = None) -> bool:
        """Проверка доступа по белому списку. Пустой список = доступ всем (dev)."""
        if not self.allowed_users.strip():
            return True
        if user_id in self.allowed_user_ids:
            return True
        if username and username.lower() in self.allowed_usernames:
            return True
        return False


@lru_cache
def get_settings() -> Settings:
    """Кэшированный синглтон настроек."""
    return Settings()
