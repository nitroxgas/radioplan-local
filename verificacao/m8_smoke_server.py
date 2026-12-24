"""Servidor temporário isolado + mock MeshMonitor local para smoke M8 (Gate P8 CMD5)."""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import tifffile
import uvicorn

from radioplan.api import create_app

MOCK_TOKEN = "mm_v1_SMOKE_SECRET_2026"
MOCK_PORT = int(os.environ.get("M8_MOCK_PORT", "18301"))


def _make_flat_dem(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    fname = "Copernicus_DSM_COG_10_S28_00_W049_00_DEM.tif"
    arr = np.full((100, 100), 140.0, dtype=np.float32)
    tifffile.imwrite(str(cache_dir / fname), arr)


def start_mock() -> ThreadingHTTPServer:
    now_s = int(time.time())
    state: dict[str, Any] = {
        "nodes": [
            {
                "nodeNum": 2001, "nodeId": "!11223344", "longName": "Morro da Cruz M8", "shortName": "MDC8",
                "role": 2, "hwModel": 43,
                "latitude": -27.5850, "longitude": -48.5320, "altitude": 285,
                "lastHeard": now_s - 30, "positionPrecisionBits": 32, "mobile": 0,
            },
            {
                "nodeNum": 2002, "nodeId": "!55667788", "longName": "Ilha Norte M8", "shortName": "IN8",
                "role": "CLIENT_BASE", "hwModel": "RAK4631",
                "latitude": -27.4350, "longitude": -48.4100, "altitude": 45,
                "lastHeard": now_s - 90, "positionPrecisionBits": 32, "mobile": 0,
            },
            {
                "nodeNum": 2003, "nodeId": "!99aabbcc", "longName": "Sem Posicao M8", "shortName": "SP8",
                "role": 0, "hwModel": 4,
                "latitude": None, "longitude": None,
                "lastHeard": now_s - 10, "mobile": 0,
            },
        ]
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_POST(self) -> None:  # noqa: N802
            # Permite ao script de smoke mudar o nome remoto do nó 1 para provar proteção manual
            if self.path == "/__mutate_node1":
                state["nodes"][0]["longName"] = "Morro da Cruz Remoto v2"
                raw = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_response(404)
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            if self.headers.get("Authorization") != f"Bearer {MOCK_TOKEN}":
                raw = json.dumps({"success": False, "error": "Unauthorized"}).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if self.path.startswith("/api/v1/sources") and "/nodes" not in self.path:
                payload = {"success": True, "data": [{"id": "default", "name": "Default"}]}
            else:
                payload = {"success": True, "count": len(state["nodes"]), "data": state["nodes"]}
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    httpd = ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main() -> None:
    tmp_root = Path(os.environ["M8_SMOKE_TMP"])
    os.environ["RADIOPLAN_DATA_DIR"] = str(tmp_root)
    os.environ.pop("RADIOPLAN_MESHMONITOR_TOKEN", None)
    _make_flat_dem(tmp_root / "dem_cache")
    httpd = start_mock()
    try:
        app = create_app(offline=True)
        uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    main()
