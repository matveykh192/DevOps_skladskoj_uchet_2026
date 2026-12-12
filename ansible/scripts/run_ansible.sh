#!/usr/bin/env bash
# скрипт запуска ansible-плейбуков для проекта складского учета (лр7)
# использование:
#   ./ansible/scripts/run_ansible.sh [staging|production] [site|provision|deploy|verify] [доп. параметры]

set -euo pipefail

# переход в корневой каталог репозитория
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${REPO_ROOT}"

ENV_NAME="${1:-staging}"
PLAYBOOK_NAME="${2:-site}"
shift 2 || true

INVENTORY="ansible/inventory/${ENV_NAME}.ini"
PLAYBOOK="ansible/playbooks/${PLAYBOOK_NAME}.yml"

if [ ! -f "${INVENTORY}" ]; then
    echo "[-] ошибка: файл инвентаря ${INVENTORY} не найден!"
    exit 1
fi

if [ ! -f "${PLAYBOOK}" ]; then
    echo "[-] ошибка: плейбук ${PLAYBOOK} не найден!"
    exit 1
fi

# поиск файла пароля ansible vault
VAULT_PASS_FILE="ansible/.vault_pass"
if [ ! -f "${VAULT_PASS_FILE}" ]; then
    if [ -f "ansible/.vault_pass.example" ]; then
        echo "[*] файл .vault_pass не найден, используем .vault_pass.example для локального запуска"
        VAULT_PASS_FILE="ansible/.vault_pass.example"
    else
        echo "[-] ошибка: пароль vault не найден! создайте ansible/.vault_pass"
        exit 1
    fi
fi

# подготовка временного файла пароля с правами 0600 (защита от exec format error на монтированных fs)
TEMP_VAULT_PASS="/tmp/.ansible_vault_pass_$$"
cp "${VAULT_PASS_FILE}" "${TEMP_VAULT_PASS}"
chmod 600 "${TEMP_VAULT_PASS}"
trap 'rm -f "${TEMP_VAULT_PASS}"' EXIT

# проверка доступности ansible-playbook
if ! command -v ansible-playbook &> /dev/null; then
    echo "[-] ошибка: ansible-playbook не установлен в текущей системе."
    echo "[*] установите ansible: sudo apt-get update && sudo apt-get install -y ansible"
    exit 1
fi

echo "=========================================================="
echo " запуск ansible automation (лр7)"
echo " окружение: ${ENV_NAME}"
echo " инвентарь: ${INVENTORY}"
echo " плейбук:   ${PLAYBOOK}"
echo "=========================================================="

export ANSIBLE_CONFIG="${REPO_ROOT}/ansible/ansible.cfg"

ansible-playbook \
    -i "${INVENTORY}" \
    "${PLAYBOOK}" \
    --vault-password-file "${TEMP_VAULT_PASS}" \
    "$@"

echo "[+] выполнение плейбука ${PLAYBOOK_NAME} успешно завершено!"
