"""Build step 3a: the back lane (research/E/build_order.md step 3).

Owner rule: the app trains healthy athletes only. An injury goes to a real
therapist; a medical condition or unknown key goes to a doctor. A back-lane
user gets no app exercises and no swap. Only a published therapist_app
Prescription on the active link drives their work.

Rule ids: E-O4 (rules_E.yaml), A s1_20, s1_21, s5_25 (rules_A.yaml).
Every class runs with RTP_ENABLED off and on: the gate is not behind it.
"""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from strength_app import back_lane as bl
from strength_app.models import (
    CoachPatientLink, PatientProfile, StrengthProfile, TherapistPrescription,
    TherapistProfile,
)
from strength_app.red_flag_map import RED_FLAG_EXERCISE_MAP
from strength_app.v1_prescription_engine import generate_v1_session
from strength_app.v1_safety_logic import get_alternative_for_excluded
from therapist_app.models import (
    Prescription, PrescriptionItem, Therapist, TherapistPatientLink,
)

INJURY_KEYS = [k for k, v in bl.FLAG_LANES.items() if v == bl.THERAPIST]
MEDICAL_KEYS = ['hypertension', 'osteoporosis', 'hernia']
_n = [0]


def _phone():
    _n[0] += 1
    return '93%08d' % _n[0]


def make_patient(pid, **extra):
    extra.setdefault('age', 28)
    p = PatientProfile.objects.create(
        patient_id=pid, name='Lane ' + pid, phone=_phone(), goals='Strength',
        training_history='intermediate', **extra)
    StrengthProfile.objects.create(
        patient=p, assessment_number=1, squat_score=3, hinge_score=3,
        push_score=3, pull_score=3, core_score=3, rotate_score=3,
        lunge_score=3)
    return p


def make_link(patient, tag, published=True, accepted=None):
    if patient.user_id is None:
        patient.user = User.objects.create_user('lanepat' + patient.patient_id)
        patient.save(update_fields=['user'])
    th = Therapist.objects.create(
        user=User.objects.create_user('laneth' + tag), full_name='Th ' + tag)
    link = TherapistPatientLink.objects.create(
        therapist=th, patient=patient.user, status='active',
        accepted_at=accepted or timezone.now())
    rx = Prescription.objects.create(
        link=link, week_number=1,
        published_at=timezone.now() if published else None)
    PrescriptionItem.objects.create(
        prescription=rx, order=0, exercise_id='glute_bridge',
        exercise_name='Therapist Bridge ' + tag)
    return link, rx


def login(client, patient):
    s = client.session
    s['patient_id'] = patient.patient_id
    s.save()


def pass_presession(client):
    """Step 6b: answer "no" to every pre-session question, through the real page."""
    from strength_app.red_triggers import question_keys
    return client.post(reverse('presession_check'), data={k: 'no' for k in question_keys()})


class LaneBase:
    """Mixin; the concrete TestCase classes are built at the bottom."""

    def assert_no_plan(self, data, lane):
        self.assertEqual(data['status'], 'stopped')
        self.assertEqual(data['working_sets'], [])
        self.assertEqual(data['warmup'], {})
        self.assertEqual(data['back_lane']['lane'], lane)


class EngineGate(LaneBase):

    def test_every_injury_key_no_swap_no_plan(self):
        for i, key in enumerate(INJURY_KEYS):
            with self.subTest(key=key):
                p = make_patient('INJ%02d' % i, red_flags_json=[key])
                self.assert_no_plan(generate_v1_session(p), bl.THERAPIST)
                for pattern in RED_FLAG_EXERCISE_MAP[key].get('replace_with', {}):
                    self.assertIsNone(get_alternative_for_excluded(p, '', pattern))

    def test_swap_never_runs_for_back_lane_user(self):
        # Fix 2 (review F4): force every pattern to come back empty, so the
        # ungated engine must reach the swap (v1_prescription_engine.py
        # get_alternative_for_excluded). Prove that first, then prove the
        # gate stops it.
        p = make_patient('NOSWAP', red_flags_json=['lower_back_disc'])
        eng = 'strength_app.v1_prescription_engine.'
        with mock.patch(eng + '_select_exercises_for_pattern', return_value=[]), \
                mock.patch(eng + 'get_alternative_for_excluded',
                           return_value=None) as swap:
            with mock.patch.object(bl, 'back_lane', return_value=None):
                generate_v1_session(p)
            self.assertTrue(swap.called, 'fixture never reaches the swap')
            swap.reset_mock()
            data = generate_v1_session(p)
            swap.assert_not_called()
        self.assert_no_plan(data, bl.THERAPIST)

    def test_medical_and_unknown_keys_get_doctor_text(self):
        for i, key in enumerate(MEDICAL_KEYS + ['made_up_key']):
            with self.subTest(key=key):
                p = make_patient('MED%02d' % i, red_flags_json=[key])
                data = generate_v1_session(p)
                self.assert_no_plan(data, bl.DOCTOR)
                self.assertEqual(data['stop_reason'], bl.DOCTOR_TEXT)

    def test_non_list_flag_value_fails_closed(self):
        p = make_patient('STRFLAG', red_flags_json='knee')
        self.assert_no_plan(generate_v1_session(p), bl.DOCTOR)

    def test_red_flag_gets_no_therapist_handoff(self):
        # Doctor lane beats therapist lane, even with a published plan.
        p = make_patient('REDTH', red_flags_json=['hypertension',
                                                  'wrist_pain'],
                         therapist_managed=True)
        make_link(p, 'redth')
        data = generate_v1_session(p)
        self.assert_no_plan(data, bl.DOCTOR)
        self.assertFalse(data['back_lane']['therapist_plan'])
        login(self.client, p)
        r = self.client.get(reverse('therapist_session_today'))
        self.assertRedirects(r, reverse('v1_dashboard'), fetch_redirect_response=False)
        r = self.client.get(reverse('v1_dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'see a doctor')
        self.assertNotContains(r, 'data-back-lane="therapist-plan"')

    def test_healthy_plan_unchanged(self):
        p = make_patient('HEALTHY')
        self.assertIsNone(bl.back_lane(p))
        gated = generate_v1_session(p)
        with mock.patch.object(bl, 'back_lane', return_value=None):
            ungated = generate_v1_session(p)
        self.assertNotIn('back_lane', gated)
        self.assertNotEqual(gated.get('status'), 'stopped')
        self.assertTrue(gated['working_sets'])
        self.assertEqual(gated['working_sets'], ungated['working_sets'])
        self.assertEqual(gated['warmup'], ungated['warmup'])

    def test_coach_override_never_drives_back_lane_work(self):
        p = make_patient('COACHRX', red_flags_json=['ankle_sprain_acute'])
        coach = TherapistProfile.objects.create(
            user=User.objects.create_user('lanecoach'), therapist_id='LC1',
            name='C', license_number='L1', specialization='S',
            email='lc@example.com', phone=_phone())
        TherapistPrescription.objects.create(
            prescription_id='TP-LC1', patient=p, therapist=coach,
            exercises_json=[{'exercise_id': 'push_ups', 'action': 'add',
                             'sets': 3, 'reps': 10}],
            duration_weeks=4, frequency_per_week=3)
        self.assert_no_plan(generate_v1_session(p), bl.THERAPIST)


class TherapistPlan(LaneBase):

    def setUp(self):
        self.p = make_patient('THP', red_flags_json=['knee_pain_patellofemoral'],
                              therapist_managed=True)
        self.link, self.rx = make_link(self.p, 'a')
        login(self.client, self.p)
        pass_presession(self.client)  # step 6b: a therapist plan session needs the check

    def test_published_plan_runs_unchanged(self):
        data = generate_v1_session(self.p)
        self.assert_no_plan(data, bl.THERAPIST)
        self.assertTrue(data['back_lane']['therapist_plan'])
        self.assertEqual(data['stop_reason'], bl.THERAPIST_PLAN_TEXT)
        r = self.client.get(reverse('therapist_session_today'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['rx'], self.rx)
        self.assertContains(r, 'Therapist Bridge a')

    def test_unpublish_mid_week_gives_referral_only(self):
        self.rx.published_at = None
        self.rx.save()
        lane = bl.back_lane(self.p)
        self.assertFalse(lane['therapist_plan'])
        self.assertEqual(lane['text'], bl.THERAPIST_REFERRAL_TEXT)
        self.assert_no_plan(generate_v1_session(self.p), bl.THERAPIST)
        r = self.client.get(reverse('therapist_session_today'))
        self.assertIsNone(r.context['rx'])
        self.assertNotContains(r, 'Therapist Bridge a')

    def test_two_active_links_resolve_the_same_way(self):
        from strength_app.v1_therapist_session_views import _active_link
        same_time = self.link.accepted_at
        link_b, _ = make_link(self.p, 'b', accepted=same_time)
        # Same accepted_at: latest invited wins, then lowest id.
        want = sorted([self.link, link_b],
                      key=lambda x: (-x.invited_at.timestamp(), x.id.hex))[0]
        picks = {_active_link(self.p).id for _ in range(5)}
        self.assertEqual(picks, {want.id})
        # A later acceptance wins.
        link_c, _ = make_link(self.p, 'c', accepted=same_time + timedelta(hours=1))
        self.assertEqual(_active_link(self.p).id, link_c.id)

    def test_unlinked_injured_user_gets_referral_only(self):
        p = make_patient('UNLINK', red_flags_json=['wrist_pain'])
        lane = bl.back_lane(p)
        self.assertEqual(lane['text'], bl.THERAPIST_REFERRAL_TEXT)
        login(self.client, p)
        r = self.client.get(reverse('therapist_session_today'))
        self.assertRedirects(r, reverse('v1_dashboard'), fetch_redirect_response=False)
        r = self.client.get(reverse('v1_dashboard'))
        self.assertContains(r, 'see a physiotherapist')


class Callers(LaneBase):

    def test_coached_athlete_path(self):
        from strength_app.tests.test_mind_lab import make_athlete
        athlete, _ = make_athlete('LANEATH')
        athlete.red_flags_json = ['acl_grade_1_2']
        athlete.save()
        login(self.client, athlete)
        r = self.client.get(reverse('athlete_today'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['session_status'], 'stopped')
        self.assertEqual(r.context['working_sets'], [])
        self.assertContains(r, 'see a physiotherapist')

    def test_coach_view_hides_ai_plan(self):
        from strength_app.tests.test_mind_lab import make_athlete
        athlete, coach_user = make_athlete('LANECO')
        athlete.red_flags_json = ['shoulder_impingement']
        athlete.save()
        self.client.force_login(coach_user)
        r = self.client.get(reverse('coach_override_prescription',
                                    args=[athlete.patient_id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['ai_session']['working_sets'], [])
        self.assertContains(r, 'data-back-lane="therapist"')
        self.assertNotContains(r, 'class="ex-check ai-ex"')

    def test_stored_session_not_reused_after_flag_added(self):
        p = make_patient('STORED')
        login(self.client, p)
        pass_presession(self.client)  # step 6b
        r = self.client.get(reverse('v1_session_overview'))
        self.assertTrue(self.client.session['v1_session']['working_sets'])
        p.red_flags_json = ['elbow_tendinopathy']
        p.save()
        r = self.client.get(reverse('v1_execute_exercise', args=[0]))
        self.assertRedirects(r, reverse('v1_session_overview'), fetch_redirect_response=False)
        r = self.client.get(reverse('v1_session_overview'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertEqual(self.client.session['v1_session']['working_sets'], [])
        for name in ('v1_warmup', 'v1_conditioning_session'):
            r = self.client.get(reverse(name))
            self.assertRedirects(r, reverse('v1_session_overview'),
                                 fetch_redirect_response=False)

    def test_demo_patient_id_does_not_bypass(self):
        p = make_patient('DEMO_USER01', red_flags_json=['ankle_sprain_acute'])
        login(self.client, p)
        r = self.client.get(reverse('v1_session_overview'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertEqual(self.client.session['v1_session']['status'], 'stopped')

    def test_legacy_prescription_path(self):
        from strength_app.utils import generate_prescription
        p = make_patient('LEGACY', red_flags_json=['lower_back_disc'])
        out = generate_prescription(p)
        for section in ('stretching', 'strength', 'cardio', 'balance'):
            self.assertEqual(out[section], [])
        login(self.client, p)
        r = self.client.post(reverse('prescription'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        p.refresh_from_db()
        self.assertFalse(p.current_prescription_json)

    def test_seed_knee_pain_user_gets_referral_only(self):
        call_command('create_test_patient', stdout=StringIO())
        p = PatientProfile.objects.get(patient_id='TEST002')
        data = generate_v1_session(p)
        self.assert_no_plan(data, bl.THERAPIST)
        self.assertEqual(data['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)
        healthy = PatientProfile.objects.get(patient_id='TEST001')
        self.assertIsNone(bl.back_lane(healthy))


class RuleIds(LaneBase):

    def test_E_O4_back_lane_runs_only_therapist_work(self):
        p = make_patient('EO4', red_flags_json=['acl_grade_1_2'],
                         therapist_managed=True)
        _, rx = make_link(p, 'eo4')
        self.assert_no_plan(generate_v1_session(p), bl.THERAPIST)
        self.assertEqual(bl.published_therapist_plan(p), rx)

    def test_A_s1_20_symptomatic_not_under_care_escalates(self):
        p = make_patient('S120', red_flags_json=['knee_pain_patellofemoral'])
        data = generate_v1_session(p)
        self.assert_no_plan(data, bl.THERAPIST)
        self.assertEqual(data['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)

    def test_A_s1_21_under_18_symptomatic_escalates(self):
        # Step 2 blocks under-18 sign-up; a stored minor row still gets
        # no plan. Guardian notice is step 6, not wired here.
        # Step 5: youth_block is red and beats the therapist lane, so the
        # stored minor is stopped with the youth text, not a handoff.
        from strength_app.youth import YOUTH_BLOCK_TEXT
        p = make_patient('S121', age=16, red_flags_json=['ankle_sprain_acute'])
        data = generate_v1_session(p)
        self.assertEqual(data['status'], 'stopped')
        self.assertEqual(data['working_sets'], [])
        self.assertEqual(data['safety_lane'], 'red')
        self.assertTrue(data['stop_reason'].startswith(YOUTH_BLOCK_TEXT))

    def test_A_s5_25_no_progression_no_tissue_named(self):
        p = make_patient('S525', red_flags_json=['rotator_cuff_partial'])
        data = generate_v1_session(p)
        self.assert_no_plan(data, bl.THERAPIST)
        for text in (bl.THERAPIST_PLAN_TEXT, bl.THERAPIST_REFERRAL_TEXT,
                     bl.DOCTOR_TEXT):
            low = text.lower()
            for word in ('acl', 'rotator', 'disc', 'hernia', 'tendin',
                         'impingement', 'patellofemoral', 'osteoporosis',
                         'hypertension', 'sprain'):
                self.assertNotIn(word, low)


class SingleExercisePaths(LaneBase):
    """Fix 1: library exercise, stretch protocol, camera tests and result
    saves are app coaching too, so back_lane() stops them."""

    def _ex_id(self):
        from strength_app.exercise_system.exercise_registry_v2 import EXERCISE_METADATA
        return next(iter(EXERCISE_METADATA))

    def _gets(self):
        return [reverse('exercise_execute', args=[self._ex_id()]),
                reverse('stretch_execute', args=[0]),
                reverse('stretch_complete'),
                reverse('onboarding_strength_test_execute', args=[0])]

    def _posts(self):
        return [reverse('v1_save_exercise_result'),
                reverse('save_stretch_result'),
                reverse('onboarding_save_test_result'),
                reverse('save_exercise_results')]

    def _check_blocked(self, p, text, lane):
        login(self.client, p)
        for url in self._gets():
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                self.assertTemplateNotUsed(r, 'strength_app/v1_exercise_execute.html')
                self.assertEqual(r.context['stop_reason'], text)
        r = self.client.post(reverse('stretch_protocol'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertNotIn('stretch_results', self.client.session)
        for url in self._posts():
            with self.subTest(url=url):
                r = self.client.post(url, data='{"exercise_index": 0}',
                                     content_type='application/json')
                self.assertEqual(r.status_code, 403)
                self.assertEqual(r.json()['back_lane'], lane)
        self.assertNotIn('exercise_results', self.client.session)
        self.assertNotIn('v1_exercise_results', self.client.session)

    def test_therapist_lane_blocked(self):
        p = make_patient('LIBTH', red_flags_json=['wrist_pain'])
        self._check_blocked(p, bl.THERAPIST_REFERRAL_TEXT, bl.THERAPIST)

    def test_doctor_lane_blocked(self):
        p = make_patient('LIBDR', red_flags_json=['hypertension'])
        self._check_blocked(p, bl.DOCTOR_TEXT, bl.DOCTOR)

    def test_healthy_user_unchanged(self):
        p = make_patient('LIBOK')
        login(self.client, p)
        pass_presession(self.client)  # step 6b
        r = self.client.get(reverse('exercise_execute', args=[self._ex_id()]))
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'strength_app/v1_exercise_execute.html')
        self.assertTrue(r.context['library_mode'])
        r = self.client.get(reverse('stretch_execute', args=[0]))
        self.assertTemplateUsed(r, 'strength_app/stretch_execute.html')
        r = self.client.post(reverse('save_stretch_result'),
                             data='{"stretch_index": 0, "completed": true}',
                             content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['success'])
        r = self.client.get(reverse('onboarding_strength_test_execute', args=[0]))
        self.assertTemplateNotUsed(r, 'strength_app/v1_stopped.html')


class Fix2Paths(LaneBase):
    """Fix 2 (step3a_review.md F1-F3 + doctor wording): stored-plan
    readers, session complete, stretch routine, legacy camera tests."""

    def _healthy_then_flag(self, pid, flag):
        p = make_patient(pid)
        login(self.client, p)
        pass_presession(self.client)  # step 6b
        self.client.get(reverse('v1_session_overview'))
        self.assertTrue(self.client.session['v1_session']['working_sets'])
        r = self.client.get(reverse('v1_cooldown'))
        self.assertEqual(r.status_code, 200)        # healthy: unchanged
        p.red_flags_json = [flag]
        p.save()
        return p

    def test_F1_cooldown_gated_after_flag(self):
        self._healthy_then_flag('F1COOL', 'acl_grade_1_2')
        r = self.client.get(reverse('v1_cooldown'))
        self.assertRedirects(r, reverse('v1_session_overview'),
                             fetch_redirect_response=False)

    def test_F2_session_complete_no_state_change_no_preview(self):
        from strength_app.models import PeriodisationState, WorkoutSession
        p = self._healthy_then_flag('F2DONE', 'wrist_pain')
        state = PeriodisationState.objects.get(patient=p)
        before = (state.total_sessions_this_cycle, state.current_week,
                  state.current_phase)
        r = self.client.get(reverse('v1_session_complete'))
        self.assertRedirects(r, reverse('v1_session_overview'),
                             fetch_redirect_response=False)
        r = self.client.post(reverse('v1_post_session_feedback'),
                             {'perceived_difficulty': 'just_right'})
        self.assertRedirects(r, reverse('v1_session_overview'),
                             fetch_redirect_response=False)
        state.refresh_from_db()
        self.assertEqual((state.total_sessions_this_cycle, state.current_week,
                          state.current_phase), before)
        self.assertFalse(WorkoutSession.objects.filter(patient=p).exists())

    def test_F3_stretch_routine_get_shows_lane_text(self):
        p = make_patient('F3STR', red_flags_json=['ankle_sprain_acute'])
        login(self.client, p)
        r = self.client.get(reverse('stretch_protocol'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertTemplateNotUsed(r, 'strength_app/stretch_protocol.html')
        self.assertEqual(r.context['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)
        ok = make_patient('F3OK')
        login(self.client, ok)
        r = self.client.get(reverse('stretch_protocol'))
        self.assertTemplateUsed(r, 'strength_app/stretch_protocol.html')

    def test_legacy_gate_tests_and_workout_complete_gated(self):
        p = make_patient('F2LEG', red_flags_json=['hernia'])
        login(self.client, p)
        for url in (reverse('gate_testing'),
                    reverse('execute_gate_test', args=[0, 0]),
                    reverse('gate_test_results'),
                    reverse('workout_complete')):
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                self.assertEqual(r.context['stop_reason'], bl.DOCTOR_TEXT)
        r = self.client.post(reverse('save_gate_test_result'),
                             data='{"family_index": 0}',
                             content_type='application/json')
        self.assertEqual(r.status_code, 403)

    def test_doctor_lane_page_says_doctor_only(self):
        p = make_patient('F5DOC', red_flags_json=['osteoporosis'])
        login(self.client, p)
        r = self.client.get(reverse('v1_session_overview'))
        self.assertContains(r, 'Please speak with your doctor.')
        self.assertNotContains(r, 'physiotherapist or GP')
        t = make_patient('F5THR', red_flags_json=['wrist_pain'])
        login(self.client, t)
        r = self.client.get(reverse('v1_session_overview'))
        # Step 8 fix 1 (A s5_24): the back-lane footer has no clearance wording;
        # it was 'physiotherapist or GP. Once cleared, you can resume ...'.
        self.assertContains(r, 'Your therapist decides the next step.')
        self.assertNotContains(r, 'Once cleared')
        self.assertNotContains(r, 'Please speak with your doctor.')


class Fix3Paths(LaneBase):
    """Fix 3 (step3a_recheck.md N1, N2 + route inventory)."""

    FB_GETS = (('football_assessment', []), ('football_assessment_execute', [0]),
               ('football_assessment_results', []),
               ('football_nordic_camera_test', []))

    def _athlete(self, pid, flags=None):
        return make_patient(pid, red_flags_json=flags or [],
                            athlete_tier_eligible=True, athlete_tier_active=True,
                            athlete_sport='football')

    def test_N1_football_tests_gated(self):
        for pid, flag, text, lane in (
                ('N1TH', 'acl_grade_1_2', bl.THERAPIST_REFERRAL_TEXT, bl.THERAPIST),
                ('N1DR', 'hypertension', bl.DOCTOR_TEXT, bl.DOCTOR)):
            login(self.client, self._athlete(pid, [flag]))
            for name, args in self.FB_GETS:
                with self.subTest(pid=pid, view=name):
                    r = self.client.get(reverse(name, args=args))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    self.assertEqual(r.context['stop_reason'], text)
            r = self.client.post(reverse('football_save_test_result'),
                                 data='{"test_index": 0, "raw_value": 1}',
                                 content_type='application/json')
            self.assertEqual(r.status_code, 403)
            self.assertEqual(r.json()['back_lane'], lane)
            self.assertNotIn('football_test_results', self.client.session)

    def test_N1_healthy_athlete_unchanged(self):
        login(self.client, self._athlete('N1OK'))
        r = self.client.get(reverse('football_assessment'))
        self.assertEqual(r.status_code, 200)
        self.assertTemplateNotUsed(r, 'strength_app/v1_stopped.html')
        r = self.client.get(reverse('football_nordic_camera_test'))
        self.assertTemplateUsed(r, 'strength_app/football_nordic_camera_test.html')

    def test_N2_onboarding_complete_lane_text_no_plan_no_state(self):
        from strength_app.models import PeriodisationState
        p = make_patient('N2TH', red_flags_json=['wrist_pain'])
        login(self.client, p)
        r = self.client.get(reverse('onboarding_complete'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertNotContains(r, 'Your Starting Plan')
        self.assertEqual(r.context['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)
        self.assertFalse(PeriodisationState.objects.filter(patient=p).exists())
        p.refresh_from_db()
        self.assertTrue(p.gate_test_completed)
        d = make_patient('N2DR', red_flags_json=['hernia'])
        login(self.client, d)
        r = self.client.get(reverse('onboarding_complete'))
        self.assertEqual(r.context['stop_reason'], bl.DOCTOR_TEXT)
        self.assertFalse(PeriodisationState.objects.filter(patient=d).exists())

    def test_N2_healthy_onboarding_complete_unchanged(self):
        from strength_app.models import PeriodisationState
        p = make_patient('N2OK')
        login(self.client, p)
        r = self.client.get(reverse('onboarding_complete'))
        self.assertTemplateUsed(r, 'strength_app/onboarding_complete.html')
        self.assertContains(r, 'Your Starting Plan')
        self.assertTrue(PeriodisationState.objects.filter(patient=p).exists())

    def test_inventory_onboarding_tests_and_undo_gated(self):
        p = make_patient('INVT', red_flags_json=['elbow_tendinopathy'])
        login(self.client, p)
        for name in ('onboarding_strength_test', 'onboarding_asymmetry'):
            with self.subTest(view=name):
                r = self.client.get(reverse(name))
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        s = self.client.session
        s['v1_exercise_results'] = [{'exercise_index': 0}]
        s['v1_main_done'] = 1
        s.save()
        r = self.client.post(reverse('v1_undo_last_result'))
        self.assertRedirects(r, reverse('v1_session_overview'),
                             fetch_redirect_response=False)
        self.assertEqual(self.client.session['v1_exercise_results'],
                         [{'exercise_index': 0}])


for _base in (EngineGate, TherapistPlan, Callers, RuleIds, SingleExercisePaths,
              Fix2Paths, Fix3Paths):
    for _flag in (False, True):
        _name = '%sRtp%s' % (_base.__name__, 'On' if _flag else 'Off')
        globals()[_name] = override_settings(RTP_ENABLED=_flag)(
            type(_name, (_base, TestCase), {}))
