"""Build step 9 fix 1 (step9_review findings 1 and 2).

1: on a red-AQI day an outdoor or mixed athlete saves no exercise result
   (JSON 403). Feedback with no saved results writes nothing and serves the
   AQI stop. Results saved before the red reading are kept and written as
   usual, with their pain reports.
2: every view that guards red, hold or back (derived from the source by AST)
   also guards air, or is listed in AIR_GUARD_EXCEPTIONS with its reason.
Gym athletes are unchanged. Behaviour classes run with RTP_ENABLED off and on.
"""
import ast
import json
from pathlib import Path

from django.conf import settings
from django.forms.models import model_to_dict
from django.test import TestCase, override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from strength_app import environment_safety as env
from strength_app.models import (
    ExerciseExecution, PatientProfile, SessionFeedback, StretchSession, WorkoutSession,
)
from strength_app.rtp.models import AvailabilityStatus, HoldRecord, ReferralRecord
from strength_app import safety_arbiter as sa
from strength_app.tests.test_step3a_back_lane import login
from strength_app.tests.test_step9_air_quality import athlete, no_q, read

APP = Path(settings.BASE_DIR) / 'strength_app'


def derived_guarded_views():
    """Every function in strength_app/*.py that calls safety_arbiter.stops()
    or back_lane.stop_response(): the red/hold/back guards."""
    found = set()
    for f in sorted(APP.glob('*.py')):
        text = f.read_text(encoding='utf-8')
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.FunctionDef):
                continue
            src = ast.get_source_segment(text, node) or ''
            names = {getattr(n.func, 'attr', getattr(n.func, 'id', ''))
                     for n in ast.walk(node) if isinstance(n, ast.Call)}
            if 'stops' in names or ('stop_response' in names and 'back_lane' in src):
                found.add(node.name)
    return found


def urls_for(view_names):
    """{view name: url} from the resolver, args filled like the route walk."""
    import re
    out = {}

    def walk(patterns, prefix=''):
        for p in patterns:
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns, prefix + str(p.pattern))
            elif isinstance(p, URLPattern):
                yield prefix + str(p.pattern), p

    for route, pat in walk(get_resolver().url_patterns):
        cb = pat.callback
        name = getattr(cb, '__wrapped__', cb).__name__
        if name in view_names and name not in out:
            def rep(m):
                if m.group(2) == 'exercise_id':
                    return 'full_squats'
                return '0' if (m.group(1) or 'str') == 'int' else 'x'
            out[name] = '/' + re.sub(r'<(?:(\w+):)?(\w+)>', rep, route)
    return out


def training_rows():
    return (WorkoutSession.objects.count(), ExerciseExecution.objects.count(),
            SessionFeedback.objects.count(), StretchSession.objects.count())


def save_body(**extra):
    body = {'exercise_index': 0, 'exercise_id': 'full_squats', 'exercise_name': 'Squat',
            'movement_pattern': 'squat', 'completed_sets': 3, 'reps_per_set': [10, 10, 10]}
    body.update(extra)
    return json.dumps(body)


class TestDerivedSet(TestCase):
    def test_every_guard_is_air_guarded_or_an_exception(self):
        derived = derived_guarded_views()
        self.assertTrue(set(env.AIR_GUARD_EXCEPTIONS) <= derived,
                        set(env.AIR_GUARD_EXCEPTIONS) - derived)
        for name, reason in env.AIR_GUARD_EXCEPTIONS.items():
            self.assertTrue(reason.strip(), name)
        must = derived - set(env.AIR_GUARD_EXCEPTIONS)
        urls = urls_for(must)
        self.assertEqual(set(urls), must)  # every guarded view is a routed view
        self.assertGreaterEqual(len(must), 16)


class _Guards:
    def _refused(self, r):
        if r.status_code in (403, 405):
            return True
        if r.status_code in (301, 302):
            return r['Location'] in (reverse('v1_session_overview'), reverse('v1_dashboard'))
        return ('strength_app/v1_stopped.html' in [t.name for t in r.templates]
                and b'Air quality today: AQI' in r.content)

    def test_each_derived_page_refuses_outdoor_on_red_and_gym_is_unchanged(self):
        must = derived_guarded_views() - set(env.AIR_GUARD_EXCEPTIONS)
        urls = urls_for(must)
        for loc in ('outdoor', 'mixed', 'gym'):
            p = athlete('G' + loc[:2], loc)
            read(p, 350)
            login(self.client, p)
            self.client.get(reverse('v1_session_overview'))
            before = (training_rows(), HoldRecord.objects.count(), ReferralRecord.objects.count())
            for name, url in sorted(urls.items()):
                for method in ('GET', 'POST'):
                    with self.subTest(loc=loc, view=name, method=method):
                        self.client.post(reverse('presession_check'), data=no_q())
                        r = (self.client.get(url) if method == 'GET' else
                             self.client.post(url, data=save_body(), content_type='application/json'))
                        if loc in env.OUTDOOR_LOCATIONS:
                            self.assertTrue(self._refused(r), (r.status_code, r.get('Location')))
                        else:
                            self.assertNotIn(b'Air quality today: AQI', r.content)
                            if r.get('Content-Type', '').startswith('application/json'):
                                self.assertNotEqual(r.json().get('safety_lane'), env.AIR_LANE)
            if loc in env.OUTDOOR_LOCATIONS:
                self.assertEqual((training_rows(), HoldRecord.objects.count(),
                                  ReferralRecord.objects.count()), before)
                self.assertNotEqual(sa.decide(p)['lane'], sa.RED)
                self.assertFalse(AvailabilityStatus.objects.filter(patient=p, medical_hold=True).exists())

    def test_save_after_the_stop_is_403(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('V' + loc[:2], loc)
                read(p, 250)
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                self.client.get(reverse('v1_session_overview'))
                r = self.client.post(reverse('v1_save_exercise_result'), data=save_body(),
                                     content_type='application/json')
                self.assertEqual(r.status_code, 403)
                self.assertEqual(r.json()['safety_lane'], env.AIR_LANE)
                self.assertEqual(self.client.session.get('v1_exercise_results', []), [])

    def test_feedback_with_no_results_writes_nothing(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('N' + loc[:2], loc)
                read(p, 250)
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                self.client.get(reverse('v1_session_overview'))
                self.client.post(reverse('v1_save_exercise_result'), data=save_body(),
                                 content_type='application/json')
                snap = model_to_dict(PatientProfile.objects.get(pk=p.pk))
                before = training_rows()
                for method in ('GET', 'POST'):
                    self.client.post(reverse('presession_check'), data=no_q())
                    r = (self.client.get(reverse('v1_post_session_feedback')) if method == 'GET' else
                         self.client.post(reverse('v1_post_session_feedback'),
                                          data={'pain_reported': 'mild', 'pain_severity': '3'}))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    self.assertContains(r, 'Air quality today: AQI 250')
                    self.assertNotContains(r, 'doctor')
                self.assertEqual(training_rows(), before)
                self.assertEqual(model_to_dict(PatientProfile.objects.get(pk=p.pk)), snap)
                r = self.client.get(reverse('v1_session_complete'))
                self.assertRedirects(r, reverse('v1_session_overview'), fetch_redirect_response=False)

    def test_results_saved_before_the_red_reading_are_written_with_pain(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('B' + loc[:2], loc)
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                self.client.get(reverse('v1_session_overview'))  # green plan
                r = self.client.post(reverse('v1_save_exercise_result'),
                                     data=save_body(pain_reported=True, pain_type='aching',
                                                    pain_location='knee', pain_severity=3),
                                     content_type='application/json')
                self.assertEqual(r.status_code, 200)
                read(p, 300)  # the red reading comes after the save
                r = self.client.get(reverse('v1_session_overview'))
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                self.assertEqual(len(self.client.session.get('v1_exercise_results', [])), 1)
                # Undo is refused after the stop: the kept result stays.
                r = self.client.post(reverse('v1_undo_last_result'))
                self.assertRedirects(r, reverse('v1_session_overview'), fetch_redirect_response=False)
                self.assertEqual(len(self.client.session.get('v1_exercise_results', [])), 1)
                w0, e0, f0, _s = training_rows()
                self.client.post(reverse('presession_check'), data=no_q())
                r = self.client.post(reverse('v1_post_session_feedback'),
                                     data={'pain_reported': 'mild', 'pain_severity': '3',
                                           'pain_location': 'knee'})
                self.assertEqual(r.status_code, 302)
                self.assertEqual(training_rows()[:3], (w0 + 1, e0 + 1, f0 + 1))
                ex = ExerciseExecution.objects.order_by('-pk').first()
                self.assertEqual((ex.pain_reported, ex.pain_severity, ex.pain_location),
                                 (True, 3, 'knee'))
                fb = SessionFeedback.objects.order_by('-pk').first()
                self.assertEqual(fb.pain_severity, 3)
                self.assertNotEqual(self.client.get(reverse('v1_session_complete')).get('Location'),
                                    reverse('v1_session_overview'))

    def test_gym_saves_and_feedback_unchanged_on_red(self):
        p = athlete('Gym', 'gym')
        read(p, 350)
        login(self.client, p)
        self.client.post(reverse('presession_check'), data=no_q())
        self.client.get(reverse('v1_session_overview'))
        r = self.client.post(reverse('v1_save_exercise_result'), data=save_body(),
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        w0 = WorkoutSession.objects.count()
        self.client.post(reverse('presession_check'), data=no_q())
        r = self.client.post(reverse('v1_post_session_feedback'), data={'pain_reported': 'none'})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(WorkoutSession.objects.count(), w0 + 1)


@override_settings(RTP_ENABLED=False)
class TestGuardsRtpOff(_Guards, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestGuardsRtpOn(_Guards, TestCase):
    pass
