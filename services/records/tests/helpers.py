from services.records import ingest
from services.records.models import AuthContext
from services.records.tests.fakes import make_pdf

LAB_A = [
    "Lab report\nPatient: Test A\nHbA1c 7.1 percent\nFasting glucose 128 mg/dL",
    "Lipid panel\nLDL cholesterol 162 mg/dL",
]
LAB_B = [
    "Lab report\nPatient: Test B\nHbA1c 9.9 percent\nSecret marker zebra-quartz-77"
]


def upload(pid, pages, key="k1", name="report.pdf"):
    """Enqueue and process one PDF the way the API would; returns (doc_id, final_status)."""
    doc_id, _ = ingest.enqueue(
        AuthContext.for_patient(pid), name, make_pdf(pages), key, ingest.new_trace_id()
    )
    return doc_id, ingest.process(doc_id, pid)
