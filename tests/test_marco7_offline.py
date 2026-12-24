"""Testes offline do Marco 7 (Clutter WorldCover + População WorldPop + Cache Regional + Q1-Q6)."""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan.api import create_app
from radioplan.clutter import clutter_terminal_loss_db, worldcover_tile_index, worldcover_tile_name
from radioplan.population import resolve_country_iso3


def _make_flat_dem_tile(cache_dir: Path, lat_deg: int = -28, lon_deg: int = -49, elev_m: float = 50.0) -> None:
    ns = "N" if lat_deg >= 0 else "S"
    ew = "E" if lon_deg >= 0 else "W"
    fname = f"Copernicus_DSM_COG_10_{ns}{abs(lat_deg):02d}_00_{ew}{abs(lon_deg):03d}_00_DEM.tif"
    arr = np.full((100, 100), float(elev_m), dtype=np.float32)
    tifffile.imwrite(str(cache_dir / fname), arr)


def _seed_synthetic_clutter_cache(clutter_dir: Path, lat: float, lon: float, land_class: int) -> None:
    """Grava bloco sintético no cache de clutter para testes 100% offline."""
    lat0, lon0 = worldcover_tile_index(lat, lon)
    tname = worldcover_tile_name(lat0, lon0)
    tdir = clutter_dir / tname
    tdir.mkdir(parents=True, exist_ok=True)
    dx = 1.0 / 12000.0
    dy = 1.0 / 12000.0
    y0 = float(lat0 + 3)
    x0 = float(lon0)
    tile_h = 1024
    tile_w = 1024
    meta = {
        "url": "https://offline.invalid/fake.tif",
        "height": 36000,
        "width": 36000,
        "tile_h": tile_h,
        "tile_w": tile_w,
        "dx": dx,
        "dy": dy,
        "x0": x0,
        "y0": y0,
        "compression": 8,
        "offsets": [0],
        "counts": [0],
    }
    (tdir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    row = int((y0 - lat) / dy)
    col = int((lon - x0) / dx)
    tr, tc = row // tile_h, col // tile_w
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if tr + dr >= 0 and tc + dc >= 0:
                arr = np.full((tile_h, tile_w), land_class, dtype=np.uint8)
                np.savez_compressed(tdir / f"blk_{tr + dr}_{tc + dc}.npz", data=arr)


def _seed_synthetic_population_tif(
    pop_dir: Path,
    iso3: str = "BRA",
    west: float = -48.70,
    north: float = -27.40,
    dx: float = 0.001,
    dy: float = 0.001,
    rows: int = 350,
    cols: int = 350,
    pop_per_cell: float = 10.0,
) -> Path:
    """Cria GeoTIFF striped sintético de população compatível com WorldPop."""
    pop_dir.mkdir(parents=True, exist_ok=True)
    dest = pop_dir / f"{iso3.lower()}_ppp_2020_UNadj_constrained.tif"
    arr = np.full((rows, cols), pop_per_cell, dtype=np.float32)
    extratags = [
        (33550, "d", 3, (dx, dy, 0.0), True),  # ModelPixelScaleTag
        (33922, "d", 6, (0.0, 0.0, 0.0, west, north, 0.0), True),  # ModelTiepointTag
        (42113, "s", 0, "-99999", True),  # GDAL_NODATA
    ]
    tifffile.imwrite(
        str(dest),
        arr,
        compression="deflate",
        rowsperstrip=64,
        extratags=extratags,
    )
    return dest


def _extract_pdf_text(pdf_bytes: bytes, tmp_path: Path, name: str) -> str:
    assert pdf_bytes.startswith(b"%PDF-")
    p = tmp_path / name
    p.write_bytes(pdf_bytes)
    proc = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(p), "-"], capture_output=True, text=True, encoding="utf-8", check=True
    )
    return proc.stdout


def _wait_job(client: TestClient, job_id: str, timeout_s: float = 30.0) -> dict:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        st = client.get(f"/api/coverages/jobs/{job_id}").json()
        if st["status"] in ("completed", "failed", "cancelled"):
            return st
        time.sleep(0.1)
    raise TimeoutError(f"job {job_id} timeout")


def test_p_c_country_resolution_fra_nor_coastal_and_ocean() -> None:
    """Q6: fallback ISO_A3 == '-99' (FRA/NOR) + ponto costeiro Florianópolis (<= 25 km -> BRA) + oceano (None)."""
    iso_paris, est_paris, _ = resolve_country_iso3(48.8566, 2.3522)
    assert iso_paris == "FRA" and not est_paris

    iso_oslo, est_oslo, _ = resolve_country_iso3(59.9139, 10.7522)
    assert iso_oslo == "NOR" and not est_oslo

    iso_flp, _est_flp, _ = resolve_country_iso3(-27.5954, -48.5480)
    assert iso_flp == "BRA"

    iso_ocean, est_ocean, _ = resolve_country_iso3(-30.0, -30.0)
    assert iso_ocean is None and not est_ocean


def test_p_b_clutter_loss_formula_and_pydantic_validation(tmp_path: Path) -> None:
    """P-B: correção por altura AGL, escala de frequência e validação Pydantic (0<=loss<=40, h_ref>0)."""
    # Água -> 0 dB; Árvores (10) em 900 MHz com h_agl=0 -> 12 dB; acima de h_ref=15m -> 0 dB
    assert clutter_terminal_loss_db(80, 2.0, 900.0) == 0.0
    assert clutter_terminal_loss_db(10, 0.0, 900.0) == pytest.approx(12.0, abs=1e-6)
    assert clutter_terminal_loss_db(10, 7.5, 900.0) == pytest.approx(6.0, abs=1e-6)
    assert clutter_terminal_loss_db(10, 20.0, 900.0) == 0.0
    # Frequência maior aumenta perda (clamp [0.5, 2.0])
    assert clutter_terminal_loss_db(50, 5.0, 2400.0) > clutter_terminal_loss_db(50, 5.0, 900.0)

    cache_dir = tmp_path / "dem"
    cache_dir.mkdir()
    _make_flat_dem_tile(cache_dir)
    app = create_app(db_path=tmp_path / "v.db", cache_dir=cache_dir, offline=True)
    with TestClient(app) as client:
        base = {"tx_lat": -27.60, "tx_lon": -48.50, "rx_lat": -27.58, "rx_lon": -48.50, "freq_mhz": 915.0}
        r_bad_loss = client.post("/api/links/calculate", json={**base, "clutter_loss_table": {"10": 55.0}})
        assert r_bad_loss.status_code == 422
        r_bad_href = client.post("/api/links/calculate", json={**base, "clutter_h_ref_table": {"10": 0.0}})
        assert r_bad_href.status_code == 422


def test_q1_q2_q3_q4_q6_clutter_population_invalidation_cache_and_pdf(tmp_path: Path) -> None:
    """Cobre clutter off/on, população individual+combinada sem dupla contagem, Q3 invalidação, Q4 cache e PDF PT-BR."""
    dem_dir = tmp_path / "dem"
    dem_dir.mkdir()
    _make_flat_dem_tile(dem_dir, -28, -49, elev_m=45.0)
    clutter_dir = tmp_path / "cache" / "clutter"
    pop_dir = tmp_path / "cache" / "population"

    app = create_app(
        db_path=tmp_path / "m7.db",
        cache_dir=dem_dir,
        clutter_cache_dir=clutter_dir,
        population_cache_dir=pop_dir,
        offline=True,
    )

    with TestClient(app) as client:
        s1 = client.post("/api/sites", json={"name": "Morro A", "lat": -27.585, "lon": -48.532}).json()
        s2 = client.post("/api/sites", json={"name": "Morro B", "lat": -27.593, "lon": -48.565}).json()

        # 1) Offline sem cache: enlace com clutter dá aviso mas nunca 500
        link_req = {
            "tx_site_id": s1["id"], "rx_site_id": s2["id"],
            "tx_antenna_height_m": 6.0, "rx_antenna_height_m": 3.0,
            "freq_mhz": 915.0, "step_m": 100.0,
        }
        r_off = client.post("/api/links/calculate", json={**link_req, "clutter_enabled": False}).json()["result"]
        r_miss = client.post("/api/links/calculate", json={**link_req, "clutter_enabled": True}).json()["result"]
        assert r_miss["clutter_loss_db"] == 0.0
        assert any("clutter" in w.lower() for w in r_miss["warnings"])

        # 2) Semeia clutter sintético classe 50 (Urbano) -> perda > 0 e sinal menor
        _seed_synthetic_clutter_cache(clutter_dir, -27.585, -48.532, land_class=50)
        r_on = client.post("/api/links/calculate", json={**link_req, "clutter_enabled": True}).json()["result"]
        assert r_on["clutter_enabled"] is True
        assert r_on["clutter_loss_db"] > 10.0
        assert r_on["received_dbm"] == pytest.approx(r_off["received_dbm"] - r_on["clutter_loss_db"], abs=0.05)

        # PDF de enlace com clutter (pdftotext UTF-8 PT-BR sem '?')
        r_lpdf = client.post("/api/links/export.pdf", json={**link_req, "name": "Enlace Clutter", "clutter_enabled": True})
        assert r_lpdf.status_code == 200
        txt_lpdf = _extract_pdf_text(r_lpdf.content, tmp_path, "link_clutter.pdf")
        assert "Clutter (ESA WorldCover 2021, 10 m)" in txt_lpdf
        assert "Área construída" in txt_lpdf
        assert "?" not in txt_lpdf

        # 3) Coberturas: sem clutter vs com clutter (Q1 spawn-safe)
        j1 = client.post("/api/coverages/jobs", json={
            "name": "Cob 1", "site_id": s1["id"], "freq_mhz": 915.0,
            "antenna_height_m": 8.0, "mobile_height_m": 2.0,
            "max_range_km": 3.0, "resolution": "rapida", "clutter_enabled": False,
        }).json()
        st1 = _wait_job(client, j1["job_id"])
        assert st1["status"] == "completed"
        cov1_id = st1["coverage_id"]

        j2 = client.post("/api/coverages/jobs", json={
            "name": "Cob 2 Clutter", "site_id": s2["id"], "freq_mhz": 915.0,
            "antenna_height_m": 8.0, "mobile_height_m": 2.0,
            "max_range_km": 3.0, "resolution": "rapida", "clutter_enabled": True,
        }).json()
        st2 = _wait_job(client, j2["job_id"])
        assert st2["status"] == "completed"
        cov2_id = st2["coverage_id"]

        # 4) Offline sem cache de população -> HTTP 409 (nunca 500)
        r_pop_miss = client.post(f"/api/coverages/{cov1_id}/population")
        assert r_pop_miss.status_code == 409

        # 5) Semeia raster sintético de população BRA e calcula individual + combinada (sem dupla contagem!)
        _seed_synthetic_population_tif(pop_dir, iso3="BRA")
        p1 = client.post(f"/api/coverages/{cov1_id}/population")
        assert p1.status_code == 200
        pop1 = p1.json()["population"]
        assert pop1["population_total"] > 0
        assert pop1["population_strong"] + pop1["population_weak"] == pop1["population_total"]
        assert pop1["source"] == "WorldPop 2020 constrained (UNadj), ~100 m"

        p2 = client.post(f"/api/coverages/{cov2_id}/population").json()["population"]
        assert p2["population_strong"] + p2["population_weak"] == p2["population_total"]

        # PDF individual inclui População Coberta + Fonte literal
        r_cpdf = client.get(f"/api/coverages/{cov1_id}/export.pdf")
        assert r_cpdf.status_code == 200
        txt_cpdf = _extract_pdf_text(r_cpdf.content, tmp_path, "cov_pop.pdf")
        assert "População Coberta" in txt_cpdf
        assert "WorldPop 2020 constrained (UNadj), ~100 m" in txt_cpdf
        assert "?" not in txt_cpdf

        p2 = client.post(f"/api/coverages/{cov2_id}/population")
        assert p2.status_code == 200
        pop2 = p2.json()["population"]
        assert pop2["population_strong"] + pop2["population_weak"] == pop2["population_total"]

        # Combinação: população sem dupla contagem (total <= pop1 + pop2 quando há sobreposição)
        comb = client.post("/api/coverages/combine", json={
            "coverage_ids": [cov1_id, cov2_id], "name": "Comb M7", "mode": "best_signal",
        }).json()
        comb_id = comb["id"]
        pc = client.post(f"/api/coverages/combined/{comb_id}/population?mode=overlap")
        assert pc.status_code == 200
        pop_c = pc.json()["population"]
        assert pop_c["population_strong"] + pop_c["population_weak"] == pop_c["population_total"]
        assert pop_c["population_total"] <= pop1["population_total"] + pop2["population_total"]
        assert pop_c["population_redundant"] >= 0

        # PDF combinada inclui População Coberta sem dupla contagem
        r_comb_pdf = client.get(f"/api/coverages/combined/{comb_id}/export.pdf?mode=overlap")
        assert r_comb_pdf.status_code == 200
        txt_comb = _extract_pdf_text(r_comb_pdf.content, tmp_path, "comb_pop.pdf")
        assert "População Coberta (sem dupla contagem)" in " ".join(txt_comb.split())
        assert "WorldPop 2020 constrained (UNadj), ~100 m" in txt_comb
        assert "?" not in txt_comb

        # 6) Q3: invalidação de population.json após replace_coverage_id e PUT /api/coverages/combined/{id}
        j_rep = client.post("/api/coverages/jobs", json={
            "name": "Cob 1 Atualizada", "site_id": s1["id"], "freq_mhz": 915.0,
            "max_range_km": 3.5, "resolution": "rapida", "replace_coverage_id": cov1_id,
        }).json()
        assert _wait_job(client, j_rep["job_id"])["status"] == "completed"
        assert client.get(f"/api/coverages/{cov1_id}/population").json()["calculated"] is False

        r_cput = client.put(f"/api/coverages/combined/{comb_id}", json={
            "coverage_ids": [cov1_id, cov2_id], "name": "Comb M7 Atualizada", "mode": "best_signal",
        })
        assert r_cput.status_code == 200
        assert client.get(f"/api/coverages/combined/{comb_id}/population").json()["calculated"] is False

        # 7) Q4: status e limpeza de cache regional (422 para kind inválido; nunca toca dem_cache nem DB)
        st_cache = client.get("/api/cache/regional/status").json()
        assert st_cache["clutter"]["files"] > 0
        assert st_cache["population"]["files"] > 0

        assert client.delete("/api/cache/regional/dem").status_code == 422
        r_clr = client.delete("/api/cache/regional/all")
        assert r_clr.status_code == 200
        assert r_clr.json()["status"]["total_bytes"] == 0
        # DEM e coberturas continuam 100% intactos!
        assert (dem_dir / "Copernicus_DSM_COG_10_S28_00_W049_00_DEM.tif").is_file()
        assert len(client.get("/api/coverages").json()) == 2
