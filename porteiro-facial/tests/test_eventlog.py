import os
import stat
from datetime import datetime, timedelta, timezone

from porteiro.decision import Log
from porteiro.eventlog import EventLog

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)


def test_record_with_photo(tmp_path):
    log = EventLog(tmp_path)
    log.record(Log("aberto", name="Ana", score=0.7, phone_arrived=True, opened=True,
                   by_telegram_id=5, jpeg=b"jpegdata"), NOW)
    row = log.recent()[0]
    assert row["tipo"] == "aberto" and row["nome"] == "Ana"
    assert row["abriu"] == 1 and row["celular_chegou"] == 1 and row["por_telegram_id"] == 5
    assert row["foto"].startswith("fotos/2026-12-17/")
    f = tmp_path / row["foto"]
    assert f.read_bytes() == b"jpegdata"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(f.parent).st_mode) == 0o700


def test_record_without_photo(tmp_path):
    log = EventLog(tmp_path)
    log.record(Log("campainha"), NOW)
    row = log.recent()[0]
    assert row["foto"] is None and row["abriu"] == 0 and row["celular_chegou"] is None


def test_purge_removes_old_rows_and_files(tmp_path):
    log = EventLog(tmp_path)
    log.record(Log("a", jpeg=b"old"), NOW - timedelta(days=31))
    log.record(Log("b", jpeg=b"new"), NOW - timedelta(days=29))
    old = [r for r in log.recent() if r["tipo"] == "a"][0]
    new = [r for r in log.recent() if r["tipo"] == "b"][0]
    assert log.purge(NOW, 30) == 1
    assert [r["tipo"] for r in log.recent()] == ["b"]
    assert not (tmp_path / old["foto"]).exists()
    assert not (tmp_path / old["foto"]).parent.exists()
    assert (tmp_path / new["foto"]).exists()


def test_purge_ignores_paths_outside_photos(tmp_path):
    log = EventLog(tmp_path)
    victim = tmp_path / "segredo.txt"
    victim.write_text("x")
    log.record(Log("a"), NOW - timedelta(days=40))
    log._conn.execute("UPDATE eventos SET foto='../segredo.txt'")
    log._conn.commit()
    assert log.purge(NOW, 30) == 1
    assert victim.exists()


def test_recent_orders_newest_first(tmp_path):
    log = EventLog(tmp_path)
    log.record(Log("um"), NOW - timedelta(hours=2))
    log.record(Log("tres"), NOW)
    log.record(Log("dois"), NOW - timedelta(hours=1))
    assert [r["tipo"] for r in log.recent()] == ["tres", "dois", "um"]
    assert len(log.recent(limit=2)) == 2


def test_photos_dir_is_private(tmp_path):
    EventLog(tmp_path)
    assert stat.S_IMODE(os.stat(tmp_path / "fotos").st_mode) == 0o700


def test_failed_insert_removes_photo(tmp_path):
    import pytest
    log = EventLog(tmp_path)
    log._conn.execute(
        "CREATE TRIGGER boom BEFORE INSERT ON eventos "
        "BEGIN SELECT RAISE(ABORT, 'boom'); END")
    with pytest.raises(Exception):
        log.record(Log("a", jpeg=b"x"), NOW)
    assert list((tmp_path / "fotos").rglob("*.jpg")) == []


def test_purge_skips_unparseable_quando(tmp_path):
    log = EventLog(tmp_path)
    log.record(Log("ruim"), NOW - timedelta(days=40))
    log.record(Log("velho"), NOW - timedelta(days=40))
    log._conn.execute("UPDATE eventos SET quando='lixo' WHERE tipo='ruim'")
    log._conn.commit()
    assert log.purge(NOW, 30) == 1
    assert [r["tipo"] for r in log.recent()] == ["ruim"]


def test_quando_stored_in_utc(tmp_path):
    log = EventLog(tmp_path)
    tz = timezone(timedelta(hours=-3))
    log.record(Log("a"), datetime(2026, 12, 17, 9, 0, tzinfo=tz))
    assert log.recent()[0]["quando"] == "2026-12-17T12:00:00+00:00"
