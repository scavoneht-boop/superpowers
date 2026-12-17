import subprocess

import pytest

from porteiro import presence
from porteiro.presence import (
    PresenceTracker,
    ScanError,
    parse_arp_scan,
    parse_default_interface,
    scan,
)

MAC = "aa:bb:cc:dd:ee:01"


def t():
    return PresenceTracker([MAC], absence_s=600, arrival_valid_s=120, max_scan_gap_s=90)


def arrived():
    p = t()
    p.observe({MAC}, 0)
    for s in range(20, 700, 20):
        p.observe(set(), s)
    p.observe({MAC}, 700)
    return p


def test_first_scan_seeds_without_arrival():
    p = t()
    p.observe({MAC}, 0)
    assert not p.has_recent_arrival(MAC, 1)


def test_short_gap_is_not_arrival():
    p = t()
    p.observe({MAC}, 0)
    for s in range(20, 400, 20):
        p.observe(set(), s)
    p.observe({MAC}, 400)
    assert not p.has_recent_arrival(MAC, 401)


def test_arrival_after_absence():
    p = arrived()
    assert p.has_recent_arrival(MAC, 700)
    assert p.has_recent_arrival(MAC, 819)
    assert not p.has_recent_arrival(MAC, 820)


def test_phone_missing_at_start_is_not_arrival_soon_after():
    p = t()
    p.observe(set(), 0)
    p.observe({MAC}, 20)
    assert not p.has_recent_arrival(MAC, 20)


def test_phone_missing_at_start_arrives_after_absence():
    p = t()
    p.observe(set(), 0)
    for s in range(20, 620, 20):
        p.observe(set(), s)
    p.observe({MAC}, 620)
    assert p.has_recent_arrival(MAC, 620)


def test_consume_arrival():
    p = arrived()
    p.consume_arrival(MAC)
    assert not p.has_recent_arrival(MAC, 701)


def test_staying_home_after_arrival_does_not_renew():
    p = arrived()
    p.observe({MAC}, 720)
    assert not p.has_recent_arrival(MAC, 821)


def test_scan_gap_reseeds():
    p = t()
    p.observe({MAC}, 0)
    p.observe({MAC}, 900)
    assert not p.has_recent_arrival(MAC, 900)


def test_macs_case_insensitive_and_untracked_ignored():
    p = PresenceTracker(["AA:BB:CC:DD:EE:01"], 600, 120, 90)
    p.observe(set(), 0)
    for s in range(20, 700, 20):
        p.observe(set(), s)
    p.observe({"AA:BB:CC:DD:EE:01", "11:22:33:44:55:66"}, 700)
    assert p.has_recent_arrival("Aa:Bb:Cc:Dd:Ee:01", 700)
    assert not p.has_recent_arrival("11:22:33:44:55:66", 700)


def test_parse_arp_scan():
    out = "192.168.1.10\tAA:BB:CC:DD:EE:01\n\nInterface: eth0\n192.168.1.11\t11:22:33:44:55:66\n"
    assert parse_arp_scan(out) == {"aa:bb:cc:dd:ee:01", "11:22:33:44:55:66"}


def test_parse_default_interface():
    out = "   route to: default\ndestination: default\n    gateway: 192.168.1.1\n  interface: en0\n"
    assert parse_default_interface(out) == "en0"
    assert parse_default_interface("nothing here") is None


class R:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def test_scan_command(monkeypatch):
    calls = []

    def fake(cmd, **kw):
        calls.append((cmd, kw))
        return R(stdout="192.168.1.10\tAA:BB:CC:DD:EE:01\n")

    monkeypatch.setattr(presence.subprocess, "run", fake)
    assert scan("en1") == {"aa:bb:cc:dd:ee:01"}
    cmd, kw = calls[0]
    assert cmd[:2] == ["sudo", "-n"]
    assert "--localnet" in cmd
    assert cmd[cmd.index("--interface") + 1] == "en1"
    assert kw["timeout"] == 15


def test_scan_autodetects_interface(monkeypatch):
    calls = []

    def fake(cmd, **kw):
        calls.append(cmd)
        if cmd[0] == "route":
            return R(stdout="  interface: en7\n")
        return R(stdout="")

    monkeypatch.setattr(presence.subprocess, "run", fake)
    scan("")
    assert calls[0] == ["route", "-n", "get", "default"]
    assert calls[1][calls[1].index("--interface") + 1] == "en7"


def test_scan_autodetect_failure(monkeypatch):
    monkeypatch.setattr(presence.subprocess, "run", lambda c, **k: R(stdout="garbage"))
    with pytest.raises(ScanError):
        scan("")


def test_scan_nonzero_exit(monkeypatch):
    monkeypatch.setattr(presence.subprocess, "run", lambda c, **k: R(returncode=1, stderr="boom"))
    with pytest.raises(ScanError):
        scan("en0")


def test_scan_timeout(monkeypatch):
    def fake(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 15)

    monkeypatch.setattr(presence.subprocess, "run", fake)
    with pytest.raises(ScanError):
        scan("en0")
