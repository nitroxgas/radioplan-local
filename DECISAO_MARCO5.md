# DECISÃO PRÉ-CÓDIGO — RadioPlan Local · Fase 2 · Marco 5 (Antenas `.ant` Radio Mobile + Diagramas 2D H/V e 3D + Integração RF)

**Status:** APROVADA (EngDir + AppForge + Eng QA — incorporados A1–A7 e parecer do AppForge)
**Data:** 2026-12-24
**Repo:** `https://github.com/nitroxgas/radioplan-local` (privado) · Pasta no box: `/workspace/radio-mobile-clone/app/`
**Responsáveis:** EngDir (decisão) · AppForge (construção) · Eng QA (revisão pré-código + gate pós-DONE)

---

## 1. Objetivo do Marco 5
Entregar o segundo marco da **Fase 2** do `RadioPlan Local`:
1. **Upload, parser, validação e biblioteca de antenas `.ant`** no formato **Radio Mobile** (além dos 4 padrões embutidos).
2. **Visualizador interativo de diagramas 2D (Horizontal + Vertical, SVG) e 3D (Canvas 2D leve em TypeScript puro)** em PT-BR, sem Three.js/Plotly nem Node em runtime.
3. **Integração real das antenas `.ant` nas Coberturas (`spawn`-safe) e Enlaces**, com ganho direcional/elevação, `tilt_deg`, rotação de azimute ao vivo e degradação segura.

---

## 2. O que fazer (com ajustes A1–A6 incorporados)

### 2.1 Parser e Modelo `.ant` (`backend/radioplan/antennas.py` — A1, A2, A3)
- **A1 — Formatos aceitos estritamente:**
  - `360` valores (`rm_360`): apenas plano H (`0°..359°`), `v_atten_db = None`.
  - `541` valores (`rm_541`): `360` H (`0°..359°`) + `181` V (`-90°..+90°`, índice `0 = -90°`, `90 = 0°` horizonte, `180 = +90°`).
  - `720` valores (`rm_720`): `360` H + `360` V no círculo vertical Radio Mobile (`0° = horizonte frente`, `1°..90° = +1°..+90°`, `270°..359° = -90°..-1°`), mapeado deterministicamente por `v_181[elev + 90] = v_360[elev % 360]` para `elev ∈ [-90, +90]`.
  - Qualquer outra contagem de valores → rejeitar com **`422`** em PT-BR (sem `360+91`).
  - Aceitar vírgula decimal (`,`) ou ponto (`.`), linhas em branco e comentários `;` ou `#` no topo.
- **A2 — Sinal, normalização e métricas determinísticas:**
  - Aceitar todos os valores `>= 0` (atenuação positiva dB) ou todos `<= 0` (ganho relativo negativo → converter `atten = -val` e retornar aviso em `warnings`).
  - **Rejeitar com `422` se houver mistura de valores positivos e negativos**, `NaN`/`Inf`, ou `|val| > 1000`.
  - Normalizar cada plano subtraindo seu mínimo (`min(h_atten) == 0.0`, e `min(v_atten) == 0.0` quando presente).
  - **HPBW (-3 dB):** se `max(atten) < 3.0 dB` (omni), retornar `360.0` (H) / `180.0` (V); fora disso, medir a largura em torno do pico (`argmin`) com interpolação linear nos cruzamentos de `3.0 dB`.
  - **F/B (dB):** fórmula determinística `h_atten[(peak_az + 180) % 360]`.
- **A3 — Upload seguro e round-trip `download.ant`:**
  - Ler no máximo `512 * 1024 + 1` bytes antes de decodificar (`422` se exceder `512 KB`); rejeitar binário (`\x00`); decodificar `utf-8-sig` com fallback `latin-1`; sanitizar `original_filename` via `Path(name).name`.
  - `GET /api/antennas/{id}/download.ant` retorna `text/plain; charset=utf-8` com `Content-Disposition: attachment` e conteúdo que passa 100% em round-trip no próprio parser.

### 2.2 Integração RF (`rf.py`, `coverage.py` — A4, A5)
- **A4 — `CustomAntPattern` sem clamp por F/B + `tilt_deg` + Enlaces:**
  - `CustomAntPattern` sobrescreve `relative_gain_db(azimuth_deg, elevation_deg)` retornando `-(h_atten(rel_az) + v_atten(rel_elev))` (limitado a `<= 0.0`, **sem** clamp por `-front_to_back_db`, preservando nulos laterais profundos), com `rel_az = (azimuth_deg - self.azimuth_deg) % 360.0` (interpolação circular `359°→0°`) e `rel_elev = clamp(elevation_deg - self.tilt_deg, -90.0, +90.0)`.
  - Convenção de `tilt_deg`: negativo = inclinação para baixo (*downtilt*), positivo = para cima, consistente com `rf.py:466-467` e documentado explicitamente na UI.
  - Em `POST /api/links/calculate`: aceitar `tx_antenna_id` / `rx_antenna_id`, `tx_auto_align: bool = True` / `rx_auto_align: bool = True`, `tx_antenna_azimuth_deg` / `rx_antenna_azimuth_deg`, `tx_tilt_deg` / `rx_tilt_deg`. Quando `*_antenna_id` for informado, tem precedência sobre `antenna_type` e **ID inexistente retorna `404`** (nunca fallback silencioso para Omni). Expor **`tx_antenna_atten_db`** e **`rx_antenna_atten_db`** no JSON de `result`.
- **A5 — `coverage.py` `spawn`-safe:**
  - Aceitar `antenna_id` opcional e `tilt_deg` opcional (`0.0`). Passar `custom_h_atten: tuple[float, ...]` e `custom_v_atten: tuple[float, ...] | None` serializáveis dentro de `params_dict` para `_compute_radial_batch` — **zero acesso ao SQLite dentro do worker**. Se `antenna_id` não existir → `404`.

### 2.3 Persistência SQLite e API REST (`db.py`, `api.py` — A5, A6)
- **Tabela `antennas`:** `id`, `name`, `description`, `source_format` (`rm_360`, `rm_541`, `rm_720`), `nominal_gain_dbi`, `h_atten_json`, `v_atten_json`, `hpbw_h_deg`, `hpbw_v_deg`, `front_to_back_db`, `max_atten_db`, `warnings_json`, `original_filename`, `created_at`.
- **Migração idempotente em `init_db()`:** checar `PRAGMA table_info(coverages)` e `PRAGMA table_info(links)` e rodar `ALTER TABLE ADD COLUMN` apenas se faltarem (`antenna_id`, `tilt_deg` em `coverages`; `tx_antenna_id`, `rx_antenna_id` em `links`).
- **Delete resiliente (`DELETE /api/antennas/{id}`):** na mesma transação, executar `UPDATE coverages SET antenna_id = NULL WHERE antenna_id = ?`, `UPDATE links SET tx_antenna_id = NULL WHERE tx_antenna_id = ?`, `UPDATE links SET rx_antenna_id = NULL WHERE rx_antenna_id = ?`, e então `DELETE FROM antennas WHERE id = ?`. Registros antigos continuam abrindo sem `404`/`500`.
- **A6 — Ordem obrigatória de rotas em `api.py`:**
  - Registrar `GET /api/antennas/builtins` (retorna os 4 padrões embutidos `omni`, `ellipse`, `cardio`, `yagi` com arrays `h_atten_db`/`v_atten_db` + métricas para o visualizador 2D/3D), `GET /api/antennas`, e `POST /api/antennas/upload` **ANTES** de `/api/antennas/{antenna_id:int}*` (`GET`, `PATCH`, `DELETE`, `GET .../download.ant`), mantendo o SPA fallback `/{full_path:path}` por último.

### 2.4 Frontend PT-BR + Diagramas Interativos 2D (SVG) e 3D (Canvas 2D) + UX
- **Nova aba `Antenas`** ao lado de `Sites`, `Enlaces` e `Cobertura` (4 abas em PT-BR).
- **Upload drag-and-drop** de `.ant` (com nome, ganho nominal dBi e descrição editáveis + download `.ant` + exclusão) + lista agrupada de **Minhas antenas (.ant)** e **Padrões embutidos** (para a aba já abrir 100% interativa no primeiro acesso!).
- **Diagrama Polar 2D interativo (`AntennaPolar2D.tsx`, SVG):** planos **Horizontal (Azimute)** e **Vertical (Elevação)** lado a lado ou alternáveis, anéis `0 / -3 / -10 / -20 / -30 dB` (escala 40 dB), destaque do feixe `-3 dB` (HPBW), hover mostrando ângulo exato (`°`), atenuação (`dB`) e ganho efetivo (`dBi`), e slider de azimute rotacionando ao vivo.
- **Diagrama 3D interativo leve (`AntennaPattern3D.tsx`, Canvas 2D puro — sem Three.js/WebGL):** malha esférica (`36 × 18` quads), projeção perspectiva + *painter's algorithm*, escala de cor por atenuação, drag yaw/pitch + zoom + botões de vista rápida (`Isométrica`, `Topo (H)`, `Lateral (V)`), e aviso claro em PT-BR quando o `.ant` for só horizontal (estimativa vertical suave).
- **Integração em Cobertura e Enlaces:**
  - Na aba **Cobertura**: seletor agrupado (`Padrões embutidos` / `Minhas antenas (.ant)`), campo `Tilt (°)` com dica `(negativo = inclinação para baixo / downtilt)`, botão 1-clique para aplicar ganho nominal da antena selecionada.
  - Na aba **Enlaces**: opção limpa de escolher antena `.ant` em TX e/ou RX, toggle `"Apontar automaticamente para o enlace"` vs azimute manual + tilt, exibindo a atenuação real por desalinhamento (`tx_antenna_atten_db` / `rx_antenna_atten_db`) no painel de resultados.

---

## 3. O que NÃO fazer neste Marco 5
- NÃO adicionar Three.js, Plotly ou dependências pesadas no `frontend/package.json`.
- NÃO implementar uso do solo/clutter nem população coberta (Marco 6).
- NÃO adicionar dependências Python com compilação nativa nem exigir Node/Docker em runtime.
- NÃO criar pasta `dist/` (bundle segue em `backend/radioplan/static_app/`).
- NÃO fazer `git commit` nem `git push` antes do **PASS** do Eng QA.
- NÃO mexer no `GDeskTRT` durante a construção no box nem acionar Awtrix (MUTE).

---

## 4. Como provar (Gate A7 pós-DONE)
1. **Build e Git:** `cd frontend && npm ci && npx tsc --noEmit && npm run build` (`rc=0`), bundle em `backend/radioplan/static_app/`, zero `dist/`, sem Three.js/Plotly no `package.json`, `start.bat` CRLF + `.gitattributes` intactos.
2. **Frontend units (`npm run test:units`):** `rc=0` (NB6 + utilitários de projeção/rotação polar).
3. **Backend/API offline (`pytest -v -m "not network"`):** `rc=0`, 58 anteriores + novos testes cobrindo:
   - Parser `.ant`: V1 360 (positivo e negativo), V2 541, V3 720 (provando mapeamento `-90°..+90°`), vírgula decimal, comentários `;`/`#`; rejeição `422` de vazio, binário, sinal misto, `NaN`/`Inf`, contagem inválida (incluindo 451) e `> 512 KB`;
   - HPBW H/V (incluindo omni `360°`/`180°`) e F/B em padrões sintéticos com resposta analítica;
   - CRUD `/api/antennas` (`upload`, `builtins`, `list`, `get`, `patch`, `download.ant` com round-trip no parser, `delete`), ordem de rotas sem colisão, `404` para `antenna_id` inexistente em cobertura/enlace;
   - Migração idempotente sobre banco SQLite legado (sem colunas novas) + resiliência pós-`DELETE /api/antennas/{id}`;
   - Integração RF: cobertura `spawn`-safe com `.ant` direcional provando diferença frente vs costas no `grid.npz` igual ao F/B esperado; enlace com `.ant` provando `0 dB` no auto-align, queda exata em dB no `received_dbm` + `tx_antenna_atten_db` ao girar 90°/180°, e downtilt (`tilt_deg < 0`) alinhando com alvo abaixo.
4. **Integração real (`pytest -v -m "network"`):** `rc=0`.
5. **Smoke real `uvicorn` (`127.0.0.1:8765`) + Chrome headless/CDP:** navegar pelas 4 abas (`Sites`, `Enlaces`, `Cobertura`, `Antenas`), subir `.ant` real, validar **SVG 2D H/V** (paths renderizados com geometria não vazia + rotação por azimute), validar **Canvas 3D** via `getImageData` (pixels não vazios/não uniformes + variação real ao trocar vista `Isométrica` → `Topo (H)` → `Lateral (V)`), testar seletor `.ant` em Cobertura e Enlaces, **0 `console.error`, 0 `pageerror`, 0 respostas 4xx**, 100% PT-BR, zero processos órfãos.
6. **Scripts:** `bash -n start.sh` (`rc=0`) + `start.bat` CRLF intacto.
