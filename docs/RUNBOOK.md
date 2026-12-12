# Инструкция диагностики и восстановления (Runbook) — Сервис складского учета

Данный документ описывает порядок обнаружения, локализации причины по журналам/метрикам и восстановления работоспособности при типовых инцидентах.

---

## Быстрая первичная диагностика (Первые 60 секунд)

```bash
# 1. Проверить статус контейнеров и число перезапусков
docker compose ps

# 2. Проверить служебные эндпоинты
curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/version
curl -s http://127.0.0.1:8000/metrics | grep -E "warehouse_(app_up|db_connected|http_errors)"

# 3. Посмотреть структурированные JSON-логи приложения
docker compose logs --tail=50 app

# 4. Проверить активные алерты Prometheus
curl -s http://127.0.0.1:9090/api/v1/alerts
```

---

## Типовые инциденты и действия по восстановлению

### 1. Остановка базы данных (`WarehouseDatabaseDisconnected`)
* **Симптомы:** Алерт `WarehouseDatabaseDisconnected`, метрика `warehouse_db_connected == 0`, эндпоинт `/health` возвращает HTTP `503` (`"database": "disconnected"`).
* **Диагностика по логам:** В JSON-логах `app` события с `event_type: "health_check"` и `level: "ERROR"` (`ConnectionRefusedError` или `Cannot connect`). Проверить `docker compose ps db`.
* **Восстановление:**
  ```bash
  docker compose up -d db
  docker compose logs --tail=30 db
  curl -s http://127.0.0.1:8000/health
  ```

### 2. Неверная конфигурация (переменные окружения / Nginx / Compose)
* **Симптомы:** Контейнер не стартует или перезапускается, ошибка подключения к БД, HTTP 502 от Nginx.
* **Диагностика:** `docker compose config` для проверки синтаксиса, `docker compose logs app nginx` для поиска ошибок конфигурации (`DATABASE_URL`, `SECRET_KEY`, `nginx -t`).
* **Восстановление:** Восстановить конфигурацию из эталона Git или применить Ansible (ЛР7):
  ```bash
  ansible-playbook -i ansible/inventory/staging.ini ansible/playbooks/site.yml --tags config
  ```

### 3. Нехватка места на диске (`WarehouseLowDiskSpace`)
* **Симптомы:** Алерт `WarehouseLowDiskSpace` (свободно < 15% на `/`), ошибки записи PostgreSQL / Docker.
* **Диагностика:** Проверить `df -h` и `docker system df`. В Grafana на панели «Инфраструктура: RAM и Диск узла (%)» виден рост заполнения диска.
* **Восстановление:**
  ```bash
  docker system prune -af --volumes=false
  # при необходимости очистить старые тестовые артефакты и логи
  ```

### 4. Перезапуск контейнера (CrashLoop / Рестарт)
* **Симптомы:** В `docker compose ps` или `docker inspect` растет `RestartCount`, в Grafana провалы на графике `warehouse_app_up` или сброс счетчиков Prometheus.
* **Диагностика:**
  ```bash
  docker inspect warehouse_staging_app --format='RestartCount={{.RestartCount}} ExitCode={{.State.ExitCode}} OOMKilled={{.State.OOMKilled}}'
  docker compose logs --tail=100 app
  ```
* **Восстановление:** По коду выхода (`ExitCode`) устранить причину падения (ошибка конфигурации, нехватка памяти или баг релиза) и перезапустить сервис.

### 5. Превышение ограничения памяти (`OOMKilled` / `WarehouseHighMemoryUsage`)
* **Симптомы:** В `docker inspect` флаг `OOMKilled=true`, код выхода `137`, в Grafana резкий скачок `process_resident_memory_bytes` до лимита (`512M`), алерт `WarehouseHighMemoryUsage`.
* **Восстановление:** Временно перезапустить контейнер, проверить утечку памяти в новом релизе, при необходимости откатить версию или скорректировать лимит памяти в `group_vars`.

### 6. Ошибка новой версии (`WarehouseHighErrorRate` / 5xx)
* **Симптомы:** После деплоя срабатывает алерт `WarehouseHighErrorRate`, растет `warehouse_http_errors_total{status_code="500"}`, в JSON-логах появляются `event_type: "unhandled_error"` с `request_id`.
* **Восстановление:** Выполнить немедленный откат на предыдущую стабильную версию (ЛР6):
  ```bash
  python scripts/deploy.py --rollback --port 8080
  ```

### 7. Нарушение прав доступа к файлам/каталогам
* **Симптомы:** `PermissionError` в логах приложения, контейнер от `appuser` (UID 10001) не может прочитать конфиг или записать данные.
* **Диагностика:** `ls -la /opt/warehouse` и `stat -c "%a %U:%G" /opt/warehouse`.
* **Восстановление:** Автоматически вернуть эталонные права (`0750` / `0640` / `0600`) через Ansible (ЛР7):
  ```bash
  ansible-playbook -i ansible/inventory/staging.ini ansible/playbooks/site.yml --tags directories,config
  ```

### 8. Недоступный порт (UFW / конфликт портов / падение Nginx)
* **Симптомы:** `Connection refused` или таймаут при обращении к `:8000` / `:8080`, падение метрики `up{job="warehouse-app"}`.
* **Диагностика:** Проверить `ss -tulpn` / `ufw status` / `docker compose ps nginx`.
* **Восстановление:** Открыть порт через Ansible (`--tags firewall`) или перезапустить контейнер `nginx`.

### 9. Ошибка служебной проверки (`/health` или `/version`)
* **Симптомы:** Пайплайн CD (`scripts/deploy.py`) прерывает релиз с ошибкой `Healthcheck failed`, Docker помечает контейнер как `unhealthy`.
* **Диагностика:** `curl -i http://127.0.0.1:8000/health` и `docker inspect --format='{{json .State.Health}}' <container>`.
* **Восстановление:** Определить, что именно отказало (БД, миграции или приложение), исправить или выполнить откат.

### 10. Утечка секрета в журнал
* **Симптомы:** Появление незамаскированного пароля/токена в выводе логов или срабатывание `gitleaks` / теста `test_secret_masking_filter_redacts_secrets`.
* **Диагностика:** Проверить фильтр `SecretMaskingFilter` в `app/observability.py`, найти источник логирования, убедиться что выводится `***REDACTED***`.
* **Восстановление:** Убрать прямой вывод секрета, обновить `SENSITIVE_KEYS` / регулярные выражения в `app/observability.py`, скомпрометированный секрет немедленно перевыпустить (ротация в `vault.yml`).
