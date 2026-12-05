"""Build step 2 fix 1: step2_review.md F1-F4.

Rule on every path: an age that is blank, not a whole number, under 18 or out of
range is refused with a message and saves nothing. No default age is ever saved.
F4: GuardianConsent status is closed in the database, not only in save().
"""
from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from strength_app.models import PatientProfile
from strength_app.rtp import guardian
from strength_app.rtp.models import AuditLog, GuardianConsent
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.validation import parse_age
from therapist_app.models import Therapist, TherapistPatientLink

BAD = ['', '   ', 'abc', '25.5', '0', '-5']
MINOR = ['17']
OVER_100 = ['101', '120', '121', '150']


def msgs(resp):
    return [str(m) for m in get_messages(resp.wsgi_request)]


class TestParseAge(TestCase):
    def test_cases(self):
        for v in BAD + [None, '121']:
            with self.subTest(v=v):
                self.assertEqual(parse_age(v, 120), (None, 'bad'))
        self.assertEqual(parse_age('17', 120), (None, 'minor'))
        self.assertEqual(parse_age(' 18 ', 120), (18, None))
        self.assertEqual(parse_age('120', 120), (120, None))
        self.assertEqual(parse_age('101', 100), (None, 'bad'))
        self.assertEqual(parse_age(30, 100), (30, None))


class TherapistBase(TestCase):
    def setUp(self):
        user = User.objects.create_user('fix1th', password='pw123456')
        self.th = Therapist.objects.create(user=user, full_name='Dr Fix')
        self.client.force_login(user)

    def invite(self, age, n=0):
        return self.client.post(reverse('therapist_invite_patient'), {
            'name': 'Pat %d' % n, 'phone': '97000000%02d' % n, 'age': age})

    def accept(self, link):
        return self.client.post(reverse('therapist_simulate_accept', args=[link.id]))


class TestF1TherapistInviteAccept(TherapistBase):
    def test_invite_refuses_bad_minor_and_over_100(self):
        for i, age in enumerate(BAD + MINOR + OVER_100):
            with self.subTest(age=age):
                resp = self.invite(age, i)
                self.assertEqual(resp.status_code, 302)
                want = ("Patients must be 18 or older." if age in MINOR
                        else "Please enter the patient's age in years (18-100).")
                self.assertIn(want, msgs(resp))
                self.assertFalse(TherapistPatientLink.objects.exists())
                self.assertFalse(User.objects.filter(username__startswith='phone_').exists())

    def test_invite_accept_adult_edges(self):
        for i, age in enumerate(('18', '100')):
            self.invite(age, 50 + i)
            link = TherapistPatientLink.objects.get(full_name='Pat %d' % (50 + i))
            self.assertEqual(link.age, int(age))
            self.accept(link)
            self.assertEqual(PatientProfile.objects.get(user_id=link.patient_id).age, int(age))

    def test_accept_refuses_minor_or_missing_age(self):
        for i, age in enumerate((17, None, 13, 150)):
            with self.subTest(age=age):
                u = User.objects.create_user('legacy%d' % i)
                link = TherapistPatientLink.objects.create(
                    therapist=self.th, patient=u, full_name='Legacy', age=age, phone='96000000%02d' % i)
                resp = self.accept(link)
                self.assertTrue(any('not activated' in m for m in msgs(resp)))
                link.refresh_from_db()
                self.assertEqual(link.status, 'pending')
                self.assertFalse(PatientProfile.objects.filter(user_id=u.id).exists())
        self.assertTrue(AuditLog.objects.filter(action='child_write',
                                                detail__where='therapist_accept').exists())


class TestF2TherapistSaveOnboarding(TherapistBase):
    def setUp(self):
        super().setUp()
        self.invite('30', 70)
        self.link = TherapistPatientLink.objects.get()
        self.accept(self.link)
        self.pp = PatientProfile.objects.get(user_id=self.link.patient_id)

    def save(self, age):
        return self.client.post(reverse('therapist_save_onboarding', args=[self.link.id]),
                                {'full_name': 'Changed Name', 'age': age, 'goals': 'changed'})

    def test_refused_ages_save_nothing(self):
        for age in BAD + ['13'] + MINOR + OVER_100:
            with self.subTest(age=age):
                resp = self.save(age)
                self.assertEqual(resp.status_code, 302)
                self.assertTrue(msgs(resp))
                self.link.refresh_from_db()
                self.pp.refresh_from_db()
                self.assertEqual((self.link.age, self.link.full_name), (30, 'Pat 70'))
                self.assertEqual(self.pp.age, 30)
                self.assertNotEqual(self.pp.goals, 'changed')

    def test_adult_edit_saved(self):
        for age in ('18', '100'):
            self.save(age)
            self.link.refresh_from_db()
            self.pp.refresh_from_db()
            self.assertEqual((self.link.age, self.pp.age), (int(age), int(age)))


class TestF3CoachAdd(TestCase):
    def setUp(self):
        self.coach = make_therapist('95')
        self.client.force_login(self.coach.user)

    def add(self, age, name):
        return self.client.post(reverse('coach_add_athlete'), data={
            'name': name, 'season_phase': 'in_season', 'age': age})

    def test_refused_ages_save_nothing(self):
        for i, age in enumerate(BAD + MINOR + OVER_100):
            with self.subTest(age=age):
                resp = self.add(age, 'Ath %d' % i)
                want = ('Athletes must be 18 or older.' if age in MINOR
                        else "Please enter the athlete's age in years (18-100).")
                self.assertContains(resp, want.replace("'", '&#x27;'))
                self.assertFalse(PatientProfile.objects.filter(name='Ath %d' % i).exists())

    def test_missing_age_field_refused(self):
        self.client.post(reverse('coach_add_athlete'), data={
            'name': 'No Age', 'season_phase': 'in_season'})
        self.assertFalse(PatientProfile.objects.filter(name='No Age').exists())

    def test_adult_edges_saved(self):
        for age in ('18', '100'):
            self.add(age, 'Edge ' + age)
            self.assertEqual(PatientProfile.objects.get(name='Edge ' + age).age, int(age))


class TestF4ConsentStatusInDatabase(TestCase):
    def pending(self):
        return guardian.record_pending('9811122233', GuardianConsent.TRAINING_LOG, 'v1')

    def assert_db_refuses(self, fn):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                fn()

    def test_update_to_verified_refused(self):
        c = self.pending()
        self.assert_db_refuses(lambda: GuardianConsent.objects.filter(pk=c.pk).update(status='verified'))
        self.assertEqual(GuardianConsent.objects.get().status, 'pending')

    def test_bulk_create_granted_refused(self):
        self.assert_db_refuses(lambda: GuardianConsent.objects.bulk_create([GuardianConsent(
            guardian_contact='9811122233', scope='training_log', version='v1',
            status='granted', granted_at=timezone.now())]))
        self.assertFalse(GuardianConsent.objects.exists())

    def test_bulk_update_reopen_refused(self):
        c = self.pending()
        guardian.withdraw(c)
        c.refresh_from_db()
        c.status = 'valid'
        self.assert_db_refuses(lambda: GuardianConsent.objects.bulk_update([c], ['status']))
        c.status = 'pending'  # reopen keeps withdrawn_at: refused too
        self.assert_db_refuses(lambda: GuardianConsent.objects.bulk_update([c], ['status']))
        self.assertEqual(GuardianConsent.objects.get().status, 'withdrawn')
