"""Face quality filter and multi-frame voting."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np


@dataclass
class Face:
    bbox: tuple[float, float, float, float]
    det_score: float
    kps: np.ndarray  # (5, 2): l-eye, r-eye, nose, l-mouth, r-mouth
    embedding: np.ndarray


@dataclass
class FrameResult:
    names: list[str | None]  # one per quality face; None = unknown
    scores: list[float]


@dataclass
class VoteOutcome:
    name: str | None
    score: float
    companion: bool


def face_quality_ok(face: Face, min_px: int, min_det: float, max_yaw: float) -> bool:
    x1, _, x2, _ = face.bbox
    if x2 - x1 < min_px or face.det_score < min_det:
        return False
    l_eye, r_eye, nose = face.kps[0], face.kps[1], face.kps[2]
    eye_dist = abs(float(r_eye[0] - l_eye[0]))
    if eye_dist <= 0:
        return False
    eyes_mid_x = (float(l_eye[0]) + float(r_eye[0])) / 2
    return abs(float(nose[0]) - eyes_mid_x) / eye_dist <= max_yaw


class FrameVoter:
    def __init__(self, window: int, min_votes: int, reset_after_s: float = 2.0):
        self._frames: deque[FrameResult] = deque(maxlen=window)
        self._min_votes = min_votes
        self._reset_after_s = reset_after_s
        self._last_face_at: float | None = None

    def push(self, result: FrameResult, now: float) -> VoteOutcome | None:
        if not result.names:
            return None
        if self._last_face_at is not None and now - self._last_face_at > self._reset_after_s:
            self._frames.clear()
        self._last_face_at = now
        self._frames.append(result)

        per_name: dict[str, list[float]] = {}
        unknown_frames = 0
        only_unknown_frames = 0
        unknown_scores: list[float] = []
        for fr in self._frames:
            best: dict[str, float] = {}
            has_unknown = False
            for name, score in zip(fr.names, fr.scores):
                if name is None:
                    has_unknown = True
                    unknown_scores.append(score)
                else:
                    best[name] = max(score, best.get(name, score))
            for name, score in best.items():
                per_name.setdefault(name, []).append(score)
            if has_unknown:
                unknown_frames += 1
                if not best:
                    only_unknown_frames += 1

        candidates = {n: s for n, s in per_name.items() if len(s) >= self._min_votes}
        if candidates:
            name = max(candidates, key=lambda n: (len(candidates[n]), float(np.mean(candidates[n]))))
            return VoteOutcome(name, float(np.mean(candidates[name])),
                               unknown_frames >= self._min_votes)
        if only_unknown_frames >= self._min_votes:
            return VoteOutcome(None, max(unknown_scores), False)
        return None
