#!/usr/bin/env python3
"""проверка конфигурации наблюдаемости (лр8): prometheus, grafana, alerts, runbook."""

import argparse
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def check_static_configs():
    """статическая проверка файлов конфигурации наблюдаемости в репозитории."""
    required_files = [
        "observability/prometheus/prometheus.yml",
        "observability/prometheus/alerts.yml",
        "observability/grafana/provisioning/datasources/datasource.yml",
        "observability/grafana/provisioning/dashboards/dashboard.yml",
        "observability/grafana/dashboards/warehouse_overview.json",
        "docker-compose.observability.yml",
        "docs/RUNBOOK.md",
    ]
    for rel in required_files:
        path = ROOT / rel
        if not path.is_file():
            raise RuntimeError(f"отсутствует обязательный файл наблюдаемости: {rel}")

    dashboard_path = ROOT / "observability/grafana/dashboards/warehouse_overview.json"
    dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
    panels = dashboard.get("panels", [])
    if len(panels) < 6:
        raise RuntimeError(f"ожидалось минимум 6 панелей на дашборде grafana, найдено: {len(panels)}")

    alerts_text = (ROOT / "observability/prometheus/alerts.yml").read_text(encoding="utf-8")
    for alert_name in ("WarehouseAppDown", "WarehouseDatabaseDisconnected", "WarehouseHighErrorRate"):
        if alert_name not in alerts_text:
            raise RuntimeError(f"в alerts.yml отсутствует правило алертинга: {alert_name}")

    print("[PASS] статическая проверка конфигурации наблюдаемости пройдена успешно")


def check_live_stack(app_port=8000, prom_port=9090, grafana_port=3000):
    """проверка работающего стека наблюдаемости (app /metrics, prometheus, grafana)."""
    with urllib.request.urlopen(f"http://127.0.0.1:{app_port}/metrics", timeout=5) as resp:  # nosec B310
        metrics_text = resp.read().decode("utf-8")
        for metric in (
            "warehouse_http_requests_total",
            "warehouse_http_request_duration_seconds",
            "warehouse_app_up",
            "warehouse_db_connected",
            "warehouse_stock_operations_total",
        ):
            if metric not in metrics_text:
                raise RuntimeError(f"метрика {metric} не найдена в /metrics")
    print(f"[PASS] приложение отдает метрики на http://127.0.0.1:{app_port}/metrics")

    with urllib.request.urlopen(f"http://127.0.0.1:{prom_port}/api/v1/targets", timeout=5) as resp:  # nosec B310
        targets = json.loads(resp.read().decode("utf-8"))
        active = targets.get("data", {}).get("activeTargets", [])
        jobs_up = {t.get("labels", {}).get("job"): t.get("health") for t in active}
        if jobs_up.get("warehouse-app") != "up":
            raise RuntimeError(f"target warehouse-app в prometheus не в статусе up: {jobs_up}")
    print(f"[PASS] prometheus активен на http://127.0.0.1:{prom_port}, targets={jobs_up}")

    with urllib.request.urlopen(f"http://127.0.0.1:{grafana_port}/api/health", timeout=5) as resp:  # nosec B310
        g_health = json.loads(resp.read().decode("utf-8"))
        if g_health.get("database") != "ok":
            raise RuntimeError(f"grafana healthcheck неуспешен: {g_health}")
    print(f"[PASS] grafana активна на http://127.0.0.1:{grafana_port}")


def main():
    parser = argparse.ArgumentParser(description="Проверка наблюдаемости (ЛР8)")
    parser.add_argument("--live", action="store_true", help="проверить запущенные сервисы /metrics, prometheus, grafana")
    parser.add_argument("--app-port", type=int, default=8000)
    parser.add_argument("--prom-port", type=int, default=9090)
    parser.add_argument("--grafana-port", type=int, default=3000)
    args = parser.parse_args()

    try:
        check_static_configs()
        if args.live:
            check_live_stack(args.app_port, args.prom_port, args.grafana_port)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
