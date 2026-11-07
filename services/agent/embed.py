"""Embeddings (ADR-03): bge-m3 on Cloudflare Workers AI, 1,024 dims. Fake for tests and local work."""
import hashlib
import math
import os
from typing import Protocol

import httpx

from . import tracing

DIMS = 1024


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FakeEmbedder:
    """Hash-based bag of tokens: same text gives the same vector; shared words give positive similarity."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    @staticmethod
    def _one(text: str) -> list[float]:
        v = [0.0] * DIMS
        for tok in text.lower().split() or [""]:
            h = int.from_bytes(hashlib.sha256(tok.encode()).digest()[:8], "big")
            v[h % DIMS] += 1.0 if (h >> 63) else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


class CloudflareEmbedder:
    MODEL = "@cf/baai/bge-m3"

    def __init__(self, account_id: str | None = None, token: str | None = None, http: httpx.Client | None = None):
        self.account = account_id or os.environ["CLOUDFLARE_ACCOUNT_ID"]
        self.token = token or os.environ["CLOUDFLARE_API_TOKEN"]
        self.http = http or httpx.Client()

    def embed(self, texts: list[str]) -> list[list[float]]:
        with tracing.observation("embed", as_type="embedding", model=self.MODEL, texts=len(texts)) as obs:
            vecs = self._embed(texts)
            obs.set(outcome="ok", dims=DIMS)
            return vecs

    def _embed(self, texts: list[str]) -> list[list[float]]:
        r = self.http.post(
            f"https://api.cloudflare.com/client/v4/accounts/{self.account}/ai/run/{self.MODEL}",
            json={"text": texts}, headers={"Authorization": f"Bearer {self.token}"}, timeout=30)
        r.raise_for_status()
        vecs = r.json()["result"]["data"]
        if any(len(v) != DIMS for v in vecs):
            raise ValueError(f"expected {DIMS} dims")
        return vecs


def get_embedder() -> Embedder:
    if os.environ.get("EMBED_BACKEND", "fake") == "cloudflare":
        return CloudflareEmbedder()
    return FakeEmbedder()
