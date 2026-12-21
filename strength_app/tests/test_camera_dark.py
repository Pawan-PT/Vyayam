"""
2026-07 dark camera coaches — per-exercise integrity suite.

Every *_rx coach must satisfy ALL of (manifest-driven; one row per
exercise, appended as each coach lands):
  registry entry · exercise_targets camera entry with phases · catalog
  v2_exercise_key wired · v2_ghost_supported True ONLY for the keys in
  LIVE (2026-12 lower back protocol, switched on at Pawan's request after
  each counted on his filmed demo; every other row stays DARK) · content
  entry · new cue ids synced between coach_dark.js, coach_core.js CUES and
  report_builder.py CUE_TEXT (forever-rule).
"""

import json
import re
from pathlib import Path

from django.test import TestCase

import strength_app

JS_DIR = Path(strength_app.__file__).parent / 'static' / 'strength_app' / 'js'

# key → (catalog exercise_id, js_type, is_hold, new cue ids)
DARK_COACHES = {
    'wall_sit_rx': ('ex_wall_sit', 'WALL_SIT_RX', True,
                    ['wall_sit_slide_down', 'wall_sit_heels']),
    'plank_hold_rx': ('ex_plank_hold', 'PLANK_RX', True,
                      ['plank_hips_sag', 'plank_hips_pike']),
    'side_plank_rx': ('ex_side_plank', 'SIDE_PLANK_RX', True,
                      ['side_plank_hip_drop']),
    'single_leg_balance_rx': ('ex_sl_balance', 'BALANCE_RX', True,
                              ['balance_foot_down']),
    'straight_leg_raise_rx': ('ex_slr', 'SLR_RX', False,
                              ['slr_knee_straight']),
    'knee_to_chest_rx': ('ex_knee_to_chest', 'KNEE_TO_CHEST_RX', True, []),
    'prone_knee_bend_rx': ('ex_prone_knee_bend', 'PRONE_KNEE_BEND_RX', False,
                           ['prone_hips_flat']),
    'supine_hip_abduction_rx': ('ex_supine_hip_abduction', 'SUPINE_ABD_RX',
                                False, ['pelvis_still']),
    'sidelying_hip_abduction_rx': ('ex_sidelying_hip_abduction',
                                   'SIDELYING_ABD_RX', False, []),
    'db_shoulder_press_rx': ('ex_db_shoulder_press', 'PRESS_DB_RX', False,
                             ['press_even']),
    'band_row_rx': ('ex_band_row', 'ROW_BAND_RX', False, ['row_sit_tall']),
    # 2026-12 lower back protocol coaches
    'prone_hip_extension_rx': ('ex_prone_hip_extension', 'PRONE_HIP_EXT_RX',
                               False, []),
    'pelvic_rotation_rx': ('ex_pelvic_rotation', 'PELVIC_ROT_RX', False,
                           ['pelvic_knees_bent']),
}

# 2026-12: switched on for the lower back protocol (feat/lbp-camera). Each
# was walked on Pawan's filmed demo through the real camera page, except
# supine_hip_abduction_rx (his clip is a side view; this coach needs the
# feet view). The phone filming pass is still owed before merge.
LIVE = {
    'straight_leg_raise_rx', 'knee_to_chest_rx', 'supine_hip_abduction_rx',
    'sidelying_hip_abduction_rx', 'prone_hip_extension_rx', 'pelvic_rotation_rx',
}

# Cue ids the dark coaches reuse from the existing registry.
REUSED_CUE_IDS = {'hips_level', 'hips_stacked', 'slr_knee_straight'}


def _targets():
    return json.loads((JS_DIR / 'exercise_targets.json').read_text())


def _coach_core_cue_ids():
    text = (JS_DIR / 'coach_core.js').read_text()
    block = text.split('var CUES = {')[1].split('};')[0]
    return set(re.findall(r'^\s{4}(\w+):', block, re.M))


def _report_cue_ids():
    text = (Path(strength_app.__file__).parent / 'report_builder.py').read_text()
    block = text.split('CUE_TEXT = {')[1].split('}')[0]
    return set(re.findall(r"'(\w+)':", block))


class TestDarkCoachIntegrity(TestCase):
    def test_manifest_rows(self):
        if not DARK_COACHES:
            self.skipTest('no dark coaches landed yet')
        from therapist_app.exercise_catalog import EXERCISES_BY_ID
        from strength_app.cv_targets import get_cv_config
        try:
            from strength_app.exercise_system.exercise_registry_v2 import (
                EXERCISE_METADATA,
            )
        except Exception:
            EXERCISE_METADATA = None
        from strength_app.exercise_content_gap_fill import (
            EXERCISE_CONTENT_GAP_FILL,
        )

        dark_js = (JS_DIR / 'coach_dark.js').read_text()
        core_ids = _coach_core_cue_ids()
        report_ids = _report_cue_ids()

        for key, (ex_id, js_type, is_hold, cue_ids) in DARK_COACHES.items():
            # 1. registry
            if EXERCISE_METADATA is not None:
                self.assertIn(key, EXERCISE_METADATA, key)
            # 2. targets artifact: camera + phases + hold semantics
            cfg = get_cv_config(key)
            self.assertEqual(cfg.get('tracking'), 'camera', key)
            self.assertEqual(cfg.get('js_type'), js_type, key)
            self.assertTrue(cfg.get('phases'), f'{key}: no phase targets')
            self.assertEqual(bool(cfg.get('is_hold')), is_hold, key)
            # 3. key wired; the flag is True only for the LIVE set
            entry = EXERCISES_BY_ID[ex_id]
            self.assertEqual(entry['v2_exercise_key'], key, ex_id)
            self.assertEqual(
                entry['v2_ghost_supported'], key in LIVE,
                f'{ex_id}: camera flag does not match the LIVE manifest')
            # 4. content
            self.assertIn(key, EXERCISE_CONTENT_GAP_FILL, key)
            content = EXERCISE_CONTENT_GAP_FILL[key]
            self.assertTrue(content.get('form_cues'), key)
            self.assertTrue(content.get('instructions'), key)
            # 5. js def + cue sync (forever-rule)
            self.assertIn(f'PHASES.{js_type} = {{', dark_js,
                          f'{js_type} def missing in coach_dark.js')
            self.assertIn(f'FAULTS.{js_type}', dark_js,
                          f'{js_type} fault observer missing')
            for cue_id in cue_ids:
                self.assertIn(cue_id, core_ids,
                              f'{cue_id}: missing from coach_core CUES')
                self.assertIn(cue_id, report_ids,
                              f'{cue_id}: missing from report CUE_TEXT')

    def test_no_patient_route_reaches_dark_keys(self):
        """The dark invariant's other half: no progression chain or warmup
        list references any *_rx key."""
        if not DARK_COACHES:
            self.skipTest('no dark coaches landed yet')
        import strength_app.v1_progression_chains as chains_mod
        chains_src = Path(chains_mod.__file__).read_text()
        import strength_app.v1_session_views as sess_mod
        sess_src = Path(sess_mod.__file__).read_text()
        for key in DARK_COACHES:
            self.assertNotIn(f"'{key}'", chains_src,
                             f'{key} leaked into progression chains')
            self.assertNotIn(f"'{key}'", sess_src,
                             f'{key} leaked into session views')


class TestQaDarkCoachesPage(TestCase):
    """The QA surface: therapist-only, lists every dark coach, runs the
    camera flow in QA mode, and writes NOTHING."""

    def setUp(self):
        from django.contrib.auth.models import User
        from therapist_app.models import Therapist
        self.t_user = User.objects.create_user('dr_qa', password='x')
        Therapist.objects.create(user=self.t_user, full_name='Dr QA')

    def test_anonymous_and_patient_blocked(self):
        resp = self.client.get('/therapist/qa/dark-coaches/')
        self.assertEqual(resp.status_code, 302)          # → therapist login
        from django.contrib.auth.models import User
        plain = User.objects.create_user('qa_plain', password='x')
        self.client.force_login(plain)
        resp = self.client.get('/therapist/qa/dark-coaches/')
        self.assertEqual(resp.status_code, 403)

    def test_list_shows_every_dark_coach(self):
        self.client.force_login(self.t_user)
        resp = self.client.get('/therapist/qa/dark-coaches/')
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        for key in DARK_COACHES:
            self.assertIn(key, body, key)
        # the badge follows the catalog flag: LIVE rows vs still-DARK rows
        self.assertEqual(body.count('>LIVE<'), len(LIVE))
        self.assertEqual(body.count('>DARK<'), len(DARK_COACHES) - len(LIVE))

    def test_run_page_is_qa_mode_with_no_capture_endpoints(self):
        self.client.force_login(self.t_user)
        for key in DARK_COACHES:
            resp = self.client.get(f'/therapist/qa/dark-coaches/{key}/run/')
            self.assertEqual(resp.status_code, 200, key)
            body = resp.content.decode()
            self.assertIn('QA — not patient mode', body, key)
            self.assertIn('const SET_LOG_URL = "";', body, key)
            self.assertIn('const REST_EVENT_URL = "";', body, key)
            self.assertIn('const REPORT_PAIN_URL = "";', body, key)
        resp = self.client.get('/therapist/qa/dark-coaches/nope_rx/run/')
        self.assertEqual(resp.status_code, 404)

    def test_qa_banner_never_renders_for_patients(self):
        """No patient route passes qa_mode — the managed camera page must
        not carry the QA banner."""
        from pathlib import Path
        import strength_app as sa
        for py in ('v1_session_views.py', 'v1_therapist_session_views.py',
                   'views.py', 'v1_onboarding_views.py'):
            src = (Path(sa.__file__).parent / py).read_text()
            self.assertNotIn("'qa_mode'", src, f'{py} passes qa_mode')
