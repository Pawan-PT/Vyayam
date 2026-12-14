"""Build step 12: supplement and anti-doping guardrails (rules_E E-S1 to E-S8).

Switched on: E-S1, E-S2, E-S3, E-S7 and E-S8 (ENABLED_RULES). E-S4 and E-S6
are off in rules_E.yaml. E-S5 (under-18) is held until signed
(signoff_pack.md:131-132); under-18s cannot sign up and the supplement pages
refuse any youth_block() profile, so E-S5 cannot be reached. No guardian
notice is built.

A supplement log never changes training (conflicts_E.md E-C20, E-GAP-19,
round6_review #11). The rules' "amber ease load" label is not applied: this
module is never read by the safety arbiter or a plan engine, and it writes no
lane, hold or ReferralRecord. Referral is text only (there is no dietitian
role; ReferralRecord is doctor-only).

No dose anywhere: no dose field, no amount, no dose advice (E-S8). No test
scheme, brand or product is named (E-S3; E-S4 is off). No copied banned list
or substance table is stored or shown (E-S7): only the two official links.
Shown strings are listed in docs/MENTOR_REVIEW_QUEUE.md.
"""

# rules_E.yaml ids, derived by script (scratch_e\derive12.py): enabled in the
# file, minus E-S5 which is held until signed.
ENABLED_RULES = ('E-S1', 'E-S2', 'E-S3', 'E-S7', 'E-S8')
OFF_RULES = ('E-S4', 'E-S6')
HELD_RULES = ('E-S5',)

# oncall_report.md:130-131, verbatim. Never nadaindia.org (E-S7).
WADA_PROHIBITED_LIST_URL = 'https://www.wada-ama.org/en/prohibited-list'
NADA_INDIA_URL = 'https://nadaindia.yas.gov.in/'
OFFICIAL_LINKS = (
    ('WADA Prohibited List', WADA_PROHIBITED_LIST_URL),
    ('NADA India', NADA_INDIA_URL),
)

# The only thing stored about a product: its kind. E-S2 needs it.
PRE_WORKOUT, WEIGHT_LOSS, MUSCLE_BUILDING, OTHER = (
    'pre_workout', 'weight_loss', 'muscle_building', 'other')
CATEGORY_CHOICES = [
    (PRE_WORKOUT, 'Pre-workout'),
    (WEIGHT_LOSS, 'Weight-loss'),
    (MUSCLE_BUILDING, 'Muscle-building'),
    (OTHER, 'Something else'),
]
E_S2_CATEGORIES = (PRE_WORKOUT, WEIGHT_LOSS, MUSCLE_BUILDING)

# Shown strings, each beside its rule in docs/MENTOR_REVIEW_QUEUE.md.
TEXT = {
    'E-S1': ('Strict liability: you are responsible for any banned substance found in '
             'your body, even if it came from a supplement. Please ask a doctor or a '
             'sports dietitian to review any supplement you use.'),
    'E-S2': ('We advise against pre-workout, weight-loss and muscle-building products. '
             'Please talk to a doctor or a sports dietitian about this product. '
             'Your training does not stop.'),
    'E-S3': ('If you choose to use a supplement, use only products that an independent '
             'third party has audited. No supplement is fully safe.'),
    'E-S7': 'For the banned list, use the live official pages:',
    'E-S8': 'The app gives no supplement dose. Please ask a sports dietitian.',
}
PAGE_TEXT = {
    'title': 'Supplements',
    'log_heading': 'Log a supplement',
    'kind_label': 'What kind of product is it?',
    'log_button': 'Log it',
    'logged': 'Logged.',
    'banned_button': 'See the banned list',
    'dose_button': 'Ask about a dose',
    'back': 'Back to supplements',
    'nav_link': 'Supplements',
}


def is_adult(patient):
    from .youth import MIN_AGE
    age = getattr(patient, 'age', None)
    return isinstance(age, int) and not isinstance(age, bool) and age >= MIN_AGE


def log_cards(patient, category):
    """[(rule id, text)] shown after a log. E-S1 for any log; E-S2 for the
    three product kinds it names; E-S3 for an adult (logging is the choice)."""
    cards = [('E-S1', TEXT['E-S1'])]
    if category in E_S2_CATEGORIES:
        cards.append(('E-S2', TEXT['E-S2']))
    if is_adult(patient):
        cards.append(('E-S3', TEXT['E-S3']))
    return cards


def record_log(patient, category):
    """Store one log (kind and time only). Returns the row, or None for an
    unknown kind. Touches nothing else."""
    from .models import SupplementLog
    if category not in dict(CATEGORY_CHOICES):
        return None
    return SupplementLog.objects.create(patient=patient, category=category)
