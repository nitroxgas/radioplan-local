# RadioPlan Local

Aplicativo web local em PT-BR para planejamento de enlaces ponto-a-ponto e cobertura RF (ITM Longley-Rice + Two-Ray + 1ª Zona de Fresnel + Copernicus DEM GLO-30), sem Docker e sem compilação C++.

## Requisitos
- **Python 3.12+** (Linux ou Windows).
- **Não** precisa de Node.js para rodar (o frontend compilado já vai em `backend/radioplan/static_app/`).

## Como executar

### Linux
```bash
./start.sh
```

### Windows
Dê duplo clique em `start.bat` (ou execute `start.bat` no Prompt de Comando).

O aplicativo sobe em `http://127.0.0.1:8765` e abre o navegador automaticamente. Os dados ficam em `data/` (`data/radioplan.db`, `data/dem_cache/` e `data/coverages/`).

## Desenvolvimento do Frontend (opcional)
Requer Node.js 20+:
```bash
cd frontend
npm ci
npm run build   # gera em ../backend/radioplan/static_app/
```

## Testes
```bash
.venv/bin/pytest -v -m "not network"
.venv/bin/pytest -v -m "network" -s
```

## MeshMonitor: nós móveis e inclusão forçada
O filtro **Pular nós móveis** usa a flag `mobile` do MeshMonitor (deslocamento GPS > 100 m), não o papel Meshtastic. Roteadores e bases (`ROUTER`, `ROUTER_LATE`, `ROUTER_CLIENT`, `REPEATER`, `CLIENT_BASE`, `SENSOR`) não são pulados por essa flag. Na prévia, marque **Forçar** para incluir um nó específico; a lista permanece nas sincronizações seguintes. Sem coordenadas GPS válidas o nó continua sem ser plotado.

## Deploy em LXC / Linux (junto com o MeshMonitor)

O RadioPlan Local roda em Python 3.12+ com `.venv` isolado (sem Docker e sem Node.js em runtime) na porta padrão **8765**, convivendo sem conflito com o MeshMonitor na porta **3001** (mesmo LXC via `http://127.0.0.1:3001` ou via LAN/Tailscale).

### Instalação com systemd
```bash
sudo useradd --system --create-home --home-dir /opt/radioplan --shell /usr/sbin/nologin radioplan
sudo mkdir -p /opt/radioplan/data /etc/radioplan
# Copie o repositório para /opt/radioplan e ajuste o dono:
sudo chown -R radioplan:radioplan /opt/radioplan

sudo -u radioplan python3 -m venv /opt/radioplan/.venv
sudo -u radioplan /opt/radioplan/.venv/bin/pip install --only-binary=:all: -r /opt/radioplan/requirements.txt

# Arquivo de ambiente opcional (token fora do SQLite):
sudo tee /etc/radioplan/radioplan.env >/dev/null <<'EOF'
HOST=127.0.0.1
PORT=8765
RADIOPLAN_DATA_DIR=/opt/radioplan/data
RADIOPLAN_MESHMONITOR_TOKEN=mm_v1_SEU_TOKEN_AQUI
EOF
# Permissões seguras: 0600 root:root (lido pelo systemd) ou 0640 root:radioplan
sudo chown root:radioplan /etc/radioplan/radioplan.env
sudo chmod 0640 /etc/radioplan/radioplan.env

sudo cp /opt/radioplan/deploy/radioplan-local.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now radioplan-local.service
```

### Aviso de segurança (sem autenticação)
**O RadioPlan Local não possui autenticação nem controle de usuários.**
- Mantenha `HOST=127.0.0.1` com acesso via túnel/Tailscale, ou `HOST=0.0.0.0` **apenas** em LAN/Tailscale confiável ou atrás de um reverse proxy com autenticação.
- O token do MeshMonitor fica fora do SQLite: use `RADIOPLAN_MESHMONITOR_TOKEN` no `EnvironmentFile` (precedência) ou salve pela UI em `<RADIOPLAN_DATA_DIR>/secrets/meshmonitor.token` (`0600`).

### Backup seguro do SQLite (modo WAL)
Nunca copie apenas `radioplan.db` com o serviço rodando sem o comando de backup do SQLite:
```bash
sqlite3 /opt/radioplan/data/radioplan.db ".backup '/var/backups/radioplan-$(date +%Y%m%d-%H%M).db'"
```
Alternativamente, pare o serviço antes de copiar `data/radioplan.db*`. O token do MeshMonitor não entra no backup do banco; faça backup separado do `EnvironmentFile` ou de `data/secrets/meshmonitor.token` se necessário.

## Deploy em produção (LXC + Nginx Proxy Manager)

Para publicar o RadioPlan Local em modo `multiuser` atrás do Nginx Proxy Manager (ex.: Home Assistant) com CSRF, rate limit, cotas, HTTPS/HSTS e backup WAL-safe, siga o guia completo em [`deploy/nginx-proxy-manager-ha.md`](deploy/nginx-proxy-manager-ha.md) (unit systemd em [`deploy/radioplan-local.service`](deploy/radioplan-local.service) e exemplo de variáveis em [`deploy/radioplan-local.env.example`](deploy/radioplan-local.env.example)).
