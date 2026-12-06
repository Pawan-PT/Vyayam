"""Build step 1: doctor role + referral record (storage only for E-O1, E-O2, E-O7).

Covers round2_review #2-#7: referral lives in rtp and uses its audit log; a doctor
cannot lift a hold or clear; under-18 referrals are refused until consent ships;
DoctorProfile is admin-only; storage has no rule action; migrations stay clean.
"""
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.core import checks
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import get_resolver, reverse

from strength_app.models import PatientProfile, RedFlagEvent, WorkoutSession
from strength_app.rtp import availability as av
from strength_app.rtp import checkpoints, clearance, referral
from strength_app.rtp.models import (
    AuditLog, AvailabilityStatus, ClearanceRecord, DoctorProfile, ReferralRecord,
)
from strength_app.tests.test_rtp_tier1 import make_therapist


def make_patient(pid, age=30, therapist=None):
    return PatientProfile.objects.create(
        patient_id=pid, name='Pt ' + pid, phone='97' + pid.zfill(8)[-8:], age=age,
        goals='Strength', training_history='beginner', assigned_therapist=therapist)


def make_doctor(tag, **kw):
    user = User.objects.create_user('doc' + tag, password='pw123456')
    return DoctorProfile.objects.create(user=user, name='Doc ' + tag,
                                        registration_number='REG-' + tag, **kw)


@override_settings(RTP_ENABLED=True)
class ReferralBase(TestCase):
    def setUp(self):
        self.therapist = make_therapist('81')
        self.patient = make_patient('DR001', therapist=self.therapist)
        self.doctor = make_doctor('1')
        self.other_doctor = make_doctor('2')

    def refer(self, **kw):
        args = dict(patient=self.patient, doctor=self.doctor, rule_id='E-O2', urgency='urgent')
        args.update(kw)
        return referral.create(args.pop('patient'), args.pop('doctor'), args.pop('rule_id'),
                               args.pop('urgency'), **args)


class TestDoctorCannotRelease(ReferralBase):
    """round2 #3: a doctor role cannot lift a hold or record any clearance."""

    def setUp(self):
        super().setUp()
        av.place_hold(self.patient, role=av.SYSTEM, reason='test')

    def test_doctor_never_resolves_to_a_role(self):
        self.assertIsNone(av.resolve_role(self.doctor, self.patient))

    def test_doctor_cannot_lift_hold_even_when_passing_therapist_role(self):
        self.assertFalse(av.lift_hold(self.patient, actor=self.doctor))
        self.assertFalse(av.lift_hold(self.patient, actor=self.doctor, role=av.THERAPIST))
        self.assertTrue(av.is_held(self.patient))
        denied = AuditLog.objects.filter(action='lift_hold', outcome='denied')
        self.assertEqual(denied.count(), 2)
        self.assertTrue(all(r.actor_role == av.DOCTOR for r in denied))

    def test_doctor_with_same_pk_as_assigned_therapist_is_denied(self):
        same = DoctorProfile.objects.filter(pk=self.therapist.id).first() or \
            DoctorProfile.objects.create(id=self.therapist.id, name='Twin',
                                         user=User.objects.create_user('doctwin'),
                                         registration_number='REG-T')
        self.assertEqual(same.pk, self.patient.assigned_therapist_id)
        self.assertIsNone(av.resolve_role(same, self.patient))
        self.assertFalse(av.lift_hold(self.patient, actor=same))
        self.assertTrue(av.is_held(self.patient))

    def test_doctor_cannot_set_stage_or_status(self):
        self.assertFalse(av.set_stage(self.patient, 2, actor=self.doctor, role=av.THERAPIST))
        self.assertFalse(av.set_base_status(self.patient, av.AVAILABLE, actor=self.doctor,
                                            role=av.THERAPIST))
        row = AvailabilityStatus.objects.get(patient=self.patient)
        self.assertTrue(row.medical_hold)
        self.assertIsNone(row.stage_number)

    def test_doctor_cannot_record_clearance(self):
        av.lift_hold(self.patient, actor=self.therapist)  # only the therapist can
        for decision in (ClearanceRecord.APPROVED, ClearanceRecord.DECLINED):
            self.assertIsNone(clearance.decide(self.patient, decision, actor=self.doctor))
        self.assertFalse(ClearanceRecord.objects.filter(patient=self.patient).exists())

    def test_doctor_cannot_open_or_pass_checkpoint(self):
        self.assertFalse(checkpoints.open_checkpoint(self.patient, actor=self.doctor))
        cp = checkpoints.open_checkpoint(self.patient, actor=self.therapist)
        self.assertFalse(checkpoints.pass_gate(cp, actor=self.doctor))


class TestReferralStorage(ReferralBase):
    """round2 #2 and #6: storage in rtp, audit via rtp.audit, no rule action."""

    def test_system_and_therapist_can_store_each_rule(self):
        for rule in ('E-O1', 'E-O2', 'E-O7'):
            self.assertIsNotNone(self.refer(rule_id=rule))
        self.assertIsNotNone(self.refer(role=av.THERAPIST, actor=self.therapist))
        self.assertEqual(ReferralRecord.objects.filter(patient=self.patient).count(), 4)
        self.assertEqual(AuditLog.objects.filter(action='referral_create',
                                                 outcome='allowed').count(), 4)

    def test_unlinked_therapist_coach_and_doctor_cannot_store(self):
        stranger = make_therapist('82')
        for actor in (stranger, self.doctor):
            self.assertIsNone(self.refer(role=av.THERAPIST, actor=actor))
        self.assertFalse(ReferralRecord.objects.exists())
        self.assertEqual(AuditLog.objects.filter(action='referral_create',
                                                 outcome='denied').count(), 2)

    def test_bad_inputs_denied(self):
        self.assertIsNone(self.refer(rule_id='E-O5'))
        self.assertIsNone(self.refer(urgency='soon'))
        self.doctor.is_active = False
        self.doctor.save()
        self.assertIsNone(self.refer())
        self.assertFalse(ReferralRecord.objects.exists())

    def test_source_event_must_be_same_patient(self):
        other = make_patient('DR002')
        flag = RedFlagEvent.objects.create(patient=other, change_type='absolute_stop_set')
        self.assertIsNone(self.refer(source_red_flag=flag))
        own = RedFlagEvent.objects.create(patient=self.patient, change_type='absolute_stop_set')
        self.assertIsNotNone(self.refer(source_red_flag=own))

    def test_source_is_immutable(self):
        flag = RedFlagEvent.objects.create(patient=self.patient, change_type='absolute_stop_set')
        row = self.refer(source_red_flag=flag, source_note='stop screen')
        for field, value in (('rule_id', 'E-O1'), ('source_note', 'edited'),
                             ('source_red_flag', None), ('patient', make_patient('DR003'))):
            fresh = ReferralRecord.objects.get(pk=row.pk)
            setattr(fresh, field, value)
            with self.assertRaises(ValidationError):
                fresh.save()
        fresh = ReferralRecord.objects.get(pk=row.pk)
        self.assertEqual((fresh.rule_id, fresh.source_note, fresh.source_red_flag_id),
                         ('E-O2', 'stop screen', flag.pk))

    def test_storage_changes_no_hold_status_clearance_or_plan(self):
        av.place_hold(self.patient, role=av.SYSTEM, reason='test')
        before = (AvailabilityStatus.objects.filter(patient=self.patient).values().first(),
                  ClearanceRecord.objects.count(), WorkoutSession.objects.count())
        row = self.refer(rule_id='E-O7')
        self.assertTrue(referral.mark_seen(row, actor=self.doctor))
        after = (AvailabilityStatus.objects.filter(patient=self.patient).values().first(),
                 ClearanceRecord.objects.count(), WorkoutSession.objects.count())
        self.assertEqual(before, after)
        self.assertTrue(av.is_held(self.patient))

    def test_no_live_code_calls_referral(self):
        """Nothing outside rtp/referral.py and tests imports it, except the
        step 6a red-hold wire in onboarding (refer_red only)."""
        root = Path(settings.BASE_DIR)
        hits = []
        for app in ('strength_app', 'therapist_app', 'vyayam_project'):
            for path in (root / app).rglob('*.py'):
                rel = path.relative_to(root).as_posix()
                if '/tests/' in rel or rel.endswith('rtp/referral.py'):
                    continue
                if rel in ('strength_app/v1_onboarding_views.py', 'strength_app/presession.py'):
                    text = path.read_text(encoding='utf-8')
                    self.assertNotIn('referral.create', text)
                    self.assertIn('referral.refer_red(', text)
                    continue
                text = path.read_text(encoding='utf-8', errors='ignore')
                if 'rtp.referral' in text or 'import referral' in text:
                    hits.append(rel)
        self.assertEqual(hits, [])


class TestReviewFindings(ReferralBase):
    """step1_review F1 (one user, both profiles) and F2 (role from the actor)."""

    def setUp(self):
        super().setUp()
        av.place_hold(self.patient, role=av.SYSTEM, reason='test')

    def assert_cannot_act_as_therapist(self, therapist):
        self.assertIsNone(av.resolve_role(therapist, self.patient))
        self.assertFalse(av.lift_hold(self.patient, actor=therapist))
        self.assertFalse(av.lift_hold(self.patient, actor=therapist, role=av.THERAPIST))
        self.assertFalse(av.set_stage(self.patient, 2, actor=therapist, role=av.THERAPIST))
        self.assertIsNone(clearance.decide(self.patient, ClearanceRecord.DECLINED, actor=therapist))
        self.assertFalse(checkpoints.open_checkpoint(self.patient, actor=therapist))
        self.assertTrue(av.is_held(self.patient))

    def test_f1_doctor_profile_added_to_therapist_user(self):
        with self.assertRaises(ValidationError):
            DoctorProfile.objects.create(user=self.therapist.user, name='Dual',
                                         registration_number='REG-D1')
        self.assertFalse(DoctorProfile.objects.filter(user=self.therapist.user).exists())
        # Even if a row slips past save() (bulk insert), the therapist is locked out.
        DoctorProfile.objects.bulk_create([DoctorProfile(
            user=self.therapist.user, name='Dual', registration_number='REG-D2')])
        self.assert_cannot_act_as_therapist(self.therapist)

    def test_f1_therapist_profile_added_to_doctor_user(self):
        from strength_app.models import TherapistProfile
        dual = TherapistProfile.objects.create(
            user=self.doctor.user, therapist_id='DUAL1', name='Dual', license_number='L-D',
            specialization='PT', email='dual@example.com', phone='9800099999')
        self.patient.assigned_therapist = dual
        self.patient.save()
        self.assert_cannot_act_as_therapist(dual)

    def test_f2_role_comes_from_actor(self):
        self.assertIsNone(self.refer(actor=self.doctor))  # default role 'system'
        self.assertIsNone(self.refer(actor=self.doctor, role=av.THERAPIST))
        self.assertIsNone(self.refer(actor=self.therapist, role=av.SYSTEM))
        self.assertIsNone(self.refer(actor=make_therapist('83')))  # stranger claims system
        self.assertIsNone(self.refer(actor=None, role=av.THERAPIST))
        self.assertFalse(ReferralRecord.objects.exists())
        reasons = list(AuditLog.objects.filter(action='referral_create', outcome='denied')
                       .order_by('id').values_list('detail__reason', flat=True))
        self.assertEqual(reasons, ['doctor_cannot_refer', 'doctor_cannot_refer',
                                   'actor_claims_system', 'actor_claims_system', 'no_actor'])
        self.assertIsNotNone(self.refer())  # app, no actor
        self.assertIsNotNone(self.refer(actor=self.therapist, role=av.THERAPIST))


class TestDoctorAccess(ReferralBase):
    """Doctor-only access and cross-doctor denial."""

    def test_doctor_sees_only_own_referrals(self):
        mine = self.refer()
        theirs = self.refer(doctor=self.other_doctor)
        self.assertEqual(list(referral.for_doctor(self.doctor)), [mine])
        self.assertEqual(list(referral.for_doctor(self.other_doctor)), [theirs])
        self.assertFalse(referral.for_doctor(self.therapist).exists())

    def test_only_named_doctor_marks_seen(self):
        row = self.refer()
        self.assertFalse(referral.mark_seen(row, actor=self.other_doctor))
        self.assertFalse(referral.mark_seen(row, actor=self.therapist))
        row.refresh_from_db()
        self.assertEqual(row.state, ReferralRecord.OPEN)
        self.assertTrue(referral.mark_seen(row, actor=self.doctor))
        row.refresh_from_db()
        self.assertEqual(row.state, ReferralRecord.SEEN)
        self.assertIsNotNone(row.seen_at)
        self.assertFalse(referral.mark_seen(row, actor=self.doctor))  # already seen
        reasons = list(AuditLog.objects.filter(action='referral_seen', outcome='denied')
                       .order_by('id').values_list('detail__reason', flat=True))
        self.assertEqual(reasons, ['other_doctor', 'doctor_only', 'not_open'])


class TestMinorRefused(ReferralBase):
    """round2 #4: no under-18 referral until guardian consent (build step 2)."""

    def test_under_18_refused_and_audited(self):
        minor = make_patient('DR017', age=17, therapist=self.therapist)
        self.assertIsNone(self.refer(patient=minor))
        self.assertIsNone(self.refer(patient=minor, role=av.THERAPIST, actor=self.therapist))
        self.assertFalse(ReferralRecord.objects.filter(patient=minor).exists())
        reasons = set(AuditLog.objects.filter(action='referral_create', patient=minor)
                      .values_list('detail__reason', flat=True))
        self.assertEqual(reasons, {'minor_needs_consent'})

    def test_age_18_allowed(self):
        adult = make_patient('DR018', age=18)
        self.assertIsNotNone(self.refer(patient=adult))

    def test_missing_age_fails_closed(self):
        self.assertTrue(referral.is_minor(type('P', (), {'age': None})()))


class TestDoctorProfileAdminOnly(TestCase):
    """round2 #5: admin-only creation with a registration number; no self sign-up."""

    def setUp(self):
        self.add_url = reverse('admin:strength_app_doctorprofile_add')

    def test_anonymous_redirected_to_login(self):
        resp = self.client.get(self.add_url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('admin:login'), resp['Location'])

    def test_staff_without_permission_forbidden(self):
        User.objects.create_user('staffer', password='pw123456', is_staff=True)
        self.client.login(username='staffer', password='pw123456')
        self.assertEqual(self.client.get(self.add_url).status_code, 403)
        self.assertEqual(self.client.post(self.add_url, {}).status_code, 403)
        self.assertFalse(DoctorProfile.objects.exists())

    def test_superuser_creates_doctor_with_registration_number(self):
        User.objects.create_superuser('root', 'r@example.com', 'pw123456')
        target = User.objects.create_user('newdoc', password='pw123456')
        self.client.login(username='root', password='pw123456')
        self.assertEqual(self.client.get(self.add_url).status_code, 200)
        missing = self.client.post(self.add_url, {'user': target.pk, 'name': 'Dr A',
                                                  'is_active': 'on'})
        self.assertEqual(missing.status_code, 200)  # form error: registration required
        self.assertFalse(DoctorProfile.objects.exists())
        resp = self.client.post(self.add_url, {'user': target.pk, 'name': 'Dr A',
                                               'registration_number': 'NMC-123',
                                               'registration_council': 'NMC',
                                               'is_active': 'on'})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(DoctorProfile.objects.get().registration_number, 'NMC-123')

    def test_referral_admin_is_read_only(self):
        User.objects.create_superuser('root2', 'r2@example.com', 'pw123456')
        self.client.login(username='root2', password='pw123456')
        resp = self.client.get(reverse('admin:strength_app_referralrecord_add'))
        self.assertEqual(resp.status_code, 403)

    def test_no_doctor_signup_route(self):
        names = []

        def walk(patterns, prefix=''):
            for p in patterns:
                if hasattr(p, 'url_patterns'):
                    ns = getattr(p, 'namespace', None)
                    if ns != 'admin':
                        walk(p.url_patterns, prefix + str(p.pattern))
                else:
                    names.append(((p.name or '') + ' ' + prefix + str(p.pattern)).lower())
        walk(get_resolver().url_patterns)
        self.assertEqual([n for n in names if 'doctor' in n or 'referral' in n], [])


class TestMigrationAndChecks(TestCase):
    """round2 #7: makemigrations clean, system and deploy checks clean for the new code."""

    def test_makemigrations_check_clean(self):
        call_command('makemigrations', '--check', '--dry-run', stdout=StringIO())

    def test_checks_clean_for_new_models(self):
        issues = checks.run_checks(include_deployment_checks=True)
        ours = [i for i in issues
                if getattr(i.obj, '__name__', '') in ('DoctorProfile', 'ReferralRecord')
                or type(i.obj).__name__ in ('DoctorProfileAdmin', 'ReferralRecordAdmin')]
        self.assertEqual(ours, [])


class TestMigrationOnExistingData(TransactionTestCase):
    """round2 #7: 0031 applies over existing patients, users and holds and keeps them intact."""
    before = [('strength_app', '0030_rtp_tier3_notification')]
    after = [('strength_app', '0031_rtp_doctor_referral')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_existing_rows_survive(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        user = old.get_model('auth', 'User').objects.create(username='legacy')
        patient = old.get_model('strength_app', 'PatientProfile').objects.create(
            patient_id='LEG001', name='Legacy', phone='9600000001', age=40,
            goals='x', training_history='beginner', user_id=user.pk)
        old.get_model('strength_app', 'AvailabilityStatus').objects.create(
            patient_id=patient.pk, medical_hold=True)

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.after)
        new = executor.loader.project_state(self.after).apps
        p = new.get_model('strength_app', 'PatientProfile').objects.get(patient_id='LEG001')
        self.assertEqual((p.name, p.age, p.user_id), ('Legacy', 40, user.pk))
        self.assertTrue(new.get_model('strength_app', 'AvailabilityStatus')
                        .objects.get(patient_id='LEG001').medical_hold)
        self.assertEqual(new.get_model('strength_app', 'ReferralRecord').objects.count(), 0)
        self.assertEqual(new.get_model('strength_app', 'DoctorProfile').objects.count(), 0)
