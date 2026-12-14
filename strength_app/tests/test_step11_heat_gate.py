"""Build step 11: the A s4_07 heat-policy gate (tier 0 safety-data gate).

Conductor ruling (option A): for step 9's outdoor athletes, while the gate
holds the engine makes no increase (pattern level up, HSR phase or
periodisation advance, added sets, reps or exercises, plyo unlocks) and keeps
every load-lowering ease. The club heat policy ships empty, so the gate holds
for every outdoor athlete. Indoor athletes are unchanged; red, hold, back and
red AQI win. Behaviour classes run with RTP_ENABLED off and on.
"""
import itertools
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape

from strength_app import environment_safety as env
from strength_app import safety_arbiter as sa
from strength_app.models import (
    FootballProfile, HeatEntry, PatientFamilyCapability, PatientProfile, PeriodisationState,
)
from strength_app.rtp import availability as av
from strength_app.tests.test_step3a_back_lane import login
from strength_app.tests.test_step9_air_quality import athlete, no_q, read
from strength_app.v1_constants import GOAL_CONFIG, PERIODISATION_PHASES
from strength_app.v1_prescription_engine import generate_v1_session

LOCATIONS = [v for v, _ in PatientProfile.TRAINING_LOCATION_CHOICES]
GATE_PATCH = 'strength_app.environment_safety.heat_gate'
TL_PATCH = 'strength_app.v1_prescription_engine._get_last_traffic_light'
EASE_NOTES = ('Volume reduced', 'Deload triggered', 'P22', 'BLOCKED', 'Removed for safety',
              'reduced volume', 'minimal loading', 'Recovery day', 'Return to training')
INCREASE_NOTES = ('pattern advanced', 'P25', 'P21: Contrast', 'P23', 'unlocked')


def heat(p, wbgt=None, measured=None):
    from django.utils import timezone
    return HeatEntry.objects.create(patient=p, entry_date=timezone.localdate(), imd_alert=env.IMD_NONE,
                                    wbgt=wbgt, wbgt_measured=measured)


def plan_with(p, gate, light='green'):
    with mock.patch(GATE_PATCH, return_value=gate), mock.patch(TL_PATCH, return_value=light):
        return generate_v1_session(PatientProfile.objects.get(pk=p.pk))


def notes(plan):
    m = plan.get('modifiers_applied') or {}
    out = []
    for v in m.values() if isinstance(m, dict) else []:
        out += v if isinstance(v, list) else [str(v)]
    return [str(x) for x in out]


def states():
    """Many plan states for an outdoor athlete (session long enough that no
    exercise is dropped to fit the time)."""
    goals = list(GOAL_CONFIG)[:4]
    phases = list(PERIODISATION_PHASES)
    for i, (sex, goal, phase, sleep, stress, light, football) in enumerate(itertools.islice(
            itertools.product(('male', 'female'), goals, phases, ('good', 'poor'),
                              ('low', 'high'), ('green', 'yellow'), (None, 1, 3, 5)), 0, None, 37)):
        yield i, dict(biological_sex=sex, goal_type=goal, sleep_quality=sleep, stress_level=stress,
                      session_duration_minutes=180), phase, light, football


class TestGateUnit(TestCase):
    def test_policy_empty_and_gate_fails_closed(self):
        self.assertEqual(env.CLUB_HEAT_POLICY, ())
        for loc in LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('G' + loc[:3], training_location=loc) if False else athlete('G' + loc[:3], loc)
                want = 'missing' if loc in env.OUTDOOR_LOCATIONS else None
                self.assertEqual(env.heat_gate(p), want)
                heat(p, wbgt='28.0', measured=True)  # a level, but no policy step
                self.assertEqual(env.heat_gate(p), 'no_step' if want else None)
        # A step added without a signed matching test still matches nothing:
        # the gate fails closed until a clinician-approved policy defines it.
        p = athlete('Gs', 'outdoor')
        heat(p, wbgt='28.0', measured=True)
        with mock.patch.object(env, 'CLUB_HEAT_POLICY', ('unsigned step',)):
            self.assertEqual(env.heat_gate(p), 'no_step')
        p = athlete('Gx', 'outdoor')
        with mock.patch('strength_app.environment_safety.current_heat_entry', side_effect=RuntimeError):
            self.assertEqual(env.heat_gate(p), 'missing')

    def test_red_aqi_comes_first(self):
        p = athlete('Ga', 'outdoor')
        read(p, 350)
        self.assertIsNone(env.heat_gate(p))
        data = generate_v1_session(p)
        self.assertEqual(data['safety_lane'], env.AIR_LANE)

    def test_periodisation_advance_only_into_deload(self):
        from strength_app.v1_safety_logic import _PHASE_ORDER, advance_periodisation
        for phase in _PHASE_ORDER:
            with self.subTest(phase=phase):
                p = athlete('Pd' + phase[:4], 'outdoor')
                weeks = PERIODISATION_PHASES.get(phase, {}).get('weeks', [])
                if not weeks:
                    continue
                st = PeriodisationState.objects.create(patient=p, current_phase=phase,
                                                       current_week=max(weeks) + 1)
                advance_periodisation(p, no_increase=True)
                st.refresh_from_db()
                i = _PHASE_ORDER.index(phase)
                nxt = _PHASE_ORDER[i + 1] if i + 1 < len(_PHASE_ORDER) else None
                self.assertEqual(st.current_phase, 'deload' if nxt == 'deload' else phase)

    def test_plyo_unlock_is_held_and_a_lock_still_applies(self):
        from strength_app.v1_football_views import football_update_after_session
        p = athlete('Py', 'outdoor', athlete_tier_eligible=True, athlete_tier_active=True,
                    athlete_sport='football')
        fp = FootballProfile.objects.create(patient=p, plyometric_cleared='none')
        p.strength_profiles.update(squat_score=5)  # no SLS lock
        with mock.patch.object(FootballProfile, 'check_plyometric_gate',
                               lambda self, pain_nrs=0: setattr(self, 'plyometric_cleared', 'high_load')):
            football_update_after_session(PatientProfile.objects.get(pk=p.pk), no_increase=True)
            fp.refresh_from_db()
            self.assertEqual(fp.plyometric_cleared, 'none')
            football_update_after_session(PatientProfile.objects.get(pk=p.pk), no_increase=False)
            fp.refresh_from_db()
            self.assertNotEqual(fp.plyometric_cleared, 'none')

    def test_pattern_level_up_and_hsr_advance_held(self):
        p = athlete('Lv', 'outdoor', athlete_tier_eligible=True, athlete_tier_active=True,
                    athlete_sport='football')
        FootballProfile.objects.create(patient=p)
        for fam in ('squat_family', 'hinge_family', 'push_family', 'pull_family', 'lunge_family'):
            PatientFamilyCapability.objects.create(patient=p, family_id=fam)
        sp = p.strength_profiles.first()
        before = {f: getattr(sp, f) for f in ('squat_score', 'hinge_score', 'push_score', 'pull_score',
                                             'lunge_score')}
        with mock.patch('strength_app.v1_prescription_engine.check_progression_ready', return_value=True), \
                mock.patch('strength_app.v1_prescription_engine._advance_hsr_phase') as hsr:
            on = plan_with(p, 'missing')
            sp.refresh_from_db()
            self.assertEqual({f: getattr(sp, f) for f in before}, before)
            self.assertFalse(any('advanced' in n for n in notes(on)))
            hsr.assert_not_called()
            off = plan_with(p, None)
            sp.refresh_from_db()
            self.assertNotEqual({f: getattr(sp, f) for f in before}, before)  # the gate-off path levels up
            self.assertTrue(any('advanced' in n for n in notes(off)))
            self.assertTrue(hsr.called)


class TestEachIncreaseSite(TestCase):
    """Each increase the engine can make is held back by the gate on its own."""

    def _dose(self, gated, **kw):
        from strength_app import v1_prescription_engine as eng
        args = dict(exercise_id='goblet_squat', capability=3, pattern='squat', priority='standard',
                    phase='hypertrophy', goal_type='general_strength', sex_adj={}, hormonal_mods={},
                    recovery_vol_mod=1.0, age_limits={'max_sets': 9}, is_unilateral=False,
                    is_deload=False, patient_sex='male')
        args.update(kw)
        token = eng._HEAT_GATE.set(gated)
        try:
            return eng._calculate_dosage(**args)
        finally:
            eng._HEAT_GATE.reset(token)

    def test_dosage_increases_held(self):
        cases = {
            'priority high': dict(priority='high'),
            'goal weight': dict(goal_config={'pattern_weights': {'squat': 1.5}, 'dosage_emphasis': 'strength'}),
            'female hinge ratio': dict(pattern='hinge', patient_sex='female',
                                       sex_adj={'hinge_squat_ratio': 1.5}),
            'recovery above one': dict(recovery_vol_mod=1.5),
            'hormonal above one': dict(hormonal_mods={'volume_modifier': 1.5}),
        }
        for name, kw in cases.items():
            with self.subTest(site=name):
                self.assertLess(self._dose(True, **kw)['sets'], self._dose(False, **kw)['sets'])
                self.assertEqual(self._dose(True, **kw)['sets'], self._dose(True)['sets']
                                 if name != 'female hinge ratio' else self._dose(True, pattern='hinge',
                                                                                   patient_sex='female')['sets'])
        # Phases with a positive sets modifier (from PERIODISATION_PHASES): the
        # added set is held; a negative reps modifier (an ease) still applies.
        plus = [k for k, v in PERIODISATION_PHASES.items()
                if not v.get('dosage_override') and (v.get('sets_modifier') or 0) > 0]
        self.assertTrue(plus)
        for phase in plus:
            with self.subTest(phase_sets_modifier=phase):
                on, off = self._dose(True, phase=phase), self._dose(False, phase=phase)
                self.assertEqual(off['sets'] - on['sets'], PERIODISATION_PHASES[phase]['sets_modifier'])
                self.assertEqual(on['reps'], off['reps'])
        for name, kw in {'recovery cut': dict(recovery_vol_mod=0.5),
                         'hormonal cut': dict(hormonal_mods={'volume_modifier': 0.5}),
                         'deload': dict(is_deload=True)}.items():
            with self.subTest(ease=name):
                self.assertEqual(self._dose(True, **kw)['sets'], self._dose(False, **kw)['sets'])
                self.assertLess(self._dose(True, **kw)['sets'], self._dose(True)['sets'])

    def test_cap_up(self):
        from strength_app import v1_prescription_engine as eng
        token = eng._HEAT_GATE.set(True)
        try:
            self.assertEqual((eng._cap_up(1.4), eng._cap_up(1.0), eng._cap_up(0.6)), (1.0, 1.0, 0.6))
        finally:
            eng._HEAT_GATE.reset(token)
        token = eng._HEAT_GATE.set(False)
        try:
            self.assertEqual(eng._cap_up(1.4), 1.4)
        finally:
            eng._HEAT_GATE.reset(token)

    def test_football_additions_unlock_and_new_exercises_held(self):
        seen_off = {'hsr': 0, 'contrast': 0, 'p23': 0, 'new': 0}
        for level in (3, 4, 5):
            for goal in list(GOAL_CONFIG)[:3]:
                with self.subTest(level=level, goal=goal):
                    p = athlete('Fb%d%s' % (level, goal[:3]), 'outdoor', goal_type=goal,
                                athlete_tier_eligible=True, athlete_tier_active=True,
                                athlete_sport='football', session_duration_minutes=180)
                    FootballProfile.objects.create(patient=p, football_level=level,
                                                   plyometric_cleared='high_load')
                    on, off = plan_with(p, 'missing'), plan_with(p, None)
                    tags_on = {e.get('football_tag') for e in on['working_sets']}
                    self.assertFalse(tags_on & {'hsr', 'contrast'})
                    self.assertFalse(any(e.get('is_new_exercise') for e in on['working_sets']))
                    self.assertFalse(any('P23' in n for n in notes(on)))
                    tags_off = [e.get('football_tag') for e in off['working_sets']]
                    seen_off['hsr'] += tags_off.count('hsr')
                    seen_off['contrast'] += tags_off.count('contrast')
                    seen_off['p23'] += any('P23' in n for n in notes(off))
                    seen_off['new'] += any(e.get('is_new_exercise') for e in off['working_sets'])
        self.assertGreater(seen_off['contrast'] + seen_off['hsr'], 0)
        self.assertGreater(seen_off['p23'], 0)

    def test_contrast_pair_held(self):
        from strength_app import v1_prescription_engine as eng
        from strength_app.v1_football_constants import CONTRAST_PAIRS, FOOTBALL_LEVELS
        level = min(l for l, c in FOOTBALL_LEVELS.items() if c.get('contrast_training'))
        p = athlete('Cp', 'outdoor', athlete_tier_eligible=True, athlete_tier_active=True,
                    athlete_sport='football')
        FootballProfile.objects.create(patient=p, football_level=level, plyometric_cleared='high_load')
        p = PatientProfile.objects.get(pk=p.pk)
        pair = CONTRAST_PAIRS[0]

        def extras(gated):
            ws = [{'exercise_id': pair['strength_exercise'], 'movement_pattern': 'squat',
                   'sets': 3, 'notes': ''}]
            token = eng._HEAT_GATE.set(gated)
            try:
                return eng._apply_football_principles(p, ws, {}, [], 1.0)
            finally:
                eng._HEAT_GATE.reset(token)
        self.assertIn('contrast', [e.get('football_tag') for e in extras(False)])
        self.assertNotIn('contrast', [e.get('football_tag') for e in extras(True)])

    def test_asymmetry_extra_sets_held(self):
        from strength_app import v1_prescription_engine as eng
        src = __import__('inspect').getsource(eng.generate_v1_session)
        self.assertIn("extra = 0 if _no_increase() else asym_data.get('extra_sets_weak', 0)", src)


class _Gate:
    def test_invariant_gate_on_never_higher_and_keeps_every_ease(self):
        checked = differ = eased = 0
        for i, prof, phase, light, football in states():
            with self.subTest(state=i, phase=phase, light=light, football=football, **prof):
                extra = dict(prof)
                if football:
                    extra.update(athlete_tier_eligible=True, athlete_tier_active=True,
                                 athlete_sport='football')
                p = athlete('Iv%d' % i, 'outdoor', **extra)
                if football:
                    FootballProfile.objects.create(patient=p, football_level=football,
                                                   plyometric_cleared='high_load')
                PeriodisationState.objects.create(patient=p, current_phase=phase)
                on = plan_with(p, 'missing', light)
                off = plan_with(p, None, light)
                if on.get('status') == 'stopped' or off.get('status') == 'stopped':
                    continue
                off_by_id = {e['exercise_id']: e for e in off['working_sets']}
                on_ids = [e['exercise_id'] for e in on['working_sets']]
                self.assertLessEqual(len(on_ids), len(off_by_id))
                self.assertTrue(set(on_ids) <= set(off_by_id), set(on_ids) - set(off_by_id))
                for e in on['working_sets']:
                    o = off_by_id[e['exercise_id']]
                    for k in ('sets', 'reps', 'capability_level', 'sets_weak_side'):
                        if e.get(k) is not None and o.get(k) is not None:
                            self.assertLessEqual(e[k], o[k], (e['exercise_id'], k))
                self.assertLessEqual(sum(e['sets'] for e in on['working_sets']),
                                     sum(e['sets'] for e in off['working_sets']))
                on_notes, off_notes = ' | '.join(notes(on)), notes(off)
                for n in off_notes:
                    if any(k in n for k in EASE_NOTES):
                        self.assertIn(n.split(':')[0], on_notes, n)
                for k in INCREASE_NOTES:
                    self.assertNotIn(k, on_notes)
                checked += 1
                differ += on['working_sets'] != off['working_sets']
                eased += any(k in ' '.join(off_notes) for k in EASE_NOTES)
        self.assertGreaterEqual(checked, 20)
        self.assertGreaterEqual(differ, 5)  # the gate does hold some increases back
        self.assertGreaterEqual(eased, 5)  # and eases were there to keep

    def test_indoor_plan_unchanged_and_no_gate_note(self):
        for loc in [l for l in LOCATIONS if l not in env.OUTDOOR_LOCATIONS]:
            with self.subTest(loc=loc):
                p = athlete('Id' + loc[:3], loc)
                self.assertIsNone(env.heat_gate(p))
                with mock.patch(TL_PATCH, return_value='green'):
                    a = generate_v1_session(PatientProfile.objects.get(pk=p.pk))
                    with mock.patch(GATE_PATCH, return_value=None):
                        b = generate_v1_session(PatientProfile.objects.get(pk=p.pk))
                self.assertEqual(a['working_sets'], b['working_sets'])
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                self.assertNotContains(self.client.get(reverse('v1_session_overview')), 'data-heat-gate')

    def test_outdoor_session_runs_with_the_ask_note(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('Od' + loc[:2], loc)
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                r = self.client.get(reverse('v1_session_overview'))
                self.assertTemplateUsed(r, 'strength_app/v1_session_overview.html')  # not stopped
                self.assertContains(r, escape(env.GATE_TEXT['missing']))
                heat(p, wbgt='27.5', measured=False)
                r = self.client.get(reverse('v1_session_overview'))
                self.assertContains(r, escape(env.GATE_TEXT['no_step']))
                self.assertFalse(sa.decide(p)['lane'] == sa.RED)

    def test_red_hold_back_and_red_aqi_still_win(self):
        cases = {'red': dict(absolute_stop=True), 'back': dict(red_flags_json=['knee_pain_patellofemoral'])}
        for name in ('red', 'hold', 'back', 'air'):
            with self.subTest(lane=name):
                p = athlete('W' + name, 'outdoor', **cases.get(name, {}))
                if name == 'hold':
                    av.place_hold(p, role=av.SYSTEM, reason='x')
                if name == 'air':
                    read(p, 350)
                p.refresh_from_db()
                data = generate_v1_session(p)
                self.assertEqual(data['status'], 'stopped')
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                r = self.client.get(reverse('v1_session_overview'), follow=True)
                self.assertNotContains(r, 'data-heat-gate')

    def test_gate_words(self):
        for line in env.GATE_TEXT.values():
            for w in ('clear', 'cleared', 'clearance', 'diagnos', 'doctor'):
                self.assertNotIn(w, line.lower())
            self.assertEqual([c for c in line if c.isdigit()], [])


@override_settings(RTP_ENABLED=False)
class TestGateRtpOff(_Gate, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestGateRtpOn(_Gate, TestCase):
    pass
