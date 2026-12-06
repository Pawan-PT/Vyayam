"""Build step 6a repro (round5_review #5, #6, #7, #12). Written first and run
on 3a648e3, where each test fails. Each passes after step 6a.

- an untick of an absolute stop gives green (self-clear)
- a therapist lifts the hold an absolute stop placed
- the stop text shows a diagnosis word from the stored option label
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import safety_arbiter as sa
from strength_app.rtp import availability as av
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.tests.test_step3a_back_lane import login, make_patient

DIAGNOSIS_WORDS = ('heart attack', 'epilepsy', 'fracture', 'cancer', 'pregnan',
                   'hypertension', 'blood pressure', 'cardiac', 'surgery', 'seizure')


class ReproBase:
    def setUp(self):
        self.therapist = make_therapist('6R' + self.tag)
        self.p = make_patient('6AR' + self.tag, assigned_therapist=self.therapist)
        login(self.client, self.p)

    def post(self, **data):
        base = {'surgical_history': '', 'medications': ''}
        base.update(data)
        return self.client.post(reverse('onboarding_red_flags'), data=base)


class _Repro(ReproBase):
    def test_repro_self_clear_is_not_green(self):
        self.post(absolute_stop_conditions=['acute_fracture'])
        self.post(confirm_stop_clear='1')
        self.p.refresh_from_db()
        self.assertEqual(sa.decide(self.p)['lane'], sa.RED)

    def test_repro_therapist_cannot_lift_red_hold(self):
        self.post(absolute_stop_conditions=['acute_fracture'])
        self.p.refresh_from_db()
        self.assertFalse(av.lift_hold(self.p, actor=self.therapist))
        self.post(confirm_stop_clear='1')
        self.p.refresh_from_db()
        self.assertEqual(sa.decide(self.p)['lane'], sa.RED)

    def test_repro_stop_text_names_no_diagnosis(self):
        self.post(absolute_stop_conditions=['recent_cardiac_event', 'active_cancer_treatment'])
        self.p.refresh_from_db()
        text = sa.decide(self.p)['text'].lower()
        page = self.client.get(reverse('v1_session_overview')).content.decode().lower()
        card = self.post(absolute_stop_conditions=['recent_cardiac_event']).content.decode()
        card = card.lower().split('absolute stop card', 1)[-1].split('normal health screen', 1)[0]
        for word in DIAGNOSIS_WORDS:
            self.assertNotIn(word, text, word)
            self.assertNotIn(word, card, word)
            self.assertNotIn(word, page.split('training paused', 1)[-1], word)


@override_settings(RTP_ENABLED=False)
class TestReproRtpOff(_Repro, TestCase):
    tag = 'F'


@override_settings(RTP_ENABLED=True)
class TestReproRtpOn(_Repro, TestCase):
    tag = 'N'
