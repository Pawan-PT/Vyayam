"""Build step 11 fix 1 (step11_review findings 1 and 2; conductor ruling).

While A s4_07 holds for an athlete in step 9's outdoor scope, no stored
level, tier, phase or score the plan engine reads rises above its value from
before the request, on any path (legacy session complete, gate tests,
football assessment, onboarding strength test, legacy ladder). Raw results
are still saved. A lower value still applies. A first placement (nothing
stored before) is allowed; a deleted and re-created row is not a first
placement. Gym athletes work as before. Behaviour classes run RTP off and on.
"""
import json
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import environment_safety as env
from strength_app import red_triggers as rt
from strength_app.models import (FootballProfile, GateTestResult, PatientFamilyCapability,
                                 PatientProfile, StrengthProfile)
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import _pid
from strength_app.v1_football_constants import FOOTBALL_ASSESSMENT_TESTS

PLACES = ('outdoor', 'mixed', 'gym')


def held(loc):
    return loc in env.OUTDOOR_LOCATIONS


def no_q():
    return {k: 'no' for k in rt.question_keys()}


class _Fix1:
    def _u(self, tag, loc, **extra):
        p = make_patient(_pid('F' + tag), training_location=loc, **extra)
        login(self.client, p)
        self.client.post(reverse('presession_check'), data=no_q())
        return p

    # --- Finding 1: legacy workout_complete (views._update_capability_after_session)
    def _legacy_complete(self, p, cap, streak, comfortable='yes', difficulty='2', ready=False):
        from strength_app.exercise_progressions import PROGRESSION_CHAINS
        pfc = PatientFamilyCapability.objects.create(
            patient=p, family_id='squat_family', capability_numeric=cap,
            capability_string='manageable', consecutive_comfortable_sessions=streak,
            ready_to_advance=ready)
        ex_id = PROGRESSION_CHAINS['squat_family']['levels'][0]['exercise_id']
        s = self.client.session
        s['exercise_results'] = [{'exercise_id': ex_id, 'exercise_index': 0, 'green_reps': 10, 'form_score': 80}]
        s['workout_exercises'] = [{'exercise_id': ex_id, 'exercise_name': 'x', 'type': 'strength',
                                   'sets': 3, 'reps': 10}]
        s.save()
        r = self.client.post(reverse('workout_complete'),
                             data={'comfortable': comfortable, 'difficulty_rating': difficulty})
        pfc.refresh_from_db()
        return r, pfc

    def test_legacy_complete_no_capability_rise_when_held(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('lc' + loc[:2], loc)
                self.assertEqual(bool(env.heat_gate(p)), held(loc))
                r, pfc = self._legacy_complete(p, 3, 2)
                self.assertIn(r.status_code, (200, 302))
                self.assertEqual(pfc.capability_numeric, 3 if held(loc) else 4)

    def test_legacy_complete_no_new_advance_flag_when_held(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('lr' + loc[:2], loc)
                _r, pfc = self._legacy_complete(p, 5, 0)
                self.assertEqual(pfc.ready_to_advance, not held(loc))

    def test_legacy_complete_streak_reset_still_applies(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('ls' + loc[:2], loc)
                _r, pfc = self._legacy_complete(p, 3, 2, comfortable='no', difficulty='5')
                self.assertEqual((pfc.capability_numeric, pfc.consecutive_comfortable_sessions), (3, 0))

    # --- Legacy ladder advance (utils.generate_prescription)
    def test_legacy_ladder_step_held(self):
        from strength_app.utils import generate_prescription
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('ld' + loc[:2], loc)
                pfc = PatientFamilyCapability.objects.create(
                    patient=p, family_id='squat_family', capability_numeric=5,
                    capability_string='easy', current_level_index=0, ready_to_advance=True)
                generate_prescription(PatientProfile.objects.get(pk=p.pk))
                pfc.refresh_from_db()
                self.assertEqual(pfc.current_level_index, 0 if held(loc) else 1)

    # --- Gate tests (views.save_gate_test_result)
    def _gate(self, p, action='too_easy', at_last=True, level_index=None):
        self.client.post(reverse('gate_testing'))
        fams = self.client.session.get('gate_families') or []
        idx = next(i for i, f in enumerate(fams) if f['family_id'] == 'squat_family')
        levels = fams[idx]['levels']
        li = (len(levels) - 1) if at_last else (level_index or 0)
        return self.client.post(reverse('save_gate_test_result'), data=json.dumps(
            {'family_index': idx, 'level_index': li, 'action': action, 'reps_completed': 12,
             'difficulty_reported': 2, 'pain_during': 0}), content_type='application/json'), len(levels)

    def test_gate_test_no_rise_when_held(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('gt' + loc[:2], loc)
                pfc = PatientFamilyCapability.objects.create(
                    patient=p, family_id='squat_family', capability_numeric=3,
                    capability_string='manageable', current_level_index=0)
                r, n = self._gate(p)
                self.assertEqual(r.status_code, 200)
                pfc.refresh_from_db()
                self.assertTrue(GateTestResult.objects.filter(patient=p).exists())  # raw result saved
                raw = GateTestResult.objects.filter(patient=p).latest('pk')
                self.assertEqual(raw.level_index, n - 1)
                if held(loc):
                    self.assertEqual((pfc.current_level_index, pfc.capability_numeric), (0, 3))
                    self.assertFalse(pfc.ready_to_advance)
                    self.assertEqual(PatientProfile.objects.get(pk=p.pk).fitness_level_json
                                     .get('squat_family', {}).get('level_index'), 0)
                else:
                    self.assertEqual(pfc.current_level_index, n - 1)

    def test_gate_test_no_new_advance_flag_when_held(self):
        from strength_app.exercise_progressions import CAPABILITY_STRING_TO_NUMERIC
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('ga' + loc[:2], loc)
                self.client.post(reverse('gate_testing'))
                fams = self.client.session['gate_families']
                n = len(next(f for f in fams if f['family_id'] == 'squat_family')['levels'])
                pfc = PatientFamilyCapability.objects.create(
                    patient=p, family_id='squat_family', current_level_index=n - 1,
                    capability_numeric=CAPABILITY_STRING_TO_NUMERIC['easy'], capability_string='easy',
                    ready_to_advance=False)
                self._gate(p)  # same level and capability: not a rise, but the flag would turn on
                pfc.refresh_from_db()
                self.assertEqual(pfc.ready_to_advance, not held(loc))

    def test_gate_test_lower_result_still_applies(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('gl' + loc[:2], loc)
                pfc = PatientFamilyCapability.objects.create(
                    patient=p, family_id='squat_family', capability_numeric=4,
                    capability_string='easy', current_level_index=2)
                self._gate(p, action='cannot_do', at_last=False, level_index=0)
                pfc.refresh_from_db()
                self.assertEqual(pfc.current_level_index, 0)
                self.assertLess(pfc.capability_numeric, 4)

    def test_gate_test_first_placement_allowed(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('gf' + loc[:2], loc)
                _r, n = self._gate(p)
                pfc = PatientFamilyCapability.objects.get(patient=p, family_id='squat_family')
                self.assertEqual(pfc.current_level_index, n - 1)  # nothing stored before

    def test_gate_test_deleted_and_recreated_row_is_not_first_placement(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('gd' + loc[:2], loc)
                self._gate(p, action='cannot_do', at_last=False, level_index=0)  # placed low
                PatientFamilyCapability.objects.filter(patient=p).delete()
                _r, n = self._gate(p)
                pfc = PatientFamilyCapability.objects.get(patient=p, family_id='squat_family')
                self.assertEqual(pfc.current_level_index, 0 if held(loc) else n - 1)

    # --- Finding 2: football assessment results
    def _football(self, p, score=5, raw='999'):
        res = {}
        for t in FOOTBALL_ASSESSMENT_TESTS:
            if t.get('is_bilateral'):
                res[t['test_id']] = {'left': {'score': score, 'raw': raw},
                                     'right': {'score': score, 'raw': raw}}
            else:
                res[t['test_id']] = {'score': score, 'raw': raw}
        s = self.client.session
        s['football_test_results'] = res
        s.save()
        return self.client.get(reverse('football_assessment_results'))

    def test_football_level_and_plyo_no_rise_when_held(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('fa' + loc[:2], loc, athlete_tier_eligible=True, athlete_tier_active=True,
                            athlete_sport='football')
                fp = FootballProfile.objects.create(patient=p, plyometric_cleared='none')
                self.assertEqual(fp.football_level, 1)
                r = self._football(p)
                self.assertEqual(r.status_code, 200)
                fp.refresh_from_db()
                self.assertGreater(fp.hop_score, 1)  # raw scores saved
                if held(loc):
                    self.assertEqual((fp.football_level, fp.plyometric_cleared), (1, 'none'))
                else:
                    self.assertGreater(fp.football_level, 1)
                    self.assertNotEqual(fp.plyometric_cleared, 'none')

    def test_football_default_on_a_new_row_counts_as_stored(self):
        p = self._u('fn', 'outdoor', athlete_tier_eligible=True, athlete_tier_active=True,
                    athlete_sport='football')
        self.assertFalse(FootballProfile.objects.filter(patient=p).exists())
        self._football(p)
        fp = FootballProfile.objects.get(patient=p)
        self.assertEqual((fp.football_level, fp.plyometric_cleared), (1, 'none'))

    def test_football_lower_result_still_applies(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('fw' + loc[:2], loc, athlete_tier_eligible=True, athlete_tier_active=True,
                            athlete_sport='football')
                fp = FootballProfile.objects.create(patient=p, football_level=4,
                                                    plyometric_cleared='moderate_load')
                self._football(p, score=1, raw='0')
                fp.refresh_from_db()
                self.assertLess(fp.football_level, 4)
                self.assertEqual(fp.plyometric_cleared, 'none')

    # --- Onboarding strength test (onboarding_asymmetry)
    def _onboarding(self, p, score):
        s = self.client.session
        s['test_results'] = {k: score for k in ('squat_test', 'push_test', 'pull_test', 'core_test')}
        s['test_results'].update({k: {'left': score, 'right': score}
                                  for k in ('hinge_test', 'rotate_test', 'lunge_test')})
        s.save()
        return self.client.post(reverse('onboarding_asymmetry'), data={})

    def test_onboarding_scores_no_rise_when_held(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('ob' + loc[:2], loc)  # make_patient stores a profile at 3
                self._onboarding(p, 5)
                sp = StrengthProfile.objects.filter(patient=p).order_by('-assessed_at', '-pk').first()
                self.assertEqual(sp.squat_score, 3 if held(loc) else 5)
                self.assertEqual(sp.hinge_score, 3 if held(loc) else 5)

    def test_onboarding_lower_scores_still_apply(self):
        for loc in PLACES:
            with self.subTest(loc=loc):
                p = self._u('oL' + loc[:2], loc)
                self._onboarding(p, 2)
                sp = StrengthProfile.objects.filter(patient=p).order_by('-assessed_at', '-pk').first()
                self.assertEqual(sp.squat_score, 2)

    def test_onboarding_first_placement_allowed(self):
        p = self._u('of', 'outdoor')
        StrengthProfile.objects.filter(patient=p).delete()  # this athlete never had one stored
        GateTestResult.objects.filter(patient=p).delete()
        self.assertFalse(StrengthProfile.objects.filter(patient=p).exists())
        self._onboarding(p, 5)
        self.assertEqual(StrengthProfile.objects.get(patient=p).squat_score, 5)

    def test_signed_policy_step_lifts_the_hold(self):
        p = self._u('sp', 'outdoor')
        with mock.patch('strength_app.environment_safety.heat_gate', return_value=None):
            _r, pfc = self._legacy_complete(p, 3, 2)
        self.assertEqual(pfc.capability_numeric, 4)


@override_settings(RTP_ENABLED=False)
class TestFix1RtpOff(_Fix1, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestFix1RtpOn(_Fix1, TestCase):
    pass
