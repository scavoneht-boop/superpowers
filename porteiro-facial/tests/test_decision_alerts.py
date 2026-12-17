from helpers import ANA_TID, BIA_TID, make, rec

from porteiro.decision import (ButtonPressed, Doorbell, Log, Notify, OpenDoor,
                               OpenFailed, Reply, UnknownSeen)


def notifies(acts):
    return [a for a in acts if isinstance(a, Notify)]


def test_unknown_alert():
    d, _ = make()
    acts = d.handle(UnknownSeen(.3, b"J"), 10)
    assert Notify("Pessoa desconhecida na porta.", b"J", "t1") in acts
    assert Log("desconhecido", score=.3, jpeg=b"J") in acts


def test_unknown_dedupe():
    d, _ = make()
    d.handle(UnknownSeen(.3, b"J"), 10)
    for s in range(11, 200, 5):  # stays at the door ~3 min
        assert not notifies(d.handle(UnknownSeen(.3, b"J"), s))
    assert notifies(d.handle(UnknownSeen(.3, b"J"), 260))  # 65 s quiet


def test_unknown_suppressed_in_cooldown():
    d, _ = make()
    d.handle(rec(), 705)
    assert d.handle(UnknownSeen(.3, b"J"), 710) == []


def test_unknown_in_cooldown_still_updates_last_seen():
    d, _ = make()
    d.handle(rec(), 705)
    d.handle(UnknownSeen(.3, b"J"), 730)   # suppressed, but seen
    assert not notifies(d.handle(UnknownSeen(.3, b"J"), 740))  # cooldown over, 10 s since last


def test_doorbell_alert_after_wait():
    d, _ = make()
    assert d.handle(Doorbell(b"J"), 10) == []
    assert d.tick(14) == []
    acts = d.tick(15)
    assert Notify("Campainha tocada.", b"J", "t1") in acts
    assert Log("campainha", jpeg=b"J") in acts
    assert d.tick(16) == []  # cleared


def test_doorbell_no_alert_if_resident_opened():
    d, _ = make()
    d.handle(Doorbell(b"J"), 703)
    d.handle(rec(), 705)
    assert not notifies(d.tick(709))


def test_doorbell_alert_if_opening_was_before_ring():
    d, _ = make()
    d.handle(rec(), 700 + 5)
    d.handle(Doorbell(b"J"), 740)
    assert notifies(d.tick(745))


def test_doorbell_no_alert_if_button_opened():
    d, _ = make()
    tok = d.issue_button(1)
    d.handle(Doorbell(b"J"), 10)
    d.handle(ButtonPressed(ANA_TID, tok, "cb"), 12)
    assert not notifies(d.tick(16))


def test_second_doorbell_within_30s_of_notify_ignored():
    d, _ = make()
    d.handle(Doorbell(b"J"), 10)
    assert notifies(d.tick(15))
    d.handle(Doorbell(b"K"), 30)  # 15 s after notify
    assert d.tick(40) == []
    d.handle(Doorbell(b"K"), 46)  # 31 s after notify
    assert notifies(d.tick(51))


def test_doorbell_while_window_open_keeps_first():
    d, _ = make()
    d.handle(Doorbell(b"A"), 10)
    d.handle(Doorbell(b"B"), 12)
    acts = d.tick(15)
    assert Notify("Campainha tocada.", b"A", "t1") in acts
    assert d.tick(17) == []


def test_button_opens():
    d, _ = make()
    tok = d.issue_button(10)
    acts = d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 20)
    assert OpenDoor(None, ANA_TID) in acts and Reply("cb1", "Abrindo a porta.") in acts
    assert Notify("Porta aberta por Ana.", None, None) in acts
    assert any(isinstance(a, Log) and a.kind == "abertura_manual" and a.opened
               and a.name == "Ana" and a.by_telegram_id == ANA_TID for a in acts)


def test_button_starts_cooldown():
    d, _ = make(arriving=("aa:aa:aa:aa:aa:02",))
    tok = d.issue_button(699)
    d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 700)
    assert not any(isinstance(a, OpenDoor) for a in d.handle(rec("Bia"), 705))


def test_button_single_use():
    d, _ = make()
    tok = d.issue_button(10)
    d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 20)
    acts = d.handle(ButtonPressed(BIA_TID, tok, "cb2"), 21)
    assert acts == [Reply("cb2", "Esta porta já foi aberta por este aviso.")]


def test_button_expired():
    d, _ = make()
    tok = d.issue_button(10)
    assert d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 130) == [
        Reply("cb1", "Esse botão expirou. A porta não foi aberta.")]


def test_button_valid_just_before_expiry():
    d, _ = make()
    tok = d.issue_button(10)
    assert OpenDoor(None, ANA_TID) in d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 129)


def test_button_unknown_token_expired_reply():
    d, _ = make()
    assert d.handle(ButtonPressed(ANA_TID, "nope", "cb1"), 20) == [
        Reply("cb1", "Esse botão expirou. A porta não foi aberta.")]


def test_button_stranger_ignored():
    d, _ = make()
    tok = d.issue_button(10)
    assert d.handle(ButtonPressed(999, tok, "cb1"), 20) == [
        Log("clique_nao_autorizado", by_telegram_id=999)]
    assert OpenDoor(None, ANA_TID) in d.handle(ButtonPressed(ANA_TID, tok, "cb2"), 21)  # token untouched
