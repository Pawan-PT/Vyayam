"""
VYAYAM build step 4: the youth gate (E-O9 field gate, E02).

The app plans for adults aged 18 to 100 only. No child row can exist today:
sign-up takes 18-100 and guardian consent can never be valid (E-G4 off).
PatientProfile.age_band and growth_stage are stored but unsigned, and this
gate never reads them: it decides on age alone, whatever the fields say.

youth_block(patient) is the ONE youth check. The safety arbiter (step 5)
calls it before any planning, so a missing or under-18 age never reaches the
adult defaults (v1_safety_logic.get_age_limits "age or 30") or the uncited
AGE_CAPS['under_18'] row in v1_constants.

A youth block stops training. It is not a medical referral and names no
doctor. YOUTH_BLOCK_TEXT is listed in docs/MENTOR_REVIEW_QUEUE.md.
"""

MIN_AGE = 18
MAX_AGE = 100

YOUTH_BLOCK_TEXT = (
    "Your plan needs a valid adult age (18 to 100). The app will not make "
    "a plan until your profile has one."
)

# Step 5 fix 1 (A s1_21): added by the safety arbiter after YOUTH_BLOCK_TEXT
# only when the user self-reported an injury key. Shown only, nothing stored.
YOUTH_REFERRAL_TEXT = (
    "You told us about an injury or pain. Please see a registered "
    "physiotherapist or doctor before you train."
)


def youth_block(patient):
    """None when the patient has a valid adult age. Otherwise a reason code:
    'no_patient', 'age_missing', 'age_invalid', 'under_18' or 'over_100'.
    Never reads age_band or growth_stage."""
    if patient is None:
        return 'no_patient'
    age = getattr(patient, 'age', None)
    if age is None:
        return 'age_missing'
    if isinstance(age, bool) or not isinstance(age, int):
        return 'age_invalid'
    if age < MIN_AGE:
        return 'under_18'
    if age > MAX_AGE:
        return 'over_100'
    return None
