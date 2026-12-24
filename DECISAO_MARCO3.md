# Decisão Pré-Código — RadioPlan Local — Marco 3 (Frontend PT-BR + Empacotamento Linux/Windows)

- **Status:** **APROVADA** (pareceres de EngDir, AppForge e Eng QA consolidados em 2026-12-24; AppForge liberado para construir o Marco 3)
- **Data:** 2026-12-24
- **Base:** Marcos 1 (`cad4720`) e 2 (`0eb604a`) `APROVADOS` e versionados em `https://github.com/nitroxgas/radioplan-local` (`main`).
- **Diretriz explícita do George:** NÃO fazer clone literal engessado do Radio Mobile Online — interface moderna, limpa, em PT-BR, ágil para editar parâmetros, navegar no mapa e inspecionar perfil/Fresnel.

## 1. O que fazer (escopo estrito do Marco 3)
1. **Ajustes cirúrgicos no backend (`coords.py`, `api.py`, `coverage.py`):**
   - **N1 (DMS com espaço):** `parse_coordinate` aceitar também DMS separado apenas por espaço (ex.: `27°35'51.2" S 48°27'49.0" W`), mantendo os 4 formatos sem regressão.
   - **F2 (alternância de faixas no overlay):** `GET /api/coverages/{id}/overlay.png` aceitar query params opcionais `?show_weak=true&show_strong=true`: no padrão (`true/true`) devolve `overlay.png` salvo; quando uma faixa estiver desligada, re-renderiza em memória a partir de `grid.npz`.
   - **Elevação sob demanda para clique/arraste:** endpoint leve `GET /api/dem/elevation?lat=...&lon=...` retornando `{elevation_m, cached}` (em modo offline com tile ausente, retorna erro limpo para a UI degradar graciosamente com aviso + campo manual).
   - **F3 (perfil sincronizado):** confirmar que `/api/links/calculate` devolve os arrays por ponto (`distances_km`/m, `elevations_m`, `bulge_m`, `los_m`, `fresnel_radius_m`, `clearance_m`, `clearance_f1_pct` e `lats`/`lons` ou interpolação geodésica consistente) para sincronizar o cursor do perfil com o marcador no mapa.
   - **F1 (SPA estática em `api.py`):** servir `backend/radioplan/static_app/` em `/` (fallback SPA para `index.html`), registrado por último, garantindo que qualquer `/api/...` inexistente continue retornando **HTTP 404 JSON** (nunca `200 index.html`), com guarda contra path traversal em rotas de arquivo estático.
   - **Regra de durabilidade do box:** build Vite em `build.outDir: '../backend/radioplan/static_app'` (**nunca** `dist/`).
2. **Frontend moderno em PT-BR (`frontend/` — React + TypeScript + Vite + Tailwind + MapLibre GL JS):**
   - **Workspace único centrado no mapa:**
     - Mapa MapLibre GL JS em tela cheia (`preserveDrawingBuffer: true` para impressão limpa — **F6**) com seletor de 4 mapas base (**OSM Estrada**, **OpenTopoMap**, **Satélite Esri**, **OSM Cinza**), controles de zoom/escala e coordenadas do cursor.
     - Barra superior limpa: título `RadioPlan Local`, busca global de sites, seletor de mapa base, botão **Ir para Home**, badge de status do cache DEM (`tiles`, `MB`, modo offline).
     - Painel lateral retrátil com **3 abas**: **Sites**, **Enlaces**, **Cobertura**.
   - **Aba Sites:**
     - Busca instantânea + chips de filtro por **Grupo** (cores distintas no mapa) + destaque do site **Home** + botão "Definir como Home".
     - **Clique no mapa** para criar site e arraste/reposicionamento com preenchimento automático de elevação via `/api/dem/elevation` (degradação graciosa se offline sem tile — **F6**).
     - **Campo único inteligente de coordenadas** (`/api/coords/parse`) aceitando Decimal, DMS (com vírgula ou espaço), QRA ou UTM e exibindo os 4 formatos simultaneamente.
     - **Import/Export CSV** (upload suportando os 3 formatos com resumo `{imported, updated, skipped, errors}` + download em formato compatível Radio Mobile Online ou estendido).
   - **Aba Enlaces:**
     - Seleção TX/RX rápida + **Presets em 1 clique** (LoRa 915 MHz / Meshtastic BR, LoRa LongFast, VHF 144, UHF 433, Wi-Fi 2,4/5,8 + criar/excluir preset próprio).
     - **F5 (edição ágil sem loop/drift nem race condition):** fonte única de verdade em `dBm` para inputs bidirecionais **W ↔ dBm** e **dBm ↔ μV (50 Ω, `V_rms = sqrt(P_W * 50)`)** atualizando o campo irmão apenas no handler de edição (nunca `useEffect` bidirecional); recálculo ao vivo (`/api/links/calculate`, debounce ~150 ms) com **`AbortController` + `requestId` monotônico**. Sem trava de frequência!
     - **Perfil de elevação interativo (SVG/Canvas)** sincronizado com marcador ao vivo na linha do enlace no mapa: terreno, curvatura `k=4/3`, linha de visada (LoS), **1ª Zona de Fresnel (100% e 60%)**, destaque em vermelho nos trechos obstruídos e tooltip com distância, elevação e folga (m e %).
     - Cartão de métricas em PT-BR com semáforo de **Fade Margin**, **Sinal Recebido (dBm + μV)**, EIRP, System Gain, perdas discriminadas (Espaço Livre, Obstrução, Estatística, Total), Azimute TN, Tilt (°) nas duas pontas e exibição de avisos `kwx`.
     - **Múltiplos enlaces simultâneos** no mapa coloridos por Fade Margin (verde/amarelo/vermelho) com filtro por texto e faixa de frequência, "Salvar" e "Salvar como cópia".
   - **Aba Cobertura:**
     - Formulário limpo: Site, Preset/Frequência, Potência (W↔dBm), Alturas TX/Móvel, Antena (`Omni`, `Ellipse`, `Cardio`, `Yagi` com azimute/beamwidth/F-B), Sensibilidade (dBm↔μV), Margem Forte (dB), cores das 2 faixas, alcance (km), resolução (`Rápida` / `Média` / `Alta`).
     - Execução assíncrona com **barra de progresso real (0–100%) e botão Cancelar**.
     - Overlay no mapa (com cache-busting na URL ao trocar cobertura/faixas — **F6**) + **slider de opacidade ao vivo** (`raster-opacity`) + **alternância de faixas Fraco/Forte** (`?show_weak=&show_strong=`) + legenda clara (**dBm + μV + dBμV/m** e áreas **Fraco / Forte / Total em km²**). Documentar em nota curta que o preview MapLibre interpola em Web Mercator (pequeno desvio > 50 km; KMZ/PNG usam EPSG:4326 exato).
     - **Clique em qualquer ponto da cobertura** (`/api/coverages/{id}/sample`): exibe sinal estimado (`dBm`, `μV`, `dBμV/m`, faixa) + botão **"Abrir enlace ponto-a-ponto até aqui"**.
     - **Export PNG**, **Export `.kmz`** e **Relatório Imprimível** (`window.print()` com `@media print` ocultando controles laterais e exibindo mapa via `preserveDrawingBuffer`/snapshot `<img>`, coordenadas Decimal/DMS/QRA/UTM, parâmetros RF e áreas em km²).
3. **Empacotamento Linux + Windows (`GDeskTRT`) + README (F4):**
   - **`backend/radioplan/static_app/` e `frontend/package-lock.json` entram no git** (`frontend/node_modules/` no `.gitignore`) para rodar no Windows sem Node.js.
   - `start.sh` (Linux) e `start.bat` (Windows — `cd /d "%~dp0"`, `py -3` com fallback `python`, checagem Python `>= 3.12`, `--only-binary=:all:`, bind exclusivo `127.0.0.1:8765`, aguarda porta `8765` antes de abrir navegador, zero caminhos Linux).
   - `README.md` enxuto em PT-BR (Linux + Windows).

## 2. O que NÃO fazer no Marco 3
- **Não** emitir build em `dist/` (usar `backend/radioplan/static_app/`).
- **Não** exigir Node.js no Windows (`GDeskTRT`) para rodar o app.
- **Não** implementar Fase 2 (combinação de coberturas, `.ant` 3D, uso do solo, população).
- **Não** commitar `frontend/node_modules/`, `data/`, `.venv/` ou `dados-referencia/`.
- **Não** fazer `git commit`/`git push` antes do **PASS** do Eng QA; não mexer no `GDeskTRT` nem no Awtrix (MUTE).

## 3. Como provar (Verificação obrigatória — Gate F7 do Eng QA)
1. **Build TypeScript + Vite limpo (sem `dist/`):**
   - `cd /workspace/radio-mobile-clone/app/frontend && npm ci && npx tsc --noEmit && npm run build` → `rc=0`, gera `backend/radioplan/static_app/`, zero pasta `dist/`.
2. **Teste de lógica frontend (`W ↔ dBm ↔ μV`):**
   - Script/teste automatizado provando conversões bidirecionais 50 Ω sem loop/drift (coerentes com M1).
3. **Backend + testes offline (`pytest -v -m "not network"`):**
   - `rc=0`, 100% PASS incluindo N1 (DMS com espaço `27°35'51.2" S 48°27'49.0" W`), `GET /` (`200 text/html`), rota SPA (`200`), `GET /api/inexistente` (`404 JSON`), bloqueio de path traversal, `GET /api/dem/elevation` e `show_weak`/`show_strong` no `overlay.png`.
4. **Integração real + smoke `uvicorn` + Chrome headless/CDP:**
   - `cd /workspace/radio-mobile-clone/app && .venv/bin/pytest -v -m "network"` → `rc=0`.
   - Subir `uvicorn radioplan.api:app --host 127.0.0.1 --port 8765`, validar `GET /`, assets JS/CSS (`200`), `/api/health`, `/api/presets`, `/api/coords/parse` e rodar smoke headless com `/usr/bin/google-chrome` (CDP) confirmando montagem da SPA, zero 404 nos assets e **zero `console.error`/`pageerror`** nas 3 abas.
5. **Scripts:** `bash -n start.sh` (`rc=0`) + conferência de `start.bat` (execução real no Windows/`GDeskTRT` segue `NOT VERIFIED`).

## 4. Registro de aceite pré-código
- **EngDir:** APROVADA (2026-12-24) — consolidando ajustes do AppForge e F1–F7 do Eng QA.
- **AppForge:** ACEITE registrado (2026-12-24) com `static_app/` no git, `show_weak`/`show_strong`, `/api/dem/elevation`, smoke Chrome headless/CDP.
- **Eng QA:** APROVO COM AJUSTES F1–F7 (2026-12-24) — todos incorporados acima.
