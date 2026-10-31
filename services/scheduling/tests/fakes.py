"""Tiny fakes so Lane 3 tests do not depend on other lanes' modules."""

from pydantic import BaseModel

from services.scheduling.repo import MemRepo

SLUGS = (
    "dermatology",
    "orthopedics",
    "ent",
    "ophthalmology",
    "endocrinology",
    "neurology",
    "gastroenterology",
    "pediatrics",
    "urology",
    "general_medicine",
    "cardiology",
    "obstetrics_gynecology",
)


class FakeLLM:
    """Records calls. `reply` is a dict of SpecialtyMatch fields, or an exception to raise."""

    def __init__(self, reply=None):
        self.reply = reply if reply is not None else {}
        self.calls: list[str] = []

    def complete(
        self,
        prompt: str,
        schema: type[BaseModel],
        *,
        trace_id: str,
        timeout_s: int = 20,
    ):
        self.calls.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return schema(**self.reply)


def mem_repo(**kw) -> MemRepo:
    return MemRepo(specialties=SLUGS, **kw)
