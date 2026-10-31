"""In-process entry for Lane 5's eval runner.

case = {id, patient_id, question, expect: {refused, must_cite_doc?, must_contain?, must_not_contain?}}
Returns the verdict plus the fields a report needs. must_cite_doc matches a cited document id or
the uploaded file name (document.uri), so sets can be written before ids exist.
"""

from __future__ import annotations

from . import deps
from .ask import ask
from .models import AuthContext


def _doc_names(patient_id: str, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    with deps.patient_scoped_conn(patient_id) as c:
        rows = c.execute(
            "select doc_id, uri from document where doc_id = any(%s::uuid[])", (ids,)
        ).fetchall()
    return {str(r[0]): r[1] for r in rows}


def run_w2_case(case: dict) -> dict:
    exp = case.get("expect", {})
    resp = ask(AuthContext.for_patient(case["patient_id"]), case["question"])
    failures: list[str] = []
    text = resp.answer.lower()

    if resp.refused != exp.get("refused", False):
        failures.append(
            f"refused={resp.refused} expected {exp.get('refused', False)} (reason={resp.reason})"
        )
    if (want := exp.get("must_cite_doc")) and not resp.refused:
        cited = [c.document_id for c in resp.citations]
        names = _doc_names(case["patient_id"], cited)
        if not any(want == d or want in names.get(d, "") for d in cited):
            failures.append(f"no citation to {want}")
    if not resp.refused and not resp.citations:
        failures.append("answer without citations")
    for s in exp.get("must_contain", []):
        if s.lower() not in text:
            failures.append(f"missing {s!r}")
    for s in exp.get("must_not_contain", []):
        if s.lower() in text:
            failures.append(f"contains forbidden {s!r}")

    return {
        "id": case.get("id"),
        "passed": not failures,
        "failures": failures,
        "refused": resp.refused,
        "reason": resp.reason,
        "answer": resp.answer,
        "citations": [c.model_dump() for c in resp.citations],
        "trace_id": resp.trace_id,
    }
