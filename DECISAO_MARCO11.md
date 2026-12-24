# DECISAO_MARCO11 — Fase 3 / Marco 11 (Final): Hardening Internet LXC, Rate Limit, Cotas, Deploy LXC/NPM & Polimentos NB1–NB3 (`RadioPlan Local`)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA com ajustes C1–C6)
- **Pasta / Repo:** `/workspace/radio-mobile-clone/app` · `https://github.com/nitroxgas/radioplan-local` (branch `main`, base `df039a1`)
- **Cenário de produção fechado pelo George:** mesmo LXC do MeshMonitor (porta `8765` vs `3001`), atrás do **Nginx Proxy Manager do Home Assistant** em outro IP da LAN.

## O que fazer

### M11-0 — Polimentos NB1–NB3 do Marco 10
- **NB1 (`frontend/package.json`):** incluir `src/lib/authHelpers.test.ts` no script `test:units` (zero dependência nova).
- **NB2 (`frontend/src/components/LinksTab.tsx`):** esconder o bloco `"Salvar parâmetros atuais como preset..."` / `+ Preset` quando visitante anônimo (`!auth.authenticated`).
- **NB3 (`frontend/src/App.tsx`):** limpar `authMe` no mesmo batch de `setSites([])` no logout para eliminar a 1 chamada `401` transitória em `GET /api/integrations/meshmonitor/links`.

### M11-1 — CSRF, `Origin`/`Referer`, `TRUSTED_PROXIES` & Headers de Segurança (`backend/radioplan/security.py`, 100% stdlib — C1, C2, C4, C6)
- **CSRF (ativo em `multiuser`; desligado em `local` — C1, C6):**
  - Exigir header `X-CSRF-Token` igual a `session.csrf_token` (`hmac.compare_digest`) em **todas** as mutações (`POST`/`PUT`/`PATCH`/`DELETE`) autenticadas por cookie, incluindo `POST /api/auth/logout`, `POST /api/sites/import-csv` (multipart) e `POST .../export.pdf` (blob), retornando `403` quando ausente/inválido.
  - Frontend (`api.ts`): guardar `csrf_token` apenas em memória (atualizado em `/api/auth/me`, `/api/auth/login`, `/api/auth/bootstrap`, limpo no logout — nunca em `localStorage`/`sessionStorage`) e enviar `X-CSRF-Token` em toda mutação.
- **`Origin`/`Referer` (C1):** quando `RADIOPLAN_ALLOWED_ORIGINS` (CSV) estiver configurada, validar em todas as mutações, **incluindo** `/api/auth/login`, `/register`, `/bootstrap` e `/reset-password` (`Referer` apenas como fallback se `Origin` ausente; se `Origin` presente e fora da lista → `403`).
- **`RADIOPLAN_TRUSTED_PROXIES` (C4):** lista CSV de IPs/CIDRs (`ipaddress.ip_network`, default `127.0.0.1,::1`). Somente quando `request.client.host` está na lista, extrair IP real do cliente percorrendo `X-Forwarded-For` **right-to-left** parando no 1º IP fora de `trusted_proxies`, e ler `X-Forwarded-Proto`. Quando `request.client.host` não está na lista, ignorar completamente `X-Forwarded-For` e `X-Forwarded-Proto` (bloqueia spoofing).
- **Headers de segurança em todas as respostas (C2, C4):**
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: same-origin`
  - `Permissions-Policy: geolocation=(), microphone=(), camera=()`
  - `Content-Security-Policy` compatível com MapLibre GL JS: `default-src 'self'`, `script-src 'self'` (sem `*`), `style-src 'self' 'unsafe-inline'`, `worker-src 'self' blob:`, `child-src 'self' blob:`, `img-src 'self' data: blob: https://*.tile.openstreetmap.org https://server.arcgisonline.com`, `connect-src 'self' blob: https://*.tile.openstreetmap.org https://server.arcgisonline.com`, `font-src 'self' data:`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri 'self'`.
  - `Strict-Transport-Security`: emitir **somente** quando `X-Forwarded-Proto=https` via proxy confiável **ou** `RADIOPLAN_COOKIE_SECURE=1` (nunca em HTTP puro `local`).

### M11-2 — Rate Limiting Bounded, Concorrência Atômica & Cotas por Usuário (C3, C6)
- **Rate limiter em memória (thread-safe, sliding window, `max_keys=10_000` com eviction/limpeza de expiradas — C3):**
  - Ativo em `multiuser` por padrão (`RADIOPLAN_RATE_LIMIT_ENABLED`, default `1` em `multiuser`, `0` em `local`).
  - Auth (`/api/auth/login`, `/register`, `/reset-password`, `/bootstrap`): default `10` req / `15 min` por IP real (via `TRUSTED_PROXIES`) + lockout progressivo por `username` após falhas consecutivas de login (resetado após login bem-sucedido); exceder retorna `429` + `Retry-After`.
  - Operações pesadas (`/api/coverages/jobs`, `/api/coverages/combine`, `/api/links/calculate`, `POST .../population`, `POST/GET .../export.pdf`): rate limit suave por usuário (configurável por env) retornando `429` + `Retry-After`.
- **Concorrência atômica no `JobManager` (`multiuser` — C3):**
  - Checar e reservar slot sob `Lock` antes de disparar o worker: máx. `RADIOPLAN_MAX_ACTIVE_JOBS_PER_USER` (default `1` para usuário comum) e `RADIOPLAN_MAX_GLOBAL_ACTIVE_JOBS` (default `2` global). Excesso retorna `429` com mensagem PT-BR clara.
- **Cotas por usuário comum (`multiuser`; admin e `local` ilimitados — C3, C6):**
  - `RADIOPLAN_USER_MAX_SITES` (100), `RADIOPLAN_USER_MAX_LINKS` (100), `RADIOPLAN_USER_MAX_COVERAGES` (30), `RADIOPLAN_USER_MAX_COMBINED` (20), `RADIOPLAN_USER_MAX_ANTENNAS` (30).
  - Validar `RADIOPLAN_USER_MAX_SITES` **também** em `POST /api/sites/import-csv` (`atuais + novos <= cota`, impedindo bypass via CSV em lote). Excesso retorna `403` com mensagem PT-BR clara. Expor cotas efetivas em `GET /api/auth/me`.

### M11-3 — Pacote de Deploy LXC + Nginx Proxy Manager do Home Assistant (C5)
- Atualizar `deploy/radioplan-local.service` preservando `UMask=0077`, `NoNewPrivileges=true` e `PrivateTmp=true` (validado com `systemd-analyze --user verify`), suportando `EnvironmentFile=-/etc/radioplan-local.env` e `RADIOPLAN_HOST`/`RADIOPLAN_PORT`.
- Criar `deploy/radioplan-local.env.example` (somente placeholders, zero segredos reais) documentando: `RADIOPLAN_AUTH_MODE=multiuser`, `RADIOPLAN_HOST=0.0.0.0`, `RADIOPLAN_PORT=8765`, `RADIOPLAN_COOKIE_SECURE=1`, `RADIOPLAN_TRUSTED_PROXIES=127.0.0.1,192.168.1.11`, `RADIOPLAN_ALLOWED_ORIGINS=https://radioplan.exemplo.com.br`, `RADIOPLAN_USER_MAX_RESOLUTION=alta`, cotas e rate limits.
- Criar `deploy/nginx-proxy-manager-ha.md` (linkado no `README.md`) com: passo a passo do Proxy Host no NPM do Home Assistant, bloco Custom Nginx (`Host`, `X-Real-IP`, `X-Forwarded-For`, `X-Forwarded-Proto`, `client_max_body_size 25m`, `proxy_read_timeout 180s`, `proxy_buffering off`), nota explícita de nunca abrir porta `8765` no roteador (apenas 443 via NPM; firewall do LXC restringindo `8765` ao IP do HA/NPM + LAN/Tailscale), exigência de HTTPS para `RADIOPLAN_COOKIE_SECURE=1`, backup WAL-safe (`sqlite3 .backup`) e checklist de auditoria pré-publicação.

## O que NÃO fazer no Marco 11
- Zero novas dependências em `requirements.txt` ou `frontend/package.json` (apenas atualizar o script `test:units` para NB1).
- Não criar `dist/` (build sempre em `backend/radioplan/static_app/`).
- Não alterar `rf.py`, `start.bat`, `GDeskTRT`, nem fazer `git commit`/`git push`.
- Não chamar Awtrix (MUTE).

## Como provar (Gate pós-DONE)
1. `.venv/bin/pytest -v -m "not network"` (`rc=0`): 90 existentes + `tests/test_marco11_offline.py` cobrindo **C1–C6** (CSRF em todas as mutações incl. logout/import-csv/export.pdf, `Origin`/`Referer` incl. auth, `TRUSTED_PROXIES` right-to-left + spoofing rejeitado, headers + CSP + HSTS condicional, rate limit auth `429` + `Retry-After` + lockout + reset após login OK + bounded keys, concorrência atômica de jobs `429`, cotas por usuário incl. `import-csv` `403`, admin/`local` ilimitados).
2. `cd frontend && npm run test:units && npx tsc --noEmit && npm run build` (`rc=0`, **23/23** units rodando direto via `npm run test:units`, `static_app/` atualizado, zero `dist/`).
3. Smoke E2E `uvicorn 127.0.0.1:8765` + Chrome headless CDP em `multiuser` (e `local`) com listener `securitypolicyviolation` no `document`: login, criar/editar/publicar site, alternar mapa OSM **e** Satélite Esri, calcular enlace + baixar PDF, logout sem o `401` do `NB3`, visitante sem bloco de preset do `NB2`, **0 violações de CSP, 0 `console.error`, 0 `pageerror`, 0 HTTP 5xx**, zero processos órfãos.
4. `systemd-analyze --user verify deploy/radioplan-local.service` limpo; zero segredos reais em `deploy/`.
