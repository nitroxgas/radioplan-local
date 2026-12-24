# Decisão Pré-Código — RadioPlan Local — Marco 2 (API FastAPI + SQLite + CSV + Cobertura PNG/KMZ)

- **Status:** **APROVADA** (pareceres de EngDir, AppForge e Eng QA consolidados em 2026-12-24; AppForge liberado para construir o Marco 2)
- **Data:** 2026-12-24
- **Base:** Marco 1 `APROVADO` e versionado em `https://github.com/nitroxgas/radioplan-local` (`main`, commit `cad4720`).
- **Referências:** `/workspace/radio-mobile-clone/MAPEAMENTO.md` e (localmente para validação, fora do git) `/workspace/radio-mobile-clone/dados-referencia/sites.csv`.

## 1. O que fazer (escopo estrito do Marco 2)
1. **Endurecimento do Marco 1 (`backend/radioplan/dem.py`, N3–N5 do Eng QA):**
   - **N3:** preencher `nodata` sem `np.roll` dando wrap na borda oposta do tile (vizinho válido sem wrap).
   - **N4 (K4):** tile 100% `nodata` deve levantar **`DemError` explícito** (comportamento único, nunca silenciar como `0.0 m`).
   - **N5:** `.tif` corrompido em cache deve levantar **`DemError`** (nunca `IndexError`).
2. **Persistência SQLite (`backend/radioplan/db.py`, arquivo padrão `data/radioplan.db`):**
   - `sqlite3` nativo (sem ORM), `PRAGMA journal_mode=WAL`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`, conexões curtas por operação com `timeout=10.0` e fechamento explícito (portável no Windows sem lock residual em `*.db-wal`).
   - Schema idempotente na inicialização:
     - `sites` (`id`, `name`, `lat`, `lon`, `elevation_m`, `group_name`, `description`, `zoom`, `is_home`, `created_at`, `updated_at`).
     - `presets` (seed automático idempotente em PT-BR com 6 presets: **LoRa 915 MHz / Meshtastic (BR — 919,875 MHz)**, **LoRa 915 MHz LongFast**, **VHF 144 MHz**, **UHF 433 MHz**, **Wi-Fi 2,4 GHz**, **Wi-Fi 5,8 GHz** + CRUD de presets do usuário).
     - `links` (enlaces salvos: `tx_site_id`/`rx_site_id` com **`ON DELETE SET NULL`** + snapshot de coordenadas/nome, parâmetros RF, último resultado resumido).
     - `coverages` (coberturas salvas: `site_id` com **`ON DELETE SET NULL`** + snapshot de coordenadas/nome, parâmetros, resolução, bounds `north/south/east/west`, `weak_area_km2`, `strong_area_km2`, `total_area_km2`, paths relativos em `data/coverages/<id>/` para `overlay.png`, `grid.npz` e `export.kmz`).
   - **K4:** `POST /api/sites/{id}/set-home` em transação atômica única (`is_home=0` + `is_home=1`); `DELETE /api/coverages/{id}` remove `data/coverages/<id>/` com validação contra path traversal.
3. **Import/Export CSV (`backend/radioplan/csv_io.py`):**
   - Auto-detecção por inspeção da 1ª linha não vazia (`;` 8–10 cols → `rmo_semicolon`; cabeçalho reconhecido → `extended`; `,` 3+ cols com lat/lon numéricos → `rmo_comma`):
     - `rmo_semicolon`: `nome;lat;lon;zoom;elev_m;descricao;grupo;qra;utm;''` (aceitar vírgula decimal PT-BR em lat/lon/elev quando delimitador for `;`, normalizando para `.`).
     - `rmo_comma`: `Nome,Latitude,Longitude` (sem cabeçalho).
     - `extended`: com cabeçalho `nome,lat,lon,elevacao_m,grupo,descricao`.
   - Encoding `utf-8-sig` com fallback `latin-1`; validação `lat ∈ [-90, 90]` e `lon ∈ [-180, 180]`; erros por linha reportados com nº da linha sem abortar linhas válidas; chave de duplicata `name` case-insensitive com política `skip` ou `update` (retorno `{imported, updated, skipped, errors}`).
   - Export nos modos `rmo_semicolon`, `rmo_comma` e `extended`.
4. **Cobertura Radial Assíncrona + PNG/KMZ (`backend/radioplan/coverage.py`):**
   - **K5 (mapeamento inverso sem furos):** calcular grade polar `(n_az × n_r)` em lotes de radiais via `ProcessPoolExecutor` (`spawn`-safe, worker top-level recebendo apenas primitivos/dicts + path do cache DEM) e projetar para raster **EPSG:4326 equiretangular** (`row=0` = `north`, `col=0` = `west`, K3) por **mapeamento inverso (pixel → polar)** vetorizado em NumPy com interpolação bilinear e wrap circular `359°↔0°`.
   - 3 presets de resolução: `rapida` (ex. `180×60`), `media` (`360×120`), `alta` (`360×180`).
   - Usa os 4 padrões de antena (`Omni`, `Ellipse`, `Cardio`, `Yagi`) e `ItmPropagationEngine`.
   - **K2 (faixas e áreas km²):** validar `strong_threshold_dbm > weak_threshold_dbm` (HTTP 422 se invertido). `weak_area_km2` = faixa **exclusiva** `[weak, strong)`, `strong_area_km2` = `>= strong`, `total_area_km2 == weak_area_km2 + strong_area_km2`, ponderado por `cos(lat)`.
   - **K1 (campo elétrico `dBμV/m`):** campo incidente no RX (independente de ganho/cabo RX): `E_dBuVm = EIRP_dBm - total_path_loss_db + 20 * log10(freq_mhz) + 77.2157` (equivalente a `P_rx_dBm - G_rx_dBi + L_rx_db + 20 * log10(freq_mhz) + 77.2157`), enquanto `dBm` e `μV` (50 Ω terminada) incluem `G_rx` e `L_rx`.
   - **K3 (`sample`):** `sample(lat, lon)` consistente com o raster/grade polar; fora do raio/bounds retorna `{"out_of_bounds": true, "received_dbm": null, "received_uv": null, "field_strength_dbuvm": null, "band": null}` (nunca `0.0` nem HTTP 500).
   - **K6 (PNG + KMZ):** `overlay.png` RGBA transparente via `Pillow`; `.kmz` ZIP contendo `doc.kml` gerado com `xml.etree.ElementTree` (UTF-8, namespace KML 2.2, auto-escape de `&`/`<`/`>`, `<GroundOverlay>` + `<LatLonBox>` com `north > south` e `east > west`) + `overlay.png`.
   - **K6 (`JobManager`):** limite de 1 job pesado ativo (fila para adicionais), estados `queued|running|completed|cancelled|failed`, progresso monotônico `0..100` protegido por `threading.Lock`, cancelamento checando flag entre lotes + `future.cancel()` nos pendentes, encerramento limpo no `lifespan` do FastAPI, **zero registro no banco e zero arquivo parcial** em `data/coverages/` quando cancelado ou falho.
5. **API FastAPI (`backend/radioplan/api.py`):**
   - Dependências pinadas (`==`) com wheels `--only-binary=:all:` para Linux e `win_amd64`: `fastapi`, `uvicorn` (puro, sem `[standard]`), `pydantic`, `python-multipart`, `pillow`, `httpx` (testes).
   - Endpoints REST `/api/...`:
     - `GET /api/health` (status + métricas do cache DEM: tiles, tamanho MB, modo offline).
     - `GET /api/coords/parse?q=...` (aceita Decimal, DMS, QRA ou UTM; devolve os 4 formatos ou HTTP 422).
     - `GET/POST/PUT/DELETE /api/sites`, `POST /api/sites/{id}/set-home`, `POST /api/sites/import-csv` (aceita `multipart/form-data` ou texto), `GET /api/sites/export-csv` (filtros `?q=`, `?group=`, auto-elevação DEM opcional).
     - `GET/POST/PUT/DELETE /api/presets`.
     - `POST /api/links/calculate` (ao vivo sem salvar, `< 200 ms`), `GET/POST/PUT/DELETE /api/links` (filtros `?q=`, `?freq_min=`, `?freq_max=`).
     - `POST /api/coverages/jobs`, `GET /api/coverages/jobs/{job_id}`, `POST /api/coverages/jobs/{job_id}/cancel`, `GET/DELETE /api/coverages`, `GET /api/coverages/{id}/overlay.png`, `GET /api/coverages/{id}/export.kmz`, `GET /api/coverages/{id}/sample?lat=...&lon=...` (com guarda contra path traversal e 404 limpo).
6. **Higiene Git (`.gitignore`):** incluir `data/`, `*.db*`, `*.sqlite*`, `*.egg-info/`, `.venv/`, `dados-referencia/`.

## 2. O que NÃO fazer no Marco 2
- **Não** construir frontend React/Vite/MapLibre ainda (Marco 3).
- **Não** usar Redis, Celery, Docker, SQLAlchemy, `uvicorn[standard]` ou dependências que compilem C++ no Windows.
- **Não** implementar Fase 2 (combinação de coberturas, `.ant` 3D, uso do solo, população).
- **Não** commitar nem dar `git push` antes do **PASS** do Eng QA; nunca subir `dados-referencia/` ou `data/`.
- **Não** tocar no Awtrix (MUTE) nem no `GDeskTRT`.

## 3. Como provar (Verificação obrigatória — Gate K7 do Eng QA)
1. **Instalação binária limpa:**
   - `cd /workspace/radio-mobile-clone/app && .venv/bin/pip install --only-binary=:all: -r requirements.txt` → `rc=0`, todas pinadas (`==`), wheels `win_amd64` confirmáveis.
2. **Testes unitários + API offline (`pytest -v -m "not network"`):**
   - `rc=0`, 100% PASS cobrindo todos os itens de K7:
     - N3–N5 (`dem.py`): `nodata` sem wrap de borda, tile 100% `nodata` → `DemError`, `.tif` corrompido → `DemError`.
     - `db.py`: init 2x idempotente, `WAL` + `foreign_keys=1`, 6 presets PT-BR sem duplicar, `set-home` atômico (exatamente 1 home), `DELETE` site referenciado sem 500 (`SET NULL`), `DELETE` cobertura remove `data/coverages/<id>/`.
     - `csv_io.py`: round-trip 3 formatos, acentos PT-BR (`utf-8-sig` + `latin-1`), vírgula decimal com `;`, linha inválida reportada com nº da linha sem abortar válidas, duplicatas `skip` e `update`.
     - `coverage.py`: disco uniforme sintético sem furos + wrap `359°↔0°`, área km² vs `π·R²` (±3%) e `total == weak + strong`, PNG RGBA válido (`PIL.Image.open`), KMZ ZIP válido com `doc.kml` parseável (incluindo site com `&`/`<` no nome) + `overlay.png`, `sample` coerente com fórmula `dBμV/m` (< `0.05 dB`) e `out_of_bounds: true` limpo.
     - `api.py` + `JobManager`: CRUD + filtros + `coords/parse` (4 formatos + 422) + `links/calculate` (< 200 ms) + 422 se `strong <= weak` + job completo (progresso monotônico 0→100) + cancelamento determinístico (`cancelled`, sem registro/arquivo parcial).
3. **Integração real em Florianópolis (`pytest -v -m "network" -s`):**
   - `rc=0`: cobertura `rapida` real em Florianópolis (PNG + KMZ + área km² > 0 + `sample` válido) + importação opcional de `dados-referencia/sites.csv` (skip limpo se ausente). Execução real no Windows (`GDeskTRT`) seguirá marcada como `NOT VERIFIED`.

## 4. Registro de aceite pré-código
- **EngDir:** APROVADA (2026-12-24) — consolidando ajustes do AppForge e K1–K7 do Eng QA.
- **AppForge:** ACEITE registrado (2026-12-24) com mapeamento inverso polar→WGS84, fórmula `dBμV/m`, `python-multipart` + `uvicorn` puro, `data/` no `.gitignore`.
- **Eng QA:** APROVO COM AJUSTES K1–K7 (2026-12-24) — todos incorporados acima.
