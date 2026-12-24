"""Testes offline do Marco 6 (P1 Edição Completa + P2 PDF UTF-8 + P4 Ultra/Máxima + P5 NB1-NB4)."""
from __future__ import annotations

import base64
import io
import sqlite3
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from radioplan.api import create_app
from radioplan.coverage import RESOLUTION_PRESETS, RESOLUTION_RASTER_SIZE


def _make_flat_dem_tile(cache_dir: Path, lat_deg: int = -28, lon_deg: int = -49, elev_m: float = 50.0) -> None:
    """Cria tile SRTM sintético plano (.hgt) no cache local para testes 100% offline."""
    ns = "N" if lat_deg >= 0 else "S"
    ew = "E" if lon_deg >= 0 else "W"
    fname = f"{ns}{abs(lat_deg):02d}{ew}{abs(lon_deg):03d}.hgt"
    tile_path = cache_dir / fname
    n = 1201
    arr = np.full((n, n), int(elev_m), dtype=">i2")
    tile_path.write_bytes(arr.tobytes())


def _make_sample_png_b64(w: int = 320, h: int = 200) -> str:
    img = Image.new("RGB", (w, h), (30, 80, 140))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _extract_pdf_text(pdf_bytes: bytes, tmp_path: Path, name: str) -> str:
    assert pdf_bytes.startswith(b"%PDF-")
    p = tmp_path / name
    p.write_bytes(pdf_bytes)
    proc = subprocess.run(
        ["pdftotext", "-enc", "UTF-8", str(p), "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return proc.stdout


def _wait_job(client: TestClient, job_id: str, timeout_s: float = 30.0) -> dict:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        st = client.get(f"/api/coverages/jobs/{job_id}").json()
        if st["status"] in ("completed", "failed", "cancelled"):
            return st
        time.sleep(0.1)
    raise TimeoutError(f"job {job_id} não concluiu em {timeout_s}s")


def _make_directional_ant_bytes(fb_db: float = 20.0, v_slope: float = 1.0) -> bytes:
    h360 = [round(fb_db * (1.0 - np.cos(np.radians(az))) / 2.0, 4) for az in range(360)]
    v181 = [round(abs(elev) * v_slope, 4) for elev in range(-90, 91)]
    return ("\n".join(f"{v:.4f}" for v in (h360 + v181))).encode("utf-8")


def test_p1_nb1_nb2_nb4_links_edit_and_antennas(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dem_cache"
    cache_dir.mkdir()
    _make_flat_dem_tile(cache_dir, -28, -49, elev_m=40.0)
    db_path = tmp_path / "test.db"
    app = create_app(db_path=db_path, cache_dir=cache_dir)

    with TestClient(app) as client:
        # NB2: sanitização de nome de arquivo Windows e Linux no upload .ant
        raw = _make_directional_ant_bytes(fb_db=24.0, v_slope=1.5)
        r_win = client.post(
            "/api/antennas/upload",
            files={"file": (r"C:\Users\nitro\Desktop\Yagi_915.ant", raw, "text/plain")},
            data={"name": "Yagi Win"},
        )
        assert r_win.status_code in (200, 201)
        ant1 = r_win.json()
        assert ant1["original_filename"] == "Yagi_915.ant"

        r_lin = client.post(
            "/api/antennas/upload",
            files={"file": ("/tmp/sub/Painel_Setor.ant", raw, "text/plain")},
            data={"name": "Painel Lin"},
        )
        assert r_lin.status_code in (200, 201)
        ant2 = r_lin.json()
        assert ant2["original_filename"] == "Painel_Setor.ant"

        # NB4: tx_auto_align=True alinha azimute horizontal mas mantém avaliação vertical
        req_nb4 = {
            "tx_lat": -27.62, "tx_lon": -48.50, "tx_antenna_height_m": 250.0,
            "rx_lat": -27.58, "rx_lon": -48.50, "rx_antenna_height_m": 5.0,
            "freq_mhz": 915.0, "step_m": 100.0,
            "tx_antenna_id": ant1["id"],
            "tx_tilt_deg": 0.0,
        }
        r_auto = client.post("/api/links/calculate", json={**req_nb4, "tx_auto_align": True}).json()["result"]
        az_tx = r_auto["azimuth_tx_tn"]
        r_manual = client.post(
            "/api/links/calculate",
            json={**req_nb4, "tx_auto_align": False, "tx_antenna_azimuth_deg": az_tx},
        ).json()["result"]
        assert r_auto["tx_antenna_atten_db"] > 2.0  # plano vertical avaliado (tilt_tx ~ -3.1°)
        assert abs(r_auto["tx_antenna_atten_db"] - r_manual["tx_antenna_atten_db"]) < 1e-6

        # P1 + NB1: criar enlace e atualizar in-place via PUT /api/links/{id}
        s1 = client.post("/api/sites", json={"name": "Torre A", "lat": -27.62, "lon": -48.50}).json()
        s2 = client.post("/api/sites", json={"name": "Torre B", "lat": -27.58, "lon": -48.50}).json()
        created = client.post("/api/links", json={
            "name": "Enlace Inicial",
            "tx_site_id": s1["id"],
            "rx_site_id": s2["id"],
            "freq_mhz": 915.0,
            "tx_antenna_id": ant1["id"],
            "rx_antenna_id": ant2["id"],
            "step_m": 100.0,
        }).json()
        lid = created["id"]
        created_at = created["created_at"]

        # NB1: colunas SQLite tx_antenna_id e rx_antenna_id gravadas no POST
        with sqlite3.connect(db_path) as conn:
            row = conn.execute("SELECT tx_antenna_id, rx_antenna_id FROM links WHERE id = ?", (lid,)).fetchone()
            assert row == (ant1["id"], ant2["id"])

        # PUT in-place: preserva id e created_at e atualiza colunas de antena
        upd = client.put(f"/api/links/{lid}", json={
            "name": "Enlace Atualizado Ção",
            "tx_site_id": s1["id"],
            "rx_site_id": s2["id"],
            "freq_mhz": 920.0,
            "tx_antenna_id": ant2["id"],
            "rx_antenna_id": ant1["id"],
            "step_m": 100.0,
        })
        assert upd.status_code == 200
        upd_data = upd.json()
        assert upd_data["id"] == lid
        assert upd_data["created_at"] == created_at
        assert upd_data["name"] == "Enlace Atualizado Ção"
        assert upd_data["freq_mhz"] == 920.0
        with sqlite3.connect(db_path) as conn:
            row = conn.execute("SELECT tx_antenna_id, rx_antenna_id FROM links WHERE id = ?", (lid,)).fetchone()
            assert row == (ant2["id"], ant1["id"])

        # P2: PDF ad-hoc (POST /api/links/export.pdf — testa ordem de rotas!) e PDF salvo (GET e POST)
        r_pdf_adhoc = client.post("/api/links/export.pdf", json={
            "name": "Relatório Enlace Ad-Hoc Ção",
            "tx_site_id": s1["id"],
            "rx_site_id": s2["id"],
            "freq_mhz": 915.0,
            "tx_antenna_id": ant1["id"],
            "step_m": 100.0,
        })
        assert r_pdf_adhoc.status_code == 200
        assert r_pdf_adhoc.headers["content-type"].startswith("application/pdf")
        txt_adhoc = _extract_pdf_text(r_pdf_adhoc.content, tmp_path, "link_adhoc.pdf")
        assert "Relatório Enlace Ad-Hoc Ção" in txt_adhoc
        assert "Margem de Desvanecimento" in txt_adhoc
        assert "Fresnel" in txt_adhoc
        assert "°" in txt_adhoc

        r_pdf_saved_get = client.get(f"/api/links/{lid}/export.pdf")
        assert r_pdf_saved_get.status_code == 200
        txt_saved = _extract_pdf_text(r_pdf_saved_get.content, tmp_path, "link_saved.pdf")
        assert "Enlace Atualizado Ção" in txt_saved
        assert "Painel Lin" in txt_saved


def test_p1_p2_coverages_edit_atomic_cancel_combined_and_pdf_validation(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dem_cache"
    cache_dir.mkdir()
    _make_flat_dem_tile(cache_dir, -28, -49, elev_m=50.0)
    db_path = tmp_path / "test_cov.db"
    app = create_app(db_path=db_path, cache_dir=cache_dir)

    with TestClient(app) as client:
        s1 = client.post("/api/sites", json={"name": "Estação Norte", "lat": -27.55, "lon": -48.50}).json()
        s2 = client.post("/api/sites", json={"name": "Estação Sul", "lat": -27.60, "lon": -48.50}).json()

        # replace_coverage_id inexistente -> 404 antes de enfileirar
        r404 = client.post("/api/coverages/jobs", json={
            "name": "Inexistente",
            "site_id": s1["id"],
            "freq_mhz": 915.0,
            "max_range_km": 3.0,
            "resolution": "rapida",
            "replace_coverage_id": 99999,
        })
        assert r404.status_code == 404

        # Calcular cobertura 1 e cobertura 2
        j1 = client.post("/api/coverages/jobs", json={
            "name": "Cobertura Estação 1",
            "site_id": s1["id"],
            "freq_mhz": 915.0,
            "max_range_km": 3.0,
            "resolution": "rapida",
        }).json()
        st1 = _wait_job(client, j1["job_id"])
        assert st1["status"] == "completed"
        cov1_id = st1["coverage_id"]
        cov1_orig = client.get(f"/api/coverages/{cov1_id}").json()
        orig_overlay_bytes = client.get(f"/api/coverages/{cov1_id}/overlay.png").content
        orig_kmz_bytes = client.get(f"/api/coverages/{cov1_id}/export.kmz").content
        assert orig_overlay_bytes.startswith(b"\x89PNG")
        assert orig_kmz_bytes.startswith(b"PK")

        j2 = client.post("/api/coverages/jobs", json={
            "name": "Cobertura Estação 2",
            "site_id": s2["id"],
            "freq_mhz": 915.0,
            "max_range_km": 3.0,
            "resolution": "rapida",
        }).json()
        st2 = _wait_job(client, j2["job_id"])
        assert st2["status"] == "completed"
        cov2_id = st2["coverage_id"]

        # PATCH renomeia sem recalcular nem mudar overlay_relpath
        r_patch = client.patch(f"/api/coverages/{cov1_id}", json={"name": "Cobertura Renomeada Ção"})
        assert r_patch.status_code == 200
        assert r_patch.json()["name"] == "Cobertura Renomeada Ção"
        assert r_patch.json()["overlay_relpath"] == cov1_orig["overlay_relpath"]

        # Cancelamento de replace_coverage_id preserva registro e artefatos originais 100% intactos!
        j_cancel = client.post("/api/coverages/jobs", json={
            "name": "Nao Deve Sobrescrever",
            "site_id": s1["id"],
            "freq_mhz": 915.0,
            "max_range_km": 4.0,
            "resolution": "ultra",
            "replace_coverage_id": cov1_id,
        }).json()
        t_c0 = time.monotonic()
        client.post(f"/api/coverages/jobs/{j_cancel['job_id']}/cancel")
        st_cancel = _wait_job(client, j_cancel["job_id"], timeout_s=10.0)
        cancel_elapsed = time.monotonic() - t_c0
        assert st_cancel["status"] == "cancelled"
        assert cancel_elapsed < 3.0
        cov1_after_cancel = client.get(f"/api/coverages/{cov1_id}").json()
        assert cov1_after_cancel["name"] == "Cobertura Renomeada Ção"
        assert client.get(f"/api/coverages/{cov1_id}/overlay.png").content == orig_overlay_bytes
        assert client.get(f"/api/coverages/{cov1_id}/export.kmz").content == orig_kmz_bytes

        # Recalcular e atualizar in-place via replace_coverage_id
        old_folder = (tmp_path / "coverages") / Path(cov1_orig["overlay_relpath"]).parent
        j_rep = client.post("/api/coverages/jobs", json={
            "name": "Cobertura Atualizada In-Place",
            "site_id": s1["id"],
            "freq_mhz": 915.0,
            "max_range_km": 4.0,
            "resolution": "rapida",
            "replace_coverage_id": cov1_id,
        }).json()
        st_rep = _wait_job(client, j_rep["job_id"])
        assert st_rep["status"] == "completed"
        assert st_rep["coverage_id"] == cov1_id
        cov1_upd = client.get(f"/api/coverages/{cov1_id}").json()
        assert cov1_upd["id"] == cov1_id
        assert cov1_upd["created_at"] == cov1_orig["created_at"]
        assert cov1_upd["name"] == "Cobertura Atualizada In-Place"
        assert cov1_upd["max_range_km"] == 4.0
        assert cov1_upd["overlay_relpath"] != cov1_orig["overlay_relpath"]
        assert not old_folder.exists()  # pasta antiga removida pós-commit

        # PDF cobertura: GET fallback + POST com map_image_base64 válido + 422 inválido + 422 > 10 MB
        r_pdf_get = client.get(f"/api/coverages/{cov1_id}/export.pdf")
        assert r_pdf_get.status_code == 200
        txt_cov = _extract_pdf_text(r_pdf_get.content, tmp_path, "cov_get.pdf")
        assert "Cobertura Atualizada In-Place" in txt_cov
        assert "km²" in txt_cov
        assert "Frequência" in txt_cov

        r_pdf_post = client.post(
            f"/api/coverages/{cov1_id}/export.pdf",
            json={"map_image_base64": _make_sample_png_b64()},
        )
        assert r_pdf_post.status_code == 200
        assert r_pdf_post.content.startswith(b"%PDF-")

        r_bad = client.post(
            f"/api/coverages/{cov1_id}/export.pdf",
            json={"map_image_base64": "nao-e-base64-valido!!!"},
        )
        assert r_bad.status_code == 422

        big_b64 = base64.b64encode(b"\x00" * (10 * 1024 * 1024 + 64)).decode("ascii")
        r_big = client.post(
            f"/api/coverages/{cov1_id}/export.pdf",
            json={"map_image_base64": big_b64},
        )
        assert r_big.status_code == 422

        # Combinação: POST, PATCH, PUT in-place + PDF best_signal & overlap
        comb = client.post("/api/coverages/combine", json={
            "coverage_ids": [cov1_id, cov2_id],
            "name": "Rede Combinada Inicial",
            "mode": "best_signal",
        }).json()
        comb_id = comb["id"]
        old_comb_folder = (tmp_path / "combined") / Path(comb["grid_relpath"]).parent

        r_cpatch = client.patch(
            f"/api/coverages/combined/{comb_id}",
            json={"name": "Rede Renomeada", "mode": "overlap"},
        )
        assert r_cpatch.status_code == 200
        assert r_cpatch.json()["name"] == "Rede Renomeada"
        assert r_cpatch.json()["mode"] == "overlap"

        r_cput = client.put(f"/api/coverages/combined/{comb_id}", json={
            "coverage_ids": [cov1_id, cov2_id],
            "name": "Rede Atualizada Ção",
            "mode": "best_signal",
        })
        assert r_cput.status_code == 200
        comb_upd = r_cput.json()
        assert comb_upd["id"] == comb_id
        assert comb_upd["name"] == "Rede Atualizada Ção"
        assert comb_upd["grid_relpath"] != comb["grid_relpath"]
        assert not old_comb_folder.exists()

        for mode in ("best_signal", "overlap"):
            rp = client.post(
                f"/api/coverages/combined/{comb_id}/export.pdf?mode={mode}",
                json={"map_image_base64": _make_sample_png_b64()},
            )
            assert rp.status_code == 200
            txt = _extract_pdf_text(rp.content, tmp_path, f"comb_{mode}.pdf")
            assert "Rede Atualizada Ção" in txt
            assert "Sobreposição" in txt
            assert "km²" in txt


def test_p4_ultra_and_maxima_presets() -> None:
    assert RESOLUTION_PRESETS["ultra"] == (720, 240)
    assert RESOLUTION_PRESETS["maxima"] == (1080, 320)
    assert RESOLUTION_RASTER_SIZE["ultra"] == 1440
    assert RESOLUTION_RASTER_SIZE["maxima"] == 1920
