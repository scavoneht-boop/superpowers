import copy
import itertools
from datetime import datetime

import numpy as np
from helpers import ANA_TID, MAC_ANA, MAC_BIA, MAC_CAI, arrive

from porteiro.app import VIDEO_LOST_TEXT, App
from porteiro.config import Config, DeviceConfig, Resident, Tuning
from porteiro.decision import ButtonPressed, Decider
from porteiro.eventlog import EventLog
from porteiro.gallery import Gallery
from porteiro.hikvision import DoorError
from porteiro.presence import PresenceTracker
from porteiro.voting import Face

DIM = 8
FRAME = np.zeros((120, 160, 3), dtype=np.uint8)


def unit(i):
    v = np.zeros(DIM, dtype=np.float32)
    v[i] = 1.0
    return v


def face(embedding, width=100):
    kps = np.array([[40, 50], [60, 50], [50, 60], [42, 70], [58, 70]], dtype=np.float32)
    return Face((0.0, 0.0, float(width), float(width)), 0.9, kps, embedding)


class FakeEngine:
    def __init__(self, faces):
        self.faces_out = faces

    def faces(self, frame):
        return list(self.faces_out)


class FakeDoor:
    def __init__(self, error=None):
        self.opens = 0
        self.error = error

    def open_door(self):
        if self.error is not None:
            raise self.error
        self.opens += 1


class FakeNotifier:
    def __init__(self, down=False):
        self.down = down
        self.sent = []
        self.answers = []

    def notify(self, text, jpeg, button_token):
        if self.down:
            raise ConnectionError("sem internet")
        self.sent.append((text, jpeg, button_token))
        return 3

    def answer(self, callback_id, text):
        if self.down:
            raise ConnectionError("sem internet")
        self.answers.append((callback_id, text))

    def texts(self):
        return [t for t, _, _ in self.sent]


def build(tmp_path, faces=None, door=None, notifier=None, start=700.0, arriving=(MAC_ANA,)):
    tuning = Tuning()
    residents = [Resident("Ana", MAC_ANA, ANA_TID), Resident("Bia", MAC_BIA, 2),
                 Resident("Caio", MAC_CAI, 3)]
    cfg = Config(DeviceConfig("10.0.0.2", "admin", "x", doorbell_event_types=["doorbell"]),
                 "TOKEN", residents, tuning, tmp_path)
    presence = PresenceTracker([r.mac for r in residents], tuning.absence_s,
                               tuning.arrival_valid_s, tuning.max_scan_gap_s)
    arrive(presence, (MAC_CAI,), arriving)  # Ana's phone arrives at t=700
    counter = itertools.count(1)
    decider = Decider(residents, presence, tuning, new_token=lambda: f"t{next(counter)}")
    gallery = Gallery({"Ana": unit(0)[None], "Bia": unit(1)[None], "Caio": unit(2)[None]})
    engine = FakeEngine([face(unit(0))] if faces is None else faces)
    door = door or FakeDoor()
    notifier = notifier or FakeNotifier()
    log = EventLog(tmp_path / "dados")
    app = App(cfg, engine, gallery, door, notifier, log, presence, decider,
              clock=lambda: start, wall=lambda: datetime(2026, 12, 17, 12, 0))
    return app, door, notifier, log, presence


def three_frames(app, t0=700.0):
    for i in range(3):
        app.process_frame(FRAME, t0 + 0.2 * i)


def test_resident_with_arrival_opens_after_three_frames(tmp_path):
    app, door, notifier, log, _ = build(tmp_path)
    app.process_frame(FRAME, 700.0)
    app.process_frame(FRAME, 700.2)
    assert door.opens == 0
    app.process_frame(FRAME, 700.4)
    assert door.opens == 1
    assert "Porta aberta para Ana." in notifier.texts()
    jpeg = notifier.sent[0][1]
    assert jpeg.startswith(b"\xff\xd8")  # full-frame JPEG attached
    assert [r["tipo"] for r in log.recent()] == ["abertura_automatica"]


def test_notifier_down_still_opens(tmp_path):
    app, door, notifier, log, _ = build(tmp_path, notifier=FakeNotifier(down=True))
    three_frames(app)
    assert door.opens == 1
    assert [r["tipo"] for r in log.recent()] == ["abertura_automatica"]


def test_door_error_sends_failure_notice(tmp_path):
    app, door, notifier, log, _ = build(tmp_path, door=FakeDoor(DoorError("tempo esgotado")))
    three_frames(app)
    assert ("Não consegui abrir a porta para Ana: tempo esgotado", None, "t1") in notifier.sent
    # the success notice and log belong to the failed open: never sent
    assert "Porta aberta para Ana." not in notifier.texts()
    assert [r["tipo"] for r in log.recent()] == ["falha_abrir"]


def test_unexpected_door_exception_is_a_failure(tmp_path):
    app, door, notifier, _, _ = build(tmp_path, door=FakeDoor(RuntimeError("bug")))
    three_frames(app)
    assert notifier.texts() == ["Não consegui abrir a porta para Ana: erro inesperado"]


def test_failed_scan_does_not_observe(tmp_path):
    app, _, _, _, presence = build(tmp_path)
    before = copy.deepcopy(vars(presence))
    app.process_presence(None, 720.0)
    assert vars(presence) == before
    app.process_presence({MAC_ANA}, 720.0)  # control: a real scan does observe
    assert vars(presence) != before


def test_video_loss_alert_once(tmp_path):
    app, _, notifier, _, _ = build(tmp_path, start=0.0)
    app.tick(301.0)
    app.tick(400.0)
    assert notifier.texts().count(VIDEO_LOST_TEXT) == 1
    assert VIDEO_LOST_TEXT == ("Sem vídeo do porteiro há 5 minutos. O reconhecimento está "
                               "parado; o porteiro e o Hik-Connect continuam funcionando.")
    assert (VIDEO_LOST_TEXT, None, None) in notifier.sent


def test_video_alert_rearms_after_frame(tmp_path):
    app, _, notifier, _, _ = build(tmp_path, faces=[], start=0.0)
    app.tick(301.0)
    app.process_frame(FRAME, 450.0)
    app.tick(700.0)
    assert notifier.texts().count(VIDEO_LOST_TEXT) == 1
    app.tick(751.0)
    assert notifier.texts().count(VIDEO_LOST_TEXT) == 2


def test_unknown_face_alerts_with_photo(tmp_path):
    app, door, notifier, _, _ = build(tmp_path, faces=[face(unit(5))])
    three_frames(app)
    assert door.opens == 0
    text, jpeg, token = notifier.sent[0]
    assert (text, token) == ("Pessoa desconhecida na porta.", "t1")
    assert jpeg.startswith(b"\xff\xd8")


def test_low_quality_faces_are_ignored(tmp_path):
    app, door, notifier, _, _ = build(tmp_path, faces=[face(unit(0), width=30)])
    three_frames(app)
    assert door.opens == 0
    assert notifier.sent == []


def test_doorbell_uses_latest_frame(tmp_path):
    app, _, notifier, _, _ = build(tmp_path, faces=[])
    app.process_frame(FRAME, 10.0)
    app.process_doorbell({"eventType": "other", "eventState": "active"}, 10.5)
    app.process_doorbell({"eventType": "doorbell", "eventState": "active"}, 11.0)
    app.tick(16.0)
    text, jpeg, token = notifier.sent[0]
    assert (text, token) == ("Campainha tocada.", "t1")
    assert jpeg.startswith(b"\xff\xd8")


def test_doorbell_without_recent_frame_has_no_photo(tmp_path):
    app, _, notifier, _, _ = build(tmp_path, faces=[])
    app.process_frame(FRAME, 10.0)
    app.process_doorbell({"eventType": "doorbell", "eventState": "active"}, 100.0)
    app.tick(105.0)
    assert ("Campainha tocada.", None, "t1") in notifier.sent


def test_button_press_opens_once(tmp_path):
    app, door, notifier, _, _ = build(tmp_path, faces=[face(unit(5))])
    three_frames(app)  # unknown alert issues token t1
    app.process_buttons([ButtonPressed(ANA_TID, "t1", "c1"),
                         ButtonPressed(ANA_TID, "t1", "c2")], 710.0)
    assert door.opens == 1
    assert notifier.answers == [("c1", "Abrindo a porta."),
                                ("c2", "Esta porta já foi aberta por este aviso.")]
    assert "Porta aberta por Ana." in notifier.texts()


def test_log_failure_does_not_block_other_actions(tmp_path):
    app, door, notifier, log, _ = build(tmp_path)

    def broken(entry, wall_time):
        raise OSError("disco cheio")

    log.record = broken
    three_frames(app)
    assert door.opens == 1
    assert "Porta aberta para Ana." in notifier.texts()


def test_purge_runs_at_start_then_daily(tmp_path):
    app, _, _, log, _ = build(tmp_path, faces=[], start=0.0)
    calls = []
    log.purge = lambda wall_time, days: calls.append(days) or 0
    app.tick(1.0)
    app.tick(2.0)
    assert calls == [30]
    app.tick(1.0 + 86400)
    assert calls == [30, 30]


def test_engine_error_does_not_escape(tmp_path):
    app, door, _, _, _ = build(tmp_path)

    def boom(frame):
        raise RuntimeError("modelo quebrado")

    app._engine.faces = boom
    app.process_frame(FRAME, 700.0)  # logged, not raised
    assert door.opens == 0


def test_missing_gallery_resident_warns(tmp_path, caplog):
    caplog.set_level("WARNING")
    tuning = Tuning()
    residents = [Resident("Ana", MAC_ANA, 1), Resident("Bia", MAC_BIA, 2)]
    cfg = Config(DeviceConfig("h", "u", "p"), "T", residents, tuning, tmp_path)
    presence = PresenceTracker([MAC_ANA, MAC_BIA], 600, 120, 90)
    App(cfg, FakeEngine([]), Gallery({"Ana": unit(0)[None]}), FakeDoor(), FakeNotifier(),
        EventLog(tmp_path / "d"), presence, Decider(residents, presence, tuning))
    assert "Bia" in caplog.text
