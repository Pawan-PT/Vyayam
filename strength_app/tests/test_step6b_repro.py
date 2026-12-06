"""Build step 6b repro. Written first and run on d809565, where every test
fails: no pre-session check exists, so a red-trigger "yes" before a session
opens no hold and a green user starts a session with no check.

Imports nothing new, so it runs on d809565. REPRO_KEYS mirrors
red_triggers.QUESTIONS; test_step6b_red_triggers checks they stay equal.
"""
from django.test import TestCase, override_settings

from strength_app.rtp.models import HoldRecord
from strength_app.tests.test_step3a_back_lane import login, make_patient

CHECK_URL = '/v1/session/check/'
REPRO_KEYS = [('pain_one_spot', 'E-F2'), ('pain_hop_toes', 'E-F3'), ('pain_shin_foot', 'E-F4'),
              ('knock_neck_limbs', 's4_02'), ('knock_head_feel', 's4_03'),
              ('knock_worse', 's4_04'), ('heat_feel', 's4_06')]


class _Repro:
    def test_repro_each_trigger_yes_opens_red_hold(self):
        for key, rule in REPRO_KEYS:
            with self.subTest(rule=rule):
                p = make_patient('6BR%s%s' % (self.tag, rule.replace('-', '').replace('_', '')))
                login(self.client, p)
                try:  # step 7: the check also asks the heart questions
                    from strength_app.red_triggers import question_keys
                    data = {k: 'no' for k in question_keys()}
                except ImportError:  # d809565 has no red_triggers module
                    data = {}
                data.update({k: 'no' for k, _ in REPRO_KEYS})
                data[key] = 'yes'
                self.client.post(CHECK_URL, data=data)
                self.assertTrue(HoldRecord.objects.filter(
                    patient=p, kind='red', rule_id=rule, closed_at__isnull=True).exists())

    def test_repro_session_start_needs_check(self):
        p = make_patient('6BRS' + self.tag)
        login(self.client, p)
        r = self.client.get('/v1/session/')
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(CHECK_URL))


@override_settings(RTP_ENABLED=False)
class TestRepro6bRtpOff(_Repro, TestCase):
    tag = 'F'


@override_settings(RTP_ENABLED=True)
class TestRepro6bRtpOn(_Repro, TestCase):
    tag = 'N'
