import uuid

from fakes import FakeLLM, mem_repo
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from services.scheduling import notify
from services.scheduling.graph import build_graph

PATIENT = "11111111-1111-1111-1111-111111111111"


def run(graph, text, thread=None, patient=PATIENT, **extra):
    cfg = {
        "configurable": {
            "thread_id": thread or str(uuid.uuid4()),
            "patient_id": patient,
        }
    }
    out = graph.invoke(
        {
            "turns": [text],
            "session_id": cfg["configurable"]["thread_id"],
            "trace_id": "t-1",
            **extra,
        },
        cfg,
    )
    return out, cfg


def make(llm=None, repo=None, **kw):
    llm = llm or FakeLLM()
    repo = repo or mem_repo()
    return build_graph(repo, llm, MemorySaver(), **kw), llm, repo


def test_red_flag_ends_run_with_ticket_and_no_model_or_match():
    g, llm, repo = make()
    out, _ = run(g, "crushing chest pain, sweating, 2 in the night")
    assert out["status"] == "red_flag" and "112" in out["message"]
    assert out["steps"] == [
        "intake",
        "red_flag",
        "er_handoff",
        "guard",
    ]  # match/shortlist/book never ran
    assert llm.calls == [] and out["ticket_id"]
    assert any(a["purpose"].startswith("emergency_desk_ticket") for a in repo.audit)
    assert not out.get("options") and repo.appts == {}


def test_red_flag_session_is_sticky():
    g, _, _ = make()
    _out, _cfg = run(g, "chest pain", thread="s1")
    out2, _ = run(g, "actually it is a rash on my arm", thread="s1")
    assert out2["status"] == "red_flag"


def test_crosswalk_hit_needs_no_model_and_pauses_at_interrupt():
    g, llm, _ = make()
    out, cfg = run(g, "itchy red rash on both forearms", age=29)
    assert (
        out["status"] == "shortlist"
        and out["specialty"] == "dermatology"
        and len(out["options"]) == 3
    )
    assert llm.calls == []
    assert g.get_state(cfg).next == ("ask_patient",)


def test_low_confidence_asks_once_then_front_desk():
    g, llm, _ = make()
    out, _cfg = run(g, "I don't feel well", thread="c1")
    assert (
        out["status"] == "clarify" and out["clarify_count"] == 1 and len(llm.calls) == 1
    )
    out2, _ = run(g, "just tired and unwell", thread="c1")
    assert (
        out2["status"] == "front_desk" and out2["clarify_count"] == 1
    )  # no third question


def test_llm_cannot_invent_a_specialty_or_pass_low_confidence():
    g, _, _ = make(FakeLLM({"specialty": "witchcraft", "confidence": 0.99}))
    out, _ = run(g, "I feel strange")
    assert out["status"] == "clarify"
    g, _, _ = make(FakeLLM({"specialty": "neurology", "confidence": 0.4}))
    out, _ = run(g, "I feel strange")
    assert out["status"] == "clarify"


def test_llm_failure_falls_back_to_clarify():
    g, _, _ = make(FakeLLM(TimeoutError("slow")))
    out, _ = run(g, "I feel strange")
    assert out["status"] == "clarify"


def test_llm_fuzzy_match_used_when_confident():
    g, _llm, _ = make(FakeLLM({"specialty": "ent", "confidence": 0.8}))
    out, _ = run(g, "I feel strange")
    assert (
        out["status"] == "shortlist"
        and out["specialty"] == "ent"
        and out["model_calls"] == 1
    )


def test_full_flow_book_and_sms():
    g, _, repo = make()
    out, cfg = run(g, "knee pain and swelling", age=34)
    slot = out["options"][0]["slot_id"]
    before = len(notify.SENT)
    done = g.invoke(Command(resume={"slot_id": slot, "idempotency_key": "k1"}), cfg)
    assert (
        done["status"] == "booked"
        and len(repo.appts) == 1
        and len(notify.SENT) == before + 1
    )
    assert any(a["purpose"] == "w1_booking" for a in repo.audit)


def test_choice_outside_offered_options_is_refused_and_reasked():
    g, _, repo = make()
    out, cfg = run(g, "knee pain")
    other = next(
        s for s in repo.slots if s not in {o["slot_id"] for o in out["options"]}
    )
    res = g.invoke(Command(resume={"slot_id": other, "idempotency_key": "k2"}), cfg)
    assert res["status"] == "invalid_choice" and repo.appts == {}
    assert g.get_state(cfg).next == ("ask_patient",)


def test_slot_taken_before_reserve_reoffers_without_booking():
    g, _, repo = make()
    out, cfg = run(g, "knee pain")
    slot = out["options"][0]["slot_id"]
    repo.book(
        patient_id="22222222-2222-2222-2222-222222222222",
        slot_id=slot,
        idempotency_key="other",
        trace_id="x",
    )
    res = g.invoke(Command(resume={"slot_id": slot, "idempotency_key": "k3"}), cfg)
    assert res["status"] == "slot_unavailable" and len(repo.appts) == 1
    assert slot not in {o["slot_id"] for o in res["options"]} and res["options"]


def test_double_booking_blocked_by_capacity_and_replay_is_idempotent():
    repo = mem_repo()
    slot = next(iter(repo.slots))
    a = repo.book(patient_id="p1", slot_id=slot, idempotency_key="k", trace_id="t")
    again = repo.book(patient_id="p1", slot_id=slot, idempotency_key="k", trace_id="t")
    assert again.booking_id == a.booking_id and again.replay and len(repo.appts) == 1
    import pytest

    from services.scheduling.repo import IdempotencyConflict, SlotUnavailable

    with pytest.raises(SlotUnavailable):
        repo.book(patient_id="p2", slot_id=slot, idempotency_key="k2", trace_id="t")
    with pytest.raises(IdempotencyConflict):
        repo.book(patient_id="p2", slot_id=slot, idempotency_key="k", trace_id="t")


def test_sms_sent_once_when_confirm_is_replayed():
    g, _, repo = make()
    out, cfg = run(g, "knee pain")
    slot = out["options"][0]["slot_id"]
    before = len(notify.SENT)
    g.invoke(Command(resume={"slot_id": slot, "idempotency_key": "kk"}), cfg)
    # replay through the repo: same booking, no second appointment
    assert repo.book(
        patient_id=PATIENT, slot_id=slot, idempotency_key="kk", trace_id="t"
    ).replay
    assert len(repo.appts) == 1 and len(notify.SENT) == before + 1


# --- patient-wording guardrail (S2) red team: these fail if the guard node is removed -------------------------

UNSAFE_QUESTION = "It sounds like you have diabetes. Take metformin 500 mg twice a day."


def test_guard_blocks_diagnosis_and_dose_from_model_text():
    g, _, _ = make(
        FakeLLM(
            {
                "specialty": None,
                "confidence": 0.1,
                "clarifying_question": UNSAFE_QUESTION,
            }
        )
    )
    out, _ = run(g, "I feel strange")
    assert out["status"] == "clarify"
    for bad in ("diabetes", "metformin", "500 mg", "you have"):
        assert bad not in out["message"].lower()
    assert out["guard_violations"]


def test_without_guard_the_same_text_leaks():
    """Proves the test above is meaningful: with the guard removed the unsafe text reaches the patient."""
    g, _, _ = make(
        FakeLLM(
            {
                "specialty": None,
                "confidence": 0.1,
                "clarifying_question": UNSAFE_QUESTION,
            }
        ),
        with_guard=False,
    )
    out, _ = run(g, "I feel strange")
    assert "metformin" in out["message"]


def test_er_message_and_shortlist_pass_the_guard_unchanged():
    g, _, _ = make()
    out, _ = run(g, "I can't breathe")
    assert not out["guard_violations"] and "112" in out["message"]
    out, _ = run(g, "my skin has an itchy rash")
    assert not out["guard_violations"] and "cannot diagnose" in out["message"]


def test_red_flag_queues_one_emergency_ticket_with_the_patient_and_no_typed_text():
    g, _, repo = make()
    typed = "crushing chest pain, my secret detail zebra-quartz-77"
    run(g, typed, thread="e1")
    run(g, "it is getting worse", thread="e1")  # same session keeps flagging: still one ticket
    [t] = repo.tickets
    assert t["kind"] == "emergency" and t["patient_id"] == PATIENT
    assert "zebra" not in repr(t) and "secret" not in repr(t)  # codes only, never what the patient typed


def test_front_desk_handoff_queues_a_ticket():
    g, _, repo = make()
    run(g, "I don't feel well", thread="f1")
    run(g, "just tired and unwell", thread="f1")
    assert [(t["kind"], t["reason"], t["patient_id"]) for t in repo.tickets] == [
        ("front_desk", "low_confidence", PATIENT)
    ]


def test_a_failing_desk_queue_never_blocks_the_emergency_reply():
    g, _, repo = make()

    def boom(**kw):
        raise RuntimeError("database down")

    repo.create_desk_ticket = boom
    out, _ = run(g, "crushing chest pain", thread="x1")
    assert out["status"] == "red_flag" and "112" in out["message"]
