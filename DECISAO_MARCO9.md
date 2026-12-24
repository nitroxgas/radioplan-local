# DECISAO_MARCO9 — Fase 3 / Marco 9: Auth, Migração, Guard das 73 Rotas & Fix PDF Combinado (`RadioPlan Local`)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA com ajustes A1–A7)
- **Pasta / Repo:** `/workspace/radio-mobile-clone/app` · `https://github.com/nitroxgas/radioplan-local` (branch `main`, base `821eb05`)
- **Decisões fechadas pelo George:**
  - Teto de resolução `alta` para usuário comum (`ultra` e `maxima` restritas a admin, configurável via `RADIOPLAN_USER_MAX_RESOLUTION`).
  - Visitante anônimo: somente leitura pura dos recursos marcados como públicos (`is_public=1`), sem rodar cálculos sem login.
  - `GDeskTRT` continua em `RADIOPLAN_AUTH_MODE=local` por padrão (sem tela de login no desktop).

## O que fazer

### M9-1 — Modelo de dados e migração segura (A6)
- Novas tabelas em `db.py`:
  - `users`: `id`, `username` (`UNIQUE COLLATE NOCASE`, normalizado `.strip().lower()`, regex `^[a-z0-9._-]{3,32}$`), `email`, `display_name`, `password_hash`, `role` (`'admin'|'user'`), `status` (`'pending'|'active'|'rejected'|'disabled'`), `home_site_id INTEGER`, `created_at`, `approved_at`, `approved_by`, `last_login_at`.
  - `sessions`: `id`, `user_id`, `token_hash` (SHA-256), `csrf_token`, `created_at`, `expires_at`, `last_seen_at`, `ip`, `user_agent`.
  - `password_reset_codes`: `id`, `user_id`, `code_hash` (SHA-256), `created_at`, `expires_at`, `used_at`, `created_by`.
  - `audit_log`: `id`, `created_at`, `actor_user_id`, `action`, `target_type`, `target_id`, `detail_json`, `ip`.
- Colunas aditivas (`ALTER TABLE ... ADD COLUMN`) em `sites`, `links`, `coverages`, `combined_coverages`, `presets`, `antennas`:
  - `owner_id INTEGER`, `is_public INTEGER NOT NULL DEFAULT 0`.
- **Backup consistente com WAL (A6):** antes da 1ª migração (quando `radioplan.db` já existe e ainda não possui tabela `users`), criar `<db>.pre-f3.bak` usando `sqlite3.Connection.backup()` para um `.tmp` seguido de `os.replace` (somente se o `.pre-f3.bak` ainda não existir; **nunca** `shutil.copy2`).
- **Modos (`RADIOPLAN_AUTH_MODE`):**
  - `local` (default quando env ausente): auto-provisiona admin local (`id=1`, `username='local'`, `role='admin'`, `status='active'`) e migra registros `WHERE owner_id IS NULL` para `owner_id=1, is_public=0`.
  - `multiuser`: registros legados `WHERE owner_id IS NULL` são migrados para o 1º admin assim que criado (via bootstrap/CLI/env).
- `set-home`: armazenado em `users.home_site_id` (isolado por usuário; mantém compatibilidade de `is_home` na resposta de `/api/sites` para o usuário atual; para anônimo, `is_home` só aparece em site público marcado como home pelo admin).

### M9-2 — Auth API, Bootstrap, Auto-cadastro e Reset 1x (A4)
- Novo módulo `backend/radioplan/auth.py` (stdlib apenas: `hashlib.scrypt` com salt 16 B, `hmac.compare_digest`, `secrets.token_urlsafe(32)`, SHA-256 para tokens/códigos — **zero dependência nova**).
- Senhas: mínimo `8` chars e máximo `128` chars (anti-DoS de CPU no `scrypt`).
- **Bootstrap do 1º admin:**
  - `POST /api/auth/bootstrap`, env `RADIOPLAN_BOOTSTRAP_ADMIN_USER`/`RADIOPLAN_BOOTSTRAP_ADMIN_PASS` (consumidas 1x quando `users` vazia), e CLI `python -m radioplan.cli create-admin`.
  - Executar `COUNT(*) == 0` + criação do 1º admin + migração de `owner_id IS NULL` dentro de `BEGIN IMMEDIATE` (evita race de 2 admins); retornar `409` se já existir admin.
- **Rotas `/api/auth/*`:**
  - `GET /api/auth/me` (`auth_mode`, `needs_bootstrap`, `authenticated`, `user` com `csrf_token`, nunca `password_hash`).
  - `POST /api/auth/register` (`status='pending'`, sem criar sessão).
  - `POST /api/auth/login` (validar senha **antes** de responder `403` para `pending`/`disabled`, rodando `scrypt` dummy quando usuário não existe — anti-enumeração; cookie `radioplan_session` `HttpOnly`, `SameSite=Lax`, `Secure` conforme `RADIOPLAN_COOKIE_SECURE`; rotacionar sessão com TTL absoluto 7 dias e idle 24 h).
  - `POST /api/auth/logout` (revoga sessão no DB e remove cookie).
  - `POST /api/auth/change-password` (valida senha atual + nova, revoga outras sessões).
  - `POST /api/auth/reset-password` (consumo único atômico `UPDATE ... SET used_at=? WHERE id=? AND used_at IS NULL` com `rowcount == 1`, expiração 30 min, revoga todas as sessões).
- **Rotas `/api/admin/*` (exige `role='admin'`):**
  - `GET /api/admin/users` (lista + contagem `pending`, nunca vazar `password_hash`).
  - `POST /api/admin/users/{id}/approve|reject|disable|enable|role` (impedir desativar/rebaixar o último admin ativo; `disable`/`reject` revoga imediatamente todas as sessões do usuário).
  - `POST /api/admin/users/{id}/reset-code` (invalida códigos anteriores do usuário, grava só SHA-256, retorna código 1x).
  - `GET /api/admin/audit`.
- Em toda requisição autenticada, verificar `session.expires_at > now` **e** `user.status == 'active'`. Nunca logar ou retornar `password_hash`, `token_hash`, `code_hash` ou `RADIOPLAN_BOOTSTRAP_ADMIN_PASS`.

### M9-3 — Guard central em TODAS as rotas `/api/*` + Anti-IDOR + Proteção de arquivos (A1, A2, A3, A5)
- **Anônimo (`multiuser`):** somente `GET` em recursos `is_public=1` (`sites`, `links`, `coverages`, `combined_coverages`, `antennas`, `presets`, `export-csv` só públicos, `overlay.png`, `export.kmz`, `export.pdf`, `download.ant`, `GET /population`, `GET /sample`, `GET /api/antennas/builtins`, `GET /api/coords/parse`, `GET /api/health`, `GET /api/auth/me`). Qualquer mutação, `/api/dem/elevation`, `/api/links/calculate`, `/api/coverages/jobs`, `/api/cache/regional/*`, `/api/integrations/meshmonitor/*`, `/api/admin/*` → `401`.
- **Usuário comum (`active`):** lê seus itens + `is_public=1`; muta apenas os seus (sempre `is_public=0` — tentar setar `is_public=1` retorna `403`). Pode usar FKs públicas (`site_id`, `tx_site_id`, `rx_site_id`, `antenna_id`, `tx_antenna_id`, `rx_antenna_id`, `coverage_ids[]`) em enlaces/coberturas/combinações privadas. Teto de resolução `alta` (`ultra`/`maxima` → `403`, configurável via `RADIOPLAN_USER_MAX_RESOLUTION`). Bloqueado em `/api/admin/*`, `/api/integrations/meshmonitor/*`, `DELETE /api/cache/regional/*` → `403`.
- **Admin:** acesso total + toggle `is_public` nos recursos.
- **A1 — Isolamento do `JobManager`:** guardar `owner_id` em cada `JobRecord`; anônimo → `401`; usuário comum vê/cancela apenas seus próprios jobs (`admin` vê todos); job de terceiro → `404`; `replace_coverage_id` exige `can_write`.
- **A2 — Anti-IDOR em FKs + `POST /population`:** validar `can_read` em toda FK recebida no body retornando `404` para recurso privado de terceiro; `POST /api/coverages/{id}/population` e `POST /api/coverages/combined/{id}/population` exigem `can_write`.
- **A3 — Invariante bidirecional de `is_public`:** recusar `is_public=1` em `combined_coverages` com componente privada (`400`); recusar `is_public=0` ou `DELETE` em cobertura referenciada por `combined_coverages` pública (`409` listando os IDs dependentes).
- **A5 — Anti-enumeração, cache & health:** recurso privado de terceiro → `404`; respostas de arquivo/download de recurso privado levam `Cache-Control: private, no-store`; `GET /api/health` não expõe paths internos do servidor em `multiuser`.

### M9-4 — Fix `_draw_kv_table` no PDF combinado (A7)
- Refatorar `_draw_kv_table` em `pdf_export.py` para usar `multi_cell` sincronizado nas 2 colunas (medindo a altura máxima da linha antes de avançar `y`, com quebra de página segura), eliminando qualquer sobreposição em `"População Coberta (sem dupla contagem)"` e mantendo UTF-8 PT-BR sem `?`.

## O que NÃO fazer no Marco 9
- Não implementar ainda a UI de Login/Cadastro/Admin/Visitante (Marco 10).
- Não implementar ainda rate limit / CSRF middleware / configs de NPM (Marco 11).
- Zero novas dependências em `requirements.txt` ou `package.json`.
- Não alterar `rf.py`, `start.bat`, `GDeskTRT`, nem fazer `git commit`/`git push`.
- Não chamar Awtrix (MUTE).

## Como provar (Gate pós-DONE)
1. `pytest -v -m "not network"` (`rc=0`): todos os **81 testes existentes** (`local` default) + nova suíte `tests/test_marco9_offline.py` cobrindo:
   - Migração de DB legado + backup `.pre-f3.bak` via `sqlite3.backup()` (preservando dados WAL).
   - Bootstrap único (`409` na 2ª tentativa), CLI/env bootstrap, registro `pending`, anti-enumeração no login, aprovação/rejeição/desativação com revogação imediata de sessão, proteção do último admin ativo, troca de senha e reset 1x atômico/expirado.
   - **Introspecção de `app.routes` (A5):** 100% das rotas `/api/*` presentes na matriz explícita de permissões (zero rota órfã).
   - Matriz completa (anônimo vs user A vs user B vs admin) em recursos, downloads PNG/KMZ/PDF/`.ant` (`404` + `Cache-Control: private, no-store`), `JobManager` (A1), FKs anti-IDOR + `POST /population` (A2), invariante bidirecional `is_public` `400`/`409` (A3), teto de resolução `alta`, `export-csv`, `home_site_id` isolado e `/api/health` sanitizado em `multiuser`.
   - PDF combinado sem sobreposição em `"População Coberta (sem dupla contagem)"` (`pdftotext -enc UTF-8`, `0 ?`) + confirmação visual/dimensional com `pdftoppm`.
2. `requirements.txt`, `rf.py` e `start.bat` (65/65 CRLF) inalterados; zero binários temporários em `verificacao/`.
