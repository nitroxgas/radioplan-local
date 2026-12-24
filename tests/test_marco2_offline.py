"""Testes unitários e de API offline do Marco 2 (Gate K7 + N3-N5)."""
from __future__ import annotations

import io
import math
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient
from PIL import Image

from radioplan import coords as C
from radioplan import coverage as COV
from radioplan import csv_io as CSV
from radioplan import dem as D
from radioplan import rf as R
from radioplan.api import create_app
from radioplan.db import Database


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


# ============================================================ N3-N5 (dem.py)
def test_n3_nodata_sem_wrap_borda(tmp_path: Path) -> None:
    # Linha 0 vale 10 m (exceto pixel (0,0) = NaN); linha 7 (borda oposta) vale 900 m.
    # Sem wrap, (0,0) deve receber vizinhos da borda superior (~10 m), nunca ~455 m da borda sul.
    arr = np.full((8, 8), 10.0, dtype=np.float32)
    arr[-1, :] = 900.0
    arr[:, -1] = 900.0
    arr[0, 0] = np.nan
    name = D.tile_name(-28, -49)
    _write_tif(tmp_path / f"{name}.tif", arr, -49.0, -27.0)
    c = D.DemClient(tmp_path, offline=True)
    v = c.elevation(-27.0, -49.0)
    assert v == pytest.approx(10.0, abs=1e-3)


def test_n4_tile_100pct_nodata_levanta_dem_error(tmp_path: Path) -> None:
    arr = np.full((6, 6), -32768.0, dtype=np.float32)
    name = D.tile_name(-28, -49)
    _write_tif(tmp_path / f"{name}.tif", arr, -49.0, -27.0)
    c = D.DemClient(tmp_path, offline=True)
    with pytest.raises(D.DemError, match="100% nodata"):
        c.elevation(-27.5, -48.5)


def test_n5_tif_corrompido_levanta_dem_error(tmp_path: Path) -> None:
    name = D.tile_name(-28, -49)
    (tmp_path / f"{name}.tif").write_bytes(b"NOT_A_VALID_TIFF_BYTES_12345")
    c = D.DemClient(tmp_path, offline=True)
    with pytest.raises(D.DemError, match="corrompido"):
        c.elevation(-27.5, -48.5)


# ============================================================ db.py
def test_db_init_idempotente_pragmas_presets_e_fk(tmp_path: Path) -> None:
    db = Database(tmp_path / "radioplan.db", tmp_path / "coverages")
    db.init_db()
    db.init_db()  # idempotente

    pragmas = db.pragmas()
    assert pragmas["journal_mode"] == "wal"
    assert pragmas["foreign_keys"] == 1
    assert pragmas["busy_timeout"] >= 5000

    presets = db.list_presets()
    assert len(presets) == 6
    assert any("919,875" in p["name"] for p in presets)

    # set-home atômico: exatamente 1 home
    s1 = db.create_site({"name": "Base A", "lat": -27.6, "lon": -48.5, "is_home": True})
    s2 = db.create_site({"name": "Base B", "lat": -27.5, "lon": -48.4})
    assert db.set_home(s2["id"]) is not None
    sites = db.list_sites()
    homes = [s for s in sites if s["is_home"]]
    assert len(homes) == 1 and homes[0]["id"] == s2["id"]
    assert db.set_home(99999) is None

    # ON DELETE SET NULL em links e coverages
    link = db.create_link({
        "name": "A-B", "tx_site_id": s1["id"], "rx_site_id": s2["id"],
        "tx_name": "Base A", "tx_lat": -27.6, "tx_lon": -48.5,
        "rx_name": "Base B", "rx_lat": -27.5, "rx_lon": -48.4,
        "freq_mhz": 919.875, "params": {}, "result": {"fade_margin_db": 10.0},
    })
    cov_folder = tmp_path / "coverages" / "cov1"
    cov_folder.mkdir(parents=True)
    (cov_folder / "overlay.png").write_bytes(b"png")
    (cov_folder / "grid.npz").write_bytes(b"npz")
    (cov_folder / "export.kmz").write_bytes(b"kmz")
    cov = db.create_coverage({
        "name": "Cob A", "site_id": s1["id"], "site_name": "Base A",
        "lat": -27.6, "lon": -48.5, "freq_mhz": 919.875, "resolution": "rapida",
        "max_range_km": 10.0, "weak_threshold_dbm": -117.0, "strong_threshold_dbm": -107.0,
        "params": {}, "north": -27.5, "south": -27.7, "east": -48.4, "west": -48.6,
        "weak_area_km2": 10.0, "strong_area_km2": 5.0, "total_area_km2": 15.0,
        "overlay_relpath": "cov1/overlay.png", "grid_relpath": "cov1/grid.npz", "kmz_relpath": "cov1/export.kmz",
    })

    # deletar site referenciado não dá erro e preserva link/cobertura com *_site_id = None
    assert db.delete_site(s1["id"]) is True
    link_after = db.get_link(link["id"])
    assert link_after is not None and link_after["tx_site_id"] is None and link_after["rx_site_id"] == s2["id"]
    cov_after = db.get_coverage(cov["id"])
    assert cov_after is not None and cov_after["site_id"] is None

    # DELETE coverage remove pasta do disco
    assert cov_folder.exists()
    assert db.delete_coverage(cov["id"]) is True
    assert not cov_folder.exists()

    # proteção contra path traversal
    with pytest.raises(ValueError):
        db.resolve_coverage_file("../../etc/passwd")


# ============================================================ csv_io.py
def test_csv_3_formatos_encoding_virgula_decimal_e_erros() -> None:
    sites_src = [
        {
            "name": "Estação São José", "lat": -27.597565, "lon": -48.463609,
            "elevation_m": 10.5, "group_name": "Floripa", "description": "Repetidora Café", "zoom": 17,
        },
        {
            "name": "Morro das Almas", "lat": -27.627050, "lon": -48.512870,
            "elevation_m": 435.1, "group_name": "Floripa", "description": "Torre", "zoom": 19,
        },
    ]
    for fmt in ("extended", "rmo_comma", "rmo_semicolon"):
        text = CSV.export_sites_csv(sites_src, fmt=fmt)  # type: ignore[arg-type]
        detected, rows, errs = CSV.parse_sites_csv(text)
        assert detected == fmt
        assert len(errs) == 0
        assert len(rows) == 2
        assert rows[0]["name"] == "Estação São José"
        assert rows[0]["lat"] == pytest.approx(-27.597565, abs=1e-6)

    # utf-8-sig e latin-1 com acentos PT-BR
    raw_bom = ("﻿" + CSV.export_sites_csv(sites_src, "extended")).encode("utf-8")
    assert "Estação São José" in CSV.decode_csv_bytes(raw_bom)
    raw_latin1 = CSV.export_sites_csv(sites_src, "extended").encode("latin-1")
    assert "Estação São José" in CSV.decode_csv_bytes(raw_latin1)

    # vírgula decimal PT-BR com ';' + linha inválida reportada sem abortar válidas
    semi_pt = "\n".join([
        "Site A;-27,597565;-48,463609;18;12,5;Desc A;Grupo;GG52SJ;22J E750352 S6944808;''",
        "Site Invalido;95,0;-48,4;18;10;Lat fora;Grupo;GG52SJ;22J;''",
        "Site B;-27,62705;-48,51287;19;435,1;Desc B;Grupo;GG52RI;22J E745422 S6941639;''",
    ]) + "\n"
    fmt, rows, errs = CSV.parse_sites_csv(semi_pt)
    assert fmt == "rmo_semicolon"
    assert len(rows) == 2
    assert rows[0]["lat"] == pytest.approx(-27.597565)
    assert rows[0]["elevation_m"] == pytest.approx(12.5)
    assert len(errs) == 1 and errs[0]["line"] == 2


# ============================================================ coverage.py (K1-K6)
def test_coverage_disco_uniforme_wrap_area_png_kmz_e_sample(tmp_path: Path) -> None:
    lat0, lon0 = -27.597565, -48.463609
    r_km = 10.0
    r_m = r_km * 1000.0
    n_az, n_r = 72, 20

    # Grade polar sintética uniforme: metade interna >= -95 dBm (forte), metade externa -110 dBm (fraco)
    polar_rx = np.full((n_az, n_r), -110.0, dtype=np.float64)
    polar_rx[:, : n_r // 2] = -90.0
    # Campo elétrico incidente consistente: G_rx=3 dBi, L_rx=0.5 dB, f=919.875 MHz
    freq_mhz = 919.875
    g_rx, l_rx = 3.0, 0.5
    polar_e = polar_rx - g_rx + l_rx + 20.0 * math.log10(freq_mhz) + COV.FIELD_STRENGTH_CONST

    rx_grid, e_grid, bounds = COV.project_polar_to_raster(polar_rx, polar_e, lat0, lon0, r_m, raster_size=300)
    assert bounds["north"] > bounds["south"]
    assert bounds["east"] > bounds["west"]

    # Zero furos angulares (inclusive na costura 359° <-> 0° ao norte do centro)
    cy = rx_grid.shape[0] // 2
    cx = rx_grid.shape[1] // 2
    assert np.isfinite(rx_grid[cy - 30, cx])  # norte exato (0°/360°)
    assert np.isfinite(rx_grid[cy - 30, cx - 1])
    assert np.isfinite(rx_grid[cy - 30, cx + 1])

    # Área total deve bater pi * R^2 (±3%) e total == weak + strong
    weak_thr, strong_thr = -117.0, -100.0
    weak_km2, strong_km2, total_km2 = COV.compute_areas_km2(rx_grid, bounds, weak_thr, strong_thr)
    expected_area = math.pi * (r_km ** 2)
    assert total_km2 == pytest.approx(weak_km2 + strong_km2, abs=1e-9)
    assert abs(total_km2 - expected_area) / expected_area < 0.03
    assert strong_km2 > 0 and weak_km2 > 0

    # PNG RGBA válido
    png_path = tmp_path / "overlay.png"
    img = COV.render_overlay_png(rx_grid, weak_thr, strong_thr)
    img.save(str(png_path), format="PNG")
    with Image.open(str(png_path)) as im:
        assert im.mode == "RGBA"
        assert im.size == (300, 300)

    # KMZ ZIP válido com caracteres especiais XML (& e <) escapados
    kmz_path = tmp_path / "export.kmz"
    COV.write_kmz(
        kmz_path, png_path,
        name="Torre A & B <Norte>", description="Teste & <validação>",
        site_name="Base & <1>", lat0=lat0, lon0=lon0, bounds=bounds,
    )
    with zipfile.ZipFile(str(kmz_path), "r") as zf:
        names = set(zf.namelist())
        assert {"doc.kml", "overlay.png"} <= names
        kml_root = ET.fromstring(zf.read("doc.kml"))
        ns = {"k": COV.KML_NS}
        assert kml_root.find(".//k:Document/k:name", ns).text == "Torre A & B <Norte>"  # type: ignore[union-attr]
        assert float(kml_root.find(".//k:LatLonBox/k:north", ns).text) > float(kml_root.find(".//k:LatLonBox/k:south", ns).text)  # type: ignore[arg-type,union-attr]

    # grid.npz + sample dentro e fora dos bounds + fórmula dBuV/m (K1, K3)
    grid_path = tmp_path / "grid.npz"
    np.savez_compressed(
        str(grid_path),
        rx_dbm=rx_grid.astype(np.float32), e_dbuvm=e_grid.astype(np.float32),
        north=bounds["north"], south=bounds["south"], east=bounds["east"], west=bounds["west"],
        lat0=lat0, lon0=lon0, max_range_m=r_m,
        weak_threshold_dbm=weak_thr, strong_threshold_dbm=strong_thr, freq_mhz=freq_mhz,
    )
    s_in = COV.sample_coverage(grid_path, lat0, lon0)
    assert s_in["out_of_bounds"] is False
    assert s_in["band"] == "strong"
    expected_e = s_in["received_dbm"] - g_rx + l_rx + 20.0 * math.log10(freq_mhz) + 77.2157
    assert s_in["field_strength_dbuvm"] == pytest.approx(expected_e, abs=0.05)
    assert s_in["received_uv"] == pytest.approx(R.dbm_to_uv(s_in["received_dbm"]), rel=1e-4)

    s_out = COV.sample_coverage(grid_path, lat0 + 2.0, lon0)
    assert s_out == {
        "out_of_bounds": True,
        "received_dbm": None,
        "received_uv": None,
        "field_strength_dbuvm": None,
        "band": None,
    }


# ============================================================ api.py + JobManager
def _make_flat_cache(cache_dir: Path) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    name = D.tile_name(-28, -49)
    _write_tif(cache_dir / f"{name}.tif", np.full((16, 16), 20.0, dtype=np.float32), -49.0, -27.0)


def test_api_completa_e_job_concluido(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dem_cache"
    _make_flat_cache(cache_dir)
    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=cache_dir,
        coverages_dir=tmp_path / "coverages",
        offline=True,
        max_workers=2,
    )
    with TestClient(app) as client:
        # health
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"
        assert r.json()["dem_cache"]["tiles_tif"] == 1

        # coords/parse (4 formatos + 422)
        for q, expected_fmt in [
            ("-27.597565, -48.463609", "decimal"),
            ("""27°35'51.24" S, 48°27'48.99" W""", "dms"),
            ("GG52SJ", "qra"),
            ("22J E750352 S6944808", "utm"),
        ]:
            resp = client.get("/api/coords/parse", params={"q": q})
            assert resp.status_code == 200, (q, resp.text)
            body = resp.json()
            assert body["input_format"] == expected_fmt
            assert body["qra"]["qra6"] == "GG52SJ"
            assert body["utm"]["zone"] == 22 and body["utm"]["hemisphere"] == "S"
        assert client.get("/api/coords/parse", params={"q": "texto_invalido"}).status_code == 422

        # sites CRUD + set-home + CSV import (skip/update) & export
        s1 = client.post("/api/sites", json={"name": "Morro", "lat": -27.62705, "lon": -48.51287, "auto_elevation": True}).json()
        assert s1["elevation_m"] == pytest.approx(20.0)
        s2 = client.post("/api/sites", json={"name": "Base", "lat": -27.597565, "lon": -48.463609, "group_name": "Floripa"}).json()
        assert client.post(f"/api/sites/{s2['id']}/set-home").json()["is_home"] is True
        assert client.put(f"/api/sites/{s1['id']}", json={"group_name": "Floripa"}).json()["group_name"] == "Floripa"
        assert len(client.get("/api/sites", params={"group": "Floripa"}).json()) == 2

        csv_payload = "Base,-27.597565,-48.463609\nNova,-27.58,-48.47\n"
        imp1 = client.post("/api/sites/import-csv?on_duplicate=skip", files={"file": ("s.csv", csv_payload.encode("utf-8"), "text/csv")}).json()
        assert imp1["imported"] == 1 and imp1["skipped"] == 1
        imp2 = client.post("/api/sites/import-csv?on_duplicate=update", files={"file": ("s.csv", csv_payload.encode("utf-8"), "text/csv")}).json()
        assert imp2["updated"] == 2
        exp = client.get("/api/sites/export-csv", params={"format": "rmo_semicolon"})
        assert exp.status_code == 200 and "GG52SJ" in exp.text

        # presets CRUD
        assert len(client.get("/api/presets").json()) == 6
        p_new = client.post("/api/presets", json={
            "name": "Custom 700", "freq_mhz": 700.0, "tx_power_w": 2.0, "rx_sensitivity_dbm": -120.0,
        }).json()
        assert client.put(f"/api/presets/{p_new['id']}", json={"tx_power_w": 5.0}).json()["tx_power_w"] == 5.0
        assert client.delete(f"/api/presets/{p_new['id']}").status_code == 200

        # links/calculate (< 200 ms) + CRUD + filtros
        t0 = time.perf_counter()
        calc = client.post("/api/links/calculate", json={"tx_site_id": s1["id"], "rx_site_id": s2["id"]})
        dt_ms = (time.perf_counter() - t0) * 1000.0
        assert calc.status_code == 200
        assert dt_ms < 200.0
        assert "field_strength_dbuvm" in calc.json()["result"]

        saved = client.post("/api/links", json={"name": "Morro-Base", "tx_site_id": s1["id"], "rx_site_id": s2["id"], "freq_mhz": 919.875}).json()
        assert len(client.get("/api/links", params={"freq_min": 900, "freq_max": 930}).json()) == 1
        assert len(client.get("/api/links", params={"freq_min": 1000}).json()) == 0
        assert client.delete(f"/api/links/{saved['id']}").status_code == 200

        # coverage 422 se strong <= weak
        bad_cov = client.post("/api/coverages/jobs", json={
            "name": "Inv", "lat": -27.597565, "lon": -48.463609,
            "weak_threshold_dbm": -100.0, "strong_threshold_dbm": -100.0,
        })
        assert bad_cov.status_code == 422

        # coverage job completo (progresso monotônico 0->100) + endpoints PNG/KMZ/sample/DELETE
        job_resp = client.post("/api/coverages/jobs", json={
            "name": "Cob & <Teste>", "site_id": s2["id"],
            "max_range_km": 5.0, "resolution": "rapida", "profile_step_m": 200.0,
            "weak_threshold_dbm": -117.0, "strong_threshold_dbm": -105.0,
        })
        assert job_resp.status_code == 202
        job_id = job_resp.json()["job_id"]
        progress_seen: list[int] = []
        deadline = time.time() + 30.0
        status_obj = {}
        while time.time() < deadline:
            status_obj = client.get(f"/api/coverages/jobs/{job_id}").json()
            progress_seen.append(status_obj["progress"])
            if status_obj["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.05)
        assert status_obj["status"] == "completed", status_obj
        assert progress_seen == sorted(progress_seen)
        assert progress_seen[-1] == 100

        cov_id = status_obj["coverage_id"]
        cov = client.get(f"/api/coverages/{cov_id}").json()
        assert cov["total_area_km2"] > 0
        assert cov["total_area_km2"] == pytest.approx(cov["weak_area_km2"] + cov["strong_area_km2"], abs=1e-3)

        png_r = client.get(f"/api/coverages/{cov_id}/overlay.png")
        assert png_r.status_code == 200 and png_r.headers["content-type"] == "image/png"
        Image.open(io.BytesIO(png_r.content)).verify()

        kmz_r = client.get(f"/api/coverages/{cov_id}/export.kmz")
        assert kmz_r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(kmz_r.content), "r") as zf:
            assert {"doc.kml", "overlay.png"} <= set(zf.namelist())
            ET.fromstring(zf.read("doc.kml"))

        smp_in = client.get(f"/api/coverages/{cov_id}/sample", params={"lat": -27.597565, "lon": -48.463609}).json()
        assert smp_in["out_of_bounds"] is False and smp_in["received_dbm"] is not None
        smp_out = client.get(f"/api/coverages/{cov_id}/sample", params={"lat": -20.0, "lon": -48.0}).json()
        assert smp_out["out_of_bounds"] is True and smp_out["received_dbm"] is None

        # DELETE coverage limpa banco e disco
        cov_dir = (tmp_path / "coverages" / job_id)
        assert cov_dir.exists()
        assert client.delete(f"/api/coverages/{cov_id}").status_code == 200
        assert not cov_dir.exists()
        assert client.get(f"/api/coverages/{cov_id}").status_code == 404


def test_job_cancelamento_deterministico_sem_orfaos(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dem_cache"
    _make_flat_cache(cache_dir)
    covs_dir = tmp_path / "coverages"
    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=cache_dir,
        coverages_dir=covs_dir,
        offline=True,
        max_workers=2,
        batch_delay_s=0.15,
    )
    with TestClient(app) as client:
        r = client.post("/api/coverages/jobs", json={
            "name": "Cancelar", "lat": -27.597565, "lon": -48.463609,
            "max_range_km": 5.0, "resolution": "rapida", "profile_step_m": 200.0,
        })
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        # aguarda iniciar e cancela
        time.sleep(0.1)
        c_resp = client.post(f"/api/coverages/jobs/{job_id}/cancel")
        assert c_resp.status_code == 200
        deadline = time.time() + 15.0
        st = {}
        while time.time() < deadline:
            st = client.get(f"/api/coverages/jobs/{job_id}").json()
            if st["status"] in ("cancelled", "completed", "failed"):
                break
            time.sleep(0.05)
        assert st["status"] == "cancelled", st
        assert st["coverage_id"] is None
        assert client.get("/api/coverages").json() == []
        assert list(covs_dir.iterdir()) == []
