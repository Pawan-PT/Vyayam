"""Build step 6b fix 1 (research/E/step6b_review.md findings 1-4). The F1-F3
tests fail on dfce9bb and pass after the fix. Every class runs with
RTP_ENABLED off and on.

F1: after one pass, a second session-row write is refused, whatever the
    method. The route set is derived from the code (session_write_routes).
F2: the emergency line uses only the rules' routing words.
F3: the s4_02 question asks about blacking out and a fit.
F4: guards on the pass day, the pass patient, later stop pages, and the
    denial audit note.
"""
import inspect
import json
import re
from datetime import date, timedelta

from django.test import TestCase, override_settings
from django.urls import get_resolver, reverse, URLPattern, URLResolver

from strength_app import presession as ps
from strength_app import red_triggers as rt
from strength_app.models import PatientProfile, StretchSession, WorkoutSession
from strength_app.rtp.models import AuditLog, ReferralRecord
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient
from strength_app.tests.test_step6a_red_holds import _pid
from strength_app.v1_prescription_engine import generate_v1_session
from therapist_app.models import SessionLog

ROW_MODELS = (WorkoutSession, StretchSession, SessionLog)
WRITE_PAT = re.compile(r'(WorkoutSession|StretchSession|SessionLog)\.objects\.'
                       r'(create|get_or_create|update_or_create)|execute_workout_session\(')


def session_write_routes():
    """Every resolver route whose view code writes a session row, any method."""
    def walk(patterns):
        for p in patterns:
            if isinstance(p, URLResolver):
                yield from walk(p.url_patterns)
            elif isinstance(p, URLPattern):
                yield p
    names = set()
    for p in walk(get_resolver().url_patterns):
        try:
            src = inspect.getsource(p.callback)
        except (TypeError, OSError):
            continue
        if p.name and WRITE_PAT.search(src):
            names.add(p.name)
    return names


def rows():
    return sum(m.objects.count() for m in ROW_MODELS)


def answers(yes=()):
    return {k: ('yes' if k in yes else 'no') for k in rt.question_keys()}


class _OnePass:
    """Recipes: a request that writes one session row for a passed user."""

    def green(self):
        p = make_patient(_pid('W'))
        login(self.client, p)
        s = self.client.session
        s['v1_session'] = generate_v1_session(p)
        s['v1_session_date'] = str(date.today())
        s['v1_exercise_results'] = []
        s.save()
        return p

    def therapist_plan_user(self):
        p = make_patient(_pid('B'), red_flags_json=['knee_pain_patellofemoral'],
                         therapist_managed=True)
        make_link(p, _pid('b'))
        login(self.client, p)
        return p

    RECIPES = {
        'stretch_complete': ('green', 'get', {}),
        'workout_complete': ('green', 'post_json', {'test_index': 0, 'raw_value': 1}),
        'v1_post_session_feedback': ('green', 'post', {'perceived_difficulty': 'just_right',
                                                       'pain_reported': 'none'}),
        'therapist_session_start': ('therapist_plan_user', 'post', {}),
    }

    def call(self, name, how, data):
        url = reverse(name)
        if how == 'get':
            return self.client.get(url)
        if how == 'post_json':
            return self.client.post(url, data=json.dumps(data), content_type='application/json')
        return self.client.post(url, data=data)

    def test_recipes_cover_the_derived_route_set(self):
        derived = session_write_routes()
        self.assertEqual(set(self.RECIPES), derived)
        self.assertEqual(derived - ps.GATED, set())

    def test_second_session_row_write_after_one_pass_is_refused_any_method(self):
        for name in sorted(session_write_routes()):
            who, how, data = self.RECIPES[name]
            for second in ('get', 'post', 'post_json'):
                with self.subTest(route=name, second=second):
                    getattr(self, who)()
                    r = self.client.post(reverse('presession_check'), data=answers())
                    self.assertEqual(r.status_code, 302)
                    before = rows()
                    self.call(name, how, data)
                    self.assertEqual(rows(), before + 1)  # one pass, one row
                    self.call(name, second, data)
                    self.assertEqual(rows(), before + 1)  # the second is refused
                    self.assertNotIn(ps.SESSION_KEY, self.client.session)

    def test_repro_stretch_complete_get_twice_is_one_row(self):
        self.green()
        self.client.post(reverse('presession_check'), data=answers())
        self.client.get(reverse('stretch_complete'))
        self.client.get(reverse('stretch_complete'))
        self.assertEqual(StretchSession.objects.count(), 1)

    def test_therapist_session_still_completes_on_one_pass(self):
        self.therapist_plan_user()
        self.client.post(reverse('presession_check'), data=answers())
        self.client.post(reverse('therapist_session_start'))
        r = self.client.post(reverse('therapist_session_complete'), {'overall_pain': 1})
        self.assertEqual(r.status_code, 302)
        self.assertIsNotNone(SessionLog.objects.get().completed_at)


@override_settings(RTP_ENABLED=False)
class TestOnePassRtpOff(_OnePass, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestOnePassRtpOn(_OnePass, TestCase):
    pass


class _Words:
    def test_emergency_words_are_the_rules_routing_words(self):
        self.assertEqual(rt.EMERGENCY_TEXT, 'Get emergency help now. Call 112 for an ambulance.')
        self.assertEqual(rt.EMERGENCY_EXTRA, {'s4_02': 'Stay still. Do not move.'})
        self.assertNotIn('hospital', rt.EMERGENCY_TEXT.lower())
        p = make_patient(_pid('E'))
        login(self.client, p)
        body = self.client.post(reverse('presession_check'),
                                data=answers(yes=['knock_neck_limbs'])).content.decode()
        self.assertIn('Get emergency help now. Call 112 for an ambulance. Stay still. Do not move.',
                      body)
        self.assertNotIn('emergency department', body)

    def test_s4_02_question_asks_blackout_and_fit(self):
        q = dict((k, text) for k, _, text in rt.QUESTIONS)['knock_neck_limbs']
        self.assertIn('black out', q)
        self.assertIn('have a fit', q)
        p = make_patient(_pid('Q'))
        login(self.client, p)
        self.assertContains(self.client.get(reverse('presession_check')), 'did you black out')


@override_settings(RTP_ENABLED=False)
class TestWordsRtpOff(_Words, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestWordsRtpOn(_Words, TestCase):
    pass


class _Guards:
    def test_pass_from_an_earlier_day_is_refused(self):
        p = make_patient(_pid('D'))
        login(self.client, p)
        self.client.post(reverse('presession_check'), data=answers())
        s = self.client.session
        s[ps.SESSION_KEY] = dict(s[ps.SESSION_KEY],
                                 day=(date.fromisoformat(s[ps.SESSION_KEY]['day'])
                                      - timedelta(days=1)).isoformat())
        s.save()
        r = self.client.get(reverse('v1_session_overview'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse('presession_check')))

    def test_pass_from_another_patient_is_refused(self):
        a = make_patient(_pid('A'))
        b = make_patient(_pid('C'))
        login(self.client, a)
        self.client.post(reverse('presession_check'), data=answers())
        login(self.client, b)  # same browser session, another athlete
        r = self.client.get(reverse('v1_session_overview'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse('presession_check')))

    def test_later_stop_pages_show_no_emergency_line(self):
        p = make_patient(_pid('L'))
        login(self.client, p)
        first = self.client.post(reverse('presession_check'), data=answers(yes=['knock_worse']))
        self.assertContains(first, 'data-emergency-line')
        for later in (self.client.get(reverse('presession_check')),
                      self.client.post(reverse('presession_check'), data=answers(yes=['knock_worse'])),
                      self.client.get(reverse('v1_session_overview'))):
            self.assertNotContains(later, 'data-emergency-line')
            self.assertNotContains(later, '112')
            self.assertContains(later, 'Please speak with your doctor.')

    def test_no_linked_doctor_denial_audit_carries_rule_note(self):
        p = make_patient(_pid('N'))
        login(self.client, p)
        self.client.post(reverse('presession_check'), data=answers(yes=['knock_head_feel']))
        self.assertFalse(ReferralRecord.objects.filter(patient=p).exists())
        notes = [a.detail.get('source_note') for a in AuditLog.objects.filter(
            patient=p, action='referral_create', outcome='denied')
            if a.detail.get('reason') == 'no_linked_doctor']
        self.assertEqual(notes, ['E-O2 s4_03'])


@override_settings(RTP_ENABLED=False)
class TestGuardsRtpOff(_Guards, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestGuardsRtpOn(_Guards, TestCase):
    pass
