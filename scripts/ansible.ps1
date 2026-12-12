# powershell-обертка для запуска ansible на windows через docker-окружение (лр7)
# позволяет запускать все сценарии показа на защите прямо из powershell
param(
    [Parameter(Position=0)]
    [string]$Action = "verify",
    [Parameter(Position=1)]
    [string]$EnvName = "staging",
    [Parameter(Position=2)]
    [string]$Playbook = "verify"
)

$RepoRoot = (Get-Item $PSScriptRoot).Parent.FullName

function Run-AnsibleContainer([string]$Command) {
    docker run --rm --net=host `
        -v "${RepoRoot}:/workspace" `
        -w /workspace `
        python:3.11-slim `
        bash -c "export ANSIBLE_CONFIG=/workspace/ansible/ansible.cfg && pip install -q ansible &>/dev/null && cp ansible/.vault_pass.example /tmp/.vault_pass && chmod 600 /tmp/.vault_pass && $Command"
}

switch ($Action.ToLower()) {
    "check" {
        Write-Host "=== Проверка синтаксиса всех плейбуков Ansible ===" -ForegroundColor Cyan
        Run-AnsibleContainer "ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/site.yml --syntax-check --vault-password-file /tmp/.vault_pass && ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/provision.yml --syntax-check --vault-password-file /tmp/.vault_pass && ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/deploy.yml --syntax-check --vault-password-file /tmp/.vault_pass && ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/verify.yml --syntax-check --vault-password-file /tmp/.vault_pass"
    }
    "verify" {
        Write-Host "=== Сценарий 4: Smoke-тест и проверка доступности сервиса (/health, /version) ===" -ForegroundColor Cyan
        Run-AnsibleContainer "ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/verify.yml --vault-password-file /tmp/.vault_pass"
    }
    "drift" {
        Write-Host "=== Сценарий 3: Проверка идемпотентности и восстановления дрифта конфигурации ===" -ForegroundColor Cyan
        Run-AnsibleContainer "ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/site.yml --tags users,directories --vault-password-file /tmp/.vault_pass &>/dev/null && chmod 777 /opt/warehouse && echo '--- [1] ПРАВА ДО ДРИФТА: 777 (ИЗМЕНЕНО ВРУЧНУЮ) ---' && ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/site.yml --tags directories --vault-password-file /tmp/.vault_pass && echo '--- [2] ПРАВА ПОСЛЕ ВОССТАНОВЛЕНИЯ ANSIBLE ---' && stat -c '%a' /opt/warehouse && echo '--- [3] ПОВТОРНЫЙ ЗАПУСК (ИДЕМПОТЕНТНОСТЬ CHANGED=0) ---' && ansible-playbook -i ansible/inventory/${EnvName}.ini ansible/playbooks/site.yml --tags directories --vault-password-file /tmp/.vault_pass"
    }
    "vault" {
        Write-Host "=== Сценарий 5: Просмотр зашифрованных секретов Ansible Vault ===" -ForegroundColor Cyan
        Run-AnsibleContainer "ansible-vault view ansible/group_vars/all/vault.yml --vault-password-file /tmp/.vault_pass"
    }
    "shell" {
        Write-Host "=== Интерактивная консоль с Ansible ===" -ForegroundColor Cyan
        docker run --rm -it --net=host `
            -v "${RepoRoot}:/workspace" `
            -w /workspace `
            python:3.11-slim `
            bash -c "export ANSIBLE_CONFIG=/workspace/ansible/ansible.cfg && pip install -q ansible && cp ansible/.vault_pass.example /tmp/.vault_pass && chmod 600 /tmp/.vault_pass && exec bash"
    }
    default {
        Write-Host "Использование: .\scripts\ansible.ps1 [check|verify|drift|vault|shell]" -ForegroundColor Yellow
        Write-Host "  check  - проверка синтаксиса плейбуков"
        Write-Host "  verify - проверка доступности сервиса (smoke test)"
        Write-Host "  drift  - демонстрация дрифта и восстановления"
        Write-Host "  vault  - расшифровка и просмотр Ansible Vault"
        Write-Host "  shell  - вход в интерактивный bash с ansible"
    }
}
