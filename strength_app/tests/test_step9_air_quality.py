"""Build step 9: air-quality rules E-A1 to E-A6 (build_order step 9;
round6_review #1, #2, #4, #5, #14). Band edges, locations, pitch tests and
lanes are read from the code (environment_safety, PatientProfile choices,
FOOTBALL_ASSESSMENT_TESTS, safety_arbiter), not typed by hand. Behaviour
classes run with RTP_ENABLED off and on.
"""
import json
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from strength_app import environment_safety as env
from strength_app import red_triggers as rt
from strength_app import safety_arbiter as sa
from strength_app.models import AirQualityReading, PatientProfile
from strength_app.rtp import availability as av
from strength_app.rtp.models import AvailabilityStatus, HoldRecord, ReferralRecord
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import _pid
from strength_app.v1_football_constants import FOOTBALL_ASSESSMENT_TESTS
from strength_app.v1_prescription_engine import generate_v1_session

LOCATIONS = [v for v, _ in PatientProfile.TRAINING_LOCATION_CHOICES]
BANNED = ('clear', 'cleared', 'clearance', 'diagnos')


def edges():
    """Every band's low and high end, and one past each, from AQI_BANDS."""
    vals = set()
    for _rule, lo, hi, _lvl, _txt in env.AQI_BANDS:
        vals |= {lo, hi, lo - 1, hi + 1}
    return sorted(vals)


def expected_row(aqi):
    rows = [r for r in env.AQI_BANDS if r[1] <= aqi <= r[2]]
    return rows[0] if rows else None


def red_values():
    return [v for v in edges() if expected_row(v) and expected_row(v)[3] == env.RED]


def read(p, aqi, day=None, entered=None, source='CPCB app'):
    today = timezone.localdate()
    return AirQualityReading.objects.create(
        patient=p, aqi=aqi, reading_date=day or today, source=source,
        entered_at=entered or timezone.now())


def athlete(tag, loc, **extra):
    return make_patient(_pid('Q' + tag), training_location=loc, **extra)


def no_q(**extra):
    data = {k: 'no' for k in rt.question_keys()}
    data.update(extra)
    return data


def plan_ids(data):
    return (data.get('status'), [e.get('exercise_id') for e in data.get('working_sets', [])],
            json.dumps(data.get('warmup', {}), sort_keys=True, default=str))


class TestBandsFromCode(TestCase):
    def test_bands_cover_0_to_500_in_order(self):
        rows = env.AQI_BANDS
        self.assertEqual([r[0] for r in rows], ['E-A1', 'E-A2', 'E-A3', 'E-A4'])
        self.assertEqual(rows[0][1], env.AQI_MIN)
        self.assertEqual(rows[-1][2], env.AQI_MAX)
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(a[2] + 1, b[1])
        self.assertEqual([r[3] for r in rows], [env.GREEN, env.AMBER, env.RED, env.RED])

    def test_every_edge(self):
        for v in edges() + [100, 101, 200, 201, 300, 301, 500]:
            with self.subTest(aqi=v):
                self.assertEqual(env.band(v), expected_row(v))
        for v in (100, 101, 200, 201, 300, 301, 500):
            self.assertIsNotNone(env.band(v))
        self.assertEqual(env.band(100)[0], 'E-A1')
        self.assertEqual(env.band(101)[0], 'E-A2')
        self.assertEqual(env.band(200)[0], 'E-A2')
        self.assertEqual(env.band(201)[0], 'E-A3')
        self.assertEqual(env.band(300)[0], 'E-A3')
        self.assertEqual(env.band(301)[0], 'E-A4')
        self.assertEqual(env.band(500)[0], 'E-A4')
        for bad in (-1, 501, None, '150', 150.0, True):
            self.assertIsNone(env.band(bad))

    def test_action_texts_carry_no_added_number(self):
        import re
        for rule, lo, hi, _lvl, text in env.AQI_BANDS:
            self.assertEqual(re.findall(r'\d+', text), [], rule)
            if rule in env.SHOWN:
                self.assertEqual(re.findall(r'\d+', env.SHOWN[rule].replace('{aqi}', '')), [], rule)
        self.assertIn('a mask does not change the lane', env.E_A6_ACTION)

    def test_outdoor_and_pitch_sets_come_from_the_code(self):
        self.assertTrue(set(env.OUTDOOR_LOCATIONS) <= set(LOCATIONS))
        self.assertEqual(set(env.OUTDOOR_LOCATIONS), {'outdoor', 'mixed'})
        pitch = {t['test_id'] for t in FOOTBALL_ASSESSMENT_TESTS
                 if t.get('pattern') in env.PITCH_PATTERNS}
        self.assertEqual(env.PITCH_TEST_IDS, pitch)
        self.assertEqual(pitch, {'sprint_test', 'cod_test'})


class TestInput(TestCase):
    def test_parse(self):
        today = timezone.localdate().isoformat()
        ok, err = env.parse_input('201', today, 'CPCB app')
        self.assertEqual((ok['aqi'], ok['source'], err), (201, 'CPCB app', ''))
        self.assertEqual(env.parse_input('', '', ''), (None, ''))
        for v in edges():
            with self.subTest(aqi=v):
                got, err = env.parse_input(str(v), today, 'x')
                self.assertEqual(got is not None, expected_row(v) is not None)
        bad = [('abc', today, 'x'), ('-1', today, 'x'), ('501', today, 'x'), ('150.5', today, 'x'),
               ('1e2', today, 'x'), (' ', today, 'x'), ('150', '', 'x'), ('150', 'yesterday', 'x'),
               ('150', today, ''), ('150', today, 'x' * (env.SOURCE_MAX + 1)), ('', today, 'x')]
        for args in bad:
            with self.subTest(args=args[:2]):
                self.assertEqual(env.parse_input(*args), (None, env.INPUT_ERROR_TEXT))

    def test_only_todays_reading_dated_today_counts(self):
        now, today = timezone.now(), timezone.localdate()
        cases = [('missing', None, None),
                 ('entered today, dated yesterday', today - timedelta(days=1), now),
                 ('entered yesterday, dated today', today, now - timedelta(days=1)),
                 ('entered yesterday, dated yesterday', today - timedelta(days=1), now - timedelta(days=1)),
                 ('entered today, dated tomorrow', today + timedelta(days=1), now)]
        for name, day, entered in cases:  # one athlete each: only one reading in play
            with self.subTest(case=name):
                p = athlete('cur', 'outdoor')
                if day is not None:
                    read(p, 250, day=day, entered=entered)
                self.assertIsNone(env.current_reading(p))
                self.assertIsNone(env.air_stop(p))
                self.assertEqual(env.air_note(p), env.MISSING_TEXT)
        p = athlete('cur', 'outdoor')
        good = read(p, 250)
        self.assertEqual(env.current_reading(p).pk, good.pk)
        read(p, 90, day=today - timedelta(days=2))  # the newest entry decides
        self.assertIsNone(env.current_reading(p))


class _Air:
    def test_stop_by_location_and_edge(self):
        for loc in LOCATIONS:
            for v in [e for e in edges() if expected_row(e)]:
                with self.subTest(loc=loc, aqi=v):
                    p = athlete('L', loc)
                    read(p, v)
                    stop = env.air_stop(p)
                    want = expected_row(v)[3] == env.RED and loc in env.OUTDOOR_LOCATIONS
                    self.assertEqual(stop is not None, want)
                    if want:
                        self.assertEqual(stop['rule_id'], expected_row(v)[0])
                    self.assertEqual(env.air_stop(p, pitch=True) is not None,
                                     expected_row(v)[3] == env.RED)

    def test_outdoor_red_day_stops_the_session_without_referral_or_hold(self):
        for loc in env.OUTDOOR_LOCATIONS:
            for v in red_values():
                with self.subTest(loc=loc, aqi=v):
                    p = athlete('R', loc)
                    read(p, v)
                    data = generate_v1_session(p)
                    self.assertEqual((data['status'], data['safety_lane'], data['working_sets']),
                                     ('stopped', env.AIR_LANE, []))
                    self.assertNotEqual(sa.decide(p)['lane'], sa.RED)
                    login(self.client, p)
                    self.client.post(reverse('presession_check'), data=no_q())
                    r = self.client.get(reverse('v1_session_overview'))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    self.assertContains(r, env.SHOWN[expected_row(v)[0]].format(aqi=v))
                    body = r.content.decode().lower()
                    self.assertNotIn('doctor', body)
                    self.assertNotIn('healthcare', body)
                    self.assertFalse(ReferralRecord.objects.filter(patient=p).exists())
                    self.assertFalse(HoldRecord.objects.filter(patient=p).exists())
                    self.assertFalse(AvailabilityStatus.objects.filter(patient=p, medical_hold=True).exists())
                    for name in ('v1_warmup', 'v1_conditioning_session'):
                        self.assertRedirects(self.client.get(reverse(name)),
                                             reverse('v1_session_overview'), fetch_redirect_response=False)
                    r = self.client.post(reverse('prescription'))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    self.assertContains(r, 'Air quality today')

    def test_no_session_row_written_on_a_red_day_outdoor(self):
        from strength_app import presession as ps
        from strength_app.models import StretchSession, WorkoutSession
        self.assertEqual(ps.AIR_WRITE_ROUTES, ps.WRITE_ROUTES - ps.THERAPIST_ROUTES
                         - {'v1_post_session_feedback'})

        def rows():
            return WorkoutSession.objects.count() + StretchSession.objects.count()
        for loc in LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('S', loc)
                read(p, 250)
                login(self.client, p)
                before = rows()
                for name in sorted(ps.AIR_WRITE_ROUTES):
                    self.client.post(reverse('presession_check'), data=no_q())
                    r = self.client.post(reverse(name), data=json.dumps({'exercise_index': 0}),
                                         content_type='application/json')
                    self.client.get(reverse(name))
                    if loc in env.OUTDOOR_LOCATIONS:
                        self.assertIn(r.status_code, (200, 403), name)
                if loc in env.OUTDOOR_LOCATIONS:
                    self.assertEqual(rows(), before)
                # Post-session feedback is never refused for AQI (a pain report).
                self.client.post(reverse('presession_check'), data=no_q())
                r = self.client.post(reverse('v1_post_session_feedback'), data={'rpe': 5})
                self.assertNotEqual(r.status_code, 403)

    def test_indoor_plan_unchanged_at_red(self):
        for loc in [l for l in LOCATIONS if l not in env.OUTDOOR_LOCATIONS]:
            with self.subTest(loc=loc):
                p = athlete('I', loc)
                before = plan_ids(generate_v1_session(p))
                for v in red_values():
                    AirQualityReading.objects.filter(patient=p).delete()
                    read(p, v)
                    self.assertEqual(plan_ids(generate_v1_session(p)), before)
                    self.assertIsNone(env.air_stop(p))
                    self.assertEqual(env.air_note(p), '')
                login(self.client, p)
                self.client.post(reverse('presession_check'), data=no_q())
                r = self.client.get(reverse('v1_session_overview'))
                self.assertTemplateUsed(r, 'strength_app/v1_session_overview.html')
                self.assertNotContains(r, 'Air quality today')
                self.assertFalse(ReferralRecord.objects.filter(patient=p).exists())
                self.assertFalse(HoldRecord.objects.filter(patient=p).exists())
                self.assertNotContains(r, 'doctor')

    def test_amber_eases_outdoor_only_and_missing_is_a_note(self):
        amber = [v for v in edges() if expected_row(v) and expected_row(v)[3] == env.AMBER]
        today = timezone.localdate()
        for loc in LOCATIONS:
            outdoor = loc in env.OUTDOOR_LOCATIONS
            for case in ['missing', 'other_date', 'green'] + ['amber%d' % v for v in amber]:
                with self.subTest(loc=loc, case=case):
                    p = athlete('A', loc)
                    if case == 'other_date':
                        read(p, 350, day=today - timedelta(days=1))
                    elif case == 'green':
                        read(p, 100)
                    elif case.startswith('amber'):
                        read(p, int(case[5:]))
                    want = ''
                    if outdoor and case in ('missing', 'other_date'):
                        want = env.MISSING_TEXT
                    elif outdoor and case.startswith('amber'):
                        want = env.SHOWN['E-A2'].format(aqi=int(case[5:]))
                    self.assertEqual(env.air_note(p), want)
                    self.assertIsNone(env.air_stop(p))  # missing never blocks
                    self.assertEqual(generate_v1_session(p)['status'] != 'stopped', True)
                    if outdoor and case in ('missing', 'amber200'):
                        login(self.client, p)
                        self.client.post(reverse('presession_check'), data=no_q())
                        r = self.client.get(reverse('v1_session_overview'))
                        self.assertTemplateUsed(r, 'strength_app/v1_session_overview.html')
                        self.assertContains(r, escape(want))

    def test_presession_input(self):
        p = athlete('P', 'outdoor')
        login(self.client, p)
        today = timezone.localdate().isoformat()
        page = self.client.get(reverse('presession_check'))
        self.assertContains(page, 'name="aqi"')
        for word in ('mask', 'n95'):
            self.assertNotIn(word, page.content.decode().lower())
        for bad in ('501', '-1', 'abc', '150.5'):
            r = self.client.post(reverse('presession_check'),
                                 data=no_q(aqi=bad, aqi_date=today, aqi_source='CPCB app'))
            self.assertContains(r, env.INPUT_ERROR_TEXT)
            self.assertFalse(self.client.session.get('presession_pass'))
        self.assertFalse(AirQualityReading.objects.filter(patient=p).exists())
        r = self.client.post(reverse('presession_check'), data=no_q(aqi_date=today))
        self.assertEqual(r.status_code, 302)  # optional: blank gives a pass, no reading
        self.assertFalse(AirQualityReading.objects.filter(patient=p).exists())
        # E-A6: an offered mask changes nothing.
        r = self.client.post(reverse('presession_check'),
                             data=no_q(aqi='250', aqi_date=today, aqi_source='CPCB app',
                                       mask='n95', n95='yes', override='1'))
        self.assertEqual(r.status_code, 302)
        row = AirQualityReading.objects.get(patient=p)
        self.assertEqual((row.aqi, row.source), (250, 'CPCB app'))
        r = self.client.get(reverse('v1_session_overview'))
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertContains(r, env.SHOWN['E-A3'].format(aqi=250))

    def test_red_hold_and_back_lanes_beat_aqi(self):
        cases = {
            'red': lambda p: av.place_red_hold(p, 'x', rule_id='E-O2'),
            'hold': lambda p: av.place_hold(p, role=av.SYSTEM, reason='x'),
            'back': lambda p: PatientProfile.objects.filter(pk=p.pk).update(
                red_flags_json=['knee_pain_patellofemoral']),
        }
        lanes = {'red': sa.RED, 'hold': sa.HOLD, 'back': sa.BACK}
        self.assertEqual(set(lanes.values()), set(sa.STOP_LANES))
        for name, setup in cases.items():
            with self.subTest(lane=name):
                p = athlete('W' + name, 'outdoor')
                read(p, 350)
                setup(p)
                p.refresh_from_db()
                d = sa.decide(p)
                self.assertEqual(d['lane'], lanes[name])
                data = generate_v1_session(p)
                self.assertEqual(data['safety_lane'], d['lane'])
                self.assertEqual(data['stop_reason'], d['text'])
                login(self.client, p)
                r = self.client.get(reverse('v1_session_overview'))
                self.assertNotContains(r, 'Air quality today')

    def test_e_a5_routing_unchanged(self):
        e_a5 = [(k, r) for k, r, _ in rt.HEART_QUESTIONS if r == 'E-A5']
        self.assertEqual(len(e_a5), 1)
        key = e_a5[0][0]
        p = athlete('H', 'outdoor')
        read(p, 350)
        login(self.client, p)
        r = self.client.post(reverse('presession_check'),
                             data={**no_q(), key: 'yes', 'aqi': '350', 'aqi_source': 'CPCB app',
                                   'aqi_date': timezone.localdate().isoformat()})
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertContains(r, 'Please speak with your doctor.')
        rec = HoldRecord.objects.get(patient=p)
        self.assertEqual((rec.kind, rec.rule_id), (HoldRecord.HEART, 'E-A5'))
        self.assertEqual(sa.decide(p)['lane'], sa.RED)
        self.assertEqual(generate_v1_session(p)['safety_lane'], sa.RED)
        # Red AQI alone opens no hold and no referral.
        q = athlete('H2', 'outdoor')
        read(q, 350)
        generate_v1_session(q)
        self.assertFalse(HoldRecord.objects.filter(patient=q).exists())
        self.assertFalse(ReferralRecord.objects.filter(patient=q).exists())

    def test_pitch_tests_stop_for_every_location_on_red(self):
        idx = {t['test_id']: i for i, t in enumerate(FOOTBALL_ASSESSMENT_TESTS)}
        for loc in ('gym', 'outdoor'):
            with self.subTest(loc=loc):
                p = athlete('F' + loc[:2], loc, athlete_tier_eligible=True,
                            athlete_tier_active=True, athlete_sport='football')
                read(p, 250)
                login(self.client, p)
                for test_id, i in idx.items():
                    r = self.client.get(reverse('football_assessment_execute', args=[i]) + '?side=left')
                    s = self.client.post(reverse('football_save_test_result'),
                                         data=json.dumps({'test_index': i, 'raw_value': '3', 'score': 3,
                                                          'side': 'left'}),
                                         content_type='application/json')
                    if test_id in env.PITCH_TEST_IDS:
                        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                        self.assertContains(r, env.SHOWN['E-A3'].format(aqi=250))
                        self.assertNotContains(r, 'doctor')
                        self.assertEqual(s.status_code, 403)
                        self.assertEqual(s.json()['safety_lane'], env.AIR_LANE)
                    else:
                        self.assertTemplateNotUsed(r, 'strength_app/v1_stopped.html')
                        self.assertNotEqual(s.status_code, 403)


@override_settings(RTP_ENABLED=False)
class TestAirRtpOff(_Air, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestAirRtpOn(_Air, TestCase):
    pass


class TestAirWords(TestCase):
    def test_every_new_string_and_page(self):
        texts = list(env.SHOWN.values()) + [env.MISSING_TEXT, env.INPUT_ERROR_TEXT]
        for t in texts:
            low = t.lower()
            for w in BANNED + ('doctor', 'referral', 'refer '):
                self.assertNotIn(w, low, t)
        today = timezone.localdate().isoformat()
        p = athlete('T', 'outdoor')
        login(self.client, p)
        pages = [self.client.get(reverse('presession_check')),
                 self.client.post(reverse('presession_check'),
                                  data=no_q(aqi='999', aqi_date=today, aqi_source='x'))]
        for v in red_values():
            AirQualityReading.objects.filter(patient=p).delete()
            read(p, v)
            pages.append(self.client.get(reverse('v1_session_overview')))
            pages.append(self.client.get(reverse('v1_dashboard')))
        AirQualityReading.objects.filter(patient=p).delete()
        read(p, 150)
        pages.append(self.client.get(reverse('v1_session_overview')))
        for r in pages:
            body = r.content.decode().lower()
            for w in BANNED:
                self.assertNotIn(w, body.split('<main', 1)[-1] if '<main' in body else body, w)
            if b'Air quality today: AQI' in r.content and 'v1_stopped.html' in [t.name for t in r.templates]:
                self.assertNotIn('doctor', body)
                foot = body.split('opacity-70 mb-6', 1)[1].split('</p>', 1)[0]
                self.assertEqual(foot.strip(), '')
