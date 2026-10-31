"""Idempotency for write endpoints (RULES C).

Usage in a lane router:

    from api.idempotency import idempotent
    key = idempotency_key(request_header, body.idempotency_key)
    return idempotent(patient_id, "w1/choose", key, lambda: do_booking(...))

Same (patient, route, key) replays the stored response instead of running `fn` again. The store is
in-process, so on serverless it only dedupes within one warm instance; the unique columns in the
database (e.g. appointment.idempotency_key) remain the authoritative guard and fn must still rely on them.
"""
import threading
import time
from collections.abc import Callable
from typing import Any

from api.errors import ApiError

_TTL_S = 24 * 3600
_lock = threading.Lock()
_store: dict[tuple[str, str, str], tuple[float, Any]] = {}


def idempotency_key(header: str | None, body_key: str | None) -> str:
    key = header or body_key
    if not key or len(key) > 128:
        raise ApiError(422, "invalid_request", "idempotency key required (Idempotency-Key header or idempotency_key)")
    return key


def idempotent(patient_id: str, route: str, key: str, fn: Callable[[], Any]) -> Any:
    k = (patient_id, route, key)
    now = time.time()
    with _lock:
        for old in [x for x, (t, _) in _store.items() if now - t > _TTL_S]:
            del _store[old]
        if k in _store:
            return _store[k][1]
    result = fn()  # not held under the lock: fn does I/O
    with _lock:
        return _store.setdefault(k, (now, result))[1]


def reset() -> None:
    """Test hook."""
    with _lock:
        _store.clear()
