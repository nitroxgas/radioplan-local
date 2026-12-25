# DECISÃO — Hotfix Fase 3.1 (Produção LXC + OSM/Basemaps + systemd + Windows pytest)

- **Data:** 2026-12-24
- **Status:** APROVADA (EngDir + Eng QA com H1 incorporado)
- **Base:** `main` @ `45dacdb`
- **Autorização:** George Silva via Groku CEO (2026-12-24 20:59 BRT)

## 1. O que fazer (escopo fechado)
1. **OSM `403 Access blocked` + CSP de todos os 4 basemaps (`backend/radioplan/security.py`):**
   - Alterar `"Referrer-Policy": "same-origin"` para `"Referrer-Policy": "strict-origin-when-cross-origin"` em `build_security_headers()`.
   - Incluir em `img-src` e `connect-src` do `CSP_HEADER_VALUE` os **4 domínios reais de `frontend/src/components/MapView.tsx`**:
     - `https://tile.openstreetmap.org` e `https://*.tile.openstreetmap.org`
     - `https://*.tile.opentopomap.org`
     - `https://server.arcgisonline.com`
     - `https://*.basemaps.cartocdn.com` (**H1** — `MapView.tsx:59`)
   - Atualizar/expandir os testes em `tests/test_marco11_offline.py` para assertar `Referrer-Policy == "strict-origin-when-cross-origin"` e a presença dos **4 domínios** em `img-src` e `connect-src`.
2. **Ordem de `EnvironmentFile` no `deploy/radioplan-local.service`:**
   - Mover `EnvironmentFile=-/etc/radioplan-local.env` para **depois** de todas as diretivas `Environment=` defaults (`RADIOPLAN_HOST`, `RADIOPLAN_PORT`, `RADIOPLAN_DATA_DIR`), garantindo que `/etc/radioplan-local.env` sobrescreva os defaults (ex.: `RADIOPLAN_HOST=0.0.0.0`).
   - Adicionar teste em `tests/test_marco11_offline.py` garantindo que `EnvironmentFile=` aparece **após** a última diretiva `Environment=` em `deploy/radioplan-local.service`.
3. **Paridade 95/95 no Windows (`tests/test_marco9_offline.py`):**
   - Adicionar `encoding="utf-8"` na chamada `subprocess.check_output(["pdftotext", "-enc", "UTF-8", str(pdf_file), "-"], text=True, encoding="utf-8")` em `test_m9_4_combined_pdf_kv_table_no_overlap` (linha ~717).

## 2. O que NÃO fazer
- Não alterar `frontend/` nem rebuildar `static_app/`.
- Não relaxar nenhuma outra diretiva de CSP (`default-src 'self'`, `script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri 'self'`) nem mexer em CSRF, Origin/Referer, rate limit, cotas ou auth.
- Não fazer `git push` (EngDir faz após PASS do Eng QA).

## 3. Como provar (Verificação)
- `pytest -q -m "not network"` passando 100% (95+ testes), log em `verificacao/hotfix_f3_1_pytest_offline.txt`.
- Validação de `deploy/radioplan-local.service` (`systemd-analyze --user verify` ou parse de ordem `Environment=` antes de `EnvironmentFile=`) + smoke HTTP local (`/`, `/api/health`) verificando `Referrer-Policy: strict-origin-when-cross-origin` e os 4 domínios no CSP, log em `verificacao/hotfix_f3_1_checks.txt`.
- `git diff --stat` restrito apenas aos arquivos do hotfix.
