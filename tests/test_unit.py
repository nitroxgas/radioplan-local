"""Testes unitários offline do Marco 1 (M6)."""
import math
import urllib.error
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
import tifffile

from radioplan import coords as C
from radioplan import dem as D
from radioplan import rf as R


# ============================================================ coords
@pytest.mark.parametrize("lat,lon", [(10.5, 20.25), (10.5, -20.25), (-10.5, 20.25), (-10.5, -20.25)])
def test_dms_quatro_quadrantes(lat, lon):
    for v, axis in ((lat, "lat"), (lon, "lon")):
        d = C.decimal_to_dms(v, axis)
        back = C.dms_to_decimal(d.degrees, d.minutes, d.seconds, sign=d.sign)
        assert back == pytest.approx(v, abs=1e-5)
        assert (d.sign < 0) == (v < 0)
    assert C.decimal_to_dms(lat, "lat").hemisphere == ("N" if lat > 0 else "S")
    assert C.decimal_to_dms(lon, "lon").hemisphere == ("E" if lon > 0 else "W")


def test_dms_zero_negativo():
    d = C.decimal_to_dms(-0.5)
    assert d.degrees == 0 and d.minutes == 30 and d.sign == -1
    assert str(d).startswith("-0°30'00")
    assert C.dms_to_decimal(-0.0, 30, 0) == pytest.approx(-0.5)
    assert C.dms_to_decimal(Decimal("-0"), 30, 0) == pytest.approx(-0.5)
    assert C.dms_to_decimal(0, 30, 0, sign=-1) == pytest.approx(-0.5)
    assert C.dms_to_decimal(0, 30, 0, hemisphere="S") == pytest.approx(-0.5)
    assert C.dms_to_decimal(0, 30, 0) == pytest.approx(0.5)
    d2 = C.decimal_to_dms(-27.627050, "lat")
    assert (d2.degrees, d2.minutes, d2.sign) == (27, 37, -1)
    assert d2.seconds == pytest.approx(37.38, abs=0.01)


def test_florianopolis_utm_e_banda_mgrs():
    u = C.latlon_to_utm(-27.59756544, -48.46360892)
    assert u.zone == 22
    assert u.hemisphere == "S"
    assert u.mgrs_band == "J"
    assert round(u.easting) == pytest.approx(750352, abs=2)
    assert round(u.northing) == pytest.approx(6944808, abs=2)
    lat, lon = C.utm_to_latlon(u.zone, u.hemisphere, u.easting, u.northing)
    assert lat == pytest.approx(-27.59756544, abs=1e-7)
    assert lon == pytest.approx(-48.46360892, abs=1e-7)


def test_banda_mgrs_s_nao_e_hemisferio_sul():
    assert C.mgrs_band(35.0) == "S"
    u = C.latlon_to_utm(35.0, -48.0)
    assert u.mgrs_band == "S" and u.hemisphere == "N"
    assert C.mgrs_band(-27.6) == "J"
    with pytest.raises(ValueError):
        C.utm_to_latlon(22, "J", 750352, 6944808)


def test_utm_sites_csv_amostra():
    # Cordova - Sierra Villa Merced;-31.833441;-64.511099 ... 20J E357004 S6477031
    u = C.latlon_to_utm(-31.833441, -64.511099)
    assert (u.zone, u.hemisphere, u.mgrs_band) == (20, "S", "J")
    assert round(u.easting) == pytest.approx(357004, abs=3)
    assert round(u.northing) == pytest.approx(6477031, abs=3)


@pytest.mark.parametrize("chars", [6, 8])
@pytest.mark.parametrize("lat,lon", [(-27.59756544, -48.46360892), (48.1, 11.6), (-33.9, 151.2), (40.7, -74.0)])
def test_qra_roundtrip(chars, lat, lon):
    q = C.latlon_to_qra(lat, lon, chars)
    assert len(q) == chars
    clat, clon = C.qra_to_latlon(q)
    slat, slon = C.qra_cell_size_deg(chars)
    assert abs(clat - lat) <= slat / 2 + 1e-9
    assert abs(clon - lon) <= slon / 2 + 1e-9
    assert C.latlon_to_qra(clat, clon, chars) == q


def test_qra_referencia_sites():
    assert C.latlon_to_qra(-27.59756544, -48.46360892, 6) == "GG52SJ"
    assert C.latlon_to_qra(-27.62705, -48.51287, 6) == "GG52RI"


def test_distancia_azimute_tilt_enlace_calibracao():
    a = (-27.627050, -48.512870)
    b = (-27.597565, -48.463609)
    d, az1, az2 = C.vincenty_inverse(*a, *b)
    assert d / 1000 == pytest.approx(5.857, abs=0.002)
    # Radio Mobile informa azimute TN esférico; conferimos contra a fórmula esférica
    assert C.azimuth_tn(*a, *b) == pytest.approx(55.97, abs=0.05)
    assert az1 == pytest.approx(C.azimuth_tn(*a, *b), abs=0.3)  # geodésico WGS84 difere ~0.14°
    rev = C.azimuth_tn(*b, *a)
    assert rev == pytest.approx(235.95, abs=0.05)
    t1 = C.tilt_deg(435.1 + 9.0, 10.0 + 9.0, d)
    t2 = C.tilt_deg(10.0 + 9.0, 435.1 + 9.0, d)
    assert t1 == pytest.approx(-4.18, abs=0.03)
    assert t2 == pytest.approx(4.12, abs=0.03)


def test_distancia_analitica_um_grau():
    # 1 grau de latitude no equador ~ 110.57 km; 1 grau de longitude no equador ~ 111.32 km
    assert C.geodesic_distance_m(0, 0, 1, 0) == pytest.approx(110574, abs=5)
    assert C.geodesic_distance_m(0, 0, 0, 1) == pytest.approx(111319, abs=5)
    assert C.azimuth_tn(0, 0, 1, 0) == pytest.approx(0.0, abs=1e-9)
    assert C.azimuth_tn(0, 0, 0, 1) == pytest.approx(90.0, abs=1e-9)
    assert C.azimuth_tn(0, 0, -1, 0) == pytest.approx(180.0, abs=1e-9)
    assert C.azimuth_tn(0, 0, 0, -1) == pytest.approx(270.0, abs=1e-9)
    lat, lon = C.destination_point(-27.6, -48.46, 90.0, 10000)
    assert C.haversine_m(-27.6, -48.46, lat, lon) == pytest.approx(10000, rel=1e-3)


# ============================================================ dem
def _write_tif(path: Path, arr: np.ndarray, left: float, top: float):
    sx = 1.0 / arr.shape[1]
    sy = 1.0 / arr.shape[0]
    tifffile.imwrite(str(path), arr.astype(np.float32),
                     extratags=[(33550, "d", 3, (sx, sy, 0.0), True),
                                (33922, "d", 6, (0.0, 0.0, 0.0, left, top, 0.0), True)])


def test_tile_index_floor_e_bordas():
    assert D.tile_index(-27.5976, -48.4635) == (-28, -49)
    assert D.tile_name(*D.tile_index(-27.5976, -48.4635)) == "Copernicus_DSM_COG_10_S28_00_W049_00_DEM"
    # fronteira inteira: lon -48.0 -> W048 (borda oeste do tile); lat -27.0 -> topo do tile S28
    assert D.tile_index(-27.5, -48.0) == (-28, -48)
    assert D.tile_index(-27.0, -48.5) == (-28, -49)
    assert D.tile_index(-27.0, -48.0) == (-28, -48)
    assert D.tile_index(-27.0000001, -48.0000001) == (-28, -49)
    assert D.tile_index(10.2, 20.3) == (10, 20)
    assert D.tile_name(*D.tile_index(10.2, 20.3)) == "Copernicus_DSM_COG_10_N10_00_E020_00_DEM"
    assert D.tile_index(-0.5, -0.5) == (-1, -1)
    # int() truncaria em direção a zero: prova que floor é necessário
    assert int(-27.5976) != math.floor(-27.5976)


def test_bilinear_exata_raster_sintetico(tmp_path):
    # tile sintético S01_00_W001_00: 4x4 pixels, PixelIsPoint, topo em lat 0, esquerda lon -1
    n = 4
    rows, cols = np.mgrid[0:n, 0:n]
    arr = 100.0 + 10.0 * cols - 4.0 * rows  # plano: bilinear é exata
    name = D.tile_name(-1, -1)
    _write_tif(tmp_path / f"{name}.tif", arr, -1.0, 0.0)
    c = D.DemClient(tmp_path, offline=True)
    s = 1.0 / n
    # centro do pixel (1,2)
    assert c.elevation(-1 * s, -1.0 + 2 * s) == pytest.approx(100 + 20 - 4, abs=2e-3)
    # ponto intermediário (1.5, 2.25)
    lat = -1.5 * s
    lon = -1.0 + 2.25 * s
    assert c.elevation(lat, lon) == pytest.approx(100 + 10 * 2.25 - 4 * 1.5, abs=2e-3)
    assert c.http_requests == 0


class _Resp:
    def __init__(self, status, data=b""):
        self.status = status
        self._d = data

    def read(self):
        return self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_404_grava_ocean_e_retorna_zero(tmp_path):
    calls = []

    def opener(req, timeout):
        calls.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, None)

    c = D.DemClient(tmp_path, opener=opener, retries=2)
    assert c.elevation(-27.5, -29.5) == 0.0
    assert list(tmp_path.glob("*.ocean"))
    assert c.elevation(-27.6, -29.6) == 0.0
    assert len(calls) == 1  # segunda consulta usa o marcador


@pytest.mark.parametrize("kind", ["500", "timeout", "dns", "403"])
def test_erros_nao_404_nao_gravam_ocean(tmp_path, kind):
    def opener(req, timeout):
        if kind == "500":
            raise urllib.error.HTTPError(req.full_url, 500, "err", {}, None)
        if kind == "403":
            raise urllib.error.HTTPError(req.full_url, 403, "forbidden", {}, None)
        if kind == "timeout":
            raise TimeoutError("timed out")
        raise urllib.error.URLError("dns failure")

    c = D.DemClient(tmp_path, opener=opener, retries=2, backoff=0)
    with pytest.raises(D.DemDownloadError):
        c.elevation(-27.5, -29.5)
    assert not list(tmp_path.glob("*.ocean"))
    assert not list(tmp_path.glob("*.tif"))
    assert not list(tmp_path.glob("*.tmp"))


def test_offline_miss_erro_e_hit_sem_http(tmp_path):
    def opener(req, timeout):
        raise AssertionError("não deve acessar HTTP em offline")

    c = D.DemClient(tmp_path, offline=True, opener=opener)
    with pytest.raises(D.TileNotCachedError):
        c.elevation(-27.5976, -48.4635)
    assert c.http_requests == 0
    name = D.tile_name(-28, -49)
    _write_tif(tmp_path / f"{name}.tif", np.full((8, 8), 42.0), -49.0, -27.0)
    assert c.elevation(-27.5, -48.5) == pytest.approx(42.0)
    assert c.http_requests == 0


def test_escrita_atomica_sem_tmp_residual(tmp_path):
    payload_src = tmp_path / "src.tif"
    _write_tif(payload_src, np.full((4, 4), 7.0), -49.0, -27.0)
    data = payload_src.read_bytes()
    payload_src.unlink()

    def opener(req, timeout):
        return _Resp(200, data)

    cache = tmp_path / "cache"
    c = D.DemClient(cache, opener=opener)
    assert c.elevation(-27.5, -48.5) == pytest.approx(7.0)
    assert (cache / f"{D.tile_name(-28, -49)}.tif").exists()
    assert not list(cache.glob("*.tmp"))


def test_nodata_sanitizado(tmp_path):
    arr = np.full((6, 6), 50.0)
    arr[2, 2] = np.nan
    arr[3, 3] = -32768.0
    arr[4, 1] = np.inf
    name = D.tile_name(-28, -49)
    _write_tif(tmp_path / f"{name}.tif", arr, -49.0, -27.0)
    c = D.DemClient(tmp_path, offline=True)
    s = 1 / 6
    for r, col in ((2, 2), (3, 3), (4, 1)):
        v = c.elevation(-27.0 - r * s, -49.0 + col * s)
        assert math.isfinite(v)
        assert v == pytest.approx(50.0, abs=2e-3)
    prof, step = c.profile(-27.3, -48.7, -27.4, -48.6, 1000)
    assert all(math.isfinite(x) for x in prof)


def test_perfil_passo_uniforme(tmp_path):
    name = D.tile_name(-28, -49)
    _write_tif(tmp_path / f"{name}.tif", np.full((8, 8), 5.0), -49.0, -27.0)
    c = D.DemClient(tmp_path, offline=True)
    prof, step = c.profile(-27.627050, -48.512870, -27.597565, -48.463609, 10.0)
    assert step <= 10.0
    assert step * (len(prof) - 1) == pytest.approx(5857.26, rel=1e-3)
    assert len(prof) == 587


# ============================================================ rf
def test_unidades_50_ohm():
    assert R.watts_to_dbm(1.0) == pytest.approx(30.0)
    assert R.dbm_to_uv(0.0) == pytest.approx(223606.8, abs=0.1)
    assert R.dbm_to_dbuv(0.0) == pytest.approx(107.0, abs=2e-3)
    assert R.dbm_to_uv(-107.0) == pytest.approx(1.0, abs=2e-3)
    assert R.dbm_to_uv(-117.46) == pytest.approx(0.30, abs=2e-3)
    assert R.uv_to_dbm(R.dbm_to_uv(-95.3)) == pytest.approx(-95.3)
    assert R.dbm_to_watts(R.watts_to_dbm(0.6)) == pytest.approx(0.6)


def test_fspl_analitico():
    assert R.fspl_db(5857.0, 919.875) == pytest.approx(107.05, abs=0.05)
    assert R.fspl_db(1000.0, 100.0) == pytest.approx(72.4478, abs=2e-3)


def test_fresnel_e_bulge_ponto_medio():
    d = 10000.0
    f = 919.875
    lam = R.C_LIGHT / (f * 1e6)
    assert R.fresnel_radius_m(d / 2, d / 2, f) == pytest.approx(math.sqrt(lam * d / 4), rel=1e-12)
    k = 4 / 3
    assert R.earth_bulge_m(d / 2, d / 2, k) == pytest.approx((d / 2) ** 2 / (2 * k * C_R), rel=1e-12)


C_R = 6371000.0


def test_pior_obstrucao_montanha_sintetica():
    n = 100
    step = 100.0
    elev = [0.0] * (n + 1)
    elev[70] = 80.0  # montanha fora do centro
    fr = R.fresnel_profile(elev, step, 10.0, 10.0, 919.875)
    assert fr.worst_index == 70
    assert fr.worst_distance_m == pytest.approx(7000.0)
    assert not fr.los_clear and not fr.fresnel60_clear
    assert fr.min_clearance_m < 0
    d1, d2 = 7000.0, 3000.0
    expected_clr = 10.0 - (80.0 + R.earth_bulge_m(d1, d2))
    assert fr.points[70].clearance_m == pytest.approx(expected_clr)
    assert fr.points[70].clearance_pct == pytest.approx(expected_clr / R.fresnel_radius_m(d1, d2, 919.875) * 100)
    livre = R.fresnel_profile([0.0] * (n + 1), step, 40.0, 40.0, 919.875)
    assert livre.los_clear and livre.fresnel60_clear and livre.fresnel100_clear
    assert livre.points[50].clearance_m == pytest.approx(40.0 - R.earth_bulge_m(5000, 5000))


def _flat(n=200, h=0.0):
    return [h] * (n + 1)


def test_identidade_perdas_e_kwx():
    res = R.itm_point_to_point(_flat(), 50.0, 919.875, 9.0, 9.0, 70.0)
    assert isinstance(res.kwx, int)
    assert isinstance(res.warnings, list)
    total = res.fspl_db + res.aref_db + (res.avar_db - res.aref_db)
    assert total == pytest.approx(res.fspl_db + res.avar_db, abs=1e-9)
    # fora da faixa nominal: aviso exposto, sem trava
    low = R.itm_point_to_point(_flat(), 50.0, 10.0, 9.0, 9.0, 70.0)
    assert any("fora da faixa nominal" in w for w in low.warnings)
    short = R.itm_point_to_point([0.0] * 11, 50.0, 919.875, 9.0, 9.0)
    assert any("< 1 km" in w for w in short.warnings)
    assert math.isfinite(short.avar_db)


class _SynthDem:
    def __init__(self, fn):
        self.fn = fn

    def profile(self, lat1, lon1, lat2, lon2, step_m=30.0, distance_m=None):
        n = max(1, math.ceil(distance_m / step_m))
        step = distance_m / n
        out = []
        for i in range(n + 1):
            out.append(self.fn(i / n, i * step, distance_m))
        return out, step

    def elevation(self, lat, lon):
        return 0.0


TX = R.Site(-27.627050, -48.512870, 9.0)
RX = R.Site(-27.597565, -48.463609, 9.0)


def test_perfil_obstruido_maior_que_livre_e_identidade_link():
    livre = R.ItmPropagationEngine(_SynthDem(lambda f, d, D: 0.0))
    mont = R.ItmPropagationEngine(_SynthDem(lambda f, d, D: 150.0 * math.exp(-((f - 0.5) / 0.1) ** 2)))
    p = R.LinkParams(step_m=10.0)
    a = livre.compute_link(TX, RX, p)
    b = mont.compute_link(TX, RX, p)
    assert b.total_path_loss_db > a.total_path_loss_db
    assert b.terrain_loss_db > a.terrain_loss_db
    for r in (a, b):
        assert r.total_path_loss_db == pytest.approx(r.fspl_db + r.terrain_loss_db + r.statistical_loss_db, abs=1e-9)
        assert r.fspl_db == pytest.approx(107.05, abs=0.05)
        for v in (r.received_dbm, r.received_uv, r.fade_margin_db, r.eirp_w, r.tilt_tx_deg, r.min_clearance_pct):
            assert math.isfinite(v)
    assert a.los_clear and not b.los_clear
    # balanço de potência
    assert a.received_dbm == pytest.approx(a.eirp_dbm - a.total_path_loss_db + p.rx_antenna_gain_dbi - p.rx_line_loss_db)
    assert a.fade_margin_db == pytest.approx(a.received_dbm - a.rx_sensitivity_dbm)
    assert a.eirp_w == pytest.approx(5.348, abs=0.01)
    assert a.system_gain_db == pytest.approx(160.24, abs=0.02)


def test_two_ray_on_off():
    eng = R.ItmPropagationEngine(_SynthDem(lambda f, d, D: 0.0))
    off = eng.compute_link(TX, RX, R.LinkParams(use_two_rays=False))
    on = eng.compute_link(TX, RX, R.LinkParams(use_two_rays=True))
    assert off.los_clear and on.los_clear
    assert not off.two_ray_applied
    assert on.terrain_loss_db >= off.terrain_loss_db
    assert on.two_ray_applied and on.terrain_loss_db != off.terrain_loss_db
    assert on.total_path_loss_db == pytest.approx(on.fspl_db + on.terrain_loss_db + on.statistical_loss_db, abs=1e-9)
    assert math.isfinite(on.two_ray_excess_db)
    # caminho obstruído: two-ray não se aplica
    mont = R.ItmPropagationEngine(_SynthDem(lambda f, d, D: 150.0 * math.exp(-((f - 0.5) / 0.1) ** 2)))
    m_off = mont.compute_link(TX, RX, R.LinkParams(use_two_rays=False))
    m_on = mont.compute_link(TX, RX, R.LinkParams(use_two_rays=True))
    assert not m_on.two_ray_applied
    assert m_on.total_path_loss_db == pytest.approx(m_off.total_path_loss_db)


@pytest.mark.parametrize("kind", ["Omni", "Ellipse", "Cardio", "Yagi"])
def test_antenas(kind):
    ant = R.make_antenna(kind, azimuth_deg=90.0, tilt_deg=0.0)
    assert ant.relative_gain_db(90.0, 0.0) == pytest.approx(0.0, abs=1e-9)
    for az in range(0, 360, 5):
        for el in (-30, -10, 0, 10, 30):
            g = ant.relative_gain_db(float(az), float(el))
            assert g <= 1e-12 and math.isfinite(g)
            assert g >= -ant.front_to_back_db - 1e-9
    if kind == "Omni":
        assert ant.relative_gain_db(270.0, 0.0) == pytest.approx(0.0)
    else:
        assert ant.relative_gain_db(120.0, 0.0) < 0.0
        assert ant.relative_gain_db(270.0, 0.0) < ant.relative_gain_db(120.0, 0.0)
    assert ant.relative_gain_db(90.0, 45.0) < 0.0


def test_yagi_mais_diretiva_que_ellipse():
    y = R.make_antenna("yagi", azimuth_deg=0)
    e = R.make_antenna("ellipse", azimuth_deg=0)
    assert y.relative_gain_db(40.0) < e.relative_gain_db(40.0)
    with pytest.raises(ValueError):
        R.make_antenna("dish")


def test_pattern_afeta_enlace():
    eng = R.ItmPropagationEngine(_SynthDem(lambda f, d, D: 0.0))
    base = eng.compute_link(TX, RX, R.LinkParams())
    apontada = eng.compute_link(TX, RX, R.LinkParams(tx_pattern=R.make_antenna("yagi", azimuth_deg=base.azimuth_tx_tn)))
    costas = eng.compute_link(TX, RX, R.LinkParams(tx_pattern=R.make_antenna("yagi", azimuth_deg=base.azimuth_tx_tn + 180)))
    assert apontada.received_dbm == pytest.approx(base.received_dbm)
    assert costas.received_dbm < base.received_dbm
