"""Clock fix: TIME_ZONE is Asia/Kolkata (UTC+05:30). Between 00:00 and
05:30 IST the UTC date is one day behind the local date. Every "today"
in the therapist dashboard must be the local (IST) date, and every row
timestamp must be bucketed by its local date too.

Each test pins timezone.now to a fixed IST wall-clock time."""

import types
from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone as real_tz

from therapist_app import views
from therapist_app.models import (
    Prescription, SessionLog, Therapist, TherapistPatientLink,
)

IST = ZoneInfo('Asia/Kolkata')
DAY = date(2026, 3, 10)  # local "today" in every test

# Nearby inputs: start of day, the bug window, its last minute, the first
# minute UTC agrees, midday and the last minute of the day.
TIMES = ((0, 0), (0, 30), (5, 29), (5, 30), (12, 0), (23, 59))


def ist(d, h, m):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def frozen(d, h, m):
    """Patch timezone.now (also used by auto_now_add) to an IST time."""
    return mock.patch('django.utils.timezone.now',
                      return_value=ist(d, h, m).astimezone(ZoneInfo('UTC')))


class _PortableDate(date):
    # Test-only: views use '%b %-d', which Windows strftime rejects.
    # CI (Linux) renders it natively; this keeps the chart testable here.
    def strftime(self, fmt):
        return super().strftime(fmt.replace('%-d', str(self.day)))


def _portable_tz():
    """A stand-in for views.timezone whose dates format on Windows."""
    def _p(d):
        return _PortableDate(d.year, d.month, d.day)

    class _Now(datetime):
        def date(self):
            return _p(super().date())

    def now():
        n = real_tz.now()
        return _Now(n.year, n.month, n.day, n.hour, n.minute, n.second,
                    n.microsecond, tzinfo=n.tzinfo)

    return types.SimpleNamespace(
        now=now, localtime=real_tz.localtime,
        localdate=lambda value=None, timezone=None: _p(
            real_tz.localdate(value, timezone)))


class _Base(TestCase):
    def setUp(self):
        from strength_app.models import PatientProfile
        tu = User.objects.create_user(username='clk_t', password='pass')
        self.therapist = Therapist.objects.create(user=tu, full_name='Dr Clock')
        self.patient_user = User.objects.create_user(username='clk_p', password='pass')
        self.link = TherapistPatientLink.objects.create(
            therapist=self.therapist, patient=self.patient_user, status='active')
        self.profile = PatientProfile.objects.create(
            patient_id='CLK1', name='Clock Me', phone='9000008881',
            age=30, goals='Rehab', user=self.patient_user)


class PainFlagLocalDateTests(_Base):
    """views.py:141 (_compute_link_metrics) and :172 (_bulk_link_metrics)."""

    def _pain_now(self, h, m):
        from strength_app.models import PainEvent
        PainEvent.objects.all().delete()
        with frozen(DAY, h, m):
            PainEvent.objects.create(
                patient=self.profile, exercise_id='ex_bw_squat',
                pain_type='sharp', pain_severity=7, outcome='exercise_skipped')
            single = views._compute_link_metrics(self.link)
            bulk = views._bulk_link_metrics([self.link])[self.link.id]
        return single, bulk

    def test_pain_flag_fires_at_0030_ist(self):
        single, bulk = self._pain_now(0, 30)
        for name, m in (('single', single), ('bulk', bulk)):
            self.assertIn('Pain >5 last week', m['flags'], name)
            self.assertEqual(m['pain_trend_7d'][6], 7, name)

    def test_pain_flag_fires_at_1200_ist(self):
        single, bulk = self._pain_now(12, 0)
        for name, m in (('single', single), ('bulk', bulk)):
            self.assertIn('Pain >5 last week', m['flags'], name)
            self.assertEqual(m['pain_trend_7d'][6], 7, name)

    def test_pain_today_lands_in_today_slot_all_times(self):
        for h, m in TIMES:
            with self.subTest(time=f'{h:02d}:{m:02d}'):
                single, bulk = self._pain_now(h, m)
                self.assertEqual(single['pain_trend_7d'][6], 7)
                self.assertEqual(bulk['pain_trend_7d'][6], 7)

    def test_pain_yesterday_2359_lands_in_yesterday_slot(self):
        from strength_app.models import PainEvent
        with frozen(DAY - timedelta(days=1), 23, 59):
            PainEvent.objects.create(
                patient=self.profile, pain_severity=6, outcome='continued')
        for h, m in TIMES:
            with self.subTest(time=f'{h:02d}:{m:02d}'), frozen(DAY, h, m):
                single = views._compute_link_metrics(self.link)
                bulk = views._bulk_link_metrics([self.link])[self.link.id]
                self.assertEqual(single['pain_trend_7d'][5:], [6, 0])
                self.assertEqual(bulk['pain_trend_7d'][5:], [6, 0])


class SparklineLocalDateTests(_Base):
    """views.py:103 — sessions bucket by local date, matching local today."""

    def _sessions(self):
        from strength_app.models import WorkoutSession
        for when in (ist(DAY - timedelta(days=1), 23, 59), ist(DAY, 0, 1)):
            ws = WorkoutSession.objects.create(
                patient=self.profile, total_exercises_completed=3)
            WorkoutSession.objects.filter(pk=ws.pk).update(session_date=when)

    def _check(self, h, m):
        with frozen(DAY, h, m):
            single = views._compute_link_metrics(self.link)
            bulk = views._bulk_link_metrics([self.link])[self.link.id]
        self.assertEqual(single['sparkline_7d'][5:], [1, 1])
        self.assertEqual(bulk['sparkline_7d'][5:], [1, 1])

    def test_sparkline_at_0030_ist(self):
        self._sessions()
        self._check(0, 30)

    def test_sparkline_at_1200_ist(self):
        self._sessions()
        self._check(12, 0)

    def test_sparkline_all_times(self):
        self._sessions()
        for h, m in TIMES:
            with self.subTest(time=f'{h:02d}:{m:02d}'):
                self._check(h, m)


class ProgressChartLocalDateTests(_Base):
    """views.py:271 (today), :286 (pain by day), :309/:311 (compliance)."""

    def _logs(self):
        rx = Prescription.objects.create(link=self.link, week_number=1)
        for when, pain in ((ist(DAY - timedelta(days=1), 23, 59), 4),
                           (ist(DAY, 0, 1), 8)):
            log = SessionLog.objects.create(
                link=self.link, prescription=rx, overall_pain=pain)
            SessionLog.objects.filter(pk=log.pk).update(
                started_at=when, completed_at=when + timedelta(minutes=0))

    def _check(self, h, m):
        with frozen(DAY, h, m), mock.patch.object(views, 'timezone', _portable_tz()):
            charts = views._build_progress_charts(self.link)
        self.assertEqual(charts['pain']['labels'][-1], 'Mar 10')
        self.assertEqual(charts['pain']['values'][-2:], [4, 8])
        week = charts['compliance'][0]
        self.assertEqual((week['label'], week['completed']), ('This week', 2))

    def test_chart_at_0030_ist(self):
        self._logs()
        self._check(0, 30)

    def test_chart_at_1200_ist(self):
        self._logs()
        self._check(12, 0)

    def test_chart_all_times(self):
        self._logs()
        for h, m in TIMES:
            with self.subTest(time=f'{h:02d}:{m:02d}'):
                self._check(h, m)


class ProgramStartLocalDateTests(_Base):
    """views.py:701 (program_start on accept) and models.py:133
    (current_week) must both use the local date."""

    def _accept_at(self, h, m):
        pu = User.objects.create_user(username=f'clk_new_{h}_{m}', password='pass')
        link = TherapistPatientLink.objects.create(
            therapist=self.therapist, patient=pu, status='pending',
            full_name='New Patient', phone=f'90000{h:02d}{m:02d}77', age=30)
        self.client.force_login(self.therapist.user)
        with frozen(DAY, h, m):
            self.client.post(reverse('therapist_simulate_accept', args=[link.id]))
        link.refresh_from_db()
        return link

    def test_program_start_is_local_date_at_0030_ist(self):
        self.assertEqual(self._accept_at(0, 30).program_start, DAY)

    def test_program_start_is_local_date_at_1200_ist(self):
        self.assertEqual(self._accept_at(12, 0).program_start, DAY)

    def test_program_start_all_times(self):
        for h, m in TIMES:
            with self.subTest(time=f'{h:02d}:{m:02d}'):
                self.assertEqual(self._accept_at(h, m).program_start, DAY)

    def test_current_week_turns_on_local_day_7(self):
        self.link.program_start = DAY - timedelta(days=7)
        for h, m in TIMES:
            with self.subTest(time=f'{h:02d}:{m:02d}'), frozen(DAY, h, m):
                self.assertEqual(self.link.current_week, 2)
        with frozen(DAY - timedelta(days=1), 23, 59):
            self.assertEqual(self.link.current_week, 1)
        with frozen(DAY - timedelta(days=1), 0, 30):
            self.assertEqual(self.link.current_week, 1)
