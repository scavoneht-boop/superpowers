"""SQLite event log with photo retention."""
from __future__ import annotations

import os
import sqlite3
import threading
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from porteiro.decision import Log

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS eventos(
  id INTEGER PRIMARY KEY,
  quando TEXT NOT NULL,
  tipo TEXT NOT NULL,
  nome TEXT,
  pontuacao REAL,
  celular_chegou INTEGER,
  abriu INTEGER NOT NULL,
  por_telegram_id INTEGER,
  foto TEXT
)
"""


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.astimezone()


class EventLog:
    def __init__(self, data_dir: Path):
        self._dir = Path(data_dir)
        self._dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._photos = self._dir / "fotos"
        self._photos.mkdir(mode=0o700, exist_ok=True)
        os.chmod(self._photos, 0o700)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._dir / "eventos.db", check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute(_SCHEMA)
            self._conn.commit()
        os.chmod(self._dir / "eventos.db", 0o600)

    def record(self, entry: Log, wall_time: datetime) -> None:
        foto = None
        if entry.jpeg:
            day = self._photos / wall_time.strftime("%Y-%m-%d")
            day.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(day, 0o700)
            path = day / f"{uuid.uuid4()}.jpg"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(entry.jpeg)
            foto = path.relative_to(self._dir).as_posix()
        phone = None if entry.phone_arrived is None else int(entry.phone_arrived)
        quando = _aware(wall_time).astimezone(timezone.utc).isoformat()
        try:
            with self._lock:
                self._conn.execute(
                    "INSERT INTO eventos(quando,tipo,nome,pontuacao,celular_chegou,abriu,"
                    "por_telegram_id,foto) VALUES(?,?,?,?,?,?,?,?)",
                    (quando, entry.kind, entry.name, entry.score, phone,
                     int(entry.opened), entry.by_telegram_id, foto),
                )
                self._conn.commit()
        except Exception:
            if foto:
                try:
                    (self._dir / foto).unlink()
                except OSError:
                    pass
            raise

    def purge(self, wall_time: datetime, retention_days: int) -> int:
        cutoff = _aware(wall_time) - timedelta(days=retention_days)
        with self._lock:
            rows = self._conn.execute("SELECT id, quando, foto FROM eventos").fetchall()
            old = []
            for r in rows:
                try:
                    when = _aware(datetime.fromisoformat(r["quando"]))
                except (ValueError, TypeError):
                    log.warning("eventlog: skipping row %s with bad quando %r", r["id"], r["quando"])
                    continue
                if when < cutoff:
                    old.append(r)
            root = self._photos.resolve()
            for r in old:
                if r["foto"]:
                    self._remove_photo(self._dir / r["foto"], root)
            self._conn.executemany("DELETE FROM eventos WHERE id=?", [(r["id"],) for r in old])
            self._conn.commit()
        return len(old)

    def _remove_photo(self, path: Path, root: Path) -> None:
        # Never follow symlinks or touch anything outside data_dir/fotos.
        try:
            if path.is_symlink() or not path.is_file():
                return
            if root not in path.resolve().parents:
                return
            path.unlink()
            parent = path.parent
            if parent.resolve() != root:
                try:
                    parent.rmdir()
                except OSError:
                    pass
        except OSError:
            pass

    def recent(self, limit: int = 20) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM eventos ORDER BY quando DESC, id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]
