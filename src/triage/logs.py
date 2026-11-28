"""Structured logging: one JSON object per line (or readable text), to stderr.

    log_event(log, logging.INFO, "node_completed", node="classify", latency_ms=812)
    -> {"ts": "...", "level": "INFO", "logger": "triage.graph.audit",
        "event": "node_completed", "node": "classify", "latency_ms": 812}

Call `configure_logging()` once at each entry point (CLIs, Streamlit, eval script).
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any, Literal

LogFormat = Literal["json", "text"]
_FIELDS = "fields"


def log_event(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    """Log `event` with key/value `fields` (kept as structured data by the JSON formatter)."""
    logger.log(level, event, extra={_FIELDS: fields})


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            **getattr(record, _FIELDS, {}),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = " ".join(f"{k}={v}" for k, v in getattr(record, _FIELDS, {}).items())
        line = f"{self.formatTime(record, '%H:%M:%S')} {record.levelname:<7} {record.name} "
        line += f"{record.getMessage()} {fields}".rstrip()
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def configure_logging(level: str = "INFO", fmt: LogFormat = "json") -> None:
    """Send `triage.*` loggers to stderr in `fmt`; idempotent (safe on Streamlit reruns)."""
    logger = logging.getLogger("triage")
    logger.setLevel(level.upper())
    logger.propagate = False
    handler = next((h for h in logger.handlers if getattr(h, "_triage", False)), None)
    if handler is None:
        handler = logging.StreamHandler(sys.stderr)
        handler._triage = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())


def configure_from_settings() -> None:
    from triage.config import get_settings

    s = get_settings()
    configure_logging(s.log_level, s.log_format)
