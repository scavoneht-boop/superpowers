from pathlib import Path

import numpy as np
import pytest

from porteiro.gallery import CadastroError, Gallery
from porteiro.voting import Face


def unit(*v):
    a = np.array(v, dtype=float)
    return a / np.linalg.norm(a)


def vec_at(cos):
    # unit vector with given cosine to e1
    return unit(cos, np.sqrt(1 - cos**2), 0)


def gallery():
    return Gallery({"Ana": np.array([unit(1, 0, 0)]), "Bia": np.array([unit(0, 0, 1)])})


def test_match_above_threshold():
    assert gallery().match(vec_at(0.8), 0.5, 0.05) == ("Ana", pytest.approx(0.8, abs=1e-3))


def test_match_normalizes_query():
    assert gallery().match(vec_at(0.8) * 5, 0.5, 0.05)[0] == "Ana"


def test_match_below_threshold_is_unknown():
    name, score = gallery().match(vec_at(0.4), 0.5, 0.05)
    assert name is None and score == pytest.approx(0.4, abs=1e-3)


def test_ambiguous_is_unknown():
    g = Gallery({"Ana": np.array([unit(1, 0, 0)]), "Bia": np.array([unit(0, 1, 0)])})
    q = unit(0.62, 0.60, 0.0)
    q = q / np.linalg.norm(q)
    assert g.match(q, 0.5, 0.05)[0] is None


def test_single_person_skips_margin():
    g = Gallery({"Ana": np.array([unit(1, 0, 0)])})
    assert g.match(vec_at(0.8), 0.5, 0.05)[0] == "Ana"


def test_per_person_max_over_vectors():
    g = Gallery({"Ana": np.array([unit(0, 1, 0), unit(1, 0, 0)])})
    assert g.match(vec_at(0.8), 0.5, 0.05)[1] == pytest.approx(0.8, abs=1e-3)


def test_save_load_roundtrip(tmp_path):
    g = gallery()
    g.save(tmp_path / "g.npz")
    g2 = Gallery.load(tmp_path / "g.npz")
    assert set(g2.entries) == {"Ana", "Bia"}
    np.testing.assert_allclose(g2.entries["Ana"], g.entries["Ana"])


# --- build ---

def make_cadastro(tmp_path, spec):
    for person, files in spec.items():
        d = tmp_path / person
        d.mkdir(parents=True)
        for f in files:
            (d / f).write_bytes(b"x")
    return tmp_path


def fake_imread(path):
    return str(path)  # "image" is just its path


def make_embed(two_faces=(), no_faces=()):
    def embed(img):
        name = Path(img).name
        if name in no_faces:
            return []
        f = Face((0, 0, 100, 100), 0.9, np.zeros((5, 2)), np.array([3.0, 4.0, 0.0]))
        return [f, f] if name in two_faces else [f]
    return embed


def test_build_ok_normalizes(tmp_path):
    d = make_cadastro(tmp_path, {"Ana": ["a.jpg", "b.PNG", "c.jpeg", "notes.txt", ".hid.jpg"]})
    g = Gallery.build(make_embed(), d, imread=fake_imread)
    assert g.entries["Ana"].shape == (3, 3)
    assert np.linalg.norm(g.entries["Ana"][0]) == pytest.approx(1.0)


def test_build_rejects_photo_with_two_faces(tmp_path):
    d = make_cadastro(tmp_path, {"Ana": ["foto1.jpg", "foto2.jpg", "foto3.jpg"]})
    with pytest.raises(CadastroError, match="foto2.jpg"):
        Gallery.build(make_embed(two_faces={"foto2.jpg"}), d, imread=fake_imread)


def test_build_rejects_photo_without_face(tmp_path):
    d = make_cadastro(tmp_path, {"Ana": ["foto1.jpg", "foto2.jpg", "foto3.jpg"]})
    with pytest.raises(CadastroError, match="foto3.jpg"):
        Gallery.build(make_embed(no_faces={"foto3.jpg"}), d, imread=fake_imread)


def test_build_rejects_unreadable_image(tmp_path):
    d = make_cadastro(tmp_path, {"Ana": ["foto1.jpg", "foto2.jpg", "foto3.jpg"]})
    with pytest.raises(CadastroError, match="foto1.jpg"):
        Gallery.build(make_embed(), d, imread=lambda p: None)


def test_build_requires_three_photos(tmp_path):
    d = make_cadastro(tmp_path, {"Ana": ["a.jpg", "b.jpg"]})
    with pytest.raises(CadastroError, match="Ana"):
        Gallery.build(make_embed(), d, imread=fake_imread)


def test_match_nan_query_is_unknown():
    q = np.array([np.nan, 0.0, 0.0])
    assert gallery().match(q, 0.5, 0.05) == (None, 0.0)


def test_match_inf_query_is_unknown():
    q = np.array([np.inf, 0.0, 0.0])
    assert gallery().match(q, 0.5, 0.05) == (None, 0.0)


def test_build_normalizes_folder_name_to_nfc(tmp_path):
    import unicodedata
    nfd = unicodedata.normalize("NFD", "João")
    assert nfd != "João"
    d = make_cadastro(tmp_path, {nfd: ["a.jpg", "b.jpg", "c.jpg"]})
    g = Gallery.build(make_embed(), d, imread=fake_imread)
    assert list(g.entries) == [unicodedata.normalize("NFC", "João")]


def test_match_nan_stored_vector_is_unknown():
    g = Gallery({"Ana": np.array([unit(1, 0, 0)]),
                 "Bia": np.array([[np.nan, np.nan, np.nan]], dtype=np.float32)})
    assert g.match(vec_at(0.8), 0.5, 0.05) == (None, 0.0)
