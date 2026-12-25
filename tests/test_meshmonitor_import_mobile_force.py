"""Filtro de nós móveis, papéis de infraestrutura e inclusão forçada no MeshMonitor."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.db import Database
from radioplan.dem import DemClient
from radioplan.meshmonitor import (
    is_infrastructure_role,
    plan_sync,
    should_skip_as_mobile,
    validate_node_id,
)


class MockMeshMonitorServer:
    """Servidor HTTP mock local simulando Yeraze/meshmonitor REST API v1."""

    def __init__(self, expected_token: str):
        self.expected_token = expected_token
        self.nodes: list[dict[str, Any]] = []
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

            def do_GET(self) -> None:  # noqa: N802
                auth = self.headers.get("Authorization") or ""
                if auth != f"Bearer {parent.expected_token}":
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"success": False, "error": "Unauthorized"}).encode("utf-8"))
                    return
                if self.path.startswith("/api/v1/sources") and "/nodes" not in self.path:
                    payload: Any = {"success": True, "data": [{"id": "default", "name": "Default"}]}
                else:
                    payload = {"success": True, "count": len(parent.nodes), "data": parent.nodes}
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


def _make_flat_dem_tile(cache_dir: Path, lat_deg: int = -28, lon_deg: int = -49, elev_m: float = 123.4) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    ns = "N" if lat_deg >= 0 else "S"
    ew = "E" if lon_deg >= 0 else "W"
    fname = f"Copernicus_DSM_COG_10_{ns}{abs(lat_deg):02d}_00_{ew}{abs(lon_deg):03d}_00_DEM.tif"
    arr = np.full((100, 100), float(elev_m), dtype=np.float32)
    tifffile.imwrite(str(cache_dir / fname), arr)


def _node(
    node_id: str,
    name: str,
    role: Any,
    *,
    mobile: int = 0,
    lat: float | None = -27.585,
    lon: float | None = -48.532,
    **extra: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "nodeId": node_id,
        "longName": name,
        "role": role,
        "hwModel": 43,
        "latitude": lat,
        "longitude": lon,
        "altitude": 120,
        "lastHeard": int(time.time()),
        "positionPrecisionBits": 32,
        "mobile": mobile,
    }
    payload.update(extra)
    return payload


def test_papeis_infraestrutura_e_heuristica_mobile() -> None:
    for role in ("ROUTER", "ROUTER_LATE", "ROUTER_CLIENT", "REPEATER", "CLIENT_BASE", "SENSOR", 2, 11, 12):
        assert is_infrastructure_role(role) is True
    for role in ("CLIENT", "CLIENT_MUTE", "TRACKER", "TAK", "CLIENT_HIDDEN", 0, 1, 5):
        assert is_infrastructure_role(role) is False

    mobile_router = {"mobile": 1, "role": "ROUTER"}
    assert should_skip_as_mobile(mobile_router, "ROUTER", skip_mobile=True) is False
    assert should_skip_as_mobile({"mobile": 1}, "CLIENT_MUTE", skip_mobile=True) is True
    assert should_skip_as_mobile({"mobile": 1}, "CLIENT", skip_mobile=False) is False
    assert should_skip_as_mobile({"mobile": 0}, "CLIENT", skip_mobile=True) is False
    assert should_skip_as_mobile({"mobile": 1}, "CLIENT", skip_mobile=True, force_included=True) is False
    assert should_skip_as_mobile(
        {"mobile": 1, "positionOverrideEnabled": True, "latitudeOverride": -27.5, "longitudeOverride": -48.5},
        "CLIENT",
        skip_mobile=True,
    ) is False

    assert validate_node_id("!14ab1639") == "!14ab1639"
    with pytest.raises(ValueError):
        validate_node_id("../etc")
    with pytest.raises(ValueError):
        validate_node_id("")


def test_plan_sync_nao_pula_infraestrutura_marcada_mobile(tmp_path: Path) -> None:
    dem_dir = tmp_path / "dem"
    _make_flat_dem_tile(dem_dir)
    db = Database(tmp_path / "radioplan.db")
    db.init_db()
    db.save_meshmonitor_config({"source_id": "default", "skip_mobile": True, "active_only": False})
    dem = DemClient(cache_dir=dem_dir, offline=True)
    cfg = db.get_meshmonitor_config()

    raw = [
        _node("!14ab1639", "Repetidora Morro dos Mul", "ROUTER", mobile=1),
        _node("!f661f3ac", "FLN-Morro das Almas", 2, mobile=1),
        _node("!3762fbd1", "FLN-Morro da Cruz", "ROUTER_LATE", mobile=1),
        _node("!aaaabbbb", "Base Telhado", "CLIENT_BASE", mobile=1),
        _node("!ccccdddd", "Repetidor Antigo", "REPEATER", mobile=1),
        _node("!5a7b91eb", "KiiD_FLN_fe74", "CLIENT_MUTE", mobile=1),
        _node("!e18c6d29", "Welter 2", "CLIENT", mobile=0, lat=None, lon=None),
        _node(
            "!ffff0001",
            "Cliente com override",
            "CLIENT",
            mobile=1,
            positionOverrideEnabled=True,
            latitudeOverride=-27.580,
            longitudeOverride=-48.530,
        ),
    ]
    plan = plan_sync(db, dem, cfg, raw, fetch_dem=True)
    by_id = {it["node_id"]: it for it in plan["items"]}

    for nid in ("!14ab1639", "!f661f3ac", "!3762fbd1", "!aaaabbbb", "!ccccdddd", "!ffff0001"):
        assert by_id[nid]["action"] == "new", nid
        assert by_id[nid]["reason"] != "nó móvel"

    assert by_id["!5a7b91eb"]["action"] == "ignored"
    assert by_id["!5a7b91eb"]["reason"] == "nó móvel"
    assert by_id["!e18c6d29"]["action"] == "ignored"
    assert "GPS" in by_id["!e18c6d29"]["reason"]
    assert plan["counts"]["new"] == 6
    assert plan["counts"]["ignored"] == 2


def test_inclusao_forcada_persiste_e_respeita_gps(tmp_path: Path) -> None:
    dem_dir = tmp_path / "dem"
    _make_flat_dem_tile(dem_dir)
    db = Database(tmp_path / "radioplan.db")
    db.init_db()
    db.save_meshmonitor_config({
        "source_id": "default",
        "skip_mobile": True,
        "skip_hidden": True,
        "active_only": False,
    })
    dem = DemClient(cache_dir=dem_dir, offline=True)
    cfg = db.get_meshmonitor_config()

    raw = [
        _node("!5a7b91eb", "KiiD_FLN_fe74", "CLIENT_MUTE", mobile=1),
        _node("!e18c6d29", "Welter 2", "CLIENT", mobile=0, lat=None, lon=None),
        _node("!abcd0001", "Oculto MM", "CLIENT", mobile=0, hideFromMap=1),
    ]

    plan1 = plan_sync(db, dem, cfg, raw, fetch_dem=False)
    by1 = {it["node_id"]: it for it in plan1["items"]}
    assert by1["!5a7b91eb"]["action"] == "ignored"
    assert by1["!abcd0001"]["reason"] == "oculto do mapa no MeshMonitor"

    db.add_meshmonitor_force_include("default", "!5a7b91eb")
    db.add_meshmonitor_force_include("default", "!e18c6d29")
    db.add_meshmonitor_force_include("default", "!abcd0001")

    plan2 = plan_sync(db, dem, cfg, raw, fetch_dem=False)
    by2 = {it["node_id"]: it for it in plan2["items"]}
    assert by2["!5a7b91eb"]["action"] == "new"
    assert by2["!5a7b91eb"]["force_included"] is True
    assert by2["!abcd0001"]["action"] == "new"
    assert by2["!e18c6d29"]["action"] == "ignored"
    assert by2["!e18c6d29"]["force_included"] is True
    assert "sem posição GPS" in by2["!e18c6d29"]["reason"]
    assert "não pode ser plotado" in by2["!e18c6d29"]["reason"]

    # Persistência: nova instância do Database lê a mesma lista.
    db2 = Database(tmp_path / "radioplan.db")
    listed = db2.list_meshmonitor_force_include(source_id="default")
    assert {r["node_id"] for r in listed} == {"!5a7b91eb", "!e18c6d29", "!abcd0001"}

    plan3 = plan_sync(db2, dem, db2.get_meshmonitor_config(), raw, fetch_dem=False)
    by3 = {it["node_id"]: it for it in plan3["items"]}
    assert by3["!5a7b91eb"]["action"] == "new"

    assert db2.remove_meshmonitor_force_include("default", "!5a7b91eb") is True
    plan4 = plan_sync(db2, dem, db2.get_meshmonitor_config(), raw, fetch_dem=False)
    by4 = {it["node_id"]: it for it in plan4["items"]}
    assert by4["!5a7b91eb"]["action"] == "ignored"
    assert by4["!5a7b91eb"]["reason"] == "nó móvel"


def test_api_force_include_preview_e_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RADIOPLAN_MESHMONITOR_TOKEN", raising=False)
    token = "mm_v1_FORCE_INCLUDE_TOKEN_1234"
    mock = MockMeshMonitorServer(expected_token=token)
    dem_dir = tmp_path / "dem_cache"
    _make_flat_dem_tile(dem_dir, -28, -49, elev_m=150.0)
    mock.nodes = [
        _node("!14ab1639", "Repetidora Morro dos Mul", "ROUTER", mobile=1),
        _node("!5a7b91eb", "KiiD_FLN_fe74", "CLIENT_MUTE", mobile=1),
        _node("!e18c6d29", "Welter 2", "CLIENT", mobile=0, lat=None, lon=None),
    ]
    try:
        app = create_app(db_path=tmp_path / "radioplan.db", cache_dir=dem_dir, offline=True)
        with TestClient(app) as client:
            assert client.put("/api/integrations/meshmonitor/config", json={
                "base_url": mock.base_url,
                "source_id": "default",
                "skip_mobile": True,
                "active_only": False,
            }).status_code == 200
            assert client.put("/api/integrations/meshmonitor/token", json={"token": token}).status_code == 200

            prev = client.post("/api/integrations/meshmonitor/preview").json()
            by_id = {it["node_id"]: it for it in prev["items"]}
            assert by_id["!14ab1639"]["action"] == "new"
            assert by_id["!5a7b91eb"]["action"] == "ignored"
            assert by_id["!5a7b91eb"]["reason"] == "nó móvel"
            assert by_id["!e18c6d29"]["action"] == "ignored"

            assert client.post("/api/integrations/meshmonitor/force-include", json={"node_id": "../x"}).status_code == 422
            added = client.post(
                "/api/integrations/meshmonitor/force-include",
                json={"node_id": "!5a7b91eb"},
            )
            assert added.status_code == 200
            assert added.json()["node_id"] == "!5a7b91eb"
            client.post("/api/integrations/meshmonitor/force-include", json={"node_id": "!e18c6d29"})

            listed = client.get("/api/integrations/meshmonitor/force-include").json()
            assert {r["node_id"] for r in listed} == {"!5a7b91eb", "!e18c6d29"}

            prev2 = client.post("/api/integrations/meshmonitor/preview").json()
            by2 = {it["node_id"]: it for it in prev2["items"]}
            assert by2["!5a7b91eb"]["action"] == "new"
            assert by2["!5a7b91eb"]["force_included"] is True
            assert by2["!e18c6d29"]["action"] == "ignored"
            assert "plotado" in by2["!e18c6d29"]["reason"]

            sync = client.post("/api/integrations/meshmonitor/sync")
            assert sync.status_code == 200
            names = {s["name"] for s in client.get("/api/sites").json()}
            assert "Repetidora Morro dos Mul" in names
            assert "KiiD_FLN_fe74" in names
            assert "Welter 2" not in names

            # Segunda sync continua respeitando a lista persistida.
            sync2 = client.post("/api/integrations/meshmonitor/sync")
            assert sync2.status_code == 200
            by_sync2 = {it["node_id"]: it for it in sync2.json()["items"]}
            assert by_sync2["!5a7b91eb"]["action"] in ("unchanged", "updated", "protected")
            assert by_sync2["!5a7b91eb"]["force_included"] is True

            deleted = client.delete("/api/integrations/meshmonitor/force-include/!5a7b91eb")
            assert deleted.status_code == 200
            listed2 = client.get("/api/integrations/meshmonitor/force-include").json()
            assert {r["node_id"] for r in listed2} == {"!e18c6d29"}
            assert client.delete("/api/integrations/meshmonitor/force-include/!5a7b91eb").status_code == 404
    finally:
        mock.close()
