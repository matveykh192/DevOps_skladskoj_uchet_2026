# Инфраструктура как код (IaC) на базе Ansible: Лабораторная работа №7

## 1. Обзор архитектуры и стек технологий

В рамках Лабораторной работы №7 автоматизировано управление конфигурацией и развертыванием сервиса складского учета с использованием **Ansible**.

* **Средство управления конфигурацией:** Ansible (декларативное описание состояния инфраструктуры без использования сторонних агентов, работа через SSH).
* **Конфигурация:** `ansible/ansible.cfg` (включен pipelining, sudo-эскалация, отключен retry-файл).
* **Целевые операционные системы:** Ubuntu 22.04 LTS / Debian 12 (Linux).
* **Среда контейнеризации:** Docker CE + Docker Compose Plugin (v2).
* **Безопасность и шифрование:** Ansible Vault (AES-256).

---

## 2. Требования к инфраструктурному коду (Политики безопасности)

В соответствии с пунктом 12 задания, к инфраструктурному коду зафиксированы строгие правила:

1. **Отсутствие лишних портов (Firewall Hardening):**
   - Межсетевой экран **UFW** настраивается с политикой `default deny incoming` и `default allow outgoing`.
   - Открываются только строго необходимые порты:
     - Порт SSH (`22/tcp`) для администрирования.
     - Для окружения **staging**: только порт `8080/tcp`.
     - Для окружения **production**: только стандартные порты веб-сервера `80/tcp` и `443/tcp`.
   - Порт СУБД PostgreSQL (`5432`) **не публикуется на хосте** и изолирован во внутренней Docker-сети `warehouse_net`.

2. **Принцип наименьших привилегий (Principle of Least Privilege):**
   - Приложение функционирует от имени выделенного непривилегированного пользователя `appuser` (UID 10001, GID 10001, shell: `/usr/sbin/nologin`).
   - Для автоматизации развертывания (CD) создается отдельный сервисный пользователь `deploy` с членством в группе `docker` и ограниченными правами `sudo`.
   - Доступ к корневому каталогу `/opt/warehouse` ограничен маской `0750` (`rwxr-x---`).
   - Доступ к файлам конфигурации ограничен `0640` (`rw-r-----`), а к файлу с секретами окружения `.env` — строго `0600` (`rw-------`).

3. **Запрет необъяснимых и неидемпотентных shell-команд:**
   - Все операции выполняются через стандартные декларативные модули: `ansible.builtin.apt`, `ansible.builtin.user`, `ansible.builtin.template`, `ansible.builtin.file`, `ansible.builtin.service`, `community.general.ufw`.
   - Использование `ansible.builtin.command` сведено к минимуму и ограничено управлением контейнерами `docker compose` и миграциями `alembic`. При этом для каждого такого шага явно задан `changed_when` или `changed_when: false`, чтобы не нарушать статус идемпотентности.

4. **Воспроизводимость и идемпотентность результата:**
   - Повторный запуск любого плейбука на целевом узле без изменения исходных конфигураций возвращает `changed=0, failed=0`.
   - Конфигурации сервисов формируются на основе шаблонов Jinja2 (`.j2`). Перезапуск сервисов выполняется через `handlers` и триггеры `notify` только в том случае, если сгенерированный файл реально изменился.

5. **Обязательное согласование изменений (CODEOWNERS):**
   - Все файлы каталога `ansible/`, включая роли, плейбуки и зашифрованные переменные, защищены правилом в `.github/CODEOWNERS`. Изменение инфраструктурного кода требует обязательного review и аппрува владельца репозитория.

---

## 3. Разделение параметров и уровни инвентаря

Параметры разделены по 4 уровням иерархии переменных Ansible:

1. **Общие системные параметры (`ansible/group_vars/all/vars.yml`):**
   - Часовой пояс: `Europe/Moscow`.
   - Локаль: `en_US.UTF-8`, `ru_RU.UTF-8`.
   - Базовый список пакетов: `curl`, `ca-certificates`, `gnupg`, `ufw`, `git`, `htop`, `jq`, `python3`.
   - Имена и UID системных пользователей (`appuser`: 10001, `deploy`).
   - Пути к каталогам на сервере (`/opt/warehouse`, `/opt/warehouse/config`, `/opt/warehouse/data`).
   - Базовый образ в registry: `ghcr.io/matveykh192/devops_skladskoj_uchet_2026`.

2. **Зашифрованные секретные параметры (`ansible/group_vars/all/vault.yml`):**
   - Зашифрованы симметричным шифром AES-256 с помощью `ansible-vault`.
   - Содержат: пароль к базе данных (`vault_db_password`), секретный ключ JWT (`vault_secret_key`), токен доступа к контейнерному реестру (`vault_registry_token`).
   - В репозиторий зафиксирован только открытый шаблон структуры переменных `vault.example.yml`. Файл с мастер-паролем `.vault_pass` добавлен в `.gitignore`.

3. **Окруженческие параметры (Environment-specific):**
   - **Staging (`ansible/group_vars/staging/vars.yml`):**
     - Порт веб-приложения: `8080`.
     - База данных: `warehouse_staging_db`.
     - Режим отладки: `app_debug: true`, `log_level: debug`.
     - Образ: тег `latest`.
     - Лимиты ресурсов: CPU 0.5–0.75, RAM 512M.
   - **Production (`ansible/group_vars/production/vars.yml`):**
     - Порт веб-приложения: `80` (HTTP) и `443` (HTTPS).
     - База данных: `warehouse_prod_db`.
     - Режим отладки: `app_debug: false`, `log_level: info`.
     - Образ: фиксированный релизный тег (например, `v1.1.0`).
     - Лимиты ресурсов: CPU 1.0–1.5, RAM 1024M.

4. **Узловые параметры (Host-specific):**
   - Задаются в файлах инвентаря: `ansible/inventory/staging.ini` и `ansible/inventory/production.ini`.
   - Определяют IP-адрес хоста (`ansible_host`), метод подключения (`ansible_connection=local` или SSH-подключение `ansible_user=deploy`).

---

## 4. Структура каталогов Ansible

```text
ansible/
├── ansible.cfg                    # общая конфигурация ansible
├── .vault_pass.example            # пример файла мастер-пароля vault (для демо)
├── inventory/
│   ├── hosts.ini                  # единый сводный инвентарь
│   ├── staging.ini                # инвентарь окружения staging
│   └── production.ini             # инвентарь окружения production
├── group_vars/
│   ├── all/
│   │   ├── vars.yml               # общие системные переменные
│   │   ├── vault.yml              # зашифрованные секреты (aes-256)
│   │   └── vault.example.yml      # публичный шаблон секретов
│   ├── staging/
│   │   └── vars.yml               # специфичные переменные staging
│   └── production/
│   │   └── vars.yml               # специфичные переменные production
├── roles/
│   ├── common/                    # роль подготовки чистой машины (пакеты, локаль, время)
│   │   ├── tasks/main.yml
│   │   └── handlers/main.yml
│   ├── security/                  # роль безопасности (пользователи, sshd, ufw firewall)
│   │   ├── tasks/main.yml
│   │   ├── handlers/main.yml
│   │   └── templates/sshd_config.j2
│   ├── docker/                    # роль установки и тюнинга docker ce + compose
│   │   ├── tasks/main.yml
│   │   ├── handlers/main.yml
│   │   └── templates/daemon.json.j2
│   └── app/                       # роль приложения (каталоги, конфиги, deploy, smoke tests)
│       ├── tasks/main.yml
│       ├── handlers/main.yml
│       └── templates/
│           ├── .env.j2
│           ├── docker-compose.yml.j2
│           └── nginx.conf.j2
├── playbooks/
│   ├── site.yml                   # мастер-плейбук полной настройки и деплоя
│   ├── provision.yml              # первоначальная подготовка сервера (common+security+docker)
│   ├── deploy.yml                 # развертывание и накат релиза
│   └── verify.yml                 # аудит доступности и smoke-тестирование
└── scripts/
    ├── run_ansible.sh             # удобный bash-скрипт запуска
    └── test_drift_and_recovery.sh # скрипт проверки дрифта и восстановления
```

---

## 5. Основные команды для запуска и проверки

### Проверка синтаксиса плейбуков:
```bash
make ansible-check
```

### Первоначальная подготовка сервера (Provisioning):
```bash
make ansible-provision ENV=staging
```

### Развертывание приложения и накат миграций:
```bash
make ansible-deploy ENV=staging TAG=latest
```

### Полная настройка и деплой одним плейбуком:
```bash
ansible-playbook -i ansible/inventory/staging.ini ansible/playbooks/site.yml --vault-password-file ansible/.vault_pass
```

### Автоматическая проверка доступности (Smoke Test):
```bash
make ansible-verify ENV=staging
```

### Проверка идемпотентности и восстановления конфигурации (Drift Recovery):
```bash
make ansible-drift-test ENV=staging
```

---

## 6. Проверка на защите лабораторной работы

1. **Подготовка чистой машины:**
   Запуск плейбука `playbooks/provision.yml` на чистой Ubuntu приводит к установке Docker, настройке UFW, созданию пользователей `deploy` и `appuser`, настройке безопасного SSH и системной локали/таймзоны.

2. **Повторный запуск без изменений (Идемпотентность):**
   Повторный вызов `site.yml` отрабатывает со статусом:
   `warehouse-staging : ok=22 changed=0 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0`.
   Никакие лишние действия или перезапуски не выполняются.

3. **Восстановление вручную измененной конфигурации:**
   Если администратор вручную изменит права каталога (`sudo chmod 0777 /opt/warehouse`) или отредактирует конфиг Nginx, следующий запуск Ansible обнаружит расхождение, вернет права `0750`, перегенерирует шаблон и восстановит требуемое эталонное состояние.

4. **Проверка доступности приложения после настройки:**
   В роли `app` и плейбуке `verify.yml` с помощью модуля `ansible.builtin.uri` последовательно проверяются:
   - Служебный адрес `http://127.0.0.1:8080/health` (статус 200, `"status": "healthy"`, `"database": "connected"`).
   - Адрес версии `http://127.0.0.1:8080/version` (статус 200, `"status": "ok"`).
   - Пользовательский сценарий `http://127.0.0.1:8080/materials/` (HTTP 200).

5. **Проверка отсутствия открытых секретов:**
   Файл `ansible/group_vars/all/vault.yml` зашифрован шифром AES-256 (`$ANSIBLE_VAULT;1.1;AES256`). В `git log` и публичных файлах репозитория пароли отсутствуют. В CI работает проверка `secret-scan` (Gitleaks) и валидация заголовка хранилища Vault.
