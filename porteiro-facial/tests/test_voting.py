import numpy as np
import pytest

from porteiro.voting import Face, FrameResult, FrameVoter, VoteOutcome, face_quality_ok


def make_face(width=100, det=0.9, nose_dx=0.0):
    kps = np.array([[40, 50], [60, 50], [50 + nose_dx, 60], [42, 70], [58, 70]], dtype=float)
    return Face((0.0, 0.0, float(width), float(width)), det, kps, np.ones(4))


def test_quality_ok():
    assert face_quality_ok(make_face(), 60, 0.6, 0.35)


def test_quality_rejects_small_face():
    assert not face_quality_ok(make_face(width=40), 60, 0.6, 0.35)


def test_quality_rejects_low_det_score():
    assert not face_quality_ok(make_face(det=0.5), 60, 0.6, 0.35)


def test_quality_rejects_turned_face():
    # eye dist 20, nose 10 px off midpoint -> ratio 0.5
    assert not face_quality_ok(make_face(nose_dx=10), 60, 0.6, 0.35)


def test_voter_needs_majority():
    v = FrameVoter(5, 3)
    assert v.push(FrameResult(["Ana"], [0.7]), 0.0) is None
    assert v.push(FrameResult(["Ana"], [0.7]), 0.1) is None
    assert v.push(FrameResult(["Ana"], [0.7]), 0.2) == VoteOutcome("Ana", pytest.approx(0.7), False)


def test_voter_companion():
    v = FrameVoter(5, 3)
    out = None
    for i in range(3):
        out = v.push(FrameResult(["Ana", None], [0.7, 0.3]), i * 0.1)
    assert out == VoteOutcome("Ana", pytest.approx(0.7), True)


def test_voter_unknown():
    v = FrameVoter(5, 3)
    out = None
    for i, s in enumerate([0.2, 0.4, 0.3]):
        out = v.push(FrameResult([None], [s]), i * 0.1)
    assert out == VoteOutcome(None, pytest.approx(0.4), False)


def test_voter_resets_after_gap():
    v = FrameVoter(5, 3)
    v.push(FrameResult(["Ana"], [0.7]), 0.0)
    v.push(FrameResult(["Ana"], [0.7]), 0.1)
    assert v.push(FrameResult(["Ana"], [0.7]), 3.1) is None


def test_voter_mixed_does_not_decide():
    v = FrameVoter(5, 3)
    outs = [v.push(FrameResult([n], [0.7]), i * 0.1)
            for i, n in enumerate(["Ana", "Bia", None, "Ana", "Bia"])]
    assert all(o is None for o in outs)


def test_voter_empty_frames_not_added():
    v = FrameVoter(5, 3)
    v.push(FrameResult(["Ana"], [0.7]), 0.0)
    v.push(FrameResult([], []), 0.1)
    v.push(FrameResult(["Ana"], [0.7]), 0.2)
    assert v.push(FrameResult(["Ana"], [0.7]), 0.3) is not None


def test_voter_tie_goes_to_higher_mean():
    v = FrameVoter(6, 3)
    out = None
    for i, (n, s) in enumerate([("Ana", .6), ("Bia", .8)] * 3):
        out = v.push(FrameResult([n], [s]), i * 0.1)
    assert out.name == "Bia"


def test_voter_mean_score_of_name():
    v = FrameVoter(5, 3)
    out = None
    for i, s in enumerate([0.6, 0.7, 0.8]):
        out = v.push(FrameResult(["Ana"], [s]), i * 0.1)
    assert out.score == pytest.approx(0.7)
