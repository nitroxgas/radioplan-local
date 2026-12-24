#!/usr/bin/env bash
set -uo pipefail
cd /workspace/radio-mobile-clone/app
ss -ltnp | grep 8765 || echo PORT_8765_FREE
OUT=$(mktemp -d /tmp/m6_rework_smoke.XXXXXX)
echo "OUT_DIR=$OUT"
UVI_PID=""; CHR_PID=""
cleanup() { [ -n "$CHR_PID" ] && kill -TERM "$CHR_PID" 2>/dev/null; [ -n "$UVI_PID" ] && kill -TERM "$UVI_PID" 2>/dev/null; sleep 1; return 0; }
trap cleanup EXIT
mkdir -p "$OUT/dem"
.venv/bin/python -c "
import numpy as np
from pathlib import Path
Path('$OUT/dem/S28W049.hgt').write_bytes(np.full((1201, 1201), 45, dtype='>i2').tobytes())
"
cat > "$OUT/serve.py" <<'EOF'
import sys, uvicorn
from radioplan.api import create_app
app = create_app(db_path=sys.argv[1], cache_dir=sys.argv[2])
if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
EOF
ss -ltnp | grep 8765 || echo PORT_BEFORE_START_FREE
PYTHONPATH=backend .venv/bin/python "$OUT/serve.py" "$OUT/smoke.db" "$OUT/dem" > "$OUT/uvi.log" 2>&1 &
UVI_PID=$!
for i in $(seq 1 40); do curl -sf http://127.0.0.1:8765/api/health >/dev/null && break; sleep 0.25; done
/usr/bin/google-chrome --headless=new --no-sandbox --disable-gpu-sandbox --remote-debugging-port=9232 --user-data-dir="$OUT/chrome" --window-size=1440,900 about:blank > "$OUT/chrome.log" 2>&1 &
CHR_PID=$!
for i in $(seq 1 40); do curl -sf http://127.0.0.1:9232/json/version >/dev/null && break; sleep 0.25; done
CDP_PORT=9232 OUT_DIR="$OUT" node verificacao/m6_rework_smoke_cdp.mjs; echo "SMOKE_RC=$?"
curl -s http://127.0.0.1:8765/api/coverages | head -c 300; echo; echo "== uvi.log =="; tail -5 "$OUT/uvi.log"
echo "== inspeção PNG combinado + imagem enviada no POST =="
.venv/bin/python verificacao/m6_rework_inspect_png.py "$OUT/combinado_mapa.png" "$OUT/pdf_post_map_image.png"
echo "== pdfimages -list =="
pdfimages -list "$OUT/combinado.pdf"
echo "== pdftotext =="
pdftotext "$OUT/combinado.pdf" - | head -45
pdftotext "$OUT/combinado.pdf" - | grep -c '?' | sed 's/^/linhas_com_interrogacao=/'
cleanup; CHR_PID=""; UVI_PID=""
echo "== processos após cleanup (uvicorn/serve.py/porta 9232) =="
ps -eo pid,args | grep -E "uvicorn|serve.py|remote-debugging-port=9232" | grep -v grep || echo "ZERO_ORPHANS_OK"
