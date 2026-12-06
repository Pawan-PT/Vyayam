"""Build step 6a: red hold record, no self-clear, doctor stop text, E-O2
referral or audited denial, forward-only dry run (round5_review #3, #5-#9, #12).

Every class that touches the athlete path runs with RTP_ENABLED off and on.
"""
from io import StringIO
from unittest import mock

from django.apps import apps
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from strength_app import safety_arbiter as sa
from strength_app.models import CoachPatientLink, PatientProfile
from strength_app.rtp import availability as av
from strength_app.rtp import notify, referral
from strength_app.rtp.models import (
    AuditLog, AvailabilityStatus, GuardianConsent, GuardianNoticeRoute, HoldRecord,
    ReferralRecord,
)
from strength_app.tests.test_rtp_doctor_referral import make_doctor
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_repro import DIAGNOSIS_WORDS
from strength_app.v1_onboarding_views import ABSOLUTE_STOP_OPTIONS
from strength_app.v1_prescription_engine import generate_v1_session
from strength_app.v1_safety_logic import check_absolute_stop

STOP_KEYS = [k for k, _ in ABSOLUTE_STOP_OPTIONS]
STOP_LABELS = [label for _, label in ABSOLUTE_STOP_OPTIONS]
_n = [0]


def _pid(tag):
    _n[0] += 1
    return ('6A%s%d' % (tag, _n[0]))[:20]


def post(client, **data):
    base = {'surgical_history': '', 'medications': ''}
    base.update(data)
    return client.post(reverse('onboarding_red_flags'), data=base)


def denials(patient, action, reason):
    return [a for a in AuditLog.objects.filter(patient=patient, action=action, outcome='denied')
            if a.detail.get('reason') == reason]


def shown_text_clean(case, text):
    low = text.lower()
    for word in DIAGNOSIS_WORDS:
        case.assertNotIn(word, low, word)
    for key in STOP_KEYS:
        case.assertNotIn(key, text, key)


class _NoSelfClear:
    def test_every_stop_key_opens_red_hold_that_survives_untick(self):
        for key in STOP_KEYS:
            with self.subTest(key=key):
                p = make_patient(_pid('K'))
                login(self.client, p)
                post(self.client, absolute_stop_conditions=[key])
                rec = HoldRecord.objects.get(patient=p)
                # Step 7: the heart keys open kind=heart with their heart rule.
                from strength_app.red_triggers import ONBOARDING_HEART_KEYS
                kind, rule = ((HoldRecord.HEART, ONBOARDING_HEART_KEYS[key])
                              if key in ONBOARDING_HEART_KEYS else (HoldRecord.RED, 'E-O2'))
                self.assertEqual((rec.kind, rec.rule_id, rec.source, rec.closed_at),
                                 (kind, rule, key, None))
                self.assertTrue(AvailabilityStatus.objects.get(patient=p).medical_hold)
                resp = post(self.client, confirm_stop_clear='1')  # untick
                p.refresh_from_db()
                self.assertFalse(p.absolute_stop)  # the answer is recorded
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.context['stopped'])
                self.assertIsNone(HoldRecord.objects.get(patient=p).closed_at)
                d = sa.decide(p)
                self.assertEqual((d['lane'], d['reason'], d['text']),
                                 (sa.RED, 'red_hold', sa.ABSOLUTE_STOP_DEFAULT))
                self.assertTrue(check_absolute_stop(p))
                self.assertEqual(generate_v1_session(p)['status'], 'stopped')

    def test_heart_keys_are_heart_kind_from_step7(self):  # step 7: was red kind in 6a
        for key in ('chest_pain_exertion', 'recent_cardiac_event'):
            p = make_patient(_pid('H'))
            login(self.client, p)
            post(self.client, absolute_stop_conditions=[key])
            self.assertEqual(HoldRecord.objects.get(patient=p).kind, HoldRecord.HEART)

    def test_retick_opens_no_second_record(self):
        p = make_patient(_pid('D'))
        login(self.client, p)
        post(self.client, absolute_stop_conditions=['acute_fracture'])
        post(self.client, confirm_stop_clear='1')
        post(self.client, absolute_stop_conditions=['acute_fracture', 'acute_fracture'])
        self.assertEqual(HoldRecord.objects.filter(patient=p).count(), 1)

    def test_unknown_posted_key_still_holds_without_storing_it(self):
        p = make_patient(_pid('U'))
        login(self.client, p)
        post(self.client, absolute_stop_conditions=['<script>'])
        self.assertEqual(HoldRecord.objects.get(patient=p).source, 'unknown_key')

    def test_stop_card_and_untick_alert_show_no_label_or_key(self):
        from therapist_app.models import Alert
        from strength_app.tests.test_step3a_back_lane import make_link
        p = make_patient(_pid('T'))
        make_link(p, _pid('l'))
        login(self.client, p)
        card = post(self.client, absolute_stop_conditions=STOP_KEYS).content.decode()
        card = card.split('Absolute stop card', 1)[1].split('Normal health screen', 1)[0]
        shown_text_clean(self, card)
        self.assertIn(sa.ABSOLUTE_STOP_DEFAULT, card)
        post(self.client, confirm_stop_clear='1')
        for alert in Alert.objects.filter(link__patient=p.user):
            shown_text_clean(self, alert.message)
        page = self.client.get(reverse('v1_session_overview')).content.decode()
        self.assertIn(sa.ABSOLUTE_STOP_DEFAULT, page)
        for label in STOP_LABELS:
            self.assertNotIn(label, page)


@override_settings(RTP_ENABLED=False)
class TestNoSelfClearRtpOff(_NoSelfClear, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestNoSelfClearRtpOn(_NoSelfClear, TestCase):
    pass


class _NoLift:
    def setUp(self):
        self.therapist = make_therapist(_pid('t')[-5:])
        self.coach = make_therapist(_pid('c')[-5:])
        self.p = make_patient(_pid('L'), assigned_therapist=self.therapist)
        CoachPatientLink.objects.create(coach=self.coach, patient=self.p, is_active=True)
        self.doctor = make_doctor(_pid('d'))

    def callers(self):
        return [
            ('therapist', dict(actor=self.therapist)),
            ('therapist_claimed', dict(actor=self.therapist, role=av.THERAPIST)),
            ('coach', dict(actor=self.coach)),
            ('doctor', dict(actor=self.doctor)),
            ('doctor_claims_therapist', dict(actor=self.doctor, role=av.THERAPIST)),
            ('athlete', dict(actor=None, role='athlete')),
            ('app', dict(actor=None, role=av.SYSTEM)),
            ('app_claims_therapist', dict(actor=None, role=av.THERAPIST)),
        ]

    def check_refused(self):
        for name, kw in self.callers():
            with self.subTest(caller=name):
                self.assertFalse(av.lift_hold(self.p, **kw))
                self.assertTrue(AvailabilityStatus.objects.get(patient=self.p).medical_hold)
                self.assertEqual(sa.decide(self.p)['lane'], sa.RED)
        self.assertEqual(len(denials(self.p, 'lift_hold', 'red_or_heart_hold')),
                         len(self.callers()))
        self.assertFalse(AuditLog.objects.filter(action='lift_hold', outcome='allowed').exists())

    def test_every_role_refused_red(self):
        av.place_red_hold(self.p, 'acute_fracture')
        self.check_refused()

    def test_every_role_refused_heart(self):
        av.place_hold(self.p, role=av.SYSTEM, reason='red_flag', kind=HoldRecord.HEART,
                      rule_id='E-O2', source='chest_pain_exertion')
        self.check_refused()

    def test_red_beats_open_feedback_record(self):
        av.place_hold(self.p, role=av.SYSTEM, reason='session_feedback',
                      kind=HoldRecord.FEEDBACK, rule_id='S9')
        av.place_red_hold(self.p, 'acute_fracture')
        self.assertFalse(av.lift_hold(self.p, actor=self.therapist))
        self.assertIsNone(HoldRecord.objects.get(kind=HoldRecord.FEEDBACK).closed_at)

    def test_feedback_hold_still_therapist_only(self):

        # Step 8 fix 1: owner actions need the treating clinician (published plan on the active link).

        from strength_app.tests.test_step8_return_lane import plan_link

        plan_link(self.p, self.therapist)
        av.place_hold(self.p, role=av.SYSTEM, reason='session_feedback',
                      kind=HoldRecord.FEEDBACK, rule_id='S9')
        self.assertFalse(av.lift_hold(self.p, actor=self.coach))
        from strength_app.tests.test_step8_return_lane import full_release  # step 8: A s1_13
        self.assertTrue(av.lift_hold(self.p, actor=self.therapist,
                                     release=full_release(self.therapist)))
        self.assertIsNotNone(HoldRecord.objects.get(patient=self.p).closed_at)
        self.assertFalse(AvailabilityStatus.objects.get(patient=self.p).medical_hold)

    def test_medical_hold_stays_true_while_record_open(self):
        av.place_red_hold(self.p, 'acute_fracture')
        row = AvailabilityStatus.objects.get(patient=self.p)
        row.medical_hold = False
        row.save()
        self.assertTrue(AvailabilityStatus.objects.get(patient=self.p).medical_hold)

    def test_red_record_cannot_be_closed_by_save_or_update(self):
        av.place_red_hold(self.p, 'acute_fracture')
        rec = HoldRecord.objects.get(patient=self.p)
        rec.closed_at = rec.opened_at
        with self.assertRaises(ValidationError):
            rec.save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            HoldRecord.objects.filter(pk=rec.pk).update(closed_at=rec.opened_at)
        self.assertIsNone(HoldRecord.objects.get(pk=rec.pk).closed_at)

    def test_coach_cannot_open_a_record(self):
        self.assertFalse(av.place_hold(self.p, actor=self.coach, role=av.COACH,
                                       kind=HoldRecord.RED, rule_id='E-O2', source='x'))
        self.assertFalse(HoldRecord.objects.exists())


@override_settings(RTP_ENABLED=False)
class TestNoLiftRtpOff(_NoLift, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestNoLiftRtpOn(_NoLift, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestFeedbackGatingUnchanged(TestCase):
    def test_feedback_hold_off_with_rtp_off_and_records_with_rtp_on(self):
        p = make_patient(_pid('F'))
        fb = mock.Mock(pk=1, locking_or_catching=True, traffic_light='red')
        with mock.patch.object(av, 'has_active_episode', return_value=True):
            with override_settings(RTP_ENABLED=False):
                self.assertFalse(av.apply_feedback_hold(p, fb))
            self.assertFalse(HoldRecord.objects.exists())
            self.assertTrue(av.apply_feedback_hold(p, fb))
        rec = HoldRecord.objects.get(patient=p)
        self.assertEqual((rec.kind, rec.rule_id, rec.source),
                         (HoldRecord.FEEDBACK, 'S9', 'session_feedback'))


class _Referral:
    def setUp(self):
        self.p = make_patient(_pid('R'))
        login(self.client, self.p)
        self.doctor = make_doctor(_pid('r'))

    def earlier(self, patient, doctor):
        return ReferralRecord.objects.create(patient=patient, doctor=doctor, rule_id='E-O1',
                                             urgency='routine', created_by_role='system')

    def tick(self, key='acute_fracture'):
        post(self.client, absolute_stop_conditions=[key])

    def assert_held(self):
        rec = HoldRecord.objects.get(patient=self.p)
        self.assertIsNone(rec.closed_at)
        self.assertEqual(sa.decide(self.p)['lane'], sa.RED)

    def test_no_earlier_referral_holds_and_audits_denial(self):
        self.tick()
        self.assert_held()
        self.assertFalse(ReferralRecord.objects.filter(patient=self.p).exists())
        self.assertEqual(len(denials(self.p, 'referral_create', 'no_linked_doctor')), 1)

    def test_newest_active_doctor_gets_e_o2(self):
        old_doc = make_doctor(_pid('o'))
        self.earlier(self.p, old_doc)
        self.earlier(self.p, self.doctor)
        self.tick('calf_swelling_one_side')  # step 7: chest_pain_exertion is a heart key now
        self.assert_held()
        ref = ReferralRecord.objects.get(patient=self.p, rule_id='E-O2')
        self.assertEqual((ref.doctor_id, ref.source_note, ref.urgency, ref.created_by_role),
                         (self.doctor.pk, 'E-O2', 'urgent', 'system'))
        shown_text_clean(self, ref.source_note)

    def test_inactive_doctor_gives_denial(self):
        self.earlier(self.p, self.doctor)
        self.doctor.is_active = False
        self.doctor.save()
        self.tick()
        self.assert_held()
        self.assertFalse(ReferralRecord.objects.filter(patient=self.p, rule_id='E-O2').exists())
        self.assertEqual(len(denials(self.p, 'referral_create', 'no_active_doctor')), 1)

    def test_other_athletes_doctor_never_used(self):
        other = make_patient(_pid('O'))
        self.earlier(other, self.doctor)
        self.tick()
        self.assertFalse(ReferralRecord.objects.filter(patient=self.p).exists())
        self.assertEqual(len(denials(self.p, 'referral_create', 'no_linked_doctor')), 1)

    def test_failing_referral_create_leaves_hold_open(self):
        self.earlier(self.p, self.doctor)
        with mock.patch.object(referral, 'create', side_effect=RuntimeError('boom')):
            resp = post(self.client, absolute_stop_conditions=['acute_fracture'])
        self.assertEqual(resp.status_code, 200)
        self.assert_held()
        self.assertFalse(ReferralRecord.objects.filter(patient=self.p, rule_id='E-O2').exists())
        self.assertEqual(len(denials(self.p, 'referral_create', 'error')), 1)

    def test_one_referral_per_answer_not_per_key(self):
        self.earlier(self.p, self.doctor)
        post(self.client, absolute_stop_conditions=['acute_fracture', 'currently_pregnant'])
        post(self.client, absolute_stop_conditions=['acute_fracture', 'currently_pregnant'])
        self.assertEqual(ReferralRecord.objects.filter(patient=self.p, rule_id='E-O2').count(), 1)
        self.assertEqual(HoldRecord.objects.filter(patient=self.p).count(), 2)


@override_settings(RTP_ENABLED=False)
class TestReferralRtpOff(_Referral, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestReferralRtpOn(_Referral, TestCase):
    pass


class _Youth:
    def test_youth_block_wins_first_and_writes_no_row(self):
        p = PatientProfile.objects.create(patient_id=_pid('Y'), name='Y', phone='9444000001',
                                          age=15, goals='Strength', training_history='beginner')
        login(self.client, p)
        doc = make_doctor(_pid('y'))
        ReferralRecord.objects.create(patient=p, doctor=doc, rule_id='E-O1', urgency='routine',
                                      created_by_role='system')
        refs = ReferralRecord.objects.count()
        post(self.client, absolute_stop_conditions=['acute_fracture'])
        self.assertFalse(HoldRecord.objects.filter(patient=p).exists())
        self.assertEqual(ReferralRecord.objects.count(), refs)
        self.assertEqual(GuardianConsent.objects.count(), 0)
        self.assertEqual(GuardianNoticeRoute.objects.count(), 0)
        self.assertFalse(AuditLog.objects.filter(patient=p, action='referral_create').exists())
        p.refresh_from_db()
        p.absolute_stop = False
        p.save()
        HoldRecord.objects.create(patient=p, kind=HoldRecord.RED, rule_id='E-O2', source='x')
        self.assertEqual(sa.decide(p)['reason'], 'youth_under_18')


@override_settings(RTP_ENABLED=False)
class TestYouthRtpOff(_Youth, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestYouthRtpOn(_Youth, TestCase):
    pass


class TestShownTexts(TestCase):
    """A s5_25 scan of every text 6a adds or changes."""

    def test_texts_name_no_diagnosis_or_key(self):
        from pathlib import Path
        from django.conf import settings
        for text in (sa.ABSOLUTE_STOP_DEFAULT, notify.HOLD_BODIES['red_flag']):
            shown_text_clean(self, text)
        self.assertIn('doctor', sa.ABSOLUTE_STOP_DEFAULT)
        self.assertNotIn('clinician', sa.ABSOLUTE_STOP_DEFAULT)
        tpl = (Path(settings.BASE_DIR) / 'strength_app/templates/strength_app/'
               'onboarding_red_flags.html').read_text(encoding='utf-8')
        self.assertNotIn('patient.absolute_stop_reason }}', tpl)
        card = tpl.split('Absolute stop card', 1)[1].split('Normal health screen', 1)[0]
        shown_text_clean(self, card)

    def test_admin_is_read_only(self):
        ma = admin.site._registry[HoldRecord]
        req = RequestFactory().get('/')
        self.assertFalse(ma.has_add_permission(req))
        self.assertFalse(ma.has_change_permission(req))
        self.assertFalse(ma.has_delete_permission(req))


def _row_counts():
    return {m._meta.label: m.objects.count() for m in apps.get_models()
            if m._meta.app_label in ('strength_app', 'therapist_app', 'auth')}


class TestDryRun(TestCase):
    def test_counts_and_writes_nothing(self):
        stop = make_patient(_pid('S'), absolute_stop=True)
        cleared = make_patient(_pid('C'))
        held = make_patient(_pid('M'))
        from strength_app.models import RedFlagEvent
        for change in ('absolute_stop_set', 'absolute_stop_cleared'):
            RedFlagEvent.objects.create(patient=cleared, source='patient', change_type=change,
                                        old_flags=[], new_flags=[], old_stop=True, new_stop=False)
        AvailabilityStatus.objects.create(patient=held, medical_hold=True)
        new = make_patient(_pid('N'))
        av.place_red_hold(new, 'acute_fracture')  # forward rows are not counted
        before = _row_counts()
        out = StringIO()
        call_command('step6a_hold_dry_run', stdout=out)
        self.assertEqual(_row_counts(), before)
        text = out.getvalue()
        for line in ('absolute_stop_without_red_hold: 1', 'self_cleared_stop_would_stop_again: 1',
                     'medical_hold_without_record: 1', 'users_would_change: 3', 'No row was written'):
            self.assertIn(line, text)
        self.assertIsNone(stop.hold_records.first())


class TestMigrationForwardOnly(TransactionTestCase):
    before = [('strength_app', '0034_youth_fields')]
    after = [('strength_app', '0035_step6a_hold_record')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_old_rows_unchanged(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        P = old.get_model('strength_app', 'PatientProfile')
        p = P.objects.create(patient_id='LEG6A', name='Legacy', phone='9600000061', age=40,
                             goals='x', training_history='beginner', absolute_stop=True,
                             absolute_stop_reason='Old label')
        q = P.objects.create(patient_id='LEG6B', name='Legacy2', phone='9600000062', age=41,
                             goals='x', training_history='beginner')
        old.get_model('strength_app', 'AvailabilityStatus').objects.create(
            patient_id=q.pk, medical_hold=True)
        old.get_model('strength_app', 'RedFlagEvent').objects.create(
            patient_id=q.pk, source='patient', change_type='absolute_stop_cleared',
            old_flags=[], new_flags=[], old_stop=True, new_stop=False)

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.after)
        new = executor.loader.project_state(self.after).apps
        NP = new.get_model('strength_app', 'PatientProfile')
        a, b = NP.objects.get(pk=p.pk), NP.objects.get(pk=q.pk)
        self.assertEqual((a.absolute_stop, a.absolute_stop_reason), (True, 'Old label'))
        self.assertFalse(b.absolute_stop)
        self.assertTrue(new.get_model('strength_app', 'AvailabilityStatus')
                        .objects.get(patient_id=q.pk).medical_hold)
        self.assertEqual(new.get_model('strength_app', 'RedFlagEvent').objects.count(), 1)
        self.assertEqual(new.get_model('strength_app', 'HoldRecord').objects.count(), 0)
