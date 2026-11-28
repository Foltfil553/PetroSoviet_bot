"""Загрузка конфигурации из .env."""
import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
PROXY_URL = os.getenv("PROXY_URL", "").strip()
ADMIN_CONTACT_URL = os.getenv("ADMIN_CONTACT_URL", "").strip()

PHOTOGRAPHER_CHAT_ID = int(os.getenv("PHOTOGRAPHER_CHAT_ID", "0") or 0)
MODERATORS_CHAT_ID = int(os.getenv("MODERATORS_CHAT_ID", "0") or 0)
ORGANIZERS_CHAT_ID = int(os.getenv("ORGANIZERS_CHAT_ID", "0") or 0)
ADMIN_LOG_CHAT_ID = int(os.getenv("ADMIN_LOG_CHAT_ID", "0") or 0)


def _ids(name: str) -> set[int]:
    raw = os.getenv(name, "")
    return {int(x.strip()) for x in raw.split(",") if x.strip().lstrip("-").isdigit()}


ADMIN_IDS: set[int] = _ids("ADMIN_IDS")
PHOTOGRAPHER_IDS: set[int] = _ids("PHOTOGRAPHER_IDS")


def _bool(name: str, default: bool = True) -> bool:
    return os.getenv(name, "true" if default else "false").lower() in (
        "1", "true", "yes", "on",
    )


# Видимость полей анкеты
ASK_NAME: bool = _bool("ASK_NAME", True)
ASK_AGE: bool = _bool("ASK_AGE", True)
ASK_CITY: bool = _bool("ASK_CITY", True)
ASK_LINKS: bool = _bool("ASK_LINKS", True)
ASK_DESCRIPTION: bool = _bool("ASK_DESCRIPTION", True)

# Уведомления
NOTIFY_PHOTOGRAPHER_APPROVED: bool = _bool("NOTIFY_PHOTOGRAPHER_APPROVED", True)
NOTIFY_PHOTOGRAPHER_REJECTED: bool = _bool("NOTIFY_PHOTOGRAPHER_REJECTED", True)
NOTIFY_RESULTS: bool = _bool("NOTIFY_RESULTS", True)

ALLOWED_LINK_DOMAINS: list[str] = [
    d.strip().lower()
    for d in os.getenv("ALLOWED_LINK_DOMAINS", "").split(",")
    if d.strip()
]

DB_PATH: str = os.getenv("DB_PATH", "contest.db")

MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_DESCRIPTION_LEN = 500
MIN_AGE = 18
MAX_AGE = 100
MAX_PHOTO_FILES = 3