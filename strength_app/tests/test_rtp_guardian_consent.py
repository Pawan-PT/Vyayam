"""Build step 2: guardian consent before child data (E-G1, E-G2, E-O9 consent gate).

Consent is pending or withdrawn only: E-G4 (parent identity method) is off, so no
consent can be valid and the gate fails closed. The 18+ wall stays. A blank or
bad onboarding age is refused (it used to become 25). Withdrawal blocks new
writes and deletes nothing (E-G5 off). The adult flow is unchanged (golden test).
"""
import json

from django.contrib import admin
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.forms.models import model_to_dict
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from strength_app.models import PatientProfile
from strength_app.rtp import guardian, referral
from strength_app.rtp.models import AuditLog, GuardianConsent, GuardianNoticeRoute
from strength_app.tests.test_rtp_doctor_referral import make_doctor, make_patient
from strength_app.tests.test_rtp_tier1 import make_therapist

IDENTITY = '/onboarding/identity/'

# Captured on the step 1 commit 399fe7d4 (before this step) with the same posts.
GOLDEN = json.loads('''{"counts": [1, 0], "history": [302, "/onboarding/strength-test/"],
"identity": [302, "/onboarding/training-history/"], "strength_test": 200, "row": {
"absolute_stop": false, "absolute_stop_reason": "", "activity_pattern": "", "adherence_rate": 0.0,
"age": 30, "age_band": "unknown", "assigned_therapist": null, "athlete_sport": "", "athlete_tier_active": false,
"athlete_tier_eligible": false, "biological_sex": "male", "biomechanics": "",
"competition_date": null, "compliance_proven": false, "contraindications_json": [],
"current_prescription_json": {}, "current_week": 0, "cycle_length_days": null,
"cycle_tracking_enabled": false, "daily_sitting_hours": 0, "data_consent": true,
"difficulty_tolerance": 5, "email": "g@example.com", "equipment_available_json": [],
"fitness_level_json": {}, "gate_test_completed": false, "gate_test_completed_at": null,
"goal_secondary": "", "goal_type": "general_strength", "goals": "general_fitness", "growth_stage": "unknown",
"height_cm": 175.0, "hormonal_contraceptive": false, "last_period_start": null,
"last_trained": "month", "lifestyle": "sedentary", "medical_conditions_json": [],
"medications_json": [], "menstrual_pain_level": "", "mind_muscle_glute": "",
"mind_muscle_vmo": "", "must_change_password": false, "name": "Gold Adult",
"nutrition_quality": "regular", "occupation": "", "phone": "9876543210",
"prescription_generated_at": null, "prescription_mode": "ai_auto", "program_end_date": null,
"program_start_date": null, "raw_test_data_json": {}, "red_flags_json": [],
"session_duration_minutes": 45, "sessions_per_week": 3, "sleep_quality": "good",
"sport_type": "", "status": "active", "stress_level": "moderate", "surgical_history_json": [],
"target_weeks": 12, "therapist_managed": false, "timeline": "no_rush",
"training_age_months": 6, "training_history": "beginner", "training_location": "home_none",
"training_types_json": ["gym"], "weight_kg": 70.0}}''')


def msgs(resp):
    # base_gamified.html does not render messages (pre-existing), so read storage.
    return [str(m) for m in get_messages(resp.wsgi_request)]


def identity_post(age, phone='9876543210'):
    return dict(name='Gold Adult', biological_sex='male', email='g@example.com',
                password='abc12345', confirm_password='abc12345', phone=phone,
                age=age, height_cm='175', weight_kg='70', consent_terms='on')


class TestOnboardingAge(TestCase):
    """Brief items 4-5: blank / bad age refused; the 18+ wall holds; 18-100 accepted (model range)."""

    def setUp(self):
        cache.clear()

    def post(self, age, ip):
        return self.client.post(IDENTITY, identity_post(age), REMOTE_ADDR=ip)

    def test_refused_inputs_make_no_row(self):
        cases = [('', 'Please enter your age in years.'),
                 ('   ', 'Please enter your age in years.'),
                 ('abc', 'Please enter your age in years.'),
                 ('25.5', 'Please enter your age in years.'),
                 ('0', 'Please enter your age in years.'),
                 ('101', 'Please enter your age in years.'),
                 ('120', 'Please enter your age in years.'),
                 ('121', 'Please enter your age in years.'),
                 ('17', 'You must be 18 or older to use VYAYAM.')]
        for i, (age, msg) in enumerate(cases):
            with self.subTest(age=age):
                resp = self.post(age, '10.2.0.%d' % i)
                self.assertEqual(resp.status_code, 200)
                self.assertIn(msg, msgs(resp))
                self.assertEqual(PatientProfile.objects.count(), 0)
                self.assertNotIn('patient_id', self.client.session)

    def test_missing_age_field_refused(self):
        data = identity_post('30')
        data.pop('age')
        resp = self.client.post(IDENTITY, data, REMOTE_ADDR='10.2.1.1')
        self.assertIn('Please enter your age in years.', msgs(resp))
        self.assertFalse(PatientProfile.objects.exists())

    def test_under_18_hits_consent_gate_and_logs_no_child_data(self):
        self.post('17', '10.2.1.2')
        row = AuditLog.objects.get(action='child_write')
        self.assertEqual(row.outcome, 'denied')
        self.assertIsNone(row.patient)
        self.assertEqual(row.detail, {'reason': 'no_consent', 'where': 'onboarding_identity',
                                      'consent_id': None})

    def test_accepted_edges(self):
        for i, age in enumerate(('18', '100')):
            with self.subTest(age=age):
                resp = self.client.post(IDENTITY, identity_post(age, phone='98765432%02d' % i),
                                        REMOTE_ADDR='10.2.2.%d' % i)
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(PatientProfile.objects.get(phone='98765432%02d' % i).age, int(age))
        self.assertFalse(AuditLog.objects.exists())


class TestAdultGolden(TestCase):
    """Brief item 7: adult onboarding steps, redirects and rows match 399fe7d4."""

    def test_adult_path_matches_golden(self):
        cache.clear()
        c = self.client
        out = {}
        r1 = c.post(IDENTITY, identity_post('30', phone='98765 43210'), REMOTE_ADDR='10.9.9.1')
        out['identity'] = [r1.status_code, r1.get('Location')]
        r2 = c.post('/onboarding/training-history/', dict(
            training_history='beginner', last_trained='month', training_types=['gym']))
        out['history'] = [r2.status_code, r2.get('Location')]
        out['strength_test'] = c.get(r2['Location']).status_code
        d = model_to_dict(PatientProfile.objects.get())
        for k in ('id', 'patient_id', 'password', 'data_consent_date', 'user'):
            d.pop(k, None)
        out['row'] = json.loads(json.dumps(d, default=str))
        out['counts'] = [PatientProfile.objects.count(), AuditLog.objects.count()]
        self.assertEqual(out, GOLDEN)


class TestOtherEntryPaths(TestCase):
    """Brief item 6: admin save and coach add refuse under-18 ages."""

    def admin_form_errors(self, patient, age):
        user = User.objects.create_superuser('adm%s' % age, 'a@example.com', 'pw123456')
        request = RequestFactory().get('/admin/')
        request.user = user
        model_admin = admin.site._registry[PatientProfile]
        form_cls = model_admin.get_form(request, patient)
        unbound = form_cls(instance=patient)
        data = {name: unbound[name].value() for name in unbound.fields}
        data = {k: (json.dumps(v) if isinstance(v, (list, dict)) else v)
                for k, v in data.items() if v is not None}
        data['age'] = str(age)
        return form_cls(data, instance=patient).errors

    def test_admin_save_at_17_refused(self):
        patient = make_patient('GC001')
        self.assertIn('age', self.admin_form_errors(patient, 17))
        self.assertNotIn('age', self.admin_form_errors(patient, 18))
        patient.refresh_from_db()
        self.assertEqual(patient.age, 30)

    def test_coach_add_at_17_refused(self):
        coach = make_therapist('91')
        self.client.force_login(coach.user)
        resp = self.client.post(reverse('coach_add_athlete'), data={
            'name': 'Young Athlete', 'season_phase': 'in_season', 'age': '17'})
        self.assertContains(resp, 'Athletes must be 18 or older.')
        self.assertFalse(PatientProfile.objects.filter(name='Young Athlete').exists())
        self.assertEqual(AuditLog.objects.get(action='child_write').detail['where'],
                         'coach_add_athlete')

    def test_coach_add_adult_unchanged(self):
        coach = make_therapist('92')
        self.client.force_login(coach.user)
        self.client.post(reverse('coach_add_athlete'), data={
            'name': 'Adult Athlete', 'season_phase': 'in_season', 'age': '19'})
        self.assertEqual(PatientProfile.objects.get(name='Adult Athlete').age, 19)


class TestGuardianConsent(TestCase):
    """Brief items 1-3: pending / withdrawn only, no child data, audited, no deletes."""

    def pending(self):
        return guardian.record_pending('98111 22233', GuardianConsent.TRAINING_LOG, 'v1')

    def test_status_is_pending_or_withdrawn_only(self):
        self.assertEqual(set(dict(GuardianConsent.STATUS_CHOICES)), {'pending', 'withdrawn'})
        c = self.pending()
        self.assertEqual(c.status, 'pending')
        for bad in ('verified', 'valid', 'granted'):
            c.status = bad
            with self.assertRaises(ValidationError):
                c.save()
        self.assertEqual(GuardianConsent.objects.get().status, 'pending')

    def test_stores_no_child_data(self):
        names = {f.name for f in GuardianConsent._meta.get_fields()}
        self.assertEqual(names, {'id', 'guardian_contact', 'scope', 'version', 'status',
                                 'granted_at', 'withdrawn_at', 'created_at', 'updated_at',
                                 'notice_routes'})
        self.assertEqual({f.name for f in GuardianNoticeRoute._meta.get_fields()},
                         {'id', 'consent', 'contact', 'created_at'})

    def test_writes_are_audited(self):
        c = self.pending()
        self.assertEqual(c.guardian_contact, '9811122233')
        r = guardian.add_notice_route(c, 'parent@example.com')
        self.assertEqual(r.contact, 'parent@example.com')
        self.assertTrue(guardian.withdraw(c))
        rows = list(AuditLog.objects.order_by('id').values_list('action', 'outcome'))
        self.assertEqual(rows, [('guardian_consent_create', 'allowed'),
                                ('guardian_route_create', 'allowed'),
                                ('guardian_consent_withdraw', 'allowed')])
        self.assertTrue(all(a.patient_id is None for a in AuditLog.objects.all()))

    def test_bad_inputs_refused(self):
        self.assertIsNone(guardian.record_pending('123', GuardianConsent.TRAINING_LOG, 'v1'))
        self.assertIsNone(guardian.record_pending('a@b', GuardianConsent.TRAINING_LOG, 'v1'))
        self.assertIsNone(guardian.record_pending('9811122233', 'camera', 'v1'))  # E-G2
        self.assertIsNone(guardian.record_pending('9811122233', GuardianConsent.TRAINING_LOG, ''))
        self.assertFalse(GuardianConsent.objects.exists())
        self.assertEqual(AuditLog.objects.filter(outcome='denied').count(), 4)

    def test_withdrawal_blocks_new_writes_and_deletes_nothing(self):
        c = self.pending()
        guardian.add_notice_route(c, '9811122244')
        self.assertTrue(guardian.withdraw(c))
        self.assertIsNone(guardian.add_notice_route(c, '9811122255'))
        self.assertFalse(guardian.withdraw(c))
        self.assertEqual(GuardianConsent.objects.count(), 1)
        self.assertEqual(GuardianNoticeRoute.objects.count(), 1)
        c.refresh_from_db()
        self.assertEqual(c.status, 'withdrawn')
        self.assertIsNotNone(c.withdrawn_at)
        c.status = 'pending'
        with self.assertRaises(ValidationError):
            c.save()
        self.assertFalse(guardian.child_write_allowed(c))
        self.assertEqual(AuditLog.objects.filter(action='child_write').last().detail['reason'],
                         'withdrawn')

    def test_gate_fails_closed_for_every_state(self):
        c = self.pending()
        self.assertFalse(guardian.child_write_allowed(None))
        self.assertFalse(guardian.child_write_allowed(c))
        self.assertFalse(guardian.child_write_allowed(c, scope='camera'))
        reasons = list(AuditLog.objects.filter(action='child_write').order_by('id')
                       .values_list('detail__reason', flat=True))
        self.assertEqual(reasons, ['no_consent', 'identity_unverified', 'tracking_blocked'])

    def test_admin_is_read_only(self):
        for model in (GuardianConsent, GuardianNoticeRoute):
            ma = admin.site._registry[model]
            self.assertFalse(ma.has_add_permission(None))
            self.assertFalse(ma.has_change_permission(None))
            self.assertFalse(ma.has_delete_permission(None))


@override_settings(RTP_ENABLED=True)
class TestReferralMinorRefusalKept(TestCase):
    """Brief item 8 / round2 #4: referral.py still refuses a minor after step 2,
    even with a pending consent on file (no consent can be valid)."""

    def test_minor_referral_still_refused(self):
        therapist = make_therapist('93')
        minor = make_patient('GC017', age=17, therapist=therapist)
        doctor = make_doctor('GC')
        guardian.record_pending('9811122266', GuardianConsent.TRAINING_LOG, 'v1')
        self.assertIsNone(referral.create(minor, doctor, 'E-O2', 'urgent'))
        self.assertEqual(AuditLog.objects.filter(action='referral_create').get().detail['reason'],
                         'minor_needs_consent')


class TestMigrationOnExistingData(TransactionTestCase):
    """round2 #7: 0032 applies over existing patients, doctors and referrals and
    keeps them intact; it adds two empty tables."""
    before = [('strength_app', '0031_rtp_doctor_referral')]
    after = [('strength_app', '0032_rtp_guardian_consent')]

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_existing_rows_survive(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        user = old.get_model('auth', 'User').objects.create(username='legacy2')
        patient = old.get_model('strength_app', 'PatientProfile').objects.create(
            patient_id='LEG002', name='Legacy', phone='9600000002', age=40,
            goals='x', training_history='beginner', user_id=user.pk)
        doc_user = old.get_model('auth', 'User').objects.create(username='legacydoc')
        doc = old.get_model('strength_app', 'DoctorProfile').objects.create(
            user_id=doc_user.pk, name='Doc', registration_number='REG-L2')
        old.get_model('strength_app', 'ReferralRecord').objects.create(
            patient_id=patient.pk, doctor_id=doc.pk, rule_id='E-O2', urgency='urgent',
            created_by_role='system')

        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(self.after)
        new = executor.loader.project_state(self.after).apps
        p = new.get_model('strength_app', 'PatientProfile').objects.get(patient_id='LEG002')
        self.assertEqual((p.name, p.age, p.user_id), ('Legacy', 40, user.pk))
        self.assertEqual(new.get_model('strength_app', 'ReferralRecord').objects.count(), 1)
        self.assertEqual(new.get_model('strength_app', 'GuardianConsent').objects.count(), 0)
        self.assertEqual(new.get_model('strength_app', 'GuardianNoticeRoute').objects.count(), 0)