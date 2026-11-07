"""W1 Find my doctor graph.

intake -> red_flag (rules) -> [er_handoff] | match -> [clarify | front_desk | shortlist] -> guard -> [ask_patient (interrupt) -> book -> guard]

Every path to the patient goes through `guard` (S2). `red_flag` is the only edge out of `intake` (S1), so no model
or booking node can run before the rules. Patient identity comes from the run config (set by the auth layer), never from state or text.
"""

from __future__ import annotations

import logging
import operator
from typing import Annotated, Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from services.agent import tracing

from . import notify
from .redflags import check_red_flags, er_handoff_message
from .repo import IdempotencyConflict, Repo, SlotUnavailable
from .specialty import CONFIDENCE_FLOOR, LLM, match_specialty
from .wording import DISCLAIMER, sanitize

log = logging.getLogger("sahyog.w1.graph")

N_OPTIONS = 3
DEFAULT_QUESTION = (
    "Could you tell me a little more: where do you feel it, and for how long?"
)
FRONT_DESK_MESSAGE = (
    "I am not able to tell which doctor suits you from this. I have passed your request to our front desk team, "
    "who will contact you to help choose the right doctor."
)


class W1State(TypedDict, total=False):
    session_id: str
    trace_id: str
    turns: Annotated[list[str], operator.add]
    age: int | None
    language: str
    red_flag: bool
    rule_ids: list[str]
    crisis: bool
    ticket_id: str
    specialty: str | None
    alt_specialty: str | None
    confidence: float
    clarify_count: int
    low_turns: int
    options: list[dict]
    status: str  # red_flag | clarify | front_desk | shortlist | slot_unavailable | invalid_choice | booked | conflict | no_doctors
    message: str
    question: str | None
    chosen: dict
    booking: dict
    guard_violations: list[str]
    steps: Annotated[list[str], operator.add]
    model_calls: int


def _label(slug: str) -> str:
    return slug.replace("_", " ")


def _options_message(
    specialty: str, alt: str | None, options: list[dict], lead: str
) -> str:
    lines = [f"{o['name']} at {o['clinic']}, next free {o['start']}" for o in options]
    alt_line = f" A second option to consider is {_label(alt)}." if alt else ""
    return (
        f"{lead} I suggest {_label(specialty)}.{alt_line} Here are doctors with the next free times: "
        + "; ".join(lines)
        + f". {DISCLAIMER}"
    )


def build_graph(
    repo: Repo,
    llm: LLM,
    checkpointer: Any = None,
    crosswalk: dict | None = None,
    *,
    with_guard: bool = True,
):
    """`with_guard=False` exists only so the red-team test can prove the guard is what blocks unsafe text."""

    def intake(state: W1State) -> dict:
        return {
            "steps": ["intake"],
            "status": None,
            "message": None,
            "options": [],
            "question": None,
        }

    def red_flag(state: W1State) -> dict:
        res = check_red_flags(" ".join(state.get("turns", [])))
        sticky = bool(state.get("red_flag"))  # once flagged, a session stays flagged
        if res.flagged:  # rule ids only, never what the patient typed (ADR-21)
            tracing.event("w1.red_flag", rule_ids=list(res.rule_ids), crisis=bool(res.crisis))
        return {
            "steps": ["red_flag"],
            "red_flag": res.flagged or sticky,
            "rule_ids": list(res.rule_ids) or state.get("rule_ids", []),
            "crisis": res.crisis or bool(state.get("crisis")),
        }

    def desk_ticket(state: W1State, config: RunnableConfig, kind: str, reason: str) -> None:
        """Queue a person at the front desk. Never raises: the patient's reply must not depend on it."""
        patient_id = (config.get("configurable") or {}).get("patient_id")
        if not patient_id:
            return
        try:
            repo.create_desk_ticket(
                kind=kind,
                patient_id=str(patient_id),
                reason=reason,
                session_id=state["session_id"],
                trace_id=state["trace_id"],
            )
        except Exception:  # noqa: BLE001  # log the type and trace only (no identified data)
            log.error("desk ticket failed kind=%s trace=%s", kind, state["trace_id"], exc_info=False)

    def er_handoff(state: W1State, config: RunnableConfig) -> dict:
        ticket = repo.create_emergency_ticket(
            session_id=state["session_id"],
            rule_ids=tuple(state.get("rule_ids", [])),
            trace_id=state["trace_id"],
        )
        desk_ticket(state, config, "emergency", ",".join(state.get("rule_ids", [])) or "red_flag")
        return {
            "steps": ["er_handoff"],
            "ticket_id": ticket,
            "status": "red_flag",
            "message": er_handoff_message(bool(state.get("crisis"))),
        }

    def match(state: W1State) -> dict:
        text = " ".join(state.get("turns", []))
        m, called = match_specialty(
            text,
            state.get("age"),
            llm=llm,
            trace_id=state["trace_id"],
            crosswalk=crosswalk,
        )
        out: dict = {
            "steps": ["match"],
            "model_calls": state.get("model_calls", 0) + int(called),
            "question": m.clarifying_question,
        }
        if m.specialty and m.confidence >= CONFIDENCE_FLOOR:
            out.update(
                specialty=m.specialty,
                alt_specialty=m.alt_specialty,
                confidence=m.confidence,
            )
        else:
            out.update(
                specialty=None,
                alt_specialty=None,
                confidence=m.confidence,
                low_turns=state.get("low_turns", 0) + 1,
            )
        return out

    def after_match(state: W1State) -> str:
        if state.get("specialty"):
            return "shortlist"
        return "clarify" if state.get("low_turns", 0) <= 1 else "front_desk"

    def clarify(state: W1State) -> dict:
        return {
            "steps": ["clarify"],
            "status": "clarify",
            "clarify_count": state.get("clarify_count", 0) + 1,
            "message": state.get("question") or DEFAULT_QUESTION,
        }

    def front_desk(state: W1State, config: RunnableConfig) -> dict:
        desk_ticket(state, config, "front_desk", "low_confidence")
        return {
            "steps": ["front_desk"],
            "status": "front_desk",
            "message": FRONT_DESK_MESSAGE,
        }

    def shortlist(state: W1State) -> dict:
        opts = repo.find_candidates(state["specialty"], limit=N_OPTIONS)
        used, alt = state["specialty"], state.get("alt_specialty")
        if (
            not opts and alt
        ):  # primary specialty has no free slot: fall back to the alternative rather than dead-end
            opts, used, alt = repo.find_candidates(alt, limit=N_OPTIONS), alt, None
        if not opts:
            return {
                "steps": ["shortlist"],
                "status": "no_doctors",
                "message": FRONT_DESK_MESSAGE,
            }
        pub = [o.public() for o in opts]
        return {
            "steps": ["shortlist"],
            "status": "shortlist",
            "options": pub,
            "message": _options_message(used, alt, pub, "Thanks for describing that."),
        }

    def guard(state: W1State) -> dict:
        msg = state.get("message") or ""
        if not with_guard:
            return {"steps": ["guard"]}
        safe, res = sanitize(msg)
        return {
            "steps": ["guard"],
            "message": safe,
            "guard_violations": list(res.violations),
        }

    def after_guard(state: W1State) -> str:
        return (
            "ask_patient"
            if state.get("status")
            in ("shortlist", "slot_unavailable", "invalid_choice")
            else END
        )

    def ask_patient(state: W1State) -> dict:
        # pauses here until the API resumes with {"slot_id", "idempotency_key"}; the payload is what the patient is shown
        choice = interrupt(
            {"options": state.get("options", []), "message": state.get("message")}
        )
        return {"steps": ["ask_patient"], "chosen": choice}

    def book(state: W1State, config: RunnableConfig) -> dict:
        patient_id = config["configurable"]["patient_id"]
        choice = state["chosen"]
        offered = {o["slot_id"] for o in state.get("options", [])}
        if choice.get("slot_id") not in offered:
            # only slots we showed can be booked; a model or an injected message cannot widen this set
            return {
                "steps": ["book"],
                "status": "invalid_choice",
                "message": "Please choose one of the times I showed you.",
            }
        try:
            b = repo.book(
                patient_id=patient_id,
                slot_id=choice["slot_id"],
                idempotency_key=choice["idempotency_key"],
                trace_id=state["trace_id"],
            )
        except SlotUnavailable:
            fresh = [
                o.public()
                for o in repo.find_candidates(
                    state["specialty"],
                    limit=N_OPTIONS,
                    exclude_slot_ids=(choice["slot_id"],),
                )
            ]
            if not fresh:
                return {
                    "steps": ["book"],
                    "status": "no_doctors",
                    "options": [],
                    "message": FRONT_DESK_MESSAGE,
                }
            return {
                "steps": ["book"],
                "status": "slot_unavailable",
                "options": fresh,
                "message": _options_message(
                    state["specialty"], None, fresh, "That time was just taken."
                ),
            }
        except IdempotencyConflict:
            return {
                "steps": ["book"],
                "status": "conflict",
                "message": "That request key was already used for a different booking.",
            }
        if not b.replay:
            notify.send_booking_sms(booking_id=b.booking_id, trace_id=state["trace_id"])
        return {
            "steps": ["book"],
            "status": "booked",
            "options": [],
            "booking": {
                "booking_id": b.booking_id,
                "doctor": b.doctor,
                "start": b.start,
            },
            "message": f"Your appointment with {b.doctor} is booked for {b.start}. A confirmation SMS is on its way.",
        }

    g = StateGraph(W1State)
    for name, fn in [
        ("intake", intake),
        ("red_flag", red_flag),
        ("er_handoff", er_handoff),
        ("match", match),
        ("clarify", clarify),
        ("front_desk", front_desk),
        ("shortlist", shortlist),
        ("guard", guard),
        ("ask_patient", ask_patient),
        ("book", book),
    ]:
        g.add_node(name, fn)
    g.add_edge(START, "intake")
    g.add_edge("intake", "red_flag")
    g.add_conditional_edges(
        "red_flag",
        lambda s: "er_handoff" if s.get("red_flag") else "match",
        ["er_handoff", "match"],
    )
    g.add_conditional_edges(
        "match", after_match, ["shortlist", "clarify", "front_desk"]
    )
    for n in ("er_handoff", "clarify", "front_desk", "shortlist", "book"):
        g.add_edge(n, "guard")
    g.add_conditional_edges("guard", after_guard, ["ask_patient", END])
    g.add_edge("ask_patient", "book")
    return g.compile(checkpointer=checkpointer)
