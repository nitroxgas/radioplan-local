# DECISÃO PRÉ-CÓDIGO — RadioPlan Local · Fase 2 · Marco 4 (Combinação de Coberturas + Polimentos NB2–NB6)

**Status:** APROVADA (EngDir + AppForge + Eng QA — incorporados C1–C7 e ajustes do AppForge)
**Data:** 2026-12-24
**Repo:** `https://github.com/nitroxgas/radioplan-local` (privado) · Pasta no box: `/workspace/radio-mobile-clone/app/`
**Responsáveis:** EngDir (decisão) · AppForge (construção) · Eng QA (revisão pré-código + gate pós-DONE)

---

## 1. Objetivo do Marco 4
Entregar o primeiro marco da **Fase 2** do `RadioPlan Local`:
1. **Polimentos NB2–NB6 da Fase 1** anotados pelo Eng QA (sem quebrar contratos existentes).
2. **Combinação de múltiplas coberturas** (backend + persistência SQLite + export PNG/KMZ + frontend PT-BR integrado ao mapa MapLibre em tela cheia), com melhorias explícitas de usabilidade (UX) em relação ao Radio Mobile Online.

---

## 2. O que fazer (com ajustes C1–C6 incorporados)

### 2.1 Polimentos NB2–NB6 da Fase 1 (C6)
- **NB2 (`start.bat` + `.gitattributes`):**
  - Calcular SHA256 de `requirements.txt` via `.venv\Scripts\python.exe -c "import hashlib, pathlib; ..."` (não usar `certutil`, cuja saída varia por locale do Windows).
  - Comparar com `.venv\.req_sha256` e rodar `pip install --only-binary=:all: -r requirements.txt` sempre que `.venv\Scripts\uvicorn.exe` não existir OU o hash divergir; **só gravar `.venv\.req_sha256` após `pip install` retornar `errorlevel 0`**.
  - Manter `start.bat` em **CRLF (`\r\n`)** e ASCII seguro, e criar `.gitattributes` com `*.bat text eol=crlf` para o Git nunca reverter para LF.
- **NB3 (`LinksTab.tsx`):** ao invalidar o formulário, executar `abortControllerRef.current?.abort()` **e** `requestIdRef.current += 1` antes de limpar o resultado (`setResult(null)`), eliminando race condition teórica.
- **NB4 (PT-BR 100%):** traduzir `"System Gain"` → `"Ganho do Sistema"` (`LinksTab.tsx`) e usar mapa centralizado de status (`queued`→`Na fila`, `running`→`Calculando`, `completed`→`Concluída`, `cancelled`→`Cancelada`, `failed`→`Falhou`) em `CoverageTab.tsx` e nos novos componentes de Combinação (zero strings em inglês na UI).
- **NB5 (`coords.py`):**
  - Ajustar o splitter do bloco DMS com símbolos para aceitar hemisfério **antes ou depois** do grau (`S 27°35'51.2" W 48°27'49.0"` e `27°35'51.2" S 48°27'49.0" W`).
  - Inserir parser de DMS sem símbolos (`27 35 51.2 S 48 27 49.0 W` e `S 27 35 51.2 W 48 27 49.0`) **antes** do bloco Decimal, exigindo 3 grupos `(deg, min<60, sec<60)` + par de hemisférios `N/S` e `E/W`, validando `lat ∈ [-90, 90]` e `lon ∈ [-180, 180]`, mantendo regressão 100% de Decimal, DMS com símbolos, QRA Maidenhead e UTM (`22J ...` / `22S ...`).
- **NB6 (`rfUnits.ts` / `LinksTab.tsx`):** criar `formatWatts()` dedicado apenas na camada de exibição (`>= 0.001 W` em decimal limpo; `< 0.001 W` em notação científica limpa `toExponential(2)`, ex.: `-107 dBm` → `2.00e-14`, nunca `"0"`), mantendo `dBm` como fonte única de verdade sem sobrescrever `dBm` em render/focus nem introduzir drift bidirecional.

### 2.2 Combinação de Múltiplas Coberturas (C1–C5)
- **C1 — Re-amostragem raster-para-raster EPSG:4326 sobre `grid.npz` existente:**
  - `grid.npz` de `coverage.py` salva o raster EPSG:4326 (`rx_dbm`, `e_dbuvm`, `north/south/east/west`, `lat0`, `lon0`, `max_range_m`, thresholds, `freq_mhz`). A combinação faz re-amostragem **raster-para-raster** (pixel `(lat, lon)` da grade comum → `(row, col)` fracionário no `rx_dbm` de cada cobertura, com interpolação bilinear mascarada ignorando vizinhos `NaN` / fallback *nearest* nas bordas para não encolher o contorno), 100% compatível com coberturas da Fase 1 e sem recalcular RF/ITM (`< 2 s` em NumPy).
  - Validação em `POST /api/coverages/combine`: exigir `>= 2` IDs **únicos** (rejeitar `< 2` ou duplicados como `[1, 1]` com `422`), teto de sanidade `<= 20` coberturas, existência na tabela `coverages` e integridade do `grid.npz` (`400`/`422` claro em PT-BR se faltar).
- **C4 — Grade comum proporcional, teto de dimensão e antimeridiano:**
  - Calcular bounding box união (`north`, `south`, `east`, `west`). Rejeitar com `422` se `east - west > 180°` (antimeridiano).
  - Calcular `(width, height)` proporcional a `(east - west) * cos(lat_mid)` vs `(north - south)` com teto `max(width, height) <= 1024` (e mínimo `>= 64`), garantindo combinação `< 2 s`.
  - Emitir `warnings` no JSON quando o span geográfico exceder `100 km` (nota sobre projeção Web Mercator / perda de resolução).
- **C3 — Semântica `best_signal` vs `overlap`, áreas `cos(lat)` e `gain_km2`:**
  - Para cada cobertura `i`, classificar na grade comum com os **limiares da própria cobertura** em `{0 = sem, 1 = fraco [weak_i, strong_i), 2 = forte >= strong_i}`.
  - Combinar via:
    - `best_class = max_i(class_i)` (`uint8`),
    - `overlap_count = sum_i(class_i >= 1)` (`uint8`),
    - `best_rx_dbm = nanmax_i(rx_dbm_i)` (`float32`).
  - Salvar `combined_class`, `overlap_count`, `best_rx_dbm` e bbox em `data/combined/<id>/combined_grid.npz`.
  - Áreas (convenção K2 exclusiva, ponderadas por `cos(lat)` por linha):
    - `area_weak_km2` (`best_class == 1`),
    - `area_strong_km2` (`best_class == 2`),
    - `area_total_km2` (`area_weak_km2 + area_strong_km2`),
    - `area_overlap_2plus_km2` (`overlap_count >= 2`, invariante `0 <= area_overlap_2plus_km2 <= area_total_km2`),
    - `individual_max_total_km2` (calculado na mesma grade comum ou `gain_km2 = max(0.0, area_total_km2 - individual_max_total_km2)` para garantir `gain_km2 >= 0`).
- **C5 — Persistência SQLite, snapshot resiliente, segurança de arquivos e KMZ:**
  - Tabela `combined_coverages` com `sources_snapshot_json` (id, name, site_name, lat, lon, freq_mhz, max_range_km, total_area_km2 de cada fonte no momento da criação), `coverage_ids_json`, `mode`, bbox, métricas `area_*`, `warnings_json`, cores e `created_at`.
  - Deletar uma cobertura individual (`DELETE /api/coverages/{id}`) **nunca** quebra `GET /api/coverages/combined/{cid}`, `overlay.png` nem `export.kmz` (zero `500`), e os marcadores TX seguem íntegros via `sources_snapshot_json`.
  - Usar helper `resolve_combined_file` com `is_relative_to(base)` (mesmo padrão de `db.py`) e `shutil.rmtree` seguro no `DELETE /api/coverages/combined/{cid}`.
  - `GET /api/coverages/combined/{id}/export.kmz?mode=best_signal|overlap` (default = modo salvo): ZIP com `doc.kml` (UTF-8 via `ElementTree`, `GroundOverlay` com `LatLonBox`, legenda e `Placemark` de todos os sites TX) + `overlay.png`.
- **C2 — Ordem obrigatória de rotas em `api.py`:**
  - Registrar `POST /api/coverages/combine` e todas as `/api/coverages/combined*` **ANTES** de `/api/coverages/{coverage_id}*`, mantendo SPA fallback `/{full_path:path}` por último (F1).
  - Em `GET /api/coverages`, suportar `?q=<texto>&min_freq_mhz=<float>&max_freq_mhz=<float>` e validar `min_freq_mhz <= max_freq_mhz` (`422` se invertido).

### 2.3 Frontend PT-BR + Melhorias Explícitas de UX (não clone literal)
- **Seletor no topo da aba Cobertura (`CoverageTab.tsx`):** `Individual` | `Combinar (N)` sobre o mapa MapLibre em tela cheia.
- **Filtros rápidos na lista de coberturas:** busca instantânea por texto (nome da cobertura/site) + chips de faixa (`Todas`, `VHF`, `UHF`, `915 MHz`, `2.4 GHz`, ou intervalo customizado `Mín–Máx MHz`) + botões **"Selecionar filtradas"** e **"Limpar seleção"**.
- **Combinação em 1 clique + alternância clara de modos (C5):**
  - Modo **`Melhor Sinal (Fraco/Forte)`**: checkboxes Fraco/Forte (com cache-busting na URL) + legenda Fraco/Forte.
  - Modo **`Redundância (Sobreposição)`**: paleta própria distinta (`1 estação` azul `#38bdf8`, `2 estações` roxo `#a855f7`, `3+ estações` laranja `#f97316`), trocando os checkboxes de Fraco/Forte pela legenda de redundância (`1 / 2 / 3+`) para não haver controles inoperantes.
  - Slider de opacidade ao vivo, marcadores destacados de todos os sites TX participantes, cards de métricas (**Área Total**, **Forte / Fraco**, **Sobreposição ≥2 estações**, **Ganho +km²**), botões **Baixar PNG**, **Baixar KMZ**, **Imprimir Relatório** e histórico de combinações salvas (reabrir/excluir).

---

## 3. O que NÃO fazer neste Marco 4
- NÃO implementar upload `.ant` ou diagramas 2D/3D (Marco 5).
- NÃO implementar uso do solo/clutter ou população coberta (Marco 6).
- NÃO adicionar novas dependências Python com compilação nativa nem exigir Node/Docker em runtime.
- NÃO criar pasta `dist/` (bundle segue em `backend/radioplan/static_app/`, versionado no git).
- NÃO fazer `git commit` nem `git push` antes do **PASS** do Eng QA.
- NÃO mexer no `GDeskTRT` durante a construção no box nem acionar Awtrix (MUTE).

---

## 4. Como provar (Gate C7 pós-DONE)
1. **Build e Git:** `cd frontend && npm ci && npx tsc --noEmit && npm run build` (`rc=0`), bundle em `backend/radioplan/static_app/`, zero pasta `dist/`, `start.bat` com CRLF (`\r\n`) + `.gitattributes`.
2. **Testes unitários frontend (`npm run test:units`):** `rc=0`, cobrindo NB6 (`-107 dBm` ≠ `"0"`, round-trip e 20 alternâncias sem drift).
3. **Testes backend/API offline (`pytest -v -m "not network"`):** `rc=0`, 54 testes da Fase 1 + novos testes cobrindo:
   - NB5 (hemisfério prefixado, DMS sem símbolos, rejeição de valores inválidos, regressão 4 formatos);
   - Filtros `GET /api/coverages?q=...&min_freq_mhz=...&max_freq_mhz=...` + `422` se `min > max`;
   - Rota `/api/coverages/combined` sem colisão com `/{coverage_id}`;
   - `POST /api/coverages/combine` (`best_signal` + `overlap` com limiares heterogêneos, `area_total == weak + strong`, `0 <= overlap_2plus <= total`, `gain_km2 >= 0`, rejeição `422` para `< 2` IDs, `[1, 1]`, ID inexistente e span > 180°);
   - Contagem de pixels em `combined/{id}/overlay.png` (`best_signal` com `show_weak`/`show_strong` e `mode=overlap` com classes `1`/`2`/`3+`);
   - `export.kmz` (ZIP + `doc.kml` XML válido + `LatLonBox` + marcadores TX + `overlay.png`);
   - Resiliência pós-`DELETE /api/coverages/{id}` (`GET`, `overlay.png` e `export.kmz` da combinação seguem `200`, zero `500`), seguido de `DELETE /api/coverages/combined/{cid}` limpando banco e disco.
4. **Integração real (`pytest -v -m "network"`):** `rc=0`.
5. **Smoke real `uvicorn` (`127.0.0.1:8765`) + Chrome headless/CDP:** abas `Sites`, `Enlaces` e `Cobertura` (`Individual` + `Combinar`, alternando `Melhor Sinal` ↔ `Redundância`), **0 `console.error`, 0 `pageerror`, 0 respostas 4xx**, zero `"System Gain"` ou status em inglês, zero processos órfãos.
6. **Scripts:** `bash -n start.sh` (`rc=0`), auditoria estática de `start.bat` (CRLF, `.venv\.req_sha256` só pós-pip ok, `--only-binary=:all:`, `127.0.0.1:8765`).
