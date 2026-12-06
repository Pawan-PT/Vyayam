"""Step 7 fix 1 (research/E/step7_review.md findings 1 and 2): every heart
rule's questions ask every item in its trigger, with no added limit, and a
yes files the question's own rule. ITEMS below is a literal copy of
red_triggers.HEART_ITEMS, so the per-rule tests also run (and fail) on
99780a3, which has no HEART_ITEMS. RTP off and on for the filing tests.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import red_triggers as rt
from strength_app.rtp.models import AuditLog, HoldRecord, ReferralRecord
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import DIAGNOSIS_WORDS, _pid, denials

ITEMS = {'E-H1': [('unexplained or exercise fainting', 'heart_unexplained_faint', 'fainted without knowing why'), ('unexplained or exercise fainting', 'heart_exercise_signs', 'when you exercise, have you ever fainted'), ('exercise chest pain or breathlessness', 'heart_exercise_signs', 'chest pain'), ('exercise chest pain or breathlessness', 'heart_exercise_signs', 'unusual breathlessness'), ('palpitations', 'heart_palpitations', 'racing, pounding or skipping'), ('palpitations', 'heart_palpitations', 'at any time'), ('first-degree sudden death under 50', 'heart_family_under50', 'parent, brother, sister or child'), ('first-degree sudden death under 50', 'heart_family_under50', 'died suddenly before age 50'), ('listed inherited heart disease', 'heart_inherited', 'heart problem that runs in families')], 'E-H2': [('fainting occurs during exercise', 'heart_faint_during', 'fainted or passed out during exercise')], 'E-H3': [('fainting occurs just after exercise', 'heart_faint_after', 'fainted or passed out just after exercise')], 'E-H4': [('new chest discomfort', 'heart_last_session', 'new chest discomfort'), ('faint or near-faint', 'heart_last_session', 'felt faint or nearly fainted'), ('racing or skipping heartbeat', 'heart_last_session', 'racing or skipping heartbeat'), ('unusual breathlessness', 'heart_last_session', 'unusually short of breath'), ('in or after a session', 'heart_last_session', 'during or after a session')], 'E-H5': [('fever', 'heart_fever_today', 'a fever'), ('chest infection', 'heart_fever_today', 'chest infection'), ('today', 'heart_fever_today', 'today')], 'E-H6': [('family sudden death', 'heart_family', 'anyone in your family died suddenly'), ('known cardiomyopathy', 'heart_muscle_family', 'anyone in your family been told they have a heart muscle disease'), ('known cardiomyopathy', 'heart_muscle_self', 'have you been told you have a heart muscle disease')], 'E-A5': [('asthma', 'heart_lung_told', 'asthma'), ('heart or lung condition', 'heart_lung_told', 'a heart or lung condition')], 's4_10': [('recent acute infection', 'heart_after_illness', 'since a recent infection or illness'), ('chest pain', 'heart_after_illness', 'chest pain'), ('breathlessness', 'heart_after_illness', 'breathlessness'), ('palpitations', 'heart_after_illness', 'pounding or racing heartbeat'), ('fainting', 'heart_after_illness', 'feel faint'), ('at rest or with exercise', 'heart_after_illness', 'at rest or when you exercise')]}

HEART_DIAGNOSIS_WORDS = ('asthma', 'cardiomyopathy', 'heart muscle', 'disease', 'arrhythmia',
                         'myocarditis', 'covid', 'pneumonia', 'angina', 'infection')


def questions_of(rule):
    return {k: q.lower() for k, r, q in rt.HEART_QUESTIONS if r == rule}


def answers(yes=()):
    return {k: ('yes' if k in yes else 'no') for k in rt.question_keys()}


def trigger_text(research, rule):
    if rule.startswith('E-'):
        text = (research / 'E' / 'rules_E.yaml').read_text(encoding='utf-8')
        m = re.search(r'  - id: ' + re.escape(rule) + r'\n    trigger: "(.+?)"', text)
    else:
        text = (research / 'A' / 'rules_A.yaml').read_text(encoding='utf-8')
        m = re.search(r'- rule_id: ' + re.escape(rule) + r'\n.*?\n  if: (.+?)\n  then:', text, re.S)
    return ' '.join(m.group(1).split()).lower()


class _Coverage:
    rule = None

    def test_each_trigger_item_is_asked_under_this_rule(self):
        qs = questions_of(self.rule)
        self.assertTrue(qs, self.rule)
        for _, key, phrase in ITEMS[self.rule]:
            with self.subTest(key=key, phrase=phrase):
                self.assertIn(key, qs, 'question filed under another rule or missing')
                self.assertIn(phrase, qs[key])


def _make(rule):
    name = 'TestCoverage_' + rule.replace('-', '').replace('_', '')
    globals()[name] = type(name, (_Coverage, TestCase), {'rule': rule})


for _rule in ('E-H1', 'E-H2', 'E-H3', 'E-H4', 'E-H5', 'E-H6', 'E-A5', 's4_10'):
    _make(_rule)


class TestItemMap(TestCase):
    def test_code_map_equals_this_copy_and_covers_every_asked_rule(self):
        self.assertEqual(getattr(rt, 'HEART_ITEMS', None), ITEMS)
        self.assertEqual(set(ITEMS), {r for _, r, _ in rt.HEART_QUESTIONS})

    def test_trigger_phrases_are_in_the_rule_files(self):
        research = Path(settings.BASE_DIR).parent.parent / 'research'
        if not (research / 'E' / 'rules_E.yaml').exists():
            self.skipTest('rule files are outside this repo checkout')
        for rule, items in ITEMS.items():
            text = trigger_text(research, rule)
            for trig, _, _ in items:
                with self.subTest(rule=rule, item=trig):
                    self.assertIn(trig, text)

    def test_no_added_limits(self):
        """E-H6 has no age or relative limit; E-H1 palpitations no exercise
        limit; E-A5 needs no doctor or inhaler."""
        h6 = ' '.join(questions_of('E-H6').values())
        for word in ('50', 'parent', 'close family', 'young'):
            self.assertNotIn(word, h6)
        self.assertNotIn('exercise', questions_of('E-H1')['heart_palpitations'])
        a5 = questions_of('E-A5')['heart_lung_told']
        for word in ('doctor', 'inhaler'):
            self.assertNotIn(word, a5)


class _Filing:
    def test_each_question_files_its_own_rule_and_router(self):
        for rule, items in ITEMS.items():
            for key in dict.fromkeys(k for _, k, _ in items):
                with self.subTest(rule=rule, key=key):
                    p = make_patient(_pid('F'))
                    login(self.client, p)
                    r = self.client.post(reverse('presession_check'), data=answers(yes=[key]))
                    self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                    rec = HoldRecord.objects.get(patient=p)
                    self.assertEqual((rec.kind, rec.rule_id), (HoldRecord.HEART, rule))
                    note = [a.detail.get('source_note')
                            for a in denials(p, 'referral_create', 'no_linked_doctor')]
                    self.assertEqual(note, [rt.heart_router(rule) + ' ' + rule])
                    body = r.content.decode().lower().split('training paused', 1)[-1]
                    for word in DIAGNOSIS_WORDS + HEART_DIAGNOSIS_WORDS:
                        self.assertNotIn(word, body, word)
                        self.assertNotIn(word, note[0].lower(), word)

    def test_e_h1_family_items_file_as_e_h1_with_its_router(self):
        for key in ('heart_family_under50', 'heart_inherited'):
            p = make_patient(_pid('G'))
            login(self.client, p)
            self.client.post(reverse('presession_check'), data=answers(yes=[key]))
            self.assertEqual(HoldRecord.objects.get(patient=p).rule_id, 'E-H1')
            self.assertEqual(rt.heart_router('E-H1'), 'E-O7')

    def test_blank_heart_answer_gives_no_pass(self):
        p = make_patient(_pid('B'))
        login(self.client, p)
        data = answers()
        data['heart_muscle_self'] = ''
        r = self.client.post(reverse('presession_check'), data=data)
        self.assertContains(r, 'data-presession-error')
        self.assertEqual(self.client.get(reverse('v1_session_overview')).status_code, 302)

    def test_onboarding_shows_every_heart_question(self):
        p = make_patient(_pid('O'))
        login(self.client, p)
        r = self.client.get(reverse('onboarding_red_flags'))
        for _, _, q in rt.HEART_QUESTIONS:
            self.assertContains(r, q)


@override_settings(RTP_ENABLED=False)
class TestFilingRtpOff(_Filing, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestFilingRtpOn(_Filing, TestCase):
    pass