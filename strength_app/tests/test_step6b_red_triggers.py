"""Build step 6b: adult red triggers in a pre-session check (round5_review
#2, #4, #11, #12; build_order step 6). The trigger set is the one derived
from the rule files (red_triggers_data.TRIGGERS); every test iterates it.
Every behaviour class runs with RTP_ENABLED off and on.
"""
import inspect
import os
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import get_resolver, reverse, URLPattern, URLResolver

from strength_app import presession as ps
from strength_app import red_triggers as rt
from strength_app import safety_arbiter as sa
from strength_app.models import PatientProfile, StretchSession, WorkoutSession
from strength_app.red_triggers_data import TRIGGERS
from strength_app.rtp.models import AuditLog, GuardianConsent, HoldRecord, ReferralRecord
from strength_app.tests.test_rtp_doctor_referral import make_doctor
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import DIAGNOSIS_WORDS, _pid, denials
from strength_app.v1_prescription_engine import generate_v1_session
from therapist_app.models import SessionLog

TISSUE_WORDS = ('bone', 'fracture', 'stress', 'tendon', 'ligament', 'muscle', 'navicular',
                'metatarsal', 'tibia', 'spine', 'cervical', 'concussion', 'heat stroke',
                'exhaustion', 'brain', 'skull', 'nerve')
CHECK = 'presession_check'
SESSION_MODELS = (WorkoutSession, StretchSession, SessionLog)


def answers(yes=()):
    return {k: ('yes' if k in yes else 'no') for k in rt.question_keys()}


def rows():
    return tuple(m.objects.count() for m in SESSION_MODELS)


class TestDerivedSet(TestCase):
    def test_every_derived_rule_is_asked_held_or_listed_once(self):
        asked = {r for _, r, _ in rt.QUESTIONS}
        held = set(rt.HELD_BY_RED_HOLD)
        none = set(rt.NO_ENTRY_POINT)
        self.assertEqual(asked | held | none, set(rt.derived_ids()))
        self.assertEqual(len(asked) + len(held) + len(none), len(rt.derived_ids()))
        self.assertTrue(all(t['app_action_enabled'] if 'app_action_enabled' in t else True
                            for t in TRIGGERS))

    def test_repro_keys_match_questions(self):
        from strength_app.tests.test_step6b_repro import REPRO_KEYS
        self.assertEqual(REPRO_KEYS, [(k, r) for k, r, _ in rt.QUESTIONS])

    def test_data_file_matches_rule_files(self):
        research = Path(settings.BASE_DIR).parent.parent / 'research'
        if not (research / 'A' / 'rules_A.yaml').exists():
            self.skipTest('rule files are outside this repo checkout')
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'derive', Path(settings.BASE_DIR) / 'scripts' / 'derive_red_triggers.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        kept, _ = mod.derive(str(research))
        self.assertEqual(kept, TRIGGERS)

    def test_every_session_write_view_is_gated(self):
        """Every resolver view whose code writes a session row is a WRITE_ROUTE."""
        pat = re.compile(r'(WorkoutSession|StretchSession|SessionLog|SessionFeedback|'
                         r'ExerciseExecution)\.objects\.(create|get_or_create|update_or_create)'
                         r'|execute_workout_session\(')
        exempt = {'v1_exhibition_progression'}  # demo fixtures for visitor pages only

        def walk(patterns):
            for p in patterns:
                if isinstance(p, URLResolver):
                    yield from walk(p.url_patterns)
                elif isinstance(p, URLPattern):
                    yield p
        found = set()
        for p in walk(get_resolver().url_patterns):
            try:
                src = inspect.getsource(p.callback)
            except (TypeError, OSError):
                continue
            if pat.search(src) and p.name and p.name not in exempt:
                found.add(p.name)
        self.assertTrue(found)
        self.assertEqual(found - ps.WRITE_ROUTES, set())


class _Trigger:
    def setUp(self):
        self.p = make_patient(_pid('T'))
        login(self.client, self.p)

    def check(self, **data):
        return self.client.post(reverse(CHECK), data=data)

    def test_green_must_pass_check_before_any_start(self):
        r = self.client.get(reverse('v1_session_overview'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse(CHECK)))
        r = self.check(**answers())
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse('v1_session_overview')).status_code, 200)
        self.assertEqual(AuditLog.objects.filter(patient=self.p, action='presession_check').count(), 1)

    def test_each_trigger_yes_is_red_hold_referral_or_denial_and_stopped(self):
        for key, rule, _ in rt.QUESTIONS:
            for with_doctor in (False, True):
                with self.subTest(rule=rule, with_doctor=with_doctor):
                    p = make_patient(_pid('Y'))
                    login(self.client, p)
                    doc = None
                    if with_doctor:
                        doc = make_doctor(_pid('d'))
                        ReferralRecord.objects.create(patient=p, doctor=doc, rule_id='E-O1',
                                                      urgency='routine', created_by_role='system')
                    before = rows()
                    r = self.check(**answers(yes=[key]))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    self.assertEqual(r.context['safety_lane'], sa.RED)
                    self.assertContains(r, sa.ABSOLUTE_STOP_DEFAULT)
                    self.assertContains(r, 'Please speak with your doctor.')
                    rec = HoldRecord.objects.get(patient=p)
                    self.assertEqual((rec.kind, rec.rule_id, rec.source, rec.closed_at),
                                     (HoldRecord.RED, rule, 'pre:' + key, None))
                    p.refresh_from_db()
                    d = sa.decide(p)
                    self.assertEqual((d['lane'], d['reason']), (sa.RED, 'red_hold'))
                    e_o2 = ReferralRecord.objects.filter(patient=p, rule_id='E-O2')
                    if with_doctor:
                        ref = e_o2.get()
                        self.assertEqual((ref.doctor_id, ref.source_note, ref.urgency),
                                         (doc.pk, 'E-O2 ' + rule, rt.rule_urgency(rule)))
                    else:
                        self.assertFalse(e_o2.exists())
                        self.assertEqual(len(denials(p, 'referral_create', 'no_linked_doctor')), 1)
                    self.assertEqual(generate_v1_session(p)['status'], 'stopped')
                    self.assertTemplateUsed(self.client.get(reverse('v1_session_overview')),
                                            'strength_app/v1_stopped.html')
                    self.client.post(reverse('v1_post_session_feedback'), data={'rpe': 5})
                    self.client.post(reverse('workout_complete'), data='{}',
                                     content_type='application/json')
                    self.assertEqual(rows(), before)
                    # a later all-"no" check does not clear it
                    self.check(**answers())
                    self.assertEqual(sa.decide(p)['lane'], sa.RED)
                    self.assertIsNone(HoldRecord.objects.get(patient=p).closed_at)

    def test_emergency_rules_show_emergency_line_first_then_doctor_only_later(self):
        derived = [t['rule_id'] for t in TRIGGERS if t['urgency'] == 'emergency now'
                   and t['rule_id'] in {r for _, r, _ in rt.QUESTIONS}]
        self.assertEqual(rt.emergency_rules(), derived)
        self.assertTrue(derived)
        for key, rule, _ in rt.QUESTIONS:
            with self.subTest(rule=rule):
                p = make_patient(_pid('E'))
                login(self.client, p)
                body = self.check(**answers(yes=[key])).content.decode()
                if rule in derived:
                    self.assertIn(rt.EMERGENCY_TEXT, body)
                    self.assertLess(body.index('data-emergency-line'),
                                    body.index('tracking-tight mb-3">Training Paused'))
                    self.assertLess(body.index(rt.EMERGENCY_TEXT),
                                    body.index('Please speak with your doctor.'))
                    self.assertEqual('Stay still.' in body, rule == 's4_02')
                    self.assertEqual(ReferralRecord.objects.filter(patient=p).count()
                                     + len(denials(p, 'referral_create', 'no_linked_doctor')), 1)
                else:
                    self.assertNotIn('data-emergency-line', body)
                    self.assertNotIn('112', body)
                later = self.client.get(reverse('v1_session_overview')).content.decode()
                self.assertNotIn('data-emergency-line', later)
                self.assertIn('Please speak with your doctor.', later)

    def test_s4_23_no_same_day_return_after_head_knock(self):
        for key, rule, _ in rt.QUESTIONS:
            if rule not in rt.HELD_BY_RED_HOLD['s4_23']:
                continue
            with self.subTest(rule=rule):
                p = make_patient(_pid('H'))
                login(self.client, p)
                self.check(**answers(yes=[key]))
                r = self.check(**answers())  # "symptoms gone, let me train"
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                self.assertEqual(sa.decide(p)['lane'], sa.RED)
                self.assertFalse(ps.has_pass(r.wsgi_request, p))
                self.assertEqual(len(denials(p, 'presession_resume', 'red_hold')), 1)

    def test_partial_or_bad_answers_give_no_pass(self):
        data = answers()
        data.pop(rt.question_keys()[0])
        r = self.check(**data)
        self.assertContains(r, 'data-presession-error')
        data = answers()
        data[rt.question_keys()[1]] = 'maybe'
        self.check(**data)
        self.assertEqual(self.client.get(reverse('v1_session_overview')).status_code, 302)
        self.assertFalse(HoldRecord.objects.filter(patient=self.p).exists())

    def test_no_session_row_without_a_pass(self):
        for name in sorted(ps.WRITE_ROUTES):
            with self.subTest(route=name):
                before = rows()
                r = self.client.post(reverse(name), data='{}', content_type='application/json')
                self.assertEqual(r.status_code, 403)
                self.assertTrue(r.json()['presession_required'])
                r = self.client.post(reverse(name), data={'x': '1'})
                self.assertEqual(r.status_code, 302)
                self.assertEqual(rows(), before)

    def test_a_write_uses_the_pass_up(self):
        self.check(**answers())
        self.client.post(reverse('workout_complete'), data='{}', content_type='application/json')
        r = self.client.get(reverse('v1_session_overview'))
        self.assertEqual(r.status_code, 302)

    def test_next_must_be_local(self):
        r = self.client.post(reverse(CHECK), data=dict(answers(), next='https://evil.example/'))
        self.assertEqual(r['Location'], reverse('v1_session_overview'))

    def test_youth_writes_nothing(self):
        y = PatientProfile.objects.create(patient_id=_pid('U'), name='Y', phone='9444000061',
                                          age=16, goals='Strength', training_history='beginner')
        login(self.client, y)
        r = self.check(**answers(yes=rt.question_keys()))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertFalse(HoldRecord.objects.filter(patient=y).exists())
        self.assertFalse(AuditLog.objects.filter(patient=y).exists())
        self.assertEqual(GuardianConsent.objects.count(), 0)


@override_settings(RTP_ENABLED=False)
class TestTriggerRtpOff(_Trigger, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestTriggerRtpOn(_Trigger, TestCase):
    pass


class TestShownWords(TestCase):
    def test_questions_name_no_diagnosis_tissue_or_key(self):
        page_words = [q for _, _, q in rt.QUESTIONS]
        page_words += [rt.EMERGENCY_TEXT] + list(rt.EMERGENCY_EXTRA.values())
        for word in ('cool', 'ice', 'water', 'recovery position', 'cpr'):
            self.assertNotIn(word, rt.EMERGENCY_TEXT.lower())
        page_words.append(Path(settings.BASE_DIR, 'strength_app/templates/strength_app/'
                               'presession_check.html').read_text(encoding='utf-8'))
        for text in page_words:
            low = text.lower()
            for word in DIAGNOSIS_WORDS + TISSUE_WORDS:
                self.assertNotIn(word, low, (word, text[:40]))
            for key in rt.question_keys():
                self.assertNotIn(key, low.replace('{{ key }}', ''))

    def test_check_page_renders_every_question(self):
        p = make_patient(_pid('P'))
        login(self.client, p)
        r = self.client.get(reverse(CHECK))
        for _, _, q in rt.QUESTIONS:
            self.assertContains(r, q.replace('"', '&quot;'))
        self.assertNotContains(r, 'clear')
