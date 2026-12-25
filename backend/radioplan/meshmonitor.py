"""Integração MeshMonitor REST API v1 -> Sites do RadioPlan Local (Marco 8)."""
from __future__ import annotations

import logging
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .db import Database
from .dem import DemClient, DemError

logger = logging.getLogger("radioplan.meshmonitor")

SOURCE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
TOKEN_PREFIX = "mm_v1_"
TOKEN_REDACT_RE = re.compile(r"mm_v1_[A-Za-z0-9_-]+")

# Enum meshtastic.Config.DeviceConfig.Role (Yeraze/meshmonitor src/constants/index.ts)
DEVICE_ROLES: dict[int, str] = {
    0: "CLIENT",
    1: "CLIENT_MUTE",
    2: "ROUTER",
    3: "ROUTER_CLIENT",
    4: "REPEATER",
    5: "TRACKER",
    6: "SENSOR",
    7: "TAK",
    8: "CLIENT_HIDDEN",
    9: "LOST_AND_FOUND",
    10: "TAK_TRACKER",
    11: "ROUTER_LATE",
    12: "CLIENT_BASE",
}
_ROLE_NAME_SET = set(DEVICE_ROLES.values())

# Papéis Meshtastic de infraestrutura / instalação fixa.
# ROUTER: torre/morro; ROUTER_LATE: cobertura complementar; ROUTER_CLIENT e
# REPEATER: papéis de infraestrutura (hoje depreciados); CLIENT_BASE: base de
# telhado/sótão; SENSOR: nó tipicamente estacionário.
# CLIENT / CLIENT_MUTE / TRACKER etc. podem ser móveis — a flag `mobile` do
# MeshMonitor (deslocamento >100 m no histórico GPS) continua valendo para eles.
INFRASTRUCTURE_ROLES = frozenset({
    "ROUTER",
    "ROUTER_LATE",
    "ROUTER_CLIENT",
    "REPEATER",
    "CLIENT_BASE",
    "SENSOR",
})

# Enum HardwareModel (Yeraze/meshmonitor src/utils/hardwareModel.ts)
HARDWARE_MODELS: dict[int, str] = {
    0: "UNSET", 1: "TLORA_V2", 2: "TLORA_V1", 3: "TLORA_V2_1_1P6", 4: "TBEAM",
    5: "HELTEC_V2_0", 6: "TBEAM_V0P7", 7: "T_ECHO", 8: "TLORA_V1_1P3", 9: "RAK4631",
    10: "HELTEC_V2_1", 11: "HELTEC_V1", 12: "LILYGO_TBEAM_S3_CORE", 13: "RAK11200",
    14: "NANO_G1", 15: "TLORA_V2_1_1P8", 16: "TLORA_T3_S3", 17: "NANO_G1_EXPLORER",
    18: "NANO_G2_ULTRA", 19: "LORA_TYPE", 20: "WIPHONE", 21: "WIO_WM1110",
    22: "RAK2560", 23: "HELTEC_HRU_3601", 24: "HELTEC_WIRELESS_BRIDGE", 25: "STATION_G1",
    26: "RAK11310", 27: "SENSELORA_RP2040", 28: "SENSELORA_S3", 29: "CANARYONE",
    30: "RP2040_LORA", 31: "STATION_G2", 32: "LORA_RELAY_V1", 33: "T_ECHO_PLUS",
    34: "PPR", 35: "GENIEBLOCKS", 36: "NRF52_UNKNOWN", 37: "PORTDUINO",
    38: "ANDROID_SIM", 39: "DIY_V1", 40: "NRF52840_PCA10059", 41: "DR_DEV",
    42: "M5STACK", 43: "HELTEC_V3", 44: "HELTEC_WSL_V3", 45: "BETAFPV_2400_TX",
    46: "BETAFPV_900_NANO_TX", 47: "RPI_PICO", 48: "HELTEC_WIRELESS_TRACKER",
    49: "HELTEC_WIRELESS_PAPER", 50: "T_DECK", 51: "T_WATCH_S3", 52: "PICOMPUTER_S3",
    53: "HELTEC_HT62", 54: "EBYTE_ESP32_S3", 55: "ESP32_S3_PICO", 56: "CHATTER_2",
    57: "HELTEC_WIRELESS_PAPER_V1_0", 58: "HELTEC_WIRELESS_TRACKER_V1_0", 59: "UNPHONE",
    60: "TD_LORAC", 61: "CDEBYTE_EORA_S3", 62: "TWC_MESH_V4", 63: "NRF52_PROMICRO_DIY",
    64: "RADIOMASTER_900_BANDIT_NANO", 65: "HELTEC_CAPSULE_SENSOR_V3",
    66: "HELTEC_VISION_MASTER_T190", 67: "HELTEC_VISION_MASTER_E213",
    68: "HELTEC_VISION_MASTER_E290", 69: "HELTEC_MESH_NODE_T114",
    70: "SENSECAP_INDICATOR", 71: "TRACKER_T1000_E", 72: "RAK3172", 73: "WIO_E5",
    74: "RADIOMASTER_900_BANDIT", 75: "ME25LS01_4Y10TD", 76: "RP2040_FEATHER_RFM95",
    77: "M5STACK_COREBASIC", 78: "M5STACK_CORE2", 79: "RPI_PICO2", 80: "M5STACK_CORES3",
    81: "SEEED_XIAO_S3", 82: "MS24SF1", 83: "TLORA_C6", 84: "WISMESH_TAP",
    85: "ROUTASTIC", 86: "MESH_TAB", 87: "MESHLINK", 88: "XIAO_NRF52_KIT",
    89: "THINKNODE_M1", 90: "THINKNODE_M2", 91: "T_ETH_ELITE", 92: "HELTEC_SENSOR_HUB",
    93: "MUZI_BASE", 94: "HELTEC_MESH_POCKET", 95: "SEEED_SOLAR_NODE",
    96: "NOMADSTAR_METEOR_PRO", 97: "CROWPANEL", 98: "LINK_32",
    99: "SEEED_WIO_TRACKER_L1", 100: "SEEED_WIO_TRACKER_L1_EINK", 101: "MUZI_R1_NEO",
    102: "T_DECK_PRO", 103: "T_LORA_PAGER", 104: "M5STACK_RESERVED", 105: "WISMESH_TAG",
    106: "RAK3312", 107: "THINKNODE_M5", 108: "HELTEC_MESH_SOLAR", 109: "T_ECHO_LITE",
    110: "HELTEC_V4", 111: "M5STACK_C6L", 112: "M5STACK_CARDPUTER_ADV",
    113: "HELTEC_WIRELESS_TRACKER_V2", 114: "T_WATCH_ULTRA", 115: "THINKNODE_M3",
    116: "WISMESH_TAP_V2", 117: "RAK3401", 118: "RAK6421", 119: "THINKNODE_M4",
    120: "THINKNODE_M6", 121: "MESHSTICK_1262", 122: "TBEAM_1_WATT",
    123: "T5_S3_EPAPER_PRO", 124: "TBEAM_BPF", 125: "MINI_EPAPER_S3",
    126: "TDISPLAY_S3_PRO", 127: "HELTEC_MESH_NODE_T096", 128: "MESH_TRACKER_X1",
    129: "THINKNODE_M7", 130: "THINKNODE_M8", 131: "THINKNODE_M9", 132: "HELTEC_V4_R8",
    133: "HELTEC_MESH_NODE_T1", 134: "STATION_G3", 135: "T_IMPULSE_PLUS",
    136: "T_ECHO_CARD", 137: "SEEED_WIO_TRACKER_L2", 138: "CROWPANEL_P4",
    139: "HELTEC_MESH_TOWER_V2", 140: "MESHNOLOGY_W10", 141: "HELTEC_RC32",
    142: "HELTEC_RC52", 143: "HELTEC_RCC6", 144: "SEEED_WIO_TRACKER_L1_PRO_1W",
    145: "MESHNOLOGY_W12", 146: "MESHPAGER_X2", 147: "T_CONNECT_PRO",
    148: "AXIOMETA_GENESIS_MINI", 149: "MAKERFABS_NOMAD_TERMINAL", 150: "THINKNODE_MX",
    151: "NODARA", 152: "HELTEC_MESH_POCKET_V2", 153: "MESHNOLOGY_W15",
    154: "M5STACK_SOLAR_NODE", 255: "PRIVATE_HW",
}


class MeshMonitorError(RuntimeError):
    """Erro sanitizado (PT-BR, sem vazar token) da integração MeshMonitor."""

    def __init__(self, message: str, *, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class MeshMonitorBusyError(RuntimeError):
    """Já existe uma sincronização em andamento (HTTP 409)."""


def redact_tokens(text: str, extra_secret: str | None = None) -> str:
    out = TOKEN_REDACT_RE.sub("mm_v1_***", text)
    if extra_secret and len(extra_secret) >= 6:
        out = out.replace(extra_secret, "mm_v1_***")
    return out


class TokenRedactingFilter(logging.Filter):
    """Garante que nenhum token mm_v1_... vaze em logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_tokens(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_tokens(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (redact_tokens(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True


logger.addFilter(TokenRedactingFilter())


# ------------------------------------------------------------ Validações (R2)
def validate_source_id(source_id: str) -> str:
    s = (source_id or "").strip()
    if not s or not SOURCE_ID_RE.fullmatch(s):
        raise ValueError("source_id inválido: use apenas letras, números, '.', '_' ou '-'.")
    return s


def validate_base_url(base_url: str) -> str:
    raw = (base_url or "").strip().rstrip("/")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL base inválida: informe http:// ou https:// com host.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URL base não pode conter credenciais embutidas (user:pass@).")
    return raw


def validate_token(raw_token: str) -> str:
    if raw_token is None:
        raise ValueError("Token não informado.")
    # R2: rejeitar \r/\n em qualquer posição (zero header injection) e whitespace interno
    if "\r" in raw_token or "\n" in raw_token:
        raise ValueError("Token inválido: não pode conter quebras de linha.")
    tok = raw_token.strip()
    if not tok or any(ch.isspace() for ch in tok):
        raise ValueError("Token inválido: não pode conter espaços em branco.")
    if not tok.startswith(TOKEN_PREFIX) or len(tok) < len(TOKEN_PREFIX) + 4:
        raise ValueError("Token inválido: deve começar com 'mm_v1_' e ter conteúdo válido.")
    return tok


def normalize_role(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return "UNKNOWN"
    if isinstance(raw, int):
        return DEVICE_ROLES.get(raw, f"ROLE_{raw}")
    s = str(raw).strip()
    if not s:
        return "UNKNOWN"
    if s.isdigit():
        n = int(s)
        return DEVICE_ROLES.get(n, f"ROLE_{n}")
    canon = re.sub(r"[\s-]+", "_", s.upper())
    if canon in _ROLE_NAME_SET:
        return canon
    return canon


def is_infrastructure_role(raw: Any) -> bool:
    """True para papéis Meshtastic de infraestrutura/instalação fixa."""
    return normalize_role(raw) in INFRASTRUCTURE_ROLES


def has_usable_position_override(node: dict[str, Any]) -> bool:
    """Override de posição no MeshMonitor indica sítio fixo definido pelo operador."""
    if not _is_truthy(node.get("positionOverrideEnabled")):
        return False
    lat = _to_float(node.get("latitudeOverride"))
    lon = _to_float(node.get("longitudeOverride"))
    return lat is not None and lon is not None


def should_skip_as_mobile(
    node: dict[str, Any],
    role: str,
    *,
    skip_mobile: bool,
    force_included: bool = False,
) -> bool:
    """Decide se o nó deve ser pulado pelo filtro 'Pular nós móveis'.

    A flag `mobile` do MeshMonitor NÃO é o papel Meshtastic: ela sobe quando o
    histórico GPS recente se desloca mais de 100 m (jitter, realocação, etc.).
    Papéis de infraestrutura e nós com override de posição não são pulados.
    Inclusão forçada também ignora este filtro.
    """
    if not skip_mobile or force_included:
        return False
    if not _is_truthy(node.get("mobile")):
        return False
    if is_infrastructure_role(role):
        return False
    if has_usable_position_override(node):
        return False
    return True


def validate_node_id(node_id: str) -> str:
    s = (node_id or "").strip()
    if not s or len(s) > 64:
        raise ValueError("node_id inválido.")
    if not re.fullmatch(r"^[A-Za-z0-9._:!-]+$", s):
        raise ValueError("node_id inválido: use apenas letras, números e '.', '_', ':', '!' ou '-'.")
    return s


def normalize_hw_model(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return "—"
    if isinstance(raw, int):
        return HARDWARE_MODELS.get(raw, f"HW_{raw}")
    s = str(raw).strip()
    if not s:
        return "—"
    if s.isdigit():
        n = int(s)
        return HARDWARE_MODELS.get(n, f"HW_{n}")
    return re.sub(r"[\s-]+", "_", s.upper())


def _is_truthy(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in ("1", "true", "yes", "sim")
    return False


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------ Token Store (D-9)
class TokenStore:
    """Gerencia token Bearer fora do SQLite: env RADIOPLAN_MESHMONITOR_TOKEN > arquivo 0600."""

    ENV_VAR = "RADIOPLAN_MESHMONITOR_TOKEN"

    def __init__(self, secrets_dir: Path | str):
        self.secrets_dir = Path(secrets_dir)
        self.token_path = self.secrets_dir / "meshmonitor.token"

    def _read_env(self) -> str | None:
        val = (os.environ.get(self.ENV_VAR) or "").strip()
        return val or None

    def _read_file(self) -> str | None:
        if not self.token_path.is_file():
            return None
        try:
            val = self.token_path.read_text(encoding="utf-8").strip()
            return val or None
        except OSError:
            return None

    def get_token(self) -> tuple[str | None, str]:
        env_tok = self._read_env()
        if env_tok:
            return env_tok, "env"
        file_tok = self._read_file()
        if file_tok:
            return file_tok, "file"
        return None, "none"

    @staticmethod
    def mask_token(token: str | None) -> str | None:
        if not token:
            return None
        tail = token[-4:] if len(token) >= 4 else ""
        return f"••••{tail}"

    def status(self) -> dict[str, Any]:
        tok, source = self.get_token()
        return {
            "has_token": bool(tok),
            "token_source": source,
            "token_mask": self.mask_token(tok),
        }

    def save_token(self, raw_token: str) -> dict[str, Any]:
        tok = validate_token(raw_token)
        self.secrets_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.secrets_dir, 0o700)
        except OSError:
            pass
        tmp_path = self.secrets_dir / f".meshmonitor.token.tmp_{uuid.uuid4().hex}"
        fd = os.open(str(tmp_path), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(tok + "\n")
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, self.token_path)
        try:
            os.chmod(self.token_path, 0o600)
        except OSError:
            pass
        st = self.status()
        if st["token_source"] == "env":
            st["warning"] = (
                "Token salvo no arquivo, mas a variável de ambiente RADIOPLAN_MESHMONITOR_TOKEN tem precedência."
            )
        return st

    def delete_token(self) -> dict[str, Any]:
        try:
            self.token_path.unlink(missing_ok=True)
        except OSError:
            pass
        return self.status()


# ------------------------------------------------------------ Cliente HTTP REST v1
class MeshMonitorClient:
    """Cliente somente leitura para Yeraze/meshmonitor REST API v1."""

    MAX_PAGES = 50

    def _headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

    def _handle_response_error(self, resp: httpx.Response, token: str) -> None:
        code = resp.status_code
        if code == 401:
            raise MeshMonitorError("Token inválido ou revogado (HTTP 401).", status_code=502)
        if code == 403:
            raise MeshMonitorError(
                "Token sem permissão nodes:read nesta source (HTTP 403).", status_code=502
            )
        if code == 404:
            raise MeshMonitorError(
                "Source não encontrada ou URL incorreta no MeshMonitor (HTTP 404).", status_code=502
            )
        if 300 <= code < 400:
            raise MeshMonitorError(
                f"Redirecionamento inesperado ({code}) recusado por segurança.", status_code=502
            )
        if code >= 500:
            raise MeshMonitorError(f"Erro interno do MeshMonitor (HTTP {code}).", status_code=502)
        if code >= 400:
            msg = ""
            try:
                body = resp.json()
                if isinstance(body, dict) and body.get("message"):
                    msg = f": {redact_tokens(str(body['message']), token)}"
            except Exception:
                pass
            raise MeshMonitorError(f"Erro do MeshMonitor (HTTP {code}){msg}", status_code=502)

    @staticmethod
    def _extract_list(payload: Any, token: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)], {}
        if isinstance(payload, dict):
            if payload.get("success") is False:
                msg = redact_tokens(str(payload.get("message") or payload.get("error") or "erro"), token)
                raise MeshMonitorError(f"MeshMonitor retornou erro: {msg}", status_code=502)
            for key in ("data", "nodes"):
                if isinstance(payload.get(key), list):
                    return [x for x in payload[key] if isinstance(x, dict)], payload
        raise MeshMonitorError("Resposta inesperada do MeshMonitor (envelope inválido).", status_code=502)

    def fetch_nodes(
        self,
        *,
        base_url: str,
        source_id: str,
        token: str,
        active_only: bool = True,
        since_days: int = 7,
        timeout_s: float = 10.0,
    ) -> list[dict[str, Any]]:
        clean_url = validate_base_url(base_url)
        clean_source = validate_source_id(source_id)
        url = f"{clean_url}/api/v1/sources/{clean_source}/nodes"
        params: dict[str, Any] = {}
        if active_only:
            params["active"] = "true"
            params["sinceDays"] = int(since_days)

        timeout = httpx.Timeout(float(timeout_s), connect=min(5.0, float(timeout_s)))
        collected: list[dict[str, Any]] = []
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                offset = 0
                for _page in range(self.MAX_PAGES):
                    req_params = dict(params)
                    if offset > 0:
                        req_params["offset"] = offset
                    resp = client.get(url, headers=self._headers(token), params=req_params)
                    self._handle_response_error(resp, token)
                    try:
                        payload = resp.json()
                    except ValueError as exc:
                        raise MeshMonitorError("Resposta JSON inválida do MeshMonitor.", status_code=502) from exc
                    batch, meta = self._extract_list(payload, token)
                    collected.extend(batch)
                    total = _to_int(meta.get("total"))
                    limit = _to_int(meta.get("limit"))
                    if total is not None and limit and len(collected) < total and len(batch) > 0:
                        offset += len(batch)
                        continue
                    break
        except MeshMonitorError:
            raise
        except httpx.TimeoutException as exc:
            raise MeshMonitorError("Tempo esgotado ao conectar ao MeshMonitor.", status_code=504) from exc
        except httpx.HTTPError as exc:
            raise MeshMonitorError("Não foi possível conectar ao MeshMonitor.", status_code=502) from exc
        return collected

    def test_connection(
        self,
        *,
        base_url: str,
        source_id: str,
        token: str,
        active_only: bool = True,
        since_days: int = 7,
        timeout_s: float = 10.0,
    ) -> dict[str, Any]:
        clean_url = validate_base_url(base_url)
        clean_source = validate_source_id(source_id)
        sources_list: list[str] = []
        timeout = httpx.Timeout(float(timeout_s), connect=min(5.0, float(timeout_s)))
        try:
            with httpx.Client(timeout=timeout, follow_redirects=False) as client:
                r_src = client.get(f"{clean_url}/api/v1/sources", headers=self._headers(token))
                if r_src.status_code == 200:
                    try:
                        data = r_src.json()
                        items = data.get("data") if isinstance(data, dict) else data
                        if isinstance(items, list):
                            for it in items:
                                if isinstance(it, dict) and it.get("id"):
                                    sources_list.append(str(it["id"]))
                    except ValueError:
                        pass
        except httpx.HTTPError:
            pass
        nodes = self.fetch_nodes(
            base_url=clean_url,
            source_id=clean_source,
            token=token,
            active_only=active_only,
            since_days=since_days,
            timeout_s=timeout_s,
        )
        return {
            "ok": True,
            "source_id": clean_source,
            "node_count": len(nodes),
            "sources": sources_list,
        }


# ------------------------------------------------------------ Planejamento (Preview + Sync)
def _build_stable_description(
    node_id: str,
    role: str,
    hw_model: str,
    gps_alt_m: float | None,
) -> str:
    """R5: descrição estável SEM lastHeard (evita atualizações fantasmas)."""
    parts = [f"MeshMonitor nodeId={node_id}", f"role={role}", f"hw={hw_model}"]
    if gps_alt_m is not None:
        parts.append(f"altitude GPS={gps_alt_m:.0f} m (informativa)")
    return " · ".join(parts)


def _resolve_unique_name(
    base_name: str,
    node_id: str,
    taken_ci: set[str],
    own_current_name_ci: str | None = None,
) -> tuple[str, str | None]:
    """Resolve colisão de nome deterministicamente. Retorna (nome_final, nome_conflitante)."""
    clean = base_name.strip()[:200] or node_id
    low = clean.lower()
    if low not in taken_ci or (own_current_name_ci is not None and low == own_current_name_ci):
        taken_ci.add(low)
        return clean, None
    conflict = clean
    cand = f"{clean[:180]} ({node_id})"[:200]
    if cand.lower() not in taken_ci or (own_current_name_ci is not None and cand.lower() == own_current_name_ci):
        taken_ci.add(cand.lower())
        return cand, conflict
    idx = 2
    while True:
        cand = f"{clean[:170]} ({node_id}) #{idx}"[:200]
        if cand.lower() not in taken_ci or (own_current_name_ci is not None and cand.lower() == own_current_name_ci):
            taken_ci.add(cand.lower())
            return cand, conflict
        idx += 1


def plan_sync(
    db: Database,
    dem: DemClient,
    config: dict[str, Any],
    raw_nodes: list[dict[str, Any]],
    *,
    now_ts: float | None = None,
    fetch_dem: bool = True,
) -> dict[str, Any]:
    """Planeja sincronização (puro + consultas DEM fora da transação SQLite — R3)."""
    now_epoch = time.time() if now_ts is None else float(now_ts)
    source_id = str(config["source_id"])
    active_only = bool(config.get("active_only", True))
    since_days = int(config.get("since_days", 7))
    min_prec = int(config.get("min_precision_bits", 0))
    skip_mobile = bool(config.get("skip_mobile", False))
    skip_ignored = bool(config.get("skip_ignored", True))
    skip_hidden = bool(config.get("skip_hidden", True))
    skip_meshcore = bool(config.get("skip_meshcore", True))
    group_mode = str(config.get("group_mode", "single"))

    sites = db.list_sites()
    sites_by_id = {int(s["id"]): s for s in sites}
    taken_names_ci: set[str] = {s["name"].strip().lower() for s in sites}
    manual_names_by_ci: dict[str, str] = {s["name"].strip().lower(): s["name"] for s in sites}

    links = db.list_meshmonitor_links(source_id=source_id)
    links_by_node = {lk["node_id"]: lk for lk in links}
    linked_site_ids = {int(lk["site_id"]) for lk in links if lk.get("site_id") is not None}
    force_include_ids = {row["node_id"] for row in db.list_meshmonitor_force_include(source_id=source_id)}

    dem_cache: dict[tuple[float, float], float | None] = {}

    def _dem_elev(lat: float, lon: float) -> float | None:
        if not fetch_dem:
            return None
        key = (round(lat, 6), round(lon, 6))
        if key not in dem_cache:
            try:
                dem_cache[key] = round(float(dem.elevation(lat, lon)), 2)
            except DemError:
                dem_cache[key] = None
        return dem_cache[key]

    counts = {
        "new": 0,
        "updated": 0,
        "unchanged": 0,
        "ignored": 0,
        "protected": 0,
        "missing": 0,
    }
    items: list[dict[str, Any]] = []
    operations: list[dict[str, Any]] = []
    seen_node_ids: set[str] = set()

    for node in raw_nodes:
        raw_nid = node.get("nodeId")
        node_num = _to_int(node.get("nodeNum"))
        if raw_nid is None or not str(raw_nid).strip():
            if node_num is not None:
                node_id = f"!{node_num:08x}"
            else:
                counts["ignored"] += 1
                items.append({
                    "node_id": "?",
                    "name": "(sem id)",
                    "role": "UNKNOWN",
                    "hw_model": "—",
                    "action": "ignored",
                    "reason": "nó sem nodeId",
                    "diff": {},
                    "protected_fields": [],
                    "possible_match": None,
                    "warnings": [],
                    "force_included": False,
                })
                continue
        else:
            node_id = str(raw_nid).strip()

        if node_id in seen_node_ids:
            continue
        seen_node_ids.add(node_id)

        role = normalize_role(node.get("role"))
        hw_model = normalize_hw_model(node.get("hwModel"))
        long_name = str(node.get("longName") or "").strip()
        short_name = str(node.get("shortName") or "").strip()
        base_name = (long_name or short_name or node_id)[:200]
        last_heard = _to_int(node.get("lastHeard"))
        protocol = str(node.get("protocol") or "meshtastic").strip().lower()
        link = links_by_node.get(node_id)

        forced = node_id in force_include_ids
        warnings: list[str] = []
        if forced:
            warnings.append("inclusão forçada pelo usuário")

        # ---- Filtros em ordem fixa (§3.6) ----
        # Inclusão forçada ignora filtros de política (MeshCore, ignorado/oculto
        # no MeshMonitor, móvel, inatividade, precisão). Continua exigindo
        # coordenadas válidas para plotar o site. Site apagado no RadioPlan
        # permanece bloqueado até o usuário reabilitar o vínculo.
        ignore_reason: str | None = None
        if link and link.get("ignored"):
            ignore_reason = "ignorado no RadioPlan (site apagado pelo usuário)"
        elif not forced:
            if skip_meshcore and (protocol == "meshcore" or node_id.lower().startswith("mc:")):
                ignore_reason = "nó MeshCore (fora do escopo)"
            elif skip_ignored and _is_truthy(node.get("isIgnored")):
                ignore_reason = "marcado como ignorado no MeshMonitor"
            elif skip_hidden and _is_truthy(node.get("hideFromMap")):
                ignore_reason = "oculto do mapa no MeshMonitor"
            elif should_skip_as_mobile(node, role, skip_mobile=skip_mobile, force_included=False):
                ignore_reason = "nó móvel"
            elif skip_mobile and _is_truthy(node.get("mobile")) and is_infrastructure_role(role):
                warnings.append(
                    f"MeshMonitor marcou como móvel, mas o papel {role} é de infraestrutura; o nó foi incluído"
                )
            elif skip_mobile and _is_truthy(node.get("mobile")) and has_usable_position_override(node):
                warnings.append(
                    "MeshMonitor marcou como móvel, mas há override de posição fixa; o nó foi incluído"
                )

        ov_enabled = _is_truthy(node.get("positionOverrideEnabled"))
        ov_lat = _to_float(node.get("latitudeOverride"))
        ov_lon = _to_float(node.get("longitudeOverride"))
        ov_alt = _to_float(node.get("altitudeOverride"))
        if ov_enabled and ov_lat is not None and ov_lon is not None:
            lat, lon = ov_lat, ov_lon
            gps_alt = ov_alt if ov_alt is not None else _to_float(node.get("altitude"))
        else:
            if ov_enabled and (ov_lat is None or ov_lon is None):
                warnings.append("override privado não visível para este token")
            lat = _to_float(node.get("latitude"))
            lon = _to_float(node.get("longitude"))
            gps_alt = _to_float(node.get("altitude"))

        if ignore_reason is None:
            gps_suffix = (
                " — inclusão forçada ativa, mas o nó não pode ser plotado sem coordenadas válidas"
                if forced
                else ""
            )
            if lat is None or lon is None:
                ignore_reason = "sem posição GPS" + gps_suffix
            elif abs(lat) <= 1e-6 and abs(lon) <= 1e-6:
                ignore_reason = "posição (0,0) inválida" + gps_suffix
            elif lat < -90.0 or lat > 90.0 or lon < -180.0 or lon > 180.0:
                ignore_reason = "posição fora da faixa" + gps_suffix
            elif (
                not forced
                and active_only
                and last_heard is not None
                and (now_epoch - last_heard) > since_days * 86400
            ):
                ignore_reason = f"sem sinal há mais de {since_days} dias"
            elif not forced:
                prec_bits = _to_int(node.get("positionPrecisionBits"))
                if min_prec > 0 and prec_bits is not None and prec_bits > 0 and prec_bits < min_prec:
                    ignore_reason = f"precisão de posição baixa ({prec_bits} bits)"

        if ignore_reason is not None:
            counts["ignored"] += 1
            items.append({
                "node_id": node_id,
                "name": base_name,
                "role": role,
                "hw_model": hw_model,
                "action": "ignored",
                "reason": ignore_reason,
                "diff": {},
                "protected_fields": [],
                "possible_match": None,
                "warnings": warnings,
                "force_included": forced,
            })
            continue

        assert lat is not None and lon is not None
        target_group = "MeshMonitor" if group_mode == "single" else f"MeshMonitor/{role}"
        target_desc = _build_stable_description(node_id, role, hw_model, gps_alt)

        existing_site = (
            sites_by_id.get(int(link["site_id"]))
            if (link and link.get("site_id") is not None)
            else None
        )

        if existing_site is None:
            possible_match: str | None = None
            base_ci = base_name.strip().lower()
            if base_ci in manual_names_by_ci:
                cand_site = next(
                    (s for s in sites if s["name"].strip().lower() == base_ci and int(s["id"]) not in linked_site_ids),
                    None,
                )
                if cand_site is not None:
                    possible_match = cand_site["name"]
                    warnings.append(f"possível correspondência com site existente '{cand_site['name']}'")

            final_name, _conflict = _resolve_unique_name(base_name, node_id, taken_names_ci)
            elev = _dem_elev(lat, lon)
            if elev is None and fetch_dem:
                warnings.append("elevação DEM indisponível (offline sem tile)")

            counts["new"] += 1
            items.append({
                "node_id": node_id,
                "name": final_name,
                "role": role,
                "hw_model": hw_model,
                "action": "new",
                "reason": "novo nó",
                "diff": {},
                "protected_fields": [],
                "possible_match": possible_match,
                "warnings": warnings,
                "force_included": forced,
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "elevation_m": elev,
                "group_name": target_group,
                "last_heard": last_heard,
            })
            operations.append({
                "op": "create",
                "node_id": node_id,
                "node_num": node_num,
                "name": final_name,
                "lat": lat,
                "lon": lon,
                "elevation_m": elev,
                "group_name": target_group,
                "description": target_desc,
                "last_heard": last_heard,
                "raw_role": role,
                "raw_hw_model": hw_model,
            })
            continue

        # ---- Site já vinculado -> detecção dupla de edição manual (D-4 + §3.4) ----
        assert link is not None
        cur_name = str(existing_site["name"])
        cur_lat = float(existing_site["lat"])
        cur_lon = float(existing_site["lon"])
        cur_elev = existing_site["elevation_m"]
        cur_group = str(existing_site["group_name"])
        cur_desc = str(existing_site["description"])

        man_name = bool(link.get("manual_name")) or (
            link.get("last_synced_name") is not None and cur_name != link["last_synced_name"]
        )
        man_pos = bool(link.get("manual_position")) or (
            link.get("last_synced_lat") is not None
            and link.get("last_synced_lon") is not None
            and (
                abs(cur_lat - float(link["last_synced_lat"])) > 1e-7
                or abs(cur_lon - float(link["last_synced_lon"])) > 1e-7
            )
        )
        last_el = link.get("last_synced_elevation")
        el_diverged = (
            (last_el is not None and cur_elev is None)
            or (last_el is None and cur_elev is not None and link.get("last_synced_at") is not None)
            or (last_el is not None and cur_elev is not None and abs(float(cur_elev) - float(last_el)) > 1e-4)
        )
        man_elev = bool(link.get("manual_elevation")) or el_diverged
        man_group = bool(link.get("manual_group")) or (
            link.get("last_synced_group") is not None and cur_group != link["last_synced_group"]
        )
        man_desc = bool(link.get("manual_description")) or (
            link.get("last_synced_description") is not None and cur_desc != link["last_synced_description"]
        )

        if man_name:
            next_name = cur_name
        else:
            if cur_name.lower() == base_name.lower() or cur_name.startswith(f"{base_name} ({node_id})"):
                next_name = cur_name
            else:
                next_name, _ = _resolve_unique_name(base_name, node_id, taken_names_ci, cur_name.lower())

        next_lat = cur_lat if man_pos else lat
        next_lon = cur_lon if man_pos else lon
        pos_changed = abs(next_lat - cur_lat) > 1e-7 or abs(next_lon - cur_lon) > 1e-7

        if man_elev:
            next_elev = cur_elev
        elif pos_changed or cur_elev is None:
            dem_val = _dem_elev(next_lat, next_lon)
            next_elev = dem_val if dem_val is not None else cur_elev
        else:
            next_elev = cur_elev

        next_group = cur_group if man_group else target_group
        next_desc = cur_desc if man_desc else target_desc

        diff: dict[str, dict[str, Any]] = {}
        protected_fields: list[str] = []

        if next_name != cur_name:
            diff["name"] = {"de": cur_name, "para": next_name}
        elif man_name and base_name != cur_name:
            protected_fields.append("name")

        if pos_changed:
            diff["position"] = {
                "de": f"{cur_lat:.5f}, {cur_lon:.5f}",
                "para": f"{next_lat:.5f}, {next_lon:.5f}",
            }
        elif man_pos and (abs(lat - cur_lat) > 1e-7 or abs(lon - cur_lon) > 1e-7):
            protected_fields.append("position")

        elev_changed = (cur_elev is None) != (next_elev is None) or (
            cur_elev is not None and next_elev is not None and abs(float(next_elev) - float(cur_elev)) > 1e-4
        )
        if elev_changed:
            diff["elevation"] = {"de": cur_elev, "para": next_elev}
        elif man_elev:
            protected_fields.append("elevation")

        if next_group != cur_group:
            diff["group"] = {"de": cur_group, "para": next_group}
        elif man_group and target_group != cur_group:
            protected_fields.append("group")

        if next_desc != cur_desc:
            diff["description"] = {"de": cur_desc, "para": next_desc}
        elif man_desc and target_desc != cur_desc:
            protected_fields.append("description")

        site_changed = bool(diff)
        if site_changed:
            counts["updated"] += 1
            action = "updated"
            reason = "atualizado" + (f" ({len(protected_fields)} campo(s) protegido(s))" if protected_fields else "")
        elif protected_fields:
            counts["protected"] += 1
            action = "protected"
            reason = f"protegido por edição manual ({', '.join(protected_fields)})"
        else:
            counts["unchanged"] += 1
            action = "unchanged"
            reason = "sem mudança"

        items.append({
            "node_id": node_id,
            "site_id": int(existing_site["id"]),
            "name": next_name,
            "role": role,
            "hw_model": hw_model,
            "action": action,
            "reason": reason,
            "diff": diff,
            "protected_fields": protected_fields,
            "possible_match": None,
            "warnings": warnings,
            "force_included": forced,
            "lat": round(next_lat, 6),
            "lon": round(next_lon, 6),
            "elevation_m": next_elev,
            "group_name": next_group,
            "last_heard": last_heard,
        })
        operations.append({
            "op": "update",
            "site_id": int(existing_site["id"]),
            "site_changed": site_changed,
            "node_id": node_id,
            "node_num": node_num,
            "name": next_name,
            "lat": next_lat,
            "lon": next_lon,
            "elevation_m": next_elev,
            "group_name": next_group,
            "description": next_desc,
            "last_synced_name": link["last_synced_name"] if man_name else next_name,
            "last_synced_lat": link["last_synced_lat"] if man_pos else next_lat,
            "last_synced_lon": link["last_synced_lon"] if man_pos else next_lon,
            "last_synced_elevation": link["last_synced_elevation"] if man_elev else next_elev,
            "last_synced_group": link["last_synced_group"] if man_group else next_group,
            "last_synced_description": link["last_synced_description"] if man_desc else next_desc,
            "last_heard": last_heard if last_heard is not None else link.get("last_heard"),
            "raw_role": role,
            "raw_hw_model": hw_model,
            "manual_name": man_name,
            "manual_position": man_pos,
            "manual_elevation": man_elev,
            "manual_group": man_group,
            "manual_description": man_desc,
        })

    for lk in links:
        nid = lk["node_id"]
        if nid in seen_node_ids or lk.get("ignored") or lk.get("site_id") is None:
            continue
        site = sites_by_id.get(int(lk["site_id"]))
        if not site:
            continue
        counts["missing"] += 1
        items.append({
            "node_id": nid,
            "site_id": int(site["id"]),
            "name": site["name"],
            "role": lk.get("raw_role") or "UNKNOWN",
            "hw_model": lk.get("raw_hw_model") or "—",
            "action": "missing",
            "reason": "não visto nesta sincronização (site mantido)",
            "diff": {},
            "protected_fields": [],
            "possible_match": None,
            "warnings": [],
            "force_included": nid in force_include_ids,
            "last_heard": lk.get("last_heard"),
        })

    return {
        "source_id": source_id,
        "counts": counts,
        "items": items,
        "operations": operations,
    }


# ------------------------------------------------------------ Gerenciador de Sync + Periódico (R4)
class MeshMonitorSyncManager:
    """Coordena preview, sync manual (lock 409) e sync periódico com shutdown < 0,2 s (R4)."""

    def __init__(
        self,
        *,
        db: Database,
        dem: DemClient,
        token_store: TokenStore,
        client: MeshMonitorClient | None = None,
        poll_tick_s: float = 30.0,
    ):
        self.db = db
        self.dem = dem
        self.token_store = token_store
        self.client = client or MeshMonitorClient()
        self.poll_tick_s = float(poll_tick_s)
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_periodic_monotonic: float = 0.0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._loop,
            name="meshmonitor-periodic-sync",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def notify_config_changed(self) -> None:
        self._wake_event.set()

    @property
    def is_running(self) -> bool:
        return self._lock.locked()

    def _require_token(self) -> str:
        tok, _src = self.token_store.get_token()
        if not tok:
            raise MeshMonitorError(
                "Token do MeshMonitor não configurado. Informe o token ou defina RADIOPLAN_MESHMONITOR_TOKEN.",
                status_code=400,
            )
        return tok

    def test_connection(self) -> dict[str, Any]:
        cfg = self.db.get_meshmonitor_config()
        tok = self._require_token()
        try:
            res = self.client.test_connection(
                base_url=cfg["base_url"],
                source_id=cfg["source_id"],
                token=tok,
                active_only=cfg["active_only"],
                since_days=cfg["since_days"],
                timeout_s=cfg["timeout_s"],
            )
            self.db.save_meshmonitor_status(kind="test", result="ok", error=None)
            return res
        except MeshMonitorError as exc:
            self.db.save_meshmonitor_status(kind="test", result="error", error=str(exc))
            raise

    def preview(self) -> dict[str, Any]:
        cfg = self.db.get_meshmonitor_config()
        tok = self._require_token()
        raw_nodes = self.client.fetch_nodes(
            base_url=cfg["base_url"],
            source_id=cfg["source_id"],
            token=tok,
            active_only=cfg["active_only"],
            since_days=cfg["since_days"],
            timeout_s=cfg["timeout_s"],
        )
        plan = plan_sync(self.db, self.dem, cfg, raw_nodes, fetch_dem=True)
        return {
            "source_id": plan["source_id"],
            "counts": plan["counts"],
            "items": plan["items"],
        }

    def run_sync(self, *, kind: str = "manual", owner_id: int | None = None) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            if kind == "periodic":
                self.db.save_meshmonitor_status(kind="periodic", result="busy", error=None)
                return {"skipped": True, "reason": "busy"}
            raise MeshMonitorBusyError("Sincronização já em andamento.")
        try:
            cfg = self.db.get_meshmonitor_config()
            tok = self._require_token()
            # R3: TODO o I/O HTTP + consultas DEM acontecem ANTES do BEGIN IMMEDIATE
            raw_nodes = self.client.fetch_nodes(
                base_url=cfg["base_url"],
                source_id=cfg["source_id"],
                token=tok,
                active_only=cfg["active_only"],
                since_days=cfg["since_days"],
                timeout_s=cfg["timeout_s"],
            )
            plan = plan_sync(self.db, self.dem, cfg, raw_nodes, fetch_dem=True)
            eff_owner = owner_id
            if eff_owner is None:
                admins = [u for u in self.db.list_users() if u.get("role") == "admin" and u.get("status") == "active"]
                if admins:
                    eff_owner = int(admins[0]["id"])
            applied = self.db.apply_meshmonitor_plan(
                plan["source_id"],
                plan["operations"],
                owner_id=eff_owner,
                publish_public_sites=bool(cfg.get("publish_public_sites", False)),
            )
            self.db.save_meshmonitor_status(
                kind=kind,
                result="ok",
                error=None,
                counts=plan["counts"],
            )
            return {
                "source_id": plan["source_id"],
                "counts": plan["counts"],
                "applied": applied,
                "items": plan["items"],
            }
        except MeshMonitorError as exc:
            self.db.save_meshmonitor_status(kind=kind, result="error", error=str(exc))
            raise
        except Exception as exc:
            msg = redact_tokens(f"Erro inesperado na sincronização: {exc}")
            logger.exception("Erro inesperado no sync MeshMonitor: %s", msg)
            self.db.save_meshmonitor_status(kind=kind, result="error", error=msg)
            raise MeshMonitorError(msg, status_code=502) from exc
        finally:
            self._lock.release()

    def _loop(self) -> None:
        """Loop periódico com R4: stop_event/wake_event wait (shutdown < 0,2 s)."""
        while not self._stop_event.is_set():
            try:
                cfg = self.db.get_meshmonitor_config()
                interval_min = int(cfg.get("sync_interval_min") or 0)
            except Exception:
                interval_min = 0

            if interval_min > 0:
                interval_s = interval_min * 60.0
                now_m = time.monotonic()
                elapsed = now_m - self._last_periodic_monotonic if self._last_periodic_monotonic > 0 else interval_s
                if elapsed >= interval_s:
                    self._last_periodic_monotonic = now_m
                    try:
                        tok, _ = self.token_store.get_token()
                        if tok:
                            self.run_sync(kind="periodic")
                    except MeshMonitorError as exc:
                        logger.warning("Sync periódico MeshMonitor falhou: %s", exc)
                    except Exception as exc:
                        logger.warning("Erro no sync periódico MeshMonitor: %s", redact_tokens(str(exc)))
                wait_s = min(self.poll_tick_s, max(0.05, interval_s - (time.monotonic() - self._last_periodic_monotonic)))
            else:
                wait_s = self.poll_tick_s

            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            self._wake_event.wait(timeout=wait_s)
