from helpers import MAC_ANA, MAC_BIA, MAC_CAI, make, rec

from porteiro.config import Resident, Tuning
from porteiro.decision import (Decider, Log, Notify, OpenDoor, OpenFailed)
from porteiro.presence import PresenceTracker


def test_opens_on_face_and_arrival():
    d, _ = make()
    acts = d.handle(rec(), 705)
    assert OpenDoor("Ana", None) in acts
    assert Notify("Porta aberta para Ana.", b"J", None) in acts
    assert any(isinstance(a, Log) and a.kind == "abertura_automatica" and a.opened for a in acts)


def test_companion_text():
    d, _ = make()
    assert Notify("Porta aberta para Ana. Ana chegou com acompanhante.", b"J", None) in d.handle(rec(companion=True), 705)


def test_arrival_opens_once():
    d, _ = make()
    d.handle(rec(), 705)
    acts = d.handle(rec(), 740)
    assert not any(isinstance(a, OpenDoor) for a in acts)


def test_no_arrival_waits_then_notifies():
    d, _ = make(arriving=())
    assert d.handle(rec(), 1000) == []
    assert d.wants_fast_scan(1001)
    assert d.tick(1019) == []
    acts = d.tick(1020)
    assert Notify("Parece ser Ana, mas o celular de Ana não acabou de chegar.", b"J", "t1") in acts
    assert any(isinstance(a, Log) and a.kind == "sem_chegada" for a in acts)
    assert not d.wants_fast_scan(1021)


def test_phone_arrives_while_waiting():
    # Ana's phone is away for a long time, then comes back at 700.
    p = PresenceTracker([MAC_ANA], 600, 120, 90)
    t = 0.0
    while t < 680:
        p.observe(set(), t)
        t += 20
    d = Decider([Resident("Ana", MAC_ANA, 1)], p, Tuning(), new_token=lambda: "t1")
    assert d.handle(rec(), 690) == []
    p.observe({MAC_ANA}, 700)
    assert OpenDoor("Ana", None) in d.handle(rec(), 701)
    assert not d.wants_fast_scan(702)


def test_cooldown_consumes_second_resident_silently():
    d, presence = make(arriving=(MAC_ANA, MAC_BIA))
    d.handle(rec(), 705)
    acts = d.handle(rec("Bia"), 708)
    assert not any(isinstance(a, (OpenDoor, Notify)) for a in acts)
    assert any(isinstance(a, Log) and a.kind == "chegada_durante_espera" for a in acts)
    assert not presence.has_recent_arrival(MAC_BIA, 709)


def test_open_failure_notifies_with_button():
    d, _ = make()
    d.handle(rec(), 705)
    acts = d.handle(OpenFailed("tempo esgotado", "Ana"), 706)
    assert Notify("Não consegui abrir a porta para Ana: tempo esgotado", None, "t1") in acts
    assert any(isinstance(a, Log) and a.kind == "falha_abrir" for a in acts)
    assert not any(isinstance(a, OpenDoor) for a in d.handle(rec(), 740))


def test_open_failure_without_name():
    d, _ = make()
    acts = d.handle(OpenFailed("401", None), 10)
    assert Notify("Não consegui abrir a porta: 401", None, "t1") in acts


def test_unknown_name_never_opens():
    d, _ = make()
    acts = d.handle(rec("Zeca"), 705)
    assert acts == [Log("nome_desconhecido_na_galeria", name="Zeca", score=0.7)]


def test_open_clears_pending():
    p = PresenceTracker([MAC_ANA], 600, 120, 90)
    t = 0.0
    while t < 680:
        p.observe(set(), t)
        t += 20
    d = Decider([Resident("Ana", MAC_ANA, 1)], p, Tuning(), new_token=lambda: "t1")
    d.handle(rec(), 690)
    assert d.wants_fast_scan(691)
    p.observe({MAC_ANA}, 700)
    assert OpenDoor("Ana", None) in d.handle(rec(), 701)
    assert not d.wants_fast_scan(702)


def test_cooldown_consumption_drops_pending():
    tuning = Tuning()
    residents = [Resident("Ana", MAC_ANA, 1), Resident("Bia", MAC_BIA, 2)]
    p = PresenceTracker([MAC_ANA, MAC_BIA], 600, 120, 90)
    t = 0.0
    while t < 700:
        p.observe(set(), t)
        t += 20
    d = Decider(residents, p, tuning, new_token=lambda: "t1")
    assert d.handle(rec("Bia"), 690) == []          # Bia pending
    p.observe({MAC_ANA}, 700)
    assert OpenDoor("Ana", None) in d.handle(rec("Ana"), 705)
    p.observe({MAC_ANA, MAC_BIA}, 707)
    d.handle(rec("Bia"), 708)                       # consumed in cooldown
    assert not any(isinstance(a, Notify) for a in d.tick(710))
    assert not d.wants_fast_scan(711)


def test_cooldown_without_arrival_returns_nothing():
    d, _ = make(arriving=(MAC_ANA,))
    d.handle(rec(), 705)
    assert d.handle(rec("Bia"), 708) == []


def test_open_failed_clears_cooldown():
    d, _ = make(arriving=(MAC_ANA, MAC_BIA))
    d.handle(rec(), 705)
    d.handle(OpenFailed("tempo esgotado", "Ana"), 706)
    assert OpenDoor("Bia", None) in d.handle(rec("Bia"), 711)


def test_pending_silent_if_notified_recently():
    d, _ = make(arriving=())
    d.handle(rec(), 1000)
    assert any(isinstance(a, Notify) for a in d.tick(1020))
    d.handle(rec(), 1030)
    acts = d.tick(1050)
    assert not any(isinstance(a, Notify) for a in acts)
    assert any(isinstance(a, Log) for a in acts)
    d.handle(rec(), 1100)
    assert any(isinstance(a, Notify) for a in d.tick(1120))


def test_issue_button_stores_token():
    d, _ = make()
    assert d.issue_button(5) == "t1"
    assert d.issue_button(6) == "t2"
