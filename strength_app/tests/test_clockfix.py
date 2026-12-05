"""Clock fix: get_return_session_adjustments (v1_safety_logic.py:831-832)
must count days since the last session in local (IST) dates, from the
same clock as timezone.now, not the UTC date or the machine clock."""

from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.contrib.auth.hashers import make_password
from django.test import TestCase

from strength_app.models import PatientProfile, WorkoutSession
from strength_app.v1_safety_logic import get_return_session_adjustments

IST = ZoneInfo('Asia/Kolkata')
DAY = date(2026, 3, 10)
TIMES = ((0, 0), (0, 30), (5, 29), (5, 30), (12, 0), (23, 59))


def ist(d, h, m):
    return datetime(d.year, d.month, d.day, h, m, tzinfo=IST)


def frozen(h, m):
    return mock.patch('django.utils.timezone.now',
                      return_value=ist(DAY, h, m).astimezone(ZoneInfo('UTC')))


class ReturnAfterBreakLocalDateTests(TestCase):
    def setUp(self):
        self.patient = PatientProfile.objects.create(
            patient_id='CLKS1', name='Clock Fixture', phone='9000008882',
            age=28, goals='Strength', training_history='intermediate',
            password=make_password('pw12345'))
        self.ws = WorkoutSession.objects.create(
            patient=self.patient, total_exercises_completed=3)

    def _last_session(self, days_ago, h, m):
        WorkoutSession.objects.filter(pk=self.ws.pk).update(
            session_date=ist(DAY - timedelta(days=days_ago), h, m))

    def _adj(self, h, m):
        with frozen(h, m):
            return get_return_session_adjustments(self.patient)['adjustment']

    def test_day_11_is_gentle_return_at_0030_ist(self):
        # Last session 10 local days ago at 23:59 is still 'none'; 11 local
        # days ago at 00:01 is 'gentle_return' (UTC dates say 10 and 11).
        self._last_session(10, 23, 59)
        self.assertEqual(self._adj(0, 30), 'none')
        self._last_session(11, 0, 1)
        self.assertEqual(self._adj(0, 30), 'gentle_return')

    def test_day_11_is_gentle_return_at_1200_ist(self):
        self._last_session(10, 23, 59)
        self.assertEqual(self._adj(12, 0), 'none')
        self._last_session(11, 0, 1)
        self.assertEqual(self._adj(12, 0), 'gentle_return')

    def test_boundaries_all_times(self):
        # 23:59 the day before each edge and 00:01 on it: both must give the
        # local-day count, whatever the time now.
        cases = ((10, 'none'), (11, 'gentle_return'), (14, 'gentle_return'),
                 (15, 'moderate_return'), (57, 'full_reassessment'))
        for days, expected in cases:
            for sh, sm in ((0, 1), (23, 59)):
                self._last_session(days, sh, sm)
                for h, m in TIMES:
                    with self.subTest(days=days, session=f'{sh:02d}:{sm:02d}',
                                      now=f'{h:02d}:{m:02d}'):
                        self.assertEqual(self._adj(h, m), expected)

    def test_session_yesterday_is_none(self):
        self._last_session(1, 23, 59)
        for h, m in TIMES:
            with self.subTest(now=f'{h:02d}:{m:02d}'):
                self.assertEqual(self._adj(h, m), 'none')
