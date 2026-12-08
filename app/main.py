import os
import time
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app.config import settings
from app.database import engine
from app.observability import (
    APP_UP,
    DB_CONNECTED,
    HTTP_ERRORS_TOTAL,
    HTTP_REQUEST_DURATION_SECONDS,
    HTTP_REQUESTS_TOTAL,
    INSTANCE_ID,
    generate_request_id,
    request_id_ctx,
    setup_logging,
)
from app.routers import materials, suppliers, auth, receipts, issues, frontend


logger = setup_logging(os.getenv("LOG_LEVEL", "INFO"))

BASE_DIR = Path(__file__).resolve().parent.parent

app = FastAPI(title="Складской учёт", description="API для управления складом", version="0.1.0")


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    """собирает метрики prometheus и пишет структурированный журнал для каждого запроса."""
    req_id = generate_request_id(request.headers.get("X-Request-ID"))
    token = request_id_ctx.set(req_id)
    start = time.perf_counter()
    path = request.url.path
    method = request.method
    status_code = 500

    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Instance-Id"] = INSTANCE_ID
        response.headers["X-Request-ID"] = req_id
        return response
    finally:
        duration_sec = time.perf_counter() - start
        duration_ms = round(duration_sec * 1000, 2)

        # исключаем сам /metrics из шумовой статистики http-запросов
        if path != "/metrics":
            HTTP_REQUESTS_TOTAL.labels(method=method, path=path, status_code=str(status_code)).inc()
            HTTP_REQUEST_DURATION_SECONDS.labels(method=method, path=path).observe(duration_sec)
            if status_code >= 400:
                HTTP_ERRORS_TOTAL.labels(method=method, path=path, status_code=str(status_code)).inc()

            result_label = "success" if status_code < 400 else "error"
            logger.info(
                "обработан http-запрос %s %s -> %s (%s ms)",
                method,
                path,
                status_code,
                duration_ms,
                extra={
                    "event_type": "http_request",
                    "path": path,
                    "method": method,
                    "status_code": status_code,
                    "result": result_label,
                    "request_id": req_id,
                    "duration_ms": duration_ms,
                },
            )
        request_id_ctx.reset(token)


app.mount("/static", StaticFiles(directory=BASE_DIR / "frontend" / "static"), name="static")


app.include_router(auth.router)
app.include_router(materials.router)
app.include_router(suppliers.router)
app.include_router(receipts.router)
app.include_router(issues.router)
app.include_router(frontend.router)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """обработка ошибок валидации (422) — собираем все поля в одно сообщение."""
    errors = []
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", []))
        msg = err.get("msg", "некорректное значение")
        errors.append(f"{loc}: {msg}")

    detail = "Ошибка валидации данных: " + "; ".join(errors) if errors else "Ошибка валидации данных"
    logger.warning(
        "[422] %s %s — %s",
        request.method,
        request.url.path,
        detail,
        extra={
            "event_type": "validation_error",
            "path": request.url.path,
            "method": request.method,
            "status_code": 422,
            "result": "error",
        },
    )

    return JSONResponse(status_code=422, content={"detail": detail, "errors": exc.errors()})


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """единый формат для HTTPException (400/401/404/...)."""
    logger.info(
        "[%s] %s %s — %s",
        exc.status_code,
        request.method,
        request.url.path,
        exc.detail,
        extra={
            "event_type": "http_error",
            "path": request.url.path,
            "method": request.method,
            "status_code": exc.status_code,
            "result": "error",
        },
    )
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """ловим всё, что не поймали — 500 с понятным сообщением."""
    logger.exception(
        "[500] %s %s — необработанная ошибка: %s",
        request.method,
        request.url.path,
        exc,
        extra={
            "event_type": "unhandled_error",
            "path": request.url.path,
            "method": request.method,
            "status_code": 500,
            "result": "error",
        },
    )
    return JSONResponse(status_code=500, content={"detail": "Внутренняя ошибка сервера"})


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    openapi_schema["components"]["securitySchemes"] = {
        "OAuth2PasswordBearer": {"type": "oauth2", "flows": {"password": {"tokenUrl": "/auth/login", "scopes": {}}}}
    }
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


@app.get("/health", tags=["System"])
async def health_check():
    """
    служебный адрес проверки работоспособности.
    проверяет и само приложение, и подключение к бд.
    """
    db_status = "unknown"
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        db_status = "connected"
    except Exception as e:
        logger.error(
            "Health-check: БД недоступна — %s",
            e,
            extra={"event_type": "health_check", "path": "/health", "method": "GET", "result": "error"},
        )
        db_status = "disconnected"

    ok = db_status == "connected"
    DB_CONNECTED.set(1 if ok else 0)
    APP_UP.set(1)

    return JSONResponse(
        status_code=200 if ok else 503,
        content={
            "status": "healthy" if ok else "unhealthy",
            "database": db_status,
            "version": os.getenv("APP_VERSION", app.version),
            "commit_sha": os.getenv("COMMIT_SHA", "unknown"),
            "instance": INSTANCE_ID,
        },
    )


@app.get("/version", tags=["System"])
async def version_check():
    """
    служебный адрес для проверки работающей версии релиза (лр6).
    возвращает текущую версию, commit sha, тип окружения и id экземпляра.
    """
    return {
        "status": "ok",
        "version": os.getenv("APP_VERSION", app.version),
        "commit_sha": os.getenv("COMMIT_SHA", "unknown"),
        "environment": os.getenv("APP_ENV", "production"),
        "instance": INSTANCE_ID,
    }


@app.get("/metrics", tags=["System"])
async def metrics():
    """эндпоинт метрик в формате prometheus (лр8)."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.on_event("startup")
async def startup_event():
    APP_UP.set(1)
    logger.info(
        "приложение запускается: version=%s instance=%s db_host=%s db_name=%s secret_configured=%s",
        app.version,
        INSTANCE_ID,
        settings.DB_HOST,
        settings.DB_NAME,
        bool(settings.SECRET_KEY),
        extra={"event_type": "app_lifecycle", "path": "/startup", "result": "started"},
    )


@app.on_event("shutdown")
async def shutdown_event():
    APP_UP.set(0)
    logger.info(
        "приложение завершает работу (graceful shutdown)",
        extra={"event_type": "app_lifecycle", "path": "/shutdown", "result": "stopped"},
    )
    await engine.dispose()
    logger.info(
        "пул соединений с бд закрыт",
        extra={"event_type": "app_lifecycle", "path": "/shutdown", "result": "stopped"},
    )
