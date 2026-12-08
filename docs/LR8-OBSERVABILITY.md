# Наблюдаемость, диагностика и итоговый процесс (Лабораторная работа №8)

## 1. Архитектура наблюдаемости

В рамках ЛР8 реализованы все три столпа наблюдаемости (логирование, метрики, визуализация и алертинг):

1. **Структурированное JSON-логирование (`app/observability.py`):**
   - Каждая запись выводится в формате JSON в `stdout` с полями: `timestamp`, `level`, `logger`, `event_type`, `path`, `method`, `result`, `status_code`, `request_id`, `duration_ms`, `instance`, `message`.
   - Сквозной `X-Request-ID` передается через `contextvars` и возвращается клиенту в заголовке ответа.
   - Фильтр `SecretMaskingFilter` и функция `redact_secrets()` автоматически маскируют пароли, JWT-токены (`Bearer ...`), `SECRET_KEY` и пароли в `DATABASE_URL` строкой `***REDACTED***`.

2. **Метрики Prometheus (`/metrics`):**
   - `warehouse_http_requests_total` — счетчик запросов (`method`, `path`, `status_code`).
   - `warehouse_http_errors_total` — счетчик ошибок 4xx/5xx (`method`, `path`, `status_code`).
   - `warehouse_http_request_duration_seconds` — гистограмма времени ответа (p50, p95).
   - `warehouse_app_up` и `warehouse_db_connected` — состояние приложения и базы данных.
   - `warehouse_stock_operations_total` — **предметная метрика** (учет складских операций прихода `receipt` и расхода `issue` с результатом `success` / `error`).

3. **Система сбора и визуализации (`docker-compose.observability.yml`):**
   - **Prometheus (`:9090`)** — собирает метрики приложения (`app:8000/metrics`) и инфраструктуры (`node-exporter:9100`) каждые 5 секунд.
   - **Node Exporter (`:9100`)** — метрики CPU, RAM, свободного места на диске, сети.
   - **Grafana (`:3000`)** — автоматически провижинит источник данных Prometheus и дашборд `observability/grafana/dashboards/warehouse_overview.json`.
   - **Alerting Rules (`observability/prometheus/alerts.yml`)** — правила `WarehouseAppDown`, `WarehouseDatabaseDisconnected`, `WarehouseHighErrorRate`, `WarehouseHighLatency`, `WarehouseHighMemoryUsage`, `WarehouseLowDiskSpace`.

---

## 2. Фиксация состояния системы до и после выпуска (Пункт 12)

| Параметр системы | До выпуска (ЛР7) | После выпуска (ЛР8) |
|---|---|---|
| **Формат логов** | Неструктурированный текст (`%(asctime)s [%(levelname)s] ...`) | Структурированный JSON с `event_type`, `request_id`, `duration_ms`, `result` |
| **Защита от утечки секретов в логи** | Только ручная аккуратность разработчика | Автоматический `SecretMaskingFilter` + unit-тест в CI |
| **Эндпоинт `/metrics`** | Отсутствовал (404 Not Found) | Работает (HTTP 200), отдает метрики Prometheus и предметную метрику |
| **Мониторинг и дашборды** | Отсутствовали | Prometheus (:9090), Node Exporter (:9100), Grafana (:3000) с 8 панелями |
| **Обнаружение проблем** | Только ручная проверка `/health` | 6 правил алертинга в `alerts.yml` + проверка `/metrics` в `deploy.py` |

---

## 3. Улучшение процесса после инцидента (Пункт 14)

После моделирования инцидента (остановка БД -> падение `/health` в `503` -> `warehouse_db_connected == 0` -> срабатывание алерта `WarehouseDatabaseDisconnected`) в процесс поставки были добавлены превентивные барьеры:
1. В `tests/test_observability.py` добавлены unit-тесты на структуру JSON-логов, маскирование секретов и наличие всех обязательных метрик на `/metrics`.
2. В `scripts/deploy.py` добавлена проверка доступности `/metrics` после деплоя (релиз не принимается, если метрики не отдаются).
3. В `.github/workflows/ci.yml` добавлена джоба `observability-check`, проверяющая валидность JSON-дашборда Grafana, конфигов Prometheus/alerts и наличие `docs/RUNBOOK.md`.

---

## 4. Автоматические и организационные барьеры (Пункт 15)

Непроверенное изменение не может попасть в эксплуатацию благодаря двум уровням защиты:
1. **Автоматические барьеры (Quality & Security Gates):**
   - **Pre-merge CI (`.github/workflows/ci.yml`):**
     - `secret-scan` (Gitleaks) — блокирует утечку паролей и ключей в коммитах.
     - `quality` (Ruff check & format) — блокирует синтаксические ошибки и несоблюдение стиля.
     - `security` (Bandit SAST & pip-audit) — ищет уязвимости в коде и зависимостях.
     - `container-check` (`scripts/container_check.py`) — запрещает `:latest`, `root`, публикацию порта БД, отсутствие healthcheck и лимитов ресурсов.
     - `ansible-check` и `observability-check` — валидируют инфраструктурный код, Vault и конфиги мониторинга.
     - `tests` (Pytest unit + integration на изолированной БД в tmpfs), `migrations` (`check_migrations.py`), `backup-restore`, `scan-image` (Trivy).
   - **Post-deploy CD (`scripts/deploy.py`):**
     - Развертывание только готового образа из registry без пересборки.
     - Автоматическая проверка `/health`, `/version`, `/metrics` и пользовательского сценария `/materials/` (при сбое выпуск бракуется).
2. **Организационные барьеры:**
   - **Branch Protection на `main`:** прямой push в `main` запрещен; требуется Pull Request и зеленое прохождение всех обязательных проверок CI.
   - **CODEOWNERS (`.github/CODEOWNERS`):** любые изменения в тестах, пайплайнах CI/CD, инфраструктуре Ansible и конфигурации наблюдаемости требуют обязательного code review и approve от владельца репозитория (`@matveykh192`).
   - **Контроль в окружениях (`staging` -> `production`):** разделение прав и ручное подтверждение для критических действий.
