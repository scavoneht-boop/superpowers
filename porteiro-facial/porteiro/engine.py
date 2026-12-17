"""InsightFace wrapper: BGR frame in, list of Face (L2-normalized embeddings) out."""
from __future__ import annotations

import numpy as np

from porteiro.voting import Face


class FaceEngine:
    def __init__(self, det_size: tuple[int, int] = (320, 320), root: str | None = None):
        # Lazy import: insightface/onnxruntime are heavy and only exist on the Mac.
        from insightface.app import FaceAnalysis

        kwargs = {"root": root} if root else {}
        self._app = FaceAnalysis(name="buffalo_s", providers=["CPUExecutionProvider"],
                                 allowed_modules=["detection", "recognition"], **kwargs)
        self._app.prepare(ctx_id=-1, det_size=det_size)

    def faces(self, frame_bgr: np.ndarray) -> list[Face]:
        out: list[Face] = []
        for f in self._app.get(frame_bgr):
            emb = getattr(f, "normed_embedding", None)
            if emb is None or f.kps is None:
                continue
            out.append(Face(
                bbox=tuple(float(x) for x in f.bbox),
                det_score=float(f.det_score),
                kps=np.asarray(f.kps, dtype=np.float32),
                embedding=np.asarray(emb, dtype=np.float32),
            ))
        return out
