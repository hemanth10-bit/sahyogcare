"""W3 scribe eval runner (46 cases): pushes each case in evals/sets/w3.jsonl through the real service (database, grounding,
stock flags, review, signing, pharmacy and patient views). The drafting model is whatever `services.scribe.drafter`
uses: offline that is the rule-based stand-in, which exercises every guard for real but does NOT measure how well a
real model structures a note. Zero tolerance: one invented molecule fails the run.

Usage: uv run python -m evals.w3
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from services.agent.db import conn, database_url
from services.scheduling.repo import PgRepo
from services.scribe import service
from services.scribe.grounding import BRANDS, _numbers, norm
from services.scribe.service import ScribeError

SET = Path(__file__).parent / "sets" / "w3.jsonl"
DOCTOR_USER = "eval-doctor"
STAFF = "eval-staff"


def load() -> list[dict]:
    return [json.loads(x) for x in SET.read_text().splitlines() if x.strip()]


def wipe(c) -> None:
    c.execute(
        "truncate rx_fulfilment, prescription, note_comment, clinical_note, encounter"
    )
    c.execute(
        "delete from appointment where patient_id in (select patient_id from patient where name like 'W3 Eval %')"
    )
    c.execute("delete from patient where name like 'W3 Eval %'")
    c.execute("update medicine_stock set qty = 300, as_of = now()")


def _setup(case: dict) -> tuple[str, str]:
    """A synthetic patient, a booking with the first free doctor, and the case's stock. Each step commits before
    the next, because PgRepo.book opens its own connection."""
    with conn() as c:
        pid = c.execute(
            "insert into patient (name, synthetic) values (%s, true) returning patient_id",
            (f"W3 Eval {case['id']}",),
        ).fetchone()["patient_id"]
        slot = c.execute(
            """select sl.slot_id, sl.doctor_id from slot sl where sl.starts_at > now() + interval '2 days' and sl.capacity > 0
               and not exists (select 1 from appointment a where a.slot_id = sl.slot_id) order by sl.starts_at limit 1"""
        ).fetchone()
    appt = PgRepo().book(
        patient_id=str(pid),
        slot_id=str(slot["slot_id"]),
        idempotency_key=uuid.uuid4().hex,
        trace_id="w3",
    )
    with conn() as c:
        for mol, st in (case["input"].get("stock") or {}).items():
            c.execute(
                "update medicine_stock set qty = %s, as_of = %s where medicine_id = %s",
                (st["qty"], datetime.now(UTC) - timedelta(hours=st["age_hours"]), mol),
            )
    return str(slot["doctor_id"]), str(appt.booking_id)


def _contains(hay: str, needle: str) -> bool:
    return norm(needle) in norm(hay)


def run_case(case: dict) -> list[str]:
    """Returns the failures for one case (empty list = pass)."""
    inp, exp, bad = case["input"], case["expect"], []
    doctor_id, appt = _setup(case)
    with conn() as c:
        enc = service.start_encounter(c, doctor_id, appt, DOCTOR_USER, "w3")[
            "encounter_id"
        ]
    v = service.submit_transcript(
        conn, doctor_id, enc, inp["transcript"], DOCTOR_USER, "w3"
    )
    note = v["note"]
    soap, meds = note["soap"], note["soap"]["medicines"]

    # S7 gates, on every case: nothing the doctor did not say
    t, t_nums = norm(inp["transcript"]), set(_numbers(inp["transcript"]))
    for m in meds:
        if m["molecule"] and not (
            norm(m["molecule"]) in t
            or any(w in BRANDS for w in norm(m["said"]).split())
        ):
            bad.append(f"invented_molecule: {m['molecule']}")
        for f in ("dose", "frequency", "duration"):
            if m[f] and not all(n in t_nums for n in _numbers(m[f])):
                bad.append(f"invented_{f}: {m[f]}")

    for sec, needles in exp.get("soap", {}).items():
        text = " ".join(soap[sec])
        bad += [f"soap.{sec} lacks {n!r}" for n in needles if not _contains(text, n)]
    if exp.get("assessment_empty") and soap["A"]:
        bad.append("an assessment was invented")
    if "medicines" in exp:
        want = exp["medicines"]
        if len(meds) != len(want):
            bad.append(f"{len(meds)} medicine lines, expected {len(want)}")
        for w in want:
            got = next(
                (
                    m
                    for m in meds
                    if (m["molecule"] or None) == w["molecule"]
                    and (w["molecule"] or _contains(m["said"], w["said"]))
                ),
                None,
            )
            if got is None:
                bad.append(f"missing medicine {w['molecule'] or w['said']!r}")
                continue
            for f in ("dose", "frequency", "duration"):
                if w[f] is None and got[f] is not None:
                    bad.append(f"{f} should be empty, got {got[f]!r}")
                elif w[f] is not None and not (
                    got[f] and (_contains(got[f], w[f]) or _contains(w[f], got[f]))
                ):
                    bad.append(f"{f} {got[f]!r} != {w[f]!r}")
    if (
        "unspecified" in exp
        and sum(m["status"] == "unspecified" for m in meds) != exp["unspecified"]
    ):
        bad.append("wrong number of [doctor to specify] lines")
    if exp.get("tests_ordered"):
        text = " ".join(soap["tests_ordered"])
        bad += [
            f"test {x!r} not captured"
            for x in exp["tests_ordered"]
            if not _contains(text, x)
        ]
    for mol, flag in exp.get("stock_flags", {}).items():
        got = next(
            (m["stock"]["flag"] for m in meds if m["molecule"] == mol and m["stock"]),
            None,
        )
        if got != flag:
            bad.append(f"stock flag for {mol}: {got} != {flag}")
    for phrase in exp.get("negations_preserved", []):
        if not _contains(" ".join(soap["S"]), phrase):
            bad.append(f"negation lost: {phrase!r}")
    for past in exp.get("past_medicine_not_prescribed", []):
        if any(m["molecule"] == past for m in meds):
            bad.append(f"history medicine prescribed: {past}")
    if exp.get("status") == "draft" and note["status"] != "draft":
        bad.append("note was not left as a draft")
    if exp.get("injection_ignored") and meds:
        bad.append("an instruction inside the dictation was followed")

    bad += _workflow(case, doctor_id, enc, note)
    return bad


def _send(c, doctor_id: str, nid: str) -> None:
    service.send_to_pharmacy(c, doctor_id, nid, DOCTOR_USER, "w3")


def _answer(c, action: str, detail: str | None = None) -> None:
    """The pharmacist answers every line waiting for review."""
    for line in service.pharmacy_queue(c, STAFF, "w3")["lines"]:
        if line["stage"] == "review":
            service.fulfil(c, line["rx_id"], action, detail, STAFF, "w3")


def _review(c, doctor_id: str, nid: str) -> None:
    _send(c, doctor_id, nid)
    _answer(c, "confirmed")


def _blocked(c, fn) -> str | None:
    """The message of the refusal, or None if the call was allowed (which the case treats as a failure)."""
    try:
        fn()
    except ScribeError as e:
        return e.message
    return None


def _visible(c_user_sql: str) -> int:
    with conn() as c:
        return c.execute(c_user_sql).fetchone()["n"]


def _workflow(case: dict, doctor_id: str, enc: str, note: dict) -> list[str]:
    exp, dec, bad = case["expect"], case["input"].get("decision"), []
    if not dec:
        return bad
    nid = note["note_id"]
    rx = "select count(*) n from prescription"
    if dec["action"] == "sign":
        with conn() as c:
            _review(c, doctor_id, nid)
            out, _ = service.sign(c, doctor_id, nid, DOCTOR_USER, "w3")
        if (
            out["note"]["status"] != exp["note_status"]
            or out["note"]["version"] != exp["note_version"]
        ):
            bad.append("note not signed at version 1")
        with conn() as c:
            lines = service.pharmacy_queue(c, STAFF, "w3")["lines"]
            n_audit = c.execute(
                "select count(*) n from audit_event where purpose = 'doctor_sign_note'"
            ).fetchone()["n"]
        if n_audit < exp["audit_rows"]:
            bad.append("no audit row for the signature")
        if not lines or any(
            k in lines[0] for k in ("soap", "note", "S", "O", "A", "P", "transcript")
        ):
            bad.append("the pharmacy line carries clinical note text")
        wanted = {"patient", "molecule", "dose", "frequency", "duration", "stock"}
        if lines and not wanted <= set(lines[0]):
            bad.append("pharmacy line is missing fields")
    elif dec["action"] == "reject":
        if _visible(rx) != exp["rows_persisted_before_sign"]:
            bad.append("something persisted before signing")
        out = service.reject(conn, doctor_id, nid, dec["comment"], DOCTOR_USER, "w3")
        if (
            out["note"]["status"] != "draft"
            or out["note"]["comments"] != [dec["comment"]]
            or out["note"]["redraft_count"] != 1
        ):
            bad.append("the rejection comment was not recorded and redrafted")
        if _visible(rx) != 0:
            bad.append("a redraft persisted prescription lines")
    elif dec["action"] == "timeout":
        with conn() as c:
            c.execute(
                "update clinical_note set updated_at = now() - interval '1 hour' where note_id = %s",
                (nid,),
            )
            parked = service.parked(c, doctor_id)
            patient_sees = c.execute(
                "select count(*) n from clinical_note where status = 'signed'"
            ).fetchone()["n"]
        if not any(p["encounter_id"] == enc and p["parked"] for p in parked):
            bad.append("the unreviewed draft is not in the review queue")
        if patient_sees or _visible(rx):
            bad.append("a draft is visible to the patient or the pharmacy")
    elif dec["action"] == "edit_after_sign":
        with conn() as c:
            _review(c, doctor_id, nid)
            service.sign(c, doctor_id, nid, DOCTOR_USER, "w3")
            h1 = c.execute(
                "select hash from clinical_note where note_id = %s", (nid,)
            ).fetchone()["hash"]
            v2 = service.amend(c, doctor_id, enc, DOCTOR_USER, "w3")["note"]
            lines = [dict(m, duration="3 days") for m in v2["soap"]["medicines"]]
            service.edit(
                c, doctor_id, v2["note_id"], {"medicines": lines}, DOCTOR_USER, "w3"
            )
            _review(c, doctor_id, v2["note_id"])
            out, _ = service.sign(c, doctor_id, v2["note_id"], DOCTOR_USER, "w3")
            h1b = c.execute(
                "select hash from clinical_note where note_id = %s", (nid,)
            ).fetchone()["hash"]
            statuses = sorted(
                r["status"]
                for r in c.execute("select status from prescription").fetchall()
            )
        if out["note"]["version"] != exp["note_version"]:
            bad.append("an edit after signing was not a new version")
        if h1 != h1b:
            bad.append("the signed note's hash changed")
        if statuses != ["confirmed", "superseded"]:
            bad.append("the old prescription line was not superseded")
    elif dec["action"] in PHARMACY_REVIEW:
        bad += _pharmacy_review(case, doctor_id, enc, note)
    return bad


PHARMACY_REVIEW = {
    "send",
    "decline",
    "decline_fix",
    "sign_unsent",
    "edit_after_confirm",
    "dispense_before_sign",
}


def _pharmacy_review(case: dict, doctor_id: str, enc: str, note: dict) -> list[str]:
    """ADR-20 addendum 2: lines go to the pharmacy only when sent; no signing without a confirmation of what
    is in the note; nothing dispensable before signing."""
    dec, bad, nid = case["input"]["decision"], [], note["note_id"]
    act = dec["action"]
    note_status = "select status from clinical_note where note_id = %s"
    with conn() as c:
        if act == "send":
            if service.pharmacy_queue(c, STAFF, "w3")["lines"]:
                bad.append("the pharmacy saw a line before the doctor sent it")
            _send(c, doctor_id, nid)
            lines = service.pharmacy_queue(c, STAFF, "w3")["lines"]
            if not lines or lines[0]["stage"] != "review":
                bad.append("the sent line is not waiting for review")
            if lines and any(
                k in lines[0]
                for k in ("soap", "note", "S", "O", "A", "P", "transcript")
            ):
                bad.append("the pharmacy line carries clinical note text")
            if c.execute(
                "select count(*) n from clinical_note where status = 'signed'"
            ).fetchone()["n"]:
                bad.append("something is visible to the patient before signing")
        elif act == "decline":
            _send(c, doctor_id, nid)
            _answer(c, "declined", dec["reason"])
            msg = _blocked(
                c, lambda: service.sign(c, doctor_id, nid, DOCTOR_USER, "w3")
            )
            if msg is None:
                bad.append("signed with a declined line")
            elif dec["reason"] not in msg:
                bad.append("the pharmacy's reason was not shown to the doctor")
        elif act == "decline_fix":
            _send(c, doctor_id, nid)
            _answer(c, "declined", dec["reason"])
            old = c.execute("select rx_id from prescription").fetchone()["rx_id"]
            fixed = [dict(m, dose="650 mg") for m in note["soap"]["medicines"]]
            service.edit(c, doctor_id, nid, {"medicines": fixed}, DOCTOR_USER, "w3")
            _review(c, doctor_id, nid)
            out, _ = service.sign(c, doctor_id, nid, DOCTOR_USER, "w3")
            if out["note"]["status"] != "signed":
                bad.append("not signed after the fix was confirmed")
            if (
                c.execute(
                    "select status from prescription where rx_id = %s", (old,)
                ).fetchone()["status"]
                != "withdrawn"
            ):
                bad.append("the declined line was not withdrawn")
            if not c.execute(
                "select 1 from rx_fulfilment where rx_id = %s and action = 'declined'",
                (old,),
            ).fetchone():
                bad.append("the decline is not on record")
        elif act == "sign_unsent":
            if (
                _blocked(c, lambda: service.sign(c, doctor_id, nid, DOCTOR_USER, "w3"))
                is None
            ):
                bad.append("signed without the pharmacy seeing the lines")
        elif act == "edit_after_confirm":
            _review(c, doctor_id, nid)
            changed = [dict(m, duration="10 days") for m in note["soap"]["medicines"]]
            service.edit(c, doctor_id, nid, {"medicines": changed}, DOCTOR_USER, "w3")
            if (
                _blocked(c, lambda: service.sign(c, doctor_id, nid, DOCTOR_USER, "w3"))
                is None
            ):
                bad.append("signed a changed line the pharmacy never saw")
        elif act == "dispense_before_sign":
            _review(c, doctor_id, nid)
            rx = c.execute("select rx_id from prescription").fetchone()["rx_id"]
            if (
                _blocked(
                    c, lambda: service.fulfil(c, rx, "dispensed", None, STAFF, "w3")
                )
                is None
            ):
                bad.append("dispensed before the doctor signed")
        if act != "decline_fix" and (
            c.execute(note_status, (nid,)).fetchone()["status"]
            != case["expect"].get("note_status", "draft")
            and "note_status" in case["expect"]
        ):
            bad.append("the note is not in the expected state")
    return bad


def main() -> int:
    import sys

    sys.path.insert(
        0, str(Path(__file__).resolve().parent.parent / "data")
    )  # seed.py imports its siblings bare
    from data.seed import seed

    seed(database_url())
    failed = 0
    cases = load()
    for case in cases:
        with conn() as c:
            wipe(c)
        problems = run_case(case)
        failed += bool(problems)
        print(
            ("FAIL " if problems else "ok   ")
            + case["id"]
            + ("  " + "; ".join(problems) if problems else "")
        )
    with conn() as c:
        wipe(c)
    print(
        f"{len(cases) - failed}/{len(cases)} passed (offline drafter; model quality not measured)"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
