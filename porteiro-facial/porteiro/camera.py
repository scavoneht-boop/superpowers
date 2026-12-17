"""RTSP reader thread that keeps only the latest frame."""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable

import cv2
import numpy as np

log = logging.getLogger(__name__)

_TIMEOUT_MS = 10000


def _open_capture(url: str):
    # RTSP over TCP: fewer broken frames on Wi-Fi/long cables than UDP.
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
    return cv2.VideoCapture(url, cv2.CAP_FFMPEG,
                            [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, _TIMEOUT_MS,
                             cv2.CAP_PROP_READ_TIMEOUT_MSEC, _TIMEOUT_MS])


class FrameSource:
    """Never logs the URL (it carries the password)."""

    def __init__(self, url: str, open_capture: Callable = _open_capture,
                 clock: Callable[[], float] = time.monotonic,
                 max_backoff_s: float = 30.0):
        self._url = url
        self._open = open_capture
        self._clock = clock
        self._max_backoff_s = max_backoff_s
        self._lock = threading.Lock()
        self._latest: tuple[np.ndarray, float] | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="camera", daemon=True)
        self._thread.start()

    def latest(self) -> tuple[np.ndarray, float] | None:
        with self._lock:
            return self._latest

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _loop(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            cap = None
            try:
                cap = self._open(self._url)
                if cap is None or not cap.isOpened():
                    log.warning("camera: não consegui abrir o vídeo RTSP")
                else:
                    while not self._stop.is_set():
                        ok, frame = cap.read()
                        if not ok or frame is None:
                            log.warning("camera: vídeo RTSP interrompido")
                            break
                        with self._lock:
                            self._latest = (frame, self._clock())
                        backoff = 1.0
            except Exception:  # noqa: BLE001 - the reader thread must never die
                log.exception("camera: erro lendo o vídeo")
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:  # noqa: BLE001
                        pass
            if self._stop.wait(backoff):
                return
            backoff = min(backoff * 2, self._max_backoff_s)
