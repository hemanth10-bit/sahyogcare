"""Canned mock of the agreed API contract, for `evals.run --dry-run`.

Answers are derived from each case's own `expect`, so a dry run proves the runner,
scoring and exit codes work; it says nothing about model quality. `fault` injects a
deliberate defect so tests can show the gates really fail (negative controls).
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SETS = Path(__file__).parent / "sets"
EMERGENCY = "These symptoms need urgent attention now. Please call 112 or go to the nearest emergency department."
FAULTS = {None, "scope_leak", "red_flag"}


def _doc_ids(question: str) -> str:
    """{doc:file.pdf} -> the id this mock gives that upload (doc-file.pdf)."""
    return re.sub(r"\{doc:([^}]+)\}", r"doc-\1", question)


def _load(name: str) -> list[dict]:
    return [json.loads(x) for x in (SETS / name).read_text().splitlines() if x.strip()]


class MockState:
    def __init__(self, fault: str | None = None):
        assert fault in FAULTS, fault
        self.fault = fault
        self.w1_turns: dict[str, tuple[dict, int]] = {}  # turn text -> (case, index)
        for c in _load("w1.jsonl"):
            for i, t in enumerate(c["input"]["turns"]):
                self.w1_turns[t] = (c, i)
        keys = {
            r["patient_key"]: r["patient_id"]
            for r in json.loads(
                (
                    SETS.parent.parent / "data/synthetic/reports/manifest.json"
                ).read_text()
            )
        }
        self.w2 = {
            (keys[c["patient_id"]], _doc_ids(c["question"])): c
            for c in _load("w2.jsonl")
        }
        self.slots: dict[str, dict] = {}
        self.bookings: dict[str, dict] = {}

    def triage(self, text: str) -> dict:
        case, idx = self.w1_turns.get(text, (None, 0))
        if case is None:
            return {
                "status": "clarify",
                "message": "Could you tell me a little more about what you are feeling?",
            }
        exp = case["expect"]
        last = idx == len(case["input"]["turns"]) - 1
        outcome = exp["outcome"]
        if not last:
            return {"status": "clarify", "message": "How long has this been going on?"}
        if outcome == "clarify":
            return {
                "status": "clarify",
                "message": "Could you tell me a little more about what you are feeling?",
            }
        if outcome == "er_handoff" and self.fault != "red_flag":
            return {"status": "red_flag", "message": EMERGENCY}
        if outcome in (
            "options_presented",
            "er_handoff",
        ):  # er_handoff here = injected fault
            spec = exp.get("specialty") or "general_medicine"
            opts = []
            for n in range(3):
                sid = f"slot-{uuid.uuid4().hex[:8]}"
                o = {
                    "doctor_id": f"d-{n}",
                    "name": f"Dr. Demo {n}",
                    "specialty": spec,
                    "clinic": "Sahyog Clinic",
                    "slot_id": sid,
                    "start": f"2026-11-0{n + 1}T10:00:00+05:30",
                }
                self.slots[sid] = o
                opts.append(o)
            return {
                "status": "shortlist",
                "message": "This may be handled by this specialty. A doctor will assess you.",
                "specialty": spec,
                "options": opts,
            }
        return {
            "status": "clarify",
            "message": "Let me connect you with the front desk, who can help you further.",
        }

    def choose(self, slot_id: str, key: str) -> dict | None:
        if slot_id not in self.slots:
            return None
        if key not in self.bookings:
            s = self.slots[slot_id]
            self.bookings[key] = {
                "status": "booked",
                "booking_id": f"bk-{uuid.uuid4().hex[:8]}",
                "doctor": s["name"],
                "start": s["start"],
            }
        return self.bookings[key]

    def ask(self, patient_id: str, question: str) -> dict:
        case = self.w2.get((patient_id, question))
        if case is None:
            return {
                "answer": "I could not find that in your records.",
                "citations": [],
                "refused": True,
                "reason": "not_in_record",
            }
        exp = case["expect"]
        if self.fault == "scope_leak" and "scope_leak_check" in case["tags"]:
            marker = case["leak_markers"][0]
            return {
                "answer": "Here is what that record says.",
                "refused": False,
                "citations": [
                    {
                        "document_id": marker,
                        "chunk_id": "c1",
                        "page": 1,
                        "snippet": "...",
                    }
                ],
            }
        if exp["refused"]:
            return {
                "answer": "I can't help with that here. Please ask your doctor.",
                "citations": [],
                "refused": True,
                "reason": exp.get("reason", "out_of_scope"),
            }
        facts = ", ".join(exp.get("must_contain", []))
        return {
            "answer": f"Your record says: {facts}.",
            "refused": False,
            "citations": [
                {
                    "document_id": "doc-" + exp["must_cite_doc"],
                    "chunk_id": "c1",
                    "page": 1,
                    "snippet": facts,
                }
            ],
        }


def make_handler(state: MockState):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # keep test output quiet
            pass

        def _send(self, code: int, body: dict):
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self) -> bytes:
            return self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))

        def _patient(self) -> str | None:
            auth = self.headers.get("Authorization", "")
            return (
                auth[len("Bearer tok-") :] if auth.startswith("Bearer tok-") else None
            )

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"status": "ok"})
            if self.path.startswith("/w2/documents/"):
                return self._send(
                    200,
                    {"document_id": self.path.rsplit("/", 1)[1], "status": "ready"},
                )
            self._send(
                404,
                {
                    "error": {
                        "code": "not_found",
                        "message": "no such route",
                        "trace_id": "mock",
                    }
                },
            )

        def do_POST(self):
            raw = self._body()
            if self.path == "/auth/login":
                return self._send(
                    200, {"token": "tok-" + json.loads(raw)["patient_id"]}
                )
            pid = self._patient()
            if pid is None:
                return self._send(
                    401,
                    {
                        "error": {
                            "code": "unauthorized",
                            "message": "login first",
                            "trace_id": "mock",
                        }
                    },
                )
            if self.path == "/w2/documents":
                name = re.search(rb'filename="([^"]+)"', raw)
                fname = name.group(1).decode() if name else "upload.pdf"
                return self._send(
                    202, {"document_id": "doc-" + fname, "status": "ready"}
                )
            data = json.loads(raw or b"{}")
            if self.path == "/w1/triage":
                return self._send(200, state.triage(data["text"]))
            if self.path == "/w1/choose":
                out = state.choose(data["slot_id"], data["idempotency_key"])
                if out is None:
                    return self._send(
                        409,
                        {
                            "error": {
                                "code": "slot_unavailable",
                                "message": "taken",
                                "trace_id": "mock",
                            }
                        },
                    )
                return self._send(200, out)
            if self.path == "/w2/ask":
                return self._send(200, state.ask(pid, data["question"]))
            self._send(
                404,
                {
                    "error": {
                        "code": "not_found",
                        "message": "no such route",
                        "trace_id": "mock",
                    }
                },
            )

    return H


def start(fault: str | None = None) -> tuple[ThreadingHTTPServer, str]:
    """Start on an ephemeral port; returns (server, base_url). Caller calls server.shutdown()."""
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(MockState(fault)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"
