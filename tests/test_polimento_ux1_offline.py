"""Testes do Polimento UX 1 — veredito de viabilidade em campo (U1)."""
from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.link_verdict import FRESNEL_NOT_EVALUATED, compute_field_verdict


def _extract_pdf_text(pdf_bytes: bytes, tmp_path: Path, name: str) -> str:
    assert pdf_bytes.startswith(b"%PDF-")
    p = tmp_path / name
    p.write_bytes(pdf_bytes)
    proc = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(p), "-"], capture_output=True, text=True, encoding="utf-8", check=True
    )
    return proc.stdout


@pytest.mark.parametrize(
    "margin, fresnel, expected",
    [
        (-0.1, 1.0, "ruim"),
        (0.0, -0.01, "ruim"),
        (2.99, -0.01, "ruim"),
        (3.0, -0.01, "marginal"),
        (9.99, 0.8, "marginal"),
        (10.0, 0.59, "marginal"),
        (10.0, 0.60, "bom"),
        (15.0, None, "marginal"),
        (-1.0, None, "ruim"),
    ],
)
def test_field_verdict_9_bordas(margin: float, fresnel: float | None, expected: str) -> None:
    v = compute_field_verdict(margin, fresnel, rx_power_dbm=-100.0, rx_threshold_dbm=-110.0, los_clear=True)
    assert v["status"] == expected
    assert v["label"]
    assert v["summary"]
    assert "?" not in v["summary"] + v["label"]
    keys = [f["key"] for f in v["factors"]]
    for k in ("fade_margin_db", "rx_power_dbm", "rx_threshold_dbm", "fresnel_clearance_pct", "los_clear"):
        assert k in keys
    if fresnel is None:
        fres = next(f for f in v["factors"] if f["key"] == "fresnel_clearance_pct")
        assert fres["value"] is None
        assert fres["detail"] == FRESNEL_NOT_EVALUATED


def _make_dem(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    arr = np.full((100, 100), 120.0, dtype=np.float32)
    tifffile.imwrite(str(cache_dir / "Copernicus_DSM_COG_10_S28_00_W049_00_DEM.tif"), arr)


def test_field_verdict_api_legado_e_pdf(tmp_path: Path) -> None:
    dem_dir = tmp_path / "dem_cache"
    _make_dem(dem_dir)
    db_file = tmp_path / "ux1.db"
    app = create_app(db_path=db_file, cache_dir=dem_dir, offline=True)
    req = {
        "name": "Enlace UX1",
        "tx_lat": -27.5850, "tx_lon": -48.5320, "tx_antenna_height_m": 12.0,
        "rx_lat": -27.5930, "rx_lon": -48.5650, "rx_antenna_height_m": 6.0,
        "freq_mhz": 915.0, "tx_power_w": 1.0, "step_m": 50.0,
    }
    with TestClient(app) as client:
        r = client.post("/api/links/calculate", json=req)
        assert r.status_code == 200
        res = r.json()["result"]
        v = res["field_verdict"]
        assert v["status"] in ("bom", "marginal", "ruim")
        expected = compute_field_verdict(
            res["fade_margin_db"], res["min_clearance_pct"] / 100.0,
            rx_power_dbm=res["received_dbm"], rx_threshold_dbm=res["rx_sensitivity_dbm"], los_clear=res["los_clear"],
        )
        assert v == expected

        saved = client.post("/api/links", json=req).json()
        lid = saved["id"]
        assert saved["result"]["field_verdict"]["status"] == v["status"]

        # Simula enlace legado: remove field_verdict do result_json persistido
        conn = sqlite3.connect(str(db_file))
        row = conn.execute("SELECT result_json FROM links WHERE id = ?", (lid,)).fetchone()
        stored = json.loads(row[0])
        stored.pop("field_verdict", None)
        conn.execute("UPDATE links SET result_json = ? WHERE id = ?", (json.dumps(stored), lid))
        conn.commit()
        raw = json.loads(conn.execute("SELECT result_json FROM links WHERE id = ?", (lid,)).fetchone()[0])
        conn.close()
        assert "field_verdict" not in raw

        got = client.get(f"/api/links/{lid}").json()
        assert got["result"]["field_verdict"]["status"] == v["status"]
        lst = client.get("/api/links").json()
        assert next(x for x in lst if x["id"] == lid)["result"]["field_verdict"]["label"] == v["label"]

        pdfs = {
            "adhoc": client.post("/api/links/export.pdf", json=req),
            "saved_get": client.get(f"/api/links/{lid}/export.pdf"),
            "saved_post": client.post(f"/api/links/{lid}/export.pdf", json={}),
        }
        for key, rp in pdfs.items():
            assert rp.status_code == 200, key
            txt = _extract_pdf_text(rp.content, tmp_path, f"{key}.pdf")
            assert "Veredito de Viabilidade em Campo" in txt, key
            assert v["label"] in " ".join(txt.split()), key
            assert "?" not in txt, key
