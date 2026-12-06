"""Step 6a fix 1 (research/E/step6a_review.md findings 1 and 2).

F1: every key back_lane.py routes to the doctor lane is a red stop (E-O2,
E-O3). Ticking it opens a red E-O2 hold through the same helper as the
absolute-stop keys, with the same referral or audited denial. An untick
cannot clear it. The key set is read from back_lane.py, not a hand list.

F2: a red or doctor-lane stop page says "Please speak with your doctor." and
promises no clearance or resume. The lane comes from safety_arbiter.decide().
Every class runs with RTP_ENABLED off and on.
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import back_lane as bl
from strength_app import safety_arbiter as sa
from strength_app.rtp.models import AuditLog, HoldRecord, ReferralRecord
from strength_app.tests.test_rtp_doctor_referral import make_doctor
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import _pid, denials, post
from strength_app.v1_prescription_engine import generate_v1_session

# The doctor-lane key set, read from back_lane.py itself.
DOCTOR_KEYS = [k for k in bl.FLAG_LANES if bl.flag_lane(k) == bl.DOCTOR]
DOCTOR_LINE = 'Please speak with your doctor.'
NO_WORDS = ('physio', 'GP', 'therapist', 'cleared', 'clearance', 'resume')


class _DoctorLaneHold:
    def test_key_set_is_the_code_set(self):
        self.assertTrue(DOCTOR_KEYS)
        self.assertEqual(bl.doctor_keys(list(bl.FLAG_LANES)), DOCTOR_KEYS)

    def test_every_doctor_key_holds_through_untick_with_referral_or_denial(self):
        for key in DOCTOR_KEYS:
            for with_doctor in (False, True):
                with self.subTest(key=key, with_doctor=with_doctor):
                    p = make_patient(_pid('Q'))
                    login(self.client, p)
                    doc = None
                    if with_doctor:
                        doc = make_doctor(_pid('q'))
                        ReferralRecord.objects.create(patient=p, doctor=doc, rule_id='E-O1',
                                                      urgency='routine', created_by_role='system')
                    post(self.client, red_flags=[key])
                    rec = HoldRecord.objects.get(patient=p)
                    self.assertEqual((rec.kind, rec.rule_id, rec.source, rec.closed_at),
                                     (HoldRecord.RED, 'E-O2', key, None))
                    e_o2 = ReferralRecord.objects.filter(patient=p, rule_id='E-O2')
                    if with_doctor:
                        self.assertEqual([(r.doctor_id, r.source_note) for r in e_o2],
                                         [(doc.pk, 'E-O2')])
                    else:
                        self.assertFalse(e_o2.exists())
                        self.assertEqual(len(denials(p, 'referral_create', 'no_linked_doctor')), 1)
                    post(self.client, red_flags=[])  # untick: no confirmation needed
                    p.refresh_from_db()
                    self.assertEqual(p.red_flags_json, [])
                    self.assertIsNone(HoldRecord.objects.get(patient=p).closed_at)
                    d = sa.decide(p)
                    self.assertEqual((d['lane'], d['reason']), (sa.RED, 'red_hold'))
                    self.assertEqual(generate_v1_session(p)['status'], 'stopped')

    def test_unknown_red_flag_key_holds_as_doctor_lane(self):
        p = make_patient(_pid('X'))
        login(self.client, p)
        post(self.client, red_flags=['made_up_key'])
        self.assertEqual(HoldRecord.objects.get(patient=p).source, 'unknown_key')

    def test_therapist_keys_open_no_hold(self):
        p = make_patient(_pid('W'))
        login(self.client, p)
        post(self.client, red_flags=[k for k in bl.FLAG_LANES if bl.flag_lane(k) == bl.THERAPIST])
        self.assertFalse(HoldRecord.objects.filter(patient=p).exists())
        self.assertFalse(AuditLog.objects.filter(patient=p, action='referral_create').exists())


@override_settings(RTP_ENABLED=False)
class TestDoctorLaneHoldRtpOff(_DoctorLaneHold, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestDoctorLaneHoldRtpOn(_DoctorLaneHold, TestCase):
    pass


class _StopPageWords:
    def users(self):
        red_untick = make_patient(_pid('A'))
        login(self.client, red_untick)
        post(self.client, absolute_stop_conditions=['acute_fracture'])
        post(self.client, confirm_stop_clear='1')
        doc_untick = make_patient(_pid('B'))
        login(self.client, doc_untick)
        post(self.client, red_flags=['hernia'])
        post(self.client, red_flags=[])
        doc_ticked = make_patient(_pid('C'), red_flags_json=['osteoporosis'])
        stopped = make_patient(_pid('S'), absolute_stop=True)
        return [red_untick, doc_untick, doc_ticked, stopped]

    def footer(self, body):
        return body.split('opacity-70 mb-6', 1)[1].split('</p>', 1)[0]

    def test_red_stop_pages_name_a_doctor_only(self):
        urls = [reverse('v1_session_overview'), reverse('v1_dashboard'),
                reverse('exercise_execute', args=['full_squats']), reverse('v1_pain_stop')]
        for p in self.users():
            login(self.client, p)
            self.assertIn(DOCTOR_LINE, self.footer(
                self.client.get(reverse('v1_session_overview')).content.decode()))
            for url in urls:
                with self.subTest(patient=p.patient_id, url=url):
                    login(self.client, p)
                    r = self.client.get(url)
                    if r.status_code != 200 or b'opacity-70 mb-6' not in r.content:
                        continue
                    body = r.content.decode()
                    self.assertEqual(r.context['safety_lane'], sa.RED)
                    foot = self.footer(body)
                    self.assertIn(DOCTOR_LINE, foot)
                    for word in NO_WORDS:
                        self.assertNotIn(word, foot, word)

    def test_pain_stop_page_red_user_gets_red_text(self):
        for p in self.users():
            with self.subTest(patient=p.patient_id):
                login(self.client, p)
                r = self.client.get(reverse('v1_pain_stop'))
                self.assertEqual(r.context['safety_lane'], sa.RED)
                body = r.content.decode()
                self.assertIn(DOCTOR_LINE, body)
                for word in ('physiotherapist', 'GP', 'Once cleared', 'resume'):
                    self.assertNotIn(word, body.split('Training Paused', 1)[1], word)
        green = make_patient(_pid('G'))
        login(self.client, green)
        r = self.client.get(reverse('v1_pain_stop'))
        self.assertContains(r, 'physiotherapist or GP')  # other lanes keep their text

    def test_prescription_post_red_user_gets_doctor_footer(self):
        for p in self.users():
            with self.subTest(patient=p.patient_id):
                login(self.client, p)
                r = self.client.post(reverse('prescription'))
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                foot = self.footer(r.content.decode())
                self.assertIn(DOCTOR_LINE, foot)
                self.assertNotIn('Once cleared', foot)

    def test_session_page_footer_for_red_untick(self):
        p = self.users()[0]
        login(self.client, p)
        foot = self.footer(self.client.get(reverse('v1_session_overview')).content.decode())
        self.assertIn(DOCTOR_LINE, foot)
        self.assertNotIn('Once cleared', foot)


@override_settings(RTP_ENABLED=False)
class TestStopPageWordsRtpOff(_StopPageWords, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestStopPageWordsRtpOn(_StopPageWords, TestCase):
    pass
