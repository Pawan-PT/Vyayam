"""
VYAYAM build step 3a: the back lane.

The app trains healthy athletes only.
  - An injury goes to a real therapist (therapist lane).
  - A medical condition goes to a doctor (doctor lane).
Neither lane gets app-built exercises or red-flag swaps.

E-O4 (research/E/rules_E.yaml): "The athlete is in the back lane" ->
run only work prescribed by the named treating therapist; the app never
writes or changes rehabilitation.
A s1_20 / s1_21 / s5_25 (research/A/rules_A.yaml): a symptomatic athlete
with no named clinician gets referral text and no progression.

back_lane(patient) is the ONE injury/condition check. Step 5's safety
arbiter (safety_arbiter.decide) calls it unchanged, and every plan path
calls the arbiter. Step 8 (holds) calls it unchanged.

Doctor-lane wiring (referral records, holds) is step 6, not here.
Patient-facing text below is listed in docs/MENTOR_REVIEW_QUEUE.md.
No diagnosis names in any text.
"""

THERAPIST = 'therapist'
DOCTOR = 'doctor'

# Every red_flag_map.RED_FLAG_EXERCISE_MAP key has a lane.
# A key not listed here goes to the doctor lane (fail closed).
FLAG_LANES = {
    'acl_grade_1_2': THERAPIST,
    'knee_pain_patellofemoral': THERAPIST,
    'lower_back_disc': THERAPIST,
    'shoulder_impingement': THERAPIST,
    'rotator_cuff_partial': THERAPIST,
    'ankle_sprain_acute': THERAPIST,
    'wrist_pain': THERAPIST,
    'elbow_tendinopathy': THERAPIST,
    'hernia': DOCTOR,
    'osteoporosis': DOCTOR,
    'hypertension': DOCTOR,
}

THERAPIST_PLAN_TEXT = (
    "Your therapist has set your plan. Please train only from your "
    "therapist's plan. The app will not add or change exercises."
)
THERAPIST_REFERRAL_TEXT = (
    "You told us about an injury or pain. Please see a physiotherapist "
    "before you train. The app will not make a plan for you. When your "
    "therapist sets your plan, it will show here."
)
DOCTOR_TEXT = (
    "You told us about a health condition. Please see a doctor before "
    "you train. The app will not make a plan for you."
)


def flag_lane(key):
    """Lane for one red-flag key. Unknown key = doctor lane."""
    return FLAG_LANES.get(key, DOCTOR)


def doctor_keys(keys):
    """Step 6a fix 1: the reported keys this module routes to the doctor
    lane (unknown keys included, fail closed). Each opens a red E-O2 hold."""
    return [str(k) for k in keys if flag_lane(str(k)) == DOCTOR]


def _flags(patient):
    raw = patient.red_flags_json
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(k) for k in raw]
    # A stray string or dict is still a reported problem: fail closed.
    return [str(raw)]


def published_therapist_plan(patient):
    """The only plan that may drive back-lane work: a therapist_app
    Prescription with published_at set, on the active TherapistPatientLink,
    latest week. strength_app.TherapistPrescription never counts."""
    from .v1_therapist_session_views import (
        _active_link, _latest_published_prescription)
    return _latest_published_prescription(_active_link(patient))


def back_lane(patient):
    """None for a healthy user. Otherwise a dict:
    {'lane': 'therapist'|'doctor', 'text': str, 'therapist_plan': bool}.

    Order: any doctor-lane key wins (no therapist handoff, no plan);
    then an injury key or therapist_managed -> therapist lane.
    """
    lanes = {flag_lane(k) for k in _flags(patient)}
    if DOCTOR in lanes:
        return {'lane': DOCTOR, 'text': DOCTOR_TEXT, 'therapist_plan': False}
    # Step 8: a published plan from the treating therapist keeps the athlete in
    # the therapist lane even if they remove the injury from their profile.
    plan = published_therapist_plan(patient)
    if THERAPIST in lanes or patient.therapist_managed or plan is not None:
        has_plan = plan is not None
        return {
            'lane': THERAPIST,
            'text': THERAPIST_PLAN_TEXT if has_plan else THERAPIST_REFERRAL_TEXT,
            'therapist_plan': has_plan,
        }
    return None


def stop_response(request, patient, as_json=False):
    """None for a green or amber user. Otherwise the page (or JSON refusal)
    that replaces a single app exercise: library, stretch, test or save.
    Step 5: decided by the safety arbiter, so every route guarded here also
    stops on red (absolute stop, doctor lane, youth block) and on hold."""
    from .safety_arbiter import decide, STOP_LANES
    decision = decide(patient)
    if decision['lane'] not in STOP_LANES:
        return None
    lane = decision['back_lane']
    if as_json:
        from django.http import JsonResponse
        return JsonResponse({'success': False, 'error': decision['text'],
                             'back_lane': lane['lane'] if lane else decision['lane'],
                             'safety_lane': decision['lane']}, status=403)
    from django.shortcuts import render
    return render(request, 'strength_app/v1_stopped.html', {
        'patient': patient, 'stop_reason': decision['text'], 'back_lane': lane,
        'safety_lane': decision['lane'],
    })


# ---------------------------------------------------------------------------
# Step 3b: tell the treating therapist (E-O4 "run only work prescribed by the
# named treating therapist" needs that therapist to know).
# ---------------------------------------------------------------------------

HANDOFF_ALERT_TYPE = 'back_lane'

# Body area only, for every therapist-lane key (A s5_25: no diagnosis, no
# tissue). A test checks this covers every THERAPIST key in FLAG_LANES.
BODY_AREAS = {
    'acl_grade_1_2': 'knee',
    'knee_pain_patellofemoral': 'knee',
    'lower_back_disc': 'lower back',
    'shoulder_impingement': 'shoulder',
    'rotator_cuff_partial': 'shoulder',
    'ankle_sprain_acute': 'ankle',
    'wrist_pain': 'wrist',
    'elbow_tendinopathy': 'elbow',
}


def handoff_message(keys, held=False):
    """Therapist-facing text. A s5_25: the app names no diagnosis and no
    tissue when it sends a user to a clinician, so the text gives only a
    body area (BODY_AREAS), never an onboarding label, key or grade.
    held=True (step 5 fix 1, arbiter lane hold): the published plan will not
    run yet; the hold reason is not named."""
    areas = []
    for k in keys:
        area = BODY_AREAS.get(k, 'a body area')
        if area not in areas:
            areas.append(area)
    if held:
        return (
            'Patient reported pain or an injury in the app: %s. Their training '
            'is paused by a hold. A plan you publish will not run until the '
            'hold is cleared.' % ', '.join(areas))
    return (
        'Patient reported pain or an injury in the app: %s. The app has '
        'stopped its own plan for them. Only a plan you publish will run.'
        % ', '.join(areas))


def notify_therapist(patient):
    """Create (or refresh) the one open back-lane handoff alert for the
    treating therapist. Returns the Alert or None.

    Fires only when the user is in the therapist lane because of a
    self-reported injury key AND has an active TherapistPatientLink (latest
    one, see _active_link). No alert for: healthy users, unlinked users
    (3a referral text), doctor-lane keys, absolute-stop red flags, or a
    therapist invite alone (therapist_managed with no injury key: the
    inviting therapist already knows).
    One open alert per link (DB constraint); a reviewed alert for the same
    report is not repeated.

    Step 5 fix 1: the alert must be true for the safety arbiter's lane.
    back -> the 3b text; hold (medical_hold or hold_read_error) -> the
    paused-by-hold text; every red lane (age stop, doctor lane, absolute
    stop, arbiter error, bad patient) -> no alert and no row of any kind
    (E-G1: no child data before verifiable consent).
    """
    from .safety_arbiter import decide, BACK, HOLD
    decision = decide(patient)
    if decision['lane'] not in (BACK, HOLD):
        return None
    lane = back_lane(patient)
    if not lane or lane['lane'] != THERAPIST or patient.absolute_stop:
        return None
    keys = sorted({k for k in _flags(patient) if FLAG_LANES.get(k) == THERAPIST})
    if not keys:
        return None
    from .v1_therapist_session_views import _active_link
    link = _active_link(patient)
    if link is None:
        return None
    from django.db import IntegrityError, transaction
    from therapist_app.models import Alert
    msg = handoff_message(keys, held=decision['lane'] == HOLD)
    mine = Alert.objects.filter(link=link, alert_type=HANDOFF_ALERT_TYPE)
    open_alert = mine.filter(is_reviewed=False).first()
    if open_alert:
        if open_alert.message != msg:
            open_alert.message = msg
            open_alert.save(update_fields=['message'])
        return open_alert
    seen = mine.filter(message=msg)
    last_change = (patient.red_flag_events.order_by('-changed_at')
                   .values_list('changed_at', flat=True).first())
    if last_change is not None:
        seen = seen.filter(created_at__gte=last_change)
    if seen.exists():
        return None          # same report already reviewed; no new change
    try:
        with transaction.atomic():
            return Alert.objects.create(
                link=link, alert_type=HANDOFF_ALERT_TYPE, message=msg)
    except IntegrityError:   # a parallel request made the open one
        return mine.filter(is_reviewed=False).first()