"""Build step 3b: the treating therapist is told when a linked user enters
the therapist back lane (E-O4), in the therapist_app alerts inbox.

Rule ids: E-O4 (rules_E.yaml); A s1_20, s1_21, s5_25 kept (rules_A.yaml).
Every class runs with RTP_ENABLED off and on: nothing here is behind it.
Each test that checks "no alert" first proves the alert path is live with a
positive control, so it fails if step 3b is removed.
"""
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from strength_app import back_lane as bl
from strength_app.tests.test_step3a_back_lane import login, make_link, make_patient
from strength_app.v1_prescription_engine import generate_v1_session
from therapist_app.models import Alert, Therapist

T = bl.HANDOFF_ALERT_TYPE


def handoffs(link=None):
    qs = Alert.objects.filter(alert_type=T)
    return qs.filter(link=link) if link is not None else qs


def post_flags(client, flags, stops=()):
    return client.post(reverse('onboarding_red_flags'), {
        'red_flags': list(flags), 'absolute_stop_conditions': list(stops),
        'data_consent': '1'})


def linked(pid, flags=(), tag=None, published=True, managed=True):
    p = make_patient(pid, red_flags_json=list(flags), therapist_managed=managed)
    link, rx = make_link(p, tag or pid.lower(), published=published)
    return p, link, rx


class AlertBase:
    """Mixin; TestCase classes are built at the bottom."""

    def control(self):
        """Positive control: the handoff path is live."""
        p, link, _ = linked('CTRL' + self.__class__.__name__[-3:],
                            ['wrist_pain'], tag='ctrl')
        generate_v1_session(p)
        self.assertEqual(handoffs(link).count(), 1)


class Creation(AlertBase):

    def test_E_O4_onboarding_self_report_alerts_treating_therapist(self):
        p, link, _ = linked('SELF')
        login(self.client, p)
        post_flags(self.client, ['wrist_pain'])
        a = handoffs(link).get()
        self.assertFalse(a.is_reviewed)
        self.assertIn('in the app: wrist.', a.message)
        self.assertIn('Only a plan you publish will run.', a.message)
        p.refresh_from_db()
        data = generate_v1_session(p)
        self.assertEqual(data['working_sets'], [])      # 3a still holds
        self.assertEqual(handoffs().count(), 1)

    def test_no_duplicates_on_repeat_views_and_saves(self):
        p, link, _ = linked('DUP')
        login(self.client, p)
        post_flags(self.client, ['ankle_sprain_acute'])
        post_flags(self.client, ['ankle_sprain_acute'])
        for _ in range(3):
            generate_v1_session(p)
            self.client.get(reverse('v1_session_overview'))
            self.client.get(reverse('v1_dashboard'))
        self.assertEqual(handoffs(link).count(), 1)

    def test_one_open_alert_db_constraint(self):
        p, link, _ = linked('UNIQ', ['wrist_pain'])
        generate_v1_session(p)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Alert.objects.create(link=link, alert_type=T, message='x')

    def test_reviewed_alert_not_repeated_until_report_changes(self):
        p, link, _ = linked('REV')
        login(self.client, p)
        post_flags(self.client, ['wrist_pain'])
        a = handoffs(link).get()
        a.is_reviewed, a.reviewed_at = True, timezone.now()
        a.save()
        generate_v1_session(p)
        self.client.get(reverse('v1_session_overview'))
        self.assertEqual(handoffs(link).count(), 1)
        # A red flag added later is a new report: a new open alert.
        post_flags(self.client, ['wrist_pain', 'elbow_tendinopathy'])
        self.assertEqual(handoffs(link).count(), 2)
        new = handoffs(link).get(is_reviewed=False)
        self.assertIn('elbow, wrist', new.message)

    def test_open_alert_refreshed_when_report_changes(self):
        p, link, _ = linked('UPD')
        login(self.client, p)
        post_flags(self.client, ['wrist_pain'])
        post_flags(self.client, ['wrist_pain', 'acl_grade_1_2'])
        a = handoffs(link).get()
        self.assertIn('knee, wrist', a.message)

    def test_unpublished_plan_still_alerts(self):
        p, link, _ = linked('UNPUB', ['knee_pain_patellofemoral'], published=False)
        data = generate_v1_session(p)
        self.assertEqual(data['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)
        self.assertEqual(handoffs(link).count(), 1)

    def test_two_active_links_alert_only_latest(self):
        from datetime import timedelta
        from strength_app.v1_therapist_session_views import _active_link
        p, first, _ = linked('TWO', ['wrist_pain'], tag='twoa')
        later, _ = make_link(p, 'twob',
                             accepted=first.accepted_at + timedelta(hours=1))
        self.assertEqual(_active_link(p), later)
        generate_v1_session(p)
        self.assertEqual(handoffs(later).count(), 1)
        self.assertEqual(handoffs(first).count(), 0)

    def test_coached_athlete_path_alerts(self):
        from strength_app.tests.test_mind_lab import make_athlete
        athlete, _ = make_athlete('ALATH')
        athlete.red_flags_json = ['shoulder_impingement']
        athlete.save()
        link, _ = make_link(athlete, 'alath')
        login(self.client, athlete)
        self.client.get(reverse('athlete_today'))
        self.assertEqual(handoffs(link).count(), 1)


class NoAlert(AlertBase):

    def test_healthy_linked_user(self):
        self.control()
        p, link, _ = linked('HLTH')
        generate_v1_session(p)
        login(self.client, p)
        post_flags(self.client, [])
        self.assertEqual(handoffs(link).count(), 0)

    def test_unlinked_injured_user_keeps_referral_text(self):
        self.control()
        p = make_patient('NOLINK', red_flags_json=['wrist_pain'])
        data = generate_v1_session(p)
        self.assertEqual(data['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)
        self.assertEqual(handoffs().count(), 1)          # only the control

    def test_doctor_lane_keys(self):
        self.control()
        for i, flags in enumerate((['hypertension'], ['hernia', 'wrist_pain'],
                                   ['made_up_key', 'wrist_pain'])):
            p, link, _ = linked('DOC%d' % i, flags)
            generate_v1_session(p)
            self.assertEqual(handoffs(link).count(), 0, flags)

    def test_red_flag_absolute_stop_no_handoff(self):
        self.control()
        p, link, _ = linked('STOP')
        login(self.client, p)
        post_flags(self.client, ['wrist_pain'], stops=['chest_pain_exertion'])
        p.refresh_from_db()
        self.assertTrue(p.absolute_stop)
        generate_v1_session(p)
        self.assertEqual(handoffs(link).count(), 0)

    def test_therapist_invite_alone_no_alert_to_same_therapist(self):
        self.control()
        p, link, _ = linked('INV', managed=True)    # invite: managed, no key
        self.assertEqual(bl.back_lane(p)['lane'], bl.THERAPIST)
        generate_v1_session(p)
        self.client.get(reverse('therapist_session_today'))
        self.assertEqual(handoffs(link).count(), 0)


class Access(AlertBase):

    def setUp(self):
        self.p, self.link, _ = linked('ACC', ['wrist_pain'], tag='own')
        generate_v1_session(self.p)
        self.alert = handoffs(self.link).get()
        from django.contrib.auth.models import User
        self.other = Therapist.objects.create(
            user=User.objects.create_user('otherth'), full_name='Other')

    def test_linked_therapist_sees_alert_with_builder_link(self):
        self.client.force_login(self.link.therapist.user)
        r = self.client.get(reverse('therapist_alerts'))
        self.assertContains(r, 'data-back-lane-alert="%d"' % self.alert.id)
        self.assertContains(
            r, reverse('therapist_patient_detail', args=[self.link.id]) + '?tab=builder')
        r = self.client.get(reverse('therapist_patient_detail', args=[self.link.id])
                            + '?tab=builder')
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse('therapist_alert_reviewed', args=[self.alert.id]))
        self.assertEqual(r.status_code, 302)
        self.alert.refresh_from_db()
        self.assertTrue(self.alert.is_reviewed)

    def test_other_therapist_cannot_see_or_open(self):
        self.client.force_login(self.other.user)
        r = self.client.get(reverse('therapist_alerts'))
        self.assertNotContains(r, 'data-back-lane-alert="%d"' % self.alert.id)
        r = self.client.post(reverse('therapist_alert_reviewed', args=[self.alert.id]))
        self.assertIn(r.status_code, (403, 404))
        r = self.client.get(reverse('therapist_patient_detail', args=[self.link.id]))
        self.assertIn(r.status_code, (403, 404))
        self.alert.refresh_from_db()
        self.assertFalse(self.alert.is_reviewed)


class RuleIds(AlertBase):

    def test_E_O4_named_treating_therapist_is_told(self):
        p, link, rx = linked('EO4B', ['acl_grade_1_2'])
        data = generate_v1_session(p)
        self.assertEqual(data['working_sets'], [])
        self.assertEqual(bl.published_therapist_plan(p), rx)
        self.assertEqual(handoffs(link).count(), 1)

    def test_A_s1_20_not_under_care_gets_referral_no_alert(self):
        self.control()
        p = make_patient('S120B', red_flags_json=['knee_pain_patellofemoral'])
        data = generate_v1_session(p)
        self.assertEqual(data['stop_reason'], bl.THERAPIST_REFERRAL_TEXT)
        self.assertEqual(data['working_sets'], [])
        self.assertEqual(handoffs().count(), 1)          # only the control

    def test_A_s1_21_under_18_linked_row_no_plan_clinician_told(self):
        # Step 2 blocks under-18 sign-up; a stored minor row still gets no
        # plan. Step 5 fix 1: no alert row is written for a minor (E-G1, no
        # child data before verifiable consent); A s1_21 is met by the shown
        # referral line to a registered physiotherapist or doctor.
        from strength_app.youth import YOUTH_REFERRAL_TEXT
        p, link, _ = linked('S121B', ['ankle_sprain_acute'])
        p.age = 16
        p.save()
        data = generate_v1_session(p)
        self.assertEqual(data['working_sets'], [])
        self.assertEqual(handoffs(link).count(), 0)
        self.assertIn(YOUTH_REFERRAL_TEXT, data['stop_reason'])

    def test_A_s5_25_no_progression_app_names_no_diagnosis(self):
        # Fix 1 (review F1): every therapist key, no stripping. The alert
        # text may hold a body area only: no onboarding label, raw key,
        # tissue word or grade.
        import re
        from strength_app.v1_onboarding_views import RED_FLAG_OPTIONS
        labels = [lbl.lower() for _, lbl in RED_FLAG_OPTIONS]
        banned = ('acl', 'ligament', 'tendon', 'tendin', 'cuff', 'disc',
                  'herniation', 'sprain', 'impingement', 'patellofemoral',
                  'syndrome', 'tear', 'grade', 'strain', 'rotator', 'bulge',
                  'golfer', 'tennis', 'diagnos')
        keys = [k for k, v in bl.FLAG_LANES.items() if v == bl.THERAPIST]
        self.assertEqual(set(keys), set(bl.BODY_AREAS))
        for i, key in enumerate(keys):
            with self.subTest(key=key):
                p, link, _ = linked('S525%02d' % i, [key])
                self.assertEqual(generate_v1_session(p)['working_sets'], [])
                low = handoffs(link).get().message.lower()
                self.assertIn(bl.BODY_AREAS[key], low)
                self.assertNotIn(key, low)
                for lbl in labels:
                    self.assertNotIn(lbl, low)
                for word in banned:
                    self.assertIsNone(re.search(r'\b%s' % word, low), word)

    def test_N1_archived_link_alerts_hidden_from_therapist(self):
        # Review N1: inbox and mark-reviewed count only active links. This
        # holds for every alert type, not only back_lane.
        p, link, _ = linked('ARCH', ['wrist_pain'])
        generate_v1_session(p)
        pain = Alert.objects.create(link=link, alert_type='pain', message='p')
        handoff = handoffs(link).get()
        self.client.force_login(link.therapist.user)
        r = self.client.get(reverse('therapist_alerts'))
        self.assertContains(r, 'data-back-lane-alert="%d"' % handoff.id)
        link.status = 'archived'
        link.save(update_fields=['status'])
        r = self.client.get(reverse('therapist_alerts'))
        self.assertNotContains(r, 'data-back-lane-alert="%d"' % handoff.id)
        self.assertEqual(list(r.context['alerts']), [])
        for a in (handoff, pain):
            r = self.client.post(reverse('therapist_alert_reviewed', args=[a.id]))
            self.assertEqual(r.status_code, 404)
            a.refresh_from_db()
            self.assertFalse(a.is_reviewed)


for _base in (Creation, NoAlert, Access, RuleIds):
    for _flag in (False, True):
        _name = '%sRtp%s' % (_base.__name__, 'On' if _flag else 'Off')
        globals()[_name] = override_settings(RTP_ENABLED=_flag)(
            type(_name, (_base, TestCase), {}))
