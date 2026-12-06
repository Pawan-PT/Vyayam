"""
VYAYAM build step 5: the safety arbiter (E-O3, E-O8).

decide(patient) is the ONE answer to "may the app plan for this athlete?".
Every plan path calls it: generate_v1_session, the v1 session cache and demo
path, legacy utils.generate_prescription, the therapist session pages and
back_lane.stop_response (so every route that guards with it).

Order (first match wins):
  red   - absolute_stop, back_lane() doctor lane, youth_block(), or an open
          red/heart HoldRecord (step 6a)
  hold  - AvailabilityStatus.medical_hold, read directly, RTP flag on or off
  back  - back_lane() therapist lane: only the published therapist plan runs
  amber - an existing modifier applies (last session traffic light, repeated
          pain pattern). The arbiter only labels it; the engine applies it.
  green - none of the above

It composes the existing checks and re-implements none of them. back_lane()
is called unchanged. Hold beats back: a held athlete gets no therapist plan
either (fail closed; UNRESOLVED -- HUMAN REVIEW, a therapist exception is a
later step). Any error, or a missing or malformed patient, is red: no
exercises are shown.

The Bayesian/data collector (v1_data_collector) is not read here: it may
supply plan data only and can never refer, hold, release or clear (E-O8).
Shown text names no diagnosis and no body tissue (A s5_25) and is listed in
docs/MENTOR_REVIEW_QUEUE.md.
"""
import logging

from . import back_lane as _bl
from .youth import YOUTH_BLOCK_TEXT, YOUTH_REFERRAL_TEXT, youth_block

logger = logging.getLogger(__name__)

RED, HOLD, BACK, AMBER, GREEN = 'red', 'hold', 'back', 'amber', 'green'
ORDER = (RED, HOLD, BACK, AMBER, GREEN)
STOP_LANES = (RED, HOLD, BACK)  # no app exercises

# Step 6a (round5_review #6): the only red stop text the athlete sees. The
# stored option labels (absolute_stop_reason) are never shown: they can name
# a diagnosis (A s5_25). Listed in docs/MENTOR_REVIEW_QUEUE.md.
ABSOLUTE_STOP_DEFAULT = (
    'One of your answers means you need to see a doctor before you train. '
    'The app will not show a plan for now.'
)
FAIL_CLOSED_TEXT = (
    "The app cannot check your safety details right now, so it will not "
    "show a plan. Please try again later."
)


def _hold_text():
    from .rtp.config import ATHLETE_HOLD_TEXT
    return ATHLETE_HOLD_TEXT


def _decision(lane, reason, text='', back_lane=None):
    return {'lane': lane, 'reason': reason, 'text': text, 'back_lane': back_lane}


def _held(patient):
    """True when a medical hold is set. Read directly, not via is_held(),
    which returns False while RTP_ENABLED is off. A read error is a hold."""
    from .rtp.models import AvailabilityStatus
    return AvailabilityStatus.objects.filter(
        patient=patient, medical_hold=True).exists()


def _amber_reasons(patient):
    """Labels only. The engine applies these modifiers itself."""
    from .v1_prescription_engine import _get_last_traffic_light
    from .v1_safety_logic import get_pain_pattern_escalation
    reasons = []
    if _get_last_traffic_light(patient) in ('yellow', 'red'):
        reasons.append('last_session_light')
    esc = get_pain_pattern_escalation(patient)
    if esc.get('regress') or esc.get('pause'):
        reasons.append('pain_pattern')
    return reasons


def decide(patient):
    """{'lane': red|hold|back|amber|green, 'reason': str, 'text': str,
    'back_lane': back_lane() dict to show, or None}. Never raises."""
    try:
        return _decide(patient)
    except Exception:
        logger.exception('safety arbiter failed; failing closed')
        return _decision(RED, 'arbiter_error', FAIL_CLOSED_TEXT)


def _decide(patient):
    from .models import PatientProfile
    if (not isinstance(patient, PatientProfile) or patient.pk is None
            or patient._state.adding):  # not a stored profile
        return _decision(RED, 'bad_patient', FAIL_CLOSED_TEXT)

    lane = _bl.back_lane(patient)
    if patient.absolute_stop:
        return _decision(RED, 'absolute_stop', ABSOLUTE_STOP_DEFAULT,
                         lane if lane and lane['lane'] == _bl.DOCTOR else None)
    if lane and lane['lane'] == _bl.DOCTOR:
        return _decision(RED, 'doctor_lane', lane['text'], lane)
    youth = youth_block(patient)
    if youth:
        text = YOUTH_BLOCK_TEXT
        # Fix 3 (A s1_21): a self-reported injury key also gets the referral
        # line. Shown only; nothing is stored.
        if any(_bl.FLAG_LANES.get(k) == _bl.THERAPIST for k in _bl._flags(patient)):
            text = text + ' ' + YOUTH_REFERRAL_TEXT
        return _decision(RED, 'youth_' + youth, text)

    # Step 6a: an open red or heart hold record is red, so an untick of the
    # answer that opened it cannot give green. A read error raises: red.
    from .rtp.availability import open_red_holds
    if open_red_holds(patient).exists():
        return _decision(RED, 'red_hold', ABSOLUTE_STOP_DEFAULT)

    try:
        held = _held(patient)
    except Exception:
        logger.exception('hold read failed; treating as held')
        return _decision(HOLD, 'hold_read_error', _hold_text())
    if held:
        return _decision(HOLD, 'medical_hold', _hold_text())

    if lane:  # therapist lane (doctor returned above)
        return _decision(BACK, 'therapist_lane', lane['text'], lane)

    amber = _amber_reasons(patient)
    if amber:
        return _decision(AMBER, ','.join(amber))
    return _decision(GREEN, 'none')


def stops(patient):
    """True when the app must show no exercises (red, hold or back)."""
    return decide(patient)['lane'] in STOP_LANES


def stopped_session(patient, decision):
    """The session dict every v1 caller gets when the arbiter stops: no
    exercises, the decision text as stop_reason."""
    data = {
        'status': 'stopped',
        'stop_reason': decision['text'],
        'safety_lane': decision['lane'],
        'meta': {'patient_id': getattr(patient, 'patient_id', ''),
                 'patient_name': getattr(patient, 'name', '')},
        'modifiers_applied': {}, 'warmup': {}, 'working_sets': [],
        'cooldown': {}, 'session_summary': {},
    }
    if decision['back_lane']:
        data['back_lane'] = dict(decision['back_lane'])
    return data
