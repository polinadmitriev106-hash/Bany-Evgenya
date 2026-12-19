"""Настройки приложения. Все значения читаются из .env (или переменных окружения)."""

import ipaddress
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Корень проекта (папка, где лежит README.md)
ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_FONT = ROOT_DIR / "app" / "assets" / "fonts" / "DejaVuSans-Bold.ttf"

LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "0.0.0.0", "::1"}


def is_public_host(host: str) -> bool:
    """Домен или внешний IP. Ссылку на localhost и на сетевой адрес клиенту давать нельзя."""
    host = host.lower()
    if host in LOCAL_HOSTS:
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return "." in host  # домен, а не имя машины в локальной сети


@dataclass(frozen=True)
class Package:
    """Пакет кредитов для покупки. Меняйте список PACKAGES ниже как удобно."""

    code: str
    title: str
    credits: int
    price_rub: int

    @property
    def amount_kopecks(self) -> int:
        # Telegram принимает сумму в копейках
        return self.price_rub * 100


PACKAGES: list[Package] = [
    Package("p5", "5 кредитов", 5, 149),
    Package("p20", "20 кредитов", 20, 449),
    Package("p50", "50 кредитов", 50, 899),
]


def get_package(code: str) -> Package | None:
    return next((p for p in PACKAGES if p.code == code), None)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Telegram
    BOT_TOKEN: str = ""
    BOT_USERNAME: str = ""
    ADMIN_TG_IDS: str = ""
    # Прокси для Telegram, если прямой доступ закрыт: http://127.0.0.1:10809 или socks5://...
    # Пусто = берём HTTPS_PROXY / HTTP_PROXY из окружения (так же, как httpx и браузер).
    BOT_PROXY: str = ""
    # Проверять маршрут самому: сначала напрямую, потом через прокси (app/bot/netprobe.py).
    # Выключить стоит только в тестах: иначе каждый запуск бота ходит в сеть.
    BOT_AUTO_ROUTE: bool = True
    # Внутреннее: заполняет выбор маршрута, когда прямой путь оказался рабочим.
    BOT_NO_PROXY: bool = False

    # Сайт: название, контакты, подвал (меняйте здесь, шаблоны берут значения отсюда)
    SITE_NAME: str = "Евгений. Отделка парных"
    SITE_PHONE: str = "+7 (912) 633-63-19"
    SITE_CITY: str = "Верхняя Пышма, Свердловская область"
    SITE_UPDATED: str = ""  # пусто = дата обновления подставляется текущая
    # WhatsApp в международном виде без плюса, например 79126336319.
    # Пусто = кнопки WhatsApp на сайте нет (не ставим ссылку на несуществующий аккаунт).
    SITE_WHATSAPP: str = ""

    # Заявки с сайта: кому присылать. Пусто = админам из ADMIN_TG_IDS
    LEADS_TG_IDS: str = ""

    # Аналитика и превью для соцсетей
    GA_MEASUREMENT_ID: str = ""  # G-XXXXXXXXXX из Google Analytics 4. Пусто = счётчика нет
    OG_IMAGE_PATH: str = "/static/og.jpg"  # картинка 1200×630 для превью в соцсетях
    SITE_URL: str = ""  # публичный адрес для canonical и og:url. Пусто = берём BASE_URL

    # Хранение
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/app.db"
    MEDIA_DIR: Path = Path("./data/media")
    MEDIA_TTL_DAYS: int = 14

    # Резервные копии базы заявок. Копии кладём ВНЕ папки проекта: заявки клиентов — это
    # телефоны, и папку проекта легко скопировать или отдать целиком, вместе с копиями
    BACKUP_DIR: Path = Path.home() / "BanyaBackups"
    BACKUP_KEEP: int = 30  # сколько последних копий хранить
    BACKUP_MIN_AGE_HOURS: int = 20  # если свежая копия моложе, новую не делаем
    # Второе место копий: другой диск или внешний носитель. Пусто = копия только в BACKUP_DIR
    BACKUP_DIR_2: str = ""
    # Пароль для шифрования копий. Пусто = копии лежат открытыми. Забыли пароль — копии
    # не восстановить: храните его отдельно от компьютера
    BACKUP_PASSWORD: str = ""

    # Что запускать
    RUN_BOT: bool = True
    RUN_WEB: bool = True
    WEB_HOST: str = "0.0.0.0"
    WEB_PORT: int = 8000
    BASE_URL: str = "http://localhost:8000"
    SECRET_KEY: str = ""
    ADMIN_TOKEN: str = ""
    # Второй фактор админки: секрет для приложения-аутентификатора. Пусто = вход по одному токену
    ADMIN_TOTP_SECRET: str = ""

    # Видео
    VIDEO_PROVIDER: str = "demo"
    FFMPEG_PATH: str = "ffmpeg"
    FONT_PATH: Path = DEFAULT_FONT
    PHOTO_SECONDS: float = 3.0
    TRANSITION_SEC: float = 0.6
    VIDEO_FPS: int = 30
    MIN_PHOTOS: int = 1
    MAX_PHOTOS: int = 10
    MAX_PHOTO_MB: int = 15
    RENDER_TIMEOUT_SEC: int = 300
    MAX_PARALLEL_JOBS: int = 1
    WATERMARK_TEXT: str = "сделано в ФотоРолик"
    END_CARD_TEXT: str = ""

    # Демо-страница /demo: ролик из фото прямо на сайте, без Telegram (для показа, не для клиентов)
    DEMO_MODE: bool = False
    DEMO_MAX_PHOTOS: int = 5
    DEMO_TTL_MINUTES: int = 60

    # Ограничение частоты: скрипт со сменой номера заливал бы базу и слал мастеру уведомления
    ORDER_LIMIT: int = 5  # заявок с одного адреса за окно
    ORDER_WINDOW_MIN: int = 10
    DEMO_LIMIT: int = 5  # запусков демо-монтажа с одного адреса за окно
    DEMO_WINDOW_MIN: int = 10
    # За своим прокси (nginx) адрес посетителя приходит в X-Forwarded-For: без этого все
    # посетители считались бы одним адресом прокси и лимит стал бы общим на весь сайт.
    # Включать только за своим прокси: снаружи этот заголовок подделывает кто угодно.
    TRUST_PROXY: bool = False

    # Replicate (платно, по умолчанию выключено)
    REPLICATE_API_TOKEN: str = ""
    REPLICATE_MODEL: str = ""
    REPLICATE_INPUT_KEY: str = "image"
    AI_MAX_PHOTOS: int = 4
    AI_TIMEOUT_SEC: int = 600

    # Баланс и оплата
    FREE_GENERATIONS: int = 3
    COST_DEMO: int = 1
    COST_AI: int = 5
    PAYMENT_MODE: str = "off"
    PAYMENT_PROVIDER_TOKEN: str = ""

    # LLM
    LLM_PROVIDER: str = "mock"
    LLM_TIMEOUT_SEC: float = 30
    ANTHROPIC_API_KEY: str = ""
    ANTHROPIC_MODEL: str = "claude-haiku-4-5"
    # Пусто = api.anthropic.com. Заполняется, если работаем через свой шлюз или прокси.
    ANTHROPIC_BASE_URL: str = ""
    GIGACHAT_AUTH_KEY: str = ""
    GIGACHAT_SCOPE: str = "GIGACHAT_API_PERS"
    GIGACHAT_MODEL: str = "GigaChat"
    GIGACHAT_VERIFY_SSL: bool = True
    OPENAI_COMPAT_BASE_URL: str = ""
    OPENAI_COMPAT_API_KEY: str = ""
    OPENAI_COMPAT_MODEL: str = ""
    # Для «думающих» моделей (Gemini 3.x): low/medium/high. Пусто = как решит модель.
    OPENAI_COMPAT_REASONING: str = ""

    # Автоматизация
    WEBHOOK_URL: str = ""
    WEBHOOK_SECRET: str = ""

    LOG_LEVEL: str = "INFO"

    @field_validator("FONT_PATH", mode="before")
    @classmethod
    def _font_default(cls, value):
        # пустая строка в .env = встроенный шрифт DejaVu
        return value or DEFAULT_FONT

    @property
    def admin_ids(self) -> set[int]:
        return {int(x) for x in self.ADMIN_TG_IDS.replace(" ", "").split(",") if x.strip().isdigit()}

    @property
    def lead_ids(self) -> set[int]:
        """Кому присылать заявки с сайта. Если LEADS_TG_IDS пуст, берём админов."""
        raw = self.LEADS_TG_IDS or self.ADMIN_TG_IDS
        return {int(x) for x in raw.replace(" ", "").split(",") if x.strip().isdigit()}

    @property
    def bot_proxy(self) -> str:
        """Прокси для Telegram: сначала BOT_PROXY, потом HTTPS_PROXY/HTTP_PROXY из окружения.

        aiogram работает на aiohttp и системный прокси сам не подхватывает — без этой
        настройки бот не достучится до api.telegram.org там, где нужен прокси/VPN.
        Пустая строка = ходим напрямую: так бывает, когда маршрут выбрала netprobe.
        """
        if self.BOT_NO_PROXY:
            return ""
        if self.BOT_PROXY.strip():
            return self.BOT_PROXY.strip()
        return os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY") or ""

    @property
    def site_url(self) -> str:
        """Публичный адрес без хвостового слэша — для canonical, og:url и robots.txt."""
        return (self.SITE_URL or self.BASE_URL).rstrip("/")

    @property
    def site_is_public(self) -> bool:
        """Есть ли у сайта настоящий адрес для клиента.

        Пока сайт не опубликован (BASE_URL = http://localhost:8000), бот не даёт ссылку:
        вместо неё зовёт в заявку или к мастеру. Иначе клиент получал бы адрес своей же машины.
        Смотрят на это калькулятор и кабинет в app/bot/handlers/.
        """
        return is_public_host(urlparse(self.site_url).hostname or "")

    @property
    def phone_href(self) -> str:
        """«+7 (912) 633-63-19» -> «+79126336319» для ссылки tel:."""
        digits = "".join(ch for ch in self.SITE_PHONE if ch.isdigit())
        return f"+{digits}" if digits else self.SITE_PHONE

    @property
    def payments_enabled(self) -> bool:
        return self.PAYMENT_MODE == "provider" and bool(self.PAYMENT_PROVIDER_TOKEN)

    @property
    def is_https(self) -> bool:
        return self.BASE_URL.startswith("https://")

    @property
    def jobs_dir(self) -> Path:
        return Path(self.MEDIA_DIR) / "jobs"

    @property
    def backup_dir(self) -> Path:
        """Папка резервных копий. «~» в BACKUP_DIR раскрывается в домашнюю папку владельца."""
        return Path(self.BACKUP_DIR).expanduser()

    @property
    def backup_dir_2(self) -> Path | None:
        """Второе место копий (другой диск или внешний носитель). Пусто — значит его нет."""
        value = self.BACKUP_DIR_2.strip()
        return Path(value).expanduser() if value else None

    def secrets_list(self) -> list[str]:
        """Все секреты, чтобы вырезать их из текстов ошибок."""
        values = [
            self.BOT_TOKEN, self.REPLICATE_API_TOKEN, self.ANTHROPIC_API_KEY,
            self.GIGACHAT_AUTH_KEY, self.OPENAI_COMPAT_API_KEY, self.PAYMENT_PROVIDER_TOKEN,
            self.SECRET_KEY, self.ADMIN_TOKEN, self.ADMIN_TOTP_SECRET, self.WEBHOOK_SECRET,
        ]
        return [v for v in values if v and len(v) >= 6]


@lru_cache
def get_settings() -> Settings:
    return Settings()
