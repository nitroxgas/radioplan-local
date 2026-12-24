# DECISÃO PRÉ-CÓDIGO + UX REVIEW — RadioPlan Local · Marco 8 (Importação de Nós do MeshMonitor + Pacote LXC/systemd)

**Status:** APROVADA (EngDir + AppForge + Eng QA — incorporados D-1..D-9 e R1–R7)
**Data:** 2026-12-24
**Repo:** `https://github.com/nitroxgas/radioplan-local` (privado) · Pasta no box: `/workspace/radio-mobile-clone/app/`
**Base:** Marco 7 commitado em `db6a70e`
**Responsáveis:** EngDir (decisão) · AppForge (construção) · Eng QA (revisão pré-código + gate pós-DONE)
**Referência técnica:** `/workspace/biblioteca/eletronica-firmware/2026-12-24-meshmonitor-radioplan-local.md` (lida na íntegra)
**Liberação de código:** aprovada pelo EngDir com as decisões fechadas D-1..D-9 e os ajustes obrigatórios R1–R7.

---

## 1. Objetivo do Marco 8
1. Importar/sincronizar **Sites** a partir dos nós do **MeshMonitor** (`Yeraze/meshmonitor`) pela **API REST v1** com token Bearer, tanto por LAN/Tailscale quanto em `http://127.0.0.1:3001` no mesmo LXC (mesmo código).
2. Deduplicar por `(source_id, node_id)` e **nunca sobrescrever edições manuais** do usuário.
3. Preview (`dry-run`) antes de aplicar, botão "Sincronizar agora", "Testar conexão" e sync periódico opcional.
4. Pacote LXC/Linux: unit `systemd`, `start.sh` parametrizável por env e seção de deploy no `README.md`.

---

## 2. Fatos confirmados (somente leitura, 2026-12-24 ~17:10 BRT)

### 2.1 MeshMonitor — código local `/workspace/meshmonitor-radioplan/meshmonitor` (git `2ff171f`, `package.json` 4.18.4-rc3)
- **Endpoint:** `GET /api/v1/sources/{sourceId}/nodes?active=true&sinceDays=N`. `sourceId=default` resolve para a source padrão/mais antiga legível pelo token. Rotas v1 "raiz" (`/api/v1/nodes`) removidas na 4.14.
- **Query (`src/server/routes/v1/nodes.ts`, `listNodesV1`):** `active = (req.query.active === 'true')`; `sinceDays = parseInt(...) : 7`. Com `active=true` → `getActiveNodes(sinceDays)`; sem `active` → `getAllNodes()`.
- **Envelope confirmado:** `{ "success": true, "count": N, "data": [ ...nós ] }`. **Não há paginação** (`limit`/`offset`) nesse endpoint — a lista vem inteira. Erro interno: `500 { success:false, error, message }`.
- **Erros de auth/source (`sourceParam.ts`):** `400` sourceId ausente (`MISSING_SOURCE_ID`); `401` sem token válido; `403` token sem `nodes:read` na source; `404` source inexistente ou `default` sem source acessível. Corpo `{ success:false, error, message }`.
- **Autenticação:** `/api/v1/*` só Bearer `mm_v1_<hex>`; CSRF não afeta GET.
- **Campos do nó (DbNode + `protocol: "meshtastic"` + `uptimeSeconds`):** `nodeNum` (int), `nodeId` (`!075bcd15`), `longName`, `shortName`, `hwModel`, `role`, `latitude`, `longitude` (podem ser `null`), `altitude` (GPS, m), `lastHeard`/`firstHeard` (**Unix segundos**), `positionTimestamp`, `positionPrecisionBits` (0–32, maior = mais preciso), `positionGpsAccuracy`, `positionHdop`, `positionLocationSource`, **`positionOverrideEnabled`**, **`latitudeOverride`**, **`longitudeOverride`**, **`altitudeOverride`**, `positionOverrideIsPrivate`, `mobile` (0/1, moveu >100 m), `isFavorite`, `isIgnored`, `hideFromMap`, `channel`, `sourceId`, `hopsAway`, `viaMqtt`, `protocol`.
  - **Nomes exatos do override:** `latitudeOverride` / `longitudeOverride` / `altitudeOverride` (não `positionOverrideLatitude`). O override **não** substitui `latitude/longitude` na resposta; se privado e sem `nodes_private:read`, os campos `*Override` são removidos.
  - Booleans podem chegar como `true/false` ou `0/1` (SQLite) → normalizar com truthiness.
- **`role`/`hwModel`:** repositório normaliza para número (`src/db/repositories/nodes.ts` ~1987: `Number(...)`); OpenAPI declara string → **aceitar ambos**.
- **Tabela de roles** (`src/constants/index.ts`, enum `meshtastic.Config.DeviceConfig.Role`):

| int | nome | rótulo |
|---|---|---|
| 0 | CLIENT | Client |
| 1 | CLIENT_MUTE | Client Mute |
| 2 | ROUTER | Router |
| 3 | ROUTER_CLIENT | Router Client |
| 4 | REPEATER | Repeater |
| 5 | TRACKER | Tracker |
| 6 | SENSOR | Sensor |
| 7 | TAK | TAK |
| 8 | CLIENT_HIDDEN | Client Hidden |
| 9 | LOST_AND_FOUND | Lost and Found |
| 10 | TAK_TRACKER | TAK Tracker |
| 11 | ROUTER_LATE | Router Late |
| 12 | CLIENT_BASE | Client Base |

- **Tabela hwModel** (`src/utils/hardwareModel.ts`, derivada de `meshtastic/mesh.proto`): `0 UNSET, 1 TLORA_V2, 2 TLORA_V1, 3 TLORA_V2_1_1P6, 4 TBEAM, 5 HELTEC_V2_0, 6 TBEAM_V0P7, 7 T_ECHO, 8 TLORA_V1_1P3, 9 RAK4631, 10 HELTEC_V2_1, 11 HELTEC_V1, 12 LILYGO_TBEAM_S3_CORE, 13 RAK11200, 14 NANO_G1, 15 TLORA_V2_1_1P8, 16 TLORA_T3_S3, 17 NANO_G1_EXPLORER, 18 NANO_G2_ULTRA, 19 LORA_TYPE, 20 WIPHONE, 21 WIO_WM1110, 22 RAK2560, 23 HELTEC_HRU_3601, 24 HELTEC_WIRELESS_BRIDGE, 25 STATION_G1, 26 RAK11310, 27 SENSELORA_RP2040, 28 SENSELORA_S3, 29 CANARYONE, 30 RP2040_LORA, 31 STATION_G2, 32 LORA_RELAY_V1, 33 T_ECHO_PLUS, 34 PPR, 35 GENIEBLOCKS, 36 NRF52_UNKNOWN, 37 PORTDUINO, 38 ANDROID_SIM, 39 DIY_V1, 40 NRF52840_PCA10059, 41 DR_DEV, 42 M5STACK, 43 HELTEC_V3, 44 HELTEC_WSL_V3, 45 BETAFPV_2400_TX, 46 BETAFPV_900_NANO_TX, 47 RPI_PICO, 48 HELTEC_WIRELESS_TRACKER, 49 HELTEC_WIRELESS_PAPER, 50 T_DECK, 51 T_WATCH_S3, 52 PICOMPUTER_S3, 53 HELTEC_HT62, 54 EBYTE_ESP32_S3, 55 ESP32_S3_PICO, 56 CHATTER_2, 57 HELTEC_WIRELESS_PAPER_V1_0, 58 HELTEC_WIRELESS_TRACKER_V1_0, 59 UNPHONE, 60 TD_LORAC, 61 CDEBYTE_EORA_S3, 62 TWC_MESH_V4, 63 NRF52_PROMICRO_DIY, 64 RADIOMASTER_900_BANDIT_NANO, 65 HELTEC_CAPSULE_SENSOR_V3, 66 HELTEC_VISION_MASTER_T190, 67 HELTEC_VISION_MASTER_E213, 68 HELTEC_VISION_MASTER_E290, 69 HELTEC_MESH_NODE_T114, 70 SENSECAP_INDICATOR, 71 TRACKER_T1000_E, 72 RAK3172, 73 WIO_E5, 74 RADIOMASTER_900_BANDIT, 75 ME25LS01_4Y10TD, 76 RP2040_FEATHER_RFM95, 77 M5STACK_COREBASIC, 78 M5STACK_CORE2, 79 RPI_PICO2, 80 M5STACK_CORES3, 81 SEEED_XIAO_S3, 82 MS24SF1, 83 TLORA_C6, 84 WISMESH_TAP, 85 ROUTASTIC, 86 MESH_TAB, 87 MESHLINK, 88 XIAO_NRF52_KIT, 89 THINKNODE_M1, 90 THINKNODE_M2, 91 T_ETH_ELITE, 92 HELTEC_SENSOR_HUB, 93 MUZI_BASE, 94 HELTEC_MESH_POCKET, 95 SEEED_SOLAR_NODE, 96 NOMADSTAR_METEOR_PRO, 97 CROWPANEL, 98 LINK_32, 99 SEEED_WIO_TRACKER_L1, 100 SEEED_WIO_TRACKER_L1_EINK, 101 MUZI_R1_NEO, 102 T_DECK_PRO, 103 T_LORA_PAGER, 104 M5STACK_RESERVED, 105 WISMESH_TAG, 106 RAK3312, 107 THINKNODE_M5, 108 HELTEC_MESH_SOLAR, 109 T_ECHO_LITE, 110 HELTEC_V4, 111 M5STACK_C6L, 112 M5STACK_CARDPUTER_ADV, 113 HELTEC_WIRELESS_TRACKER_V2, 114 T_WATCH_ULTRA, 115 THINKNODE_M3, 116 WISMESH_TAP_V2, 117 RAK3401, 118 RAK6421, 119 THINKNODE_M4, 120 THINKNODE_M6, 121 MESHSTICK_1262, 122 TBEAM_1_WATT, 123 T5_S3_EPAPER_PRO, 124 TBEAM_BPF, 125 MINI_EPAPER_S3, 126 TDISPLAY_S3_PRO, 127 HELTEC_MESH_NODE_T096, 128 MESH_TRACKER_X1, 129 THINKNODE_M7, 130 THINKNODE_M8, 131 THINKNODE_M9, 132 HELTEC_V4_R8, 133 HELTEC_MESH_NODE_T1, 134 STATION_G3, 135 T_IMPULSE_PLUS, 136 T_ECHO_CARD, 137 SEEED_WIO_TRACKER_L2, 138 CROWPANEL_P4, 139 HELTEC_MESH_TOWER_V2, 140 MESHNOLOGY_W10, 141 HELTEC_RC32, 142 HELTEC_RC52, 143 HELTEC_RCC6, 144 SEEED_WIO_TRACKER_L1_PRO_1W, 145 MESHNOLOGY_W12, 146 MESHPAGER_X2, 147 T_CONNECT_PRO, 148 AXIOMETA_GENESIS_MINI, 149 MAKERFABS_NOMAD_TERMINAL, 150 THINKNODE_MX, 151 NODARA, 152 HELTEC_MESH_POCKET_V2, 153 MESHNOLOGY_W15, 154 M5STACK_SOLAR_NODE, 255 PRIVATE_HW`. Modelo desconhecido → exibir `HW_<n>`; `null` → `—`. A tabela é só informativa (descrição), não afeta RF.

### 2.2 RadioPlan Local (`db6a70e`)
- `sites`: `id, name, lat, lon, elevation_m, group_name, description, zoom, is_home, created_at, updated_at`. **Sem UNIQUE em `name`** (só índice `LOWER(name)`); dedup do CSV é por nome CI.
- `Database._connect()` aplica `PRAGMA foreign_keys=ON` em toda conexão; `init_db()` já faz migrações idempotentes via `PRAGMA table_info` + `ALTER TABLE`.
- `delete_site(site_id)` = `DELETE FROM sites` simples. `PUT /api/sites/{id}` usa `SiteUpdate` com `exclude_unset`.
- **Achado:** `GET /api/sites` está registrado **duas vezes** em `api.py` (linhas ~442 e ~446, idêntico). Inofensivo (a primeira vence); proposta: remover a duplicata apenas se o Eng QA concordar (limpeza mínima, sem mudança de comportamento).
- `create_app(db_path, cache_dir, coverages_dir, clutter_cache_dir, population_cache_dir, offline, ...)` permite isolar DB/caches em testes; hoje **não** lê `RADIOPLAN_DATA_DIR`.
- `start.sh`: fixa `--host 127.0.0.1 --port 8765`, abre navegador com `xdg-open`, roda `uvicorn` em background + `wait`. `start.bat` fixa `127.0.0.1:8765`.
- `README.md`: 33 linhas, sem seção de deploy.
- `SitesTab.tsx`: botões "Criar no mapa", "Novo", "Importar" (CSV), "RMO (;)", "Estendido", filtro por texto e chips de grupo.
- `.gitignore` já ignora `/data/` inteiro (logo `data/secrets/` já ficaria fora do git); mesmo assim propor regra explícita `data/secrets/`.
- Dependências: `httpx==0.29.0` presente; `systemd-analyze` 257 disponível no box para validar a unit.
- Não há diretório `deploy/`.

---

## 3. O que fazer

### 3.1 Cliente MeshMonitor (`backend/radioplan/meshmonitor.py`, novo)
- `httpx.Client` síncrono, `Authorization: Bearer <token>`, `Accept: application/json`, timeout padrão `timeout_s=10` (conexão 5 s), `follow_redirects=False` (evita levar o Bearer para outro host em redirect).
- URL: `{base_url}/api/v1/sources/{source_id}/nodes` com `active=true` (padrão) e `sinceDays=<since_days>`. `base_url` sem barra final; validar esquema `http|https`; rejeitar URL com credenciais embutidas (`user:pass@`).
- **Parsing do envelope (tolerante):** dict com `data` lista → usar `data`; senão dict com `nodes` lista → usar `nodes`; senão raiz lista → usar a raiz; senão erro "resposta inesperada do MeshMonitor". `success === false` → erro com `message`. Se no futuro vier paginação (`total`/`offset`/`limit` com mais itens), buscar páginas seguintes até `total` (limite de segurança 50 páginas); hoje não há paginação.
- **Normalização de `role`:** int → nome pela tabela; string numérica (`"2"`) → int; string nome (`"ROUTER"`, `"Router"`, `"router late"`) → maiúsculas + `_` no lugar de espaço/hífen → nome canônico; desconhecido → `ROLE_<valor>`; `null` → `UNKNOWN`.
- **Normalização de `hwModel`:** int → nome; string numérica → int; string nome → maiúsculas; desconhecido → `HW_<n>`.
- **Erros mapeados (mensagem PT-BR, sem token):** `401` "Token inválido ou revogado"; `403` "Token sem permissão nodes:read nesta source"; `404` "Source não encontrada ou URL incorreta"; timeout "Tempo esgotado ao conectar ao MeshMonitor"; conexão recusada/DNS "Não foi possível conectar ao MeshMonitor"; `5xx` "Erro interno do MeshMonitor"; JSON inválido "Resposta inválida". Nenhum erro altera dados.
- `GET /api/v1/sources` usado só por "Testar conexão" (sources legíveis + contagem de nós).

### 3.2 Segurança do token
- **Precedência:** 1) env `RADIOPLAN_MESHMONITOR_TOKEN` (se não vazia) → `token_source="env"`; 2) arquivo `<data_dir>/secrets/meshmonitor.token` → `"file"`; 3) nenhum → `"none"`.
- Arquivo: criado com `os.open(..., O_CREAT|O_WRONLY|O_TRUNC, 0o600)` e `chmod 0600` (Windows: ACL padrão do usuário — documentar). Escrita atômica `.tmp` → `os.replace`. Diretório `secrets/` com `0700` em POSIX. Regra explícita `data/secrets/` no `.gitignore`.
- Endpoints: `PUT /api/integrations/meshmonitor/token` `{token}` (valida prefixo `mm_v1_` e tamanho, grava no arquivo; se a env estiver definida, responde aviso "token da variável de ambiente tem precedência"); `DELETE /api/integrations/meshmonitor/token` remove o arquivo (não mexe na env).
- **Leitura** (`GET .../config` e `.../status`) devolve só `has_token: bool`, `token_source: "env"|"file"|"none"`, `token_mask: "••••" + últimos 4` (ou `null`). Nunca o token.
- **Vazamento zero:** o token nunca é gravado em `radioplan.db` (config e status sem coluna de token), nunca em logs (filtro de redação que troca o valor do token e qualquer `mm_v1_[0-9a-fA-F]+` por `mm_v1_***`), nunca em mensagens de erro/tracebacks devolvidos pela API (mensagens fixas PT-BR), nunca em exports CSV/KMZ/PDF (o sync não coloca token em `description`).
- O token fica **fora** de `radioplan.db` → backups do banco não carregam o segredo.

### 3.3 Schema (migração idempotente em `init_db()`)
```sql
CREATE TABLE IF NOT EXISTS meshmonitor_links (
    source_id TEXT NOT NULL,              -- sourceId configurado (ex.: 'default')
    node_id TEXT NOT NULL,                -- '!075bcd15'
    node_num INTEGER,
    site_id INTEGER REFERENCES sites(id) ON DELETE SET NULL,
    last_synced_name TEXT,
    last_synced_lat REAL,
    last_synced_lon REAL,
    last_synced_group TEXT,
    last_synced_description TEXT,         -- detectar descrição editada manualmente
    last_heard INTEGER,                   -- Unix s
    last_synced_at TEXT,
    raw_role TEXT,                        -- nome canônico normalizado
    raw_hw_model TEXT,
    manual_name INTEGER NOT NULL DEFAULT 0,
    manual_position INTEGER NOT NULL DEFAULT 0,
    manual_group INTEGER NOT NULL DEFAULT 0,
    manual_description INTEGER NOT NULL DEFAULT 0,
    ignored INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (source_id, node_id)
);
CREATE INDEX IF NOT EXISTS idx_mm_links_site ON meshmonitor_links(site_id);

CREATE TABLE IF NOT EXISTS meshmonitor_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    base_url TEXT NOT NULL DEFAULT 'http://127.0.0.1:3001',
    source_id TEXT NOT NULL DEFAULT 'default',
    active_only INTEGER NOT NULL DEFAULT 1,
    since_days INTEGER NOT NULL DEFAULT 7,
    min_precision_bits INTEGER NOT NULL DEFAULT 0,   -- 0 = sem filtro
    skip_mobile INTEGER NOT NULL DEFAULT 0,
    skip_ignored INTEGER NOT NULL DEFAULT 1,
    skip_hidden INTEGER NOT NULL DEFAULT 1,
    skip_meshcore INTEGER NOT NULL DEFAULT 1,
    group_mode TEXT NOT NULL DEFAULT 'single',       -- 'single' | 'by_role'
    sync_interval_min INTEGER NOT NULL DEFAULT 0,    -- 0 = desligado
    timeout_s REAL NOT NULL DEFAULT 10,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meshmonitor_status (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_run_at TEXT,
    last_run_kind TEXT,                              -- 'manual' | 'periodic' | 'test'
    last_result TEXT,                                -- 'ok' | 'error' | 'busy'
    last_error TEXT,                                 -- mensagem PT-BR sanitizada
    last_counts_json TEXT
);
```
- `radioplan.db` continua sem token. Tabelas novas não alteram `sites`.

### 3.4 Proteção de edições manuais
- **Detecção dupla, por campo (nome, posição, grupo, descrição):**
  1. **Na escrita:** `PUT /api/sites/{id}` (e `POST /api/sites/import-csv` com `on_duplicate=update`) → se o site estiver vinculado em `meshmonitor_links` e o novo valor diferir do atual: `manual_name=1`, `manual_position=1` (lat ou lon), `manual_group=1`, `manual_description=1`.
  2. **Na leitura do sync:** antes de atualizar, comparar o valor atual do `Site` com `last_synced_*`: se diferente (posição com tolerância `1e-7` grau ≈ 1 cm), marcar o `manual_*` correspondente. Cobre qualquer caminho de edição não previsto.
- **Aplicação:** campo com `manual_*=1` **nunca** é sobrescrito; os demais são atualizados e `last_synced_*` recebe o valor aplicado pelo sync. Valor remoto igual ao atual → nada muda (sem "atualização" fantasma).
- **Elevação:** se a posição mudar pelo sync e `manual_position=0`, recalcular `elevation_m` pelo DEM; DEM indisponível → manter o valor atual. Elevação editada manualmente sem mudar posição — ver D-4.
- **Reverter proteção:** `POST /api/integrations/meshmonitor/links/{node_id}/reset-manual` `{fields:[...]}` limpa flags e volta a seguir o MeshMonitor no próximo sync.
- **Apagar site vinculado:** `delete_site` passa a, na **mesma transação**, executar `UPDATE meshmonitor_links SET ignored=1, site_id=NULL WHERE site_id=?` antes do `DELETE`. (O `ON DELETE SET NULL` fica como rede de segurança, mas sozinho não marcaria `ignored`.) Próximos syncs listam o nó como "ignorado (site apagado pelo usuário)" e não recriam.
- **Reabilitar:** `GET /api/integrations/meshmonitor/ignored` lista ignorados; `POST /api/integrations/meshmonitor/links/{node_id}/unignore` zera `ignored` (o próximo preview mostra como "novo"). UI: seção "Nós ignorados" com botão "Reabilitar".

### 3.5 Mapeamento nó → site
- **Nome:** `longName` (trim, não vazio) → `shortName` → `nodeId`. Truncar a 200 caracteres.
- **Colisão de nome (determinística):** se existir site com mesmo nome CI que **não** seja o próprio site vinculado: tentar `"<nome> (<nodeId>)"`; se ainda colidir, `"<nome> (<nodeId>) #2"`, `#3`, … Site vinculado não é renomeado por colisão surgida depois, salvo se o nome-base remoto mudou.
- **Nó sem vínculo com site manual de mesmo nome:** **não** adotar/sobrescrever; criar novo site com sufixo e listar no preview como "possível correspondência com site existente '<nome>'" (D-5).
- **Posição:** `positionOverrideEnabled` truthy **e** `latitudeOverride`/`longitudeOverride` não nulos → override; senão `latitude`/`longitude`. Override privado removido pela API → usa a posição reportada + aviso "override privado não visível para este token".
- **Elevação:** `elevation_m` = DEM (`dem.elevation`); **nunca** altitude GPS no RF. DEM indisponível → `elevation_m = NULL` + aviso no preview (site criado mesmo assim).
- **Descrição (se `manual_description=0`):** `MeshMonitor nodeId=!075bcd15 · role=ROUTER · hw=HELTEC_V3 · altitude GPS=812 m (informativa) · visto em 24/12/2026 16:40`. `lastHeard` (Unix s) → horário local.
- **Grupo:** `group_mode=single` → `MeshMonitor`; `by_role` → `MeshMonitor/<ROLE>` (ex.: `MeshMonitor/ROUTER`).

### 3.6 Filtros (ordem fixa; primeiro motivo vence, exibido no preview)
1. `ignored=1` no vínculo (site apagado/ignorado no RadioPlan) → "ignorado no RadioPlan".
2. `protocol = meshcore` (ou `nodeId` começando com `mc:`) e `skip_meshcore` → "nó MeshCore (fora do escopo)".
3. `isIgnored` truthy e `skip_ignored` → "marcado como ignorado no MeshMonitor".
4. `hideFromMap` truthy e `skip_hidden` → "oculto do mapa no MeshMonitor".
5. `mobile` truthy e `skip_mobile` → "nó móvel". (Roles `TRACKER`/`TAK_TRACKER` **não** contam como móveis por si; a flag `mobile` é a referência.)
6. Sem posição (`null`/ausente/não numérico) → "sem posição GPS".
7. `(0, 0)` (tolerância `1e-6`) → "posição (0,0) inválida".
8. Fora de `[-90, 90]` / `[-180, 180]` → "posição fora da faixa".
9. `lastHeard` mais antigo que `since_days` (quando `active_only`) → "sem sinal há mais de N dias" (defesa extra; a API já filtra com `active=true`).
10. `positionPrecisionBits` presente, `> 0` e `< min_precision_bits` → "precisão de posição baixa (N bits)". `0`/`null` = não informado → não filtrar (D-3).
- Nó que **deixou de aparecer** na resposta: **não** apagar o site; listar como "não visto nesta sincronização" (informativo).

### 3.7 API do RadioPlan
- `GET /api/integrations/meshmonitor/config` → config + `has_token`, `token_source`, `token_mask`.
- `PUT /api/integrations/meshmonitor/config` → valida (URL, `since_days >= 1`, `0 <= min_precision_bits <= 32`, `sync_interval_min >= 0`, `group_mode` literal, `timeout_s` 1–60). Nunca aceita token.
- `PUT`/`DELETE /api/integrations/meshmonitor/token`.
- `POST /api/integrations/meshmonitor/test` → conexão + contagem; não grava sites.
- `POST /api/integrations/meshmonitor/preview` → dry-run: `{counts:{new, updated, unchanged, ignored, protected, missing}, items:[{node_id, name, action, reason, diff:{campo:{de, para}}, protected_fields:[...], possible_match}]}`. **Não grava nada** (nem status).
- `POST /api/integrations/meshmonitor/sync` → aplica em **uma transação** (`BEGIN IMMEDIATE`), devolve o mesmo formato + resultado aplicado; atualiza status.
- `GET /api/integrations/meshmonitor/status` → último resultado/erro/horário + estado do periódico.
- `GET /api/integrations/meshmonitor/ignored`, `POST .../links/{node_id}/unignore`, `POST .../links/{node_id}/reset-manual`.
- Preview e sync usam a **mesma função de planejamento** (`plan_sync`): o aplicado = o previsto, salvo mudança externa entre os dois (o sync recalcula sobre o estado atual).
- Erros do MeshMonitor → `502` (`504` em timeout) com `detail` PT-BR; nunca `500` genérico, nunca mutação.

### 3.8 Sync periódico
- Thread daemon iniciada no `lifespan` e parada no shutdown; acorda a cada 30 s e executa quando `sync_interval_min > 0` e passou o intervalo desde a última execução. Mudança de `sync_interval_min` vale sem reiniciar.
- `threading.Lock` único (aquisição não bloqueante) para manual, aplicação e periódico: sync manual concorrente → `409` "Sincronização já em andamento"; periódico ocupado → pula e registra `busy`.
- Erro no periódico: não altera dados, grava `last_error`/horário, tenta de novo só no próximo intervalo.
- O periódico respeita todas as proteções manuais e ignorados.

### 3.9 Pacote LXC / Linux
- `deploy/radioplan-local.service`:
```ini
[Unit]
Description=RadioPlan Local
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=radioplan
Group=radioplan
WorkingDirectory=/opt/radioplan
EnvironmentFile=-/etc/radioplan/radioplan.env
Environment=HOST=127.0.0.1
Environment=PORT=8765
Environment=RADIOPLAN_DATA_DIR=/opt/radioplan/data
ExecStart=/opt/radioplan/.venv/bin/python -m uvicorn radioplan.api:app --host ${HOST} --port ${PORT}
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/opt/radioplan/data

[Install]
WantedBy=multi-user.target
```
  - `EnvironmentFile` `0600`, dono `root:radioplan`, pode conter `RADIOPLAN_MESHMONITOR_TOKEN`. `HOST=0.0.0.0` só em LAN/Tailscale confiável (aviso no README). Convive com o MeshMonitor na `3001`.
- **`RADIOPLAN_DATA_DIR`:** `db.py`/`dem.py` (e caches derivados) resolvem `APP_ROOT/data` ou `RADIOPLAN_DATA_DIR` quando definido; sem a env, comportamento atual idêntico.
- **`start.sh`:** `HOST="${HOST:-127.0.0.1}"`, `PORT="${PORT:-8765}"`; health-check e URL exibida usam `HOST`/`PORT` (com `0.0.0.0`, checar via `127.0.0.1`); `OPEN_BROWSER` (padrão `1`) permite desligar o `xdg-open`. Sem env, uso local atual igual. `start.bat` **não muda** (CRLF intacto).
- **`README.md`:** seção "Deploy em LXC (junto com o MeshMonitor)": usuário `radioplan`, `/opt/radioplan`, `python3 -m venv .venv` + `pip install --only-binary=:all: -r requirements.txt`, instalar unit, `EnvironmentFile`, Python 3.12+; aviso explícito: **o RadioPlan não tem autenticação** — manter em LAN/Tailscale ou atrás de reverse proxy com auth; backup SQLite WAL seguro:
```bash
sqlite3 /opt/radioplan/data/radioplan.db ".backup '/var/backups/radioplan-$(date +%Y%m%d-%H%M).db'"
```
  (ou com o serviço parado). O token fica em `data/secrets/` ou env, fora do backup do banco.
- Dependências: **zero novas** (`httpx` já instalado); zero Node/Docker em runtime; `--only-binary=:all:` Linux + Windows Python 3.13; zero `dist/`.

---

## 4. O que NÃO fazer
- NÃO ler o SQLite do MeshMonitor (`/data/meshmonitor.db`) diretamente.
- NÃO usar a API legada `/api/nodes` nem Socket.IO.
- NÃO gravar o token em `radioplan.db`, logs, respostas, exports ou descrições.
- NÃO sobrescrever nome/posição/grupo/descrição editados manualmente; NÃO recriar site apagado pelo usuário.
- NÃO apagar sites quando o nó sumir da resposta do MeshMonitor.
- NÃO usar altitude GPS como elevação de terreno no RF.
- NÃO adicionar dependências, Node ou Docker; NÃO criar `dist/`; NÃO alterar `start.bat`.
- NÃO expor o RadioPlan fora de rede confiável; NÃO fazer deploy real no LXC sem OK do George.
- NÃO fazer `git commit`/`git push` antes do PASS do Eng QA; NÃO mexer no GDeskTRT nem no Awtrix.
- NÃO escrever código de aplicação antes da aprovação desta proposta.

---

## 5. Análise explícita de UX (diretriz do George)
- **Entrada discreta:** na aba **Sites**, ao lado de "Importar"/"RMO (;)"/"Estendido", um botão secundário **"MeshMonitor"**. Quem não usa MeshMonitor não vê nada novo além desse botão; formulário, lista e CSV ficam iguais.
- **Painel (modal) "MeshMonitor"** com três blocos:
  1. **Conexão:** URL base (padrão `http://127.0.0.1:3001`), `source_id` (padrão `default`), campo de token tipo senha (placeholder "•••• configurado (env)" quando vier da env; nunca preenchido com o valor), botões **"Salvar token"**, **"Remover token"**, **"Testar conexão"** ("Conectado · 42 nós" ou erro PT-BR claro).
  2. **Filtros e opções (recolhível):** "Somente ativos nos últimos [7] dias", "Precisão mínima (bits) [0 = sem filtro]", toggles "Pular nós móveis", "Pular ignorados no MeshMonitor" (ligado), "Pular ocultos do mapa" (ligado), "Grupo: MeshMonitor | MeshMonitor/por papel", "Sincronizar automaticamente a cada [0] min (0 = desligado)".
  3. **Sincronização:** botão **"Ver prévia"** → tabela do preview; depois **"Aplicar sincronização"** (equivale a "Sincronizar agora" com prévia). Linha de status: "Última sincronização: 24/12/2026 17:05 (manual) · OK · 3 novos, 2 atualizados" ou "Erro: Token inválido ou revogado · 24/12/2026 17:05".
- **Preview (dry-run):** cartões de contagem clicáveis como filtro: **Novos (n)**, **Atualizados (n)**, **Protegidos por edição manual (n)**, **Ignorados (n)**, **Sem mudança (n)**, **Não vistos (n)**. Busca por nome/nodeId. Colunas: nome proposto, `nodeId`, papel, ação, motivo. "Atualizados" mostra diff por campo ("posição: -27.5850,-48.5320 → -27.5853,-48.5318"). "Protegidos" indica quais campos estão protegidos ("nome editado manualmente"). "Ignorados" mostra motivo claro em PT-BR (§3.6). "Possível correspondência" com site manual de mesmo nome aparece como aviso na linha.
- **Aplicar:** desabilitado se não houver nada a criar/atualizar; após aplicar, resumo + atualização da lista/mapa; sites novos aparecem no grupo `MeshMonitor`.
- **Nós ignorados:** seção recolhível "Nós ignorados (sites apagados)" com botão **"Reabilitar"**. Ao editar site vinculado: selo discreto "Vinculado ao MeshMonitor (!075bcd15)" e, havendo campos protegidos, link "Voltar a seguir o MeshMonitor".
- **Apagar site vinculado:** aviso "Este site veio do MeshMonitor; ele não será recriado nas próximas sincronizações (pode reabilitar depois)."
- **Erros:** mensagem inline, dados intactos, botão volta a ficar disponível; carregando com spinner e timeout.
- **Horários** no fuso local do navegador. Textos em PT-BR.

---

## 6. Como provar (Gate P8)
1. `cd /workspace/radio-mobile-clone/app && .venv/bin/pip install --only-binary=:all: -r requirements.txt && cd frontend && npm ci && npx tsc --noEmit && npm run build` → `rc=0`, bundle em `backend/radioplan/static_app/`, zero `dist/`, `requirements.txt` inalterado.
2. `cd frontend && npm run test:units` → `rc=0` (incluir units puras de formatação de diff/máscara, se extraídas).
3. `.venv/bin/pytest -v -m "not network"` → `rc=0` (todos os anteriores + `tests/test_marco8_offline.py`) com **servidor HTTP mock local** (`http.server` em thread, porta efêmera) simulando `/api/v1/sources/{id}/nodes`:
   - envelope `data`, `nodes` e lista direta; `success:false`;
   - `role`/`hwModel` como int, string numérica e string nome → nomes canônicos;
   - `positionOverrideEnabled` (bool e 1) usando `latitudeOverride/longitudeOverride`; override privado ausente;
   - cada filtro da §3.6 com motivo correto; mock exige `Bearer`;
   - colisão de nome → `Nome (nodeId)` determinístico; repetir o sync não duplica;
   - proteção manual via `PUT /api/sites/{id}` **e** via alteração direta no banco (comparação com `last_synced_*`); descrição editada preservada;
   - `DELETE /api/sites/{id}` vinculado → `ignored=1`, `site_id NULL`, não recria; `unignore` → volta como novo;
   - preview não altera `sites`/`meshmonitor_links`; sync aplica exatamente o planejado, em transação;
   - **vazamento zero do token:** sentinela ausente de todas as respostas da API, de `caplog`, do arquivo `radioplan.db` (bytes + dump) e dos exports CSV (e KMZ/PDF se incluírem sites); `has_token`/`token_source`/`token_mask` corretos; precedência env > arquivo; arquivo `0600` (POSIX);
   - `401`, `403`, `404`, timeout, conexão recusada → erro PT-BR e **nenhuma** mudança em sites/vínculos;
   - sync periódico com intervalo curto: executa, respeita lock (manual concorrente → `409`), erro não muta, para no shutdown;
   - migração idempotente sobre banco do Marco 7.
4. `.venv/bin/pytest -v -m "network"` → `rc=0` (regressão dos testes de rede existentes; sem MeshMonitor real).
5. Smoke `uvicorn` `127.0.0.1:8765` (DB/cache temporários) + mock MeshMonitor local + Chrome headless CDP: abrir painel "MeshMonitor" na aba Sites, salvar config/token, "Testar conexão", "Ver prévia" (contagens + filtros + diff), "Aplicar", editar manualmente um site e sincronizar de novo (campo preservado e listado como protegido), apagar site vinculado e confirmar que não volta, erro 401 simulado exibido sem mudar dados; **0 `console.error`, 0 `pageerror`, 0 4xx/5xx inesperados, zero processos órfãos**.
6. `systemd-analyze verify deploy/radioplan-local.service` (avisos de caminho inexistente no box aceitáveis e documentados) + `bash -n start.sh` + `HOST`/`PORT`/`RADIOPLAN_DATA_DIR` testados subindo com env customizada + `start.bat` 100% CRLF e sem diff; sem `dist/`; sem commit/push.

---

## 7. Decisões em aberto para revisão adversarial
- **D-1 `since_days`:** um único parâmetro como janela `sinceDays` da API **e** filtro local de `lastHeard` (proposto, padrão 7), ou separar "janela da API" e "inativo há X dias".
- **D-2 `skip_mobile` padrão:** proposto **desligado**. Alternativa: ligado.
- **D-3 `positionPrecisionBits` = 0/null:** proposto tratar como "não informado" e não filtrar. Confirmar.
- **D-4 `elevation_m` editada manualmente** sem mudança de posição: proposto nunca recalcular elevação editada pelo usuário; alternativa: recalcular sempre que a posição remota mudar.
- **D-5 Site manual com mesmo nome de nó novo:** proposto criar com sufixo + aviso "possível correspondência"; alternativa: oferecer "vincular ao site existente" no preview.
- **D-6 MeshCore:** proposto pular por padrão (`skip_meshcore=1`).
- **D-7 `source_id` gravado no vínculo:** proposto gravar o `sourceId` **configurado** (ex.: `default`) para estabilidade. Alternativa: gravar o `sourceId` real de cada nó.
- **D-8 Duplicata de `GET /api/sites`:** remover ou manter (sem efeito funcional).
- **D-9 Token via UI:** permitir gravar token pelo painel (arquivo `0600`) — proposto sim; alternativa: só env/arquivo manual no servidor.

---

## 8. Decisões fechadas (D-1..D-9) e Ajustes Obrigatórios (R1–R7)

### Decisões fechadas (D-1..D-9)
- **D-1:** único `since_days` (padrão `7`) para a query `sinceDays` da API e defesa local sobre `lastHeard`.
- **D-2:** `skip_mobile` desligado (`0`) por padrão.
- **D-3:** `positionPrecisionBits` = `0`/nulo tratado como "não informado" (não filtrar).
- **D-4:** **nunca** sobrescrever `elevation_m` editada manualmente — adicionar `manual_elevation INTEGER NOT NULL DEFAULT 0` e `last_synced_elevation REAL` em `meshmonitor_links` (e marcar `manual_elevation=1` ao editar `elevation_m` manualmente).
- **D-5:** site manual homônimo de nó novo → criar com sufixo determinístico + aviso `"possível correspondência"` (nunca adotar site manual).
- **D-6:** pular nós MeshCore por padrão (`skip_meshcore=1`).
- **D-7:** gravar o `source_id` configurado (estável) em `meshmonitor_links`, respeitando R1.
- **D-8:** **remover** a rota `GET /api/sites` duplicada em `api.py`.
- **D-9:** permitir salvar token pela UI em `<data_dir>/secrets/meshmonitor.token` (`0600`), mantendo precedência `RADIOPLAN_MESHMONITOR_TOKEN > arquivo`, aviso na UI quando env prevalece e aviso no `README.md` sobre ausência de autenticação.

### Ajustes obrigatórios (R1–R7)
- **R1 (PK composta nas rotas):** aceitar `source_id` opcional (query/body, default = `config.source_id`) em `POST .../links/{node_id}/unignore` e `.../reset-manual`, e devolver `source_id` em `GET .../ignored`.
- **R2 (Zero path/header injection):** validar `source_id` com regex estrita `^[A-Za-z0-9._-]+$` em `PUT /config`; em `PUT /token`, fazer `.strip()` e rejeitar qualquer whitespace/`\r`/`\n` além do prefixo `mm_v1_` (`422`).
- **R3 (Zero I/O dentro de `BEGIN IMMEDIATE`):** executar o fetch HTTP do MeshMonitor e **todas** as consultas `dem.elevation()` **antes** de abrir `BEGIN IMMEDIATE`; dentro da transação SQLite, apenas leituras/escritas puras no banco.
- **R4 (Shutdown instantâneo):** na thread de sync periódico (iniciada apenas no `lifespan`), usar `stop_event.wait(timeout=30)` (nunca `time.sleep(30)`), acordando ao salvar `sync_interval_min`, garantindo shutdown `< 0,2 s` no `uvicorn` e no `pytest`.
- **R5 (Sem atualizações fantasmas):** **não** incluir `lastHeard` dentro de `sites.description` comparada no `plan_sync`; guardar `last_heard` em `meshmonitor_links.last_heard` (exibível no painel/selo) e manter `sites.description` estável (`nodeId`, `role`, `hw`, `altitude GPS`).
- **R6 (`RADIOPLAN_DATA_DIR` ponta a ponta + `UMask=0077`):** `create_app()` (e `app = create_app()` em `api.py`) resolve todos os caminhos a partir de `RADIOPLAN_DATA_DIR` (`radioplan.db`, `dem_cache`, `coverages`, `cache/clutter`, `cache/population` e `secrets/meshmonitor.token`). Adicionar `UMask=0077` em `deploy/radioplan-local.service` e documentar `0600 root:root` ou `0640 root:radioplan` para `EnvironmentFile` no `README.md`.
- **R7 (Fix do teste no Windows):** em `tests/test_marco7_offline.py` (~linha 259), normalizar espaços em branco (`" ".join(txt_comb.split())`) antes do `assert "População Coberta (sem dupla contagem)"`.
