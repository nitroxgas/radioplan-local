# DECISÃO PRÉ-CÓDIGO — RadioPlan Local · Fase 2 · Marco 7 (Clutter Floresta/Urbano + População Coberta sob Demanda com Cache Regional + Polimentos NB1/NB2/NB5)

**Status:** APROVADA (EngDir + AppForge + Eng QA — incorporados P-A..P-D e Q1–Q7)
**Data:** 2026-12-24
**Repo:** `https://github.com/nitroxgas/radioplan-local` (privado) · Pasta no box: `/workspace/radio-mobile-clone/app/`
**Base:** Marco 6 commitado em `1e8d97c`
**Responsáveis:** EngDir (decisão) · AppForge (construção) · Eng QA (revisão pré-código + gate pós-DONE)
**Liberação de código:** aprovada pelo EngDir com as decisões fechadas P-A..P-D e os ajustes obrigatórios Q1–Q7.

---

## 1. Objetivo do Marco 7
1. **Clutter (uso do solo)** floresta/urbano aplicado de forma clara, honesta, configurável e **retrocompatível** em enlaces e coberturas.
2. **População coberta sob demanda** (Fraco / Forte / Total) na cobertura individual e na combinada, **sem dupla contagem**, com inclusão no PDF.
3. **Cache regional** em `data/cache/clutter/` e `data/cache/population/`, 100% offline após o cache, com API e UI de status e limpeza.
4. **Polimentos:** NB1 (detecção de canvas vazio/preto com limiar `>= 85%`), NB2 (barra de escala métrica no PNG composto), NB5 (anti-sobreposição de rótulos TX no PNG combinado).

---

## 2. Fontes validadas a partir do box (sondas em 2026-12-24, ~16:10–16:20 BRT)

### 2.1 Clutter / uso do solo — ESA WorldCover 10 m v200 (2021), COG no S3 público
- URL testada: `https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_S30W051_Map.tif`
- `HEAD`: **HTTP 200**, `Accept-Ranges: bytes`, `Content-Length: 60.411.852` (~57,6 MiB), `Last-Modified: 2022-10-26`.
- Estrutura lida por HTTP Range com **`httpx` + `tifffile` + `imagecodecs`** (sem GDAL/rasterio): `36000×36000`, `uint8`, **tiled 1024×1024**, compressão DEFLATE (8), **COG com 6 overviews** (18000, 9000, 4500, 2250, 1125, 562; páginas com subfiletype 1), EPSG:4326, pixel `1/12000°` (~9,3 m), tiepoint `(-51, -27)`, nodata `0`.
- Leitura só dos blocos necessários: 5 pontos + cabeçalho = **147.418 bytes em 28 requisições Range** (4,6 s); histograma de ~5 km ao redor de Florianópolis tocou 4 tiles internos.
- Classes reais lidas ao redor de Florianópolis (`-27.5954, -48.5480`): ponto central = **50 (construído)**; `-27.5969,-48.5495` = **10 (árvores)**; `-27.58,-48.57` e `-27.59,-48.45` = **80 (água)**. Histograma amostrado (~5 km): 10: 1472 · 30: 330 · 40: 16 · 50: 2634 · 60: 16 · 80: 5444 · 90: 33 · 95: 256.
- Tiles são de **3°×3°**, nomeados pelo canto sudoeste múltiplo de 3 (ex.: `S30W051`). Tile só oceano pode não existir: `S30W030` → **HTTP 404** (tratar como água/sem clutter, com marcador local, igual ao `.ocean` do DEM).
- Sem API key. Licença CC BY 4.0 (atribuir "© ESA WorldCover project 2021").

### 2.2 População — WorldPop
| Fonte | URL | HEAD | Accept-Ranges | Tamanho | Range real? |
|---|---|---|---|---|---|
| WorldPop 2020 constrained BSGM (UNadj) BRA | `https://data.worldpop.org/GIS/Population/Global_2000_2020_Constrained/2020/BSGM/BRA/bra_ppp_2020_UNadj_constrained.tif` | 200 | bytes | 50.812.399 | **Não** — `GET` com `Range` devolve **200** e o arquivo inteiro (testado HTTP/1.1, HTTP/2, sufixo) |
| Caminho citado no pedido (`.../2020/maxar_v1/BRA/...`) | `.../Global_2000_2020_Constrained/2020/maxar_v1/BRA/` | **404** | — | — | — (maxar_v1 só tem países africanos) |
| WorldPop Global_2000_2020 2020 BRA UNadj | `.../Global_2000_2020/2020/BRA/bra_ppp_2020_UNadj.tif` | 200 | bytes | 3.869.065.368 | Não testado; descartado pelo tamanho (~3,9 GB) |
| WorldPop R2025A 2025 BRA 100 m constrained | `.../Global_2015_2030/R2025A/2025/BRA/v1/100m/constrained/bra_pop_2025_CN_100m_R2025A_v1.tif` | 200 | bytes | 479.720.105 | Não (mesmo servidor Apache) |
| R2025A PRT / USA / JPN | mesmo padrão | 200 | bytes | 28,8 MB / 1,51 GB / 109 MB | — |
| 2020 constrained BSGM USA / PRT / JPN / ARG | mesmo padrão | 200 | bytes | 494 MB / 10,6 MB / 48,3 MB / 15,5 MB | — |

- Estrutura do arquivo BRA 2020 constrained: `46814×54172`, `float32`, **striped** (`rowsperstrip=512`), LZW (5), **não é COG**, nodata `-99999`, pixel `0,0008333°` (~100 m), origem `(-73.98958, 5.26458)`.
- **Sanity check real** (decodificando só as strips da janela, 0,18 s, pico ~242 MB RSS): raio de **5 km** ao redor de `-27.5954, -48.5480` → **240.499 pessoas**, 3.610 células com população de 10.365 no raio, célula máxima 1.215. Ordem de grandeza coerente com a área urbana central de Florianópolis (ilha + continente).
- Organização por país **ISO3** (ex.: `BSGM/BRA/`), cobre o mundo por país; sem API key. Licença CC BY 4.0.
- **Consequência honesta:** o servidor WorldPop **não serve Range**, então o cache regional de população é **por país** (download único do arquivo nacional, ex. BRA ~48 MB), com leitura local por strips depois. Não é dataset global, mas países grandes pesam (EUA ~494 MB).

### 2.3 GHSL POP (JRC) — indisponível no momento da sonda
- `https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/` e os tiles `GHS_POP_E2025/E2020_GLOBE_R2023A_4326_3ss` → **HTTP 302** para `https://joint-research-centre.ec.europa.eu/temporary-unavailability-services_en`.
- `human-settlement.emergency.copernicus.eu` e `data.jrc.ec.europa.eu` → mesmo redirecionamento de indisponibilidade.
- `https://ghsl-jrc-data.s3.amazonaws.com/` → 404.
- GHSL seria indexável por tile 10°×10° sem ISO3, mas **não pôde ser validado**; fica como alternativa futura, não como fonte do Marco 7.

### 2.4 Índice país por lat/lon (necessário porque WorldPop é por ISO3)
- Natural Earth admin-0 (domínio público): `ne_110m` 838.726 B, `ne_50m` 3.083.490 B, `ne_10m` 13.287.234 B (GitHub `nvkelso/natural-earth-vector`).
- Teste ponto-em-polígono: Lisboa/NYC/Tóquio corretos; **Florianópolis `-27.5954,-48.5480` cai fora dos polígonos** em 110m, 50m e 10m (fica na baía/canal junto à ilha; ponto a leste `-48.53` cai em BRA). Oceano aberto → nenhum país.
- **Decisão:** empacotar `ne_10m_admin_0_countries.geojson` (ou versão simplificada) em `backend/radioplan/data/` e, quando o ponto não cair em polígono, usar o **país mais próximo até 25 km** (costa/ilhas); além disso, informar "sem dados de população (oceano/fora de país)". Fronteiras: unir população dos países cujo território intersecta o raio da cobertura (caso raro; documentar).

### 2.5 Dependências
- Nenhuma dependência nova necessária: `httpx==0.29.0`, `tifffile==2026.12.12`, `imagecodecs==2026.11.11`, `numpy==2.5.5` já instalados.
- Wheels binários Python 3.13: `tifffile`, `numpy`, `httpx` com wheels cp313/py3-none; `imagecodecs` é **`cp312-abi3`** e tem `manylinux_2_28_x86_64`, `win_amd64`, `win32`, `win_arm64` (abi3 serve para 3.13). Instalação continua `pip install --only-binary=:all: -r requirements.txt`.
- Geometria de país: ponto-em-polígono e distância ao contorno em Python/NumPy puro (sem shapely/pyproj).

---

## 3. O que fazer

### 3.1 Clutter RF (claro, honesto, configurável, retrocompatível)
- Novo módulo `backend/radioplan/clutter.py`: índice de tile 3°, leitura COG por Range (blocos 1024×1024 apenas do bbox), cache de blocos em `data/cache/clutter/`, 404 → classe água.
- **Modelo proposto (terminal + percurso curto, declarado como aproximação, não clutter-loss calibrado):**
  - Perda adicional no terminal RX (e TX quando aplicável) pela classe WorldCover local, com valores padrão editáveis:
    - 10 Árvores **12 dB** · 95 Mangue **10 dB** · 20 Arbustos **5 dB** · 50 Construído **15 dB** · 90 Área úmida **2 dB** · 30/40/60/70/100 **0–1 dB** · 80 Água **0 dB** · nodata **0 dB**.
  - Correção por altura: fator `max(0, 1 - h_terminal / h_ref_classe)` (h_ref padrão: árvores 15 m, construído 20 m), para não penalizar antena acima do dossel/telhado.
  - Escala de frequência suave `sqrt(f_MHz / 900)` limitada a `[0,5; 2,0]`.
  - Opcional (desligado por padrão): perda por trecho final em floresta/urbano nos últimos 200 m.
- **Retrocompatibilidade:** `clutter_enabled: bool = False` em enlaces e coberturas. Desligado → resultados **bit a bit iguais** aos do Marco 6.
- Resultado expõe `clutter_loss_db`, classes TX/RX e fonte; tabela de perdas personalizável via parâmetros e persistida em `params_json`.
- Cobertura: workers leem clutter do cache local (spawn-safe); se faltar bloco e estiver offline, calcular sem clutter naquele ponto e registrar aviso (nunca falhar o job).
- PDF de enlace/cobertura: linha "Clutter (WorldCover 2021, 10 m)" com perda aplicada.

### 3.2 População coberta sob demanda
- Novo módulo `backend/radioplan/population.py`: resolve ISO3 (NE 10m + vizinho mais próximo ≤ 25 km), baixa **uma vez** o arquivo nacional WorldPop 2020 constrained BSGM UNadj para `data/cache/population/<iso3>_ppp_2020_UNadj_constrained.tif` (escrita atômica `.tmp` → `os.replace`), lê só as strips da janela.
- **Sob demanda:** `POST /api/coverages/{id}/population` e `POST /api/coverages/combined/{id}/population`; `GET` devolve o último resultado salvo, se houver. Nada é calculado automaticamente.
- **Método sem dupla contagem:** para cada célula de população (~100 m) cujo centro cai dentro da grade, classificar pela máscara da cobertura:
  - individual: `rx_dbm >= strong` → Forte; `weak <= rx_dbm < strong` → Fraco;
  - combinada: usar `combined_class` da **máscara raster combinada** (`2` Forte, `1` Fraco) para o modo `best_signal`; no modo `overlap`, "Total coberta" = `overlap_count >= 1`, e informar também população em redundância `>= 2` — cada célula conta **uma única vez**.
  - Somar o valor da célula de população (pessoas por célula), ignorando nodata/`<0`.
- Persistir resultado (`population_weak`, `population_strong`, `population_total`, fonte, ano 2020, resolução ~100 m, países usados) em JSON ao lado do grid.
- **PDF:** incluir bloco "População coberta" quando já calculado; se não calculado, "não calculada" (sem disparar download no PDF).

### 3.3 Cache regional + API
- `GET /api/cache/regional/status`: por tipo (`clutter`, `population`), arquivos, bytes em disco, regiões (tiles 3° / ISO3), data.
- `DELETE /api/cache/regional/{kind}` (`clutter` | `population` | `all`): limpa só `data/cache/clutter` ou `data/cache/population`, nunca `dem_cache`, coberturas ou banco.
- `POST /api/cache/regional/prefetch` (opcional): baixa a região do bbox informado, com progresso.
- Offline após cache: zero HTTP quando os blocos/país já estão em disco; sem cache e offline → resposta clara (`409`/`424` com mensagem PT-BR), nunca `500`.

### 3.4 Polimentos
- **NB1 (`mapExport.ts`):** `isCanvasBlankOrBlack` passa a retornar verdadeiro quando **`>= 85%`** dos pixels amostrados forem transparentes ou quase pretos (hoje exige 100%). Verificar que mapas reais claros, satélite e escuros continuam abaixo do limiar.
- **NB2:** barra de escala métrica no PNG composto (e no mapa enviado ao PDF), comprimento "redondo" (1/2/5 × 10^n m ou km), calculada por `map.unproject` de dois pontos horizontais × `devicePixelRatio`; no fallback, pela extensão geográfica do overlay desenhado.
- **NB5:** rótulos TX no PNG combinado sem sobreposição: posicionar cada rótulo testando posições candidatas (direita, esquerda, acima, abaixo, diagonais) e escolher a primeira sem colisão com rótulos já colocados nem com outros pinos; se nenhuma servir, deslocar com linha-guia curta.

---

## 4. O que NÃO fazer
- NÃO baixar dataset global (nem mosaico mundial WorldPop, nem Kontur global ~2,4 GB).
- NÃO depender de GDAL/rasterio ou qualquer compilação nativa; NÃO adicionar shapely/pyproj.
- NÃO usar GHSL enquanto o serviço JRC estiver indisponível.
- NÃO exigir Node, Docker, Chromium em runtime.
- NÃO alterar resultados existentes quando clutter estiver desligado; NÃO mudar `overlay.png` transparente nem `export.kmz`.
- NÃO calcular população automaticamente nem disparar download ao abrir PDF.
- NÃO limpar `dem_cache`, coberturas ou banco pela limpeza de cache regional.
- NÃO criar `dist/`; NÃO fazer `git commit`/`git push` antes do PASS do Eng QA; NÃO mexer no GDeskTRT nem no Awtrix.
- NÃO implementar nada antes da aprovação desta proposta.

---

## 5. Análise de UX (diretriz: não clonar o Radio Mobile)
- **Toggle claro "Considerar clutter (floresta/urbano)"** em Enlaces e Cobertura, desligado por padrão, com texto curto: "Perda adicional estimada por árvores/construções (ESA WorldCover 2021, 10 m). Aproximação; não substitui medição."
- **População sob demanda:** botão **"Calcular população coberta"** no cartão da cobertura ativa e da combinação; resultado em três números (Forte / Fraco / Total), com fonte, ano e resolução visíveis: "WorldPop 2020 constrained, ~100 m, ajustado ONU".
- **Status de cache regional** em painel "Dados regionais": espaço ocupado por clutter e por população, regiões em cache, botões **"Limpar cache de clutter"**, **"Limpar cache de população"** com confirmação.
- **Feedback de download:** ao precisar de dados não cacheados, mostrar "Baixando região de clutter…" ou "Baixando população do país (BRA, ~48 MB)…" com progresso/estado; ao usar cache, "Lendo do cache local".
- **Offline:** se faltar dado e não houver rede, mensagem honesta e a operação segue sem clutter/população, sem travar e sem erro vermelho genérico.
- **Avisos honestos:** país costeiro resolvido por proximidade indicado ("país estimado: BRA"); área sem país → "sem dados de população".
- PNG composto: escala métrica legível no canto do mapa; rótulos TX combinados legíveis sem sobreposição.

---

## 6. Como provar (Gate pós-DONE)
1. `cd /workspace/radio-mobile-clone/app && .venv/bin/pip install --only-binary=:all: -r requirements.txt && cd frontend && npm ci && npx tsc --noEmit && npm run build` → `rc=0`, bundle em `backend/radioplan/static_app/`, zero `dist/`.
2. `cd frontend && npm run test:units` → `rc=0` (incluir units de NB1 limiar 85%, NB2 escala, NB5 posicionamento se extraídos em funções puras).
3. `.venv/bin/pytest -v -m "not network"` → `rc=0` (todos os anteriores + `tests/test_marco7_offline.py`):
   - clutter desligado → resultados idênticos ao Marco 6 (enlace e cobertura);
   - clutter ligado com raster WorldCover sintético (classes 10/50/80) → perdas esperadas, correção por altura e frequência;
   - clutter ausente offline → aviso, sem falha;
   - população com raster sintético: individual e combinada, célula em sobreposição contada uma vez; soma = Forte + Fraco;
   - ISO3 por ponto-em-polígono + fallback de proximidade (ponto costeiro de Florianópolis) e oceano;
   - status/limpeza de cache regional sem tocar DEM;
   - PDF com população e clutter em PT-BR via `pdftotext`.
4. `.venv/bin/pytest -v -m "network"` → `rc=0`: WorldCover S30W051 por Range (classes 10/50/80 em Florianópolis) e população BRA (5 km ≈ 240 mil, tolerância a definir).
5. Smoke `uvicorn` `127.0.0.1:8765` (DB/cache temporários) + Chrome headless CDP:
   - NB1 com **bloqueio real de tiles** via CDP (`Network.setBlockedURLs` nos hosts de tiles) → PNG cai no fallback claro;
   - NB2 barra de escala presente e coerente com o zoom;
   - NB5 rótulos TX combinados sem sobreposição (caixas de rótulo sem interseção);
   - toggle clutter em enlace e cobertura alterando resultado e exibindo perda;
   - população individual e combinada sob demanda, sem dupla contagem;
   - painel de cache regional com tamanho e limpeza;
   - 0 `console.error`, 0 `pageerror`, 0 4xx/5xx inesperados, zero processos órfãos.
6. `bash -n start.sh` + `start.bat` CRLF intacto; sem `dist/`; sem commit/push.

---

## 7. Decisões fechadas (P-A..P-D) e Ajustes Obrigatórios (Q1–Q7)

### Decisões fechadas (P-A..P-D)
- **P-A:** Cache de população **por país** em `data/cache/population/`, com download via streaming em disco + lock por ISO3 (Q2).
- **P-B:** Tabela de clutter aprovada como aproximação documentada (`clutter_enabled=False` por padrão); `h_terminal` é explicitamente **AGL** (`tx_height_m`/`rx_height_m`), com validação Pydantic (`0 <= loss_db <= 40`, `h_ref > 0`).
- **P-C:** **NÃO** empacotar `ne_10m` bruto (13,3 MB). Gerar e empacotar em `backend/radioplan/data/countries_50m.json.gz` (~350–600 KB) baseado em `ne_50m` contendo `{iso3, bbox, polygons}` (coordenadas arredondadas para compactação), incluído em `pyproject.toml` (`data/*.json.gz`). Corrigir `ISO_A3 == "-99"` (ex.: `FRA`, `NOR`) usando fallback `ISO_A3` → `ISO_A3_EH` → `ADM0_A3`. Manter fallback de país mais próximo até 25 km para pontos costeiros/ilhas (ex.: Florianópolis → `BRA`) e `None` em alto-mar.
- **P-D:** Fechado em **WorldPop 2020 Constrained BSGM UNadj** (~48 MB BRA), exibindo literalmente `"WorldPop 2020 constrained (UNadj), ~100 m"` na UI e no PDF.

### Ajustes obrigatórios (Q1–Q7)
- **Q1 (Clutter spawn-safe):** prefetch/leitura dos blocos COG do bbox **uma única vez no processo pai** antes do `ProcessPoolExecutor` (respeitando `cancel_event` e gravando cache atomicamente `.tmp` → `os.replace`), passando apenas dados/caminhos read-only aos workers.
- **Q2 (População sem OOM):** baixar WorldPop via `httpx.stream` em chunks direto para `.tmp_<uuid>` → `os.replace` (nunca `resp.content` em RAM), com `threading.Lock` por ISO3; ler GeoTIFF **strip por strip** recortando `[col_min:col_max]` e descartando cada strip antes da próxima.
- **Q3 (Invalidação M6 × M7):** ao executar `replace_coverage_id` ou `PUT /api/coverages/combined/{id}`, garantir que `population.json` antigo não sobreviva à nova geometria/parâmetros.
- **Q4 (Rotas, invariante e limpeza segura):**
  - Registrar `/api/coverages/combined/{combined_id}/population` **antes** de `/api/coverages/{coverage_id}/population` em `api.py`.
  - Invariante `population_strong + population_weak == population_total` na individual e na combinada `best_signal`; no modo `overlap`, `population_total` = células `overlap_count >= 1` contadas uma única vez + `population_redundant` = células `overlap_count >= 2`.
  - `DELETE /api/cache/regional/{kind}` aceita estritamente `{"clutter", "population", "all"}` (`422` fora disso) e nunca toca `dem_cache`, `coverages` ou SQLite.
- **Q5 (Polimentos NB1/NB2/NB5):**
  - **NB1 (`>= 85%`):** provar no Chrome headless/CDP que OSM online e Satélite online mantêm o mapa base (zero falso positivo) e tiles bloqueados offline (`Network.setBlockedURLs`) disparam o fallback claro tanto no PNG quanto no PDF.
  - **NB2:** barra de escala métrica legível no PNG composto (mapa WebGL e fallback).
  - **NB5:** provar com 2 sites próximos que as caixas de rótulo TX no PNG combinado têm interseção zero.
- **Q6 (`tests/test_marco7_offline.py`):** cobrir invalidação de `population.json` após `replace_coverage_id` e `PUT /api/coverages/combined/{id}`, fallback `ISO_A3 = "-99"` (`FRA`/`NOR`) + ponto costeiro de Florianópolis (`<= 25 km` → `BRA`) + oceano (`None`), fallback offline sem cache (`409`/`424` em população, aviso sem falha em clutter, nunca `500`), e `pdftotext` provando linhas de Clutter e População em PT-BR sem `?`/mojibake.
- **Q7 (Fix real do `start.bat`):** substituir a linha 35 (`for /f "usebackq"` quebrado no `cmd.exe`) por checagem direta via `.venv\Scripts\python.exe -c "..."` com `sys.exit(0 if saved == cur else 1)` e `if errorlevel 1 set "NEED_INSTALL=1"`, mantendo `start.bat` 100% CRLF.
