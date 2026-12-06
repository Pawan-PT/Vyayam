"""Build step 7: heart screening and doctor-only heart holds (build_order step 7;
round5_review #1, #5, #8, #9, #11, #12). The trigger set is HEART_TRIGGERS,
derived from the rule files; every test iterates it. Behaviour classes run
with RTP_ENABLED off and on.
"""
import inspect
from io import StringIO
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import presession as ps
from strength_app import red_triggers as rt
from strength_app import safety_arbiter as sa
from strength_app import v1_data_collector
from strength_app.models import CoachPatientLink, StretchSession, WorkoutSession
from strength_app.red_triggers_data import HEART_TRIGGERS
from strength_app.rtp import availability as av
from strength_app.rtp import referral
from strength_app.rtp.models import AuditLog, AvailabilityStatus, HoldRecord, ReferralRecord
from strength_app.tests.test_rtp_doctor_referral import make_doctor
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import DIAGNOSIS_WORDS, _pid, denials, post
from strength_app.tests.test_step6b_red_triggers import TISSUE_WORDS
from strength_app.v1_prescription_engine import generate_v1_session
from therapist_app.models import SessionLog

HEART_DIAGNOSIS_WORDS = ('asthma', 'cardiomyopathy', 'arrhythmia', 'myocarditis', 'covid',
                         'pneumonia', 'angina', 'infarct', 'stroke', 'disease')


def answers(yes=()):
    return {k: ('yes' if k in yes else 'no') for k in rt.question_keys()}


def session_rows():
    return sum(m.objects.count() for m in (WorkoutSession, StretchSession, SessionLog))


class TestHeartDerivedSet(TestCase):
    def test_every_heart_rule_is_asked_or_parked_once(self):
        # Fix 1: a rule may have several questions; each key is unique.
        asked = [r for _, r, _ in rt.HEART_QUESTIONS]
        keys = [k for k, _, _ in rt.HEART_QUESTIONS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(asked) | set(rt.HEART_NO_ENTRY_POINT), set(rt.heart_ids()))
        self.assertEqual(set(asked) & set(rt.HEART_NO_ENTRY_POINT), set())
        self.assertIn('s4_01', rt.HEART_NO_ENTRY_POINT)

    def test_heart_data_matches_rule_files(self):
        research = Path(settings.BASE_DIR).parent.parent / 'research'
        if not (research / 'A' / 'rules_A.yaml').exists():
            self.skipTest('rule files are outside this repo checkout')
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'derive', Path(settings.BASE_DIR) / 'scripts' / 'derive_red_triggers.py')
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        kept, _ = mod.derive_heart(str(research))
        self.assertEqual(kept, HEART_TRIGGERS)

    def test_repro_list_matches_heart_questions(self):
        from strength_app.tests.test_step7_repro import REPRO_HEART
        self.assertEqual(REPRO_HEART, [(k, r) for k, r, _ in rt.HEART_QUESTIONS])

    def test_routers_come_from_the_rules(self):
        routers = {t['rule_id']: t['router'] for t in HEART_TRIGGERS}
        for rule, route in routers.items():
            self.assertIn(route, dict(ReferralRecord.RULE_CHOICES))
            self.assertEqual(rt.heart_router(rule), route)

    def test_heart_adds_no_emergency_line(self):
        """s4_01 is the only heart rule routed 'emergency now'; it is parked."""
        emergency = [t['rule_id'] for t in HEART_TRIGGERS if t['urgency'] == 'emergency now']
        self.assertEqual(emergency, ['s4_01'])
        self.assertNotIn('s4_01', rt.emergency_rules())


class _HeartCheck:
    def test_each_heart_yes_is_heart_hold_referral_or_denial_and_stopped(self):
        for key, rule, _ in rt.HEART_QUESTIONS:
            for with_doctor in (False, True):
                with self.subTest(rule=rule, with_doctor=with_doctor):
                    p = make_patient(_pid('H'))
                    login(self.client, p)
                    doc = None
                    if with_doctor:
                        doc = make_doctor(_pid('d'))
                        ReferralRecord.objects.create(patient=p, doctor=doc, rule_id='E-O1',
                                                      urgency='routine', created_by_role='system')
                    before = session_rows()
                    r = self.client.post(reverse('presession_check'), data=answers(yes=[key]))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    self.assertContains(r, 'Please speak with your doctor.')
                    self.assertNotContains(r, 'data-emergency-line')
                    rec = HoldRecord.objects.get(patient=p)
                    self.assertEqual((rec.kind, rec.rule_id, rec.source, rec.closed_at),
                                     (HoldRecord.HEART, rule, 'pre:' + key, None))
                    route = rt.heart_router(rule)
                    note = f'{route} {rule}'
                    if with_doctor:
                        ref = ReferralRecord.objects.get(patient=p, source_note=note)
                        self.assertEqual((ref.rule_id, ref.doctor_id, ref.source_note),
                                         (route, doc.pk, note))
                    else:
                        self.assertEqual(ReferralRecord.objects.filter(patient=p).count(), 0)
                        audits = denials(p, 'referral_create', 'no_linked_doctor')
                        self.assertEqual([a.detail.get('source_note') for a in audits], [note])
                    p.refresh_from_db()
                    self.assertEqual(sa.decide(p)['lane'], sa.RED)
                    self.assertTrue(AvailabilityStatus.objects.get(patient=p).medical_hold)
                    self.assertEqual(generate_v1_session(p)['status'], 'stopped')
                    self.client.post(reverse('v1_post_session_feedback'), data={'rpe': 5})
                    self.client.get(reverse('stretch_complete'))
                    self.assertEqual(session_rows(), before)
                    self.client.post(reverse('presession_check'), data=answers())
                    self.assertEqual(sa.decide(p)['lane'], sa.RED)
                    self.assertIsNone(HoldRecord.objects.get(patient=p).closed_at)

    def test_check_page_asks_every_heart_question(self):
        p = make_patient(_pid('P'))
        login(self.client, p)
        r = self.client.get(reverse('presession_check'))
        for _, _, q in rt.HEART_QUESTIONS:
            self.assertContains(r, q)

    def test_onboarding_heart_answer_opens_heart_hold(self):
        for key, rule, _ in rt.HEART_QUESTIONS:
            with self.subTest(rule=rule):
                p = make_patient(_pid('O'))
                login(self.client, p)
                r = post(self.client, **{key: 'yes'})
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.context['stopped'])
                rec = HoldRecord.objects.get(patient=p)
                self.assertEqual((rec.kind, rec.rule_id, rec.source), (HoldRecord.HEART, rule,
                                                                       'onb:' + key))
                notes = [a.detail.get('source_note')
                         for a in denials(p, 'referral_create', 'no_linked_doctor')]
                self.assertEqual(notes, [f'{rt.heart_router(rule)} {rule}'])
                post(self.client, **{key: 'no'})
                self.assertIsNone(HoldRecord.objects.get(patient=p).closed_at)
                self.assertEqual(sa.decide(p)['lane'], sa.RED)

    def test_onboarding_heart_keys_are_heart_and_survive_untick(self):
        for key, rule in rt.ONBOARDING_HEART_KEYS.items():
            with self.subTest(key=key):
                p = make_patient(_pid('K'))
                login(self.client, p)
                post(self.client, absolute_stop_conditions=[key])
                post(self.client, confirm_stop_clear='1')
                rec = HoldRecord.objects.get(patient=p)
                self.assertEqual((rec.kind, rec.rule_id, rec.closed_at), (HoldRecord.HEART, rule, None))
                self.assertEqual(sa.decide(p)['lane'], sa.RED)
                self.assertEqual(len(denials(p, 'referral_create', 'no_linked_doctor')), 1)

    def test_onboarding_page_shows_the_heart_screen(self):
        p = make_patient(_pid('S'))
        login(self.client, p)
        r = self.client.get(reverse('onboarding_red_flags'))
        self.assertContains(r, 'data-heart-screen')
        for _, _, q in rt.HEART_QUESTIONS:
            self.assertContains(r, q)


@override_settings(RTP_ENABLED=False)
class TestHeartCheckRtpOff(_HeartCheck, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestHeartCheckRtpOn(_HeartCheck, TestCase):
    pass


class _NoRelease:
    def setUp(self):
        self.therapist = make_therapist(_pid('t')[-5:])
        self.coach = make_therapist(_pid('c')[-5:])
        self.p = make_patient(_pid('R'), assigned_therapist=self.therapist)
        CoachPatientLink.objects.create(coach=self.coach, patient=self.p, is_active=True)
        self.doctor = make_doctor(_pid('r'))
        ReferralRecord.objects.create(patient=self.p, doctor=self.doctor, rule_id='E-O1',
                                      urgency='routine', created_by_role='system')
        login(self.client, self.p)
        self.client.post(reverse('presession_check'), data=answers(yes=['heart_faint_during']))
        self.ref = ReferralRecord.objects.get(patient=self.p, rule_id=rt.heart_router('E-H2'))

    def still_held(self):
        self.assertEqual(HoldRecord.objects.filter(patient=self.p, kind=HoldRecord.HEART,
                                                   closed_at__isnull=True).count(), 1)
        self.assertTrue(AvailabilityStatus.objects.get(patient=self.p).medical_hold)
        self.assertEqual(sa.decide(self.p)['lane'], sa.RED)

    def test_no_role_releases_a_heart_hold(self):
        callers = [('athlete', dict(actor=None, role='athlete')),
                   ('coach', dict(actor=self.coach)),
                   ('therapist', dict(actor=self.therapist)),
                   ('therapist_claimed', dict(actor=self.therapist, role=av.THERAPIST)),
                   ('app', dict(actor=None, role=av.SYSTEM)),
                   ('doctor', dict(actor=self.doctor)),
                   ('doctor_claims_therapist', dict(actor=self.doctor, role=av.THERAPIST))]
        for name, kw in callers:
            with self.subTest(caller=name):
                self.assertFalse(av.lift_hold(self.p, **kw))
                self.still_held()
        self.assertEqual(len(denials(self.p, 'lift_hold', 'red_or_heart_hold')), len(callers))
        rec = HoldRecord.objects.get(patient=self.p)
        rec.closed_at = rec.opened_at
        with self.assertRaises(ValidationError):
            rec.save()
        self.still_held()

    def test_bayesian_engine_has_no_release_path(self):
        src = inspect.getsource(v1_data_collector)
        for word in ('lift_hold', 'HoldRecord', 'medical_hold', 'closed_at', 'place_hold'):
            self.assertNotIn(word, src)

    def test_mark_seen_releases_nothing(self):
        self.assertTrue(referral.mark_seen(self.ref, actor=self.doctor))
        self.ref.refresh_from_db()
        self.assertEqual(self.ref.state, ReferralRecord.SEEN)
        self.still_held()
        self.assertEqual(generate_v1_session(self.p)['status'], 'stopped')


@override_settings(RTP_ENABLED=False)
class TestNoReleaseRtpOff(_NoRelease, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestNoReleaseRtpOn(_NoRelease, TestCase):
    pass


class TestHeartWords(TestCase):
    # Fix 1: a question may use a condition word its own trigger names (E-A5
    # asthma; E-H6 cardiomyopathy, asked as heart muscle disease). No other.
    TRIGGER_WORDS = {'E-A5': ('asthma',), 'E-H6': ('cardiomyopathy', 'disease', 'muscle')}

    def test_heart_questions_name_no_diagnosis_or_tissue(self):
        for _, rule, q in rt.HEART_QUESTIONS:
            low = q.lower()
            allowed = self.TRIGGER_WORDS.get(rule, ())
            for word in DIAGNOSIS_WORDS + TISSUE_WORDS + HEART_DIAGNOSIS_WORDS:
                if word not in allowed:
                    self.assertNotIn(word, low, (word, q[:40]))
        for key in list(rt.ONBOARDING_HEART_KEYS) + [k for k, _, _ in rt.HEART_QUESTIONS]:
            self.assertNotIn(key, ' '.join(q for _, _, q in rt.HEART_QUESTIONS))


def _row_counts():
    return {m._meta.label: m.objects.count() for m in apps.get_models()
            if m._meta.app_label in ('strength_app', 'therapist_app', 'auth')}


class TestStep7DryRun(TestCase):
    def test_heart_counts_and_writes_nothing(self):
        old = make_patient(_pid('X'))
        HoldRecord.objects.create(patient=old, kind=HoldRecord.RED, rule_id='E-O2',
                                  source='chest_pain_exertion')
        stored = make_patient(_pid('Y'), absolute_stop=True,
                              absolute_stop_reason='Chest pain, pressure, or fainting during exercise')
        new = make_patient(_pid('Z'))
        av.place_red_hold(new, 'pre:heart_family', rule_id='E-H6', kind=HoldRecord.HEART)
        before = _row_counts()
        out = StringIO()
        call_command('step6a_hold_dry_run', stdout=out)
        self.assertEqual(_row_counts(), before)
        text = out.getvalue()
        for line in ('heart_red_records_would_become_heart: 1',
                     'heart_stop_answer_without_heart_hold: 1', 'users_would_change_step7: 2'):
            self.assertIn(line, text)
        self.assertTrue(stored.absolute_stop)
