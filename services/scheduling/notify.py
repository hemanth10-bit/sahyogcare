"""Mock SMS gateway: logs only. No phone number, name or message body is logged (identified data)."""

from __future__ import annotations

import logging

log = logging.getLogger("sahyog.sms")
SENT: list[dict] = []  # test/eval visibility; process-local, holds ids only


def send_booking_sms(*, booking_id: str, trace_id: str) -> None:
    SENT.append({"booking_id": booking_id, "trace_id": trace_id})
    log.info(
        "mock-sms booking_confirmation booking_id=%s trace_id=%s", booking_id, trace_id
    )
