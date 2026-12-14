"""Build step 12: supplement and anti-doping guardrails (rules_E E-S1 to E-S8;
round6_review #11, #12, #14). Behaviour classes run with RTP_ENABLED off and on.
"""
import inspect
import json
import re
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.html import escape

from strength_app import supplement_guard as sg
from strength_app import safety_arbiter as sa
from strength_app.models import PatientProfile, SupplementLog
from strength_app.rtp import availability as av
from strength_app.rtp.models import AvailabilityStatus, HoldRecord, ReferralRecord
from strength_app.tests.test_step3a_back_lane import login, make_patient
from strength_app.tests.test_step6a_red_holds import _pid
from strength_app.v1_prescription_engine import generate_v1_session

PAGES = ('v1_supplements', 'v1_supplement_banned_list', 'v1_supplement_dose')
BANNED = ('clear', 'cleared', 'clearance', 'diagnos')
AMBER_PATCH = 'strength_app.v1_prescription_engine._get_last_traffic_light'
DOSE_WORDS = ('dose', 'dosage', 'serving', 'scoop', 'amount', 'quantity')
UNIT_RE = re.compile(r'\d+(\.\d+)?\s*(mg|mcg|g|kg|ml|iu|scoops?|tablets?|capsules?)\b', re.I)


def athlete(tag, **extra):
    return make_patient(_pid('S' + tag), **extra)


def every_lane_user(tag):
    """{lane: patient} for each safety_arbiter lane."""
    users = {'green': athlete(tag + 'g'), 'amber': athlete(tag + 'a'),
             'red': athlete(tag + 'r', absolute_stop=True),
             'hold': athlete(tag + 'h'),
             'back': athlete(tag + 'b', red_flags_json=['knee_pain_patellofemoral'])}
    AvailabilityStatus.objects.create(patient=users['hold'], medical_hold=True)
    return users


def plan(p, amber=False):
    with mock.patch(AMBER_PATCH, return_value='yellow' if amber else 'green'):
        data = generate_v1_session(PatientProfile.objects.get(pk=p.pk))
        lane = sa.decide(PatientProfile.objects.get(pk=p.pk))['lane']
    keep = {k: data.get(k) for k in ('status', 'safety_lane', 'stop_reason', 'working_sets',
                                     'warmup', 'cooldown', 'modifiers_applied')}
    return json.dumps(keep, sort_keys=True, default=str), lane


def state(p):
    return (HoldRecord.objects.filter(patient=p).count(),
            ReferralRecord.objects.filter(patient=p).count(),
            AvailabilityStatus.objects.filter(patient=p).values_list(
                'medical_hold', 'base_status', 'stage_number').first())


class TestRuleSet(TestCase):
    def test_enabled_ids_match_the_derived_list(self):
        # scratch_e\derive12.py over rules_E.yaml: enabled minus held E-S5.
        self.assertEqual(sg.ENABLED_RULES, ('E-S1', 'E-S2', 'E-S3', 'E-S7', 'E-S8'))
        self.assertEqual(sg.OFF_RULES, ('E-S4', 'E-S6'))
        self.assertEqual(sg.HELD_RULES, ('E-S5',))
        shown = set(sg.TEXT)
        self.assertEqual(shown, set(sg.ENABLED_RULES))
        self.assertFalse(shown & set(sg.OFF_RULES + sg.HELD_RULES))

    def test_exact_official_links_only(self):
        self.assertEqual(sg.WADA_PROHIBITED_LIST_URL, 'https://www.wada-ama.org/en/prohibited-list')
        self.assertEqual(sg.NADA_INDIA_URL, 'https://nadaindia.yas.gov.in/')
        self.assertEqual([u for _, u in sg.OFFICIAL_LINKS],
                         [sg.WADA_PROHIBITED_LIST_URL, sg.NADA_INDIA_URL])

    def test_no_nadaindia_org_no_list_no_dose_in_code(self):
        from strength_app import v1_supplement_views
        from pathlib import Path
        from django.conf import settings
        tpl = (Path(settings.BASE_DIR) / 'strength_app' / 'templates' / 'strength_app'
               / 'v1_supplements.html').read_text(encoding='utf-8')
        for src in (inspect.getsource(sg), inspect.getsource(v1_supplement_views), tpl):
            self.assertNotIn('nadaindia.org', src.replace('never nadaindia.org', '')
                             .replace('Never nadaindia.org', ''))
            self.assertNotIn('<table', src.lower())
            self.assertIsNone(UNIT_RE.search(src))
        field_names = {f.name for f in SupplementLog._meta.get_fields()}
        self.assertEqual(field_names, {'id', 'patient', 'category', 'logged_at'})
        for line in list(sg.TEXT.values()) + list(sg.PAGE_TEXT.values()):
            self.assertIsNone(UNIT_RE.search(line), line)
            self.assertEqual(re.findall(r'\d', line), [], line)

    def test_no_scheme_brand_or_product_named(self):
        for word in ('informed', 'nsf', 'bscg', 'lgc', 'certified for sport', 'whey', 'creatine',
                     'caffeine', 'brand', 'scheme'):
            for line in sg.TEXT.values():
                self.assertNotIn(word, line.lower(), (word, line))

    def test_no_plan_module_reads_supplements(self):
        from strength_app import safety_arbiter, utils, v1_prescription_engine, v1_safety_logic
        for mod in (safety_arbiter, utils, v1_prescription_engine, v1_safety_logic):
            src = inspect.getsource(mod).lower()
            self.assertNotIn('supplement', src, mod.__name__)
        self.assertNotIn('supplement', inspect.getsource(safety_arbiter._amber_reasons).lower())


class _Supp:
    def _login(self, p):
        login(self.client, p)

    def test_e_s1_any_log_shows_strict_liability(self):
        for cat, _ in sg.CATEGORY_CHOICES:
            with self.subTest(category=cat):
                p = athlete('1' + cat[:3])
                self._login(p)
                r = self.client.post(reverse('v1_supplements'), data={'category': cat})
                self.assertContains(r, escape(sg.TEXT['E-S1']))
                self.assertContains(r, sg.PAGE_TEXT['logged'])
                self.assertEqual(SupplementLog.objects.filter(patient=p, category=cat).count(), 1)

    def test_e_s2_only_the_three_named_kinds(self):
        for cat, _ in sg.CATEGORY_CHOICES:
            with self.subTest(category=cat):
                p = athlete('2' + cat[:3])
                self._login(p)
                r = self.client.post(reverse('v1_supplements'), data={'category': cat})
                if cat in (sg.PRE_WORKOUT, sg.WEIGHT_LOSS, sg.MUSCLE_BUILDING):
                    self.assertContains(r, escape(sg.TEXT['E-S2']))
                else:
                    self.assertNotContains(r, escape(sg.TEXT['E-S2']))
        self.assertEqual(set(sg.E_S2_CATEGORIES), {'pre_workout', 'weight_loss', 'muscle_building'})

    def test_e_s3_adult_log_points_to_audited_products(self):
        p = athlete('3')
        self._login(p)
        r = self.client.post(reverse('v1_supplements'), data={'category': sg.OTHER})
        self.assertContains(r, escape(sg.TEXT['E-S3']))
        self.assertIn('No supplement is fully safe.', sg.TEXT['E-S3'])
        # Not an adult: no E-S3 card (and the page is refused anyway).
        kid = PatientProfile(age=16)
        self.assertNotIn('E-S3', [r for r, _ in sg.log_cards(kid, sg.OTHER)])
        r = self.client.get(reverse('v1_supplements'))
        self.assertNotContains(r, escape(sg.TEXT['E-S3']))  # only after a log

    def test_e_s7_banned_list_page_has_the_two_links_only(self):
        p = athlete('7')
        self._login(p)
        r = self.client.get(reverse('v1_supplement_banned_list'))
        body = r.content.decode()
        self.assertContains(r, escape(sg.TEXT['E-S7']))
        block = body.split('data-rule="E-S7"', 1)[1].split('</div>', 1)[0]
        links = re.findall(r'href="(https?://[^"]+)"', block)
        self.assertEqual(sorted(set(links)), sorted([sg.WADA_PROHIBITED_LIST_URL, sg.NADA_INDIA_URL]))
        self.assertNotIn('nadaindia.org', body)
        self.assertNotIn('<table', body.lower())
        self.assertEqual(body.count('data-official-link'), 2)

    def test_e_s8_dose_page_gives_no_dose(self):
        p = athlete('8')
        self._login(p)
        r = self.client.get(reverse('v1_supplement_dose'))
        self.assertContains(r, escape(sg.TEXT['E-S8']))
        main = r.content.decode().split('data-supplements=', 1)[1]
        self.assertIsNone(UNIT_RE.search(main))

    def test_no_dose_field_and_bad_kind_refused(self):
        p = athlete('F')
        self._login(p)
        r = self.client.get(reverse('v1_supplements'))
        form = r.content.decode().split('data-supplement-form', 1)[1].split('</form>', 1)[0]
        names = set(re.findall(r'name="([^"]+)"', form))
        self.assertEqual(names, {'csrfmiddlewaretoken', 'category'})
        for w in DOSE_WORDS:
            self.assertNotIn(w, form.lower())
        for bad in ('', 'creatine', 'x' * 100):
            self.client.post(reverse('v1_supplements'), data={'category': bad, 'dose': '5 g',
                                                            'amount': '2'})
        self.assertFalse(SupplementLog.objects.filter(patient=p).exists())

    def test_under_18_cannot_reach_the_pages(self):
        for age in (16, 17):
            with self.subTest(age=age):
                p = athlete('Y' + str(age))
                PatientProfile.objects.filter(pk=p.pk).update(age=age)
                self._login(p)
                for name in PAGES:
                    for method in ('get', 'post'):
                        r = getattr(self.client, method)(reverse(name), data={'category': sg.OTHER})
                        self.assertEqual(r.status_code, 302)
                        self.assertEqual(r['Location'], reverse('v1_dashboard'))
                self.assertFalse(SupplementLog.objects.filter(patient=p).exists())

    def test_login_required(self):
        for name in PAGES:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302)
            self.assertNotEqual(r['Location'], reverse(name))

    def test_a_log_changes_no_plan_lane_hold_or_referral_in_any_lane(self):
        users = every_lane_user('L')
        for lane, p in users.items():
            with self.subTest(lane=lane):
                amber = lane == 'amber'
                before, lane_before = plan(p, amber)
                s_before = state(p)
                self.assertEqual(lane_before, getattr(sa, lane.upper()))
                self._login(p)
                for cat, _ in sg.CATEGORY_CHOICES:
                    r = self.client.post(reverse('v1_supplements'), data={'category': cat})
                    self.assertEqual(r.status_code, 200)
                self.client.get(reverse('v1_supplement_banned_list'))
                self.client.get(reverse('v1_supplement_dose'))
                self.assertEqual(SupplementLog.objects.filter(patient=p).count(),
                                 len(sg.CATEGORY_CHOICES))
                after, lane_after = plan(p, amber)
                self.assertEqual(after, before)
                self.assertEqual(lane_after, lane_before)
                self.assertEqual(state(p), s_before)
                with mock.patch(AMBER_PATCH, return_value='green'):
                    self.assertNotIn('supplement', sa._amber_reasons(p))

    def test_words_on_every_new_page(self):
        p = athlete('W')
        self._login(p)
        pages = [self.client.get(reverse(n)) for n in PAGES]
        for cat, _ in sg.CATEGORY_CHOICES:
            pages.append(self.client.post(reverse('v1_supplements'), data={'category': cat}))
        for r in pages:
            main = r.content.decode().lower().split('data-supplements=', 1)[1]
            for w in BANNED:
                self.assertNotIn(w, main, w)
        for line in list(sg.TEXT.values()) + list(sg.PAGE_TEXT.values()):
            for w in BANNED:
                self.assertNotIn(w, line.lower(), (w, line))

    def test_nutrition_dashboard_links_the_page(self):
        p = athlete('N')
        self._login(p)
        r = self.client.get(reverse('v1_nutrition_dashboard'))
        self.assertContains(r, reverse('v1_supplements'))


@override_settings(RTP_ENABLED=False)
class TestSupplementsRtpOff(_Supp, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestSupplementsRtpOn(_Supp, TestCase):
    pass
