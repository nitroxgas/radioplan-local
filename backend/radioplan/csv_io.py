"""Importação e exportação de CSV de sites do RadioPlan Local (Marco 2).

Formatos suportados:
- rmo_semicolon: Export do Radio Mobile Online (delimitador ';', sem cabeçalho,
  8-10 colunas: nome;lat;lon;zoom;elev_m;descricao;grupo;qra;utm;''). Aceita vírgula
  decimal PT-BR em lat/lon/elev quando o delimitador é ';'.
- rmo_comma: Import do Radio Mobile Online (delimitador ',', sem cabeçalho:
  Nome,Latitude,Longitude).
- extended: CSV com cabeçalho (nome,lat,lon,elevacao_m,grupo,descricao).
"""
from __future__ import annotations

import csv
import io
from typing import Any, Literal

from .coords import latlon_to_qra, latlon_to_utm

CsvFormat = Literal["rmo_semicolon", "rmo_comma", "extended"]


def decode_csv_bytes(raw: bytes) -> str:
    """Decodifica CSV tentando UTF-8 (com BOM) e caindo para latin-1."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _parse_float(raw: str, allow_comma_decimal: bool = False) -> float:
    s = raw.strip()
    if allow_comma_decimal:
        s = s.replace(",", ".")
    return float(s)


def detect_csv_format(text: str) -> CsvFormat:
    """Auto-detecta o formato pela primeira linha não vazia."""
    first = ""
    for line in text.splitlines():
        if line.strip():
            first = line.strip()
            break
    if not first:
        raise ValueError("CSV vazio")

    if ";" in first:
        cols_semi = next(csv.reader([first], delimiter=";"))
        norm_hdr = {c.strip().lower() for c in cols_semi}
        if (norm_hdr & {"nome", "name"}) and (norm_hdr & {"lat", "latitude"}):
            return "extended"
        if len(cols_semi) >= 8:
            return "rmo_semicolon"

    cols_comma = next(csv.reader([first], delimiter=","))
    norm_hdr = {c.strip().lower() for c in cols_comma}
    if (norm_hdr & {"nome", "name"}) and (norm_hdr & {"lat", "latitude"}):
        return "extended"
    if len(cols_comma) >= 3:
        try:
            float(cols_comma[1].strip())
            float(cols_comma[2].strip())
            return "rmo_comma"
        except ValueError:
            pass

    if ";" in first:
        cols_semi = next(csv.reader([first], delimiter=";"))
        if len(cols_semi) >= 3:
            return "rmo_semicolon"

    raise ValueError("formato de CSV não reconhecido")


def _validate_latlon(lat: float, lon: float) -> None:
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"latitude fora de [-90, 90]: {lat}")
    if not (-180.0 <= lon <= 180.0):
        raise ValueError(f"longitude fora de [-180, 180]: {lon}")


def parse_sites_csv(
    text: str,
    fmt: CsvFormat | None = None,
) -> tuple[CsvFormat, list[dict[str, Any]], list[dict[str, Any]]]:
    """Lê sites de texto CSV, reportando erros por linha sem abortar linhas válidas."""
    detected = fmt or detect_csv_format(text)
    valid: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    lines = text.splitlines()
    if detected == "extended":
        first_non_empty = next((l for l in lines if l.strip()), "")
        delim = ";" if (";" in first_non_empty and "," not in first_non_empty) else ","
        allow_comma = delim == ";"
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        header: list[str] | None = None
        for lineno, row in enumerate(reader, start=1):
            if not any(cell.strip() for cell in row):
                continue
            if header is None:
                header = [c.strip().lower() for c in row]
                continue
            rec = {header[i]: (row[i].strip() if i < len(row) else "") for i in range(len(header))}
            try:
                name = rec.get("nome") or rec.get("name") or ""
                if not name:
                    raise ValueError("nome vazio")
                lat_s = rec.get("lat") or rec.get("latitude") or ""
                lon_s = rec.get("lon") or rec.get("lng") or rec.get("longitude") or ""
                lat = _parse_float(lat_s, allow_comma)
                lon = _parse_float(lon_s, allow_comma)
                _validate_latlon(lat, lon)
                elev_s = rec.get("elevacao_m") or rec.get("elevation_m") or rec.get("elev_m") or ""
                elev = _parse_float(elev_s, allow_comma) if elev_s else None
                zoom_s = rec.get("zoom") or ""
                zoom = int(float(zoom_s.replace(",", "."))) if zoom_s else 15
                valid.append({
                    "name": name,
                    "lat": lat,
                    "lon": lon,
                    "elevation_m": elev,
                    "group_name": rec.get("grupo") or rec.get("group") or rec.get("group_name") or "",
                    "description": rec.get("descricao") or rec.get("description") or "",
                    "zoom": zoom,
                })
            except Exception as exc:
                errors.append({"line": lineno, "error": str(exc)})
        return detected, valid, errors

    if detected == "rmo_semicolon":
        reader = csv.reader(io.StringIO(text), delimiter=";")
        for lineno, row in enumerate(reader, start=1):
            if not any(cell.strip() for cell in row):
                continue
            try:
                if len(row) < 3:
                    raise ValueError("menos de 3 colunas")
                name = row[0].strip()
                if not name:
                    raise ValueError("nome vazio")
                lat = _parse_float(row[1], allow_comma_decimal=True)
                lon = _parse_float(row[2], allow_comma_decimal=True)
                _validate_latlon(lat, lon)
                zoom = int(float(row[3].strip().replace(",", "."))) if len(row) > 3 and row[3].strip() else 15
                elev = (
                    _parse_float(row[4], allow_comma_decimal=True)
                    if len(row) > 4 and row[4].strip()
                    else None
                )
                desc = row[5].strip() if len(row) > 5 else ""
                group = row[6].strip() if len(row) > 6 else ""
                valid.append({
                    "name": name,
                    "lat": lat,
                    "lon": lon,
                    "elevation_m": elev,
                    "group_name": group,
                    "description": desc,
                    "zoom": zoom,
                })
            except Exception as exc:
                errors.append({"line": lineno, "error": str(exc)})
        return detected, valid, errors

    reader = csv.reader(io.StringIO(text), delimiter=",")
    for lineno, row in enumerate(reader, start=1):
        if not any(cell.strip() for cell in row):
            continue
        try:
            if len(row) < 3:
                raise ValueError("menos de 3 colunas")
            name = row[0].strip()
            if not name:
                raise ValueError("nome vazio")
            lat = _parse_float(row[1], allow_comma_decimal=False)
            lon = _parse_float(row[2], allow_comma_decimal=False)
            _validate_latlon(lat, lon)
            valid.append({
                "name": name,
                "lat": lat,
                "lon": lon,
                "elevation_m": None,
                "group_name": "",
                "description": "",
                "zoom": 15,
            })
        except Exception as exc:
            errors.append({"line": lineno, "error": str(exc)})
    return detected, valid, errors


def export_sites_csv(sites: list[dict[str, Any]], fmt: CsvFormat = "extended") -> str:
    """Exporta lista de sites para CSV em um dos 3 formatos suportados."""
    buf = io.StringIO()
    if fmt == "extended":
        writer = csv.writer(buf, delimiter=",", lineterminator="\n")
        writer.writerow(["nome", "lat", "lon", "elevacao_m", "grupo", "descricao"])
        for s in sites:
            elev = "" if s.get("elevation_m") is None else f"{float(s['elevation_m']):.2f}"
            writer.writerow([
                s["name"],
                f"{float(s['lat']):.8f}",
                f"{float(s['lon']):.8f}",
                elev,
                s.get("group_name") or "",
                s.get("description") or "",
            ])
        return buf.getvalue()

    if fmt == "rmo_comma":
        writer = csv.writer(buf, delimiter=",", lineterminator="\n")
        for s in sites:
            writer.writerow([
                s["name"],
                f"{float(s['lat']):.8f}",
                f"{float(s['lon']):.8f}",
            ])
        return buf.getvalue()

    if fmt == "rmo_semicolon":
        writer = csv.writer(buf, delimiter=";", lineterminator="\n")
        for s in sites:
            lat = float(s["lat"])
            lon = float(s["lon"])
            elev = "" if s.get("elevation_m") is None else f"{float(s['elevation_m']):.2f}"
            qra = latlon_to_qra(lat, lon, 6)
            utm_s = str(latlon_to_utm(lat, lon)) if -80.0 <= lat <= 84.0 else ""
            writer.writerow([
                s["name"],
                f"{lat:.8f}",
                f"{lon:.8f}",
                int(s.get("zoom", 15)),
                elev,
                s.get("description") or "",
                s.get("group_name") or "",
                qra,
                utm_s,
                "''",
            ])
        return buf.getvalue()

    raise ValueError(f"formato de exportação inválido: {fmt}")
