"""Build step 6b: the pre-session check (round5_review #4).

Before every session start, an adult answers the red-trigger questions in
red_triggers.QUESTIONS. Each answer must be yes or no.

- Any "yes": a red hold through the 6a helper (rule id, source), then one
  E-O2 referral with the rule ids in source_note, or the audited
  no_linked_doctor denial. decide() is then red and the page shows the 6a
  doctor-only text. RTP_ENABLED is not read. No role can lift the hold.
- All "no": a pass for this browser session and this local day. The next
  session row written uses it up (PreSessionGateMiddleware).

Gated routes: START_ROUTES (pages that begin or run a session) and
WRITE_ROUTES (routes that write a session row). Taken from the step 6a route
inventory and a grep for WorkoutSession, ExerciseExecution, StretchSession,
SessionFeedback and SessionLog writes; a test checks every resolver view that
writes one of these is listed. A red or held athlete is not asked: every
gated view already stops them. A back-lane athlete is asked only before a
published therapist plan (THERAPIST_ROUTES); every other gated view stops them.
"""
import logging

from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import Resolver404, resolve, reverse
from django.utils import timezone
from django.utils.http import urlencode
from django.utils.http import url_has_allowed_host_and_scheme

from . import red_triggers as rt

logger = logging.getLogger(__name__)

SESSION_KEY = 'presession_pass'
SOURCE_PREFIX = 'pre:'

# Entry pages only: the session overview (v1 plan) and the therapist plan's
# today page. Pages inside a session (exercise, warm-up, cool-down, saves) are
# not asked again; a session that skipped the entry page still cannot write
# its session row, because every WRITE_ROUTE needs the pass.
START_ROUTES = frozenset({'v1_session_overview', 'therapist_session_today'})
# therapist_session_complete is not gated (6b fix 1): it writes no new row,
# only completes the log that the gated therapist_session_start wrote under a
# pass (it redirects when there is no started log in this browser session).
WRITE_ROUTES = frozenset({
    'v1_post_session_feedback', 'workout_complete', 'save_exercise_results',
    'stretch_complete', 'therapist_session_start',
})
GATED = START_ROUTES | WRITE_ROUTES
# A successful POST to an end route uses the pass up (6b). Fix 1: so does any
# request, on any method, that writes a session row (SESSION_ROW_MODELS).
END_ROUTES = WRITE_ROUTES - {'therapist_session_start'}
# The models whose new row is a session. One pass allows one of these rows.
SESSION_ROW_MODELS = ('strength_app.WorkoutSession', 'strength_app.StretchSession',
                      'therapist_app.SessionLog')
THERAPIST_ROUTES = frozenset({
    'therapist_session_today', 'therapist_session_exercise', 'therapist_session_start',
    'therapist_session_complete',
})
# Step 9: app session writes refused for an outdoor athlete on a red AQI day.
# Post-session feedback is not listed: the view itself writes only results saved
# before the red reading (with their pain) and otherwise writes nothing (fix 1).
AIR_WRITE_ROUTES = WRITE_ROUTES - THERAPIST_ROUTES - {'v1_post_session_feedback'}


def _newest_session_rows():
    """The newest pk of each session-row model. No signal receivers: other
    code (the exhibition demo) relies on these models having none."""
    from django.apps import apps
    return tuple(apps.get_model(label).objects.order_by('-pk').values_list('pk', flat=True).first()
                 for label in SESSION_ROW_MODELS)

def _today():
    return timezone.localdate().isoformat()


def has_pass(request, patient):
    data = request.session.get(SESSION_KEY) or {}
    return data.get('pid') == patient.pk and data.get('day') == _today()


def grant(request, patient):
    request.session[SESSION_KEY] = {'pid': patient.pk, 'day': _today()}


def use_up(request):
    request.session.pop(SESSION_KEY, None)


def _patient(request):
    from .models import PatientProfile
    pid = request.session.get('patient_id')
    if not pid:
        return None
    return PatientProfile.objects.filter(patient_id=pid).first()


def _stopped(request, patient, emergency=''):
    """The 6a stop page, from the safety arbiter (one source). `emergency` is
    shown first only on the page right after an emergency-route "yes"."""
    from .safety_arbiter import decide
    d = decide(patient)
    return render(request, 'strength_app/v1_stopped.html', {
        'patient': patient, 'stop_reason': d['text'], 'back_lane': d['back_lane'],
        'safety_lane': d['lane'], 'emergency_text': emergency,
    })


def _safe_next(request, value):
    if value and value.startswith('/') and url_has_allowed_host_and_scheme(
            value, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return value
    return reverse('v1_session_overview')


def record_yes(patient, yes_keys):
    """Open one hold per "yes" (rule id, source 'pre:<key>'): kind red for a
    6b question, kind heart for a step 7 heart question. Then one referral per
    router for the new ones (6b: E-O2; heart: the rule's own router). Returns
    the rule ids that opened a new hold. The holds never wait on the referral."""
    from .rtp import availability as av
    from .rtp import referral
    from .rtp.models import HoldRecord
    meta = {k: (r, kind) for k, r, _, kind in rt.all_questions()}
    by_router = {}
    for key in yes_keys:
        rule, kind = meta[key]
        hold_kind = HoldRecord.HEART if kind == 'heart' else HoldRecord.RED
        if av.place_red_hold(patient, SOURCE_PREFIX + key, rule_id=rule, kind=hold_kind):
            route = rt.heart_router(rule) if kind == 'heart' else 'E-O2'
            by_router.setdefault(route, []).append(rule)
    for route, rules in by_router.items():
        urgency = 'urgent' if any(rt.rule_urgency(r) == 'urgent' for r in rules) else 'routine'
        referral.refer_red(patient, urgency, rule_ids=rules, router=route)
    return [r for rules in by_router.values() for r in rules]

def _refuse_return(patient):
    """s4_23: a held athlete asking to resume after a head knock is refused."""
    from .rtp import audit
    from .rtp import availability as av
    head = rt.HELD_BY_RED_HOLD['s4_23']
    if av.open_red_holds(patient).filter(rule_id__in=head).exists():
        audit.log('presession_resume', 'denied', role=av.SYSTEM, patient=patient,
                  reason='red_hold', rule_id='s4_23')


def presession_check(request):
    patient = _patient(request)
    if patient is None:
        return redirect('patient_login')
    from .safety_arbiter import HOLD, RED, decide
    from .youth import youth_block
    nxt = _safe_next(request, request.GET.get('next') or request.POST.get('next'))
    lane = decide(patient)['lane']
    if lane in (RED, HOLD) or youth_block(patient):
        if request.method == 'POST' and not youth_block(patient):
            _refuse_return(patient)
        return _stopped(request, patient)

    from . import environment_safety as env
    errors = False
    air_error = ''
    answers = {}
    air = {'aqi': '', 'aqi_date': _today(), 'aqi_source': ''}
    heat = {'heat_imd': '', 'heat_new': '', 'heat_wbgt': '', 'heat_wbgt_source': ''}  # step 11
    heat_entry, heat_error = None, ''
    if request.method == 'POST':
        answers = {k: request.POST.get(k) for k in rt.question_keys()}
        air = {k: str(request.POST.get(k) or '')[:80] for k in air}
        reading, air_error = env.parse_input(air['aqi'], air['aqi_date'], air['aqi_source'])
        if not air['aqi'] and not air['aqi_source']:
            reading, air_error = None, ''  # step 9: the AQI is optional
        heat = {k: str(request.POST.get(k) or '')[:20] for k in heat}
        heat_entry, heat_error = env.parse_heat_input(
            heat['heat_imd'], heat['heat_new'], heat['heat_wbgt'], heat['heat_wbgt_source'])
        if any(v not in ('yes', 'no') for v in answers.values()):
            errors = True
        elif air_error or heat_error:
            pass  # steps 9, 11: a bad entry is shown again; no pass yet
        else:
            yes = [k for k, v in answers.items() if v == 'yes']
            if yes:
                use_up(request)
                record_yes(patient, yes)
                rules = {k: r for k, r, _, _ in rt.all_questions()}
                return _stopped(request, patient,
                                rt.emergency_text([rules[k] for k in yes]))
            from .rtp import audit
            from .rtp import availability as av
            audit.log('presession_check', 'allowed', role=av.SYSTEM, patient=patient)
            if reading:
                env.save_reading(patient, reading)
            if heat_entry:
                env.save_heat_entry(patient, heat_entry)
            grant(request, patient)
            return redirect(nxt)
    return render(request, 'strength_app/presession_check.html', {
        'patient': patient, 'questions': [(k, q) for k, _, q, _ in rt.all_questions()],
        'answers': answers, 'errors': errors, 'next': nxt,
        'air': air, 'air_error': air_error,
        'heat': heat, 'heat_error': heat_error, 'heat_text': env.HEAT_TEXT,
        'imd_choices': env.IMD_ALERT_CHOICES, 'wbgt_choices': env.WBGT_SOURCE_CHOICES,
    })


class PreSessionGateMiddleware:
    """No gated route runs without a pass for this session start. A write
    route that succeeds uses the pass up."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        name = self._name(request)
        if name in GATED:
            blocked = self._block(request, name)
            if blocked is not None:
                return blocked
        before = _newest_session_rows() if name in GATED else None
        response = self.get_response(request)
        wrote = before is not None and _newest_session_rows() != before
        if wrote or (name in END_ROUTES and request.method == 'POST'
                     and response.status_code < 400):
            use_up(request)
        return response

    @staticmethod
    def _wants_json(request):
        return (request.content_type == 'application/json'
                or 'application/json' in request.headers.get('Accept', '')
                or request.headers.get('x-requested-with') == 'XMLHttpRequest')

    @staticmethod
    def _name(request):
        try:
            return resolve(request.path_info).url_name
        except Resolver404:
            return None

    def _block(self, request, name):
        patient = _patient(request)
        if patient is None:
            return None  # the view sends the user to log in
        from .safety_arbiter import BACK, HOLD, RED, decide
        d = decide(patient)
        if d['lane'] in (RED, HOLD):
            return None  # the view stops them; nothing can start
        if d['lane'] == BACK and not (name in THERAPIST_ROUTES and d['back_lane']
                                      and d['back_lane'].get('therapist_plan')):
            return None  # back lane: only a published therapist plan can start
        if name in AIR_WRITE_ROUTES:  # step 9: no session row on a red AQI day (outdoor)
            from .environment_safety import stop_response as air_stop_response
            air = air_stop_response(request, patient, as_json=request.method != 'GET'
                                    and self._wants_json(request))
            if air is not None:
                return air
        if has_pass(request, patient):
            return None
        url = reverse('presession_check')
        if request.method == 'GET':
            return redirect(url + '?' + urlencode({'next': request.get_full_path()}))
        if self._wants_json(request):
            return JsonResponse({'success': False, 'presession_required': True,
                                 'error': 'Please answer the safety questions first.',
                                 'check_url': url}, status=403)
        return redirect(url)
