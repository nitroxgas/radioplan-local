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
