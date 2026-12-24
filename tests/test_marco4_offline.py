"""Testes offline do Marco 4 (Combinação de Coberturas C1–C5 + Polimentos NB5)."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from radioplan import coords as C
from radioplan.api import create_app
from radioplan.db import Database


def _seed_synthetic_coverage(
    db: Database,
    name: str,
    site_name: str,
    lat0: float,
    lon0: float,
    freq_mhz: float,
    north: float,
    south: float,
    east: float,
    west: float,
    rx_grid: np.ndarray,
    weak_thr: float = -110.0,
    strong_thr: float = -90.0,
) -> dict:
    """Cria uma cobertura individual sintética completa em SQLite + disco (grid.npz + overlay.png)."""
    folder = f"syn_{name.lower().replace(' ', '_')}_{abs(hash((name, lat0, lon0))) % 100000}"
    out_dir = db.coverages_dir / folder
    out_dir.mkdir(parents=True, exist_ok=True)

    np.savez_compressed(
        str(out_dir / "grid.npz"),
        rx_dbm=rx_grid.astype(np.float32),
        e_dbuvm=np.zeros_like(rx_grid, dtype=np.float32),
        north=np.float64(north),
        south=np.float64(south),
        east=np.float64(east),
        west=np.float64(west),
        lat0=np.float64(lat0),
        lon0=np.float64(lon0),
        max_range_m=np.float64(5000.0),
        weak_threshold_dbm=np.float64(weak_thr),
        strong_threshold_dbm=np.float64(strong_thr),
        freq_mhz=np.float64(freq_mhz),
    )
    Image.new("RGBA", (8, 8), (0, 255, 0, 128)).save(out_dir / "overlay.png", format="PNG")
    (out_dir / "export.kmz").write_bytes(b"PK")

    return db.create_coverage({
        "name": name,
        "description": "",
        "site_id": None,
        "site_name": site_name,
        "lat": lat0,
        "lon": lon0,
        "antenna_height_m": 15.0,
        "mobile_height_m": 2.0,
        "freq_mhz": freq_mhz,
        "resolution": "rapida",
        "max_range_km": 5.0,
        "weak_threshold_dbm": weak_thr,
        "strong_threshold_dbm": strong_thr,
        "params": {"weak_color": "#ffff00", "strong_color": "#00ff00", "opacity": 0.55},
        "north": north,
        "south": south,
        "east": east,
        "west": west,
        "weak_area_km2": 10.0,
        "strong_area_km2": 5.0,
        "total_area_km2": 15.0,
        "overlay_relpath": f"{folder}/overlay.png",
        "grid_relpath": f"{folder}/grid.npz",
        "kmz_relpath": f"{folder}/export.kmz",
    })


def test_nb5_coords_hemisferio_prefixado_e_dms_sem_simbolos() -> None:
    # Hemisfério antes do grau (com símbolos)
    p1 = C.parse_coordinate("""S 27°35'51.2" W 48°27'49.0" """)
    assert p1["input_format"] == "dms"
    assert p1["lat"] == pytest.approx(-27.597556, abs=1e-4)
    assert p1["lon"] == pytest.approx(-48.463611, abs=1e-4)
    assert p1["qra"]["qra6"] == "GG52SJ"

    # DMS sem símbolos (hemisfério depois)
    p2 = C.parse_coordinate("27 35 51.2 S 48 27 49.0 W")
    assert p2["input_format"] == "dms"
    assert p2["lat"] == pytest.approx(-27.597556, abs=1e-4)
    assert p2["lon"] == pytest.approx(-48.463611, abs=1e-4)

    # DMS sem símbolos (hemisfério antes)
    p3 = C.parse_coordinate("S 27 35 51.2 W 48 27 49.0")
    assert p3["input_format"] == "dms"
    assert p3["lat"] == pytest.approx(-27.597556, abs=1e-4)
    assert p3["lon"] == pytest.approx(-48.463611, abs=1e-4)

    # Valores inválidos rejeitados
    with pytest.raises(ValueError):
        C.parse_coordinate("27 65 10.0 S 48 27 49.0 W")
    with pytest.raises(ValueError):
        C.parse_coordinate("95 00 00.0 S 48 27 49.0 W")

    # Regressão dos 4 formatos
    assert C.parse_coordinate("-27.597565, -48.463609")["input_format"] == "decimal"
    assert C.parse_coordinate("""27°35'51.2" S 48°27'49.0" W""")["input_format"] == "dms"
    assert C.parse_coordinate("GG52SJ")["input_format"] == "qra"
    assert C.parse_coordinate("22J E750352 S6944808")["input_format"] == "utm"
    assert C.parse_coordinate("22S 750352 6944808")["input_format"] == "utm"


def test_c2_filtros_coverages_e_rotas_combined_sem_colisao(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=tmp_path / "dem_cache",
        coverages_dir=tmp_path / "coverages",
        offline=True,
    )
    db = Database(db_path=tmp_path / "radioplan.db", coverages_dir=tmp_path / "coverages")
    db.init_db()
    g = np.full((32, 32), -95.0, dtype=np.float32)
    _seed_synthetic_coverage(db, "VHF Morro", "Morro da Cruz", -27.59, -48.54, 145.5, -27.55, -27.63, -48.50, -48.58, g)
    _seed_synthetic_coverage(db, "LoRa Lagoa", "Lagoa da Conceição", -27.60, -48.46, 919.875, -27.56, -27.64, -48.42, -48.50, g)

    with TestClient(app) as client:
        # Rota /api/coverages/combined NÃO colide com /{coverage_id}
        r_comb_list = client.get("/api/coverages/combined")
        assert r_comb_list.status_code == 200
        assert r_comb_list.json() == []

        # Filtros GET /api/coverages
        assert len(client.get("/api/coverages").json()) == 2
        assert len(client.get("/api/coverages", params={"q": "lagoa"}).json()) == 1
        assert len(client.get("/api/coverages", params={"min_freq_mhz": 900, "max_freq_mhz": 930}).json()) == 1
        assert len(client.get("/api/coverages", params={"min_freq_mhz": 100, "max_freq_mhz": 200}).json()) == 1

        # min > max -> 422
        r_bad = client.get("/api/coverages", params={"min_freq_mhz": 900, "max_freq_mhz": 400})
        assert r_bad.status_code == 422


def test_c1_c3_c4_c5_combinacao_completa_pixels_kmz_e_resiliencia(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=tmp_path / "dem_cache",
        coverages_dir=tmp_path / "coverages",
        offline=True,
    )
    db = Database(db_path=tmp_path / "radioplan.db", coverages_dir=tmp_path / "coverages")
    db.init_db()

    # 3 coberturas com sobreposição parcial e limiares heterogêneos
    # Cov A: metade esquerda forte (-80), metade direita fraca (-100) [weak=-110, strong=-90]
    g_a = np.full((40, 40), -100.0, dtype=np.float32)
    g_a[:, :20] = -80.0
    c1 = _seed_synthetic_coverage(db, "Estacao A", "Torre A", -27.58, -48.54, 919.875, -27.54, -27.62, -48.50, -48.58, g_a, -110.0, -90.0)

    # Cov B: deslocada a leste, limiar diferente [weak=-120, strong=-100] -> toda forte (-95)
    g_b = np.full((40, 40), -95.0, dtype=np.float32)
    c2 = _seed_synthetic_coverage(db, "Estacao B", "Torre B", -27.58, -48.51, 915.0, -27.54, -27.62, -48.47, -48.55, g_b, -120.0, -100.0)

    # Cov C: centro sobreposto às duas (gera região 3+ estações no modo overlap)
    g_c = np.full((40, 40), -105.0, dtype=np.float32)
    c3 = _seed_synthetic_coverage(db, "Estacao C", "Torre C", -27.58, -48.525, 433.92, -27.55, -27.61, -48.50, -48.55, g_c, -110.0, -90.0)

    with TestClient(app) as client:
        # Validações de entrada (422 / 404)
        assert client.post("/api/coverages/combine", json={"coverage_ids": [c1["id"]]}).status_code == 422
        assert client.post("/api/coverages/combine", json={"coverage_ids": [c1["id"], c1["id"]]}).status_code == 422
        assert client.post("/api/coverages/combine", json={"coverage_ids": list(range(1, 23))}).status_code == 422
        assert client.post("/api/coverages/combine", json={"coverage_ids": [c1["id"], 99999]}).status_code == 404

        # Combinação válida de 3 coberturas
        r = client.post(
            "/api/coverages/combine",
            json={"coverage_ids": [c1["id"], c2["id"], c3["id"]], "name": "Rede Ilha & Continente", "mode": "best_signal"},
        )
        assert r.status_code == 201, r.text
        comb = r.json()
        cid = comb["id"]

        # Invariantes de área (C3)
        assert comb["area_total_km2"] == pytest.approx(comb["area_weak_km2"] + comb["area_strong_km2"], abs=1e-3)
        assert 0.0 < comb["area_overlap_2plus_km2"] <= comb["area_total_km2"]
        assert comb["gain_km2"] > 0.0
        assert len(comb["sources"]) == 3

        # Contagem real de pixels em overlay.png — modo best_signal
        def _count_opaque(params: dict) -> tuple[int, np.ndarray]:
            resp = client.get(f"/api/coverages/combined/{cid}/overlay.png", params=params)
            assert resp.status_code == 200
            assert resp.headers["content-type"] == "image/png"
            with Image.open(io.BytesIO(resp.content)) as im:
                arr = np.asarray(im)
                assert im.mode == "RGBA"
                return int(np.sum(arr[:, :, 3] > 0)), arr

        n_both, _ = _count_opaque({"mode": "best_signal", "show_weak": "true", "show_strong": "true"})
        n_strong, _ = _count_opaque({"mode": "best_signal", "show_weak": "false", "show_strong": "true"})
        n_weak, _ = _count_opaque({"mode": "best_signal", "show_weak": "true", "show_strong": "false"})
        n_none, _ = _count_opaque({"mode": "best_signal", "show_weak": "false", "show_strong": "false"})
        assert n_both > 0
        assert n_strong > 0
        assert n_none == 0
        assert n_both == n_strong + n_weak

        # Modo overlap: conferir presença das 3 classes (1=#38bdf8, 2=#a855f7, 3+=#f97316)
        n_ov, arr_ov = _count_opaque({"mode": "overlap"})
        assert n_ov == n_both
        rgb = arr_ov[:, :, :3]
        c1_px = int(np.sum(np.all(rgb == (56, 189, 248), axis=-1) & (arr_ov[:, :, 3] > 0)))
        c2_px = int(np.sum(np.all(rgb == (168, 85, 247), axis=-1) & (arr_ov[:, :, 3] > 0)))
        c3_px = int(np.sum(np.all(rgb == (249, 115, 22), axis=-1) & (arr_ov[:, :, 3] > 0)))
        assert c1_px > 0 and c2_px > 0 and c3_px > 0

        # Export KMZ em ambos os modos (ZIP + XML válido + LatLonBox + 3 Placemarks + overlay.png)
        for mode in ("best_signal", "overlap"):
            kmz_r = client.get(f"/api/coverages/combined/{cid}/export.kmz", params={"mode": mode})
            assert kmz_r.status_code == 200
            with zipfile.ZipFile(io.BytesIO(kmz_r.content), "r") as zf:
                names = set(zf.namelist())
                assert {"doc.kml", "overlay.png"}.issubset(names)
                root = ET.fromstring(zf.read("doc.kml"))
                ns = {"k": "http://www.opengis.net/kml/2.2"}
                assert root.find(".//k:LatLonBox/k:north", ns) is not None
                placemarks = root.findall(".//k:Placemark", ns)
                assert len(placemarks) == 3
                with Image.open(io.BytesIO(zf.read("overlay.png"))) as im:
                    assert im.mode == "RGBA"

        # Resiliência pós-DELETE de cobertura individual (C5): zero 500!
        assert client.delete(f"/api/coverages/{c1['id']}").status_code == 200
        assert client.get(f"/api/coverages/combined/{cid}").status_code == 200
        assert client.get(f"/api/coverages/combined/{cid}/overlay.png", params={"mode": "overlap"}).status_code == 200
        assert client.get(f"/api/coverages/combined/{cid}/export.kmz", params={"mode": "overlap"}).status_code == 200

        # DELETE da combinação limpa banco e disco
        grid_file = db.resolve_combined_file(comb["grid_relpath"])
        assert grid_file.is_file()
        assert client.delete(f"/api/coverages/combined/{cid}").status_code == 200
        assert not grid_file.exists()
        assert client.get(f"/api/coverages/combined/{cid}").status_code == 404


def test_c4_span_antimeridiano_422_e_warning_maior_100km(tmp_path: Path) -> None:
    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=tmp_path / "dem_cache",
        coverages_dir=tmp_path / "coverages",
        offline=True,
    )
    db = Database(db_path=tmp_path / "radioplan.db", coverages_dir=tmp_path / "coverages")
    db.init_db()
    g = np.full((16, 16), -95.0, dtype=np.float32)

    # 1) Span > 100 km (~160 km) -> sucesso com warning PT-BR
    c_w1 = _seed_synthetic_coverage(db, "Floripa", "S1", -27.6, -48.5, 145.5, -27.5, -27.7, -48.4, -48.6, g)
    c_w2 = _seed_synthetic_coverage(db, "Joinville", "S2", -26.3, -48.8, 145.5, -26.2, -26.4, -48.7, -48.9, g)

    # 2) Span longitudinal > 180° -> 422
    c_far_w = _seed_synthetic_coverage(db, "Oeste", "W", 0.0, -100.0, 145.5, 0.1, -0.1, -99.9, -100.1, g)
    c_far_e = _seed_synthetic_coverage(db, "Leste", "E", 0.0, 100.0, 145.5, 0.1, -0.1, 100.1, 99.9, g)

    with TestClient(app) as client:
        r_warn = client.post("/api/coverages/combine", json={"coverage_ids": [c_w1["id"], c_w2["id"]]})
        assert r_warn.status_code == 201
        assert len(r_warn.json()["warnings"]) >= 1
        assert "100 km" in r_warn.json()["warnings"][0]

        r_anti = client.post("/api/coverages/combine", json={"coverage_ids": [c_far_w["id"], c_far_e["id"]]})
        assert r_anti.status_code == 422
