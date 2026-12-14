"""Build step 9 fix 2 (step9_recheck finding 1).

On a red-AQI day an outdoor or mixed athlete's feedback writes only results
this same athlete saved today (timezone.localdate()) before today's reading
was entered. Older results, another athlete's results and unstamped results
are dropped; with none left, feedback writes nothing and shows the AQI stop.
Behaviour classes run with RTP_ENABLED off and on.
"""
import json
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from strength_app import environment_safety as env
from strength_app.models import ExerciseExecution, SessionFeedback, StretchSession, WorkoutSession
from strength_app.rtp.models import HoldRecord, ReferralRecord
from strength_app.tests.test_step3a_back_lane import login
from strength_app.tests.test_step9_air_quality import athlete, no_q, read

IST = ZoneInfo('Asia/Kolkata')
UTC = ZoneInfo('UTC')


def rows(p):
    return (WorkoutSession.objects.filter(patient=p).count(),
            ExerciseExecution.objects.filter(session__patient=p).count(),
            SessionFeedback.objects.filter(patient=p).count(),
            StretchSession.objects.filter(patient=p).count())


def frozen(dt_ist):
    """Freeze timezone.now at an IST wall time; the server clock reads UTC."""
    return mock.patch('django.utils.timezone.now', return_value=dt_ist.astimezone(UTC))


def body(pain=False):
    b = {'exercise_index': 0, 'exercise_id': 'goblet_squat', 'exercise_name': 'Goblet squat',
         'movement_pattern': 'squat', 'completed_sets': 3, 'reps_per_set': [8, 8, 8]}
    if pain:
        b.update(pain_reported=True, pain_type='aching', pain_location='knee', pain_severity=3)
    return json.dumps(b)


def stamped(pid, at):
    return {'exercise_id': 'goblet_squat', 'completed_sets': 3, 'prescribed_sets': 3,
            'completed_reps_per_set': [8, 8, 8], 'pain_reported': True, 'pain_severity': 3,
            'pain_location': 'knee', 'aqi_pid': pid, 'saved_at': at.isoformat()}


class _Fix2:
    def _start(self, tag, loc):
        p = athlete(tag, loc)
        login(self.client, p)
        self.client.post(reverse('presession_check'), data=no_q())
        return p

    def _inject(self, results, day=None):
        s = self.client.session
        s['v1_exercise_results'] = results
        if day is not None:
            s['v1_session_date'] = day
        s.save()

    def _feedback(self):
        self.client.post(reverse('presession_check'), data=no_q())
        return self.client.post(reverse('v1_post_session_feedback'),
                                data={'pain_reported': 'mild', 'pain_severity': '3',
                                      'pain_location': 'knee'})

    def _assert_stop_no_rows(self, p, r):
        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
        self.assertContains(r, 'Air quality today: AQI')
        self.assertNotContains(r, 'doctor')
        self.assertEqual(rows(p), (0, 0, 0, 0))
        self.assertFalse(HoldRecord.objects.filter(patient=p).exists())
        self.assertFalse(ReferralRecord.objects.filter(patient=p).exists())

    def test_yesterdays_results_plus_red_today_write_nothing(self):
        for loc in env.OUTDOOR_LOCATIONS:
            for stamp in ('yesterday', 'unstamped'):
                with self.subTest(loc=loc, stamp=stamp):
                    p = self._start('Y' + loc[:2] + stamp[:2], loc)
                    old = timezone.now() - timedelta(days=1)
                    res = stamped(p.pk, old)
                    if stamp == 'unstamped':
                        res.pop('aqi_pid')
                        res.pop('saved_at')
                    self._inject([res], day=(timezone.localdate() - timedelta(days=1)).isoformat())
                    read(p, 350)
                    self.client.get(reverse('v1_session_overview'))
                    self.assertEqual(self.client.session.get('v1_exercise_results'), [])  # refresh drops them
                    self._assert_stop_no_rows(p, self._feedback())
                    r = self.client.get(reverse('v1_session_complete'))
                    self.assertRedirects(r, reverse('v1_session_overview'), fetch_redirect_response=False)

    def test_stale_list_without_a_refresh_is_still_dropped(self):
        # The plan was cached today, so no refresh runs; feedback filters itself.
        p = self._start('Z', 'outdoor')
        self.client.get(reverse('v1_session_overview'))
        read(p, 350)
        self._inject([stamped(p.pk, timezone.now() - timedelta(days=1))])
        self._assert_stop_no_rows(p, self._feedback())

    def test_another_athletes_results_in_the_same_browser_write_nothing(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                self.client = self.client_class()  # one browser, two athletes
                a = self._start('Aa' + loc[:2], 'gym')
                self.client.get(reverse('v1_session_overview'))
                r = self.client.post(reverse('v1_save_exercise_result'), data=body(pain=True),
                                     content_type='application/json')
                self.assertEqual(r.status_code, 200)
                self.assertEqual(self._feedback().status_code, 302)  # A's own workout
                self.assertEqual(rows(a)[:3], (1, 1, 1))
                r = self.client.post(reverse('v1_save_exercise_result'), data=body(pain=True),
                                     content_type='application/json')  # A's unfinished result
                b = self._start('Bb' + loc[:2], loc)
                read(b, 201)
                self.client.get(reverse('v1_session_overview'))
                self._assert_stop_no_rows(b, self._feedback())
                r = self.client.get(reverse('v1_session_complete'))  # A's workout id is not B's
                self.assertRedirects(r, reverse('v1_session_overview'), fetch_redirect_response=False)
                self.assertEqual(rows(a)[:3], (1, 1, 1))

    def test_todays_pre_red_results_are_written_with_pain(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                p = self._start('T' + loc[:2], loc)
                self.client.get(reverse('v1_session_overview'))
                r = self.client.post(reverse('v1_save_exercise_result'), data=body(pain=True),
                                     content_type='application/json')
                self.assertEqual(r.status_code, 200)
                read(p, 300)
                self.client.get(reverse('v1_session_overview'))
                self.assertEqual(len(self.client.session['v1_exercise_results']), 1)
                r = self._feedback()
                self.assertEqual(r.status_code, 302)
                self.assertEqual(rows(p)[:3], (1, 1, 1))
                ex = ExerciseExecution.objects.get(session__patient=p)
                self.assertEqual((ex.pain_reported, ex.pain_severity, ex.pain_location), (True, 3, 'knee'))
                self.assertNotEqual(self.client.get(reverse('v1_session_complete')).get('Location'),
                                    reverse('v1_session_overview'))

    def test_result_saved_after_the_reading_entry_is_dropped(self):
        p = self._start('After', 'outdoor')
        read(p, 350)
        self._inject([stamped(p.pk, timezone.now() + timedelta(seconds=1))])
        self._assert_stop_no_rows(p, self._feedback())

    def test_0030_ist_with_the_server_clock_in_utc(self):
        day = timezone.localdate() + timedelta(days=3)
        late = datetime(day.year, day.month, day.day, 23, 50, tzinfo=IST) - timedelta(days=1)
        early = datetime(day.year, day.month, day.day, 0, 10, tzinfo=IST)
        reading = datetime(day.year, day.month, day.day, 0, 30, tzinfo=IST)
        # 23:50 IST yesterday and 00:30 IST today share one UTC date.
        self.assertEqual(late.astimezone(UTC).date(), reading.astimezone(UTC).date())
        for case, saved, want in (('yesterday 23:50 IST', late, (0, 0, 0)),
                                  ('today 00:10 IST', early, (1, 1, 1))):
            with self.subTest(case=case):
                self.client = self.client_class()  # one browser per athlete
                p = self._start('M' + case[:3], 'outdoor')
                with frozen(saved):
                    self.client.get(reverse('v1_session_overview'))
                    r = self.client.post(reverse('v1_save_exercise_result'), data=body(pain=True),
                                         content_type='application/json')
                    self.assertEqual(r.status_code, 200)
                with frozen(reading):
                    read(p, 350)
                    self._inject(self.client.session['v1_exercise_results'], day='2000-01-01')
                    self.client.get(reverse('v1_session_overview'))
                    r = self._feedback()
                    self.assertEqual(rows(p)[:3], want)
                    if want == (0, 0, 0):
                        self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    else:
                        ex = ExerciseExecution.objects.get(session__patient=p)
                        self.assertEqual((ex.pain_reported, ex.pain_severity), (True, 3))

    def test_gym_and_non_red_days_unchanged(self):
        for loc, aqi in (('gym', 350), ('outdoor', 150), ('outdoor', None)):
            with self.subTest(loc=loc, aqi=aqi):
                self.client = self.client_class()  # one browser per athlete
                p = self._start('U' + loc[:2] + str(aqi), loc)
                if aqi:
                    read(p, aqi)
                self.client.get(reverse('v1_session_overview'))
                r = self.client.post(reverse('v1_save_exercise_result'), data=body(),
                                     content_type='application/json')
                self.assertEqual(r.status_code, 200)
                self.assertEqual(self._feedback().status_code, 302)
                self.assertEqual(rows(p)[:3], (1, 1, 1))


@override_settings(RTP_ENABLED=False)
class TestFix2RtpOff(_Fix2, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestFix2RtpOn(_Fix2, TestCase):
    pass
