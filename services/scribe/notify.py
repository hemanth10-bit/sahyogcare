"""Mock SMS for the scribe: logs ids only. No phone number, name or message text is logged (identified data)."""

import logging

log = logging.getLogger("sahyog.sms")
SENT: list[dict] = []  # test visibility; process-local, ids only


def send_note_signed(*, note_id: str, tests_ordered: bool, trace_id: str) -> None:
    """E5-7: the patient hears that tests were ordered, after (never before) the note is signed."""
    SENT.append(
        {"note_id": note_id, "tests_ordered": tests_ordered, "trace_id": trace_id}
    )
    log.info(
        "mock-sms note_signed note_id=%s tests=%s trace_id=%s",
        note_id,
        tests_ordered,
        trace_id,
    )
