"""Build step 6b: adult red triggers asked before every session.

The trigger set is TRIGGERS in red_triggers_data.py, derived from the rule
files by scripts/derive_red_triggers.py. Each derived rule is either asked
as one question here (its own self-report input), enforced by the red hold
(s4_23), or listed in NO_ENTRY_POINT (only a coach or a device can report it,
and the app has no such input). A test checks that every derived rule falls
in exactly one of these three.

A "yes" is a red flag (E-O2): a red hold the app cannot lift, then an E-O2
referral to the linked doctor or an audited denial (E-O1, E-O2).

Question words name a body area and what the athlete feels. They name no
diagnosis and no tissue (A s5_25). Listed in docs/MENTOR_REVIEW_QUEUE.md.
"""
from .red_triggers_data import HEART_TRIGGERS, TRIGGERS

# key -> (rule id, question). One question per self-report input.
QUESTIONS = [
    ('pain_one_spot', 'E-F2',
     'Do you have pain in one spot on your body that hurts when you walk or '
     'stand, when you rest, or at night?'),
    ('pain_hop_toes', 'E-F3',
     'Does it hurt when you hop, or when you rise up onto your toes?'),
    ('pain_shin_foot', 'E-F4',
     'Do you have pain at the front of your shin, on the top of your foot on '
     'the inner side, or on the outer edge of your foot near the middle?'),
    ('knock_neck_limbs', 's4_02',
     'Since a knock to your head, neck or body, did you black out or have a '
     'fit, or do you have neck pain, a neck that is sore to touch, or '
     'weakness, tingling or numbness in your arms or legs?'),
    ('knock_head_feel', 's4_03',
     'Since a knock to your head or a hard jolt to your neck, do you have a '
     'headache, feel dizzy or confused, or feel "not right"?'),
    ('knock_worse', 's4_04',
     'Since a knock to your head, has a headache got worse, have you been '
     'sick (vomited), do you feel more confused or hard to wake, or do you '
     'have new weakness, numbness or a fit?'),
    ('heat_feel', 's4_06',
     'After exercise in hot or humid weather, do you now feel very tired, '
     'dizzy or sick, or have a headache or cramps?'),
]

# s4_23 (no same-day return after a head knock) needs no question: a "yes"
# to s4_02, s4_03 or s4_04 opens a red hold that no role and no later "no"
# can lift, so a request to resume is always refused (and audited).
HELD_BY_RED_HOLD = {'s4_23': ('s4_02', 's4_03', 's4_04')}

# Inputs the app does not have. No new coach screen is built (6b brief).
NO_ENTRY_POINT = {
    's4_05': 'coach-entered confusion, collapse or cannot stand; session heat level; '
             'phone fall detection: no such input in the app',
}
NOT_WIRED_INPUTS = [
    ('s4_02', 'coach-entered loss of consciousness, seizure or deformity (session log)'),
    ('s4_03', 'coach-entered visible signs after impact (session log)'),
    ('s4_04', 'head-impact record and time (session log)'),
    ('s4_06', 'session heat-stress level (session log)'),
]

URGENT = ('emergency now', 'same day')
EMERGENCY = 'emergency now'

# Conductor ruling (6b): a wired trigger whose rule routes "emergency now"
# (rules_A s4_02 :2591-2597, s4_04 :2746-2750) shows this line first on the
# page right after the "yes", then the 6a doctor line. Words come only from
# the rules' routing fields; 112 is India's single emergency number. Later
# stop pages show the 6a doctor line only. Ships only after the mentor OKs
# it (docs/MENTOR_REVIEW_QUEUE.md).
# Fix 1: both rules route to the ambulance service, which transports the
# athlete; neither offers going to hospital yourself.
EMERGENCY_TEXT = 'Get emergency help now. Call 112 for an ambulance.'
# s4_02 receiver_instructions: the on-site adult "keeps the athlete still and
# does not move them".
EMERGENCY_EXTRA = {'s4_02': 'Stay still. Do not move.'}


def emergency_rules():
    """Wired (asked) triggers whose routing urgency is 'emergency now'."""
    asked = {r for _, r, _ in QUESTIONS} | {r for _, r, _ in HEART_QUESTIONS}
    return [t['rule_id'] for t in TRIGGERS + HEART_TRIGGERS
            if t['rule_id'] in asked and t['urgency'] == EMERGENCY]


def emergency_text(rule_ids):
    """The emergency line for these rules, or '' when none routes emergency."""
    hits = [r for r in rule_ids if r in emergency_rules()]
    if not hits:
        return ''
    extra = [EMERGENCY_EXTRA[r] for r in hits if r in EMERGENCY_EXTRA]
    return ' '.join([EMERGENCY_TEXT] + sorted(set(extra)))


def rule_urgency(rule_id):
    """'urgent' when the rule's routing says emergency now or same day, else
    'routine' (E-F rules set no urgency). The urgency is the referral's only."""
    for t in TRIGGERS + HEART_TRIGGERS:
        if t['rule_id'] == rule_id:
            return 'urgent' if t['urgency'] in URGENT else 'routine'
    return 'urgent'  # unknown rule: fail closed


def derived_ids():
    return [t['rule_id'] for t in TRIGGERS]


def question_keys():
    return [k for k, _, _ in QUESTIONS] + [k for k, _, _ in HEART_QUESTIONS]

# --- Step 7: heart screening (build_order step 7) ----------------------------
# HEART_TRIGGERS is derived from the rule files like TRIGGERS. A "yes" opens a
# kind=heart HoldRecord that no role can lift (E-C14 stays UNRESOLVED), then a
# referral whose router (E-O1 / E-O2 / E-O7) comes from the rule's own fields.
# Words name what the athlete feels or was told; no diagnosis, no tissue
# (A s5_25). Listed in docs/MENTOR_REVIEW_QUEUE.md.
HEART_QUESTIONS = [
    ('heart_exercise_signs', 'E-H1',
     'Have you ever fainted without knowing why, or had chest pain, a racing '
     'or pounding heartbeat, or unusual breathlessness when you exercise?'),
    ('heart_faint_during', 'E-H2',
     'Have you fainted or passed out during exercise?'),
    ('heart_faint_after', 'E-H3',
     'Have you fainted or passed out just after exercise?'),
    ('heart_last_session', 'E-H4',
     'During or after your last session, did you have new chest discomfort, '
     'feel faint or nearly faint, have a racing or skipping heartbeat, or get '
     'unusually short of breath?'),
    ('heart_fever_today', 'E-H5',
     'Do you have a fever, or an infection in your chest, today?'),
    ('heart_family', 'E-H6',
     'Has anyone in your close family (parent, brother, sister or child) died '
     'suddenly before age 50, or been told they have a heart problem that runs '
     'in families?'),
    ('heart_lung_told', 'E-A5',
     'Has a doctor told you that you have a heart or lung problem, or do you '
     'use an inhaler for your breathing?'),
    ('heart_after_illness', 's4_10',
     'Since a recent infection or illness, do you get chest pain, '
     'breathlessness, a pounding or racing heartbeat, or feel faint, at rest '
     'or when you exercise?'),
]

# Observer-only inputs: the athlete cannot report these about themselves.
HEART_NO_ENTRY_POINT = {
    's4_01': 'collapse with no normal response, no normal breathing, a seizure '
             'seen by the coach, or the camera losing the upright pose: only an '
             'observer can report these, and the app has no coach or camera '
             'alert input. Its emergency line is therefore never shown.',
}

# The 6a onboarding absolute-stop keys that are heart answers. Their holds
# are kind=heart from step 7 (round5_review #11). Rule id per key.
ONBOARDING_HEART_KEYS = {'chest_pain_exertion': 'E-H1', 'recent_cardiac_event': 'E-A5'}


def heart_ids():
    return [t['rule_id'] for t in HEART_TRIGGERS]


def heart_router(rule_id):
    """The E-O router the rule's own fields give (scripts/derive_red_triggers.py)."""
    for t in HEART_TRIGGERS:
        if t['rule_id'] == rule_id:
            return t['router']
    return 'E-O2'  # unknown: a red flag routes to a doctor


def all_questions():
    """(key, rule, text, kind) for the pre-session check: 6b then heart."""
    return ([(k, r, q, 'red') for k, r, q in QUESTIONS]
            + [(k, r, q, 'heart') for k, r, q in HEART_QUESTIONS])
