"""Shared input validation helpers (DA-C13).

Mirrors therapist_app's _safe_int pattern so every JSON/form endpoint
clamps client-supplied numbers instead of crashing (500) on junk or
persisting absurd values (pain 999, negative sets, form_score 10**6).

Canonical clamp ranges:
    pain / severity   0–10
    session RPE       1–10
    sets              0–20
    reps              0–100
    form score        0–100
    rest seconds      0–600
"""


def safe_int(value, default, lo, hi):
    """Parse int with clamping; junk → default."""
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


ADULT_AGE = 18
MAX_AGE = 100  # PatientProfile.age MaxValueValidator(100)


def parse_age(value):
    """Build step 2: the one age check for every path that saves an age.

    Accepts 18-100, the PatientProfile.age validator range, on every path.
    Returns (age, None), (None, 'bad') for blank, not a whole number or outside
    1..MAX_AGE, or (None, 'minor') for 1-17. Never clamps and never returns a default:
    a refused age must save nothing."""
    try:
        age = int(str('' if value is None else value).strip())
    except ValueError:
        return None, 'bad'
    if age < 1 or age > MAX_AGE:
        return None, 'bad'
    if age < ADULT_AGE:
        return None, 'minor'
    return age, None


def safe_float(value, default, lo, hi):
    """Parse float with clamping; junk/NaN/inf → default."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v or v in (float('inf'), float('-inf')):  # NaN / inf guard
        return default
    return max(lo, min(hi, v))
