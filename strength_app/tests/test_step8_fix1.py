"""Build step 8 fix 1 (review F1-F4 and item 5).

F1: the treating clinician is only the therapist who owns the published plan
    on the active link; None in every other case (no assigned-therapist fallback).
F2: lift_hold needs the hold's recorded owner AND the treating clinician now
    (owner ruling, reading b). Else fail closed.
F3: no clearance wording in any stop-page footer on the hold or back lane.
F4: a therapist who is also a doctor is refused on every owner path.
5:  time since injury comes from the current (newest open) episode.
Behaviour classes run with RTP_ENABLED off and on.
"""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from strength_app import safety_arbiter as sa
from strength_app.models import DoctorProfile, PatientProfile, TherapistProfile
from strength_app.rtp import availability as av
from strength_app.rtp import checkpoints, clearance, return_lane
from strength_app.rtp.models import (
    AuditLog, AvailabilityStatus, Checkpoint, ClearanceRecord, HoldRecord, InjuryEpisode,
    Notification, ReturnCriterion, ReturnEscalation,
)
from strength_app.templatetags.return_lane_tags import (
    DOCTOR_TEXT, GREEN_TEXT, THERAPIST_DECIDES_TEXT,
)
from strength_app.tests.test_rtp_doctor_referral import make_doctor
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient
from strength_app.tests.test_step6a_red_holds import DIAGNOSIS_WORDS, _pid, denials
from strength_app.tests.test_step8_return_lane import feedback_hold, full_release, returning

RESULTS_TEXT = 'Results sent to your clinician.'
FOOTER_NO_WORDS = ('clear', 'resume', 'fit', 'release', 'physiotherapist or gp')


def archive(patient):
    """The athlete's therapist link ends (former therapist)."""
    from therapist_app.models import TherapistPatientLink
    TherapistPatientLink.objects.filter(patient=patient.user).update(status='archived')


def assigned_no_plan(tag):
    """A back-lane athlete with an assigned therapist and no plan at all."""
    t = make_therapist(_pid('as' + tag)[-5:])
    p = make_patient(_pid('N' + tag), red_flags_json=['knee_pain_patellofemoral'])
    PatientProfile.objects.filter(pk=p.pk).update(assigned_therapist=t)
    p.refresh_from_db()
    return p, t


def former_after_archive(tag):
    """The plan therapist (also the assigned therapist) after the link is archived.
    A criterion and a checkpoint were made while they owned the plan."""
    p, a = returning('FA' + tag)
    crit = return_lane.enter_criterion(p, 'knee', 'Hop test symmetric', actor=a)
    assert crit is not None
    archive(p)
    return p, a, crit


def denied(p, action, actor):
    return AuditLog.objects.filter(patient=p, action=action, outcome='denied',
                                   actor_user_id=actor.user_id).exists()


class _NonOwner:
    """F1 repros (a) assigned therapist with no plan, (b) former therapist."""

    def _actors(self):
        p1, t1 = assigned_no_plan('1')
        c1 = ReturnCriterion.objects.create(patient=p1, region='knee', criterion='Hop', entered_by=t1)
        p2, t2, c2 = former_after_archive('2')
        return [('assigned_no_plan', p1, t1, c1), ('former_archived', p2, t2, c2)]

    def test_treating_clinician_is_none(self):
        for name, p, t, _c in self._actors():
            with self.subTest(case=name):
                self.assertIsNone(av.treating_clinician(p))
                self.assertFalse(av.is_owner(t, p))

    def test_every_owner_action_refused_and_audited(self):
        for name, p, t, crit in self._actors():
            with self.subTest(case=name):
                self.assertIsNone(return_lane.enter_criterion(p, 'knee', 'No pain on stairs', actor=t))
                self.assertEqual(len(denials(p, 'return_criterion', 'owner_only')), 1)
                self.assertFalse(return_lane.log_met(crit, actor=t))
                self.assertEqual(len(denials(p, 'return_criterion_met', 'owner_only')), 1)
                self.assertFalse(av.set_stage(p, 2, actor=t))
                self.assertEqual(len(denials(p, 'set_stage', 'owner_only')), 1)
                self.assertFalse(av.set_base_status(p, 'available', actor=t))
                self.assertTrue(AuditLog.objects.filter(patient=p, action='set_status',
                                                        outcome='denied').exists())
                point = Checkpoint.objects.create(patient=p, stage_number=2, opened_by=t)
                self.assertFalse(checkpoints.pass_gate(point, actor=t))
                self.assertEqual(len(denials(p, 'pass_gate', 'owner_only')), 1)
                self.assertIsNone(clearance.decide(p, ClearanceRecord.APPROVED, actor=t))
                self.assertEqual(len(denials(p, 'clearance_decision', 'owner_only')), 1)
                row = AvailabilityStatus.objects.filter(patient=p).first()
                self.assertIsNone(row.stage_number if row else None)
                point.refresh_from_db()
                self.assertIsNone(point.passed_at)
                self.assertEqual(ClearanceRecord.active_for(p).count(), 0)
                self.assertEqual(ReturnCriterion.objects.filter(patient=p, met_at__isnull=False).count(), 0)

    def test_results_go_to_no_one(self):
        for name, p, _t, _crit in self._actors():
            with self.subTest(case=name):
                ReturnCriterion.objects.filter(patient=p).update(met_at=timezone.now())
                self.assertIsNone(return_lane.evaluate(p, 'knee'))
                self.assertFalse(ReturnEscalation.objects.filter(patient=p).exists())
                self.assertFalse(Notification.objects.filter(
                    patient=p, kind=Notification.RETURN_RESULTS).exists())
                self.assertEqual(len(denials(p, 'return_results_sent', 'no_treating_clinician')), 1)

    def test_lift_hold_refused_and_hold_stays(self):
        p1, t1 = assigned_no_plan('L1')
        feedback_hold(p1)  # no treating clinician: the record has no owner
        p2, a = returning('FL2')
        feedback_hold(p2)  # owned by A while A owned the plan
        archive(p2)
        for name, p, t, reason in (('assigned_no_plan', p1, t1, 'owner_unknown'),
                                   ('former_archived', p2, a, 'not_treating_now')):
            with self.subTest(case=name):
                self.assertFalse(av.lift_hold(p, actor=t, release=full_release(t)))
                self.assertEqual(len(denials(p, 'lift_hold', reason)), 1)
                self.assertTrue(AvailabilityStatus.objects.get(patient=p).medical_hold)
                self.assertTrue(HoldRecord.objects.filter(patient=p, closed_at__isnull=True).exists())


@override_settings(RTP_ENABLED=False)
class TestF1NonOwnerRtpOff(_NonOwner, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestF1NonOwnerRtpOn(_NonOwner, TestCase):
    pass


class _Handover:
    def test_hold_placed_under_a_then_plan_moves_to_b(self):
        p, a = returning('HA')
        feedback_hold(p)
        self.assertEqual(HoldRecord.objects.get(patient=p).owner_id, a.pk)
        archive(p)
        link_b, _rx = make_link(p, _pid('hb'))
        b = TherapistProfile.objects.create(
            user=link_b.therapist.user, therapist_id=_pid('HB')[:20], name='B',
            license_number='REG-' + _pid('b'), specialization='PT',
            email=_pid('b') + '@example.com', phone='96' + _pid('6').zfill(8)[-8:])
        PatientProfile.objects.filter(pk=p.pk).update(assigned_therapist=b)
        p.refresh_from_db()
        self.assertEqual(av.treating_clinician(p).pk, b.pk)
        self.assertFalse(av.lift_hold(p, actor=a, release=full_release(a)))
        self.assertFalse(av.lift_hold(p, actor=b, release=full_release(b)))
        self.assertEqual(len(denials(p, 'lift_hold', 'not_treating_now')), 1)
        self.assertEqual(len(denials(p, 'lift_hold', 'not_hold_owner')), 1)
        self.assertTrue(denied(p, 'lift_hold', a) and denied(p, 'lift_hold', b))
        self.assertTrue(AvailabilityStatus.objects.get(patient=p).medical_hold)
        self.assertIsNone(HoldRecord.objects.get(patient=p).closed_at)
        self.assertEqual(sa.decide(p)['lane'], sa.HOLD)


    def test_plan_owner_not_assigned_lifts_and_is_audited(self):
        # The owner by plan need not be the assigned therapist (no role on record):
        # the allowed lift and stage writes still log, with an empty role.
        p, a = returning('NA')
        PatientProfile.objects.filter(pk=p.pk).update(assigned_therapist=None)
        p.refresh_from_db()
        feedback_hold(p)
        self.assertTrue(av.lift_hold(p, actor=a, release=full_release(a)))
        self.assertTrue(av.set_stage(p, 2, actor=a))
        self.assertEqual(AuditLog.objects.filter(patient=p, action__in=('lift_hold', 'set_stage'),
                                                 outcome='allowed').count(), 2)


@override_settings(RTP_ENABLED=False)
class TestF2HandoverRtpOff(_Handover, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestF2HandoverRtpOn(_Handover, TestCase):
    pass


class _TherapistDoctor:
    """F4: a therapist who is also a doctor owns the published plan and is still
    refused on every owner path (is_owner checks is_doctor; mutant Z2)."""

    def test_refused_on_every_owner_path(self):
        p, t = returning('TD')
        doc = make_doctor(_pid('td'))
        # DoctorProfile.clean() refuses a user who is a therapist; move the row.
        DoctorProfile.objects.filter(pk=doc.pk).update(user_id=t.user_id)
        self.assertTrue(av.is_doctor(t))
        self.assertFalse(av.is_owner(t, p))
        crit = ReturnCriterion.objects.create(patient=p, region='knee', criterion='Hop', entered_by=t)
        point = Checkpoint.objects.create(patient=p, stage_number=2, opened_by=t)
        self.assertIsNone(return_lane.enter_criterion(p, 'knee', 'x', actor=t))
        self.assertFalse(return_lane.log_met(crit, actor=t))
        self.assertFalse(av.set_stage(p, 2, actor=t))
        self.assertFalse(av.set_base_status(p, 'available', actor=t))
        self.assertFalse(checkpoints.pass_gate(point, actor=t))
        self.assertIsNone(clearance.decide(p, ClearanceRecord.APPROVED, actor=t))
        for action in ('return_criterion', 'return_criterion_met', 'set_stage', 'set_status',
                       'pass_gate', 'clearance_decision'):
            self.assertTrue(denied(p, action, t), action)
        feedback_hold(p)
        self.assertFalse(av.lift_hold(p, actor=t, release=full_release(t)))
        self.assertTrue(denied(p, 'lift_hold', t))
        self.assertTrue(AvailabilityStatus.objects.get(patient=p).medical_hold)
        self.assertIsNone(AvailabilityStatus.objects.get(patient=p).stage_number)
        self.assertEqual(ClearanceRecord.active_for(p).count(), 0)
        crit.refresh_from_db()
        self.assertIsNone(crit.met_at)


@override_settings(RTP_ENABLED=False)
class TestF4TherapistDoctorRtpOff(_TherapistDoctor, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestF4TherapistDoctorRtpOn(_TherapistDoctor, TestCase):
    pass


class _Footer:
    """F3: every v1_stopped footer, every lane."""

    def footer(self, body):
        return body.split('opacity-70 mb-6', 1)[1].split('</p>', 1)[0]

    def users(self):
        held_plan, _ = returning('Y1')
        feedback_hold(held_plan)
        held_stage, o2 = returning('Y2')
        av.set_stage(held_stage, 2, actor=o2)
        feedback_hold(held_stage)
        held_bare = make_patient(_pid('Y3'))
        av.place_hold(held_bare, role=av.SYSTEM, reason='x')
        back_bare = make_patient(_pid('Y4'), red_flags_json=['knee_pain_patellofemoral'])
        on_plan, _ = returning('Y5')
        sent, o6 = returning('Y6')
        crit = return_lane.enter_criterion(sent, 'knee', 'Hop test symmetric', actor=o6)
        return_lane.log_met(crit, actor=o6)
        assert ReturnEscalation.active(sent, ReturnEscalation.RESULTS_SENT).exists()
        red = make_patient(_pid('Y7'))
        av.place_red_hold(red, 'x', rule_id='E-O2')
        doctor = make_patient(_pid('Y8'), red_flags_json=['osteoporosis'])
        green = make_patient(_pid('Y9'))
        return [('held_on_plan', held_plan, THERAPIST_DECIDES_TEXT),
                ('held_at_stage', held_stage, THERAPIST_DECIDES_TEXT),
                ('held_no_plan', held_bare, THERAPIST_DECIDES_TEXT),
                ('back_no_plan', back_bare, THERAPIST_DECIDES_TEXT),
                ('back_on_plan', on_plan, THERAPIST_DECIDES_TEXT),
                ('results_sent', sent, RESULTS_TEXT),
                ('red', red, DOCTOR_TEXT),
                ('doctor_lane', doctor, DOCTOR_TEXT),
                ('green', green, GREEN_TEXT)]

    def pages(self, client):
        yield 'session_overview', client.get(reverse('v1_session_overview'))
        yield 'dashboard', client.get(reverse('v1_dashboard'))
        yield 'pain_stop', client.get(reverse('v1_pain_stop'))
        yield 'exercise', client.get(reverse('exercise_execute', args=['full_squats']))
        yield 'prescription_post', client.post(reverse('prescription'))

    def test_every_footer_for_every_lane(self):
        for name, p, expected in self.users():
            seen = 0
            for page, r in self.pages_for(p):
                if r.status_code != 200 or 'strength_app/v1_stopped.html' not in [
                        t.name for t in r.templates] or b'opacity-70 mb-6' not in r.content:
                    continue
                if name == 'green' and page != 'pain_stop':
                    continue
                seen += 1
                with self.subTest(user=name, page=page):
                    foot = self.footer(r.content.decode())
                    self.assertIn(expected, foot)
                    if name == 'green':
                        continue  # no stop lane: the old line stays (6a fix 1 test)
                    low = foot.lower()
                    for word in FOOTER_NO_WORDS + tuple(DIAGNOSIS_WORDS):
                        self.assertNotIn(word, low, word)
            with self.subTest(user=name):
                self.assertGreaterEqual(seen, 1)

    def pages_for(self, p):
        login(self.client, p)
        return list(self.pages(self.client))


@override_settings(RTP_ENABLED=False)
class TestF3FooterRtpOff(_Footer, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestF3FooterRtpOn(_Footer, TestCase):
    pass


class _Episode:
    def test_time_since_injury_uses_the_newest_open_episode(self):
        p, owner = returning('EP')
        old = InjuryEpisode.objects.create(patient=p)
        new = InjuryEpisode.objects.create(patient=p)
        closed = InjuryEpisode.objects.create(patient=p)
        now = timezone.now()
        InjuryEpisode.objects.filter(pk=old.pk).update(opened_at=now - timedelta(days=100))
        InjuryEpisode.objects.filter(pk=new.pk).update(opened_at=now - timedelta(days=10))
        InjuryEpisode.objects.filter(pk=closed.pk).update(opened_at=now - timedelta(days=3),
                                                          closed_at=now - timedelta(days=1))
        crit = return_lane.enter_criterion(p, 'knee', 'Hop test symmetric', actor=owner)
        self.assertTrue(return_lane.log_met(crit, actor=owner))
        esc = ReturnEscalation.active(p, ReturnEscalation.RESULTS_SENT).get()
        self.assertEqual(esc.payload['time_since_injury_days'], 10)


@override_settings(RTP_ENABLED=False)
class TestItem5EpisodeRtpOff(_Episode, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestItem5EpisodeRtpOn(_Episode, TestCase):
    pass
