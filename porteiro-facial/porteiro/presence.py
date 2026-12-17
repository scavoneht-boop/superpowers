"""Phone presence tracking via arp-scan (arrival = back after a long absence)."""
from __future__ import annotations

import re
import shutil
import subprocess
from typing import Iterable

SCAN_TIMEOUT_S = 15
_MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


class ScanError(Exception):
    pass


class PresenceTracker:
    def __init__(self, macs: Iterable[str], absence_s: float,
                 arrival_valid_s: float, max_scan_gap_s: float):
        self._macs = {m.lower() for m in macs}
        self._absence_s = absence_s
        self._arrival_valid_s = arrival_valid_s
        self._max_scan_gap_s = max_scan_gap_s
        self._last_observe: float | None = None
        self._last_seen: dict[str, float] = {}
        self._arrived_at: dict[str, float] = {}
        self._consumed: dict[str, bool] = {}

    def observe(self, seen: set[str], now: float) -> None:
        tracked_seen = {m.lower() for m in seen} & self._macs
        if self._last_observe is None or now - self._last_observe > self._max_scan_gap_s:
            for mac in self._macs:
                self._last_seen[mac] = now
        else:
            for mac in tracked_seen:
                if now - self._last_seen[mac] >= self._absence_s:
                    self._arrived_at[mac] = now
                    self._consumed[mac] = False
                self._last_seen[mac] = now
        self._last_observe = now

    def has_recent_arrival(self, mac: str, now: float) -> bool:
        mac = mac.lower()
        at = self._arrived_at.get(mac)
        if at is None or self._consumed.get(mac, False):
            return False
        return now - at < self._arrival_valid_s

    def consume_arrival(self, mac: str) -> None:
        mac = mac.lower()
        if mac in self._arrived_at:
            self._consumed[mac] = True


def parse_arp_scan(output: str) -> set[str]:
    macs = set()
    for line in output.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            mac = parts[1].strip().lower()
            if _MAC_RE.match(mac):
                macs.add(mac)
    return macs


def parse_default_interface(output: str) -> str | None:
    for line in output.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() == "interface" and value.strip():
            return value.strip()
    return None


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=SCAN_TIMEOUT_S)
    except subprocess.TimeoutExpired as e:
        raise ScanError(f"timeout running {cmd[0]}") from e
    except OSError as e:
        raise ScanError(f"cannot run {cmd[0]}: {e}") from e


def scan(interface: str) -> set[str]:
    if not interface:
        res = _run(["route", "-n", "get", "default"])
        interface = parse_default_interface(res.stdout) if res.returncode == 0 else None
        if not interface:
            raise ScanError("could not detect default network interface")
    arp_scan = shutil.which("arp-scan") or "/usr/local/bin/arp-scan"
    res = _run(["sudo", "-n", arp_scan, "--interface", interface,
                "--localnet", "--retry", "3", "--quiet", "--plain"])
    if res.returncode != 0:
        raise ScanError(f"arp-scan exited {res.returncode}: {(res.stderr or '').strip()}")
    return parse_arp_scan(res.stdout)
