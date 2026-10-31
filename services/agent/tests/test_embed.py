import math

from services.agent.embed import DIMS, FakeEmbedder, get_embedder


def dot(u, v):
    return sum(x * y for x, y in zip(u, v))


def test_fake_embedder_shape_norm_determinism():
    a, b = FakeEmbedder().embed(["chest pain", "chest pain"])
    assert len(a) == DIMS == 1024 and a == b
    assert abs(math.sqrt(dot(a, a)) - 1) < 1e-9


def test_shared_words_are_closer():
    q, near, far = FakeEmbedder().embed(["fasting glucose result", "glucose result high", "knee x-ray report"])
    assert dot(q, near) > dot(q, far)


def test_default_is_fake(monkeypatch):
    monkeypatch.delenv("EMBED_BACKEND", raising=False)
    assert isinstance(get_embedder(), FakeEmbedder)
