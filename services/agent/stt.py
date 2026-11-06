"""Speech to text for the doctor's dictation (ADR-20 addendum 2): Whisper on Cloudflare Workers AI, the same
account as the embeddings (ADR-03). Fake for tests and local work.

Audio is held in memory for one request and never written to disk or the database, so there is nothing to
retain or delete (S9). It does leave the process, so this is for synthetic dictation only until the scrubber
exists (S8). Cloudflare lists this model as zero data retention; that is their statement, not something checked here.
"""

import base64
import os
from typing import Protocol

import httpx

MAX_AUDIO_BYTES = 3_000_000  # a 30-60 s browser chunk is under 1 MB; Vercel rejects bodies over 4.5 MB


class Transcriber(Protocol):
    def transcribe(self, audio: bytes) -> str: ...


class FakeTranscriber:
    """Returns a fixed sentence (or STT_FAKE_TEXT) whatever the audio is. It does not listen."""

    def transcribe(self, audio: bytes) -> str:
        return os.environ.get(
            "STT_FAKE_TEXT",
            "Plan: paracetamol 500 milligram three times a day for five days.",
        )


class CloudflareWhisper:
    MODEL = "@cf/openai/whisper-large-v3-turbo"

    def __init__(
        self,
        account_id: str | None = None,
        token: str | None = None,
        http: httpx.Client | None = None,
    ):
        self.account = account_id or os.environ["CLOUDFLARE_ACCOUNT_ID"]
        self.token = token or os.environ["CLOUDFLARE_API_TOKEN"]
        self.http = http or httpx.Client()

    def transcribe(self, audio: bytes) -> str:
        r = self.http.post(
            f"https://api.cloudflare.com/client/v4/accounts/{self.account}/ai/run/{self.MODEL}",
            json={"audio": base64.b64encode(audio).decode(), "task": "transcribe"},
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=60,
        )
        r.raise_for_status()
        return (r.json().get("result") or {}).get("text", "").strip()


def get_transcriber() -> Transcriber:
    if os.environ.get("STT_BACKEND", "fake") == "cloudflare":
        return CloudflareWhisper()
    return FakeTranscriber()
