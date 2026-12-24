"""Conversões de coordenadas em Python puro (sem pyproj).

Formatos: Decimal, DMS, Maidenhead (QRA, 6 e 8 caracteres) e UTM/WGS84.
Também distância geodésica (Vincenty), azimute verdadeiro (TN) e tilt geométrico.

Convenções (M2):
- ``zone`` é o fuso UTM (1..60), ``hemisphere`` é 'N' ou 'S' e ``mgrs_band`` é a
  letra de banda MGRS (C..X, sem I/O). Florianópolis: zone=22, hemisphere='S',
  mgrs_band='J'. A banda 'S' é do hemisfério NORTE (32°N..40°N).
- DMS preserva o sinal quando os graus inteiros são 0 (ex.: -0°30'00").
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Union

Number = Union[int, float, Decimal]

WGS84_A = 6378137.0
WGS84_F = 1.0 / 298.257223563
WGS84_B = WGS84_A * (1.0 - WGS84_F)
EARTH_RADIUS_M = 6371000.0
K_FACTOR = 4.0 / 3.0

Hemisphere = Literal["N", "S"]
_MGRS_BANDS = "CDEFGHJKLMNPQRSTUVWX"


# ---------------------------------------------------------------- DMS
@dataclass(frozen=True)
class DMS:
    degrees: int  # valor absoluto
    minutes: int
    seconds: float
    sign: int  # +1 ou -1
    axis: str = ""  # 'lat', 'lon' ou ''

    @property
    def hemisphere(self) -> str:
        if self.axis == "lat":
            return "N" if self.sign >= 0 else "S"
        if self.axis == "lon":
            return "E" if self.sign >= 0 else "W"
        return "+" if self.sign >= 0 else "-"

    def __str__(self) -> str:
        s = f"{self.degrees}°{self.minutes:02d}'{self.seconds:05.2f}\""
        if self.axis:
            return f"{s} {self.hemisphere}"
        return ("-" if self.sign < 0 else "") + s


def decimal_to_dms(value: Number, axis: str = "", precision: int = 2) -> DMS:
    """Converte graus decimais em DMS, preservando o sinal mesmo com graus == 0."""
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("coordenada não finita")
    sign = -1 if v < 0 else 1
    # arredonda para a precisão de segundos pedida (em unidades de 10^-precision s)
    scale = Decimal(10) ** precision
    total_seconds = (Decimal(repr(abs(v))) * 3600 * scale).quantize(Decimal(1), rounding=ROUND_HALF_UP) / scale
    deg = int(total_seconds // 3600)
    rem = total_seconds - deg * 3600
    minutes = int(rem // 60)
    seconds = float(rem - minutes * 60)
    if seconds >= 60:
        seconds -= 60
        minutes += 1
    if minutes >= 60:
        minutes -= 60
        deg += 1
    return DMS(deg, minutes, round(seconds, precision), sign, axis)


def dms_to_decimal(degrees: Number, minutes: Number = 0, seconds: Number = 0,
                   hemisphere: str | None = None, sign: int | None = None) -> float:
    """Converte DMS em graus decimais.

    O sinal pode vir de ``degrees`` negativo (inclusive -0.0 / Decimal('-0')),
    de ``sign`` (-1) ou de ``hemisphere`` ('S', 'W', 'O').
    """
    d = Decimal(str(degrees))
    neg = d.is_signed() or (isinstance(degrees, float) and math.copysign(1.0, degrees) < 0)
    m = float(minutes)
    s = float(seconds)
    if m < 0 or s < 0:
        raise ValueError("minutos/segundos devem ser >= 0")
    val = abs(float(d)) + m / 60.0 + s / 3600.0
    if hemisphere is not None:
        h = hemisphere.strip().upper()
        if h in ("S", "W", "O"):
            neg = True
        elif h in ("N", "E", "L"):
            neg = False
        else:
            raise ValueError(f"hemisfério inválido: {hemisphere}")
    if sign is not None and sign < 0:
        neg = True
    return -val if neg else val


# ---------------------------------------------------------------- Maidenhead (QRA)
def latlon_to_qra(lat: Number, lon: Number, chars: int = 6) -> str:
    if chars not in (4, 6, 8):
        raise ValueError("chars deve ser 4, 6 ou 8")
    la = float(lat)
    lo = float(lon)
    if not (-90.0 <= la <= 90.0 and -180.0 <= lo <= 180.0):
        raise ValueError("lat/lon fora do intervalo")
    la = min(la + 90.0, 180.0 - 1e-12)
    lo = min(lo + 180.0, 360.0 - 1e-12)
    out = [chr(ord("A") + int(lo // 20)), chr(ord("A") + int(la // 10))]
    lo %= 20
    la %= 10
    out.append(str(int(lo // 2)))
    out.append(str(int(la // 1)))
    lo %= 2
    la %= 1
    if chars >= 6:
        out.append(chr(ord("A") + int(lo // (2 / 24))))
        out.append(chr(ord("A") + int(la // (1 / 24))))
        lo %= 2 / 24
        la %= 1 / 24
    if chars >= 8:
        out.append(str(int(lo // (2 / 240))))
        out.append(str(int(la // (1 / 240))))
    return "".join(out)


def qra_to_latlon(qra: str) -> tuple[float, float]:
    """Retorna o CENTRO da célula Maidenhead (4, 6 ou 8 caracteres)."""
    q = qra.strip().upper()
    if len(q) not in (4, 6, 8):
        raise ValueError("QRA deve ter 4, 6 ou 8 caracteres")
    if not (0 <= ord(q[0]) - ord("A") < 18 and 0 <= ord(q[1]) - ord("A") < 18):
        raise ValueError("campo Maidenhead inválido")
    lon = (ord(q[0]) - ord("A")) * 20.0
    lat = (ord(q[1]) - ord("A")) * 10.0
    if not (q[2].isdigit() and q[3].isdigit()):
        raise ValueError("quadrado Maidenhead inválido")
    lon += int(q[2]) * 2.0
    lat += int(q[3]) * 1.0
    lon_size, lat_size = 2.0, 1.0
    if len(q) >= 6:
        a, b = ord(q[4]) - ord("A"), ord(q[5]) - ord("A")
        if not (0 <= a < 24 and 0 <= b < 24):
            raise ValueError("subsquare Maidenhead inválido")
        lon += a * (2 / 24)
        lat += b * (1 / 24)
        lon_size, lat_size = 2 / 24, 1 / 24
    if len(q) >= 8:
        if not (q[6].isdigit() and q[7].isdigit()):
            raise ValueError("extensão Maidenhead inválida")
        lon += int(q[6]) * (2 / 240)
        lat += int(q[7]) * (1 / 240)
        lon_size, lat_size = 2 / 240, 1 / 240
    return lat + lat_size / 2 - 90.0, lon + lon_size / 2 - 180.0


def qra_cell_size_deg(chars: int) -> tuple[float, float]:
    """(tamanho em lat, tamanho em lon) da célula, em graus."""
    return {4: (1.0, 2.0), 6: (1 / 24, 2 / 24), 8: (1 / 240, 2 / 240)}[chars]


# ---------------------------------------------------------------- UTM
@dataclass(frozen=True)
class UTM:
    zone: int
    hemisphere: Hemisphere
    mgrs_band: str
    easting: float
    northing: float

    def __str__(self) -> str:
        ns = "N" if self.hemisphere == "N" else "S"
        return f"{self.zone}{self.mgrs_band} E{round(self.easting)} {ns}{round(self.northing)}"


def mgrs_band(lat: Number) -> str:
    la = float(lat)
    if not (-80.0 <= la <= 84.0):
        raise ValueError("latitude fora da cobertura MGRS (-80..84)")
    if la >= 72.0:
        return _MGRS_BANDS[-1]
    idx = int(math.floor((la + 80.0) / 8.0))
    return _MGRS_BANDS[min(idx, len(_MGRS_BANDS) - 1)]


def utm_zone(lat: Number, lon: Number) -> int:
    la, lo = float(lat), float(lon)
    z = int(math.floor((lo + 180.0) / 6.0)) + 1
    z = min(max(z, 1), 60)
    if 56.0 <= la < 64.0 and 3.0 <= lo < 12.0:
        z = 32
    if 72.0 <= la < 84.0:
        if 0.0 <= lo < 9.0:
            z = 31
        elif 9.0 <= lo < 21.0:
            z = 33
        elif 21.0 <= lo < 33.0:
            z = 35
        elif 33.0 <= lo < 42.0:
            z = 37
    return z


def latlon_to_utm(lat: Number, lon: Number, zone: int | None = None) -> UTM:
    la, lo = float(lat), float(lon)
    if not (-80.0 <= la <= 84.0 and -180.0 <= lo <= 180.0):
        raise ValueError("lat/lon fora da cobertura UTM")
    z = zone if zone is not None else utm_zone(la, lo)
    a, f = WGS84_A, WGS84_F
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    k0 = 0.9996
    lon0 = math.radians((z - 1) * 6 - 180 + 3)
    phi = math.radians(la)
    lam = math.radians(lo) - lon0
    n = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    t = math.tan(phi) ** 2
    c = ep2 * math.cos(phi) ** 2
    aa = math.cos(phi) * lam
    m = a * (
        (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * phi
        - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * phi)
        + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * phi)
        - (35 * e2**3 / 3072) * math.sin(6 * phi)
    )
    easting = k0 * n * (
        aa + (1 - t + c) * aa**3 / 6 + (5 - 18 * t + t**2 + 72 * c - 58 * ep2) * aa**5 / 120
    ) + 500000.0
    northing = k0 * (
        m + n * math.tan(phi) * (
            aa**2 / 2 + (5 - t + 9 * c + 4 * c**2) * aa**4 / 24
            + (61 - 58 * t + t**2 + 600 * c - 330 * ep2) * aa**6 / 720
        )
    )
    hemi: Hemisphere = "N"
    if la < 0:
        northing += 10000000.0
        hemi = "S"
    return UTM(z, hemi, mgrs_band(la), easting, northing)


def utm_to_latlon(zone: int, hemisphere: str, easting: Number, northing: Number) -> tuple[float, float]:
    h = hemisphere.strip().upper()
    if h not in ("N", "S"):
        raise ValueError("hemisphere deve ser 'N' ou 'S' (não use a banda MGRS)")
    if not 1 <= int(zone) <= 60:
        raise ValueError("zone deve estar entre 1 e 60")
    a, f = WGS84_A, WGS84_F
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    k0 = 0.9996
    x = float(easting) - 500000.0
    y = float(northing) - (10000000.0 if h == "S" else 0.0)
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    phi1 = (mu + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
            + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
            + (151 * e1**3 / 96) * math.sin(6 * mu)
            + (1097 * e1**4 / 512) * math.sin(8 * mu))
    c1 = ep2 * math.cos(phi1) ** 2
    t1 = math.tan(phi1) ** 2
    n1 = a / math.sqrt(1 - e2 * math.sin(phi1) ** 2)
    r1 = a * (1 - e2) / (1 - e2 * math.sin(phi1) ** 2) ** 1.5
    d = x / (n1 * k0)
    lat = phi1 - (n1 * math.tan(phi1) / r1) * (
        d**2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon0 = math.radians((int(zone) - 1) * 6 - 180 + 3)
    lon = lon0 + (
        d - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
    ) / math.cos(phi1)
    return math.degrees(lat), math.degrees(lon)


# ---------------------------------------------------------------- Geodésia
def vincenty_inverse(lat1: Number, lon1: Number, lat2: Number, lon2: Number) -> tuple[float, float, float]:
    """Retorna (distância_m, azimute_inicial_TN, azimute_final_TN) no elipsoide WGS84."""
    p1, l1, p2, l2 = (math.radians(float(v)) for v in (lat1, lon1, lat2, lon2))
    a, b, f = WGS84_A, WGS84_B, WGS84_F
    L = l2 - l1
    U1 = math.atan((1 - f) * math.tan(p1))
    U2 = math.atan((1 - f) * math.tan(p2))
    sU1, cU1, sU2, cU2 = math.sin(U1), math.cos(U1), math.sin(U2), math.cos(U2)
    lam = L
    sin_sigma = cos_sigma = sigma = sin_alpha = cos2_alpha = cos2_sigma_m = 0.0
    converged = False
    for _ in range(200):
        sl, cl = math.sin(lam), math.cos(lam)
        sin_sigma = math.sqrt((cU2 * sl) ** 2 + (cU1 * sU2 - sU1 * cU2 * cl) ** 2)
        if sin_sigma == 0:
            return 0.0, 0.0, 0.0
        cos_sigma = sU1 * sU2 + cU1 * cU2 * cl
        sigma = math.atan2(sin_sigma, cos_sigma)
        sin_alpha = cU1 * cU2 * sl / sin_sigma
        cos2_alpha = 1 - sin_alpha**2
        cos2_sigma_m = cos_sigma - 2 * sU1 * sU2 / cos2_alpha if cos2_alpha != 0 else 0.0
        C = f / 16 * cos2_alpha * (4 + f * (4 - 3 * cos2_alpha))
        lam_prev = lam
        lam = L + (1 - C) * f * sin_alpha * (
            sigma + C * sin_sigma * (cos2_sigma_m + C * cos_sigma * (-1 + 2 * cos2_sigma_m**2))
        )
        if abs(lam - lam_prev) < 1e-12:
            converged = True
            break
    if not converged:
        d = haversine_m(lat1, lon1, lat2, lon2)
        az = initial_bearing_spherical(lat1, lon1, lat2, lon2)
        return d, az, (az + 180.0) % 360.0
    u2 = cos2_alpha * (a**2 - b**2) / b**2
    A = 1 + u2 / 16384 * (4096 + u2 * (-768 + u2 * (320 - 175 * u2)))
    B = u2 / 1024 * (256 + u2 * (-128 + u2 * (74 - 47 * u2)))
    dsig = B * sin_sigma * (
        cos2_sigma_m + B / 4 * (
            cos_sigma * (-1 + 2 * cos2_sigma_m**2)
            - B / 6 * cos2_sigma_m * (-3 + 4 * sin_sigma**2) * (-3 + 4 * cos2_sigma_m**2)
        )
    )
    dist = b * A * (sigma - dsig)
    az1 = math.degrees(math.atan2(cU2 * math.sin(lam), cU1 * sU2 - sU1 * cU2 * math.cos(lam))) % 360.0
    az2 = math.degrees(math.atan2(cU1 * math.sin(lam), -sU1 * cU2 + cU1 * sU2 * math.cos(lam))) % 360.0
    return dist, az1, az2


def haversine_m(lat1, lon1, lat2, lon2, radius: float = EARTH_RADIUS_M) -> float:
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dp = p2 - p1
    dl = math.radians(float(lon2) - float(lon1))
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))


def initial_bearing_spherical(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(float(lat1)), math.radians(float(lat2))
    dl = math.radians(float(lon2) - float(lon1))
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def geodesic_distance_m(lat1, lon1, lat2, lon2) -> float:
    return vincenty_inverse(lat1, lon1, lat2, lon2)[0]


def azimuth_tn(lat1, lon1, lat2, lon2) -> float:
    """Azimute verdadeiro (0°=N, horário) de 1 para 2.

    Usa o rumo inicial esférico, que é o que o Radio Mobile Online informa como TN
    (enlace de calibração: 55.97°; o geodésico WGS84 daria ~56.11°).
    """
    return initial_bearing_spherical(lat1, lon1, lat2, lon2)


def destination_point(lat, lon, azimuth_deg: float, distance_m: float) -> tuple[float, float]:
    """Ponto a ``distance_m`` de (lat, lon) no azimute TN dado (esfera)."""
    d = distance_m / EARTH_RADIUS_M
    th = math.radians(azimuth_deg)
    p1 = math.radians(float(lat))
    l1 = math.radians(float(lon))
    p2 = math.asin(max(-1.0, min(1.0, math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(th))))
    l2 = l1 + math.atan2(math.sin(th) * math.sin(d) * math.cos(p1), math.cos(d) - math.sin(p1) * math.sin(p2))
    lon2 = (math.degrees(l2) + 540.0) % 360.0 - 180.0
    return math.degrees(p2), lon2


def tilt_deg(h_from_asl_m: float, h_to_asl_m: float, distance_m: float, k: float = K_FACTOR) -> float:
    """Ângulo de elevação (tilt) visto da ponta 'from' para a ponta 'to'.

    Alturas absolutas (solo + antena). Com Terra efetiva k, a outra ponta
    "desce" d²/(2·k·R): tilt = atan2(h_to − h_from − d²/(2·k·R), d).
    """
    if distance_m <= 0:
        return 0.0
    drop = distance_m**2 / (2.0 * k * EARTH_RADIUS_M)
    return math.degrees(math.atan2(h_to_asl_m - h_from_asl_m - drop, distance_m))


# ---------------------------------------------------------------- Parser multi-formato
import re as _re

_RE_QRA = _re.compile(r"^[A-Ra-r]{2}\d{2}(?:[A-Xa-x]{2}(?:\d{2})?)?$")
_RE_UTM_RMO = _re.compile(
    r"^(\d{1,2})\s*([C-HJ-NP-Xc-hj-np-x])\s+[Ee]?(\d+(?:[.,]\d+)?)\s+([NSns])(\d+(?:[.,]\d+)?)$"
)
_RE_UTM_STD = _re.compile(
    r"^(\d{1,2})\s*([C-HJ-NP-Xc-hj-np-x])\s+(\d+(?:[.,]\d+)?)\s+(\d+(?:[.,]\d+)?)$"
)
_RE_DMS_PART = _re.compile(
    r"""^(?:([NSEWOnselwo])\s*)?([+-])?\s*(\d{1,3})\s*[°ºd]\s*(\d{1,2})\s*['’m′]\s*(\d{1,2}(?:[.,]\d+)?)?\s*(?:["”s″])?\s*([NSEWOnselwo])?$"""
)
_RE_DMS_PLAIN_PAIR = _re.compile(
    r"""^(?:([NSns])\s+(\d{1,2})\s+(\d{1,2})\s+(\d{1,2}(?:[.,]\d+)?)\s+([EWOewoLl])\s+(\d{1,3})\s+(\d{1,2})\s+(\d{1,2}(?:[.,]\d+)?)|(\d{1,2})\s+(\d{1,2})\s+(\d{1,2}(?:[.,]\d+)?)\s+([NSns])\s+(\d{1,3})\s+(\d{1,2})\s+(\d{1,2}(?:[.,]\d+)?)\s+([EWOewoLl]))$"""
)
_RE_DEC_PART = _re.compile(r"^([+-]?\d{1,3}(?:\.\d+)?)\s*([NSEWOnselwo])?$")


def _format_all_coords(lat: float, lon: float, input_format: str) -> dict:
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError("lat/lon fora do intervalo válido")
    dms_lat = decimal_to_dms(lat, "lat")
    dms_lon = decimal_to_dms(lon, "lon")
    qra6 = latlon_to_qra(lat, lon, 6)
    qra8 = latlon_to_qra(lat, lon, 8)
    utm_dict = None
    if -80.0 <= lat <= 84.0:
        u = latlon_to_utm(lat, lon)
        utm_dict = {
            "zone": u.zone,
            "hemisphere": u.hemisphere,
            "mgrs_band": u.mgrs_band,
            "easting": round(u.easting, 2),
            "northing": round(u.northing, 2),
            "formatted": str(u),
        }
    return {
        "input_format": input_format,
        "lat": round(lat, 8),
        "lon": round(lon, 8),
        "dms": {
            "lat": str(dms_lat),
            "lon": str(dms_lon),
            "formatted": f"{dms_lat}, {dms_lon}",
        },
        "qra": {
            "qra6": qra6,
            "qra8": qra8,
        },
        "utm": utm_dict,
    }


def _parse_dms_token(tok: str, expected_axis: str) -> float:
    m = _RE_DMS_PART.match(tok.strip())
    if not m:
        raise ValueError(f"DMS inválido: {tok}")
    hemi_pre, sign_str, deg_s, min_s, sec_s, hemi_post = m.groups()
    if hemi_pre and hemi_post:
        raise ValueError(f"hemisfério duplicado em DMS: {tok}")
    hemi = hemi_pre or hemi_post
    deg = int(deg_s)
    minutes = int(min_s)
    seconds = float((sec_s or "0").replace(",", "."))
    if minutes >= 60 or seconds >= 60:
        raise ValueError("minutos/segundos fora do intervalo")
    if expected_axis == "lat" and deg > 90:
        raise ValueError("graus de latitude fora do intervalo")
    if expected_axis == "lon" and deg > 180:
        raise ValueError("graus de longitude fora do intervalo")
    sign = -1 if sign_str == "-" else None
    if hemi:
        h = hemi.upper()
        if expected_axis == "lat" and h not in ("N", "S"):
            raise ValueError(f"hemisfério incompatível com latitude: {h}")
        if expected_axis == "lon" and h not in ("E", "W", "O", "L"):
            raise ValueError(f"hemisfério incompatível com longitude: {h}")
    return dms_to_decimal(deg, minutes, seconds, hemisphere=hemi, sign=sign)


def parse_coordinate(q: str) -> dict:
    """Interpreta coordenada em Decimal, DMS, QRA (Maidenhead) ou UTM (WGS84).

    Devolve dicionário com os 4 formatos padronizados; levanta ValueError se inválido.
    """
    raw = (q or "").strip()
    if not raw:
        raise ValueError("coordenada vazia")

    # 1) QRA / Maidenhead
    if _RE_QRA.match(raw):
        lat, lon = qra_to_latlon(raw)
        return _format_all_coords(lat, lon, "qra")

    # 2) UTM formato Radio Mobile Online: "22J E750352 S6944808"
    m = _RE_UTM_RMO.match(raw)
    if m:
        zone_s, _band, e_s, hemi_s, n_s = m.groups()
        lat, lon = utm_to_latlon(int(zone_s), hemi_s.upper(), float(e_s.replace(",", ".")), float(n_s.replace(",", ".")))
        return _format_all_coords(lat, lon, "utm")

    # 3) UTM padrão: "22S 750352 6944808" ou "22J 750352 6944808"
    m = _RE_UTM_STD.match(raw)
    if m:
        zone_s, letter, e_s, n_s = m.groups()
        ch = letter.upper()
        if ch in ("N", "S"):
            hemi = ch
        else:
            hemi = "S" if ch < "N" else "N"
        lat, lon = utm_to_latlon(int(zone_s), hemi, float(e_s.replace(",", ".")), float(n_s.replace(",", ".")))
        return _format_all_coords(lat, lon, "utm")

    # 4) DMS com símbolos (aceita hemisfério antes ou depois do grau — N1, NB5)
    if any(sym in raw for sym in ("°", "º", "'", "’", "′")):
        if "," in raw and not _re.search(r"\d,\d", raw):
            parts = [p.strip() for p in raw.split(",", 1)]
        elif ";" in raw:
            parts = [p.strip() for p in raw.split(";", 1)]
        else:
            # separa antes do segundo token com hemisfério prefixado ou após aspas/hemisfério da latitude
            m2 = _re.match(
                r"""^([NSns]\s+\d{1,3}\s*[°ºd].+?)\s+([EWOewoLl]\s+\d{1,3}\s*[°ºd].+)$""",
                raw,
            ) or _re.match(r"""^(.+?(?:["”″]\s*[NSns]?|[NSns]))\s+(.+)$""", raw)
            if not m2:
                raise ValueError(f"formato DMS não reconhecido: {raw}")
            parts = [m2.group(1).strip(), m2.group(2).strip()]
        if len(parts) != 2:
            raise ValueError(f"formato DMS inválido: {raw}")
        lat = _parse_dms_token(parts[0], "lat")
        lon = _parse_dms_token(parts[1], "lon")
        return _format_all_coords(lat, lon, "dms")

    # 4b) DMS sem símbolos separado por espaços (NB5):
    # "27 35 51.2 S 48 27 49.0 W" ou "S 27 35 51.2 W 48 27 49.0"
    m_plain = _RE_DMS_PLAIN_PAIR.match(raw)
    if m_plain:
        g = m_plain.groups()
        if g[0] is not None:
            lat_h, lat_d, lat_m, lat_s, lon_h, lon_d, lon_m, lon_s = g[0:8]
        else:
            lat_d, lat_m, lat_s, lat_h, lon_d, lon_m, lon_s, lon_h = g[8:16]
        ld, lm, ls = int(lat_d), int(lat_m), float(lat_s.replace(",", "."))
        od, om, os_ = int(lon_d), int(lon_m), float(lon_s.replace(",", "."))
        if lm >= 60 or ls >= 60 or om >= 60 or os_ >= 60:
            raise ValueError("minutos/segundos fora do intervalo")
        lat = dms_to_decimal(ld, lm, ls, hemisphere=lat_h)
        lon = dms_to_decimal(od, om, os_, hemisphere=lon_h)
        return _format_all_coords(lat, lon, "dms")

    # 5) Decimal: "lat, lon" ou "lat; lon" ou "lat lon"
    if ";" in raw:
        parts = [p.strip().replace(",", ".") for p in raw.split(";")]
    elif "," in raw:
        parts = [p.strip() for p in raw.split(",")]
    else:
        parts = raw.split()
        # caso "27.5 S 48.4 W" (4 tokens)
        if len(parts) == 4 and parts[1].isalpha() and parts[3].isalpha():
            parts = [f"{parts[0]} {parts[1]}", f"{parts[2]} {parts[3]}"]
    if len(parts) != 2:
        raise ValueError(f"formato de coordenada não reconhecido: {raw}")

    m_lat = _RE_DEC_PART.match(parts[0])
    m_lon = _RE_DEC_PART.match(parts[1])
    if not m_lat or not m_lon:
        raise ValueError(f"coordenada decimal inválida: {raw}")
    lat = float(m_lat.group(1))
    lon = float(m_lon.group(1))
    if m_lat.group(2):
        h = m_lat.group(2).upper()
        if h == "S":
            lat = -abs(lat)
        elif h == "N":
            lat = abs(lat)
        else:
            raise ValueError(f"hemisfério inválido para latitude: {h}")
    if m_lon.group(2):
        h = m_lon.group(2).upper()
        if h in ("W", "O"):
            lon = -abs(lon)
        elif h in ("E", "L"):
            lon = abs(lon)
        else:
            raise ValueError(f"hemisfério inválido para longitude: {h}")
    return _format_all_coords(lat, lon, "decimal")
