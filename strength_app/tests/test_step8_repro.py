"""Step 8 repro. Run on 2dab523, where each test fails. Imports nothing new.

- a supervising (non-treating) therapist lifts a feedback hold
- the treating therapist lifts with no s1_13 release fields
- the stage moves while a hold is open
- a gate passes while held when RTP is off
- an athlete on a therapist plan unticks the injury and goes green
"""
from django.test import TestCase, override_settings

from strength_app import safety_arbiter as sa
from strength_app.models import CoachPatientLink, PatientProfile
from strength_app.rtp import availability as av
from strength_app.rtp import checkpoints
from strength_app.rtp.models import CoachTherapistLink, HoldRecord
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient
from strength_app.tests.test_step6a_red_holds import post


class _Repro:
    def setUp(self):
        self.th = make_therapist('8R' + self.tag)
        self.p = make_patient('8RP' + self.tag, assigned_therapist=self.th)

    def hold(self):
        av.place_hold(self.p, role=av.SYSTEM, reason='session_feedback',
                      kind=HoldRecord.FEEDBACK, rule_id='S9')

    def test_repro_supervising_therapist_cannot_lift(self):
        coach = make_therapist('8C' + self.tag)
        other = make_therapist('8O' + self.tag)
        CoachPatientLink.objects.create(coach=coach, patient=self.p, is_active=True)
        CoachTherapistLink.objects.create(coach=coach, therapist=other)
        self.hold()
        self.assertFalse(av.lift_hold(self.p, actor=other))

    def test_repro_lift_needs_release_fields(self):
        self.hold()
        self.assertFalse(av.lift_hold(self.p, actor=self.th))

    def test_repro_stage_frozen_while_held(self):
        self.hold()
        self.assertFalse(av.set_stage(self.p, 2, actor=self.th))

    @override_settings(RTP_ENABLED=False)
    def test_repro_gate_frozen_while_held_rtp_off(self):
        point = checkpoints.open_checkpoint(self.p, actor=self.th, stage_number=1)
        self.hold()
        self.assertFalse(checkpoints.pass_gate(point, actor=self.th))

    def test_repro_untick_on_plan_does_not_go_green(self):
        q = make_patient('8RG' + self.tag, red_flags_json=['knee_pain_patellofemoral'])
        make_link(q, '8rg' + self.tag)
        login(self.client, q)
        post(self.client, red_flags=[])
        q.refresh_from_db()
        self.assertNotEqual(sa.decide(PatientProfile.objects.get(pk=q.pk))['lane'], sa.GREEN)


@override_settings(RTP_ENABLED=False)
class TestRepro8RtpOff(_Repro, TestCase):
    tag = 'F'


@override_settings(RTP_ENABLED=True)
class TestRepro8RtpOn(_Repro, TestCase):
    tag = 'N'
