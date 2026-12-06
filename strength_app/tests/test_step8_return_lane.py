"""Build step 8: the therapist return lane and the stage freeze while held
(rules_A s1_13, s4_15, s4_17, s5_24, s5_26; rules_E E-O7; round5_review #10).
Behaviour classes run with RTP_ENABLED off and on.
"""
import inspect
import re
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from strength_app import back_lane as bl
from strength_app import safety_arbiter as sa
from strength_app import v1_data_collector
from strength_app.models import CoachPatientLink, PatientProfile, TherapistProfile
from strength_app.rtp import availability as av
from strength_app.rtp import checkpoints, clearance, return_lane
from strength_app.rtp.models import (
    AuditLog, AvailabilityStatus, ClearanceRecord, CoachTherapistLink, HoldRecord,
    Notification, ReturnCriterion, ReturnEscalation,
)
from strength_app.tests.test_rtp_doctor_referral import make_doctor
from strength_app.tests.test_rtp_tier1 import make_therapist
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient
from strength_app.tests.test_step6a_red_holds import _pid, denials, post

CLEARANCE_WORDS = ('clear', 'cleared', 'clearance', 'fit to', 'return to play', 'resume',
                   'approved', 'released')


def full_release(therapist, **over):
    """A release record with every A s1_13 field, from this clinician."""
    rel = {'registration_id': therapist.license_number, 'released_at': timezone.now(),
           'scope': HoldRecord.ALL_TRAINING, 'conditions': 'Train only from the plan.'}
    rel.update(over)
    return rel


def plan_link(patient, therapist):
    """Step 8 fix 1: make `therapist` (a TherapistProfile) the treating
    clinician: an active link with a published plan, owned by the same user."""
    from therapist_app.models import (Prescription, PrescriptionItem, Therapist,
                                      TherapistPatientLink)
    if patient.user_id is None:
        patient.user = User.objects.create_user('planpat' + patient.patient_id)
        patient.save(update_fields=['user'])
    th, _ = Therapist.objects.get_or_create(user=therapist.user,
                                            defaults={'full_name': therapist.name})
    link = TherapistPatientLink.objects.create(therapist=th, patient=patient.user,
                                               status='active', accepted_at=timezone.now())
    rx = Prescription.objects.create(link=link, week_number=1, published_at=timezone.now())
    PrescriptionItem.objects.create(prescription=rx, order=0, exercise_id='glute_bridge',
                                    exercise_name='Plan Bridge')
    return link


def end_plan(patient):
    """Step 8 fix 1: unpublish the athlete's therapist plan after the owner
    action, so tests that go on to drive the coach/athlete flow leave the
    therapist lane again (as before the fixture needed a plan)."""
    from therapist_app.models import Prescription
    Prescription.objects.filter(link__patient=patient.user).update(published_at=None)


def returning(tag, **extra):
    """A back-lane athlete on a published therapist plan; returns (patient, owner)
    where owner is the TherapistProfile of the plan's therapist."""
    extra.setdefault('red_flags_json', ['knee_pain_patellofemoral'])
    p = make_patient(_pid('A' + tag), **extra)
    link, _rx = make_link(p, _pid('r' + tag))
    owner = TherapistProfile.objects.create(
        user=link.therapist.user, therapist_id=_pid('OW' + tag)[:20], name='Owner ' + tag,
        license_number='REG-' + _pid('n'), specialization='PT',
        email=_pid('o') + '@example.com', phone='97' + _pid('9').zfill(8)[-8:])
    PatientProfile.objects.filter(pk=p.pk).update(assigned_therapist=owner)
    p.refresh_from_db()
    return p, owner


def feedback_hold(p):
    av.place_hold(p, role=av.SYSTEM, reason='session_feedback', kind=HoldRecord.FEEDBACK,
                  rule_id='S9')


def snapshot(p):
    row = AvailabilityStatus.objects.filter(patient=p).values(
        'stage_number', 'base_status', 'medical_hold').first()
    return (row, HoldRecord.objects.filter(patient=p, closed_at__isnull=True).count(),
            ClearanceRecord.active_for(p).count(),
            sorted(PatientProfile.objects.get(pk=p.pk).red_flags_json or []),
            ReturnCriterion.objects.filter(patient=p, met_at__isnull=False).count(),
            sa.decide(PatientProfile.objects.get(pk=p.pk))['lane'])


class _Release:
    """A s1_13: only the hold's owner, with every listed field, releases."""

    def setUp(self):
        self.p, self.owner = returning('L')
        feedback_hold(self.p)

    def test_owner_with_full_release_lifts_and_records_it(self):
        self.assertTrue(av.lift_hold(self.p, actor=self.owner, release=full_release(self.owner)))
        self.assertFalse(AvailabilityStatus.objects.get(patient=self.p).medical_hold)
        self.assertIsNotNone(HoldRecord.objects.get(patient=self.p).closed_at)
        log = AuditLog.objects.filter(action='lift_hold', outcome='allowed').get()
        for f in ('registration_id', 'released_at', 'scope', 'conditions'):
            self.assertIn(f, log.detail)

    def test_each_missing_or_wrong_field_keeps_the_hold(self):
        bad = {'registration_id': ['', 'SOMEONE-ELSE'],
               'released_at': [None, 'today', timezone.now() + timedelta(days=1)],
               'scope': ['', 'gym'], 'conditions': ['', '   ']}
        self.assertEqual(set(bad), set(av.RELEASE_FIELDS))
        for field, values in bad.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertFalse(av.lift_hold(self.p, actor=self.owner,
                                                  release=full_release(self.owner, **{field: value})))
                    self.assertTrue(AvailabilityStatus.objects.get(patient=self.p).medical_hold)
                    self.assertIsNone(HoldRecord.objects.get(patient=self.p).closed_at)
        self.assertFalse(av.lift_hold(self.p, actor=self.owner))  # no release at all
        n = len(bad['registration_id']) + 3 + 2 + 2 + 1
        self.assertEqual(len(denials(self.p, 'lift_hold', 'incomplete_release')), n)

    def test_wrong_clinician_is_denied_and_audited(self):
        other = make_therapist(_pid('x')[-5:])
        coach = make_therapist(_pid('c')[-5:])
        CoachPatientLink.objects.create(coach=coach, patient=self.p, is_active=True)
        CoachTherapistLink.objects.create(coach=coach, therapist=other)  # supervising therapist
        doctor = make_doctor(_pid('d'))
        callers = [('another_therapist', other), ('coach', coach), ('doctor', doctor),
                   ('athlete', None), ('app', None)]
        for name, actor in callers:
            with self.subTest(caller=name):
                kw = {'role': av.SYSTEM} if name == 'app' else {}
                rel = full_release(actor) if isinstance(actor, TherapistProfile) else full_release(self.owner)
                self.assertFalse(av.lift_hold(self.p, actor=actor, release=rel, **kw))
                self.assertTrue(AvailabilityStatus.objects.get(patient=self.p).medical_hold)
        self.assertEqual(len(denials(self.p, 'lift_hold', 'not_hold_owner')), len(callers))

    def test_hold_with_no_owner_on_record_stays(self):
        for how in ('system_no_kind', 'coach', 'legacy_row'):
            with self.subTest(how=how):
                p, owner = returning('U' + how[:2])
                if how == 'system_no_kind':
                    av.place_hold(p, role=av.SYSTEM, reason='x')
                elif how == 'coach':
                    coach = make_therapist(_pid('k')[-5:])
                    CoachPatientLink.objects.create(coach=coach, patient=p, is_active=True)
                    av.place_hold(p, actor=coach, role=av.COACH)
                else:
                    AvailabilityStatus.objects.create(patient=p, medical_hold=True)
                self.assertFalse(av.lift_hold(p, actor=owner, release=full_release(owner)))
                self.assertTrue(AvailabilityStatus.objects.get(patient=p).medical_hold)
                self.assertEqual(len(denials(p, 'lift_hold', 'owner_unknown')), 1)

    def test_red_and_heart_holds_refused_even_for_the_owner(self):
        for kind in (HoldRecord.RED, HoldRecord.HEART):
            with self.subTest(kind=kind):
                p, owner = returning('R' + kind[:1])
                av.place_red_hold(p, 'x', rule_id='E-O2', kind=kind)
                self.assertFalse(av.lift_hold(p, actor=owner, release=full_release(owner)))
                self.assertEqual(sa.decide(p)['lane'], sa.RED)


@override_settings(RTP_ENABLED=False)
class TestS1_13ReleaseRtpOff(_Release, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestS1_13ReleaseRtpOn(_Release, TestCase):
    pass


class _Freeze:
    """A s4_15: while held, nothing moves the stage, lane, plan, gate or clearance."""

    def test_nothing_changes_while_held(self):
        p, owner = returning('F')
        self.assertTrue(av.set_stage(p, 2, actor=owner))
        crit = return_lane.enter_criterion(p, 'knee', 'Single-leg hop symmetric', actor=owner)
        point = checkpoints.open_checkpoint(p, actor=owner, stage_number=2)
        feedback_hold(p)
        before = snapshot(p)
        self.assertFalse(av.set_stage(p, 3, actor=owner))
        self.assertFalse(av.set_base_status(p, 'available', actor=owner))
        self.assertFalse(checkpoints.pass_gate(point, actor=owner))
        self.assertIsNone(clearance.decide(p, ClearanceRecord.APPROVED, actor=owner))
        self.assertFalse(return_lane.log_met(crit, actor=owner))
        login(self.client, p)
        from strength_app.red_triggers import question_keys
        self.client.post(reverse('presession_check'), data={k: 'no' for k in question_keys()})
        post(self.client, red_flags=[])  # "I feel fine": untick the injury
        self.client.get(reverse('v1_session_overview'))
        self.assertEqual(snapshot(p), before)
        self.assertEqual(sa.decide(p)['lane'], sa.HOLD)
        self.assertIsNone(Checkpoint_passed(point))

    def test_bayesian_engine_writes_no_stage_hold_or_lane(self):
        src = inspect.getsource(v1_data_collector)
        for word in ('stage_number', 'base_status', 'medical_hold', 'lift_hold', 'set_stage',
                     'ClearanceRecord', 'passed_at', 'red_flags_json', 'ReturnCriterion'):
            self.assertNotIn(word, src)


def Checkpoint_passed(point):
    point.refresh_from_db()
    return point.passed_at


@override_settings(RTP_ENABLED=False)
class TestS4_15FreezeRtpOff(_Freeze, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestS4_15FreezeRtpOn(_Freeze, TestCase):
    pass


class _ReturnResults:
    """A s4_17 / s5_24: all clinician criteria met -> results to that clinician."""

    def test_all_met_sends_results_once_and_keeps_stage(self):
        p, owner = returning('S')
        av.set_stage(p, 3, actor=owner)
        a = return_lane.enter_criterion(p, 'knee', 'Hop test symmetric', actor=owner)
        b = return_lane.enter_criterion(p, 'knee', 'No pain on stairs', actor=owner)
        self.assertTrue(return_lane.log_met(a, actor=owner))
        self.assertFalse(ReturnEscalation.active(p, ReturnEscalation.RESULTS_SENT).exists())
        self.assertTrue(return_lane.log_met(b, actor=owner))
        esc = ReturnEscalation.active(p, ReturnEscalation.RESULTS_SENT).get()
        self.assertEqual((esc.sent_to_id, esc.region, esc.stage_number), (owner.pk, 'knee', 3))
        for key in ('criteria_log', 'time_since_injury_days', 'pain_history'):
            self.assertIn(key, esc.payload)
        self.assertEqual(len(esc.payload['criteria_log']), 2)
        notes = Notification.objects.filter(kind=Notification.RETURN_RESULTS)
        self.assertEqual([n.therapist_id for n in notes], [owner.pk])
        self.assertEqual(AvailabilityStatus.objects.get(patient=p).stage_number, 3)
        self.assertEqual(sa.decide(p)['lane'], sa.BACK)
        return_lane.log_met(b, actor=owner)
        self.assertEqual(ReturnEscalation.objects.filter(kind=ReturnEscalation.RESULTS_SENT).count(), 1)
        login(self.client, p)
        from strength_app.tests.test_step3a_back_lane import pass_presession
        pass_presession(self.client)  # 6b: the therapist plan page is a session start
        page = self.client.get(reverse('therapist_session_today')).content.decode()
        self.assertIn('Results sent to your clinician.', page)
        shown = page.split('data-return-results', 1)[1][:120].lower()
        for word in CLEARANCE_WORDS:
            self.assertNotIn(word, shown)

    def test_only_the_treating_clinician_logs_met(self):
        p, owner = returning('O')
        crit = return_lane.enter_criterion(p, 'knee', 'Hop test symmetric', actor=owner)
        other = make_therapist(_pid('y')[-5:])
        doctor = make_doctor(_pid('e'))
        for actor in (other, doctor, None):
            self.assertFalse(return_lane.log_met(crit, actor=actor))
            self.assertIsNone(return_lane.enter_criterion(p, 'knee', 'x', actor=actor))
        crit.refresh_from_db()
        self.assertIsNone(crit.met_at)
        self.assertFalse(ReturnEscalation.objects.exists())


@override_settings(RTP_ENABLED=False)
class TestS4_17S5_24RtpOff(_ReturnResults, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestS4_17S5_24RtpOn(_ReturnResults, TestCase):
    pass


class _CriteriaRequest:
    """A s5_26: a clinician-set stage with no criteria asks for them; no default acts."""

    def test_stage_without_criteria_requests_them(self):
        p, owner = returning('Q')
        self.assertTrue(av.set_stage(p, 2, actor=owner))
        esc = ReturnEscalation.active(p, ReturnEscalation.CRITERIA_REQUESTED).get()
        self.assertEqual((esc.region, esc.sent_to_id, esc.rule_id), ('knee', owner.pk, 's5_26'))
        self.assertEqual(Notification.objects.filter(kind=Notification.CRITERIA_REQUEST).count(), 1)
        self.assertFalse(ReturnEscalation.active(p, ReturnEscalation.RESULTS_SENT).exists())

    def test_no_default_acts_as_a_return_criterion(self):
        src = inspect.getsource(return_lane).lower()
        for name in ('lsi_flag', 'plyometric_cleared', 'benchmark', 'pain_threshold',
                     'v1_constants', 'footballprofile', 'strengthprofile'):
            self.assertNotIn(name, src.split('"""', 2)[2])
        p, owner = returning('D')
        from strength_app.models import FootballProfile
        FootballProfile.objects.create(patient=p, lsi_flag=False, plyometric_cleared=True)
        esc = return_lane.evaluate(p, 'knee')  # LSI fine, no criteria: ask, never send results
        self.assertEqual(esc.kind, ReturnEscalation.CRITERIA_REQUESTED)
        self.assertFalse(ReturnEscalation.active(p, ReturnEscalation.RESULTS_SENT).exists())


@override_settings(RTP_ENABLED=False)
class TestS5_26RtpOff(_CriteriaRequest, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestS5_26RtpOn(_CriteriaRequest, TestCase):
    pass


class _Void:
    def test_new_hold_voids_results_sent_and_clearance(self):
        for how in ('red', 'heart', 'feedback'):
            with self.subTest(how=how):
                p, owner = returning('V' + how[:2])
                crit = return_lane.enter_criterion(p, 'knee', 'Hop test', actor=owner)
                return_lane.log_met(crit, actor=owner)
                clearance.decide(p, ClearanceRecord.APPROVED, actor=owner)
                self.assertTrue(ReturnEscalation.active(p).exists())
                if how == 'feedback':
                    feedback_hold(p)
                else:
                    av.place_red_hold(p, 'x', kind=how)
                self.assertFalse(ReturnEscalation.active(p).exists())
                self.assertEqual(ClearanceRecord.active_for(p).count(), 0)
                self.assertEqual(return_lane.athlete_text(p), '')
                # While held, the return lane sends nothing again (A s4_15).
                self.assertIsNone(return_lane.evaluate(p, 'knee'))
                self.assertIsNone(return_lane.request_criteria(p, 'ankle'))
                self.assertFalse(ReturnEscalation.active(p).exists())


@override_settings(RTP_ENABLED=False)
class TestNewHoldVoidsRtpOff(_Void, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestNewHoldVoidsRtpOn(_Void, TestCase):
    pass


class _Lane:
    def test_hold_beats_back_lane(self):
        p, owner = returning('H')
        self.assertEqual(sa.decide(p)['lane'], sa.BACK)
        feedback_hold(p)
        self.assertEqual(sa.decide(p)['lane'], sa.HOLD)

    def test_back_lane_follows_only_the_named_therapists_plan(self):
        p, owner = returning('N')
        self.assertEqual(av.treating_clinician(p).pk, owner.pk)
        other_patient = make_patient(_pid('Z'))
        make_link(other_patient, _pid('z'))  # another therapist's plan for someone else
        self.assertEqual(av.treating_clinician(p).pk, owner.pk)
        rx = bl.published_therapist_plan(p)
        self.assertEqual(rx.link.therapist.user_id, owner.user_id)
        assigned_other = make_therapist(_pid('w')[-5:])
        PatientProfile.objects.filter(pk=p.pk).update(assigned_therapist=assigned_other)
        p.refresh_from_db()
        self.assertEqual(av.treating_clinician(p).pk, owner.pk)  # the plan owner, not the assignee
        self.assertFalse(av.set_stage(p, 2, actor=assigned_other))

    def test_removing_the_injury_on_a_plan_does_not_go_green(self):
        p, owner = returning('G')
        login(self.client, p)
        post(self.client, red_flags=[])
        p.refresh_from_db()
        self.assertIn('knee_pain_patellofemoral', p.red_flags_json)
        self.assertEqual(sa.decide(p)['lane'], sa.BACK)
        PatientProfile.objects.filter(pk=p.pk).update(red_flags_json=[])
        p.refresh_from_db()
        self.assertEqual(sa.decide(p)['lane'], sa.BACK)  # the plan keeps the back lane

    def test_coach_cannot_change_the_plan_on_a_return_plan_or_while_held(self):
        for held in (False, True):
            with self.subTest(held=held):
                p, owner = returning('K' + str(held)[0])
                coach = make_therapist(_pid('q')[-5:])
                CoachPatientLink.objects.create(coach=coach, patient=p, is_active=True)
                if held:
                    feedback_hold(p)
                allowed, _ = av.check_coach_override(p, coach, [{'exercise_id': 'squat',
                                                                  'action': 'remove'}])
                self.assertFalse(allowed)
                self.assertEqual(len(denials(p, 'coach_override', 'locked')), 1)

    def test_youth_gets_no_return_lane_action(self):
        p, owner = returning('Y', age=16)
        self.assertIsNone(return_lane.enter_criterion(p, 'knee', 'Hop', actor=owner))
        self.assertIsNone(return_lane.evaluate(p, 'knee'))
        self.assertIsNone(return_lane.request_criteria(p, 'knee'))
        self.assertFalse(ReturnEscalation.objects.exists())
        self.assertFalse(ReturnCriterion.objects.exists())
        self.assertEqual(sa.decide(p)['lane'], sa.RED)


@override_settings(RTP_ENABLED=False)
class TestLaneRtpOff(_Lane, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestLaneRtpOn(_Lane, TestCase):
    pass


# --- derived writer list ------------------------------------------------------
WRITE_PAT = re.compile(
    r'\.stage_number\s*=|\bbase_status\s*=(?!=)|\.medical_hold\s*=(?!=)|closed_at\s*=(?!=)|'
    r'update\(closed_at|ClearanceRecord\.objects\.create|passed_at\s*=(?!=)|'
    r'red_flags_json\s*=(?!=)|therapist_managed\s*=(?!=)|met_at\s*=(?!=)|\.met_at,|'
    r'ReturnEscalation\.objects\.create|ReturnCriterion\.objects\.create')

# Every non-test function that writes a stage, status, hold, release, gate,
# clearance, return state or lane input, and why it is safe.
WRITERS = {
    ('strength_app/rtp/availability.py', 'place_hold'): 'tighten only: opens a hold',
    ('strength_app/rtp/availability.py', 'lift_hold'): 'owner + every s1_13 field (tested)',
    ('strength_app/rtp/availability.py', 'set_stage'): 'owner, not while held (tested)',
    ('strength_app/rtp/availability.py', 'set_base_status'): 'owner, not while held; coach tighten only',
    ('strength_app/rtp/checkpoints.py', 'pass_gate'): 'owner, not while held (tested)',
    ('strength_app/rtp/clearance.py', 'decide'): 'owner; approve not while held (tested)',
    ('strength_app/rtp/return_lane.py', 'enter_criterion'): 'owner only (tested)',
    ('strength_app/rtp/return_lane.py', 'log_met'): 'owner, not while held (tested)',
    ('strength_app/rtp/return_lane.py', 'evaluate'): 'app: sends results only; no stage or lane',
    ('strength_app/rtp/return_lane.py', 'request_criteria'): 'app: asks for criteria only',
    ('strength_app/rtp/models.py', 'save'): 'model guards: hold stays while a record is open',
    ('strength_app/v1_onboarding_views.py', 'onboarding_red_flags'): 'athlete lane input: keys kept while held or on a plan (tested)',
    ('strength_app/v1_coach_views.py', 'coach_add_athlete'): 'creates a new athlete (therapist_managed False)',
    ('therapist_app/views.py', 'save_onboarding'): 'therapist marks the athlete therapist-managed (tighten)',
    ('therapist_app/views.py', 'simulate_accept_invite'): 'new linked athlete created therapist-managed (tighten)',
}


def derived_writers():
    root = Path(settings.BASE_DIR)
    found = set()
    for app in ('strength_app', 'therapist_app'):
        for path in (root / app).rglob('*.py'):
            rel = path.relative_to(root).as_posix()
            if '/tests/' in rel or '/migrations/' in rel or '/management/' in rel or 'test_' in rel:
                continue
            func, in_class = None, False
            for line in path.read_text(encoding='utf-8', errors='ignore').split('\n'):
                if re.match(r'class \w+', line):
                    in_class = True
                m = re.match(r'(\s*)def (\w+)', line)
                if m and (m.group(1) == '' or (m.group(1) == '    ' and in_class)):
                    func = m.group(2)
                    in_class = in_class and m.group(1) == '    '
                code = line.split('#', 1)[0]
                if WRITE_PAT.search(code) and not re.search(r'models\.\w+Field\(|\.filter\(|==', code):
                    found.add((rel, func))
    return found


class TestDerivedWriters(TestCase):
    def test_every_writer_is_listed(self):
        found = derived_writers()
        self.assertEqual(found - set(WRITERS), set(), 'a new writer needs a guard and a test')

    def test_each_service_writer_refuses_a_non_owner_and_while_held(self):
        p, owner = returning('W')
        other = make_therapist(_pid('v')[-5:])
        coach = make_therapist(_pid('u')[-5:])
        CoachPatientLink.objects.create(coach=coach, patient=p, is_active=True)
        CoachTherapistLink.objects.create(coach=coach, therapist=other)  # supervising: role THERAPIST
        self.assertEqual(av.resolve_role(other, p), av.THERAPIST)
        crit = return_lane.enter_criterion(p, 'knee', 'Hop', actor=owner)
        point = checkpoints.open_checkpoint(p, actor=owner, stage_number=1)
        calls = {
            'set_stage': lambda a: av.set_stage(p, 2, actor=a),
            'set_base_status': lambda a: av.set_base_status(p, 'available', actor=a),
            'pass_gate': lambda a: checkpoints.pass_gate(point, actor=a),
            'decide': lambda a: clearance.decide(p, ClearanceRecord.APPROVED, actor=a),
            'log_met': lambda a: return_lane.log_met(crit, actor=a),
            'enter_criterion': lambda a: return_lane.enter_criterion(p, 'knee', 'x', actor=a),
            'lift_hold': lambda a: av.lift_hold(p, actor=a, release=full_release(a)),
        }
        service = {f for (path, f) in WRITERS if path.startswith('strength_app/rtp/')}
        self.assertEqual(set(calls) - service, set())  # every call is a listed writer
        self.assertEqual(service - set(calls),
                         {'place_hold', 'save', 'evaluate', 'request_criteria'})  # tighten / app-only
        for name, call in calls.items():
            with self.subTest(writer=name, actor='another therapist'):
                self.assertFalse(call(other))
        feedback_hold(p)
        for name, call in calls.items():
            if name in ('enter_criterion', 'lift_hold'):
                continue  # entering a criterion loosens nothing; lift is the release
            with self.subTest(writer=name, actor='owner while held'):
                self.assertFalse(call(owner))


class TestTexts(TestCase):
    def test_clinician_and_athlete_texts_name_no_clearance_or_diagnosis(self):
        from strength_app.tests.test_step6a_red_holds import DIAGNOSIS_WORDS
        from strength_app.tests.test_step6b_red_triggers import TISSUE_WORDS
        for text in (return_lane.ATHLETE_RESULTS_TEXT, return_lane.RESULTS_BODY,
                     return_lane.CRITERIA_BODY):
            low = text.lower()
            for word in CLEARANCE_WORDS + DIAGNOSIS_WORDS + TISSUE_WORDS:
                self.assertNotIn(word, low, (word, text[:30]))
        for region in return_lane.regions():
            self.assertIn(region, set(bl.BODY_AREAS.values()))
