# Decisão Pré-Código — RadioPlan Local — Marco 1 (Núcleo DEM + RF)

- **Status:** **APROVADA** (pareceres de EngDir, AppForge e Eng QA consolidados em 2026-12-24; AppForge liberado para construir o Marco 1)
- **Data:** 2026-12-24
- **Projeto:** `RadioPlan Local` (`/workspace/radio-mobile-clone/app/`) — app web local moderno em PT-BR inspirado no Radio Mobile Online, Linux + Windows (`GDeskTRT`), zero Docker.
- **Referências:**
  - `/workspace/radio-mobile-clone/MAPEAMENTO.md`
  - `/workspace/radio-mobile-clone/dados-referencia/sites.csv` (23 sites reais do George)
  - `/workspace/radio-mobile-clone/dados-referencia/enlace-calibracao.md` (`Radio link FMDA FLGW *`, Morro das Almas → BitDevsBase, 5,857 km, 919,875 MHz)

## 1. O que fazer (escopo estrito do Marco 1)
1. **Ambiente e dependências (`backend/`):**
   - **Python 3.12+** (alinhado com wheels atuais de `imagecodecs`/`numpy`; box está em 3.13.5), ambiente virtual isolado `.venv`, `requirements.txt` (e/ou `pyproject.toml`) **pinado (`==`)** com wheels binárias padrão para Linux (`manylinux_x86_64`) e Windows (`win_amd64`), provado com instalação `pip install --only-binary=:all:` (zero compilação C++/MSVC).
   - Código portável Linux + Windows: usar `pathlib.Path`, `encoding="utf-8"` explícito, zero dependência de `os.fork()` (paralelismo `spawn`-safe com `if __name__ == "__main__":`).
2. **Módulos em `backend/radioplan/`:**
   - **`coords.py`** (Python puro, sem `pyproj`):
     - Conversões bidirecionais **Decimal ↔ DMS ↔ QRA (Maidenhead 6/8 chars, centro da célula com tolerância explícita de round-trip) ↔ UTM (WGS84)**.
     - **M2:** separar explicitamente `zone: int`, `hemisphere: Literal['N', 'S']` e `mgrs_band: str` (ex. Florianópolis: `zone=22`, `hemisphere='S'`, `mgrs_band='J'`; nunca confundir banda MGRS `S` com hemisfério Sul).
     - **M2 (DMS):** preservar sinal negativo quando `int(deg) == 0` (ex. `-0°30'00"`).
     - Distância geodésica (Vincenty / WGS84), azimute verdadeiro (`TN`, `0°=N` horário) e tilt geométrico (`°`) em ambas as pontas (considerando altura do solo + antena e curvatura da Terra `k=4/3`).
   - **`dem.py`** (`tifffile` + `imagecodecs`, sem `rasterio`/GDAL):
     - Cliente **Copernicus DEM GLO-30 (30 m)** via HTTPS público (`https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{N|S}{lat:02d}_00_{E|W}{lon:03d}_00_DEM/Copernicus_DSM_COG_10_{N|S}{lat:02d}_00_{E|W}{lon:03d}_00_DEM.tif`), com **timeout e retry configuráveis** (M5).
     - **Indexação de tile no Sul/Oeste:** usar obrigatoriamente `math.floor` (nunca `int()`): `-27.5976, -48.4635` → `S28_00_W049_00`; tratar fronteiras inteiras (`-27.0, -48.0`), offset de meio pixel das tags TIFF (`ModelPixelScale`/`ModelTiepoint`) e sanitizar `nodata` (`NaN`/`-32768` nunca pode chegar ao `itmlogic`).
     - **Cache regional atômico** em `data/dem_cache/`: gravação `.tmp` → `os.replace`.
     - **Tiles oceânicos:** gravar marcador `.ocean` (retornando `0.0 m`) **somente em HTTP 404 confirmado**; erros 403/5xx/timeout/DNS devem levantar exceção sem gravar `.ocean`.
     - **Modo `offline=True`:** 0 requests HTTP em cache hit; levantar erro explícito (`TileNotCachedError` ou similar) em cache miss (nunca retornar `0.0 m`).
     - Amostragem de perfil de elevação entre 2 pontos com interpolação bilinear e passo uniforme (precisão em metros configurável).
   - **`rf.py`** (atrás de interface `PropagationEngine`):
     - **M1 (unidades 50 Ω terminada — confirmada em `enlace-calibracao.md`):** `V_rms = sqrt(P_W * 50)`, `0 dBm = 107.0 dBμV (223606.8 μV)`, `-107 dBm = 1.0 μV`, `-117.46 dBm ≈ 0.30 μV`. Conversões bidirecionais `W ↔ dBm` e `dBm ↔ μV`.
     - **M3 (ITM Longley-Rice ponto-a-ponto via `itmlogic==1.2`):**
       - Sem trava artificial de frequência; verificar compatibilidade com `numpy` (fixar `numpy<2` se `itmlogic==1.2` exigir).
       - Formato `pfl` estrito: `[n_intervals, step_m, elev_0, ..., elev_n]` (`len == n + 3`), passo uniforme, ordem TX→RX.
       - Defaults fixos reproduzíveis: polarização `vertical (1)`, `eps=15.0`, `sgm=0.005`, `N_s=301.0`, `climate=5 (Continental Temperate)`, `modvar=12` (ou equivalente broadcast/mobile/p2p documentado), confiabilidade padrão `70%` (tempo/locais/situações documentados).
       - Expor `kwx` e lista `warnings` retornados pelo ITM (nunca silenciar fora de 20 MHz–20 GHz ou `d < 1 km`).
       - Travar identidade contábil: `total_path_loss_db == fspl_db + terrain_loss_db + statistical_loss_db` (com tolerância numérica de ponto flutuante).
     - **M4 (Two-Ray):** especificar e documentar a fórmula do modo `use_two_rays: bool` (modelo de reflexão no solo em linha de visada complementando/ajustando a perda de terreno quando LoS desobstruído, mantendo o mesmo schema de saída sem `NaN`/`Inf` e com teste comparando `use_two_rays=True` vs `False`).
     - **Fresnel e curvatura `k=4/3`:** `h_bulge = d1 * d2 / (2 * k * R_earth)` (unidades coerentes em metros), `F1 = sqrt(lambda * d1 * d2 / (d1 + d2))`, `clearance` com sinal `+` livre / `-` obstruído, `clearance_pct = (clearance_m / F1) * 100` (60% livre = `>= 60%`), identificação da pior obstrução.
     - **Métricas completas do enlace:** EIRP (W e dBm), System Gain (dB), perdas discriminadas (Free Space, Obstruction/Terrain, Statistical, Total), Received Signal (dBm e μV), Fade Margin (dB), distância (km), precisão (m), azimute TN e tilt (°) nas duas pontas.
     - **M4 (4 padrões de antena):** `Omni`, `Ellipse`, `Cardio`, `Yagi` — convenção `azimute 0°=N` horário, `elevação +` para cima, ganho relativo `<= 0 dB` com pico `0 dB` no boresight e parâmetros explícitos (ex. `azimuth_deg`, `tilt_deg`, `h_beamwidth_deg`, `v_beamwidth_deg`, `front_to_back_db`).
   - **`benchmark.py`** (`spawn`-safe com `if __name__ == "__main__":`):
     - Mede tempo de 1 enlace ponto-a-ponto (cache quente) e grade radial `360 × 150` em Florianópolis (single-core e paralelo `ProcessPoolExecutor`, com limite de tempo explícito + projeção caso 1 núcleo passe de 60 s), imprimindo recomendação objetiva para o Marco 2.
3. **Testes e calibração (`tests/`):**
   - **Unitários offline (`-m "not network"`):** cobertura completa de M6 (`coords`, `dem`, `rf`, antenas).
   - **Integração real + calibração (`-m "network"`):** baixa tile real `S28_00_W049_00` em `data/dem_cache/`, valida 0 requests HTTP na 2ª corrida (contador/mock), valida 1 tile oceânico 404 → `.ocean`, e roda o enlace real `Morro das Almas → BitDevsBase` de `/workspace/radio-mobile-clone/dados-referencia/enlace-calibracao.md` imprimindo tabela comparativa (FSPL, Obstruction, Statistical, Total Path Loss, Received Signal dBm/μV, Fade Margin) e documentando o desvio (COP-DEM DSM vs SRTM).

## 2. O que NÃO fazer no Marco 1
- **Não** construir API FastAPI, SQLite nem frontend React ainda (Marcos 2 e 3).
- **Não** usar `rasterio`/GDAL, `pyproj` nem qualquer pacote que exija compilador C++/MSVC.
- **Não** baixar base global de DEM (somente tiles sob demanda).
- **Não** criar arquivos fora de `/workspace/radio-mobile-clone/app/` (exceto leitura de `MAPEAMENTO.md` e `dados-referencia/`).
- **Não** implementar Fase 2 (combinação de coberturas, `.ant` 3D, land cover, população).
- **Não** colocar trava artificial de frequência.
- **Não** tocar no Awtrix (MUTE), não mexer no `GDeskTRT` ainda (execução real no Windows fica `NOT VERIFIED` no Marco 1), não publicar/deployar nada.

## 3. Como provar (Verificação obrigatória — Gate M6 do Eng QA)
1. **Instalação binária limpa (zero C++):**
   - Comando: `cd /workspace/radio-mobile-clone/app && .venv/bin/pip install --only-binary=:all: -r requirements.txt` (ou equivalente)
   - Esperado: `rc=0`, todas as dependências pinadas (`==`) em `requirements.txt`.
2. **Testes unitários offline:**
   - Comando: `cd /workspace/radio-mobile-clone/app && .venv/bin/pytest -v -m "not network"`
   - Esperado: 100% PASS, 0 erros, cobrindo todos os itens de M6:
     - `coords`: 4 quadrantes, `-0°30'00"`, Florianópolis (`zone=22`, `hemisphere='S'`, `mgrs_band='J'`), prova de não confusão com banda MGRS `S`, QRA 6/8 round-trip, distância/azimute/tilt analíticos.
     - `dem`: `floor` (`-27.5976, -48.4635` → `S28_00_W049_00` + bordas `-27.0, -48.0`), bilinear exata em raster sintético, 404 → `.ocean` + `0.0 m`, 500/timeout → erro sem `.ocean`, `offline=True` → erro em cache miss e 0 HTTP em cache hit, `nodata` sanitizado.
     - `rf`: `1 W = 30 dBm`, `0 dBm = 107.0 dBμV (223606.8 μV)`, `-107 dBm = 1.0 μV` (< `1e-3`), FSPL analítico (< `0.05 dB`), F1 e bulge `k=4/3` exatos no ponto médio + pior obstrução em montanha sintética, identidade de perdas + `kwx`, perfil obstruído > perfil livre, Two-Ray on/off, 4 antenas (pico `0 dB`, atenuação fora do eixo), zero `NaN`/`Inf`.
3. **Integração real COP-DEM + calibração (`enlace-calibracao.md`):**
   - Comando: `cd /workspace/radio-mobile-clone/app && .venv/bin/pytest -v -m "network" -s`
   - Esperado: 1ª corrida baixa `S28_00_W049_00` (nível do mar ~0 m / Morro das Almas ~435 m) + 1 tile oceânico 404 → `.ocean`; 2ª corrida com contador HTTP=0 (100% cache local); tabela comparativa contra `Radio link FMDA FLGW *` (`enlace-calibracao.md`).
4. **Benchmark radial:**
   - Comando: `cd /workspace/radio-mobile-clone/app && .venv/bin/python -m radioplan.benchmark`
   - Esperado: `rc=0`, 1 enlace `< 200 ms` (cache quente), tempo real da grade `360×150` (single + paralelo) e recomendação objetiva para o Marco 2.

## 4. Registro de aceite pré-código
- **EngDir:** APROVADA (2026-12-24) — consolidando ajustes do AppForge e M1–M6 do Eng QA + inclusão da calibração real via `dados-referencia/enlace-calibracao.md`.
- **AppForge:** ACEITE registrado (2026-12-24) com `Python 3.12+`, `tifffile`+`imagecodecs`, `coords.py` puro, `--only-binary=:all:`, `kwx` exposto.
- **Eng QA:** APROVO COM AJUSTES M1–M6 (2026-12-24) — todos incorporados acima.
