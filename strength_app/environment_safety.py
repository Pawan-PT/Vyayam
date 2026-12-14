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
