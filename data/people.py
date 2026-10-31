"""Synthetic patients, shared by seed.py and gen_reports.py so ids match without a database round-trip.

All names and numbers are invented. IDs are uuid5 of a fixed namespace, so reseeding is idempotent.
"""

import uuid
from dataclasses import dataclass

NAMESPACE = uuid.UUID("5a4f09a0-0000-4000-8000-000000000001")


def stable_id(kind: str, key: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{kind}:{key}")


@dataclass(frozen=True)
class Person:
    key: str
    name: str
    sex: str  # "F" / "M"; only used to pick plausible lab ranges
    dob: str
    language: str  # "en" or "hi-en" is an intake language; stored as en/hi
    phone: str

    @property
    def patient_id(self) -> uuid.UUID:
        return stable_id("patient", self.key)


PATIENTS: list[Person] = [
    Person("p01", "Anita Deshmukh", "F", "1991-03-14", "en", "+919000000001"),
    Person("p02", "Rohit Venkataraman", "M", "1984-07-02", "en", "+919000000002"),
    Person("p03", "Sunita Bhargava", "F", "1962-11-23", "hi", "+919000000003"),
    Person("p04", "Imran Qureshi", "M", "1975-01-30", "en", "+919000000004"),
    Person("p05", "Lakshmi Narayanan", "F", "1958-09-09", "en", "+919000000005"),
    Person("p06", "Harpreet Sandhu", "M", "1993-05-18", "hi", "+919000000006"),
    Person("p07", "Meera Joshi", "F", "1988-12-05", "en", "+919000000007"),
    Person("p08", "Karthik Subramanian", "M", "1970-04-21", "en", "+919000000008"),
    Person("p09", "Farida Sheikh", "F", "2001-08-27", "hi", "+919000000009"),
    Person("p10", "Dinesh Kulkarni", "M", "1966-02-11", "en", "+919000000010"),
]
