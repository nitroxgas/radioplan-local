# DECISÃO — Hotfix Fase 3.3 (Satélite Esri como mapa base padrão)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA — escopo enxugado após George confirmar que `53b462b` resolveu o 403 do OSM)
- **Base:** `Hotfix Fase 3.2`
- **Autorização:** George Silva via Groku CEO (2026-12-24 21:24–21:26 BRT, `ask-5o7rsc` / `ask-tpgfu3`)

## 1. O que fazer (escopo fechado)
1. **Satélite Esri como mapa base padrão (`frontend/src/App.tsx`):**
   - Alterar `useState<BaseMapId>("osm")` → `useState<BaseMapId>("satellite")` para que o mapa abra por padrão em **Satélite Esri**.
   - Manter todas as 4 opções de mapa base intactas (`OSM Estrada`, `OpenTopoMap`, `Satélite Esri`, `Mapa Claro`), pois o George confirmou que o `53b462b` resolveu o 403 do OSM.
2. **Rebuild do bundle estático servido pelo Python:**
   - Rodar `npm run test:units && npx tsc --noEmit && npm run build` em `frontend/`, atualizando `backend/radioplan/static_app/` (sem sobrar assets antigos em `static_app/assets/` e sem criar `dist/`), para que `git pull` no LXC e no GDeskTRT funcione sem Node.

## 2. O que NÃO fazer
- Não alterar backend (`db.py`, `api.py`, `security.py`, `cli.py`, `deploy/`).
- Não alterar `MapView.tsx` (as 4 camadas continuam funcionando).
- Não fazer `git commit` nem `git push` (EngDir faz após PASS do Eng QA).

## 3. Como provar (Verificação)
- `npm run test:units && npx tsc --noEmit && npm run build` em `frontend/` com `rc=0`, log em `verificacao/hotfix_f3_3_frontend_build.txt`.
- `pytest -q -m "not network"` passando 100% (`99 passed`), log em `verificacao/hotfix_f3_3_pytest_offline.txt`.
- Conferir `static_app/assets/` sem arquivos órfãos antigos e smoke HTTP/CDP confirmando default `"satellite"`.
