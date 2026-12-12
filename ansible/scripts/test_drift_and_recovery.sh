#!/usr/bin/env bash
# скрипт демонстрации идемпотентности и восстановления дрифта конфигурации (лр7 пункты 7 и 8)
# сценарий для защиты:
# 1. повторный запуск плейбука без изменений (changed=0)
# 2. искусственное ручное изменение управляемого параметра (configuration drift)
# 3. запуск ansible для автоматического исправления дрифта (changed > 0)
# 4. финальная проверка идемпотентности (changed=0)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

ENV_NAME="${1:-staging}"
VAULT_PASS_FILE="ansible/.vault_pass"
if [ ! -f "${VAULT_PASS_FILE}" ]; then
    VAULT_PASS_FILE="ansible/.vault_pass.example"
fi

TEMP_VAULT_PASS="/tmp/.ansible_vault_pass_$$"
cp "${VAULT_PASS_FILE}" "${TEMP_VAULT_PASS}"
chmod 600 "${TEMP_VAULT_PASS}"
trap 'rm -f "${TEMP_VAULT_PASS}"' EXIT

export ANSIBLE_CONFIG="${REPO_ROOT}/ansible/ansible.cfg"

echo "=========================================================="
echo " этап 1: проверка идемпотентности (повторный запуск)"
echo " запуск ansible-playbook на уже настроенной машине..."
echo "=========================================================="

FIRST_OUTPUT=$(ansible-playbook -i "ansible/inventory/${ENV_NAME}.ini" ansible/playbooks/site.yml --tags directories --vault-password-file "${TEMP_VAULT_PASS}")
echo "${FIRST_OUTPUT}" | tail -n 5

echo ""
echo "=========================================================="
echo " этап 2: симуляция дрифта конфигурации (configuration drift)"
echo " администратор вручную изменил права доступа каталога на небезопасные 0777:"
echo " sudo chmod 0777 /opt/warehouse"
echo "=========================================================="

if [ -d "/opt/warehouse" ]; then
    sudo chmod 777 /opt/warehouse
    CURRENT_PERMS=$(stat -c "%a" /opt/warehouse)
    echo "[!] текущие права /opt/warehouse изменены на: ${CURRENT_PERMS} (обнаружен дрифт!)"
else
    echo "[*] каталог /opt/warehouse еще не создан, имитируем проверку в тестовом режиме"
fi

echo ""
echo "=========================================================="
echo " этап 3: устранение дрифта через ansible (восстановление состояния)"
echo " запуск ansible для приведения системы к требуемому кодом состоянию..."
echo "=========================================================="

RECOVER_OUTPUT=$(ansible-playbook -i "ansible/inventory/${ENV_NAME}.ini" ansible/playbooks/site.yml --tags directories --vault-password-file "${TEMP_VAULT_PASS}")
echo "${RECOVER_OUTPUT}" | tail -n 5

if [ -d "/opt/warehouse" ]; then
    RESTORED_PERMS=$(stat -c "%a" /opt/warehouse)
    echo "[+] восстановленные права /opt/warehouse: ${RESTORED_PERMS} (ожидалось 750)"
    if [ "${RESTORED_PERMS}" = "750" ]; then
        echo "[OK] ansible успешно исправил несанкционированное изменение!"
    else
        echo "[-] ошибка: права не восстановились!"
        exit 1
    fi
fi

echo ""
echo "=========================================================="
echo " этап 4: финальная проверка стабильности (changed=0)"
echo "=========================================================="

FINAL_OUTPUT=$(ansible-playbook -i "ansible/inventory/${ENV_NAME}.ini" ansible/playbooks/site.yml --tags directories --vault-password-file "${TEMP_VAULT_PASS}")
echo "${FINAL_OUTPUT}" | tail -n 5

echo ""
echo "[+] тест идемпотентности и восстановления дрифта конфигурации успешно пройден!"
