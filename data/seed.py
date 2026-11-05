"""Seed synthetic doctors, clinics, slots, patients and consents. Usage: uv run python data/seed.py

Idempotent and deterministic: ids are uuid5 of stable keys, inserts are ON CONFLICT DO NOTHING, and the
random generator is seeded. Re-running adds nothing. Core-tier size (>= 3 doctors per specialty); the full plan
targets >= 10 per specialty and ~480k slots (ADR-13), which would not fit the demo database cap yet.
Slot window starts at a fixed Monday (SEED_START env overrides) so reseeding on another day stays idempotent.
"""

import datetime as dt
import os
import random
from datetime import timedelta, timezone

import psycopg
from people import PATIENTS, stable_id
from specialties import SPECIALTIES

DB = os.environ.get("DATABASE_URL", "postgresql://sahyog:sahyog@localhost:5432/sahyog")
SEED = 20261031
IST = timezone(timedelta(hours=5, minutes=30))
START = dt.date.fromisoformat(os.environ.get("SEED_START", "2026-11-02"))
WORKING_DAYS = 10
SLOT_MINUTES = 30
SLOTS_PER_BLOCK = 6  # three hours: morning 09:00 or afternoon 14:00

CLINICS = [
    ("Sahyog City Hospital", "Bengaluru", "hospital"),
    ("Sahyog Lakeside Clinic", "Bengaluru", "clinic"),
    ("Sahyog Riverside Clinic", "Pune", "clinic"),
]
EXTRA_DOCTORS = {
    "general_medicine": 1,
    "pediatrics": 1,
    "orthopedics": 1,
    "dermatology": 1,
}  # on top of 3 each

FIRST = [
    "Aarav",
    "Meenakshi",
    "Suresh",
    "Priya",
    "Vikram",
    "Kavita",
    "Arjun",
    "Nandini",
    "Rajesh",
    "Divya",
    "Sanjay",
    "Pooja",
    "Mohan",
    "Revathi",
    "Anil",
    "Shalini",
    "Gopal",
    "Neha",
    "Prakash",
    "Swati",
    "Ramesh",
    "Lata",
    "Naveen",
    "Geeta",
    "Yusuf",
    "Ayesha",
    "Tarun",
    "Bhavna",
    "Ashok",
    "Rekha",
]
LAST = [
    "Iyer",
    "Menon",
    "Rao",
    "Patil",
    "Nair",
    "Gupta",
    "Reddy",
    "Kapoor",
    "Bose",
    "Hegde",
    "Chopra",
    "Pillai",
    "Mishra",
    "Shetty",
    "Banerjee",
    "Naidu",
    "Khan",
    "Desai",
    "Varma",
    "Thakur",
]
LANGS = [
    ["en", "hi"],
    ["en", "kn"],
    ["en", "hi", "mr"],
    ["en"],
    ["en", "hi", "kn"],
    ["en", "ta"],
]

COUNT_TABLES = [
    "specialty",
    "clinic",
    "doctor",
    "slot",
    "patient",
    "consent",
    "document",
]


def build_doctors(rng: random.Random) -> list[dict]:
    names: set[str] = set()
    out = []
    for spec in SPECIALTIES:
        for _ in range(3 + EXTRA_DOCTORS.get(spec, 0)):
            while True:
                name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                if name not in names:
                    names.add(name)
                    break
            out.append(
                {
                    "id": stable_id("doctor", name),
                    "specialty": spec,
                    "clinic": stable_id(
                        "clinic", CLINICS[rng.randrange(len(CLINICS))][0]
                    ),
                    "name": name,
                    "languages": rng.choice(LANGS),
                    "block": rng.choice([9, 14]),
                }
            )
    return out


def slot_times(block_hour: int) -> list[dt.datetime]:
    times = []
    day, added = START, 0
    while added < WORKING_DAYS:
        if day.weekday() < 5:
            base = dt.datetime.combine(day, dt.time(block_hour), tzinfo=IST)
            times += [
                base + timedelta(minutes=SLOT_MINUTES * i)
                for i in range(SLOTS_PER_BLOCK)
            ]
            added += 1
        day += timedelta(days=1)
    return times


def seed(url: str = DB) -> dict[str, int]:
    rng = random.Random(SEED)
    doctors = build_doctors(rng)
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.executemany(
            "insert into specialty (name) values (%s) on conflict (name) do nothing",
            [(s,) for s in SPECIALTIES],
        )
        spec_id = dict(
            cur.execute("select name, specialty_id from specialty").fetchall()
        )
        cur.executemany(
            "insert into clinic (clinic_id, name, city, kind) values (%s,%s,%s,%s) on conflict do nothing",
            [(stable_id("clinic", n), n, c, k) for n, c, k in CLINICS],
        )
        cur.executemany(
            "insert into doctor (doctor_id, specialty_id, clinic_id, name, languages, synthetic) "
            "values (%s,%s,%s,%s,%s,true) on conflict do nothing",
            [
                (
                    d["id"],
                    spec_id[d["specialty"]],
                    d["clinic"],
                    d["name"],
                    d["languages"],
                )
                for d in doctors
            ],
        )
        cur.executemany(
            "insert into slot (slot_id, doctor_id, clinic_id, starts_at, capacity) values (%s,%s,%s,%s,1) "
            "on conflict (doctor_id, starts_at) do nothing",
            [
                (
                    stable_id("slot", f"{d['id']}:{t.isoformat()}"),
                    d["id"],
                    d["clinic"],
                    t,
                )
                for d in doctors
                for t in slot_times(d["block"])
            ],
        )
        cur.executemany(
            "insert into patient (patient_id, name, dob, phone, language, synthetic) values (%s,%s,%s,%s,%s,true) "
            "on conflict do nothing",
            [(p.patient_id, p.name, p.dob, p.phone, p.language) for p in PATIENTS],
        )
        # self-consent: the patient is their own grantee, so W2 has a valid consent row to enforce on expires_at
        cur.executemany(
            "insert into consent (consent_id, patient_id, grantee_id, scope, purpose, expires_at) "
            "values (%s,%s,%s,'LABS','self_access','2027-12-31T00:00:00+05:30') on conflict do nothing",
            [
                (stable_id("consent", p.key), p.patient_id, p.patient_id)
                for p in PATIENTS
            ],
        )
        out = counts(conn)
    seed_formulary(url)  # formulary and stock rows, needed by the scribe (ADR-20)
    return out


def seed_formulary(url: str = DB) -> dict[str, int]:
    """NLEM 2022 into `formulary`, and one stock row per clinic and medicine (synthetic quantities, as of now).
    Idempotent: existing rows are left alone, so a test that changes a quantity is not overwritten."""
    import csv

    from data.transforms.nlem import OUT, medicine_id

    meds: dict[str, dict] = {}
    for r in csv.DictReader(OUT.open()):
        meds.setdefault(
            medicine_id(r["medicine"]), r
        )  # a medicine listed in two sections keeps its first row
    rng = random.Random(SEED + 1)
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.executemany(
            "insert into formulary (medicine_id, name, nlem_no, section, levels, forms) values (%s,%s,%s,%s,%s,%s) "
            "on conflict do nothing",
            [
                (
                    mid,
                    r["medicine"].replace("*", "").strip(),
                    r["nlem_no"],
                    r["section"],
                    r["levels"],
                    r["forms_and_strengths"],
                )
                for mid, r in meds.items()
            ],
        )
        clinics = [
            c
            for (c,) in cur.execute(
                "select clinic_id from clinic order by clinic_id"
            ).fetchall()
        ]
        stock = []
        for mid in sorted(meds):
            for c in clinics:
                q = rng.choice([0, 6, 15, 40, 120, 300, 600])
                stock.append((mid, c, meds[mid]["forms_and_strengths"][:80], q))
        cur.executemany(
            "insert into medicine_stock (medicine_id, clinic_id, composition, qty, as_of) values (%s,%s,%s,%s,now()) "
            "on conflict do nothing",
            stock,
        )
        n_f = cur.execute("select count(*) from formulary").fetchone()[0]
        n_s = cur.execute("select count(*) from medicine_stock").fetchone()[0]
    return {"formulary": n_f, "medicine_stock": n_s}


def counts(conn: psycopg.Connection) -> dict[str, int]:
    return {
        t: conn.execute(f"select count(*) from {t}").fetchone()[0] for t in COUNT_TABLES
    }


if __name__ == "__main__":
    for table, n in seed().items():
        print(f"{table:10s} {n}")
