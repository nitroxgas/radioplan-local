# DECISÃO PRÉ-CÓDIGO — RadioPlan Local · Fase 2 · Marco 6 (Edição Completa + Exportação PDF + PNG com Mapa Base + Resoluções Ultra/Máxima + Polimentos NB1–NB4)

**Status:** APROVADA (EngDir + AppForge + Eng QA — incorporados P1–P6 e parecer do AppForge)
**Data:** 2026-12-24
**Repo:** `https://github.com/nitroxgas/radioplan-local` (privado) · Pasta no box: `/workspace/radio-mobile-clone/app/`
**Responsáveis:** EngDir (decisão) · AppForge (construção) · Eng QA (revisão pré-código + gate pós-DONE)

---

## 1. Objetivo do Marco 6
Entregar os **4 novos requisitos práticos** pedidos pelo George após testar o `RadioPlan Local` no GDeskTRT, somados aos **4 polimentos NB1–NB4** do Marco 5:
1. **Edição completa in-place (ou salvar cópia)** de **Coberturas salvas**, **Enlaces salvos** e **Combinações salvas** (além de Sites e Antenas).
2. **Exportação direta para PDF (`.pdf` real baixável em PT-BR)** de coberturas individuais, combinações e enlaces (mapa, gráfico vetorial de perfil + 1ª Fresnel nos enlaces, legenda e tabela completa de parâmetros/métricas).
3. **Exportação PNG da cobertura com o mapa de fundo** (mapa base atual + overlay + marcadores TX projetados + legenda/área), mantendo o `overlay.png` transparente intacto para o KMZ / Google Earth.
4. **Resoluções maiores na cobertura** (`Ultra` e `Máxima`), com grade, `raster_size` ampliado e tempo estimado na UI, mantendo job assíncrono com progresso e cancelamento rápido (`< 3 s`).
5. **Polimentos NB1–NB4 do Marco 5.**

---

## 2. O que fazer (com ajustes P1–P5 incorporados)

### 2.1 Edição Completa In-Place / Cópia e Atomicidade (P1)
- **Enlaces salvos (`LinksTab.tsx` + `db.py` + `api.py`):**
  - `PUT /api/links/{link_id}` já existe: atualizar para gravar também `tx_antenna_id`/`rx_antenna_id` nas colunas SQLite (NB1) e plugar na UI (`LinksTab.tsx`) com botão **"Editar"** nos enlaces salvos, badge **`Editando: <nome>`**, **"Atualizar enlace"** (`PUT`), **"Salvar como cópia"** (`POST`) e **"Cancelar edição"**.
- **Coberturas salvas (`CoverageTab.tsx` + `coverage.py` + `db.py` + `api.py`):**
  - `PATCH /api/coverages/{coverage_id}`: renomear cobertura sem recalcular (`404` se inexistente).
  - `POST /api/coverages/jobs`: aceitar `replace_coverage_id: int | None = None` (validar existência na submissão → `404` se inexistente).
  - **Atomicidade portável (Windows + Linux):** calcular em `.tmp_<job_id>`, mover para nova pasta `data/coverages/<job_id>`, atualizar a linha `coverages` em transação SQLite verificando `cur.rowcount > 0` (preservando `id` e `created_at`; se foi deletada durante o job, falhar limpo e apagar `<job_id>`) e **só após o commit** remover a pasta antiga (`shutil.rmtree(old_dir, ignore_errors=True)`). Em caso de erro ou cancelamento, o registro e artefatos antigos ficam **100% intactos**.
  - **UX:** botão **"Editar"** em cada cobertura salva carrega 100% dos parâmetros no formulário com badge **`Editando cobertura: <nome>`** e ações **"Recalcular e atualizar"**, **"Calcular como cópia"** e **"Renomear"**.
- **Combinações salvas (`CombineCoveragePanel.tsx` + `coverage_combine.py` + `db.py` + `api.py`):**
  - `PUT /api/coverages/combined/{combined_id}` (atualiza nome, `coverage_ids` e `mode` recalculando atomicamente em pasta nova + commit + remoção da antiga só pós-commit, preservando `id` e `created_at`) e `PATCH /api/coverages/combined/{combined_id}` (renomear ou alterar modo padrão sem recalcular).
  - **UX:** botão **"Editar"** recarrega seleção, nome e modo com **"Atualizar combinação"** (`PUT`) e **"Salvar como nova combinação"** (`POST`).
- **Ordem obrigatória de rotas em `api.py`:**
  - `POST /api/links/export.pdf` **antes** de `/api/links/{link_id}*`;
  - `PUT`/`PATCH`/`GET`/`POST /api/coverages/combined/{combined_id}*` **antes** de `/api/coverages/{coverage_id}*`;
  - SPA fallback `/{full_path:path}` por último.

### 2.2 Exportação Direta para PDF (`.pdf` real UTF-8 PT-BR — P2)
- **Dependência e fonte UTF-8 embutida:**
  - Adicionar `fpdf2==2.9.0` em `requirements.txt` (pure-Python `py3-none-any`, 100% `--only-binary=:all:` Linux + Windows Python 3.12+/3.13+, integra direto com `Pillow==13.0.0`).
  - Versionar `DejaVuSans.ttf` e `DejaVuSans-Bold.ttf` em `backend/radioplan/fonts/` (incluído em `pyproject.toml` como package data) para garantir acentuação PT-BR + símbolos `ç, ã, õ, é, μ, km², °, ≥, —, →` sem mojibake nem dependência de fontes do SO em Linux e Windows.
- **Endpoints (`backend/radioplan/pdf_export.py` + `api.py`):**
  - `POST /api/coverages/{id}/export.pdf` e `GET /api/coverages/{id}/export.pdf` (cobertura individual).
  - `POST /api/coverages/combined/{id}/export.pdf?mode=...` e `GET /api/coverages/combined/{id}/export.pdf?mode=...` (cobertura combinada).
  - `POST /api/links/export.pdf` (enlace atual/calculado, usando `profile` enviado ou recalculando) e `GET /api/links/{id}/export.pdf` (recalcula `profile` via `_run_link`, degradando graciosamente se offline sem tile DEM — gera PDF com aviso no lugar do gráfico, nunca `500`).
- **Validação de `map_image_base64`:** aceitar `data:image/png;base64,...` ou base64 puro, teto **`<= 10 MB`** decodificado (`422` se exceder ou se inválido/corrompido na abertura com `Pillow`); acionar fallback server-side (mapa/overlay limpo com legenda/marcadores) **apenas** quando `map_image_base64` for omitido/`null`.
- **Gráfico de perfil + 1ª Fresnel no PDF de enlace:** desenhado **vetorialmente** direto no `fpdf2` (terreno + curvatura `k=4/3` + LoS + envelope 1ª Fresnel + eixos em km/m + legenda) para nitidez infinita no zoom.

### 2.3 Exportação PNG da Cobertura com Mapa Base (P3)
- `GET /api/coverages/{id}/overlay.png` e `/combined/{id}/overlay.png` permanecem **100% transparentes e intactos** para MapLibre e `export.kmz` (Google Earth).
- **Novo compositor client-side (`frontend/src/lib/mapExport.ts`):**
  - Captura o `<canvas>` WebGL do MapLibre (`preserveDrawingBuffer: true`, CORS confirmado nos 4 estilos atuais) + projeta os marcadores TX (DOM `maplibregl.Marker`) via `map.project([lon, lat])` ajustado ao `devicePixelRatio` para desenhar pinos/rótulos nítidos sobre o mapa + barra inferior/superior com título, legenda (`Fraco`/`Forte` ou `Redundância 1/2/3+`), área em km² e data.
  - Em caso de falha de CORS/offline/WebGL, fallback gracioso compondo `overlay.png` sobre fundo claro + marcadores + legenda sem crash.
  - Botão direto **"Baixar PNG (com mapa)"** (e reutilização do mapa composto ao acionar **"Baixar PDF"**!) em Cobertura Individual e Combinada.

### 2.4 Resoluções Maiores na Cobertura (`Ultra` e `Máxima` — P4)
- Manter chaves retrocompatíveis em `coverage.py` (`"rapida"`, `"media"`, `"alta"`) e adicionar `"ultra"` e `"maxima"`, com `raster_size` explícito por preset (removendo o teto fixo de `720` em `project_polar_to_raster`):
  - `rapida`: `(180, 60)` · `10.800` pts · `raster_size=480` (~3 s)
  - `media` (rótulo UI `"Média (Padrão)"`): `(360, 120)` · `43.200` pts · `raster_size=720` (~8 s)
  - `alta`: `(360, 180)` · `64.800` pts · `raster_size=960` (~15 s)
  - `ultra`: `(720, 240)` · `172.800` pts · `raster_size=1440` (~35–45 s)
  - `maxima`: `(1080, 320)` · `345.600` pts · `raster_size=1920` (~75–90 s)
- Manter lotes pequenos (`10–15` azimutes/lote) no `ProcessPoolExecutor` para que **Cancelar** responda em `< 3 s` mesmo em `maxima`.
- Exibir grade e tempo estimado claramente no seletor da UI.

### 2.5 Polimentos NB1–NB4 do Marco 5 (P5)
- **NB1 (`db.py`):** `create_link` e `update_link` gravam explicitamente `tx_antenna_id` e `rx_antenna_id` nas colunas SQLite além de `params_json`.
- **NB2 (`antennas.py` / `api.py`):** sanitizar `original_filename` com `re.split(r"[/\\]", name)[-1]` (funciona igual em Linux e Windows).
- **NB3 (`LinksTab.tsx`):** traduzir `"Fade Margin"` → `"Margem de Desvanecimento"` e `"Two-Ray em LoS"` → `"Modelo Dois Raios (LoS)"`.
- **NB4 (`api.py` / `rf.py`):** com `tx_auto_align=True` (ou `rx_auto_align=True`) e antena `.ant` selecionada, alinhar o azimute horizontal no azimute do enlace **mantendo a avaliação do plano vertical (`elevation_deg - tilt_deg`)**, garantindo que `auto_align=True` e `auto_align=False` com `azimuth == az_tx` produzam exatamente o mesmo `received_dbm` e `tx_antenna_atten_db` (diferença `< 1e-6 dB`).

---

## 3. O que NÃO fazer neste Marco 6
- NÃO implementar uso do solo/clutter nem população coberta (Marco 7).
- NÃO exigir Chromium, WeasyPrint, wkhtmltopdf, Node.js ou Docker em runtime.
- NÃO quebrar o `overlay.png` transparente do KMZ.
- NÃO criar pasta `dist/` (bundle segue em `backend/radioplan/static_app/`).
- NÃO fazer `git commit`/`git push` antes do **PASS** do Eng QA; NÃO mexer no `GDeskTRT` nem no Awtrix (MUTE).

---

## 4. Como provar (Gate P6 pós-DONE)
1. **Install binário + Build + Git:** `pip install --only-binary=:all: -r requirements.txt` (`rc=0`), `cd frontend && npm ci && npx tsc --noEmit && npm run build` (`rc=0`), bundle em `backend/radioplan/static_app/`, zero `dist/`, fontes TTF em `backend/radioplan/fonts/`, `start.bat` CRLF + `.gitattributes` intactos.
2. **Frontend units (`npm run test:units`):** `rc=0`.
3. **Backend/API offline (`pytest -v -m "not network"`):** `rc=0` (62 anteriores + novos testes P6):
   - Edição in-place (`PUT /api/links/{id}`, `PATCH /api/coverages/{id}`, `POST /api/coverages/jobs` com `replace_coverage_id`, `PUT`/`PATCH /api/coverages/combined/{id}`), preservando `id`/`created_at`, `404` para inexistentes, e **teste de cancelamento de `replace_coverage_id` provando que registro e artefatos antigos ficaram 100% intactos**;
   - PDF real (`application/pdf`, `%PDF-`, texto extraído via `pdftotext` provando PT-BR acentuado + `≥`/`μ`/`°` sem `?`/mojibake) para cobertura individual, combinada (`best_signal` + `overlap`) e enlace (com perfil vetorial + Fresnel, `POST` e `GET`, com `map_image_base64` e fallback server-side), + `422` para base64 inválido / `> 10 MB`;
   - Preservação do `overlay.png` transparente e `export.kmz` válido;
   - Resoluções `ultra` e `maxima` aceitas, grade/raster corretos e cancelamento limpo sem órfãos;
   - NB1 (`tx_antenna_id`/`rx_antenna_id` nas colunas SQLite), NB2 (`\` sanitizado no Linux), NB4 (`auto_align=True` == manual no `az_tx` com `< 1e-6 dB`).
4. **Integração real (`pytest -v -m "network"`):** `rc=0`.
5. **Smoke `uvicorn` (`127.0.0.1:8765`) + Chrome headless/CDP:** testar edição in-place (enlace, cobertura, combinação), download de PDF (cobertura individual, combinada e enlace), geração de **PNG com mapa base** (sem `SecurityError`, imagem válida com pixels não vazios e legenda/marcador), seletor com `Ultra`/`Máxima` mostrando grade e tempo estimado, **0 `console.error`, 0 `pageerror`, 0 respostas 4xx**, zero `"Fade Margin"` / `"Two-Ray em LoS"`, zero processos órfãos.
6. **Scripts:** `bash -n start.sh` (`rc=0`) + `start.bat` CRLF intacto.
