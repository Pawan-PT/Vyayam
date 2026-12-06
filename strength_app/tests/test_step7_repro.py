"""Step 7 repro. Run on c98c92d, where every test fails: the check asks no
heart questions, so a heart "yes" opens no heart hold, and the onboarding
heart keys open kind red. Imports nothing new. REPRO_HEART mirrors
red_triggers.HEART_QUESTIONS (checked equal in test_step7_heart).
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app.rtp.models import HoldRecord
from strength_app.tests.test_step3a_back_lane import login, make_patient

REPRO_HEART = [('heart_exercise_signs', 'E-H1'), ('heart_unexplained_faint', 'E-H1'),
               ('heart_palpitations', 'E-H1'), ('heart_family_under50', 'E-H1'),
               ('heart_inherited', 'E-H1'), ('heart_faint_during', 'E-H2'),
               ('heart_faint_after', 'E-H3'), ('heart_last_session', 'E-H4'),
               ('heart_fever_today', 'E-H5'), ('heart_family', 'E-H6'),
               ('heart_muscle_family', 'E-H6'), ('heart_muscle_self', 'E-H6'),
               ('heart_lung_told', 'E-A5'), ('heart_after_illness', 's4_10')]


class _Repro:
    def test_repro_heart_yes_opens_heart_hold(self):
        from strength_app.red_triggers import question_keys
        for key, rule in REPRO_HEART:
            with self.subTest(key=key):
                p = make_patient(('7R%s%s' % (self.tag, key.replace('heart_', '').replace('_', '')))[:20])
                login(self.client, p)
                data = {k: 'no' for k in question_keys()}
                data[key] = 'yes'
                self.client.post(reverse('presession_check'), data=data)
                self.assertTrue(HoldRecord.objects.filter(
                    patient=p, kind='heart', rule_id=rule, closed_at__isnull=True).exists())

    def test_repro_onboarding_heart_key_is_heart_kind(self):
        p = make_patient('7RK' + self.tag)
        login(self.client, p)
        self.client.post(reverse('onboarding_red_flags'), data={
            'absolute_stop_conditions': ['chest_pain_exertion'], 'surgical_history': '',
            'medications': ''})
        self.assertEqual(HoldRecord.objects.get(patient=p).kind, 'heart')


@override_settings(RTP_ENABLED=False)
class TestRepro7RtpOff(_Repro, TestCase):
    tag = 'F'


@override_settings(RTP_ENABLED=True)
class TestRepro7RtpOn(_Repro, TestCase):
    tag = 'N'
