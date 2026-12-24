# DECISAO_MARCO10 — Fase 3 / Marco 10: UX Multiusuário, Visibilidade Pública, MeshMonitor do Admin & Fix NB1 (`RadioPlan Local`)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA com ajustes B1–B6)
- **Pasta / Repo:** `/workspace/radio-mobile-clone/app` · `https://github.com/nitroxgas/radioplan-local` (branch `main`, base `31b5a23`)

## O que fazer

### M10-0 — Fix NB1 do Marco 9
- Em `multiuser`, `POST /api/auth/register` retorna **`409`** enquanto `count_users() == 0` (`needs_bootstrap=True`), impedindo lockout de `POST /api/auth/bootstrap` e `python -m radioplan.cli create-admin`. Cobrir em teste offline.

### M10-1 — Ajustes leves no backend (fonte única de verdade — B3, B4, B5)
- `GET /api/auth/me` inclui:
  - `max_user_resolution`: string com o teto efetivo para usuário comum (ex.: `"alta"`, conforme `RADIOPLAN_USER_MAX_RESOLUTION`) ou `null` para admin / `local`.
  - `pending_users_count`: inteiro com contagem de usuários `status='pending'` somente quando `role === "admin"`, `0` para demais.
- Todas as respostas de listagem/detalhe de `sites`, `links`, `coverages`, `combined_coverages`, `antennas` e `presets` incluem `can_write` (booleano calculado no backend via `can_write(user, row)`), além de `owner_id` e `is_public`.
- `meshmonitor_config` ganha coluna booleana aditiva `publish_public_sites INTEGER NOT NULL DEFAULT 0` (editável somente por admin):
  - **B3:** quando `publish_public_sites = True`, aplicar `is_public = 1` **somente no `INSERT`** de novos sites criados pela sync; no `UPDATE` de sites já existentes, preservar integralmente o `is_public` atual (nunca republicar um nó que o admin marcou como privado). Cobrir em teste offline.

### M10-2 — UX de Auth, Bootstrap, Visitante Anônimo e Limpeza de Estado (B1, B2, B6)
- Em `auth_mode === "local"`: **zero mudança visual** (experiência local do `GDeskTRT` intacta, sem banner ou botão de login).
- Em `auth_mode === "multiuser"`:
  - Se `needs_bootstrap === true`: tela/modal limpa **"Criar conta Administrador inicial"** (`POST /api/auth/bootstrap`).
  - Se visitante anônimo (`!authenticated`): entra direto no mapa e abas em **modo somente leitura** exibindo apenas recursos `is_public=1`, ocultando botões de criar/editar/excluir/calcular/MeshMonitor/cache, com botão discreto **"Entrar / Cadastrar"** no topo direito e estado vazio claro quando ainda não há itens públicos.
  - **B2:** visitante anônimo **não dispara** chamadas `401` de fundo (`GET /api/coverages/jobs`, `/api/integrations/meshmonitor/*`, `/api/admin/*`, `/api/dem/elevation`, `POST .../population`). Só consultar `/jobs` quando `authenticated === true`; só consultar MeshMonitor/`/api/admin/*` quando `role === "admin"` (ou `local`).
  - Modal unificado **Entrar / Cadastrar / Redefinir senha com código** (auto-cadastro exibe aviso claro de aguardar aprovação do admin; login exibe erro claro para `403` pendente/desativado).
  - Menu da conta no topo direito: nome/papel, **"Trocar senha"**, **"Sair"**, e (para admin) botão **"Usuários"** com badge de `pending_users_count`.
  - **B1:** ao fazer **Sair**, trocar de conta ou receber `401`, limpar integralmente o estado em memória (sites, links, coverages, combined, antennas, presets, jobs, overlays/camadas do mapa, seleção ativa, badge de pendentes) e recarregar `/api/auth/me` + apenas recursos públicos.
  - **B6:** todas as chamadas `fetch` (inclusive downloads/blobs) usam `credentials: "same-origin"`; zero senha/token/reset-code em `localStorage`/`sessionStorage`; código de reset 1x limpo da memória ao fechar o modal, com botão Copiar com fallback caso `navigator.clipboard` indisponível.

### M10-3 — Painel Admin, Visibilidade Pública & MeshMonitor do Admin (B4, B5)
- Modal **Admin → Usuários & Auditoria**:
  - Aba `Usuários`: filtros (`Pendentes`, `Ativos`, `Todos`), ações 1-clique **Aprovar**, **Rejeitar**, **Desativar / Reativar**, **Promover / Rebaixar** (tratando `409` do último admin com mensagem PT-BR clara) e **Gerar código de reset 1x** (exibição única + Copiar com fallback).
  - Aba `Auditoria`: lista de eventos recentes de `GET /api/admin/audit`.
- **Toggle `Público` / Badge `Público` (B5):** em `SitesTab`, `LinksTab`, `CoverageTab`, `CombineCoveragePanel`, `AntennasTab` e listagem/gestão de `presets`:
  - Usar `can_write` do backend como fonte única para mostrar/ocultar botões de edição/exclusão.
  - Admin vê toggle discreto `Público` / `Privado` nos seus itens (tratando `400`/`409` de combinação pública com mensagem PT-BR clara).
  - Usuário comum vê badge discreto `Público` nos itens do admin, sem botões de editar/excluir, podendo usá-los normalmente em seletores TX/RX, cobertura, antenas e combinações privadas.
- **Teto dinâmico de resolução (B4):** em `CoverageTab`, usar a ordem canônica real das resoluções do app (`rapida`, `padrao`, `alta`, `ultra`, `maxima` — sem hardcodar `"alta"`), desabilitando com legenda `"(somente admin)"` qualquer resolução acima de `max_user_resolution` e ajustando automaticamente a seleção atual para `max_user_resolution` se estiver acima do teto.
- **MeshMonitor & Cache regional:** `MeshMonitorModal` visível apenas para admin (ou `local`), com checkbox **"Publicar novos nós importados como públicos"** ligado a `publish_public_sites`; controles de limpeza do cache regional visíveis apenas para admin.

## O que NÃO fazer no Marco 10
- Não implementar ainda rate limit, CSRF middleware ou configs de Nginx Proxy Manager (ficam no Marco 11).
- Zero novas dependências em `requirements.txt` ou `package.json`.
- Não criar `dist/` (build sempre em `backend/radioplan/static_app/`).
- Não mexer em `rf.py`, `start.bat`, `GDeskTRT`, nem fazer `git commit`/`git push`.
- Não chamar Awtrix (MUTE).

## Como provar (Gate pós-DONE)
1. `.venv/bin/pytest -v -m "not network"` (`rc=0`): 87 testes anteriores + nova suíte `tests/test_marco10_offline.py` cobrindo `NB1`, `can_write` em todos os recursos, `max_user_resolution`, `pending_users_count` e `publish_public_sites` (B3: `INSERT` público + `UPDATE` preserva alteração manual para privado).
2. `cd frontend && npm run test:units && npx tsc --noEmit && npm run build` (`rc=0`, `static_app/` atualizado, zero `dist/`).
3. Smoke real `uvicorn 127.0.0.1:8765` + Chrome headless CDP em **ambos os modos**:
   - `local`: abre direto sem tela de login (zero regressão).
   - `multiuser`: bootstrap pela UI → publica site público → logout (B1: estado privado limpo) → visitante anônimo vê só o público em modo leitura com **0 requisições `401`** (B2) → auto-cadastro → aprovação no painel Admin → usuário comum loga, vê site público com badge `Público` sem botão excluir, vê resoluções acima de `max_user_resolution` desabilitadas (B4), cria site privado → **0 `console.error`, 0 `pageerror`, 0 HTTP 5xx**, zero processos órfãos.
