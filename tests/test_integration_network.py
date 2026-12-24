"""Integração real COP-DEM GLO-30 + calibração contra Radio link FMDA FLGW *."""
import re
import shutil
from pathlib import Path

import pytest

from radioplan.dem import DEFAULT_CACHE_DIR, DemClient, tile_name
from radioplan.rf import ItmPropagationEngine, LinkParams, Site

pytestmark = pytest.mark.network

REF_FILE = Path(__file__).resolve().parents[2] / "dados-referencia" / "enlace-calibracao.md"
FLORIPA = tile_name(-28, -49)
OCEAN = tile_name(-28, -30)  # Atlântico Sul, sem dado terrestre -> HTTP 404

TX = Site(-27.627050, -48.512870, 9.0, name="Morro das Almas")
RX = Site(-27.597565, -48.463609, 9.0, name="BitDevsBase")


def _ref() -> dict[str, float]:
    txt = REF_FILE.read_text(encoding="utf-8")
    def g(label):
        m = re.search(re.escape(label) + r"[^\n]*?(-?\d+\.\d+)", txt)
        return float(m.group(1))
    return {
        "Free space loss": g("Free space loss"),
        "Obstruction loss": g("Obstruction loss"),
        "Statistical loss": g("Statistical loss"),
        "Total path loss": g("Total path loss"),
        "Received Signal dBm": g("Received Signal"),
        "Fade Margin": g("Fade Margin"),
        "EIRP W": g("EIRP"),
        "System gain": g("System gain"),
        "Distance km": g("Distance"),
    }


def _seed(cache: Path) -> None:
    """Copia tiles já baixados para o cache do teste não depender de rede na 1ª corrida se existirem."""
    cache.mkdir(parents=True, exist_ok=True)
    for suffix in (".tif", ".ocean"):
        src = DEFAULT_CACHE_DIR / f"{FLORIPA}{suffix}"
        if src.exists() and not (cache / src.name).exists():
            shutil.copy2(src, cache / src.name)


def test_integracao_copdem_cache_oceano_e_calibracao(tmp_path, capsys):
    cache = tmp_path / "dem_cache"
    cache.mkdir()
    # começa sem o tile de Floripa para provar o download real
    c1 = DemClient(cache)
    h_sea = c1.elevation(-27.45, -48.40)  # região de mar/lagoa dentro do tile? apenas força carga
    h_mal = c1.elevation(TX.lat, TX.lon)
    h_bit = c1.elevation(RX.lat, RX.lon)
    first_requests = c1.http_requests
    assert (cache / f"{FLORIPA}.tif").exists()
    print(f"\n1ª corrida: HTTP={first_requests}; Morro das Almas={h_mal:.1f} m (ref 435.1); "
          f"BitDevsBase={h_bit:.1f} m (ref 10.0); ponto {-27.45},{-48.40}={h_sea:.1f} m")
    assert 350.0 < h_mal < 500.0
    assert -5.0 < h_bit < 40.0

    # tile oceânico -> 404 -> .ocean
    before = c1.http_requests
    assert c1.elevation(-27.5, -29.5) == 0.0
    assert (cache / f"{OCEAN}.ocean").exists()
    assert c1.http_requests == before + 1
    print(f"tile oceânico {OCEAN}: 404 -> .ocean gravado, elevação 0.0 m")

    # 2ª corrida: nova instância, mesmo cache, 0 HTTP
    c2 = DemClient(cache)
    eng = ItmPropagationEngine(c2)
    params = LinkParams(freq_mhz=919.875, tx_power_w=0.6, tx_line_loss_db=0.5, tx_antenna_gain_dbi=10.0,
                        rx_antenna_gain_dbi=6.0, rx_line_loss_db=0.5, rx_sensitivity_uv=0.30,
                        reliability_pct=70.0, use_two_rays=True, step_m=10.0)
    res = eng.compute_link(TX, RX, params)
    c2.elevation(-27.5, -29.5)
    print(f"2ª corrida: HTTP={c2.http_requests}")
    assert c2.http_requests == 0

    # offline também
    c3 = DemClient(cache, offline=True)
    assert c3.elevation(TX.lat, TX.lon) == pytest.approx(h_mal)
    assert c3.http_requests == 0

    assert res.total_path_loss_db == pytest.approx(
        res.fspl_db + res.terrain_loss_db + res.statistical_loss_db, abs=1e-9)

    if REF_FILE.exists():
        ref = _ref()
        ours = {
            "Free space loss": res.fspl_db,
            "Obstruction loss": res.terrain_loss_db,
            "Statistical loss": res.statistical_loss_db,
            "Total path loss": res.total_path_loss_db,
            "Received Signal dBm": res.received_dbm,
            "Fade Margin": res.fade_margin_db,
            "EIRP W": res.eirp_w,
            "System gain": res.system_gain_db,
            "Distance km": res.distance_km,
        }
        print("\nCalibração — Radio link FMDA FLGW * (Morro das Almas -> BitDevsBase), two rays =",
              res.use_two_rays, "aplicado =", res.two_ray_applied)
        print(f"{'Métrica':<22}{'Radio Mobile':>14}{'RadioPlan':>12}{'Desvio':>10}")
        for k in ref:
            print(f"{k:<22}{ref[k]:>14.2f}{ours[k]:>12.2f}{ours[k]-ref[k]:>+10.2f}")
        print(f"{'Received Signal uV':<22}{'1.02':>14}{res.received_uv:>12.2f}")
        print(f"{'Ground TX m':<22}{'435.1':>14}{res.ground_tx_m:>12.1f}")
        print(f"{'Ground RX m':<22}{'10.0':>14}{res.ground_rx_m:>12.1f}")
        print(f"azimutes TN: TX {res.azimuth_tx_tn:.2f} (ref 55.97) RX {res.azimuth_rx_tn:.2f} (ref 235.95); "
              f"tilt TX {res.tilt_tx_deg:.2f} RX {res.tilt_rx_deg:.2f}; kwx={res.kwx}; avisos={res.warnings}")
        print(f"LoS livre={res.los_clear}, Fresnel 60% livre={res.fresnel60_clear}, "
              f"pior clearance={res.min_clearance_pct:.1f}% a {res.worst_obstruction_distance_m:.0f} m")
        print("Nota: COP-DEM GLO-30 é DSM (inclui superfície/vegetação); Radio Mobile usa SRTM. "
              "Desvios de obstrução são esperados e documentados, não ajustados.")

        assert res.distance_km == pytest.approx(ref["Distance km"], abs=0.005)
        assert res.fspl_db == pytest.approx(ref["Free space loss"], abs=0.1)
        assert res.eirp_w == pytest.approx(ref["EIRP W"], abs=0.01)
        assert res.system_gain_db == pytest.approx(ref["System gain"], abs=0.02)
    else:
        print("\nNota: arquivo opcional de calibração ausente; verificação de referência ignorada.")


SITES_CSV_REF = Path(__file__).resolve().parents[2] / "dados-referencia" / "sites.csv"


def test_cobertura_rapida_florianopolis(tmp_path):
    import io
    import time
    import xml.etree.ElementTree as ET
    import zipfile
    from fastapi.testclient import TestClient
    from PIL import Image
    from radioplan.api import create_app

    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=DEFAULT_CACHE_DIR,
        coverages_dir=tmp_path / "coverages",
        offline=False,
    )
    t0 = time.perf_counter()
    with TestClient(app) as client:
        r = client.post("/api/coverages/jobs", json={
            "name": "Morro das Almas — 919,875 MHz",
            "site_name": "Morro das Almas",
            "lat": TX.lat,
            "lon": TX.lon,
            "antenna_height_m": 12.0,
            "mobile_height_m": 3.0,
            "freq_mhz": 919.875,
            "tx_power_w": 0.6,
            "tx_line_loss_db": 0.5,
            "tx_antenna_gain_dbi": 10.0,
            "rx_antenna_gain_dbi": 6.0,
            "rx_line_loss_db": 0.5,
            "weak_threshold_dbm": -117.46,
            "strong_threshold_dbm": -107.46,
            "max_range_km": 15.0,
            "resolution": "rapida",
            "profile_step_m": 60.0,
        })
        assert r.status_code == 202
        job_id = r.json()["job_id"]
        deadline = time.time() + 120.0
        st = {}
        while time.time() < deadline:
            st = client.get(f"/api/coverages/jobs/{job_id}").json()
            if st["status"] in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.1)
        elapsed = time.perf_counter() - t0
        assert st["status"] == "completed", st
        cov_id = st["coverage_id"]
        cov = client.get(f"/api/coverages/{cov_id}").json()
        assert cov["total_area_km2"] > 0
        assert cov["total_area_km2"] == pytest.approx(cov["weak_area_km2"] + cov["strong_area_km2"], abs=1e-3)

        png_r = client.get(f"/api/coverages/{cov_id}/overlay.png")
        assert png_r.status_code == 200
        with Image.open(io.BytesIO(png_r.content)) as im:
            assert im.mode == "RGBA"
            png_size = im.size

        kmz_r = client.get(f"/api/coverages/{cov_id}/export.kmz")
        assert kmz_r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(kmz_r.content), "r") as zf:
            assert {"doc.kml", "overlay.png"} <= set(zf.namelist())
            ET.fromstring(zf.read("doc.kml"))

        smp_rx = client.get(f"/api/coverages/{cov_id}/sample", params={"lat": RX.lat, "lon": RX.lon}).json()
        assert smp_rx["out_of_bounds"] is False and smp_rx["received_dbm"] is not None
        smp_out = client.get(f"/api/coverages/{cov_id}/sample", params={"lat": -20.0, "lon": -48.0}).json()
        assert smp_out["out_of_bounds"] is True and smp_out["received_dbm"] is None

        print(
            f"\nCobertura rápida Florianópolis (Morro das Almas, 15 km): {elapsed:.2f} s | "
            f"PNG {png_size[0]}x{png_size[1]} ({len(png_r.content)} B) | KMZ ({len(kmz_r.content)} B) | "
            f"áreas: fraco={cov['weak_area_km2']:.2f} km², forte={cov['strong_area_km2']:.2f} km², "
            f"total={cov['total_area_km2']:.2f} km²"
        )
        print(
            f"Sample BitDevsBase: {smp_rx['received_dbm']} dBm / {smp_rx['received_uv']} uV / "
            f"{smp_rx['field_strength_dbuvm']} dBuV/m (faixa={smp_rx['band']})"
        )


def test_importacao_opcional_sites_csv(tmp_path):
    from fastapi.testclient import TestClient
    from radioplan.api import create_app

    if not SITES_CSV_REF.exists():
        pytest.skip("dados-referencia/sites.csv ausente")

    raw = SITES_CSV_REF.read_bytes()
    app = create_app(
        db_path=tmp_path / "radioplan.db",
        cache_dir=DEFAULT_CACHE_DIR,
        coverages_dir=tmp_path / "coverages",
        offline=True,
    )
    with TestClient(app) as client:
        r1 = client.post(
            "/api/sites/import-csv?on_duplicate=skip",
            files={"file": ("sites.csv", raw, "text/csv")},
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["format"] == "rmo_semicolon"
        assert d1["errors"] == []
        assert d1["imported"] >= 20
        r2 = client.post(
            "/api/sites/import-csv?on_duplicate=skip",
            files={"file": ("sites.csv", raw, "text/csv")},
        )
        d2 = r2.json()
        assert d2["imported"] == 0 and d2["skipped"] == d1["imported"]
        print(
            f"\nImportação sites.csv: formato={d1['format']}, importados={d1['imported']}, "
            f"erros={len(d1['errors'])}, reimport skip={d2['skipped']}"
        )


@pytest.mark.network
def test_marco7_worldcover_e_worldpop_florianopolis(tmp_path: Path) -> None:
    """Valida leitura real por Range do ESA WorldCover 10m (S30W051) e WorldPop 2020 BRA (~240k em 5 km)."""
    import numpy as np
    from radioplan.clutter import ClutterClient
    from radioplan.population import compute_population_for_mask

    cc = ClutterClient(cache_dir=tmp_path / "clutter", offline=False)
    cls_centro, miss1 = cc.sample_class(-27.5954, -48.5480)
    cls_agua, miss2 = cc.sample_class(-27.5800, -48.5700)
    assert not miss1 and cls_centro == 50
    assert not miss2 and cls_agua == 80

    lat0, lon0 = -27.5954, -48.5480
    dlat = 5.0 / 110.574
    dlon = 5.0 / (111.320 * np.cos(np.radians(lat0)))
    bounds = {"south": lat0 - dlat, "north": lat0 + dlat, "west": lon0 - dlon, "east": lon0 + dlon}
    gh, gw = 120, 120
    lats = np.linspace(bounds["north"], bounds["south"], gh)
    lons = np.linspace(bounds["west"], bounds["east"], gw)
    dist = np.sqrt(((lats - lat0) * 110.574)[:, None] ** 2 + ((lons - lon0) * 111.320 * np.cos(np.radians(lat0)))[None, :] ** 2)
    mask = np.where(dist <= 5.0, 2, 0).astype(np.uint8)
    pop = compute_population_for_mask(mask, bounds, cache_dir=tmp_path / "population", offline=False, mode="individual")
    assert pop["countries"] == ["BRA"]
    assert 200_000 <= pop["population_total"] <= 280_000
    assert pop["population_strong"] + pop["population_weak"] == pop["population_total"]
