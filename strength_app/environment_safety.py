"""Build step 9: air-quality rules E-A1 to E-A6 (rules_E.yaml).

Input: an optional CPCB AQI number (0-500) with its date and source, entered
by the athlete on the pre-session check (presession.py). The app makes no
network call and has no mask field.

A reading counts only on its own entry date: it must be entered today and
be dated today. Any other reading counts as missing (round6_review #2).
Missing means no AQI action and a neutral note asking for today's reading.

Red AQI (E-A3, E-A4) stops outdoor work only. Outdoor work is the app
session of an athlete whose training_location is outdoor or mixed
(OUTDOOR_LOCATIONS), and pitch football work (PITCH_TEST_IDS: the football
field tests run on a pitch). It is not the safety arbiter's red lane: no
doctor text, no ReferralRecord, no hold. An indoor athlete's plan is
unchanged. The arbiter's red, hold and back lanes are checked first by every
caller and win over AQI. E-A5 (asthma, heart or lung condition) stays as
step 7 built it (red_triggers.HEART_QUESTIONS).

E-A2 eases outdoor work only, as its text says: the athlete sees the rule's
own words. No number is added (no shorter time, no lower load).
E-A6: no input lets an athlete offer a mask; nothing overrides a red AQI day.
Shown strings are listed in docs/MENTOR_REVIEW_QUEUE.md.
"""
from django.utils import timezone

GREEN, AMBER, RED = 'green', 'amber', 'red'
AIR_LANE = 'air'  # the stop page's lane label; never safety_arbiter.RED

AQI_MIN, AQI_MAX = 0, 500
SOURCE_MAX = 60

# (rule id, lowest AQI, highest AQI, level, action text quoted verbatim from
# rules_E.yaml). The triggers are "CPCB AQI is 0-100." and so on.
AQI_BANDS = (
    ('E-A1', 0, 100, GREEN, 'green progress: train as planned'),
    ('E-A2', 101, 200, AMBER,
     'amber ease load: shorten or ease prolonged outdoor work, or move hard work indoors'),
    ('E-A3', 201, 300, RED,
     'red stop, no referral: no outdoor training today; use an indoor session or rest'),
    ('E-A4', 301, 500, RED,
     'red stop, no referral: no outdoor training; avoid mornings and late evenings most'),
)
# E-A6, quoted verbatim. Kept by having no mask input at all.
E_A6_ACTION = 'red stop, no referral: keep the AQI rule; a mask does not change the lane'

OUTDOOR_LOCATIONS = ('outdoor', 'mixed')  # PatientProfile.TRAINING_LOCATION_CHOICES
PITCH_PATTERNS = ('sprint', 'cod')        # FOOTBALL_ASSESSMENT_TESTS run on a pitch


def _pitch_test_ids():
    from .v1_football_constants import FOOTBALL_ASSESSMENT_TESTS
    return frozenset(t['test_id'] for t in FOOTBALL_ASSESSMENT_TESTS
                     if t.get('pattern') in PITCH_PATTERNS)


PITCH_TEST_IDS = _pitch_test_ids()

# Shown strings (docs/MENTOR_REVIEW_QUEUE.md). Each is the rule's action
# text after its lane label, with the athlete's own reading in front.
SHOWN = {
    'E-A2': 'Air quality today: AQI {aqi}. Shorten or ease prolonged outdoor work, '
            'or move hard work indoors.',
    'E-A3': 'Air quality today: AQI {aqi}. No outdoor training today. '
            'Use an indoor session or rest.',
    'E-A4': 'Air quality today: AQI {aqi}. No outdoor training. '
            'Avoid mornings and late evenings most.',
}
MISSING_TEXT = ("No air quality reading for today. You can add today's CPCB AQI "
                "on the safety check.")
INPUT_ERROR_TEXT = ('Air quality: enter a whole number from 0 to 500, its date and '
                    'its source, or leave all three empty.')


def band(aqi):
    """The AQI_BANDS row for a whole number 0-500, else None."""
    if isinstance(aqi, bool) or not isinstance(aqi, int):
        return None
    for row in AQI_BANDS:
        if row[1] <= aqi <= row[2]:
            return row
    return None


def parse_input(aqi, day, source):
    """Pre-session input -> (reading dict or None, error text or '').
    All three empty: no reading. AQI must be a whole number 0-500, the date
    an ISO date, the source non-empty."""
    from datetime import date
    aqi, day, source = (str(v or '').strip() for v in (aqi, day, source))
    if not aqi and not day and not source:
        return None, ''
    try:
        value = int(aqi) if aqi.isdigit() else None
        when = date.fromisoformat(day)
    except ValueError:
        return None, INPUT_ERROR_TEXT
    if value is None or band(value) is None or not source or len(source) > SOURCE_MAX:
        return None, INPUT_ERROR_TEXT
    return {'aqi': value, 'reading_date': when, 'source': source}, ''


def save_reading(patient, reading):
    from .models import AirQualityReading
    return AirQualityReading.objects.create(patient=patient, **reading)


def current_reading(patient):
    """Today's reading, or None (missing). The newest reading entered today
    counts only when it is also dated today."""
    from .models import AirQualityReading
    today = timezone.localdate()
    row = (AirQualityReading.objects.filter(patient=patient)
           .order_by('-entered_at', '-pk').first())
    if row is None or timezone.localdate(row.entered_at) != today or row.reading_date != today:
        return None
    return row


def today_band(patient):
    row = current_reading(patient)
    return (band(row.aqi), row.aqi) if row else (None, None)


def is_outdoor(patient):
    return getattr(patient, 'training_location', '') in OUTDOOR_LOCATIONS


def air_stop(patient, pitch=False):
    """{'rule_id', 'aqi', 'text'} when red AQI stops this work, else None.
    pitch=True: the work is pitch football work, whatever the location."""
    try:
        row, aqi = today_band(patient)
    except Exception:  # a read error is missing data: no AQI action
        return None
    if row is None or row[3] != RED or not (pitch or is_outdoor(patient)):
        return None
    return {'rule_id': row[0], 'aqi': aqi, 'text': SHOWN[row[0]].format(aqi=aqi)}


def air_note(patient, pitch=False):
    """The note for outdoor work that is not stopped: E-A2 words on an amber
    day, the missing-reading note when there is no reading today, else ''."""
    if not (pitch or is_outdoor(patient)):
        return ''
    try:
        row, aqi = today_band(patient)
    except Exception:
        return MISSING_TEXT
    if row is None:
        return MISSING_TEXT
    if row[3] == AMBER:
        return SHOWN[row[0]].format(aqi=aqi)
    return ''


def stamp_result(patient, result):
    """Fix 2: mark a saved exercise result with its athlete and save time,
    so a red AQI day can tell today's results from older ones."""
    result['aqi_pid'] = patient.pk
    result['saved_at'] = timezone.now().isoformat()
    return result


def red_day_results(patient, results):
    """Fix 2 (step9_recheck #1, conductor ruling): on a red AQI day, only the
    results this athlete saved today (timezone.localdate(), the date the AQI
    check uses) no later than when today's reading was entered (a save is
    refused once the reading exists, and the clock can repeat a tick). Everything else (an
    older day, another athlete, no stamp) is dropped."""
    from datetime import datetime
    row = current_reading(patient)
    if row is None:
        return []
    today = timezone.localdate()
    kept = []
    for res in results or []:
        if not isinstance(res, dict) or res.get('aqi_pid') != patient.pk:
            continue
        try:
            at = datetime.fromisoformat(str(res.get('saved_at')))
        except ValueError:
            continue
        if at.tzinfo is None or timezone.localdate(at) != today or at > row.entered_at:
            continue
        kept.append(res)
    return kept


def stopped_session(patient, stop):
    """The v1 session dict for a red AQI day: no exercises, the rule's words.
    The lane label is 'air', never the arbiter's red."""
    return {
        'status': 'stopped', 'stop_reason': stop['text'], 'safety_lane': AIR_LANE,
        'air_rule': stop['rule_id'],
        'meta': {'patient_id': getattr(patient, 'patient_id', ''),
                 'patient_name': getattr(patient, 'name', '')},
        'modifiers_applied': {}, 'warmup': {}, 'working_sets': [],
        'cooldown': {}, 'session_summary': {},
    }


# Step 9 fix 1 (step9_review #2): views that guard red, hold or back
# (safety_arbiter.stops or back_lane.stop_response) but do not stop an
# outdoor athlete's whole page on a red AQI day, with the reason. Every other
# such view guards air too; a test derives the set from the source.
AIR_GUARD_EXCEPTIONS = {
    '_get_or_refresh_session_data': 'helper, not a view; it guards air for the session pages',
    'football_assessment': 'test list page; each pitch test is stopped on its own page',
    'football_assessment_execute': 'stops the pitch tests only (PITCH_TEST_IDS); other tests are assessment',
    'football_save_test_result': 'stops the pitch tests only (PITCH_TEST_IDS); other tests are assessment',
    'football_assessment_results': 'results page; no training',
    'football_nordic_camera_test': 'not a pitch test; assessment, not a training session',
    'onboarding_strength_test': 'onboarding assessment, not a training session',
    'onboarding_strength_test_execute': 'onboarding assessment, not a training session',
    'onboarding_save_test_result': 'onboarding assessment, not a training session',
    'onboarding_asymmetry': 'onboarding assessment, not a training session',
    'onboarding_complete': 'onboarding end page; no training',
    'gate_testing': 'gate test (assessment), not a training session',
    'execute_gate_test': 'gate test (assessment), not a training session',
    'save_gate_test_result': 'gate test (assessment), not a training session',
    'gate_test_results': 'gate test results; no training',
    'generate_report': 'progress report; no training',
}


def stop_response(request, patient, pitch=False, as_json=False):
    """None, or the page (or JSON refusal) for a red AQI day. Callers run
    back_lane.stop_response first, so red, hold and back win."""
    stop = air_stop(patient, pitch=pitch)
    if stop is None:
        return None
    if as_json:
        from django.http import JsonResponse
        return JsonResponse({'success': False, 'error': stop['text'],
                             'safety_lane': AIR_LANE, 'rule_id': stop['rule_id']}, status=403)
    from django.shortcuts import render
    return render(request, 'strength_app/v1_stopped.html', {
        'patient': patient, 'stop_reason': stop['text'], 'safety_lane': AIR_LANE,
    })


# ============================================================================
# Build step 11: heat (rules_E E-E1 to E-E8; rules_A s4_07).
# ============================================================================
# Derived by script (scratch_e\derive11.py) from rules_E.yaml and rules_A.yaml.
HEAT_ENABLED_RULES = ('E-E1', 'E-E4', 'E-E5')
HEAT_GATE_RULE = 's4_07'  # rules_A, tier 0 safety_data_gate, enabled, frozen
HEAT_OFF_RULES = ('E-E3',)
# Enabled in rules_E.yaml but never shown here, with the reason.
HEAT_UNREACHABLE = {
    'E-E2': 'acts only behind an approved A s4_07 club heat policy (E-C17); the policy is empty',
    'E-E6': 'acts only behind an approved A s4_07 club heat policy (E-C17); the policy is empty',
    'E-E7': 'under-18 only; under-18s cannot sign up (youth wall)',
    'E-E8': 'no input; covered by A s4_05 / E14 when built',
}

# Clinician-approved club heat policy steps. None is approved, so it ships
# empty: no level the athlete enters can match a step (A s4_07).
CLUB_HEAT_POLICY = ()

IMD_NONE, IMD_HEAT_WAVE, IMD_SEVERE = 'none', 'heat_wave', 'severe_heat_wave'
IMD_ALERT_CHOICES = [
    (IMD_NONE, 'No IMD heat alert'),
    (IMD_HEAT_WAVE, 'Heat wave'),
    (IMD_SEVERE, 'Severe heat wave'),
]
WBGT_MEASURED, WBGT_ESTIMATED = 'measured', 'estimated'
WBGT_SOURCE_CHOICES = [
    (WBGT_MEASURED, 'Measured with a WBGT device'),
    (WBGT_ESTIMATED, 'Phone or app estimate'),
]

HEAT_TEXT = {
    'legend': 'Heat today (optional)',
    'imd_label': 'IMD heat alert for your district today',
    'new_label': 'Are you new to training in hot weather?',
    'yes': 'Yes',
    'no': 'No',
    'wbgt_label': 'Heat-stress level (WBGT), if you have one',
    'wbgt_source_label': 'How was it found?',
    'error': ('Heat: choose an IMD alert, and give the WBGT with how it was found, '
              'or leave the WBGT empty.'),
    # E-E1: the official alert only.
    'E-E1': 'IMD heat alert you entered for today: {alert}.',
    # E-E4: the athlete's own value, labelled.
    'E-E4': 'Heat-stress level (WBGT) you entered: {value} ({label}).',
    # E-E5: a notice; no load cut.
    'E-E5': ('Heat adaptation: your body takes time to adapt to training in heat. '
             'The app does not change your plan for this.'),
}


def _wbgt_value(text):
    """The athlete's WBGT as entered: digits with at most one decimal place.
    A format check only; the app sets no heat band or limit (E-E3 off)."""
    import re
    from decimal import Decimal
    text = str(text or '').strip()
    if not re.fullmatch(r'\d{1,3}(\.\d)?', text):
        return None
    return Decimal(text)


def parse_heat_input(imd, new_to_heat, wbgt, wbgt_source):
    """Pre-session heat input -> (entry dict or None, error text or '').
    All empty (or 'no alert' and nothing else): no entry."""
    imd = str(imd or '').strip()
    new_to_heat = str(new_to_heat or '').strip()
    wbgt = str(wbgt or '').strip()
    wbgt_source = str(wbgt_source or '').strip()
    if not any((imd, new_to_heat, wbgt, wbgt_source)):
        return None, ''
    if imd and imd not in dict(IMD_ALERT_CHOICES):
        return None, HEAT_TEXT['error']
    if new_to_heat not in ('', 'yes', 'no'):
        return None, HEAT_TEXT['error']
    value = None
    if wbgt or wbgt_source:
        value = _wbgt_value(wbgt)
        if value is None or wbgt_source not in dict(WBGT_SOURCE_CHOICES):
            return None, HEAT_TEXT['error']
    return {'imd_alert': imd or IMD_NONE,
            'new_to_heat': {'yes': True, 'no': False}.get(new_to_heat),
            'wbgt': value,
            'wbgt_measured': (wbgt_source == WBGT_MEASURED) if value is not None else None}, ''


def save_heat_entry(patient, entry):
    from .models import HeatEntry
    return HeatEntry.objects.create(patient=patient, entry_date=timezone.localdate(), **entry)


def current_heat_entry(patient):
    """Today's heat entry, or None. The newest entry counts only when it was
    entered today (timezone.localdate(), the date the AQI check uses)."""
    from .models import HeatEntry
    row = HeatEntry.objects.filter(patient=patient).order_by('-entered_at', '-pk').first()
    today = timezone.localdate()
    if row is None or row.entry_date != today or timezone.localdate(row.entered_at) != today:
        return None
    return row


def wbgt_label(row):
    """E-E4: 'measured' only for a value the athlete said was measured.
    Anything else, a phone estimate or an unknown source, is 'estimated'."""
    return 'measured' if row.wbgt_measured is True else 'estimated'


def is_hot_day(row):
    """E-E5 'hot day' (round6_review #9): an IMD alert the athlete entered, or
    the athlete's own 'new to heat' answer. No temperature."""
    return row is not None and (row.imd_alert != IMD_NONE or row.new_to_heat is True)


GATE_TEXT = {
    'missing': ('Heat check: no heat-stress level is entered for today. The app will not '
                'make your training harder today. You can add it on the safety check.'),
    'no_step': ('Heat check: there is no approved club heat policy step for the level you '
                'entered. The app will not make your training harder today.'),
}


def heat_gate(patient):
    """A s4_07 (tier 0 safety-data gate): None when it does not hold, else
    'missing' (no heat-stress level entered today) or 'no_step' (the level
    has no matching step in the clinician-approved club heat policy, which
    ships empty). Scope: step 9 outdoor athletes. A red AQI day is the AQI
    stop instead. While it holds, the plan engine makes no increase
    (no load, volume or stage increase) and keeps every ease. It never
    stops the session. A read error fails closed (the gate holds)."""
    if not is_outdoor(patient):
        return None
    try:
        if air_stop(patient):
            return None
        row = current_heat_entry(patient)
    except Exception:
        return 'missing'
    if row is None or row.wbgt is None:
        return 'missing'
    if not any(step_matches(step, row) for step in CLUB_HEAT_POLICY):
        return 'no_step'
    return None


def step_matches(step, row):
    """A club heat policy step matches the entered level. No step exists, so
    nothing can match; a signed policy defines this test."""
    return False


def gate_holds(patient):
    """Step 11 fix 1: True while A s4_07 holds for this athlete (outdoor
    scope). Every stored level, tier, phase or score the plan engine reads
    may then not rise above its value from before the request; a lower
    value still applies. A first placement (no value stored before) is
    placement, not a rise (conductor ruling)."""
    return bool(heat_gate(patient))


PLYO_ORDER = ('none', 'low_load', 'moderate_load', 'high_load')


def lower_tier(old, new):
    """The lower of two plyometric tiers (unknown counts as none)."""
    rank = {t: i for i, t in enumerate(PLYO_ORDER)}
    low = rank['none']
    return old if rank.get(new, low) > rank.get(old, low) else new


def prior_capability(patient, family_id, before_pk=None):
    """The stored placement for one family before this request: the live
    PatientFamilyCapability, else (a row deleted and re-created) the newest
    earlier gate test result for that family. None = first placement."""
    from .models import GateTestResult, PatientFamilyCapability
    pfc = PatientFamilyCapability.objects.filter(patient=patient, family_id=family_id).first()
    if pfc is not None:
        return {'level_index': pfc.current_level_index, 'exercise_id': pfc.current_exercise_id,
                'exercise_name': pfc.current_exercise_name,
                'capability_numeric': pfc.capability_numeric, 'capability_string': pfc.capability_string,
                'sets': pfc.prescribed_sets, 'reps': pfc.prescribed_reps,
                'hold': pfc.prescribed_hold_duration, 'ready': bool(pfc.ready_to_advance)}
    rows = GateTestResult.objects.filter(patient=patient, exercise_family=family_id)
    if before_pk is not None:
        rows = rows.filter(pk__lt=before_pk)
    row = rows.order_by('-pk').first()
    if row is None:
        return None
    return {'level_index': row.level_index, 'exercise_id': row.prescribed_exercise_id,
            'exercise_name': row.prescribed_exercise_name,
            'capability_numeric': row.capability_numeric, 'capability_string': row.capability_level,
            'sets': row.starting_sets, 'reps': row.starting_reps, 'hold': None, 'ready': False}


def gate_note(patient):
    reason = heat_gate(patient)
    return GATE_TEXT[reason] if reason else ''


def heat_notes(patient):
    """Heat notices for an outdoor athlete (step 9 scope), else []. A red AQI
    day shows the AQI stop instead (callers check air_stop first)."""
    if not is_outdoor(patient) or air_stop(patient):
        return []
    row = current_heat_entry(patient)
    if row is None:
        return []
    notes = []
    if row.imd_alert != IMD_NONE:
        notes.append(('E-E1', HEAT_TEXT['E-E1'].format(alert=dict(IMD_ALERT_CHOICES)[row.imd_alert])))
    if row.wbgt is not None:
        notes.append(('E-E4', HEAT_TEXT['E-E4'].format(value=row.wbgt, label=wbgt_label(row))))
    if is_hot_day(row):
        notes.append(('E-E5', HEAT_TEXT['E-E5']))
    return notes