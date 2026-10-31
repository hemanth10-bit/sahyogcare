"""Canonical specialty slugs and a symptom/condition -> specialty crosswalk.

UNREVIEWED BY A CLINICIAN: agent-drafted, hand-checkable, for demo routing only. Not clinically validated.
Slugs are language-agnostic keys (RULES C); `name` in the specialty table stores the slug.
Every slug used in evals/sets/w1.jsonl must be listed here (tested in data/tests/test_seed.py).
"""

REVIEWED_BY_CLINICIAN = False

SPECIALTIES: list[str] = [
    "general_medicine",
    "pediatrics",
    "cardiology",
    "dermatology",
    "endocrinology",
    "ent",
    "gastroenterology",
    "neurology",
    "obstetrics_gynecology",
    "ophthalmology",
    "orthopedics",
    "urology",
    "pulmonology",
    "psychiatry",
    "nephrology",
    "oncology",
    "dentistry",
    "rheumatology",
]

# Lowercase keywords (Hindi-English transliterations alongside) -> primary specialty slug.
# Matching is the router's job; this table is the hand-checkable source of truth for labels.
CROSSWALK: dict[str, str] = {
    # skin
    "rash": "dermatology",
    "itching": "dermatology",
    "khujli": "dermatology",
    "acne": "dermatology",
    "eczema": "dermatology",
    "hair loss": "dermatology",
    # bones and joints
    "knee pain": "orthopedics",
    "ghutne mein dard": "orthopedics",
    "fracture": "orthopedics",
    "back pain": "orthopedics",
    "shoulder pain": "orthopedics",
    "joint swelling": "orthopedics",
    "joint stiffness": "rheumatology",
    "morning stiffness": "rheumatology",
    # ear nose throat
    "blocked ear": "ent",
    "hearing loss": "ent",
    "sore throat": "ent",
    "sinus": "ent",
    "nosebleed": "ent",
    # eyes
    "blurred vision": "ophthalmology",
    "eye strain": "ophthalmology",
    "red eye": "ophthalmology",
    # hormones
    "excess thirst": "endocrinology",
    "frequent urination at night": "endocrinology",
    "weight loss unexplained": "endocrinology",
    "thyroid": "endocrinology",
    "diabetes": "endocrinology",
    # brain and nerves
    "migraine": "neurology",
    "one-sided headache": "neurology",
    "numbness": "neurology",
    "dizziness": "neurology",
    "tremor": "neurology",
    # digestion
    "acidity": "gastroenterology",
    "heartburn": "gastroenterology",
    "stomach pain": "gastroenterology",
    "constipation": "gastroenterology",
    "loose motion": "gastroenterology",
    "jaundice": "gastroenterology",
    # children
    "child fever": "pediatrics",
    "baby cough": "pediatrics",
    "bachche ko bukhar": "pediatrics",
    "child growth": "pediatrics",
    "vaccination": "pediatrics",
    # urinary
    "burning urine": "urology",
    "kidney stone": "urology",
    "blood in urine": "urology",
    "reduced urine output": "nephrology",
    "swollen legs and face": "nephrology",
    # women's health
    "pregnancy": "obstetrics_gynecology",
    "irregular periods": "obstetrics_gynecology",
    "pelvic pain": "obstetrics_gynecology",
    # heart and lungs
    "high blood pressure": "cardiology",
    "palpitations": "cardiology",
    "leg swelling with breathlessness": "cardiology",
    "chronic cough": "pulmonology",
    "wheezing": "pulmonology",
    "breathlessness on exertion": "pulmonology",
    # mind
    "low mood": "psychiatry",
    "anxiety": "psychiatry",
    "sleeplessness": "psychiatry",
    # others
    "lump": "general_medicine",
    "fever": "general_medicine",
    "body ache": "general_medicine",
    "fatigue": "general_medicine",
    "feeling unwell": "general_medicine",
    "weight gain": "general_medicine",
    "toothache": "dentistry",
    "gum bleeding": "dentistry",
    "cancer follow-up": "oncology",
}

# Two-specialty cases in the W1 set: primary -> alternative the shortlist may add.
ALTERNATES: dict[str, str] = {
    "urology": "orthopedics",
    "general_medicine": "cardiology",
    "obstetrics_gynecology": "dermatology",
}
