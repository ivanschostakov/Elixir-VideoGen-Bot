import logging
import os
from pathlib import Path
from logging.handlers import RotatingFileHandler

from config import LOG_BACKUP_COUNT, LOG_LEVEL, LOG_MAX_BYTES, LOGS_DIR


NOISY_THIRD_PARTY_LOGGERS = (
    "asyncio",
    "httpcore",
    "httpx",
    "openai",
    "google.auth",
    "google.auth.transport.requests",
    "google.genai",
    "urllib3",
)


class PerLoggerFileHandler(logging.Handler):
    def __init__(self, logs_dir: str | os.PathLike | Path = LOGS_DIR, *, encoding: str = "utf-8"):
        super().__init__()
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.encoding = encoding
        self._handlers: dict[str, RotatingFileHandler] = {}

    def emit(self, record: logging.LogRecord) -> None:
        try:
            name = record.name or "root"
            safe = name.replace("/", "_").replace("\\", "_")
            handler = self._handlers.get(safe)
            if handler is None:
                path = self.logs_dir / f"{safe}.log"
                handler = RotatingFileHandler(path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding=self.encoding)
                handler.setLevel(self.level)  # inherit this handler's level
                handler.setFormatter(self.formatter)
                self._handlers[safe] = handler

            handler.emit(record)
        except Exception:
            self.handleError(record)

    def close(self) -> None:
        for handler in self._handlers.values():
            try: handler.close()
            except Exception: pass
        self._handlers.clear()
        super().close()


def _coerce_log_level(level_name: str | None) -> int:
    candidate = getattr(logging, str(level_name or "").upper(), None)
    return candidate if isinstance(candidate, int) else logging.INFO


def setup_logging(level_name: str = LOG_LEVEL) -> None:
    log_level = _coerce_log_level(level_name)
    root = logging.getLogger()
    root.setLevel(log_level)

    fmt = logging.Formatter(fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    sh = logging.StreamHandler()
    sh.setLevel(log_level)
    sh.setFormatter(fmt)

    ph = PerLoggerFileHandler(LOGS_DIR)
    ph.setLevel(log_level)
    ph.setFormatter(fmt)

    logging.captureWarnings(True)
    root.handlers.clear()
    root.addHandler(sh)
    root.addHandler(ph)

    for logger_name in NOISY_THIRD_PARTY_LOGGERS:
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        "Logging configured: level=%s logs_dir=%s",
        logging.getLevelName(log_level),
        LOGS_DIR,
    )
