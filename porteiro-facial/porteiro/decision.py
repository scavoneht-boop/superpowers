"""Pure decision logic: events in, actions out. All times are monotonic `now`."""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Callable, Union

from porteiro.config import Resident, Tuning
from porteiro.presence import PresenceTracker


# ---- events -----------------------------------------------------------------
@dataclass(frozen=True)
class Recognized:
    name: str
    score: float
    companion: bool
    jpeg: bytes


@dataclass(frozen=True)
class UnknownSeen:
    score: float
    jpeg: bytes


@dataclass(frozen=True)
class Doorbell:
    jpeg: bytes | None


@dataclass(frozen=True)
class ButtonPressed:
    telegram_id: int
    token: str
    callback_id: str


@dataclass(frozen=True)
class OpenFailed:
    reason: str
    for_name: str | None


# ---- actions ----------------------------------------------------------------
@dataclass(frozen=True)
class OpenDoor:
    for_name: str | None
    by_telegram_id: int | None


@dataclass(frozen=True)
class Notify:
    text: str
    jpeg: bytes | None
    button_token: str | None


@dataclass(frozen=True)
class Reply:
    callback_id: str
    text: str


@dataclass(frozen=True)
class Log:
    kind: str
    name: str | None = None
    score: float | None = None
    phone_arrived: bool | None = None
    opened: bool = False
    by_telegram_id: int | None = None
    jpeg: bytes | None = None


Event = Union[Recognized, UnknownSeen, Doorbell, ButtonPressed, OpenFailed]
Action = Union[OpenDoor, Notify, Reply, Log]


@dataclass
class _Pending:
    started: float
    score: float
    companion: bool
    jpeg: bytes


@dataclass
class _Token:
    issued: float
    used: bool = False


class Decider:
    def __init__(self, residents: list[Resident], presence: PresenceTracker,
                 tuning: Tuning,
                 new_token: Callable[[], str] = lambda: secrets.token_urlsafe(8)):
        self._by_name = {r.name: r for r in residents}
        self._presence = presence
        self._t = tuning
        self._new_token = new_token
        self._last_open: float | None = None
        self._pending: dict[str, _Pending] = {}
        self._last_parece: dict[str, float] = {}
        self._tokens: dict[str, _Token] = {}

    # -- public API ----------------------------------------------------------
    def handle(self, event: Event, now: float) -> list[Action]:
        if isinstance(event, Recognized):
            return self._on_recognized(event, now)
        if isinstance(event, OpenFailed):
            return self._on_open_failed(event, now)
        # UnknownSeen, Doorbell, ButtonPressed: handled in Task 5.
        return []

    def tick(self, now: float) -> list[Action]:
        actions: list[Action] = []
        for name, p in list(self._pending.items()):
            if now - p.started < self._t.phone_wait_s:
                continue
            del self._pending[name]
            last = self._last_parece.get(name)
            if last is not None and now - last < self._t.unknown_quiet_s:
                actions.append(Log("sem_chegada", name, p.score, False, False, jpeg=p.jpeg))
                continue
            self._last_parece[name] = now
            actions.append(Notify(
                f"Parece ser {name}, mas o celular de {name} não acabou de chegar.",
                p.jpeg, self.issue_button(now)))
            actions.append(Log("sem_chegada", name, p.score, False, False, jpeg=p.jpeg))
        return actions

    def wants_fast_scan(self, now: float) -> bool:
        return bool(self._pending)

    def issue_button(self, now: float) -> str:
        token = self._new_token()
        self._tokens[token] = _Token(issued=now)
        return token

    # -- handlers ------------------------------------------------------------
    def _in_cooldown(self, now: float) -> bool:
        return self._last_open is not None and now - self._last_open < self._t.cooldown_s

    def _on_recognized(self, ev: Recognized, now: float) -> list[Action]:
        resident = self._by_name.get(ev.name)
        if resident is None:
            return [Log("nome_desconhecido_na_galeria", name=ev.name, score=ev.score)]
        arrived = self._presence.has_recent_arrival(resident.mac, now)
        if self._in_cooldown(now):
            if arrived:
                self._presence.consume_arrival(resident.mac)
                self._pending.pop(ev.name, None)
                return [Log("chegada_durante_espera", ev.name)]
            return []
        if arrived:
            self._presence.consume_arrival(resident.mac)
            self._last_open = now
            self._pending.pop(ev.name, None)
            text = f"Porta aberta para {ev.name}."
            if ev.companion:
                text += f" {ev.name} chegou com acompanhante."
            return [OpenDoor(ev.name, None),
                    Notify(text, ev.jpeg, None),
                    Log("abertura_automatica", ev.name, ev.score, True, True, jpeg=ev.jpeg)]
        if ev.name not in self._pending:
            self._pending[ev.name] = _Pending(now, ev.score, ev.companion, ev.jpeg)
        return []

    def _on_open_failed(self, ev: OpenFailed, now: float) -> list[Action]:
        self._last_open = None  # a failed open is not an opening; arrival stays consumed
        if ev.for_name is None:
            text = f"Não consegui abrir a porta: {ev.reason}"
        else:
            text = f"Não consegui abrir a porta para {ev.for_name}: {ev.reason}"
        return [Notify(text, None, self.issue_button(now)),
                Log("falha_abrir", ev.for_name)]
