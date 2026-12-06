"""Build step 5 fix 1 (research/E/step45_review.md findings 1-2, A s1_21).

1. The therapist alert is true for the safety arbiter's lane: back -> 3b
   text; hold -> paused-by-hold text; every red lane -> no alert and no row.
2. /generate-report/ saves no ProgressReport for a stopped user.
3. A stored under-18 with a self-reported injury key also sees the referral
   line (A s1_21). Shown only.
"""
from unittest import mock

from django.apps import apps
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import back_lane as bl
from strength_app.models import PatientProfile, ProgressReport
from strength_app.rtp.models import AvailabilityStatus
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient
from strength_app.v1_prescription_engine import generate_v1_session
from strength_app.youth import YOUTH_BLOCK_TEXT, YOUTH_REFERRAL_TEXT
from therapist_app.models import Alert

INJURY = 'ankle_sprain_acute'
_n = [0]


def _pid(tag):
    _n[0] += 1
    return ('F1%s%d' % (tag, _n[0]))[:20]


def rows():
    return sum(m._base_manager.count() for m in apps.get_models()
               if not m._meta.proxy and m._meta.managed)


def alerts(link):
    return Alert.objects.filter(link=link, alert_type=bl.HANDOFF_ALERT_TYPE)


class AlertBase:

    def linked(self, age=28, flags=(INJURY,)):
        p = make_patient(_pid('L'), age=age, red_flags_json=list(flags))
        link, _ = make_link(p, _pid('l'))
        return p, link

    def test_back_lane_keeps_3b_alert(self):
        p, link = self.linked()
        generate_v1_session(p)
        self.assertEqual(alerts(link).count(), 1)
        self.assertIn('Only a plan you publish will run', alerts(link).get().message)

    def test_hold_lane_says_paused(self):
        p, link = self.linked()
        AvailabilityStatus.objects.create(patient=p, medical_hold=True)
        generate_v1_session(p)
        msg = alerts(link).get().message
        self.assertIn('ankle', msg)
        self.assertIn('paused by a hold', msg)
        self.assertIn('will not run until the hold is cleared', msg)
        self.assertNotIn('Only a plan you publish will run', msg)

    def test_open_back_alert_turns_into_hold_alert(self):
        p, link = self.linked()
        generate_v1_session(p)
        AvailabilityStatus.objects.create(patient=p, medical_hold=True)
        generate_v1_session(p)
        self.assertEqual(alerts(link).count(), 1)
        self.assertIn('paused by a hold', alerts(link).get().message)

    def test_hold_read_error_says_paused(self):
        p, link = self.linked()
        with mock.patch.object(AvailabilityStatus.objects, 'filter',
                               side_effect=DatabaseError('down')):
            generate_v1_session(p)
        self.assertIn('paused by a hold', alerts(link).get().message)

    def _assert_no_row(self, p, link, patch=None):
        before = rows()
        if patch:
            with patch:
                data = generate_v1_session(p)
                self.assertIsNone(bl.notify_therapist(p))
        else:
            data = generate_v1_session(p)
            self.assertIsNone(bl.notify_therapist(p))
        self.assertEqual(data['working_sets'], [])
        self.assertEqual(alerts(link).count(), 0)
        self.assertEqual(rows(), before)

    def test_red_lanes_write_nothing(self):
        for age in (16, 0, 101):
            p, link = self.linked(age=age)
            self._assert_no_row(p, link)
        p, link = self.linked(flags=(INJURY, 'hypertension'))
        self._assert_no_row(p, link)
        p, link = self.linked()
        PatientProfile.objects.filter(pk=p.pk).update(absolute_stop=True)
        p.refresh_from_db()
        self._assert_no_row(p, link)
        p, link = self.linked()
        self._assert_no_row(p, link, mock.patch(
            'strength_app.safety_arbiter._decide', side_effect=RuntimeError('x')))


@override_settings(RTP_ENABLED=False)
class AlertRtpOff(AlertBase, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class AlertRtpOn(AlertBase, TestCase):
    pass


class GenerateReportGated(TestCase):

    def _users(self):
        red = make_patient(_pid('R'), red_flags_json=['hypertension'])
        held = make_patient(_pid('H'))
        AvailabilityStatus.objects.create(patient=held, medical_hold=True)
        back = make_patient(_pid('B'), red_flags_json=[INJURY])
        return red, held, back, make_patient(_pid('Y'), age=16), make_patient(_pid('Z'), age=0)

    def test_stopped_users_save_no_report(self):
        for p in self._users():
            for method in ('get', 'post'):
                login(self.client, p)
                r = getattr(self.client, method)(reverse('generate_report'))
                self.assertEqual(r.status_code, 200, p.patient_id)
                self.assertFalse(ProgressReport.objects.filter(patient=p).exists(),
                                 (p.patient_id, method))

    def test_green_still_saves_one(self):
        p = make_patient(_pid('G'))
        login(self.client, p)
        r = self.client.post(reverse('generate_report'))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(ProgressReport.objects.filter(patient=p).count(), 1)


class YouthReferralLine(TestCase):

    def test_minor_with_injury_key_sees_referral(self):
        p = make_patient(_pid('M'), age=16, red_flags_json=[INJURY])
        before = rows()
        data = generate_v1_session(p)
        self.assertEqual(data['stop_reason'], YOUTH_BLOCK_TEXT + ' ' + YOUTH_REFERRAL_TEXT)
        self.assertEqual(rows(), before)

    def test_minor_without_injury_key_gets_age_text_only(self):
        p = make_patient(_pid('N'), age=16)
        self.assertEqual(generate_v1_session(p)['stop_reason'], YOUTH_BLOCK_TEXT)

    def test_referral_words(self):
        low = YOUTH_REFERRAL_TEXT.lower()
        self.assertIn('registered physiotherapist or doctor', low)
        for word in ('ankle', 'acl', 'ligament', 'tendon', 'sprain', 'disc'):
            self.assertNotIn(word, low)
        hold_msg = bl.handoff_message([INJURY], held=True).lower()
        for word in ('sprain', 'ligament', 'medical', 'heart', 'doctor', 'red flag'):
            self.assertNotIn(word, hold_msg)

    def test_new_words_in_mentor_queue(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        queue = open(os.path.join(root, 'docs', 'MENTOR_REVIEW_QUEUE.md'), encoding='utf-8').read()
        self.assertIn(YOUTH_REFERRAL_TEXT, queue)
        self.assertIn('Their training is paused by a hold. A plan you publish will not run '
                      'until the hold is cleared.', queue)
