"""Testes offline do Marco 3 (N1, F1, F2, F3)."""
from __future__ import annotations

import io
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient
from PIL import Image

from radioplan import coords as C
from radioplan import dem as D
from radioplan.api import create_app


def _write_tif(path: Path, arr: np.ndarray, left: float, top: float) -> None:
    sx = 1.0 / arr.shape[1]
    sy = 1.0 / arr.shape[0]
    tifffile.imwrite(
        str(path),
        arr.astype(np.float32),
        extratags=[
            (33550, "d", 3, (sx, sy, 0.0), True),
            (33922, "d", 6, (0.0, 0.0, 0.0, left, top, 0.0), True),
        ],
    )


def test_n1_dms_separado_por_espaco() -> None:
    p = C.parse_coordinate("""27°35'51.2" S 48°27'49.0" W""")
    assert p["input_format"] == "dms"
    assert p["lat"] == pytest.approx(-27.597556, abs=1e-4)
    assert p["lon"] == pytest.approx(-48.463611, abs=1e-4)
    assert p["qra"]["qra6"] == "GG52SJ"

    p2 = C.parse_coordinate("""27°35'51.2"S 48°27'49.0"W""")
    assert p2["input_format"] == "dms"
    assert p2["lat"] == pytest.approx(-27.597556, abs=1e-4)


def test_f1_spa_rotas_api_404_json_e_path_traversal(tmp_path: Path) -> None:
    static_dir = tmp_path / "static_app"
    (static_dir / "assets").mkdir(parents=True)
    (static_dir / "index.html").write_text("<!doctype html><html><body>RadioPlan SPA</body></html>", encoding="utf-8")
    (static_dir / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=tmp_path / "dem_cache",
        coverages_dir=tmp_path / "coverages",
        offline=True,
        static_dir=static_dir,
    )
    with TestClient(app) as client:
        r_root = client.get("/")
        assert r_root.status_code == 200
        assert "text/html" in r_root.headers["content-type"]
        assert "RadioPlan SPA" in r_root.text

        r_spa = client.get("/enlaces/123")
        assert r_spa.status_code == 200
        assert "RadioPlan SPA" in r_spa.text

        r_asset = client.get("/assets/app.js")
        assert r_asset.status_code == 200

        # Rota /api inexistente DEVE ser 404 JSON, nunca index.html
        r_api_404 = client.get("/api/inexistente")
        assert r_api_404.status_code == 404
        assert "application/json" in r_api_404.headers["content-type"]

        # Arquivo com extensão inexistente dá 404, não index.html
        assert client.get("/assets/nao_existe.js").status_code == 404

        # Path traversal bloqueado
        r_trav = client.get("/..%2F..%2Fetc%2Fpasswd")
        assert r_trav.status_code in (400, 404)


def test_f2_dem_elevation_e_overlay_toggles_e_f3_profile_latlon(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dem_cache"
    cache_dir.mkdir(parents=True)
    name = D.tile_name(-28, -49)
    _write_tif(cache_dir / f"{name}.tif", np.full((16, 16), 35.0, dtype=np.float32), -49.0, -27.0)

    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=cache_dir,
        coverages_dir=tmp_path / "coverages",
        offline=True,
        max_workers=2,
    )
    with TestClient(app) as client:
        # /api/dem/elevation hit e miss gracioso offline
        r_ok = client.get("/api/dem/elevation", params={"lat": -27.5976, "lon": -48.4636})
        assert r_ok.status_code == 200
        assert r_ok.json()["available"] is True
        assert r_ok.json()["elevation_m"] == pytest.approx(35.0)

        r_miss = client.get("/api/dem/elevation", params={"lat": -10.5, "lon": -40.5})
        assert r_miss.status_code == 200
        assert r_miss.json()["available"] is False
        assert r_miss.json()["elevation_m"] is None

        # F3: /api/links/calculate devolve lat/lon em cada ponto do perfil
        calc = client.post("/api/links/calculate", json={
            "tx_lat": -27.62705, "tx_lon": -48.51287,
            "rx_lat": -27.597565, "rx_lon": -48.463609,
            "step_m": 100.0,
        })
        assert calc.status_code == 200
        pts = calc.json()["result"]["profile"]
        assert len(pts) > 5
        assert "lat" in pts[0] and "lon" in pts[0]
        assert pts[0]["lat"] == pytest.approx(-27.62705, abs=1e-5)
        assert pts[-1]["lat"] == pytest.approx(-27.597565, abs=1e-5)

        # F2: show_weak=false / show_strong=false re-renderiza PNG válido
        job_r = client.post("/api/coverages/jobs", json={
            "name": "Teste Toggles", "lat": -27.597565, "lon": -48.463609,
            "max_range_km": 5.0, "resolution": "rapida", "profile_step_m": 200.0,
            "weak_threshold_dbm": -117.0, "strong_threshold_dbm": -90.0,
        })
        assert job_r.status_code == 202
        job_id = job_r.json()["job_id"]
        deadline = time.time() + 30.0
        st = {}
        while time.time() < deadline:
            st = client.get(f"/api/coverages/jobs/{job_id}").json()
            if st["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.05)
        assert st["status"] == "completed", st
        cov_id = st["coverage_id"]

        for params in [
            {"show_weak": "true", "show_strong": "true"},
            {"show_weak": "false", "show_strong": "true"},
            {"show_weak": "true", "show_strong": "false"},
            {"show_weak": "false", "show_strong": "false"},
        ]:
            pr = client.get(f"/api/coverages/{cov_id}/overlay.png", params=params)
            assert pr.status_code == 200
            assert pr.headers["content-type"] == "image/png"
            with Image.open(io.BytesIO(pr.content)) as im:
                assert im.mode == "RGBA"
                if params["show_weak"] == "false" and params["show_strong"] == "false":
                    # totalmente transparente
                    assert np.asarray(im)[:, :, 3].max() == 0
