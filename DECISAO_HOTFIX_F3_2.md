# DECISÃO — Hotfix Fase 3.2 (Migração `local` → `multiuser` in-place + `cli.py reset-password`)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA com H2-1 e H2-2 incorporados)
- **Base:** `main` @ `53b462b`
- **Origem:** Achado real do George na migração GDeskTRT (`local`) → LXC (`multiuser`) via Groku CEO (`ask-krkjgo`).

## 1. Problema real
Ao copiar um `radioplan.db` que já rodou em modo `local` para um LXC em modo `multiuser`, a tabela `users` já contém o placeholder:
`(id=1, username='local', password_hash='!local-mode-disabled!', role='admin', status='active')`.
Como `count_users() == 1`, o sistema achava que o bootstrap já havia ocorrido: a UI não exibia o modal de criação do 1º admin e `python -m radioplan.cli create-admin` falhava com `BootstrapAlreadyDoneError`.

## 2. O que fazer (escopo fechado)
1. **Reconhecimento do placeholder `local` (`backend/radioplan/db.py` + `backend/radioplan/api.py`):**
   - Definir constante `LOCAL_PLACEHOLDER_PASSWORD_HASH = "!local-mode-disabled!"` em `db.py` (usada também no `INSERT` da linha ~508).
   - Criar método `db.needs_bootstrap() -> bool` que retorna `True` quando:
     - `SELECT COUNT(*) FROM users` é `0`, **OU**
     - `SELECT COUNT(*) FROM users` é `1` e essa única linha tem `id = 1`, `username = 'local'`, `password_hash = LOCAL_PLACEHOLDER_PASSWORD_HASH` e `role = 'admin'`.
   - Em `db.bootstrap_admin(...)` (dentro de `BEGIN IMMEDIATE`):
     - Se `cnt == 0`: `INSERT` normal + `_migrate_null_owners_in_conn(conn, admin_id)`.
     - Se `cnt == 1` e a única linha é o placeholder `local` (`id=1`, `username='local'`, `password_hash=LOCAL_PLACEHOLDER_PASSWORD_HASH`, `role='admin'`): **promover `id=1` in-place via `UPDATE`** (`username`, `email`, `display_name`, `password_hash`, `role='admin'`, `status='active'`, `approved_at=now`), **preservando `home_site_id` e todos os `owner_id=1`**, executar **`DELETE FROM sessions WHERE user_id = 1`** na mesma transação (**H2-1**), e chamar `_migrate_null_owners_in_conn(conn, 1)`.
     - Em qualquer outro caso: `raise BootstrapAlreadyDoneError(...)`.
   - Em `api.py`: substituir verificações de `db.count_users() == 0` usadas para bootstrap (`GET /api/auth/me`, `POST /api/auth/register` NB1, startup `RADIOPLAN_BOOTSTRAP_ADMIN_*`) por `db.needs_bootstrap()` (mantendo `needs_bootstrap=False` no modo `local`).
   - Garantir que `init_db(auth_mode="local")` em um banco que já foi promovido para admin real NÃO sobrescreve nem recria o placeholder `local`.
2. **Subcomando `reset-password` na CLI (`backend/radioplan/cli.py`):**
   - Adicionar `python -m radioplan.cli reset-password --username <user> [--password ...] [--db-path ...]`.
   - Valida username/senha (`normalize_username`, `validate_password`), lê senha via `getpass` se TTY e `--password` omitido (erro exit `2` se não-TTY sem `--password`), falha com exit `1` se usuário não existir.
   - **H2-2:** Se o usuário alvo ainda for o placeholder (`password_hash == LOCAL_PLACEHOLDER_PASSWORD_HASH`), recusar com exit `1` orientando a usar `create-admin`.
   - Atualiza `password_hash` via `hash_password()`, **revoga todas as sessões ativas do usuário**, e registra evento `cli_reset_password` no `audit_log` (sem vazar senha/hash).
3. **Testes offline (`tests/test_marco9_offline.py` ou `tests/test_marco11_offline.py`):**
   - Migração completa: DB criado/rodado em `local` com recursos (`owner_id=1`) e `home_site_id` preenchido → reaberto em `multiuser` → `needs_bootstrap=True` → `POST /api/auth/register` retorna `409` → bootstrap via `/api/auth/bootstrap` **e** via `cli.py create-admin` promove `id=1` in-place preservando `owner_id=1` e `home_site_id`, limpando sessões residuais de `user_id=1` (**H2-1**) → 2ª tentativa de bootstrap falha com `409` / `BootstrapAlreadyDoneError`.
   - Reabertura em `local` após promoção não sobrescreve admin real.
   - `cli.py reset-password`: troca senha, revoga sessões ativas, login com senha nova funciona, senha antiga falha, usuário inexistente retorna exit `1`, placeholder `local` retorna exit `1` orientando `create-admin` (**H2-2**), nada de senha/hash vaza em stdout/audit.

## 3. O que NÃO fazer
- Não alterar `frontend/` nem rebuildar `static_app/`.
- Não alterar `security.py`, `deploy/`, `rf.py` nem `start.bat`.
- Não fazer `git commit` nem `git push` (EngDir faz após PASS do Eng QA).

## 4. Como provar (Verificação)
- `pytest -q -m "not network"` 100% PASS (96+ novos testes), log em `verificacao/hotfix_f3_2_pytest_offline.txt`.
- Verificação CLI real em banco temporário (`create-admin` sobre DB `local` + `reset-password` + recusa de `reset-password` no placeholder), log em `verificacao/hotfix_f3_2_checks.txt`.
