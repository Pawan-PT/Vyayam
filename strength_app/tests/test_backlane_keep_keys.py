"""Back-lane fix (research/E/backlane_selfclear_check.md): an untick never
takes an athlete out of the therapist lane.

Owner rules: an injured athlete goes to a real therapist; only a doctor or
physio clears a return; the app never clears it. A stored therapist-lane key
stays when the athlete unticks it, in every state: unlinked (referral only),
linked with no published plan, linked with a published plan, and held.
The key set is derived from back_lane.back_lane() itself, not a hand list.
Every class runs with RTP_ENABLED off and on.
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app import back_lane as bl
from strength_app import safety_arbiter as sa
from strength_app.models import PatientProfile, RedFlagEvent
from strength_app.red_flag_map import RED_FLAG_EXERCISE_MAP
from strength_app.rtp.models import HoldRecord
from strength_app.tests.test_step3a_back_lane import (
    login, make_link, make_patient, pass_presession)
from strength_app.tests.test_step6a_red_holds import _pid, post
from strength_app.tests.test_step8_return_lane import feedback_hold
from strength_app.v1_onboarding_views import RED_FLAG_OPTIONS
from strength_app.v1_prescription_engine import generate_v1_session

CANDIDATE_KEYS = sorted(set(bl.FLAG_LANES) | set(RED_FLAG_EXERCISE_MAP)
                        | {k for k, _ in RED_FLAG_OPTIONS})
CASES = ('unlinked', 'linked_unpublished', 'linked_published', 'held')


def derived_therapist_keys():
    """Every key that, stored alone, makes back_lane() return the therapist lane."""
    keys = []
    for key in CANDIDATE_KEYS:
        p = make_patient(_pid('D'), red_flags_json=[key])
        lane = bl.back_lane(p)
        if lane and lane['lane'] == bl.THERAPIST:
            keys.append(key)
        p.delete()
    return keys


def fresh(p):
    return PatientProfile.objects.get(pk=p.pk)


class _KeepKeys:
    def make(self, key, case):
        p = make_patient(_pid('K'), red_flags_json=[key])
        if case == 'linked_unpublished':
            make_link(p, _pid('u'), published=False)
        elif case == 'linked_published':
            make_link(p, _pid('p'), published=True)
        elif case == 'held':
            feedback_hold(p)
        return p

    def test_derived_set_is_the_injury_set(self):
        keys = derived_therapist_keys()
        self.assertTrue(keys)
        self.assertEqual(keys, sorted(k for k in bl.FLAG_LANES if bl.flag_lane(k) == bl.THERAPIST))

    def test_untick_keeps_back_lane_for_every_key_and_case(self):
        for key in derived_therapist_keys():
            for case in CASES:
                with self.subTest(key=key, case=case):
                    p = self.make(key, case)
                    before = sa.decide(fresh(p))['lane']
                    self.assertEqual(before, sa.HOLD if case == 'held' else sa.BACK)
                    login(self.client, p)
                    r = post(self.client, red_flags=[])  # untick every box
                    self.assertEqual(r.status_code, 302)
                    q = fresh(p)
                    self.assertEqual(q.red_flags_json, [key])
                    self.assertEqual(bl.back_lane(q)['lane'], bl.THERAPIST)
                    self.assertEqual(sa.decide(q)['lane'], before)
                    data = generate_v1_session(q)
                    self.assertEqual((data['status'], data['working_sets']), ('stopped', []))
                    pass_presession(self.client)
                    page = self.client.get(reverse('v1_session_overview'))
                    self.assertTemplateUsed(page, 'strength_app/v1_stopped.html')
                    self.assertTemplateNotUsed(page, 'strength_app/v1_session_overview.html')
                    if case in ('unlinked', 'linked_unpublished'):
                        self.assertContains(page, bl.THERAPIST_REFERRAL_TEXT)

    def test_untick_one_of_two_keeps_both_and_adding_stays_open(self):
        a, b = derived_therapist_keys()[:2]
        p = make_patient(_pid('T'), red_flags_json=[a])
        login(self.client, p)
        post(self.client, red_flags=[a, b])  # adding a key stays open
        self.assertEqual(sorted(fresh(p).red_flags_json), sorted([a, b]))
        post(self.client, red_flags=[b])
        self.assertEqual(sorted(fresh(p).red_flags_json), sorted([a, b]))
        self.assertEqual(sa.decide(fresh(p))['lane'], sa.BACK)

    def test_audit_never_records_a_removed_injury_key(self):
        """_log_red_flag_change sees the stored list: a kept key is never
        logged as removed; a real change (a new key) is still logged."""
        key, other = derived_therapist_keys()[:2]
        p = make_patient(_pid('L'), red_flags_json=[key])
        login(self.client, p)
        post(self.client, red_flags=[])
        post(self.client, red_flags=[other])
        events = list(RedFlagEvent.objects.filter(patient=p).values_list('new_flags', flat=True))
        self.assertTrue(events)
        for new in events:
            self.assertIn(key, new)

    def test_doctor_key_untick_still_stays_red(self):
        """Step 6a regression: a doctor-lane key's red hold survives an untick,
        and a therapist key next to it is kept too."""
        doc = next(k for k in bl.FLAG_LANES if bl.flag_lane(k) == bl.DOCTOR)
        inj = derived_therapist_keys()[0]
        p = make_patient(_pid('R'))
        login(self.client, p)
        post(self.client, red_flags=[doc, inj])
        post(self.client, red_flags=[])
        q = fresh(p)
        self.assertEqual(q.red_flags_json, [inj])
        self.assertIsNone(HoldRecord.objects.get(patient=p, source=doc).closed_at)
        self.assertEqual(sa.decide(q)['lane'], sa.RED)
        self.assertEqual(generate_v1_session(q)['status'], 'stopped')


@override_settings(RTP_ENABLED=False)
class TestBacklaneKeepKeysRtpOff(_KeepKeys, TestCase):
    pass


@override_settings(RTP_ENABLED=True)
class TestBacklaneKeepKeysRtpOn(_KeepKeys, TestCase):
    pass
