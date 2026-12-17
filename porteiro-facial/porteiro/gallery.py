"""Resident face embeddings: storage, building from photos, matching."""
from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Callable

import numpy as np

from porteiro.voting import Face

MIN_PHOTOS = 3
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


class CadastroError(Exception):
    pass


def _normalize(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float32)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n == 0, 1, n)


class Gallery:
    def __init__(self, entries: dict[str, np.ndarray]):
        self.entries = entries

    def match(self, embedding: np.ndarray, threshold: float, margin: float) -> tuple[str | None, float]:
        raw = np.asarray(embedding, dtype=np.float32)
        if not np.all(np.isfinite(raw)):
            return None, 0.0
        q = _normalize(raw)
        raw_scores = [(float(np.max(vecs @ q)), name) for name, vecs in self.entries.items()]
        if any(not np.isfinite(sc) for sc, _ in raw_scores):
            return None, 0.0
        scored = sorted(raw_scores, reverse=True)
        if not scored:
            return None, 0.0
        best, name = scored[0]
        if best < threshold:
            return None, best
        if len(scored) > 1 and best - scored[1][0] < margin:
            return None, best
        return name, best

    def save(self, path: Path) -> None:
        with open(path, "wb") as f:  # file object: np.savez must not append ".npz"
            np.savez(f, **self.entries)

    @classmethod
    def load(cls, path: Path) -> "Gallery":
        with np.load(path) as data:
            return cls({k: data[k] for k in data.files})

    @classmethod
    def build(cls, embed: Callable[[np.ndarray], list[Face]], cadastro_dir: Path,
              imread=None) -> "Gallery":
        if imread is None:
            import cv2  # lazy: keep module import light
            imread = cv2.imread
        entries: dict[str, np.ndarray] = {}
        for person_dir in sorted(p for p in Path(cadastro_dir).iterdir()
                                 if p.is_dir() and not p.name.startswith(".")):
            vecs = []
            photos = sorted(p for p in person_dir.iterdir()
                            if p.is_file() and not p.name.startswith(".")
                            and p.suffix.lower() in IMAGE_EXTS)
            for photo in photos:
                img = imread(str(photo))
                if img is None:
                    raise CadastroError(f"{person_dir.name}: não consegui ler {photo.name}")
                faces = embed(img)
                if len(faces) != 1:
                    raise CadastroError(
                        f"{person_dir.name}: {photo.name} tem {len(faces)} rostos (precisa ter exatamente 1)")
                vecs.append(faces[0].embedding)
            if len(vecs) < MIN_PHOTOS:
                raise CadastroError(
                    f"{person_dir.name}: apenas {len(vecs)} fotos utilizáveis (mínimo {MIN_PHOTOS})")
            entries[unicodedata.normalize("NFC", person_dir.name)] = _normalize(np.array(vecs))
        if not entries:
            raise CadastroError(f"nenhuma pasta de morador em {cadastro_dir}")
        return cls(entries)
