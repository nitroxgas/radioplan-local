"""Testes offline do Marco 5 (Antenas .ant Radio Mobile + Integração RF A1–A6)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile
from fastapi.testclient import TestClient

from radioplan import antennas as ANT
from radioplan import dem as D
from radioplan.api import create_app
from radioplan.db import Database
from radioplan.rf import CustomAntPattern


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


def _make_directional_360(fb_db: float = 20.0, side_null_db: float | None = None) -> list[float]:
    """Lóbulo suave: 0 dB em 0°, 3 dB em ±30° (HPBW = 60°), fb_db em 180°."""
    vals = []
    for az in range(360):
        d = min(az, 360 - az)
        if d <= 30:
            v = 3.0 * (d / 30.0)
        elif d <= 90:
            v = 3.0 + (12.0 - 3.0) * ((d - 30.0) / 60.0)
        else:
            v = 12.0 + (fb_db - 12.0) * ((d - 90.0) / 90.0)
        if side_null_db is not None and az == 90:
            v = side_null_db
        vals.append(round(v, 4))
    return vals


def test_a1_a2_parser_360_541_720_sinais_comentarios_e_rejeicoes() -> None:
    # 1) 360 valores positivos com comentários e vírgula decimal
    h360 = _make_directional_360(fb_db=20.0)
    txt_pos = "; comentario topo\n# outro comentario\n" + "\n".join(f"{v:.4f}".replace(".", ",") for v in h360)
    p1 = ANT.parse_ant_bytes(txt_pos.encode("utf-8"), "dir_360.ant")
    assert p1["source_format"] == "rm_360"
    assert p1["v_atten_db"] is None
    assert p1["hpbw_h_deg"] == pytest.approx(60.0, abs=0.2)
    assert p1["front_to_back_db"] == pytest.approx(20.0, abs=1e-3)
    assert p1["warnings"] == []

    # 2) 360 valores negativos (ganho relativo) -> converte e emite aviso
    txt_neg = "\n".join(f"{-v:.4f}" for v in h360)
    p_neg = ANT.parse_ant_bytes(txt_neg.encode("utf-8"), "neg.ant")
    assert p_neg["source_format"] == "rm_360"
    assert p_neg["front_to_back_db"] == pytest.approx(20.0, abs=1e-3)
    assert len(p_neg["warnings"]) >= 1

    # 3) 541 valores (360 H + 181 V)
    v181 = [round(abs(elev) * 0.3, 4) for elev in range(-90, 91)]  # 3 dB em ±10° -> HPBW V = 20°
    txt_541 = "\n".join(f"{v:.4f}" for v in (h360 + v181))
    p541 = ANT.parse_ant_bytes(txt_541.encode("utf-8"), "dir_541.ant")
    assert p541["source_format"] == "rm_541"
    assert p541["v_atten_db"] is not None and len(p541["v_atten_db"]) == 181
    assert p541["hpbw_v_deg"] == pytest.approx(20.0, abs=0.2)

    # 4) 720 valores (360 H + 360 V): provar mapeamento v_181[elev+90] = v_360[elev % 360]
    v360 = [10.0] * 360
    v360[0] = 0.0        # horizonte (elev=0 -> idx 90)
    v360[350] = 4.5      # elev=-10° (350 = -10 % 360 -> idx 80)
    v360[15] = 7.25      # elev=+15° (15 % 360 -> idx 105)
    txt_720 = "\n".join(f"{v:.4f}" for v in (h360 + v360))
    p720 = ANT.parse_ant_bytes(txt_720.encode("utf-8"), "dir_720.ant")
    assert p720["source_format"] == "rm_720"
    assert p720["v_atten_db"][90] == pytest.approx(0.0)
    assert p720["v_atten_db"][80] == pytest.approx(4.5)
    assert p720["v_atten_db"][105] == pytest.approx(7.25)

    # 5) Omni HPBW: 360° (H) e 180° (V)
    omni_541 = "\n".join(["0.0"] * 541)
    p_omni = ANT.parse_ant_bytes(omni_541.encode("utf-8"), "omni.ant")
    assert p_omni["hpbw_h_deg"] == 360.0
    assert p_omni["hpbw_v_deg"] == 180.0

    # 6) Rejeições obrigatórias (A1, A2, A3)
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(b"", "vazio.ant")
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(b"0\x00\x01\x02", "bin.ant")
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(("\n".join(["0.0"] * 451)).encode("utf-8"), "bad451.ant")  # 451 rejeitado!
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(("\n".join(["1.0"] * 359 + ["-1.0"])).encode("utf-8"), "misto.ant")
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(("\n".join(["0.0"] * 359 + ["NaN"])).encode("utf-8"), "nan.ant")
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(("\n".join(["0.0"] * 359 + ["1500.0"])).encode("utf-8"), "huge.ant")
    with pytest.raises(ValueError):
        ANT.parse_ant_bytes(b"0\n" * (ANT.MAX_ANT_BYTES // 2 + 10), "big.ant")


def test_a4_custom_ant_pattern_sem_clamp_por_fb() -> None:
    # F/B = 15 dB, mas nulo lateral em 90° = 35 dB DEVE ser preservado sem clamp por -15 dB!
    h = _make_directional_360(fb_db=15.0, side_null_db=35.0)
    pat = CustomAntPattern(azimuth_deg=0.0, tilt_deg=0.0, h_atten_db=tuple(h), v_atten_db=None, front_to_back_db=15.0)
    assert pat.relative_gain_db(0.0, 0.0) == pytest.approx(0.0)
    assert pat.relative_gain_db(180.0, 0.0) == pytest.approx(-15.0)
    assert pat.relative_gain_db(90.0, 0.0) == pytest.approx(-35.0)


def test_a3_a5_a6_crud_antennas_roundtrip_migracao_legado_e_delete_resiliente(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    # Simular banco legado (sem colunas antenna_id/tilt_deg em coverages e tx_antenna_id/rx_antenna_id em links)
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE coverages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            site_id INTEGER, site_name TEXT NOT NULL DEFAULT '',
            lat REAL NOT NULL, lon REAL NOT NULL,
            antenna_height_m REAL NOT NULL DEFAULT 12.0, mobile_height_m REAL NOT NULL DEFAULT 3.0,
            freq_mhz REAL NOT NULL, resolution TEXT NOT NULL, max_range_km REAL NOT NULL,
            weak_threshold_dbm REAL NOT NULL, strong_threshold_dbm REAL NOT NULL,
            params_json TEXT NOT NULL, north REAL NOT NULL, south REAL NOT NULL, east REAL NOT NULL, west REAL NOT NULL,
            weak_area_km2 REAL NOT NULL, strong_area_km2 REAL NOT NULL, total_area_km2 REAL NOT NULL,
            overlay_relpath TEXT NOT NULL, grid_relpath TEXT NOT NULL, kmz_relpath TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            tx_site_id INTEGER, rx_site_id INTEGER, tx_name TEXT NOT NULL DEFAULT '',
            tx_lat REAL NOT NULL, tx_lon REAL NOT NULL, tx_antenna_height_m REAL NOT NULL DEFAULT 9.0,
            rx_name TEXT NOT NULL DEFAULT '', rx_lat REAL NOT NULL, rx_lon REAL NOT NULL,
            rx_antenna_height_m REAL NOT NULL DEFAULT 9.0, freq_mhz REAL NOT NULL,
            params_json TEXT NOT NULL, result_json TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()

    # init_db() duas vezes (migração idempotente!)
    db = Database(db_path=db_path, coverages_dir=tmp_path / "coverages")
    db.init_db()
    db.init_db()

    app = create_app(db_path=db_path, cache_dir=tmp_path / "dem_cache", coverages_dir=tmp_path / "coverages", offline=True)
    with TestClient(app) as client:
        # Builtins (sem colisão com /{antenna_id:int})
        rb = client.get("/api/antennas/builtins")
        assert rb.status_code == 200
        assert len(rb.json()) == 4
        assert len(rb.json()[0]["h_atten_db"]) == 360
        assert len(rb.json()[0]["v_atten_db"]) == 181

        # Upload válido 541
        h360 = _make_directional_360(fb_db=22.0)
        v181 = [round(abs(elev) * 0.2, 4) for elev in range(-90, 91)]
        raw_541 = ("\n".join(f"{v:.4f}" for v in (h360 + v181))).encode("utf-8")
        ru = client.post(
            "/api/antennas/upload",
            files={"file": ("../dir/yagi_test.ant", raw_541, "text/plain")},
            data={"name": "Yagi 14 dBi", "description": "Teste", "nominal_gain_dbi": "14.5"},
        )
        assert ru.status_code == 201, ru.text
        ant = ru.json()
        aid = ant["id"]
        assert ant["original_filename"] == "yagi_test.ant"  # path traversal sanitizado!
        assert ant["front_to_back_db"] == pytest.approx(22.0, abs=1e-3)

        # Upload inválido (451) -> 422
        rbad = client.post(
            "/api/antennas/upload",
            files={"file": ("bad.ant", ("\n".join(["0.0"] * 451)).encode("utf-8"), "text/plain")},
        )
        assert rbad.status_code == 422

        # GET / PATCH / download.ant round-trip
        assert client.get(f"/api/antennas/{aid}").status_code == 200
        rp = client.patch(f"/api/antennas/{aid}", json={"name": "Yagi Editada", "nominal_gain_dbi": 15.0})
        assert rp.status_code == 200
        assert rp.json()["name"] == "Yagi Editada"
        assert rp.json()["nominal_gain_dbi"] == 15.0

        rdl = client.get(f"/api/antennas/{aid}/download.ant")
        assert rdl.status_code == 200
        rt = ANT.parse_ant_bytes(rdl.content, "roundtrip.ant")
        assert rt["source_format"] == "rm_541"
        assert rt["front_to_back_db"] == pytest.approx(22.0, abs=1e-3)

        # 404 para antenna_id inexistente em cobertura e enlace
        assert client.post("/api/coverages/jobs", json={"name": "C", "lat": -27.6, "lon": -48.5, "antenna_id": 99999}).status_code == 404
        assert client.post("/api/links/calculate", json={"tx_lat": -27.62, "tx_lon": -48.51, "rx_lat": -27.59, "rx_lon": -48.46, "tx_antenna_id": 99999}).status_code == 404

        # Delete resiliente
        assert client.delete(f"/api/antennas/{aid}").status_code == 200
        assert client.get(f"/api/antennas/{aid}").status_code == 404


def test_a4_a5_integracao_rf_cobertura_spawn_safe_e_enlace_desalinhamento_downtilt(tmp_path: Path) -> None:
    cache_dir = tmp_path / "dem_cache"
    cache_dir.mkdir(parents=True)
    name = D.tile_name(-28, -49)
    # Terreno plano 20 m para medição limpa de ganho direcional
    _write_tif(cache_dir / f"{name}.tif", np.full((16, 16), 20.0, dtype=np.float32), -49.0, -27.0)

    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=cache_dir,
        coverages_dir=tmp_path / "coverages",
        offline=True,
        max_workers=2,
    )
    with TestClient(app) as client:
        # Antena direcional: 0 dB em 0° (frente), 12 dB em 90° (lado), 24 dB em 180° (costas)
        # Plano vertical: 0 dB em 0° e 1.0 dB/grau fora de 0°
        h360 = _make_directional_360(fb_db=24.0)
        v181 = [round(abs(elev) * 1.0, 4) for elev in range(-90, 91)]
        raw = ("\n".join(f"{v:.4f}" for v in (h360 + v181))).encode("utf-8")
        aid = client.post("/api/antennas/upload", files={"file": ("dir.ant", raw, "text/plain")}, data={"name": "Dir24"}).json()["id"]

        # 1) Enlace: auto_align=True -> 0 dB; girar 90° -> -12 dB; girar 180° -> -24 dB
        base_req = {
            "tx_lat": -27.62, "tx_lon": -48.50, "tx_antenna_height_m": 20.0,
            "rx_lat": -27.58, "rx_lon": -48.50, "rx_antenna_height_m": 20.0,  # Norte exato (azimute 0°)
            "freq_mhz": 915.0, "step_m": 100.0,
            "tx_antenna_id": aid,
        }
        r_auto = client.post("/api/links/calculate", json={**base_req, "tx_auto_align": True}).json()["result"]
        r_manual_0 = client.post("/api/links/calculate", json={**base_req, "tx_auto_align": False, "tx_antenna_azimuth_deg": 0.0}).json()["result"]
        # NB4 (Marco 6): auto_align alinha azimute horizontal mas mantém avaliação vertical (curvatura k=4/3 -> ~0.015°)
        assert abs(r_auto["tx_antenna_atten_db"] - r_manual_0["tx_antenna_atten_db"]) < 1e-6
        assert r_auto["tx_antenna_atten_db"] == pytest.approx(0.015, abs=0.05)

        r_90 = client.post("/api/links/calculate", json={**base_req, "tx_auto_align": False, "tx_antenna_azimuth_deg": 90.0}).json()["result"]
        assert r_90["tx_antenna_atten_db"] == pytest.approx(12.0, abs=0.2)
        assert (r_auto["received_dbm"] - r_90["received_dbm"]) == pytest.approx(12.0, abs=0.2)

        r_180 = client.post("/api/links/calculate", json={**base_req, "tx_auto_align": False, "tx_antenna_azimuth_deg": 180.0}).json()["result"]
        assert r_180["tx_antenna_atten_db"] == pytest.approx(24.0, abs=0.2)
        assert (r_auto["received_dbm"] - r_180["received_dbm"]) == pytest.approx(24.0, abs=0.2)

        # 2) Downtilt (tilt_deg < 0) com TX muito mais alto que RX -> alvo abaixo (tilt_tx < 0)
        # Aplicar tilt_deg = tilt_tx (negativo) deve melhorar o sinal comparado a tilt_deg = 0°
        high_req = {
            **base_req,
            "tx_antenna_height_m": 300.0, "rx_antenna_height_m": 5.0,
            "tx_auto_align": False, "tx_antenna_azimuth_deg": 0.0,
        }
        r_t0 = client.post("/api/links/calculate", json={**high_req, "tx_tilt_deg": 0.0}).json()["result"]
        assert r_t0["tilt_tx_deg"] < -2.0  # alvo está abaixo!
        r_tdown = client.post("/api/links/calculate", json={**high_req, "tx_tilt_deg": r_t0["tilt_tx_deg"]}).json()["result"]
        assert r_tdown["received_dbm"] > r_t0["received_dbm"] + 2.0
        assert r_tdown["tx_antenna_atten_db"] == pytest.approx(0.0, abs=0.1)

        # 3) Cobertura spawn-safe com .ant direcional apontada para Norte (0°):
        # ponto 2 km ao Norte deve ter sinal ~24 dB mais forte que 2 km ao Sul!
        jr = client.post("/api/coverages/jobs", json={
            "name": "Cov Dir", "lat": -27.58, "lon": -48.50,
            "max_range_km": 4.0, "resolution": "rapida", "profile_step_m": 200.0,
            "antenna_id": aid, "antenna_azimuth_deg": 0.0, "tilt_deg": 0.0,
        })
        assert jr.status_code == 202
        jid = jr.json()["job_id"]
        deadline = time.time() + 30.0
        st = {}
        while time.time() < deadline:
            st = client.get(f"/api/coverages/jobs/{jid}").json()
            if st["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.05)
        assert st["status"] == "completed", st
        cov_id = st["coverage_id"]

        s_north = client.get(f"/api/coverages/{cov_id}/sample", params={"lat": -27.562, "lon": -48.50}).json()
        s_south = client.get(f"/api/coverages/{cov_id}/sample", params={"lat": -27.598, "lon": -48.50}).json()
        assert not s_north["out_of_bounds"] and not s_south["out_of_bounds"]
        diff_db = s_north["received_dbm"] - s_south["received_dbm"]
        assert diff_db == pytest.approx(24.0, abs=1.5)

        # 4) Deletar a antena depois da cobertura salva: cobertura segue acessível (200) com antenna_id = None
        assert client.delete(f"/api/antennas/{aid}").status_code == 200
        cov_after = client.get(f"/api/coverages/{cov_id}")
        assert cov_after.status_code == 200
        assert cov_after.json()["antenna_id"] is None
