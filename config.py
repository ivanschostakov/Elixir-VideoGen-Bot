from os import getenv
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


def _env(name: str) -> str | None:
    value = getenv(name)
    if value is None: return None
    stripped = value.strip()
    return stripped or None


def _int_env(name: str, default: int) -> int:
    raw_value = _env(name)
    if raw_value is None: return default
    try: return int(raw_value)
    except ValueError as exc: raise RuntimeError(f"`{name}` must be an integer, got `{raw_value}`.") from exc


def _parse_admin_tg_ids(raw_value: str | None) -> list[int]:
    if not raw_value: return []
    admin_ids: list[int] = []
    for item in raw_value.split(","):
        value = item.strip()
        if not value: continue
        try: admin_ids.append(int(value))
        except ValueError as exc: raise RuntimeError("`ADMIN_TG_IDS` must be a comma-separated list of Telegram numeric IDs.") from exc
    return admin_ids


#   CREDENTIALS
TELEGRAM_BOT_TOKEN = _env("TELEGRAM_BOT_TOKEN")
TELEGRAM_PROXY_URL = (
    _env("TELEGRAM_PROXY_URL")
    or _env("TELEGRAM_PROXY")
    or _env("HTTPS_PROXY")
    or _env("HTTP_PROXY")
    or _env("ALL_PROXY")
    or _env("https_proxy")
    or _env("http_proxy")
    or _env("all_proxy")
)
ADMIN_TG_IDS = _parse_admin_tg_ids(_env("ADMIN_TG_IDS"))

OPENAI_API_KEY = _env("OPENAI_API_KEY")
GEMINI_API_KEY = _env("GEMINI_API_KEY")
VECTOR_STORE_ID = _env("VECTOR_STORE_ID")

GOOGLE_APPLICATION_CREDENTIALS = _env("GOOGLE_APPLICATION_CREDENTIALS")
GOOGLE_CLOUD_LOCATION = _env("GOOGLE_CLOUD_LOCATION")
GOOGLE_CLOUD_PROJECT_ID = _env("GOOGLE_CLOUD_PROJECT_ID")

POSTGRES_DB = _env("POSTGRES_DB")
POSTGRES_USER = _env("POSTGRES_USER")
POSTGRES_PORT = _int_env("POSTGRES_PORT", 5432)
POSTGRES_HOST = _env("POSTGRES_HOST")
POSTGRES_PASSWORD = _env("POSTGRES_PASSWORD")

SYNC_DB_URL = f"postgresql+psycopg2://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
ASYNC_DB_URL = f"postgresql+asyncpg://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"

#   DIRECTORIES
WORKING_DIR = Path(__file__).parent
MEDIA_DIR = WORKING_DIR / "media"
PERSONAGES_MEDIA_DIR = MEDIA_DIR / "personages"
VIDEOS_MEDIA_DIR = MEDIA_DIR / "videos"
AUDIO_MEDIA_DIR = MEDIA_DIR / "audio"
PRODUCTIONS_MEDIA_DIR = MEDIA_DIR / "productions"
LOGS_DIR = WORKING_DIR / "logs"
for path in (MEDIA_DIR, PERSONAGES_MEDIA_DIR, VIDEOS_MEDIA_DIR, AUDIO_MEDIA_DIR, PRODUCTIONS_MEDIA_DIR, LOGS_DIR): path.mkdir(parents=True, exist_ok=True)

LOG_LEVEL = _env("LOG_LEVEL") or "INFO"
LOG_LEVEL = LOG_LEVEL.upper()
LOG_MAX_BYTES = _int_env("LOG_MAX_BYTES", 10 * 1024 * 1024)
LOG_BACKUP_COUNT = _int_env("LOG_BACKUP_COUNT", 5)
VEO_OPERATION_TIMEOUT_SECONDS = _int_env("VEO_OPERATION_TIMEOUT_SECONDS", 60 * 60)
PRODUCTION_ARTIFACT_RETENTION_DAYS = _int_env("PRODUCTION_ARTIFACT_RETENTION_DAYS", 3)
PRODUCTION_RETENTION_CLEANUP_INTERVAL_SECONDS = _int_env("PRODUCTION_RETENTION_CLEANUP_INTERVAL_SECONDS", 60 * 60)

SCREENWRITER_INSTRUCTIONS_PATH = WORKING_DIR / "src" / "screenwriter" / "instructions.txt"

UFA_TZ = ZoneInfo("Asia/Yekaterinburg")
DATETIME_FORMAT = "%d.%m.%Y %H:%M"
TELEGRAM_SAFE_UPLOAD_BYTES = 45 * 1024 * 1024


def validate_runtime_config() -> None:
    required_values = {
        "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
        "OPENAI_API_KEY": OPENAI_API_KEY,
        "GOOGLE_CLOUD_PROJECT_ID": GOOGLE_CLOUD_PROJECT_ID,
        "GOOGLE_CLOUD_LOCATION": GOOGLE_CLOUD_LOCATION,
        "POSTGRES_DB": POSTGRES_DB,
        "POSTGRES_USER": POSTGRES_USER,
        "POSTGRES_HOST": POSTGRES_HOST,
        "POSTGRES_PASSWORD": POSTGRES_PASSWORD,
    }
    missing = [name for name, value in required_values.items() if not value]
    if not ADMIN_TG_IDS: missing.append("ADMIN_TG_IDS")
    if missing: raise RuntimeError(f"Missing required environment variables for production startup: {', '.join(sorted(missing))}.")

    if GOOGLE_APPLICATION_CREDENTIALS:
        credentials_path = Path(GOOGLE_APPLICATION_CREDENTIALS).expanduser()
        if not credentials_path.exists(): raise RuntimeError(f"`GOOGLE_APPLICATION_CREDENTIALS` points to a missing file: {credentials_path}")
