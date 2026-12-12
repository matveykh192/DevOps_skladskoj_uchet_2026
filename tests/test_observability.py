import json
import logging

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.observability import (
    JsonFormatter,
    SecretMaskingFilter,
    redact_secrets,
    request_id_ctx,
)


@pytest.mark.unit
def test_json_formatter_includes_required_fields():
    """проверяем наличие всех обязательных полей в структурированном json-логе."""
    formatter = JsonFormatter()
    token = request_id_ctx.set("req-test-1234")
    try:
        record = logging.LogRecord(
            name="warehouse.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="тестовое событие %s",
            args=("ok",),
            exc_info=None,
        )
        record.event_type = "http_request"
        record.path = "/materials/"
        record.method = "GET"
        record.status_code = 200
        record.result = "success"
        record.duration_ms = 12.5

        raw = formatter.format(record)
        data = json.loads(raw)

        assert "timestamp" in data
        assert data["level"] == "INFO"
        assert data["event_type"] == "http_request"
        assert data["path"] == "/materials/"
        assert data["method"] == "GET"
        assert data["status_code"] == 200
        assert data["result"] == "success"
        assert data["request_id"] == "req-test-1234"
        assert data["duration_ms"] == 12.5
        assert "instance" in data
        assert data["message"] == "тестовое событие ok"
    finally:
        request_id_ctx.reset(token)


@pytest.mark.unit
def test_secret_masking_filter_redacts_secrets():
    """проверяем, что пароли, токены и dsn-строки маскируются и не попадают в журнал."""
    secret_filter = SecretMaskingFilter()
    formatter = JsonFormatter()

    record = logging.LogRecord(
        name="warehouse.auth",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="ошибка подключения: password=my_super_pass_123 Authorization=Bearer eyJhbGciOiJIUzI1NiJ9 dsn=postgresql+asyncpg://user:db_pass_99@db:5432/app",
        args=(),
        exc_info=None,
    )
    secret_filter.filter(record)
    formatted = formatter.format(record)

    assert "my_super_pass_123" not in formatted
    assert "eyJhbGciOiJIUzI1NiJ9" not in formatted
    assert "db_pass_99" not in formatted
    assert "***REDACTED***" in formatted

    masked_dict = redact_secrets({"username": "admin", "password": "secret_value", "token": "jwt_abc"})
    assert masked_dict["username"] == "admin"
    assert masked_dict["password"] == "***REDACTED***"
    assert masked_dict["token"] == "***REDACTED***"


@pytest.mark.unit
async def test_metrics_and_request_id_headers():
    """проверяем отдачу метрик prometheus (/metrics) и сквозного заголовка x-request-id."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        ver_resp = await client.get("/version", headers={"X-Request-ID": "trace-lab8-001"})
        assert ver_resp.status_code == 200
        assert ver_resp.headers.get("X-Request-ID") == "trace-lab8-001"

        metrics_resp = await client.get("/metrics")
        assert metrics_resp.status_code == 200
        body = metrics_resp.text
        assert "warehouse_http_requests_total" in body
        assert "warehouse_http_request_duration_seconds" in body
        assert "warehouse_app_up" in body
        assert "warehouse_db_connected" in body
        assert "warehouse_stock_operations_total" in body
