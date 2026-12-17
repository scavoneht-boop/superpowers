import shutil
from pathlib import Path

import pytest

from porteiro.config import ConfigError, load_config

EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.toml"


def _write(tmp_path, text=None, mode=0o600):
    p = tmp_path / "config.toml"
    if text is None:
        shutil.copy(EXAMPLE, p)
    else:
        p.write_text(text, encoding="utf-8")
    p.chmod(mode)
    return p


def _example_text():
    return EXAMPLE.read_text(encoding="utf-8")


def test_loads_example(tmp_path):
    cfg = load_config(_write(tmp_path))
    assert cfg.device.door_id == 1 and cfg.device.rtsp_channel == 102
    assert len(cfg.residents) == 3
    assert cfg.tuning.absence_s == 600 and cfg.tuning.arrival_valid_s == 120
    assert cfg.tuning.scan_interface == ""
    assert cfg.data_dir == Path("/usr/local/var/porteiro")


def test_defaults_without_ajustes(tmp_path):
    text = _example_text().split("[ajustes]")[0]
    cfg = load_config(_write(tmp_path, text))
    assert cfg.tuning.threshold == 0.50 and cfg.tuning.retention_days == 30


def test_ajustes_override(tmp_path):
    text = _example_text().replace("limiar = 0.50", "limiar = 0.62")
    assert load_config(_write(tmp_path, text)).tuning.threshold == 0.62


def test_mac_normalized(tmp_path):
    text = _example_text().replace("AA:BB:CC:DD:EE:01", "AA-BB-CC-DD-EE-01")
    cfg = load_config(_write(tmp_path, text))
    assert cfg.residents[0].mac == "aa:bb:cc:dd:ee:01"


def test_rejects_world_readable(tmp_path):
    with pytest.raises(ConfigError, match="permiss"):
        load_config(_write(tmp_path, mode=0o644))


def test_rejects_duplicate_mac(tmp_path):
    text = _example_text().replace("AA:BB:CC:DD:EE:02", "aa-bb-cc-dd-ee-01")
    with pytest.raises(ConfigError, match="MAC repetido"):
        load_config(_write(tmp_path, text))


def test_rejects_bad_mac(tmp_path):
    text = _example_text().replace("AA:BB:CC:DD:EE:01", "zz:bb:cc:dd:ee:01")
    with pytest.raises(ConfigError, match="MAC inválido"):
        load_config(_write(tmp_path, text))


def test_rejects_no_residents(tmp_path):
    text = _example_text()
    text = text[: text.index("[[moradores]]")] + text[text.index("# Todas"):]
    with pytest.raises(ConfigError, match="morador"):
        load_config(_write(tmp_path, text))


def test_rejects_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nao-existe.toml")


def test_rejects_missing_key(tmp_path):
    text = _example_text().replace('senha = "TROQUE-ESTA-SENHA"', "")
    with pytest.raises(ConfigError, match="senha"):
        load_config(_write(tmp_path, text))


def test_resident_name_normalized_to_nfc(tmp_path):
    import unicodedata
    nfd = unicodedata.normalize("NFD", "João")
    nfc = unicodedata.normalize("NFC", "João")
    first = load_config(_write(tmp_path)).residents[0].name
    text = _example_text().replace(f'"{first}"', f'"{nfd}"', 1)
    assert nfd in text
    assert load_config(_write(tmp_path, text)).residents[0].name == nfc
