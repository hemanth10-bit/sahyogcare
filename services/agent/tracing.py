"""Observability (ADR-21): Langfuse traces with metadata only. Off unless the keys are set; never raises.

Nothing identified goes in. Spans never get `input` or `output`, and every metadata value passes `clean()`:
numbers, booleans and short tokens only. A prompt, a transcript, a name or a sentence becomes "[withheld]".
"""

import logging
import os
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

log = logging.getLogger("sahyog.tracing")

_TOKEN = re.compile(r"^[A-Za-z0-9_.:/\-]{1,40}$")
# model names such as "@cf/baai/bge-m3" or "vendor/model:free" carry an "@" or run longer; still no spaces
_MODEL = re.compile(r"^[@A-Za-z0-9_.:/\-]{1,80}$")
WITHHELD = "[withheld]"
SKIP_PATHS = {"/health", "/config"}

# The innermost Langfuse span we opened: (trace id, span id). Parents are passed explicitly rather than read from
# OpenTelemetry's current span, because the web framework opens its own spans in between that Langfuse does not
# export, which would leave our children pointing at a parent that does not exist.
_current: ContextVar[tuple[str, str] | None] = ContextVar("sahyog_trace", default=None)

_lock = threading.Lock()
_client: Any = None
_tried = False


def clean(meta: dict[str, Any]) -> dict[str, Any]:
    """The only way metadata reaches a span. Free text cannot pass: it has spaces or is too long."""
    out: dict[str, Any] = {}
    for k, v in meta.items():
        if v is None or isinstance(v, bool | int | float):
            out[k] = v
        elif isinstance(v, str):
            out[k] = v if _TOKEN.match(v) else WITHHELD
        elif isinstance(v, list | tuple):
            out[k] = [
                x if isinstance(x, str) and _TOKEN.match(x) else WITHHELD
                for x in v[:10]
            ]
        # anything else (dicts, objects, bytes) is dropped
    return out


def enabled() -> bool:
    return bool(_get())


def _get() -> Any:
    global _client, _tried
    if _client is not None or _tried:
        return _client
    with _lock:
        if _client is None and not _tried:
            _tried = True
            if (
                os.environ.get("TRACING", "on") != "off"
                and os.environ.get("LANGFUSE_PUBLIC_KEY")
                and os.environ.get("LANGFUSE_SECRET_KEY")
            ):
                try:
                    from langfuse import Langfuse

                    _client = Langfuse(
                        base_url=os.environ.get(
                            "LANGFUSE_HOST", "https://cloud.langfuse.com"
                        ),
                        environment=os.environ.get("VERCEL_ENV", "local"),
                        release=(os.environ.get("VERCEL_GIT_COMMIT_SHA") or "")[:12]
                        or None,
                    )
                except Exception:  # noqa: BLE001 - tracing must never stop the app
                    log.error("langfuse could not start; tracing is off")
    return _client


def configure(client: Any) -> None:
    """Tests: use this client (or None for off) instead of reading the environment."""
    global _client, _tried
    _client, _tried = client, True


def reset() -> None:
    global _client, _tried
    _client, _tried = None, False


class Obs:
    """What a traced block can add. All methods are safe to call when tracing is off or failing."""

    def __init__(self, handle: Any = None):
        self._h = handle

    def _update(self, **kw: Any) -> None:
        if self._h is None or not kw:
            return
        try:
            self._h.update(**kw)
        except Exception:  # noqa: BLE001 - tracing must never break the caller
            log.debug("tracing update failed")

    def set(self, **meta: Any) -> None:
        self._update(metadata=clean(meta))

    def usage(
        self,
        *,
        input: int | None = None,
        output: int | None = None,
        cost: float | None = None,
    ) -> None:
        kw: dict[str, Any] = {}
        try:
            counts = {
                k: int(v)
                for k, v in (("input", input), ("output", output))
                if v is not None
            }
            if counts:
                kw["usage_details"] = counts
            if cost is not None:
                kw["cost_details"] = {"total": float(cost)}
        except (TypeError, ValueError):
            return  # a provider sent something odd: skip the numbers, keep the call
        self._update(**kw)

    def fail(self, kind: str) -> None:
        self._update(
            level="ERROR", status_message=kind if _TOKEN.match(kind) else WITHHELD
        )


@contextmanager
def observation(
    name: str,
    *,
    as_type: str = "span",
    trace_id: str | None = None,
    root: bool = False,
    model: str | None = None,
    **meta: Any,
) -> Iterator[Obs]:
    """A span, generation or embedding in the current trace (or a new trace keyed by `trace_id`).
    `root=True` always starts the trace for `trace_id` (an API request), whatever span happens to be open.
    The body's own exceptions pass through untouched; only tracing's own failures are swallowed."""
    client = _get()
    cm = handle = None
    if client is not None:
        try:
            kw: dict[str, Any] = {
                "name": name,
                "as_type": as_type,
                "metadata": clean(meta),
            }
            if model:
                kw["model"] = model if _MODEL.match(model) else WITHHELD
            parent = None if root else _current.get()
            if parent:
                kw["trace_context"] = {
                    "trace_id": parent[0],
                    "parent_span_id": parent[1],
                }
            elif trace_id:
                kw["trace_context"] = {
                    "trace_id": client.create_trace_id(seed=trace_id)
                }
            cm = client.start_as_current_observation(**kw)
            handle = cm.__enter__()
        except Exception:  # noqa: BLE001
            log.error("tracing start failed trace=%s", trace_id)
            cm = handle = None
    token = None
    if handle is not None:
        try:
            token = _current.set((handle.trace_id, handle.id))
        except Exception:  # noqa: BLE001
            token = None
    try:
        yield Obs(handle)
    except BaseException as e:
        if handle is not None:
            Obs(handle).fail(type(e).__name__)
        _reset(token)
        _close(cm, type(e), e)
        raise
    else:
        _reset(token)
        _close(cm, None, None)


def _reset(token: Any) -> None:
    if token is not None:
        try:
            _current.reset(token)
        except (
            ValueError
        ):  # reset from another context: leave it, the next request starts clean
            pass


def _close(cm: Any, et: Any, ev: Any) -> None:
    if cm is not None:
        try:
            cm.__exit__(et, ev, None)
        except Exception:  # noqa: BLE001
            log.error("tracing close failed")


def event(name: str, **meta: Any) -> None:
    """A point-in-time marker in the current trace (a guard fired, a gate blocked). Counts and codes only."""
    client = _get()
    if client is None:
        return
    try:
        kw: dict[str, Any] = {"name": name, "metadata": clean(meta)}
        parent = _current.get()
        if parent:
            kw["trace_context"] = {
                "trace_id": parent[0],
                "parent_span_id": parent[1],
            }
        client.create_event(**kw)
    except Exception:  # noqa: BLE001
        log.error("tracing event failed")


def flush() -> None:
    """Serverless: send what is buffered before the instance can freeze."""
    client = _get()
    if client is not None:
        try:
            client.flush()
        except Exception:  # noqa: BLE001
            log.error("tracing flush failed")


def check() -> int:
    """`uv run python -m services.agent.tracing`: one test trace, so you can see it in Langfuse. Prints no keys."""
    client = _get()
    if client is None:
        print("tracing is off: set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY (and not TRACING=off)")
        return 1
    try:
        ok = bool(client.auth_check())
    except Exception:  # noqa: BLE001
        ok = False
    if not ok:
        print("Langfuse rejected the keys or could not be reached (check LANGFUSE_HOST and the region)")
        return 1
    with observation("tracing.check", trace_id="tracing-check", root=True, kind="manual_check"):
        event("tracing.check.event", n=1)
    flush()
    print("sent a test trace named tracing.check; look for it in your Langfuse project")
    return 0


if __name__ == "__main__":
    raise SystemExit(check())
