import contextvars
import json
import logging
import os
import re
import socket
import uuid
from datetime import datetime, timezone
from typing import Any

from prometheus_client import Counter, Gauge, Histogram

# контекстная переменная для сквозного идентификатора запроса
request_id_ctx: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

INSTANCE_ID = os.getenv("INSTANCE_ID") or socket.gethostname()

# регулярные выражения для маскирования секретов в логах (требование 3 лр8)
_SECRET_KV_PATTERN = re.compile(
    r'(?i)(["\']?(?:password|passwd|pwd|secret|secret_key|token|access_token|refresh_token|api_key|authorization)["\']?\s*[:=]\s*["\']?)([^"\'\s,&;\}]+)(["\']?)'
)
_BEARER_PATTERN = re.compile(r"(?i)(Bearer\s+)([A-Za-z0-9\-._~+/]+=*)")
_DSN_CREDS_PATTERN = re.compile(r"(://[^:/\s]+:)([^@/\s]+)(@)")

SENSITIVE_KEYS = {
    "password",
    "passwd",
    "pwd",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "authorization",
}


def redact_secrets(value: Any) -> Any:
    """маскирует пароли, токены и учетные данные в строках и словарях."""
    if isinstance(value, str):
        masked = _DSN_CREDS_PATTERN.sub(r"\1***REDACTED***\3", value)
        masked = _BEARER_PATTERN.sub(r"\1***REDACTED***", masked)
        masked = _SECRET_KV_PATTERN.sub(r"\1***REDACTED***\3", masked)
        return masked
    if isinstance(value, dict):
        result = {}
        for k, v in value.items():
            if str(k).lower() in SENSITIVE_KEYS:
                result[k] = "***REDACTED***"
            else:
                result[k] = redact_secrets(v)
        return result
    if isinstance(value, (list, tuple)):
        return [redact_secrets(item) for item in value]
    return value


class SecretMaskingFilter(logging.Filter):
    """фильтр логов, исключающий запись секретов в журнал."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = redact_secrets(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(redact_secrets(a) for a in record.args)
        return True


class JsonFormatter(logging.Formatter):
    """форматтер структурированных json-журналов приложения (требования 1-3 лр8)."""

    def format(self, record: logging.LogRecord) -> str:
        req_id = getattr(record, "request_id", None) or request_id_ctx.get("-")
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event_type": getattr(record, "event_type", "application"),
            "path": getattr(record, "path", "-"),
            "method": getattr(record, "method", "-"),
            "result": getattr(record, "result", "ok" if record.levelno < logging.ERROR else "error"),
            "status_code": getattr(record, "status_code", None),
            "request_id": req_id,
            "duration_ms": getattr(record, "duration_ms", None),
            "instance": INSTANCE_ID,
            "message": redact_secrets(record.getMessage()),
        }
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level_name: str = "INFO") -> logging.Logger:
    """настраивает структурированное json-логирование с фильтрацией секретов."""
    level = getattr(logging, level_name.upper(), logging.INFO)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    handler = logging.StreamHandler()
    handler.setLevel(level)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SecretMaskingFilter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    app_logger = logging.getLogger("warehouse")
    app_logger.setLevel(level)
    return app_logger


def generate_request_id(header_value: str | None = None) -> str:
    """возвращает переданный или новый уникальный идентификатор запроса."""
    if header_value and header_value.strip():
        return header_value.strip()[:64]
    return uuid.uuid4().hex[:16]


# метрики prometheus (требование 4 лр8)
HTTP_REQUESTS_TOTAL = Counter(
    "warehouse_http_requests_total",
    "общее количество http-запросов",
    ["method", "path", "status_code"],
)

HTTP_ERRORS_TOTAL = Counter(
    "warehouse_http_errors_total",
    "количество ошибочных http-ответов (4xx и 5xx)",
    ["method", "path", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "warehouse_http_request_duration_seconds",
    "время обработки http-запросов в секундах",
    ["method", "path"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

APP_UP = Gauge(
    "warehouse_app_up",
    "состояние доступности приложения (1 - работает, 0 - остановлено)",
)

DB_CONNECTED = Gauge(
    "warehouse_db_connected",
    "состояние подключения к postgresql (1 - подключено, 0 - недоступно)",
)

STOCK_OPERATIONS_TOTAL = Counter(
    "warehouse_stock_operations_total",
    "предметная метрика: количество складских операций прихода и расхода",
    ["operation", "result"],
)
