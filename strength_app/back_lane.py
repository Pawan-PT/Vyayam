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

back_lane(patient) is the ONE public check. Every plan path calls it
(generate_v1_session, legacy generate_prescription, session views).
Steps 5 (safety arbiter) and 8 (holds) call it unchanged.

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
    if THERAPIST in lanes or patient.therapist_managed:
        has_plan = published_therapist_plan(patient) is not None
        return {
            'lane': THERAPIST,
            'text': THERAPIST_PLAN_TEXT if has_plan else THERAPIST_REFERRAL_TEXT,
            'therapist_plan': has_plan,
        }
    return None


def stop_response(request, patient, as_json=False):
    """None for a healthy user. Otherwise the page (or JSON refusal) that
    replaces a single app exercise: library, stretch, test or save."""
    lane = back_lane(patient)
    if not lane:
        return None
    if as_json:
        from django.http import JsonResponse
        return JsonResponse({'success': False, 'error': lane['text'],
                             'back_lane': lane['lane']}, status=403)
    from django.shortcuts import render
    return render(request, 'strength_app/v1_stopped.html', {
        'patient': patient, 'stop_reason': lane['text'], 'back_lane': lane,
    })


def stopped_session(patient, lane):
    """The session dict every v1 caller gets for a back-lane user: no
    exercises, the lane text as stop_reason."""
    return {
        'status': 'stopped',
        'stop_reason': lane['text'],
        'back_lane': dict(lane),
        'meta': {'patient_id': patient.patient_id, 'patient_name': patient.name},
        'modifiers_applied': {}, 'warmup': {}, 'working_sets': [],
        'cooldown': {}, 'session_summary': {},
    }
