"""Carrega e valida o config.toml (segredos: recusa arquivo legível por outros)."""
from __future__ import annotations

import re
import tomllib
import unicodedata
from dataclasses import dataclass, field, fields
from pathlib import Path


class ConfigError(Exception):
    """Erro de configuração; a mensagem é em português."""


@dataclass(frozen=True)
class Resident:
    name: str
    mac: str
    telegram_id: int


@dataclass
class DeviceConfig:
    host: str
    user: str
    password: str
    door_id: int = 1
    rtsp_channel: int = 102
    doorbell_event_types: list[str] = field(default_factory=list)


@dataclass
class Tuning:
    threshold: float = 0.50
    margin: float = 0.05
    window: int = 5
    min_votes: int = 3
    min_face_px: int = 60
    min_det_score: float = 0.6
    max_yaw_ratio: float = 0.35
    absence_s: float = 600
    arrival_valid_s: float = 120
    phone_wait_s: float = 20
    scan_interval_s: float = 20
    fast_scan_interval_s: float = 3
    max_scan_gap_s: float = 90
    cooldown_s: float = 30
    button_ttl_s: float = 120
    unknown_quiet_s: float = 60
    doorbell_wait_s: float = 5
    video_alert_after_s: float = 300
    retention_days: int = 30
    scan_interface: str = ""  # vazio = automático (interface de `route -n get default`)


@dataclass
class Config:
    device: DeviceConfig
    telegram_token: str
    residents: list[Resident]
    tuning: Tuning
    data_dir: Path


# chave TOML em [ajustes] -> campo de Tuning (na ordem de Tuning)
_AJUSTES = {
    "limiar": "threshold",
    "margem": "margin",
    "janela_quadros": "window",
    "votos_minimos": "min_votes",
    "rosto_min_px": "min_face_px",
    "deteccao_min": "min_det_score",
    "desvio_max": "max_yaw_ratio",
    "ausencia_min_s": "absence_s",
    "chegada_valida_s": "arrival_valid_s",
    "espera_celular_s": "phone_wait_s",
    "intervalo_varredura_s": "scan_interval_s",
    "varredura_rapida_s": "fast_scan_interval_s",
    "lacuna_max_varredura_s": "max_scan_gap_s",
    "espera_apos_abrir_s": "cooldown_s",
    "validade_botao_s": "button_ttl_s",
    "silencio_desconhecido_s": "unknown_quiet_s",
    "espera_campainha_s": "doorbell_wait_s",
    "alerta_video_s": "video_alert_after_s",
    "retencao_dias": "retention_days",
    "interface_varredura": "scan_interface",
}

_MAC_RE = re.compile(r"^[0-9a-f]{2}([:-][0-9a-f]{2}){5}$")


def _normalize_mac(raw: object) -> str:
    mac = str(raw).strip().lower()
    if not _MAC_RE.match(mac):
        raise ConfigError(f"MAC inválido: {raw!r}")
    return mac.replace("-", ":")


def _require(section: dict, key: str, where: str):
    if key not in section:
        raise ConfigError(f"Falta a chave '{key}' em [{where}]")
    return section[key]


def _typed(value, expected: type, key: str):
    ok = isinstance(value, expected) and not (expected is not bool and isinstance(value, bool))
    if expected is float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not ok:
        raise ConfigError(f"Valor inválido para '{key}': {value!r}")
    return value


def load_config(path: Path) -> Config:
    path = Path(path)
    try:
        mode = path.stat().st_mode
    except OSError as e:
        raise ConfigError(f"Não consegui ler {path}: {e}") from e
    if mode & 0o077:
        raise ConfigError(
            f"Arquivo {path} com permissão insegura: ele guarda senhas e não pode "
            f"ser legível por outros usuários. Rode: chmod 600 {path}"
        )
    try:
        with open(path, "rb") as f:
            raw = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"Não consegui ler {path}: {e}") from e

    dev = raw.get("porteiro")
    if not isinstance(dev, dict):
        raise ConfigError("Falta a seção [porteiro]")
    device = DeviceConfig(
        host=_typed(_require(dev, "host", "porteiro"), str, "host"),
        user=_typed(_require(dev, "usuario", "porteiro"), str, "usuario"),
        password=_typed(_require(dev, "senha", "porteiro"), str, "senha"),
        door_id=_typed(dev.get("porta", 1), int, "porta"),
        rtsp_channel=_typed(dev.get("canal_rtsp", 102), int, "canal_rtsp"),
        doorbell_event_types=list(dev.get("tipos_evento_campainha", [])),
    )

    tg = raw.get("telegram")
    if not isinstance(tg, dict):
        raise ConfigError("Falta a seção [telegram]")
    token = _typed(_require(tg, "token", "telegram"), str, "token")

    residents: list[Resident] = []
    seen: set[str] = set()
    for item in raw.get("moradores", []):
        mac = _normalize_mac(_require(item, "mac", "moradores"))
        if mac in seen:
            raise ConfigError(f"MAC repetido: {mac}")
        seen.add(mac)
        residents.append(
            Resident(
                name=unicodedata.normalize("NFC", _typed(_require(item, "nome", "moradores"), str, "nome")),
                mac=mac,
                telegram_id=_typed(_require(item, "telegram_id", "moradores"), int, "telegram_id"),
            )
        )
    if not residents:
        raise ConfigError("Cadastre pelo menos um morador em [[moradores]]")

    tuning = Tuning()
    types = {f.name: f.type for f in fields(Tuning)}
    ajustes = raw.get("ajustes", {})
    for key, value in ajustes.items():
        if key not in _AJUSTES:
            raise ConfigError(f"Ajuste desconhecido em [ajustes]: '{key}'")
        attr = _AJUSTES[key]
        default = getattr(tuning, attr)
        if isinstance(default, str):
            _typed(value, str, key)
        else:
            _typed(value, float, key)
            if isinstance(default, int) and not isinstance(value, int) and types[attr] == "int":
                raise ConfigError(f"Valor inválido para '{key}': {value!r}")
        setattr(tuning, attr, value)

    data_dir = Path(_typed(raw.get("pasta_dados", "/usr/local/var/porteiro"), str, "pasta_dados"))
    return Config(device, token, residents, tuning, data_dir)
