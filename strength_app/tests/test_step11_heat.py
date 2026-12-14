"""Build step 11: heat notices (E-E1, E-E4, E-E5) and the A s4_07 heat gate
(build_order step 11; round6_review #3, #6-#9). Rule sets come from the code
(environment_safety), checked against the script-derived lists. Behaviour
classes run with RTP_ENABLED off and on.
"""
import inspect
import re
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from strength_app import environment_safety as env
from strength_app import red_triggers as rt
from strength_app.models import HeatEntry, PatientProfile
from strength_app.tests.test_step3a_back_lane import login
from strength_app.tests.test_step9_air_quality import athlete, no_q, read

LOCATIONS = [v for v, _ in PatientProfile.TRAINING_LOCATION_CHOICES]
BANNED = ('clear', 'cleared', 'clearance', 'diagnos')


def heat(p, imd=env.IMD_HEAT_WAVE, new=None, wbgt=None, measured=None, day=None, entered=None):
    return HeatEntry.objects.create(patient=p, entry_date=day or timezone.localdate(),
                                    imd_alert=imd, new_to_heat=new, wbgt=wbgt,
                                    wbgt_measured=measured, entered_at=entered or timezone.now())


def all_heat_strings():
    return [v for k, v in env.HEAT_TEXT.items()] + [l for _, l in env.IMD_ALERT_CHOICES] + \
        [l for _, l in env.WBGT_SOURCE_CHOICES]


class TestHeatRuleSets(TestCase):
    def test_sets_match_the_derived_lists(self):
        # scratch_e\derive11.py over rules_E.yaml and rules_A.yaml.
        self.assertEqual(env.HEAT_ENABLED_RULES, ('E-E1', 'E-E4', 'E-E5'))
        self.assertEqual(env.HEAT_OFF_RULES, ('E-E3',))
        self.assertEqual(set(env.HEAT_UNREACHABLE), {'E-E2', 'E-E6', 'E-E7', 'E-E8'})
        self.assertEqual(env.HEAT_GATE_RULE, 's4_07')
        for rule, reason in env.HEAT_UNREACHABLE.items():
            self.assertTrue(reason.strip(), rule)
        self.assertIn('A s4_05 / E14', env.HEAT_UNREACHABLE['E-E8'])
        shown = {k for k in env.HEAT_TEXT if k.startswith('E-E')}
        self.assertEqual(shown, set(env.HEAT_ENABLED_RULES))

    def test_club_heat_policy_ships_empty(self):
        self.assertEqual(tuple(env.CLUB_HEAT_POLICY), ())

    def test_no_number_is_set(self):
        # No temperature, heat band, fluid volume, load cut or time limit.
        import io
        import tokenize
        full = inspect.getsource(env)
        start = full.index('# Build step 11: heat')
        numbers = [t.string for t in tokenize.generate_tokens(io.StringIO(full[start:]).readline)
                   if t.type == tokenize.NUMBER]
        self.assertEqual(numbers, [])  # no numeric literal in the step 11 code
        self.assertEqual(env.CLUB_HEAT_POLICY, ())
        for line in all_heat_strings():
            self.assertEqual(re.findall(r'\d', line.replace('{value}', '')), [], line)
            for w in ('°', 'deg', 'celsius', ' c ', 'litre', 'liter', 'ml', 'minute', 'percent', '%'):
                self.assertNotIn(w, line.lower(), (w, line))

    def test_heat_input_does_not_feed_red_triggers(self):
        wired = {r for r, _ in rt.NOT_WIRED_INPUTS}
        self.assertIn('s4_06', wired)
        self.assertIn('s4_05', rt.NO_ENTRY_POINT)
        for word in ('HeatEntry', 'heat_entry', 'environment_safety', 'current_heat'):
            self.assertNotIn(word, inspect.getsource(rt))
        from strength_app import presession
        self.assertNotIn('heat_entry', inspect.getsource(presession.record_yes))

    def test_words(self):
        for line in all_heat_strings():
            for w in BANNED:
                self.assertNotIn(w, line.lower(), (w, line))


class TestHeatInput(TestCase):
    def test_parse(self):
        self.assertEqual(env.parse_heat_input('', '', '', ''), (None, ''))
        ok, err = env.parse_heat_input(env.IMD_SEVERE, 'yes', '', '')
        self.assertEqual((ok['imd_alert'], ok['new_to_heat'], ok['wbgt'], err),
                         (env.IMD_SEVERE, True, None, ''))
        ok, _ = env.parse_heat_input('', '', '28.5', env.WBGT_ESTIMATED)
        self.assertEqual((str(ok['wbgt']), ok['wbgt_measured'], ok['imd_alert']),
                         ('28.5', False, env.IMD_NONE))
        ok, _ = env.parse_heat_input('', 'no', '30', env.WBGT_MEASURED)
        self.assertIs(ok['wbgt_measured'], True)
        for bad in (('hot', '', '', ''), ('', 'maybe', '', ''), ('', '', '30', ''),
                    ('', '', '', env.WBGT_MEASURED), ('', '', 'abc', env.WBGT_ESTIMATED),
                    ('', '', '-3', env.WBGT_ESTIMATED), ('', '', '30.55', env.WBGT_ESTIMATED),
                    ('', '', '30', 'guess')):
            with self.subTest(bad=bad):
                self.assertEqual(env.parse_heat_input(*bad), (None, env.HEAT_TEXT['error']))

    def test_only_todays_entry_counts(self):
        today = timezone.localdate()
        for name, kw in (('yesterday', dict(day=today - timedelta(days=1))),
                         ('entered yesterday', dict(entered=timezone.now() - timedelta(days=1)))):
            with self.subTest(case=name):
                p = athlete('Hd' + name[:3], 'outdoor')
                heat(p, **kw)
                self.assertIsNone(env.current_heat_entry(p))
        p = athlete('Hdt', 'outdoor')
        row = heat(p)
        self.assertEqual(env.current_heat_entry(p).pk, row.pk)

    def test_stored_fields(self):
        self.assertEqual({f.name for f in HeatEntry._meta.get_fields()},
                         {'id', 'patient', 'entry_date', 'imd_alert', 'new_to_heat', 'wbgt',
                          'wbgt_measured', 'entered_at'})


class _Heat:
    def _page(self, p):
        login(self.client, p)
        self.client.post(reverse('presession_check'), data=no_q())
        return self.client.get(reverse('v1_session_overview'))

    def test_e_e1_shows_the_entered_alert_only(self):
        for alert, label in env.IMD_ALERT_CHOICES:
            with self.subTest(alert=alert):
                p = athlete('E1' + alert[:3], 'outdoor')
                heat(p, imd=alert)
                r = self._page(p)
                line = env.HEAT_TEXT['E-E1'].format(alert=label)
                if alert == env.IMD_NONE:
                    self.assertNotContains(r, 'data-heat-note="E-E1"')
                else:
                    self.assertContains(r, escape(line))

    def test_e_e4_estimated_unless_measured(self):
        for measured, label in ((True, 'measured'), (False, 'estimated'), (None, 'estimated')):
            with self.subTest(measured=measured):
                p = athlete('E4' + str(measured)[:1], 'outdoor')
                row = heat(p, imd=env.IMD_NONE, wbgt='29.0', measured=measured)
                self.assertEqual(env.wbgt_label(row), label)
                r = self._page(p)
                self.assertContains(r, escape(env.HEAT_TEXT['E-E4'].format(value=row.wbgt, label=label)))
                if label == 'estimated':
                    self.assertNotContains(r, '(measured)')

    def test_e_e5_only_on_an_alert_or_new_to_heat(self):
        cases = ((env.IMD_HEAT_WAVE, None, True), (env.IMD_SEVERE, False, True),
                 (env.IMD_NONE, True, True), (env.IMD_NONE, False, False), (env.IMD_NONE, None, False))
        for imd, new, want in cases:
            with self.subTest(imd=imd, new=new):
                p = athlete('E5' + imd[:2] + str(new)[:1], 'outdoor')
                heat(p, imd=imd, new=new)
                r = self._page(p)
                (self.assertContains if want else self.assertNotContains)(
                    r, escape(env.HEAT_TEXT['E-E5']))

    def test_indoor_athletes_see_no_heat_notice(self):
        for loc in [l for l in LOCATIONS if l not in env.OUTDOOR_LOCATIONS]:
            with self.subTest(loc=loc):
                p = athlete('In' + loc[:3], loc)
                heat(p, imd=env.IMD_SEVERE, new=True, wbgt='31.0', measured=False)
                self.assertEqual(env.heat_notes(p), [])
                self.assertNotContains(self._page(p), 'data-heat-note')

    def test_red_aqi_beats_heat_advice(self):
        for loc in env.OUTDOOR_LOCATIONS:
            with self.subTest(loc=loc):
                p = athlete('RA' + loc[:2], loc)
                heat(p, imd=env.IMD_SEVERE, new=True)
                read(p, 350)
                self.assertEqual(env.heat_notes(p), [])
                r = self._page(p)
                self.assertTemplateUsed(r, 'strength_app/v1_stopped.html')
                self.assertNotContains(r, 'data-heat-note')
                for line in (env.HEAT_TEXT['E-E5'],):
                    self.assertNotContains(r, escape(line))

    def test_unreachable_rules_never_show(self):
        p = athlete('UR', 'outdoor')
        heat(p, imd=env.IMD_SEVERE, new=True, wbgt='35.0', measured=True)
        notes = env.heat_notes(p)
        self.assertEqual({r for r, _ in notes}, {'E-E1', 'E-E4', 'E-E5'})
        for rule in tuple(env.HEAT_UNREACHABLE) + env.HEAT_OFF_RULES:
            self.assertNotIn(rule, env.HEAT_TEXT)
            self.assertNotIn(rule, [r for r, _ in notes])
        r = self._page(p)
        for rule in tuple(env.HEAT_UNREACHABLE) + env.HEAT_OFF_RULES:
            self.assertNotContains(r, 'data-heat-note="%s"' % rule)

    def test_presession_heat_input(self):
        p = athlete('PI', 'outdoor')
        login(self.client, p)
        page = self.client.get(reverse('presession_check'))
        for name in ('heat_imd', 'heat_new', 'heat_wbgt', 'heat_wbgt_source'):
            self.assertContains(page, 'name="%s"' % name)
        body = page.content.decode().lower()
        for w in ('temperature', '°c', 'celsius'):
            self.assertNotIn(w, body)
        r = self.client.post(reverse('presession_check'),
                             data=no_q(heat_imd='bad'))
        self.assertContains(r, escape(env.HEAT_TEXT['error']))
        self.assertFalse(self.client.session.get('presession_pass'))
        r = self.client.post(reverse('presession_check'),
                             data=no_q(heat_imd=env.IMD_HEAT_WAVE, heat_new='yes',
                                       heat_wbgt='30.5', heat_wbgt_source=env.WBGT_ESTIMATED))
        self.assertEqual(r.status_code, 302)
        row = HeatEntry.objects.get(patient=p)
        self.assertEqual((row.imd_alert, row.new_to_heat, str(row.wbgt), row.wbgt_measured,
                          row.entry_date), (env.IMD_HEAT_WAVE, True, '30.5', False, timezone.localdate()))
        r = self.client.post(reverse('presession_check'), data=no_q())
        self.assertEqual(HeatEntry.objects.filter(patient=p).count(), 1)  # blank: no new row

    def test_heat_words_on_pages(self):
        p = athlete('HW', 'outdoor')
        heat(p, imd=env.IMD_SEVERE, new=True, wbgt='30.0', measured=False)
        r = self._page(p)
        pre = self.client.get(reverse('presession_check'))
        for resp in (r, pre):
            body = resp.content.decode().lower()
            for _, line in env.heat_notes(p):
                pass
            for w in ('clearance', 'cleared', 'diagnos'):
                self.assertNotIn(w, body, w)


@override_settings(RTP_ENABLED=False)
class TestHeatRtpOff(_Heat, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestHeatRtpOn(_Heat, TestCase):
    pass
