"""Build step 5: the safety arbiter (research/E/build_order.md step 5;
E-O3, E-O8). Order: red > hold > back > amber > green.

red   = absolute_stop, back_lane() doctor lane, or youth_block()
hold  = AvailabilityStatus.medical_hold, read directly (RTP flag on or off)
back  = back_lane() therapist lane
amber = an existing modifier applies (labelled only)
Every class runs with RTP_ENABLED off and on. Minors are made with
objects.create (validators do not run on save()).
"""
import ast
import itertools
import os
from unittest import mock

from django.db import DatabaseError
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from strength_app import back_lane as bl
from strength_app import safety_arbiter as sa
from strength_app.models import (
    PatientProfile, SessionFeedback, WorkoutSession,
)
from strength_app.rtp.config import ATHLETE_HOLD_TEXT
from strength_app.rtp.models import AvailabilityStatus
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient, pass_presession
from strength_app.utils import generate_prescription
from strength_app.v1_prescription_engine import generate_v1_session
from strength_app.youth import YOUTH_BLOCK_TEXT, YOUTH_REFERRAL_TEXT
from therapist_app.models import Alert

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCTOR_KEY, INJURY_KEY = 'hypertension', 'ankle_sprain_acute'
AMBER_PATCH = 'strength_app.v1_prescription_engine._get_last_traffic_light'
_n = [0]


def _pid(tag):
    _n[0] += 1
    return ('A5%s%d' % (tag, _n[0]))[:20]


def hold(p):
    AvailabilityStatus.objects.update_or_create(
        patient=p, defaults={'medical_hold': True})


def expected(absolute, doctor, youth, held, injury, amber):
    if absolute or doctor or youth:
        return sa.RED
    if held:
        return sa.HOLD
    if injury:
        return sa.BACK
    if amber:
        return sa.AMBER
    return sa.GREEN


class ArbiterBase:

    def test_order_constant(self):
        self.assertEqual(sa.ORDER, ('red', 'hold', 'back', 'amber', 'green'))
        self.assertEqual(sa.STOP_LANES, ('red', 'hold', 'back'))

    def test_full_precedence_matrix(self):
        """All 64 combinations of the six inputs, red/hold/back/amber/green
        in every mix."""
        for combo in itertools.product((False, True), repeat=6):
            absolute, doctor, youth, held, injury, amber = combo
            flags = ([DOCTOR_KEY] if doctor else []) + ([INJURY_KEY] if injury else [])
            p = make_patient(_pid('M'), age=15 if youth else 28,
                             red_flags_json=flags, absolute_stop=absolute)
            if held:
                hold(p)
            with mock.patch(AMBER_PATCH, return_value='yellow' if amber else 'green'):
                d = sa.decide(p)
                data = generate_v1_session(p)
            want = expected(*combo)
            self.assertEqual(d['lane'], want, combo)
            if want in sa.STOP_LANES:
                self.assertEqual(data['status'], 'stopped', combo)
                self.assertEqual(data['working_sets'], [], combo)
                self.assertEqual(data['safety_lane'], want, combo)
                self.assertEqual(data['stop_reason'], d['text'], combo)
            else:
                self.assertNotEqual(data['status'], 'stopped', combo)

    def test_red_reasons_and_texts(self):
        p = make_patient(_pid('R'), absolute_stop=True, absolute_stop_reason='Chest pain')
        self.assertEqual(sa.decide(p)['reason'], 'absolute_stop')
        # Step 6a: the stored label is never shown; the doctor text is.
        self.assertEqual(sa.decide(p)['text'], sa.ABSOLUTE_STOP_DEFAULT)
        p = make_patient(_pid('R'), red_flags_json=[DOCTOR_KEY, INJURY_KEY])
        d = sa.decide(p)
        self.assertEqual((d['reason'], d['text']), ('doctor_lane', bl.DOCTOR_TEXT))
        self.assertEqual(d['back_lane']['lane'], bl.DOCTOR)
        p = make_patient(_pid('R'), age=16, red_flags_json=[INJURY_KEY])
        d = sa.decide(p)
        self.assertEqual((d['lane'], d['reason'], d['text']),
                         (sa.RED, 'youth_under_18',
                          YOUTH_BLOCK_TEXT + ' ' + YOUTH_REFERRAL_TEXT))
        self.assertIsNone(d['back_lane'])

    def test_hold_beats_back_no_therapist_plan(self):
        # UNRESOLVED -- HUMAN REVIEW: hold beats back (fail closed).
        p = make_patient(_pid('HB'), red_flags_json=[INJURY_KEY])
        make_link(p, _pid('hb'))
        hold(p)
        d = sa.decide(p)
        self.assertEqual(d['lane'], sa.HOLD)
        self.assertIsNone(d['back_lane'])  # no "open your therapist's plan" link
        login(self.client, p)
        r = self.client.get(reverse('therapist_session_today'))
        self.assertRedirects(r, reverse('v1_dashboard'), fetch_redirect_response=False)
        r = self.client.get(reverse('v1_dashboard'))
        self.assertNotEqual(r.get('Location'), reverse('therapist_session_today'))
        # The treating therapist is still told about the injury (step 3b).
        self.assertTrue(Alert.objects.filter(alert_type=bl.HANDOFF_ALERT_TYPE).exists())

    def test_therapist_lane_runs_only_the_published_plan(self):
        p = make_patient(_pid('TL'), red_flags_json=[INJURY_KEY])
        make_link(p, _pid('tl'))
        d = sa.decide(p)
        self.assertEqual((d['lane'], d['back_lane']['therapist_plan']), (sa.BACK, True))
        login(self.client, p)
        pass_presession(self.client)  # step 6b
        self.assertEqual(self.client.get(reverse('therapist_session_today')).status_code, 200)
        r = self.client.get(reverse('v1_dashboard'))
        self.assertEqual(r.get('Location'), reverse('therapist_session_today'))

    def test_doctor_lane_gets_no_therapist_plan(self):
        p = make_patient(_pid('DL'), red_flags_json=[DOCTOR_KEY, INJURY_KEY])
        make_link(p, _pid('dl'))
        login(self.client, p)
        r = self.client.get(reverse('therapist_session_today'))
        self.assertRedirects(r, reverse('v1_dashboard'), fetch_redirect_response=False)
        req = RequestFactory().post('/x/')
        r = bl.stop_response(req, p, as_json=True)
        self.assertEqual(r.status_code, 403)
        self.assertIn(b'"back_lane": "doctor"', r.content)

    def test_amber_is_labelled_and_the_engine_still_plans(self):
        p = make_patient(_pid('AM'))
        ws = WorkoutSession.objects.create(patient=p)
        SessionFeedback.objects.create(session=ws, patient=p,
                                       perceived_difficulty='too_hard')
        self.assertEqual(p.session_feedbacks.first().traffic_light, 'yellow')
        d = sa.decide(p)
        self.assertEqual((d['lane'], d['reason']), (sa.AMBER, 'last_session_light'))
        self.assertIsNone(bl.stop_response(RequestFactory().get('/x/'), p))
        self.assertNotEqual(generate_v1_session(p)['status'], 'stopped')

    def test_green_is_not_stopped(self):
        p = make_patient(_pid('GR'))
        self.assertEqual(sa.decide(p), {'lane': sa.GREEN, 'reason': 'none',
                                        'text': '', 'back_lane': None})
        self.assertIsNone(bl.stop_response(RequestFactory().get('/x/'), p))

    # --- every stop path -------------------------------------------------

    def test_stop_response_stops_red_and_hold(self):
        req = RequestFactory().get('/x/')
        red = make_patient(_pid('SR'), absolute_stop=True)
        held = make_patient(_pid('SH'))
        hold(held)
        minor = make_patient(_pid('SY'), age=15)
        for p, text in ((red, sa.ABSOLUTE_STOP_DEFAULT), (held, ATHLETE_HOLD_TEXT),
                        (minor, YOUTH_BLOCK_TEXT)):
            r = bl.stop_response(req, p)
            self.assertIsNotNone(r, p.patient_id)
            self.assertIn(text.encode(), r.content)
            j = bl.stop_response(req, p, as_json=True)
            self.assertEqual(j.status_code, 403)

    def test_legacy_prescription_stops_red_and_hold(self):
        red = make_patient(_pid('LR'), absolute_stop=True)
        held = make_patient(_pid('LH'))
        hold(held)
        minor = make_patient(_pid('LY'), age=15)
        for p in (red, held, minor):
            rx = generate_prescription(p)
            self.assertEqual([rx[k] for k in ('stretching', 'strength', 'cardio', 'balance')],
                             [[], [], [], []])
            self.assertIn(rx['meta']['safety_lane'], (sa.RED, sa.HOLD))

    def test_legacy_prescription_page_shows_stop(self):
        p = make_patient(_pid('LP'))
        hold(p)
        login(self.client, p)
        r = self.client.post(reverse('prescription'))
        self.assertContains(r, ATHLETE_HOLD_TEXT)

    def test_session_cached_before_flag_or_hold(self):
        for change in ('flag', 'hold', 'absolute'):
            p = make_patient(_pid('C'))
            login(self.client, p)
            pass_presession(self.client)  # step 6b
            self.client.get(reverse('v1_session_overview'))
            self.assertTrue(self.client.session['v1_session']['working_sets'], change)
            if change == 'flag':
                PatientProfile.objects.filter(pk=p.pk).update(red_flags_json=[INJURY_KEY])
            elif change == 'hold':
                hold(p)
            else:
                PatientProfile.objects.filter(pk=p.pk).update(absolute_stop=True)
            self.client.get(reverse('v1_session_overview'))
            self.assertEqual(self.client.session['v1_session']['status'], 'stopped', change)
            self.assertEqual(self.client.session['v1_session']['working_sets'], [], change)
            r = self.client.get(reverse('v1_execute_exercise', args=[0]))
            self.assertEqual(r.status_code, 302, change)

    def test_session_routes_stop_on_hold(self):
        p = make_patient(_pid('SV'))
        login(self.client, p)
        self.client.get(reverse('v1_session_overview'))
        hold(p)
        for name in ('v1_warmup', 'v1_cooldown', 'v1_post_session_feedback',
                     'v1_session_complete', 'v1_conditioning_session'):
            r = self.client.get(reverse(name))
            self.assertRedirects(r, reverse('v1_session_overview'),
                                 fetch_redirect_response=False, msg_prefix=name)
        r = self.client.get(reverse('v1_execute_warmup_exercise', args=[0]))
        self.assertEqual(r.status_code, 302)
        r = self.client.post(reverse('v1_save_exercise_result'), data='{}',
                             content_type='application/json')
        self.assertEqual(r.status_code, 403)

    def test_demo_ids_do_not_bypass(self):
        p = make_patient('DEMO_USER01', red_flags_json=[DOCTOR_KEY])
        login(self.client, p)
        self.client.get(reverse('v1_session_overview'))
        self.assertEqual(self.client.session['v1_session']['status'], 'stopped')
        PatientProfile.objects.filter(pk=p.pk).update(red_flags_json=[])
        hold(p)
        self.client.get(reverse('v1_session_overview'))
        self.assertEqual(self.client.session['v1_session']['status'], 'stopped')
        AvailabilityStatus.objects.filter(patient=p).update(medical_hold=False)
        pass_presession(self.client)  # step 6b
        self.client.get(reverse('v1_session_overview'))  # green demo still works
        self.assertEqual(self.client.session['v1_session']['meta']['patient_name'], p.name)
        self.assertTrue(self.client.session['v1_session']['working_sets'])

    # --- fail closed -----------------------------------------------------

    def test_arbiter_exception_fails_closed(self):
        p = make_patient(_pid('FX'))
        with mock.patch('strength_app.back_lane.back_lane', side_effect=RuntimeError('x')):
            d = sa.decide(p)
            data = generate_v1_session(p)
            rx = generate_prescription(p)
        self.assertEqual((d['lane'], d['reason'], d['text']),
                         (sa.RED, 'arbiter_error', sa.FAIL_CLOSED_TEXT))
        self.assertEqual((data['status'], data['working_sets']), ('stopped', []))
        self.assertEqual(rx['strength'], [])

    def test_missing_or_malformed_patient(self):
        for bad in (None, object(), 'P1', PatientProfile(patient_id='UNSAVED', age=30)):
            d = sa.decide(bad)
            self.assertEqual((d['lane'], d['text']), (sa.RED, sa.FAIL_CLOSED_TEXT), bad)

    def test_missing_or_out_of_range_age(self):
        for age in (None, 0, 17, 101, '30'):
            p = make_patient(_pid('AG'))
            p.age = age  # in memory: the column is NOT NULL
            d = sa.decide(p)
            self.assertEqual((d['lane'], d['text']), (sa.RED, YOUTH_BLOCK_TEXT), age)
            self.assertEqual(generate_v1_session(p)['working_sets'], [], age)

    def test_hold_read_error_is_a_hold(self):
        p = make_patient(_pid('HE'))
        with mock.patch.object(AvailabilityStatus.objects, 'filter',
                               side_effect=DatabaseError('down')):
            d = sa.decide(p)
        self.assertEqual((d['lane'], d['reason']), (sa.HOLD, 'hold_read_error'))

    def test_unknown_key_and_stray_string_are_red(self):
        for raw in (['not_a_known_key'], 'shoulder', {'x': 1}, 7):
            p = make_patient(_pid('UK'))
            PatientProfile.objects.filter(pk=p.pk).update(red_flags_json=raw)
            p.refresh_from_db()
            d = sa.decide(p)
            self.assertEqual((d['lane'], d['reason']), (sa.RED, 'doctor_lane'), raw)

    def test_under_18_never_reaches_age_caps(self):
        p = make_patient(_pid('U18'), age=15)
        with mock.patch('strength_app.v1_prescription_engine.get_age_bracket',
                        side_effect=AssertionError('AGE_CAPS reached')), \
                mock.patch('strength_app.v1_safety_logic.get_age_limits',
                           side_effect=AssertionError('age limits reached')):
            data = generate_v1_session(p)
        self.assertEqual((data['status'], data['safety_lane']), ('stopped', sa.RED))


@override_settings(RTP_ENABLED=False)
class ArbiterRtpOff(ArbiterBase, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class ArbiterRtpOn(ArbiterBase, TestCase):
    pass


class ShownWords(TestCase):

    BANNED = ('acl', 'rotator', 'disc', 'hernia', 'tendin', 'impingement',
              'patellofemoral', 'osteoporosis', 'hypertension', 'ligament',
              'tendon', 'cartilage', 'meniscus', 'cardiac', 'heart')

    def test_new_texts_name_no_diagnosis_or_tissue(self):
        for text in (ATHLETE_HOLD_TEXT, sa.FAIL_CLOSED_TEXT, YOUTH_BLOCK_TEXT):
            low = text.lower()
            for word in self.BANNED:
                self.assertNotIn(word, low, text)

    def test_hold_text_is_neutral_about_who_holds(self):
        self.assertIn('doctor or therapist treating you', ATHLETE_HOLD_TEXT)
        self.assertNotIn('check with your therapist', ATHLETE_HOLD_TEXT)

    def test_new_texts_are_in_the_mentor_queue(self):
        root = os.path.dirname(APP_DIR)
        with open(os.path.join(root, 'docs', 'MENTOR_REVIEW_QUEUE.md'), encoding='utf-8') as fh:
            queue = fh.read()
        for text in (ATHLETE_HOLD_TEXT, sa.FAIL_CLOSED_TEXT, YOUTH_BLOCK_TEXT):
            self.assertIn(text, queue)


class DataCollectorIsNotClinical(TestCase):
    """E-O8: no Bayesian engine exists; v1_data_collector only logs. It may
    never refer, hold, release, clear or flag."""

    CLINICAL = ('safety_arbiter.py', 'back_lane.py', 'youth.py', 'red_flag_map.py',
                'v1_safety_logic.py', 'v1_prescription_engine.py', 'utils.py',
                'v1_therapist_session_views.py')

    def _clinical_files(self):
        for name in self.CLINICAL:
            yield os.path.join(APP_DIR, name)
        rtp = os.path.join(APP_DIR, 'rtp')
        for name in os.listdir(rtp):
            if name.endswith('.py'):
                yield os.path.join(rtp, name)

    def test_no_clinical_module_imports_the_collector(self):
        for path in self._clinical_files():
            with open(path, encoding='utf-8', errors='replace') as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    names = [node.module or ''] + [a.name for a in node.names]
                elif isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                else:
                    continue
                self.assertFalse(any('v1_data_collector' in n for n in names), path)

    def test_collector_writes_no_clinical_state(self):
        with open(os.path.join(APP_DIR, 'v1_data_collector.py'), encoding='utf-8') as fh:
            src = fh.read()
        tree = ast.parse(src)
        written = set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr == 'objects'
                    and isinstance(node.value, ast.Name)):
                written.add(node.value.id)
        self.assertEqual(written, {'AnonymisedSessionLog'})
        for word in ('place_hold', 'lift_hold', 'medical_hold', 'Referral', 'red_flags',
                     'absolute_stop', 'RedFlagEvent', 'AvailabilityStatus', 'Clearance',
                     '.save(', 'update('):
            self.assertNotIn(word, src)
