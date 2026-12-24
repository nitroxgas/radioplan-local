"""Motor de propagação: ITM Longley-Rice (itmlogic) ponto-a-ponto + Two-Ray + Fresnel + antenas.

Unidades (M1): sistema 50 ohm terminado.
    V_rms = sqrt(P_W * 50);  0 dBm = 107.0 dBuV (223606.8 uV);  -107 dBm = 1.0 uV.

ITM (M3), defaults fixos e reproduzíveis:
    polarização vertical (ipol=1), eps=15.0, sgm=0.005 S/m, Ns=301.0 N-units,
    clima=5 (Continental Temperate), mdvar=12 (broadcast + ponto-a-ponto),
    confiabilidade padrão 70 % aplicada como quantil conjunto tempo/locais/situações
    (avar com zzt = zzl = zzc = qerfi(confiabilidade)), confiança 50 %.
    Perfil pfl = [n_intervalos, passo_m, elev_0, ..., elev_n], len = n + 3, TX -> RX.

Decomposição de perdas (identidade contábil):
    fspl_db        = perda em espaço livre (fórmula ITM: 8.685890*ln(2*wn*d))
    terrain_loss_db= aref (atenuação de referência do ITM acima do espaço livre, mediana)
    statistical_db = avar - aref (margem estatística para a confiabilidade pedida)
    total_path_loss_db = fspl + terrain + statistical

Two-Ray (M4): quando use_two_rays=True E a linha de visada está desobstruída
(clearance mínimo >= 0 com curvatura k=4/3), a perda de terreno passa a ser
    terrain = max(terrain_ITM, two_ray_excess)
    two_ray_excess = -20*log10(|1 + rho*exp(-j*dphi)|),  rho = -1 (incidência rasante),
    dphi = 2*pi*delta/lambda,  delta = sqrt(d^2 + (h1+h2)^2) - sqrt(d^2 + (h1-h2)^2)
com h1/h2 = alturas efetivas das antenas sobre o solo (mínimo 0.1 m). O excesso é
limitado a [-6, +40] dB. Fora de visada, ou com use_two_rays=False, nada muda.
"""
from __future__ import annotations

import cmath
import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from itmlogic.misc.qerfi import qerfi
from itmlogic.preparatory_subroutines.qlrpfl import qlrpfl
from itmlogic.preparatory_subroutines.qlrps import qlrps
from itmlogic.statistics.avar import avar

from .coords import (
    EARTH_RADIUS_M,
    K_FACTOR,
    azimuth_tn,
    geodesic_distance_m,
    tilt_deg,
    vincenty_inverse,
)

C_LIGHT = 299792458.0
Z0 = 50.0
DB_LN = 8.685890


# ------------------------------------------------------------ unidades
def watts_to_dbm(p_w: float) -> float:
    if p_w <= 0:
        raise ValueError("potência deve ser > 0")
    return 10.0 * math.log10(p_w * 1000.0)


def dbm_to_watts(dbm: float) -> float:
    return 10.0 ** (dbm / 10.0) / 1000.0


def dbm_to_uv(dbm: float, z: float = Z0) -> float:
    """Tensão RMS em microvolts sobre carga terminada z (50 ohm)."""
    p_w = dbm_to_watts(dbm)
    return math.sqrt(p_w * z) * 1e6


def uv_to_dbm(uv: float, z: float = Z0) -> float:
    if uv <= 0:
        raise ValueError("tensão deve ser > 0")
    p_w = (uv * 1e-6) ** 2 / z
    return watts_to_dbm(p_w)


def dbm_to_dbuv(dbm: float, z: float = Z0) -> float:
    return dbm + 107.0 if z == Z0 else 20.0 * math.log10(dbm_to_uv(dbm, z))


# ------------------------------------------------------------ espaço livre / Fresnel
def fspl_db(distance_m: float, freq_mhz: float) -> float:
    """FSPL = 20log10(d_km) + 20log10(f_MHz) + 32.4478."""
    if distance_m <= 0 or freq_mhz <= 0:
        raise ValueError("distância e frequência devem ser > 0")
    return 20 * math.log10(distance_m / 1000.0) + 20 * math.log10(freq_mhz) + 32.4477832


def fresnel_radius_m(d1_m: float, d2_m: float, freq_mhz: float) -> float:
    """Raio da 1ª zona de Fresnel: sqrt(lambda * d1 * d2 / (d1 + d2))."""
    if d1_m <= 0 or d2_m <= 0:
        return 0.0
    lam = C_LIGHT / (freq_mhz * 1e6)
    return math.sqrt(lam * d1_m * d2_m / (d1_m + d2_m))


def earth_bulge_m(d1_m: float, d2_m: float, k: float = K_FACTOR) -> float:
    """Curvatura da Terra: d1*d2 / (2*k*R)."""
    return d1_m * d2_m / (2.0 * k * EARTH_RADIUS_M)


@dataclass
class FresnelPoint:
    distance_m: float
    terrain_m: float
    bulge_m: float
    los_height_m: float
    fresnel_radius_m: float
    clearance_m: float
    clearance_pct: float


@dataclass
class FresnelAnalysis:
    points: list[FresnelPoint]
    los_clear: bool
    fresnel60_clear: bool
    fresnel100_clear: bool
    min_clearance_m: float
    min_clearance_pct: float
    worst_index: int
    worst_distance_m: float


def fresnel_profile(elevations: list[float], step_m: float, h_tx_agl_m: float, h_rx_agl_m: float,
                    freq_mhz: float, k: float = K_FACTOR) -> FresnelAnalysis:
    """Analisa LoS, 1ª Fresnel 100 % e 60 % ponto a ponto.

    clearance_m = altura_da_linha_de_visada - (terreno + bulge); + livre / - obstruído.
    clearance_pct = clearance_m / F1 * 100.
    A pior obstrução é o ponto interno de menor clearance_pct.
    """
    n = len(elevations) - 1
    if n < 1:
        raise ValueError("perfil precisa de pelo menos 2 pontos")
    total = n * step_m
    h1 = elevations[0] + h_tx_agl_m
    h2 = elevations[-1] + h_rx_agl_m
    pts: list[FresnelPoint] = []
    for i in range(n + 1):
        d1 = i * step_m
        d2 = total - d1
        los = h1 + (h2 - h1) * (d1 / total)
        bulge = earth_bulge_m(d1, d2, k)
        f1 = fresnel_radius_m(d1, d2, freq_mhz)
        clr = los - (elevations[i] + bulge)
        pct = (clr / f1 * 100.0) if f1 > 0 else (math.inf if clr >= 0 else -math.inf)
        pts.append(FresnelPoint(d1, elevations[i], bulge, los, f1, clr, pct))
    inner = range(1, n) if n >= 2 else range(0, n + 1)
    worst = min(inner, key=lambda i: pts[i].clearance_pct)
    min_clr = min(pts[i].clearance_m for i in inner)
    min_pct = pts[worst].clearance_pct
    return FresnelAnalysis(
        points=pts,
        los_clear=min_clr >= 0.0,
        fresnel60_clear=min_pct >= 60.0,
        fresnel100_clear=min_pct >= 100.0,
        min_clearance_m=min_clr,
        min_clearance_pct=min_pct,
        worst_index=worst,
        worst_distance_m=pts[worst].distance_m,
    )


# ------------------------------------------------------------ Two-Ray
def two_ray_excess_loss_db(distance_m: float, h1_m: float, h2_m: float, freq_mhz: float) -> float:
    """Excesso de perda do modelo de dois raios em relação ao espaço livre (dB)."""
    lam = C_LIGHT / (freq_mhz * 1e6)
    h1 = max(h1_m, 0.1)
    h2 = max(h2_m, 0.1)
    d = max(distance_m, 1e-3)
    delta = math.sqrt(d * d + (h1 + h2) ** 2) - math.sqrt(d * d + (h1 - h2) ** 2)
    dphi = 2.0 * math.pi * delta / lam
    field = abs(1.0 + (-1.0) * cmath.exp(-1j * dphi))
    if field < 1e-6:
        excess = 120.0
    else:
        excess = -20.0 * math.log10(field)
    return max(-6.0206, min(40.0, excess))


# ------------------------------------------------------------ ITM
@dataclass
class ItmDefaults:
    ipol: int = 1  # vertical
    eps: float = 15.0
    sgm: float = 0.005
    ens0: float = 301.0
    klim: int = 5  # Continental Temperate
    mdvar: int = 12  # broadcast + ponto-a-ponto


@dataclass
class ItmResult:
    fspl_db: float
    aref_db: float
    avar_db: float
    kwx: int
    warnings: list[str]
    distance_m: float


_KWX_TEXT = {
    1: "kwx=1: parâmetro fora da faixa recomendada (cuidado)",
    2: "kwx=2: parâmetro inválido foi ajustado para o default",
    3: "kwx=3: parâmetro fora da faixa (aviso sério)",
    4: "kwx=4: parâmetro fora da faixa de validade do modelo",
}


def itm_point_to_point(elevations: list[float], step_m: float, freq_mhz: float,
                       h_tx_m: float, h_rx_m: float, reliability_pct: float = 70.0,
                       defaults: ItmDefaults | None = None) -> ItmResult:
    """ITM Longley-Rice ponto-a-ponto sobre o perfil real. Sem trava de frequência."""
    d = defaults or ItmDefaults()
    if len(elevations) < 2:
        raise ValueError("perfil precisa de pelo menos 2 pontos")
    if step_m <= 0 or freq_mhz <= 0:
        raise ValueError("passo e frequência devem ser > 0")
    if not (0.0 < reliability_pct < 100.0):
        raise ValueError("confiabilidade deve estar entre 0 e 100")
    elev = [float(e) for e in elevations]
    if not all(math.isfinite(e) for e in elev):
        raise ValueError("perfil contém NaN/Inf")
    n = len(elev) - 1
    pfl = [n, float(step_m)] + elev
    assert len(pfl) == n + 3
    prop: dict = {
        "pfl": pfl,
        "fmhz": float(freq_mhz),
        "hg": [float(h_tx_m), float(h_rx_m)],
        "ipol": d.ipol,
        "eps": d.eps,
        "sgm": d.sgm,
        "ens0": d.ens0,
        "kwx": 0,
        "lvar": 5,
        "klim": d.klim,
        "klimx": d.klim,
        "mdvarx": d.mdvar,
    }
    wn, gme, ens, zgnd = qlrps(float(freq_mhz), 0, d.ens0, d.ipol, d.eps, d.sgm)
    prop.update({"wn": wn, "gme": gme, "ens": ens, "zgnd": zgnd})
    prop = qlrpfl(prop)
    z = qerfi([reliability_pct / 100.0])[0]
    av, prop = avar(z, z, z, prop)
    fs = DB_LN * math.log(2 * prop["wn"] * prop["dist"])
    kwx = int(prop.get("kwx", 0))
    warnings: list[str] = []
    if kwx in _KWX_TEXT:
        warnings.append(_KWX_TEXT[kwx])
    if not (20.0 <= freq_mhz <= 20000.0):
        warnings.append(f"frequência {freq_mhz} MHz fora da faixa nominal do ITM (20 MHz–20 GHz)")
    if prop["dist"] < 1000.0:
        warnings.append("distância < 1 km: ITM fora da faixa nominal")
    for name, v in (("fspl", fs), ("aref", prop["aref"]), ("avar", av)):
        if not math.isfinite(float(v)):
            raise FloatingPointError(f"ITM retornou {name} não finito")
    return ItmResult(float(fs), float(prop["aref"]), float(av), kwx, warnings, float(prop["dist"]))


# ------------------------------------------------------------ antenas (M4)
def _wrap180(a: float) -> float:
    return (a + 180.0) % 360.0 - 180.0


@dataclass
class AntennaPattern(ABC):
    """Padrão de antena. Ganho relativo <= 0 dB, pico 0 dB no boresight.

    Convenção: azimute 0°=N horário; elevação + para cima.
    """
    azimuth_deg: float = 0.0
    tilt_deg: float = 0.0
    h_beamwidth_deg: float = 360.0
    v_beamwidth_deg: float = 90.0
    front_to_back_db: float = 25.0

    @abstractmethod
    def horizontal_rel_db(self, off_axis_deg: float) -> float: ...

    def vertical_rel_db(self, off_axis_deg: float) -> float:
        if self.v_beamwidth_deg >= 360.0:
            return 0.0
        x = off_axis_deg / self.v_beamwidth_deg
        return -min(12.0 * x * x, self.front_to_back_db)

    def relative_gain_db(self, azimuth_deg: float, elevation_deg: float = 0.0) -> float:
        dh = _wrap180(azimuth_deg - self.azimuth_deg)
        dv = elevation_deg - self.tilt_deg
        g = self.horizontal_rel_db(dh) + self.vertical_rel_db(dv)
        return max(-self.front_to_back_db, min(0.0, g))


@dataclass
class Omni(AntennaPattern):
    """Omnidirecional no azimute; padrão vertical com abertura v_beamwidth_deg."""
    def horizontal_rel_db(self, off_axis_deg: float) -> float:
        return 0.0


@dataclass
class Ellipse(AntennaPattern):
    """Direcional suave: -12*(theta/HPBW)^2 limitado pela relação frente-costas."""
    h_beamwidth_deg: float = 120.0

    def horizontal_rel_db(self, off_axis_deg: float) -> float:
        x = off_axis_deg / self.h_beamwidth_deg
        return -min(12.0 * x * x, self.front_to_back_db)


@dataclass
class Cardio(AntennaPattern):
    """Cardioide: G = ((1 + cos(theta))/2)^2 em potência."""
    h_beamwidth_deg: float = 131.0
    front_to_back_db: float = 40.0

    def horizontal_rel_db(self, off_axis_deg: float) -> float:
        p = (1.0 + math.cos(math.radians(off_axis_deg))) / 2.0
        if p <= 1e-12:
            return -self.front_to_back_db
        return -min(-20.0 * math.log10(p), self.front_to_back_db)


@dataclass
class Yagi(AntennaPattern):
    """Yagi: lóbulo principal gaussiano em dB + costas limitadas por front_to_back_db."""
    h_beamwidth_deg: float = 50.0
    front_to_back_db: float = 20.0

    def horizontal_rel_db(self, off_axis_deg: float) -> float:
        x = off_axis_deg / self.h_beamwidth_deg
        return -min(12.0 * x * x, self.front_to_back_db)


@dataclass
class CustomAntPattern(AntennaPattern):
    """Padrão customizado carregado de arquivo .ant (Radio Mobile) — Marco 5 (A4).

    Não aplica clamp por -front_to_back_db, preservando nulos laterais profundos reais.
    Convenção: tilt_deg < 0 = inclinação para baixo (downtilt), > 0 = para cima.
    """
    h_atten_db: tuple[float, ...] = field(default_factory=lambda: tuple([0.0] * 360))
    v_atten_db: tuple[float, ...] | None = None

    def horizontal_rel_db(self, off_axis_deg: float) -> float:
        rel_az = off_axis_deg % 360.0
        i0 = int(math.floor(rel_az)) % 360
        i1 = (i0 + 1) % 360
        frac = rel_az - math.floor(rel_az)
        h0 = self.h_atten_db[i0]
        h1 = self.h_atten_db[i1]
        return -(h0 + frac * (h1 - h0))

    def vertical_rel_db(self, off_axis_deg: float) -> float:
        if self.v_atten_db is None:
            return 0.0
        elev = max(-90.0, min(90.0, off_axis_deg))
        pos = elev + 90.0
        i0 = int(math.floor(pos))
        i1 = min(180, i0 + 1)
        frac = pos - i0
        v0 = self.v_atten_db[i0]
        v1 = self.v_atten_db[i1]
        return -(v0 + frac * (v1 - v0))

    def relative_gain_db(self, azimuth_deg: float, elevation_deg: float = 0.0) -> float:
        rel_az = (azimuth_deg - self.azimuth_deg) % 360.0
        rel_elev = max(-90.0, min(90.0, elevation_deg - self.tilt_deg))
        g = self.horizontal_rel_db(rel_az) + self.vertical_rel_db(rel_elev)
        return min(0.0, g)


ANTENNA_TYPES = {"omni": Omni, "ellipse": Ellipse, "cardio": Cardio, "yagi": Yagi}


def make_antenna(kind: str, **kwargs) -> AntennaPattern:
    try:
        cls = ANTENNA_TYPES[kind.strip().lower()]
    except KeyError:
        raise ValueError(f"tipo de antena desconhecido: {kind}") from None
    return cls(**kwargs)


# ------------------------------------------------------------ enlace
@dataclass
class Site:
    lat: float
    lon: float
    antenna_height_m: float = 9.0
    ground_elevation_m: float | None = None  # None = ler do DEM
    name: str = ""


@dataclass
class LinkParams:
    freq_mhz: float = 919.875
    tx_power_w: float = 0.6
    tx_line_loss_db: float = 0.5
    tx_antenna_gain_dbi: float = 10.0
    rx_antenna_gain_dbi: float = 6.0
    rx_line_loss_db: float = 0.5
    rx_sensitivity_dbm: float | None = None
    rx_sensitivity_uv: float | None = 0.30
    reliability_pct: float = 70.0
    use_two_rays: bool = False
    step_m: float = 10.0
    k_factor: float = K_FACTOR
    tx_pattern: AntennaPattern | None = None
    rx_pattern: AntennaPattern | None = None

    def sensitivity_dbm(self) -> float:
        if self.rx_sensitivity_dbm is not None:
            return self.rx_sensitivity_dbm
        if self.rx_sensitivity_uv is None:
            raise ValueError("informe a sensibilidade do RX")
        return uv_to_dbm(self.rx_sensitivity_uv)


@dataclass
class LinkResult:
    distance_km: float
    precision_m: float
    freq_mhz: float
    azimuth_tx_tn: float
    azimuth_rx_tn: float
    tilt_tx_deg: float
    tilt_rx_deg: float
    ground_tx_m: float
    ground_rx_m: float
    tx_power_dbm: float
    eirp_dbm: float
    eirp_w: float
    system_gain_db: float
    fspl_db: float
    terrain_loss_db: float
    statistical_loss_db: float
    total_path_loss_db: float
    received_dbm: float
    received_uv: float
    rx_sensitivity_dbm: float
    fade_margin_db: float
    reliability_pct: float
    use_two_rays: bool
    two_ray_applied: bool
    two_ray_excess_db: float
    itm_terrain_loss_db: float
    los_clear: bool
    fresnel60_clear: bool
    fresnel100_clear: bool
    min_clearance_m: float
    min_clearance_pct: float
    worst_obstruction_distance_m: float
    kwx: int
    warnings: list[str] = field(default_factory=list)
    tx_antenna_atten_db: float = 0.0
    rx_antenna_atten_db: float = 0.0
    profile_elevations: list[float] = field(default_factory=list)
    fresnel: FresnelAnalysis | None = None


class PropagationEngine(ABC):
    """Interface de motor de propagação."""

    @abstractmethod
    def compute_link(self, tx: Site, rx: Site, params: LinkParams) -> LinkResult: ...


class ItmPropagationEngine(PropagationEngine):
    def __init__(self, dem, itm_defaults: ItmDefaults | None = None):
        self.dem = dem
        self.itm_defaults = itm_defaults or ItmDefaults()

    def compute_link(self, tx: Site, rx: Site, params: LinkParams) -> LinkResult:
        dist_m = vincenty_inverse(tx.lat, tx.lon, rx.lat, rx.lon)[0]
        az_tx = azimuth_tn(tx.lat, tx.lon, rx.lat, rx.lon)
        az_rx = azimuth_tn(rx.lat, rx.lon, tx.lat, tx.lon)
        if dist_m <= 0:
            raise ValueError("TX e RX coincidem")
        elev, step = self.dem.profile(tx.lat, tx.lon, rx.lat, rx.lon, params.step_m, distance_m=dist_m)
        elev = list(elev)
        if tx.ground_elevation_m is not None:
            elev[0] = float(tx.ground_elevation_m)
        if rx.ground_elevation_m is not None:
            elev[-1] = float(rx.ground_elevation_m)
        g_tx, g_rx = elev[0], elev[-1]

        fr = fresnel_profile(elev, step, tx.antenna_height_m, rx.antenna_height_m,
                             params.freq_mhz, params.k_factor)
        itm = itm_point_to_point(elev, step, params.freq_mhz, tx.antenna_height_m,
                                 rx.antenna_height_m, params.reliability_pct, self.itm_defaults)
        terrain = itm.aref_db
        two_ray_applied = False
        excess = 0.0
        if params.use_two_rays and fr.los_clear:
            excess = two_ray_excess_loss_db(dist_m, tx.antenna_height_m, rx.antenna_height_m, params.freq_mhz)
            if excess > terrain:
                terrain = excess
                two_ray_applied = True
        statistical = itm.avar_db - itm.aref_db
        total = itm.fspl_db + terrain + statistical

        tx_dbm = watts_to_dbm(params.tx_power_w)
        eirp_dbm = tx_dbm - params.tx_line_loss_db + params.tx_antenna_gain_dbi
        pat_tx = pat_rx = 0.0
        tilt_tx = tilt_deg(g_tx + tx.antenna_height_m, g_rx + rx.antenna_height_m, dist_m, params.k_factor)
        tilt_rx = tilt_deg(g_rx + rx.antenna_height_m, g_tx + tx.antenna_height_m, dist_m, params.k_factor)
        if params.tx_pattern is not None:
            pat_tx = params.tx_pattern.relative_gain_db(az_tx, tilt_tx)
        if params.rx_pattern is not None:
            pat_rx = params.rx_pattern.relative_gain_db(az_rx, tilt_rx)
        rx_gain = params.rx_antenna_gain_dbi + pat_rx
        eirp_dbm += pat_tx
        received = eirp_dbm - total + rx_gain - params.rx_line_loss_db
        sens = params.sensitivity_dbm()
        system_gain = (tx_dbm - params.tx_line_loss_db + params.tx_antenna_gain_dbi
                       + params.rx_antenna_gain_dbi - params.rx_line_loss_db - sens)

        res = LinkResult(
            distance_km=dist_m / 1000.0,
            precision_m=step,
            freq_mhz=params.freq_mhz,
            azimuth_tx_tn=az_tx,
            azimuth_rx_tn=az_rx,
            tilt_tx_deg=tilt_tx,
            tilt_rx_deg=tilt_rx,
            ground_tx_m=g_tx,
            ground_rx_m=g_rx,
            tx_power_dbm=tx_dbm,
            eirp_dbm=eirp_dbm,
            eirp_w=dbm_to_watts(eirp_dbm),
            system_gain_db=system_gain,
            fspl_db=itm.fspl_db,
            terrain_loss_db=terrain,
            statistical_loss_db=statistical,
            total_path_loss_db=total,
            received_dbm=received,
            received_uv=dbm_to_uv(received),
            rx_sensitivity_dbm=sens,
            fade_margin_db=received - sens,
            reliability_pct=params.reliability_pct,
            use_two_rays=params.use_two_rays,
            two_ray_applied=two_ray_applied,
            two_ray_excess_db=excess,
            itm_terrain_loss_db=itm.aref_db,
            los_clear=fr.los_clear,
            fresnel60_clear=fr.fresnel60_clear,
            fresnel100_clear=fr.fresnel100_clear,
            min_clearance_m=fr.min_clearance_m,
            min_clearance_pct=fr.min_clearance_pct,
            worst_obstruction_distance_m=fr.worst_distance_m,
            kwx=itm.kwx,
            warnings=list(itm.warnings),
            tx_antenna_atten_db=round(max(0.0, -pat_tx), 4),
            rx_antenna_atten_db=round(max(0.0, -pat_rx), 4),
            profile_elevations=elev,
            fresnel=fr,
        )
        for name in ("fspl_db", "terrain_loss_db", "statistical_loss_db", "total_path_loss_db",
                     "received_dbm", "received_uv", "fade_margin_db", "tilt_tx_deg"):
            if not math.isfinite(getattr(res, name)):
                raise FloatingPointError(f"{name} não finito")
        return res
