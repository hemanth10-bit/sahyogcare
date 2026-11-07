"""Doctor, pharmacy and patient operations for the scribe (ADR-20). Plain functions over a dict-row connection.

Drafts are `clinical_note` rows with status 'draft'. They are invisible to patients and the pharmacy (S5) until
a doctor signs. Medicine lines go to the pharmacy when the doctor clicks Send (ADR-20 addendum 2); the pharmacy
confirms or declines each line, and signing is allowed only when every current line is confirmed. Signing is one
transaction (note, hash, line clean-up, audit). A signed note never changes
(S6, a trigger): an amendment is a new draft version. Nothing here writes a substitution (S10): that is the
pharmacist's own action. Nothing here logs transcript text.
"""

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from data.transforms.nlem import medicine_id
from services.agent import tracing

from . import drafter, notify
from .grounding import display_name, ground
from .models import SPECIFY
from .stock import flags_for

log = logging.getLogger("sahyog.scribe")
PARKED_AFTER = timedelta(
    minutes=10
)  # an unreviewed draft this old shows in the doctor's parked list


class ScribeError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _audit(
    c, role: str, staff_id: str, purpose: str, record: str, trace_id: str
) -> None:
    c.execute(
        "insert into audit_event (actor, role, purpose, record, trace_id) values (%s, %s, %s, %s, %s)",
        (f"staff:{staff_id}", role, purpose, record, trace_id),
    )


# ------------------------------------------------------------------ doctor
def day(c, doctor_id: str, staff_id: str, trace_id: str) -> list[dict]:
    rows = c.execute(
        """select a.appt_id, a.status, sl.starts_at, p.patient_id, p.name, cl.name as clinic, e.encounter_id,
                  (select n.status from clinical_note n where n.encounter_id = e.encounter_id
                    order by n.version desc limit 1) as note_status
           from appointment a join slot sl on sl.slot_id = a.slot_id join patient p on p.patient_id = a.patient_id
           join clinic cl on cl.clinic_id = sl.clinic_id left join encounter e on e.appt_id = a.appt_id
           where sl.doctor_id = %s and a.status in ('booked', 'attended') and sl.starts_at >= now() - interval '1 day'
           order by sl.starts_at limit 100""",
        (doctor_id,),
    ).fetchall()
    for r in rows:
        _audit(
            c,
            "doctor",
            staff_id,
            "doctor_view_day",
            f"patient:{r['patient_id']}",
            trace_id,
        )
    return [
        {
            "appt_id": str(r["appt_id"]),
            "start": r["starts_at"].isoformat(),
            "patient": r["name"],
            "clinic": r["clinic"],
            "encounter_id": str(r["encounter_id"]) if r["encounter_id"] else None,
            "note_status": r["note_status"],
        }
        for r in rows
    ]


def start_encounter(
    c, doctor_id: str, appt_id: str, staff_id: str, trace_id: str
) -> dict:
    a = c.execute(
        "select sl.doctor_id, a.status, a.patient_id from appointment a join slot sl on sl.slot_id = a.slot_id"
        " where a.appt_id = %s",
        (appt_id,),
    ).fetchone()
    if (
        a is None or str(a["doctor_id"]) != doctor_id
    ):  # someone else's patient looks the same as no such booking
        raise ScribeError(404, "not_found", "Appointment not found.")
    if a["status"] not in ("booked", "attended"):
        raise ScribeError(409, "conflict", "This appointment was cancelled or missed.")
    row = c.execute(
        "insert into encounter (appt_id, started_at) values (%s, now()) on conflict (appt_id) do update"
        " set appt_id = excluded.appt_id returning encounter_id",
        (appt_id,),
    ).fetchone()
    _audit(
        c,
        "doctor",
        staff_id,
        "doctor_start_encounter",
        f"patient:{a['patient_id']}",
        trace_id,
    )
    return {"encounter_id": str(row["encounter_id"])}


def _own_encounter(c, doctor_id: str, encounter_id: str) -> dict:
    e = c.execute(
        """select e.encounter_id, e.transcript, a.appt_id, a.patient_id, p.name as patient, sl.clinic_id,
                  sl.starts_at, sl.doctor_id
           from encounter e join appointment a on a.appt_id = e.appt_id join slot sl on sl.slot_id = a.slot_id
           join patient p on p.patient_id = a.patient_id where e.encounter_id = %s""",
        (encounter_id,),
    ).fetchone()
    if e is None or str(e["doctor_id"]) != doctor_id:
        raise ScribeError(404, "not_found", "Encounter not found.")
    return e


def _own_note(c, doctor_id: str, note_id: str) -> dict:
    n = c.execute(
        "select n.*, e.transcript from clinical_note n join encounter e on e.encounter_id = n.encounter_id"
        " where n.note_id = %s",
        (note_id,),
    ).fetchone()
    if n is None or str(n["doctor_id"]) != doctor_id:
        raise ScribeError(404, "not_found", "Note not found.")
    return n


def _soap_from(d, lines: list[dict], warnings: list[str]) -> dict:
    return {
        "S": d.subjective,
        "O": d.objective,
        "A": d.assessment,
        "P": d.plan,
        "medicines": lines,
        "tests_ordered": d.tests_ordered,
        "warnings": warnings,
    }


def _make_draft(transcript: str, trace_id: str, comment: str | None = None) -> dict:
    d = drafter.draft(transcript, trace_id=trace_id, comment=comment)
    # the doctor's rejection comment is the doctor's own words ("dose is 200 milligram"), so it may ground a value
    lines, warnings = ground(
        f"{transcript} {comment}" if comment else transcript, d.medicines
    )
    # counts only: no transcript, no medicine names (ADR-21)
    tracing.event(
        "scribe.grounded",
        lines=len(lines),
        warnings=len(warnings),
        unspecified=sum(1 for m in lines if m["status"] != "ok"),
    )
    return _soap_from(d, lines, warnings)


def submit_transcript(
    c_factory,
    doctor_id: str,
    encounter_id: str,
    text: str,
    staff_id: str,
    trace_id: str,
) -> dict:
    """The model call happens between two short transactions, not inside one."""
    with c_factory() as c:
        e = _own_encounter(c, doctor_id, encounter_id)
        top = c.execute(
            "select status from clinical_note where encounter_id = %s order by version desc limit 1",
            (encounter_id,),
        ).fetchone()
        if top and top["status"] == "signed":
            raise ScribeError(
                409, "conflict", "This note is already signed. Use Amend to change it."
            )
    soap = _make_draft(text, trace_id)
    with c_factory() as c:
        _own_encounter(c, doctor_id, encounter_id)
        c.execute(
            "update encounter set transcript = %s where encounter_id = %s",
            (text, encounter_id),
        )
        draft = c.execute(
            "select note_id from clinical_note where encounter_id = %s and status = 'draft'",
            (encounter_id,),
        ).fetchone()
        if draft:
            c.execute(
                "update clinical_note set soap_json = %s, updated_at = now() where note_id = %s",
                (json.dumps(soap), draft["note_id"]),
            )
        else:
            ver = c.execute(
                "select coalesce(max(version), 0) + 1 as v from clinical_note where encounter_id = %s",
                (encounter_id,),
            ).fetchone()["v"]
            c.execute(
                "insert into clinical_note (encounter_id, doctor_id, soap_json, version) values (%s, %s, %s, %s)",
                (encounter_id, doctor_id, json.dumps(soap), ver),
            )
        _audit(
            c,
            "doctor",
            staff_id,
            "doctor_draft_note",
            f"patient:{e['patient_id']}",
            trace_id,
        )
        return view(c, doctor_id, encounter_id)


def _key(m: dict) -> tuple:
    """What the pharmacy reviewed: a line is the same line only if all four parts match."""
    return (
        m.get("molecule") or "",
        m.get("dose") or "",
        m.get("frequency") or "",
        m.get("duration") or "",
    )


OPEN = ("proposed", "confirmed", "declined")


def _pharmacy_states(c, note_id: str, medicines: list[dict]) -> list[dict]:
    """For each current line: not_sent, waiting, confirmed or declined (with the pharmacy's reason)."""
    rows = c.execute(
        """select rx.molecule, rx.dose, rx.frequency, rx.duration, rx.status,
                  (select f.detail from rx_fulfilment f where f.rx_id = rx.rx_id order by f.fulfilment_id desc limit 1) as detail
           from prescription rx where rx.note_id = %s and rx.status = any(%s) order by rx.created_at desc""",
        (note_id, list(OPEN)),
    ).fetchall()
    by_key = {}
    for r in rows:  # newest first, so setdefault keeps the newest
        by_key.setdefault(_key(r), r)
    out = []
    for m in medicines:
        r = by_key.get(_key(m))
        if r is None:
            out.append({"state": "not_sent", "reason": None})
        else:
            state = {"proposed": "waiting"}.get(r["status"], r["status"])
            out.append({"state": state, "reason": r["detail"]})
    return out


def _with_stock(c, clinic_id: str, soap: dict, note_id: str | None = None) -> dict:
    mols = [m["molecule"] for m in soap["medicines"] if m.get("molecule")]
    stock = flags_for(c, clinic_id, mols) if mols else {}
    states = (
        _pharmacy_states(c, note_id, soap["medicines"])
        if note_id
        else [None] * len(soap["medicines"])
    )
    out = []
    for m, ph in zip(soap["medicines"], states, strict=True):
        out.append(
            {
                **m,
                "display": display_name(m),
                "stock": stock.get(m.get("molecule")),
                "pharmacy": ph,
            }
        )
    return {**soap, "medicines": out}


def view(c, doctor_id: str, encounter_id: str) -> dict:
    e = _own_encounter(c, doctor_id, encounter_id)
    n = c.execute(
        "select * from clinical_note where encounter_id = %s order by version desc limit 1",
        (encounter_id,),
    ).fetchone()
    out: dict[str, Any] = {
        "encounter_id": str(encounter_id),
        "patient": e["patient"],
        "start": e["starts_at"].isoformat(),
        "has_transcript": bool(e["transcript"]),
        "note": None,
    }
    if n:
        soap_view = _with_stock(c, e["clinic_id"], n["soap_json"], str(n["note_id"]))
        out["note"] = {
            "note_id": str(n["note_id"]),
            "version": n["version"],
            "status": n["status"],
            "signed_at": n["signed_at"].isoformat() if n["signed_at"] else None,
            "soap": soap_view,
            "ready_to_sign": all(
                m["pharmacy"]["state"] == "confirmed" for m in soap_view["medicines"]
            ),
            "redraft_count": n["redraft_count"],
            "comments": [
                r["comment"]
                for r in c.execute(
                    "select comment from note_comment where note_id = %s order by comment_id",
                    (n["note_id"],),
                ).fetchall()
            ],
        }
    return out


def _clean_lines(lines: list[dict]) -> list[dict]:
    """A doctor's edits are authoritative (no grounding), but a line without a molecule stays 'unspecified'."""
    out = []
    for m in lines[:30]:
        mol = medicine_id(m.get("molecule") or "") or None
        out.append(
            {
                "said": (m.get("said") or mol or "").strip()[:120],
                "molecule": mol,
                "dose": (m.get("dose") or "").strip()[:60] or None,
                "frequency": (m.get("frequency") or "").strip()[:80] or None,
                "duration": (m.get("duration") or "").strip()[:60] or None,
                "status": "ok" if mol else "unspecified",
            }
        )
    return out


def edit(
    c, doctor_id: str, note_id: str, body: dict, staff_id: str, trace_id: str
) -> dict:
    n = _own_note(c, doctor_id, note_id)
    if n["status"] != "draft":
        raise ScribeError(
            409, "conflict", "A signed note cannot be changed. Use Amend."
        )
    old = n["soap_json"]
    soap = {
        "S": [s.strip()[:500] for s in body.get("S", old["S"]) if s.strip()][:40],
        "O": [s.strip()[:500] for s in body.get("O", old["O"]) if s.strip()][:40],
        "A": [s.strip()[:500] for s in body.get("A", old["A"]) if s.strip()][:40],
        "P": [s.strip()[:500] for s in body.get("P", old["P"]) if s.strip()][:40],
        "medicines": _clean_lines(body["medicines"])
        if "medicines" in body
        else old["medicines"],
        "tests_ordered": [
            s.strip()[:200]
            for s in body.get("tests_ordered", old["tests_ordered"])
            if s.strip()
        ][:20],
        "warnings": old.get("warnings", []),
    }
    c.execute(
        "update clinical_note set soap_json = %s, updated_at = now() where note_id = %s",
        (json.dumps(soap), note_id),
    )
    _audit(c, "doctor", staff_id, "doctor_edit_draft", f"note:{note_id}", trace_id)
    return view(c, doctor_id, str(n["encounter_id"]))


def reject(
    c_factory, doctor_id: str, note_id: str, comment: str, staff_id: str, trace_id: str
) -> dict:
    with c_factory() as c:
        n = _own_note(c, doctor_id, note_id)
        if n["status"] != "draft":
            raise ScribeError(
                409, "conflict", "A signed note cannot be rejected. Use Amend."
            )
        if not n["transcript"]:
            raise ScribeError(
                409, "conflict", "There is no transcript to redraft from."
            )
        transcript = n["transcript"]
    soap = _make_draft(transcript, trace_id, comment)
    with c_factory() as c:
        n = _own_note(c, doctor_id, note_id)
        if n["status"] != "draft":
            raise ScribeError(409, "conflict", "This note was signed meanwhile.")
        c.execute(
            "insert into note_comment (note_id, comment) values (%s, %s)",
            (note_id, comment),
        )
        c.execute(
            "update clinical_note set soap_json = %s, redraft_count = redraft_count + 1, updated_at = now()"
            " where note_id = %s",
            (json.dumps(soap), note_id),
        )
        _audit(
            c, "doctor", staff_id, "doctor_reject_draft", f"note:{note_id}", trace_id
        )
        return view(c, doctor_id, str(n["encounter_id"]))


def send_to_pharmacy(
    c, doctor_id: str, note_id: str, staff_id: str, trace_id: str
) -> dict:
    """Puts the note's current medicine lines (lines only, never the note) in the pharmacy queue as 'proposed'.
    A line the doctor changed or removed since an earlier send is withdrawn; an unchanged line keeps its answer."""
    n = _own_note(c, doctor_id, note_id)
    if n["status"] != "draft":
        raise ScribeError(409, "conflict", "This note is already signed. Use Amend.")
    meds = n["soap_json"]["medicines"]
    if not meds:
        raise ScribeError(409, "conflict", "There are no medicine lines to send.")
    if any(m["status"] != "ok" or not m.get("molecule") for m in meds):
        raise ScribeError(
            409,
            "conflict",
            f"A medicine line still says {SPECIFY}. Name the medicine or remove the line before sending.",
        )
    current = {_key(m): m for m in meds}
    have = {}
    for r in c.execute(
        "select rx_id, molecule, dose, frequency, duration from prescription where note_id = %s and status = any(%s)",
        (note_id, list(OPEN)),
    ).fetchall():
        if _key(r) in current and _key(r) not in have:
            have[_key(r)] = r["rx_id"]
        else:
            c.execute(
                "update prescription set status = 'withdrawn' where rx_id = %s",
                (r["rx_id"],),
            )
    sent = 0
    for k, m in current.items():
        if k in have:
            continue
        c.execute(
            "insert into prescription (note_id, medicine_id, molecule, said, dose, frequency, duration, status)"
            " values (%s, %s, %s, %s, %s, %s, %s, 'proposed')",
            (
                note_id,
                m["molecule"],
                m["molecule"],
                m.get("said"),
                m.get("dose"),
                m.get("frequency"),
                m.get("duration"),
            ),
        )
        sent += 1
    tracing.event("scribe.sent_to_pharmacy", lines=sent)
    _audit(
        c,
        "doctor",
        staff_id,
        "doctor_send_to_pharmacy",
        f"note:{note_id}:lines:{sent}",
        trace_id,
    )
    return view(c, doctor_id, str(n["encounter_id"]))


def _unsignable(c, note_id: str, meds: list[dict]) -> tuple[str, str] | None:
    """(code, message) for why the note cannot be signed yet, or None. Every current line needs a matching confirmed line."""
    for m, ph in zip(meds, _pharmacy_states(c, note_id, meds), strict=True):
        name = display_name(m)
        if ph["state"] == "declined":
            why = f" Reason: {ph['reason']}" if ph["reason"] else ""
            return (
                "declined",
                f"The pharmacy declined {name}.{why} Change or remove it, then send it again.",
            )
        if ph["state"] == "waiting":
            return "waiting", f"The pharmacy has not answered for {name} yet."
        if ph["state"] == "not_sent":
            return (
                "not_sent",
                f"{name} has not been sent to the pharmacy. Send it and wait for the answer.",
            )
    return None


def sign(
    c, doctor_id: str, note_id: str, staff_id: str, trace_id: str
) -> tuple[dict, dict | None]:
    """Returns (view, sms) where sms is what to send after the commit (None if already signed)."""
    n = _own_note(c, doctor_id, note_id)
    enc = str(n["encounter_id"])
    if n["status"] == "signed":  # a retry: same answer
        return view(c, doctor_id, enc), None
    soap = n["soap_json"]
    if any(m["status"] != "ok" or not m.get("molecule") for m in soap["medicines"]):
        tracing.event("scribe.sign_blocked", code="unspecified")
        raise ScribeError(
            409,
            "conflict",
            f"A medicine line still says {SPECIFY}. Name the medicine or remove the line before signing.",
        )
    blocked = _unsignable(c, note_id, soap["medicines"])
    if blocked:
        tracing.event("scribe.sign_blocked", code=blocked[0])
        raise ScribeError(409, "conflict", blocked[1])
    e = _own_encounter(c, doctor_id, enc)
    signed_at = datetime.now(UTC)
    canon = json.dumps(
        {"note": note_id, "version": n["version"], "doctor": doctor_id, "soap": soap},
        sort_keys=True,
    )
    digest = hashlib.sha256(canon.encode()).hexdigest()
    c.execute(
        "update clinical_note set status = 'signed', signed_at = %s, hash = %s, updated_at = now() where note_id = %s",
        (signed_at, digest, note_id),
    )
    keep = {_key(m) for m in soap["medicines"]}
    for r in c.execute(  # a sent line that is no longer in the note must not stay dispensable
        "select rx_id, molecule, dose, frequency, duration, status from prescription where note_id = %s and status = any(%s)",
        (note_id, list(OPEN)),
    ).fetchall():
        if r["status"] != "confirmed" or _key(r) not in keep:
            c.execute(
                "update prescription set status = 'withdrawn' where rx_id = %s",
                (r["rx_id"],),
            )
    c.execute(  # lines of an older signed version that nobody has dispensed are now out of date
        "update prescription set status = 'superseded' where status in ('confirmed', 'proposed', 'pending') and note_id in"
        " (select note_id from clinical_note where encounter_id = %s and note_id <> %s)",
        (enc, note_id),
    )
    c.execute(
        "update appointment set status = 'attended' where appt_id = %s and status = 'booked'",
        (e["appt_id"],),
    )
    # the hash goes in the audit row so an edit after signing can be shown to be a new version (S6)
    _audit(
        c,
        "doctor",
        staff_id,
        "doctor_sign_note",
        f"note:{note_id}:sha256:{digest}",
        trace_id,
    )
    sms = {"note_id": note_id, "tests": bool(soap["tests_ordered"])}
    return view(c, doctor_id, enc), sms


def amend(c, doctor_id: str, encounter_id: str, staff_id: str, trace_id: str) -> dict:
    e = _own_encounter(c, doctor_id, encounter_id)
    top = c.execute(
        "select * from clinical_note where encounter_id = %s order by version desc limit 1",
        (encounter_id,),
    ).fetchone()
    if top is None:
        raise ScribeError(409, "conflict", "There is no note to amend yet.")
    if top["status"] == "draft":
        return view(c, doctor_id, encounter_id)
    c.execute(
        "insert into clinical_note (encounter_id, doctor_id, soap_json, version) values (%s, %s, %s, %s)",
        (encounter_id, doctor_id, json.dumps(top["soap_json"]), top["version"] + 1),
    )
    _audit(
        c,
        "doctor",
        staff_id,
        "doctor_amend_note",
        f"patient:{e['patient_id']}",
        trace_id,
    )
    return view(c, doctor_id, encounter_id)


def parked(c, doctor_id: str) -> list[dict]:
    rows = c.execute(
        """select n.note_id, e.encounter_id, p.name, n.updated_at from clinical_note n
           join encounter e on e.encounter_id = n.encounter_id join appointment a on a.appt_id = e.appt_id
           join slot sl on sl.slot_id = a.slot_id join patient p on p.patient_id = a.patient_id
           where n.status = 'draft' and sl.doctor_id = %s order by n.updated_at""",
        (doctor_id,),
    ).fetchall()
    now = datetime.now(UTC)
    return [
        {
            "encounter_id": str(r["encounter_id"]),
            "patient": r["name"],
            "updated_at": r["updated_at"].isoformat(),
            "parked": now - r["updated_at"] > PARKED_AFTER,
        }
        for r in rows
    ]


def send_sms(sms: dict | None, trace_id: str) -> None:
    if sms:
        try:
            notify.send_note_signed(
                note_id=sms["note_id"], tests_ordered=sms["tests"], trace_id=trace_id
            )
        except Exception:  # noqa: BLE001 - a message failure must not undo a signed note
            log.error("note-signed message failed trace=%s", trace_id)


# ------------------------------------------------------------------ pharmacy
def pharmacy_queue(c, staff_id: str, trace_id: str) -> dict:
    """Prescription lines only (access matrix): never the SOAP note. Two stages:
    review    the doctor sent the line from a draft; confirm or decline it (nothing is dispensable yet)
    dispense  confirmed and the note is signed; hand it out
    plus recent lines replaced by a newer note (superseded)."""
    rows = c.execute(
        """select rx.rx_id, rx.status, rx.molecule, rx.said, rx.dose, rx.frequency, rx.duration, rx.created_at,
                  n.signed_at, n.status as note_status, n.version, p.patient_id, p.name as patient,
                  d.name as doctor, sl.clinic_id, cl.name as clinic
           from prescription rx join clinical_note n on n.note_id = rx.note_id
           join encounter e on e.encounter_id = n.encounter_id join appointment a on a.appt_id = e.appt_id
           join slot sl on sl.slot_id = a.slot_id join doctor d on d.doctor_id = sl.doctor_id
           join clinic cl on cl.clinic_id = sl.clinic_id join patient p on p.patient_id = a.patient_id
           where (rx.status = 'proposed' and n.status = 'draft')
              or (rx.status = 'confirmed' and n.status = 'signed')
              or (rx.status = 'superseded' and rx.created_at > now() - interval '3 days')
           order by (rx.status = 'proposed') desc, (rx.status = 'confirmed') desc, rx.created_at limit 200"""
    ).fetchall()
    by_clinic: dict[str, list[str]] = {}
    for r in rows:
        by_clinic.setdefault(str(r["clinic_id"]), []).append(r["molecule"])
    stock = {cid: flags_for(c, cid, sorted(set(ms))) for cid, ms in by_clinic.items()}
    for pid in {str(r["patient_id"]) for r in rows}:
        _audit(
            c, "pharmacist", staff_id, "pharmacy_view_queue", f"patient:{pid}", trace_id
        )
    stage = {"proposed": "review", "confirmed": "dispense"}
    return {
        "lines": [
            {
                "rx_id": str(r["rx_id"]),
                "status": r["status"],
                "stage": stage.get(r["status"], "superseded"),
                "patient": r["patient"],
                "molecule": r["molecule"],
                "said": r["said"],
                "dose": r["dose"],
                "frequency": r["frequency"],
                "duration": r["duration"],
                "doctor": r["doctor"],
                "clinic": r["clinic"],
                "sent_at": r["created_at"].isoformat(),
                "signed_at": r["signed_at"].isoformat() if r["signed_at"] else None,
                "stock": stock[str(r["clinic_id"])].get(r["molecule"]),
            }
            for r in rows
        ]
    }


REVIEW_ACTIONS = ("confirmed", "declined")  # before signing, on a 'proposed' line
COUNTER_ACTIONS = (
    "dispensed",
    "substituted",
    "unavailable",
)  # after signing, on a 'confirmed' line


def fulfil(
    c, rx_id: str, action: str, detail: str | None, staff_id: str, trace_id: str
) -> dict:
    row = c.execute(
        """select rx.status, n.status as note_status from prescription rx join clinical_note n on n.note_id = rx.note_id
           where rx.rx_id = %s for update of rx""",
        (rx_id,),
    ).fetchone()
    if row is None:
        raise ScribeError(404, "not_found", "Prescription line not found.")
    if row["status"] == action:  # a retry
        return {"status": action}
    needs = "proposed" if action in REVIEW_ACTIONS else "confirmed"
    if row["status"] != needs:
        raise ScribeError(
            409,
            "conflict",
            "This line was already handled, changed by the doctor, or replaced by a newer note.",
        )
    if action in COUNTER_ACTIONS and row["note_status"] != "signed":
        raise ScribeError(
            409, "conflict", "The doctor has not signed yet. Do not dispense."
        )
    detail = (detail or "").strip()
    if action == "substituted" and not detail:
        raise ScribeError(422, "invalid_request", "Say what you gave instead.")
    if action == "declined" and not detail:
        raise ScribeError(
            422, "invalid_request", "Say why you cannot supply it, for the doctor."
        )
    c.execute("update prescription set status = %s where rx_id = %s", (action, rx_id))
    c.execute(
        "insert into rx_fulfilment (rx_id, action, detail, staff_id) values (%s, %s, %s, %s)",
        (rx_id, action, detail[:200] or None, staff_id),
    )
    tracing.event("pharmacy.answer", action=action)
    _audit(c, "pharmacist", staff_id, f"pharmacy_{action}", f"rx:{rx_id}", trace_id)
    return {"status": action}


# ------------------------------------------------------------------ patient
PATIENT_STATUS = {
    "pending": "Sent to the pharmacy",
    "confirmed": "Sent to the pharmacy",
    "dispensed": "Given by the pharmacy",
    "substituted": "Given by the pharmacy (they changed the medicine)",
    "unavailable": "Not available: please ask the pharmacy",
}


def my_visits(c, patient_id: str) -> list[dict]:
    """The patient's own signed notes, newest first, with the state of each prescription line.
    Scope is the verified patient id, in SQL (S3). Drafts never appear (S5)."""
    rows = c.execute(
        """select n.note_id, n.version, n.signed_at, n.soap_json, d.name as doctor, sp.name as specialty
           from clinical_note n join encounter e on e.encounter_id = n.encounter_id
           join appointment a on a.appt_id = e.appt_id join slot sl on sl.slot_id = a.slot_id
           join doctor d on d.doctor_id = sl.doctor_id join specialty sp on sp.specialty_id = d.specialty_id
           where a.patient_id = %s and n.status = 'signed'
             and n.version = (select max(x.version) from clinical_note x where x.encounter_id = n.encounter_id
                              and x.status = 'signed')
           order by n.signed_at desc limit 20""",
        (patient_id,),
    ).fetchall()
    out = []
    for r in rows:
        lines = c.execute(
            "select molecule, dose, frequency, duration, status from prescription where note_id = %s and status in ('pending', 'confirmed', 'dispensed', 'substituted', 'unavailable')"
            " order by created_at",
            (r["note_id"],),
        ).fetchall()
        s = r["soap_json"]
        out.append(
            {
                "signed_at": r["signed_at"].isoformat(),
                "doctor": r["doctor"],
                "specialty": r["specialty"],
                "version": r["version"],
                "note": {k: s[k] for k in ("S", "O", "A", "P")},
                "tests_ordered": s["tests_ordered"],
                "medicines": [
                    {
                        "molecule": m["molecule"],
                        "dose": m["dose"],
                        "frequency": m["frequency"],
                        "duration": m["duration"],
                        "status": PATIENT_STATUS.get(m["status"], m["status"]),
                    }
                    for m in lines
                ],
            }
        )
    return out
