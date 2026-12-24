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
