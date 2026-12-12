"""
G0 — inline-JS integrity harness.

One unescaped value entering an inline <script> is a SyntaxError that kills
EVERY handler declared after it on the page — the "dead buttons" class
(root cause of record, 2026-06: the Phase-A TEMPO_PARTS em-dash crash on
the camera screen, observed on a stale pre-fix server).

This suite renders every page a patient walks through in a real session —
seeded with the hostile inputs of record (tempo '—' / 'Hold', notes with
apostrophes, double quotes and a literal </script>) — extracts every inline
<script> block exactly the way a browser tokenizer would (content ends at
the first literal '</script>'), and runs `node --check` on each. Any
syntax error fails the test with the page URL and the offending line.

Walks covered:
  * managed patient (therapist session): today → start → exercise idx 0..4
    (camera AND guided screens occur naturally) → feedback idx 0..4 →
    complete → finished → pain-stop page
  * self-serve patient: dashboard, session overview, first execute page
  * coach: squad + athlete detail
"""

import re
import shutil
import subprocess
import tempfile
import unittest
from io import StringIO
from pathlib import Path

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from strength_app.models import (
    CoachPatientLink,
    PatientProfile,
    StrengthProfile,
    TherapistProfile,
)
from therapist_app.models import PrescriptionItem


NODE = shutil.which('node')

# Mirrors the browser: an inline script's content ends at the FIRST literal
# '</script>' regardless of JS string/comment context, so an unescaped
# '</script>' inside a value truncates the block here exactly as it would
# in the real page.
_SCRIPT_RE = re.compile(r'<script\b([^>]*)>(.*?)</script\s*>',
                        re.IGNORECASE | re.DOTALL)
_SRC_RE = re.compile(r'\bsrc\s*=', re.IGNORECASE)
_TYPE_RE = re.compile(r'''\btype\s*=\s*["']?([^"'\s>]+)''', re.IGNORECASE)
_JS_TYPES = {'text/javascript', 'application/javascript', 'module'}


def _iter_inline_scripts(html):
    """Yield the body of every inline (no-src, JS-typed) <script> block."""
    for attrs, body in _SCRIPT_RE.findall(html):
        if _SRC_RE.search(attrs):
            continue
        type_match = _TYPE_RE.search(attrs)
        if type_match and type_match.group(1).lower() not in _JS_TYPES:
            continue  # JSON payloads / templates, not executed as JS
        if body.strip():
            yield body


def _node_check(body, workdir, name):
    """Return None if the script parses, else a failure detail string.

    Checks the bare block first; wraps in (function(){...}) only if needed
    (node's CJS parse is slightly laxer than a browser classic script, so
    the wrap almost never fires — kept per spec for safety).
    """
    def run(source, suffix):
        path = Path(workdir) / f'{name}{suffix}.js'
        path.write_text(source, encoding='utf-8')
        proc = subprocess.run(
            [NODE, '--check', str(path)],
            capture_output=True, text=True, timeout=30,
        )
        return proc

    proc = run(body, '')
    if proc.returncode == 0:
        return None
    wrapped = run('(function(){\n' + body + '\n})', '_wrapped')
    if wrapped.returncode == 0:
        return None

    # node stderr: "<path>:<line>\n<source line>\n ...\nSyntaxError: ..."
    stderr = proc.stderr.strip()
    line_match = re.search(r'\.js:(\d+)', stderr)
    offending = ''
    if line_match:
        lineno = int(line_match.group(1))
        lines = body.splitlines()
        if 0 < lineno <= len(lines):
            offending = f'\n  offending line {lineno}: {lines[lineno - 1].strip()}'
    error_match = re.search(r'^(SyntaxError:.*)$', stderr, re.MULTILINE)
    summary = error_match.group(1) if error_match else stderr.splitlines()[-1]
    return f'{summary}{offending}'


class InlineJSAuditMixin:
    """Shared page-audit plumbing for the three walks below."""

    def setUp(self):
        super().setUp()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._scripts_checked = 0
        self._failures = []

    def audit_page(self, url, label=None):
        """GET `url`, assert it renders, and node-check every inline script."""
        label = label or url
        resp = self.client.get(url, follow=True)
        self.assertEqual(
            resp.status_code, 200,
            f'{label}: expected 200, got {resp.status_code}',
        )
        html = resp.content.decode('utf-8')
        for i, body in enumerate(_iter_inline_scripts(html)):
            self._scripts_checked += 1
            slug = re.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')
            detail = _node_check(body, self._tmpdir.name, f'{slug}_{i}')
            if detail:
                self._failures.append(f'{label} (script #{i}): {detail}')
        return resp

    def assert_all_js_clean(self, min_scripts):
        self.assertGreaterEqual(
            self._scripts_checked, min_scripts,
            'harness self-check: fewer inline scripts found than expected — '
            'the extraction regex or the walk is broken, not the templates',
        )
        self.assertEqual(
            self._failures, [],
            'Inline JS syntax errors (dead-buttons class):\n'
            + '\n'.join(self._failures),
        )


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0ManagedPatientSessionJS(InlineJSAuditMixin, TestCase):
    """Walk Anika's full therapist-managed session with hostile fixtures."""

    def setUp(self):
        super().setUp()
        # The login rate limiter counts POSTs per IP in the process-wide
        # test cache — clear it so suite-order can't 429 our login.
        cache.clear()
        call_command('seed_therapist_demo', stdout=StringIO())
        # Sharpen the seeded notes into the hostile inputs of record:
        # apostrophe + '>', double quotes, and a literal </script>.
        items = list(PrescriptionItem.objects.order_by('order'))
        items[0].notes = "Don't rush. Stop if pain >3."
        items[0].save(update_fields=['notes'])
        items[1].notes = 'Both sides — go "slow". </script><script>alert(1)'
        items[1].save(update_fields=['notes'])

        resp = self.client.post(
            reverse('patient_login'),
            {'phone': '9000000001', 'password': 'patient'},
        )
        self.assertEqual(resp.status_code, 302, 'patient login failed')

    def test_g0_full_session_walk_inline_js_parses(self):
        templates_seen = set()

        self.audit_page(reverse('therapist_session_today'), 'today')

        resp = self.client.post(reverse('therapist_session_start'))
        self.assertEqual(resp.status_code, 302, 'session start failed')

        for idx in range(5):
            resp = self.audit_page(
                reverse('therapist_session_exercise', args=[idx]),
                f'exercise idx {idx}',
            )
            templates_seen.update(t.name for t in resp.templates if t.name)
            self.audit_page(
                reverse('therapist_session_feedback', args=[idx]),
                f'feedback idx {idx}',
            )

        # The seed protocol must exercise BOTH screen variants: camera
        # (glute bridge / clamshell / step-up) and guided (balance / plank).
        self.assertIn('strength_app/v1_exercise_execute.html', templates_seen,
                      'walk never hit the camera screen — coverage regressed')
        self.assertIn('strength_app/therapist_session_exercise.html',
                      templates_seen,
                      'walk never hit the guided screen — coverage regressed')

        self.audit_page(reverse('therapist_session_complete'), 'complete')
        self.audit_page(reverse('v1_pain_stop'), 'pain-stop')

        resp = self.client.post(reverse('therapist_session_complete'),
                                {'overall_pain': 2})
        self.assertEqual(resp.status_code, 302, 'session complete POST failed')
        self.audit_page(reverse('therapist_session_finished'), 'finished')

        # The camera screen alone carries several inline blocks; a low bar
        # of 10 across 14 pages just proves extraction found real scripts.
        self.assert_all_js_clean(min_scripts=10)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0SelfServePatientJS(InlineJSAuditMixin, TestCase):
    """Self-serve (non-managed) patient: dashboard, overview, execute page."""

    def setUp(self):
        super().setUp()
        patient = PatientProfile.objects.create(
            patient_id='G0SELF1',
            name="Self O'Serve",
            phone='9000009971',
            age=30,
            goals='Strength',
            training_history='intermediate',
        )
        StrengthProfile.objects.create(
            patient=patient, assessment_number=1,
            squat_score=3, hinge_score=3, push_score=3,
            pull_score=3, core_score=3, rotate_score=3, lunge_score=3,
        )
        session = self.client.session
        session['patient_id'] = patient.patient_id
        session.save()

    def test_g0_self_serve_main_pages_inline_js_parses(self):
        self.audit_page(reverse('v1_dashboard'), 'dashboard')
        # Overview generates and stores the v1 session working sets…
        self.audit_page(reverse('v1_session_overview'), 'session overview')
        # …which the execute page needs (it redirects to overview otherwise).
        self.audit_page(reverse('v1_execute_exercise', args=[0]),
                        'execute idx 0')
        self.audit_page(reverse('v1_pain_stop'), 'pain-stop')
        self.assert_all_js_clean(min_scripts=4)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0AssessmentFootballConditioningJS(InlineJSAuditMixin, TestCase):
    """E10 (2026-07 exam): camera-template entry routes the original walks
    missed — onboarding strength-test execute (both template variants),
    football assessment execute + nordic diagnostic, conditioning session.
    Hostile GET params ride along (C6 regression)."""

    def setUp(self):
        super().setUp()
        patient = PatientProfile.objects.create(
            patient_id='G0EXT1',
            name="Extended O'Walk",
            phone='9000009973',
            age=24,
            goals='Football',
            training_history='intermediate',
            athlete_tier_eligible=True,
            athlete_tier_active=True,
            athlete_sport='football',
        )
        StrengthProfile.objects.create(
            patient=patient, assessment_number=1,
            squat_score=3, hinge_score=3, push_score=3,
            pull_score=3, core_score=3, rotate_score=3, lunge_score=3,
        )
        session = self.client.session
        session['patient_id'] = patient.patient_id
        session.save()

    def test_g0_extended_pages_inline_js_parses(self):
        self.audit_page(
            reverse('onboarding_strength_test_execute', args=[0]) +
            '?side=left&variant=%0Ahostile', 'strength test 0 hostile')
        self.audit_page(
            reverse('onboarding_strength_test_execute', args=[1]),
            'strength test 1')
        self.audit_page(
            reverse('football_assessment_execute', args=[0]) +
            '?side=%0Ahostile', 'football execute 0 hostile')
        # 2026-07 Part 3: strength_manual template variant (bench press —
        # weight×reps entry) carries its own inline-JS branch.
        self.audit_page(
            reverse('football_assessment_execute', args=[6]) +
            '?side=%0Ahostile', 'football strength test 6 hostile')
        self.audit_page(reverse('football_nordic_camera_test'),
                        'nordic diagnostic')
        self.audit_page(reverse('v1_conditioning_session'), 'conditioning')
        self.assert_all_js_clean(min_scripts=4)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0CoachPagesJS(InlineJSAuditMixin, TestCase):
    """Coach console: squad list + athlete detail."""

    def setUp(self):
        super().setUp()
        user = User.objects.create_user('g0coach', password='g0pass123')
        coach = TherapistProfile.objects.create(
            user=user,
            therapist_id='G0COACH1',
            name='G0 Coach',
            license_number='PT-G0-001',
            specialization='Sports Physiotherapy',
            email='g0coach@example.com',
            phone='9999900098',
        )
        athlete = PatientProfile.objects.create(
            patient_id='G0ATH1',
            name="Athlete O'Hostile",
            phone='9000009972',
            age=22,
            goals='Football',
            training_history='intermediate',
            athlete_tier_eligible=True,
        )
        CoachPatientLink.objects.create(
            coach=coach, patient=athlete, is_active=True,
        )
        self.athlete = athlete
        self.client.force_login(user)

    def test_g0_coach_pages_inline_js_parses(self):
        self.audit_page(reverse('coach_squad'), 'coach squad')
        self.audit_page(
            reverse('coach_athlete_detail', args=[self.athlete.patient_id]),
            'coach athlete detail',
        )
        self.assert_all_js_clean(min_scripts=1)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0SentryLoaderJS(InlineJSAuditMixin, TestCase):
    """Phase 2 (sdlc-2026-07): the Sentry browser loader in _sentry.html is
    DSN-gated (absent in dev/CI) and the DSN enters inline JS only as a
    quoted |escapejs string (rule 2) — proven with a hostile DSN carrying
    both quote styles and a literal </script>."""

    HOSTILE_DSN = (
        'https://k"\'</script><script>alert(1)@o0.ingest.sentry.io/1')

    def setUp(self):
        super().setUp()
        patient = PatientProfile.objects.create(
            patient_id='G0SNTRY1',
            name="Sentry O'Probe",
            phone='9000009974',
            age=30,
            goals='Strength',
            training_history='intermediate',
        )
        StrengthProfile.objects.create(
            patient=patient, assessment_number=1,
            squat_score=3, hinge_score=3, push_score=3,
            pull_score=3, core_score=3, rotate_score=3, lunge_score=3,
        )
        session = self.client.session
        session['patient_id'] = patient.patient_id
        session.save()
        # Console auth is therapist_app.Therapist (user.therapist), NOT
        # strength_app.TherapistProfile.
        from therapist_app.models import Therapist
        self.therapist_user = User.objects.create_user(
            'g0sentry_pt', password='g0pass123')
        Therapist.objects.create(
            user=self.therapist_user,
            full_name='G0 Sentry PT',
            registration_number='PT-G0-002',
        )

    def test_loader_absent_when_dsn_unset(self):
        # SENTRY_DSN defaults to '' in dev/CI — no Sentry markup at all.
        resp = self.client.get(reverse('v1_dashboard'), follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(b'sentry-cdn.com', resp.content)
        self.assertNotIn(b'Sentry.init', resp.content)

    @override_settings(SENTRY_DSN=HOSTILE_DSN)
    def test_loader_present_and_escaped_on_both_consoles(self):
        # Patient side — base_gamified (covers v1_exercise_execute's base).
        resp = self.audit_page(reverse('v1_dashboard'),
                               'patient dashboard + sentry')
        self.assertIn(b'browser.sentry-cdn.com', resp.content)
        # Therapist console — base_therapist.
        self.client.force_login(self.therapist_user)
        resp_t = self.audit_page(reverse('therapist_dashboard'),
                                 'therapist dashboard + sentry')
        self.assertIn(b'browser.sentry-cdn.com', resp_t.content)
        for r in (resp, resp_t):
            # The raw hostile substring must never reach the page — if it
            # did, the </script> would truncate the block (dead-buttons
            # class) and node would flag the orphan.
            self.assertNotIn(b'</script><script>alert(1)@', r.content)
            # CDN-failure guard: on a device where the CDN is blocked or
            # offline the bundle never loads — the inline init must no-op
            # behind window.Sentry, never throw (camera-page safety).
            self.assertIn(b'if (window.Sentry', r.content)
        self.assert_all_js_clean(min_scripts=2)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0MindLabJS(InlineJSAuditMixin, TestCase):
    """Mind Lab runner (K4): its config enters inline JS as a quoted
    |escapejs string. Any game_id the URL accepts must still parse."""

    def setUp(self):
        super().setUp()
        athlete = PatientProfile.objects.create(
            patient_id='G0ML1', name="ML O'Hostile", phone='9000009974',
            age=22, goals='Football', training_history='intermediate',
            athlete_tier_eligible=True, athlete_sport='football',
        )
        user = User.objects.create_user('g0mlcoach', password='g0pass123')
        coach = TherapistProfile.objects.create(
            user=user, therapist_id='G0MLC1', name='G0 ML Coach',
            license_number='PT-G0-002', specialization='S&C',
            email='g0ml@example.com', phone='9999900097',
        )
        CoachPatientLink.objects.create(coach=coach, patient=athlete, is_active=True)
        session = self.client.session
        session['patient_id'] = athlete.patient_id
        session.save()

    def test_g0_mind_lab_runner_inline_js_parses(self):
        for game_id in ('some_game', 'a-b_9', 'x' * 50):
            self.audit_page(reverse('mind_lab_runner', args=[game_id]),
                            f'mind lab runner {game_id[:8]}')
        self.assert_all_js_clean(min_scripts=3)

    @override_settings(MIND_LAB_ENABLED=True)
    def test_g0_mind_lab_checkin_pages_inline_js_parse(self):
        """Check-In 4 and the visitor page carry no inline JS of their own;
        this keeps them under the rule-2 harness if that ever changes."""
        self.audit_page(reverse('mind_lab_checkin'), 'mind lab checkin')
        self.audit_page(reverse('mind_lab_visitor'), 'mind lab visitor')
        self.assert_all_js_clean(min_scripts=0)

    @override_settings(MIND_LAB_ENABLED=True)
    def test_g0_pass_window_pages_inline_js_parse(self):
        """Pass Window (athlete, on a full day) and its visitor page carry
        config as a quoted |escapejs string parsed in JS."""
        from strength_app.models import MindLabCheckIn
        from strength_app.models import PatientProfile
        athlete = PatientProfile.objects.get(patient_id=self.client.session['patient_id'])
        MindLabCheckIn.objects.create(
            athlete=athlete, sleep_bucket='over_6', stress=2, energy=4, focus=4,
            pain_light='green', gate_applied='full', day_label='full')
        self.audit_page(reverse('pass_window'), 'pass window')
        self.audit_page(reverse('pass_window_visitor'), 'pass window visitor')
        self.assert_all_js_clean(min_scripts=2)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
@override_settings(RTP_ENABLED=True)
class TestG0RtpTier2PagesJS(InlineJSAuditMixin, TestCase):
    """RTP Tier 2: the post-session form with the injury questions and the coach
    page with the status strip. Neither block adds inline JS; this keeps both
    pages under the rule-2 harness with the new markup rendered."""

    def setUp(self):
        super().setUp()
        from strength_app.rtp.models import InjuryEpisode
        user = User.objects.create_user('g0rtpcoach', password='g0pass123')
        coach = TherapistProfile.objects.create(
            user=user, therapist_id='G0RTPC1', name='G0 RTP Coach',
            license_number='PT-G0-RTP', specialization='S&C',
            email='g0rtp@example.com', phone='9999900096',
        )
        athlete = PatientProfile.objects.create(
            patient_id='G0RTP1', name="Rtp O'Hostile", phone='9000009971', age=22,
            goals='Football', training_history='intermediate', athlete_tier_eligible=True,
        )
        CoachPatientLink.objects.create(coach=coach, patient=athlete, is_active=True)
        InjuryEpisode.objects.create(patient=athlete)
        self.athlete, self.coach_user = athlete, user
        session = self.client.session
        session['patient_id'] = athlete.patient_id
        session.save()

    def test_g0_rtp_feedback_and_coach_pages_inline_js_parse(self):
        page = self.client.get(reverse('v1_post_session_feedback'))
        self.assertContains(page, 'rtpInjuryQuestions')
        self.audit_page(reverse('v1_post_session_feedback'), 'feedback with injury questions')
        self.client.force_login(self.coach_user)
        page = self.client.get(reverse('coach_athlete_detail', args=[self.athlete.patient_id]))
        self.assertContains(page, 'rtpCoachView')
        self.audit_page(reverse('coach_athlete_detail', args=[self.athlete.patient_id]),
                        'coach detail with rtp strip')
        # Tier 3: the therapist inbox page, the squad page and the athlete status line.
        self.audit_page(reverse('rtp_inbox'), 'rtp inbox')
        self.audit_page(reverse('coach_squad'), 'coach squad with rtp line')
        from strength_app.rtp import availability as av
        PatientProfile.objects.filter(pk=self.athlete.pk).update(athlete_sport='football')
        av.place_hold(self.athlete, role=av.SYSTEM, reason='session_feedback')
        self.client.logout()
        session = self.client.session
        session['patient_id'] = self.athlete.patient_id
        session.save()
        page = self.client.get(reverse('athlete_today'))
        self.assertContains(page, 'rtpAthleteStatus')
        self.audit_page(reverse('athlete_today'), 'athlete today with status line')
        self.assert_all_js_clean(min_scripts=2)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
@override_settings(EXHIBITION_MODE=True)
class TestG0ExhibitionJS(InlineJSAuditMixin, TestCase):
    """Exhibition pages (anonymous): the squat wrapper's config enters inline JS
    as a quoted |escapejs string parsed in JS; the index carries no inline JS."""

    def test_g0_exhibition_pages_inline_js_parse(self):
        self.audit_page(reverse('exhibition_index'), 'exhibition index')
        self.audit_page(reverse('exhibition_squat'), 'exhibition squat')
        self.audit_page(reverse('exhibition_games'), 'exhibition games')
        self.audit_page(reverse('exhibition_progression'), 'exhibition progression')
        self.assert_all_js_clean(min_scripts=5)


@unittest.skipUnless(NODE, 'node is required for inline-JS syntax checking')
class TestG0TherapistBuilderJS(InlineJSAuditMixin, TestCase):
    """Program Builder tab (2026-12 lower back protocol): protocol data enters
    the page only through json_script, and the builder's inline script still
    parses with a hostile seeded note on a prescription item."""

    def setUp(self):
        super().setUp()
        cache.clear()
        call_command('seed_therapist_demo', stdout=StringIO())
        item = PrescriptionItem.objects.order_by('order').first()
        item.notes = 'Both sides — go "slow". </script><script>alert(1)'
        item.save(update_fields=['notes'])
        self.link = item.prescription.link
        self.client.force_login(self.link.therapist.user)

    def test_g0_builder_tab_inline_js_parses(self):
        url = reverse('therapist_patient_detail', args=[self.link.id]) + '?tab=builder'
        resp = self.audit_page(url, 'therapist builder')
        self.assertIn(b'id="builder-protocols-data"', resp.content)
        self.assertNotIn(b'</script><script>alert(1)', resp.content)
        self.assert_all_js_clean(min_scripts=1)
