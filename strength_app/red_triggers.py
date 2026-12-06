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
from .red_triggers_data import TRIGGERS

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
    asked = {r for _, r, _ in QUESTIONS}
    return [t['rule_id'] for t in TRIGGERS if t['rule_id'] in asked and t['urgency'] == EMERGENCY]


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
    for t in TRIGGERS:
        if t['rule_id'] == rule_id:
            return 'urgent' if t['urgency'] in URGENT else 'routine'
    return 'urgent'  # unknown rule: fail closed


def derived_ids():
    return [t['rule_id'] for t in TRIGGERS]


def question_keys():
    return [k for k, _, _ in QUESTIONS]
