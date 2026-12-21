"""Lower back protocol (2026-12): one-click add in the Program Builder, the
per-rep hold field, and the patient-side walk through all eight exercises.

Covers the whole path: catalog + protocol data -> builder page -> publish
(therapist doses saved exactly) -> copy week keeps holds -> patient session
shows each exercise with its filmed demo and its hold.
"""

import json
import re
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.db.models import Max
from django.test import TestCase
from django.urls import reverse
from django.utils.html import escape

from .exercise_catalog import EXERCISES_BY_ID, PROTOCOLS
from .models import Prescription, PrescriptionItem, TherapistPatientLink

VIDEOS_DIR = Path(settings.BASE_DIR) / 'strength_app' / 'static' / 'strength_app' / 'videos'

LOWER_BACK = next(p for p in PROTOCOLS if p['protocol_id'] == 'lower_back')

# Pawan's list, in his order (2026-12). His "pelvic tilt" clip is titled and
# shows pelvic rotation; his "hip extension in supine" clip is prone.
EXPECTED_NAMES = [
    'Straight Leg Raise', 'Supine Hip Abduction', 'Adductor Squeeze',
    'Glute Bridge', 'Knee to Chest', 'Side-lying Hip Abduction',
    'Pelvic Rotation', 'Prone Hip Extension',
]


class TestLowerBackProtocolData(TestCase):

    def test_protocol_lists_the_eight_exercises_in_order(self):
        names = [EXERCISES_BY_ID[x['exercise_id']]['name'] for x in LOWER_BACK['items']]
        self.assertEqual(names, EXPECTED_NAMES)

    def test_every_exercise_has_its_filmed_demo_on_disk(self):
        for x in LOWER_BACK['items']:
            key = EXERCISES_BY_ID[x['exercise_id']]['v2_exercise_key']
            self.assertTrue(key, x['exercise_id'])
            self.assertTrue((VIDEOS_DIR / f'{key}.mp4').is_file(), f'{key}.mp4 missing')

    def test_doses_fit_the_save_program_bounds(self):
        for x in LOWER_BACK['items']:
            self.assertTrue(1 <= x['sets'] <= 10, x)
            self.assertTrue(1 <= x['reps'] <= 100, x)
            self.assertTrue(0 <= x['hold_seconds'] <= 300, x)
            self.assertTrue(0 <= x['rest_seconds'] <= 600, x)

    def test_every_exercise_but_the_squeeze_uses_the_camera(self):
        # 2026-12 (feat/lbp-camera): seven camera coaches. The adductor
        # squeeze is isometric — nothing visible moves — so it stays guided
        # with the squeeze pacer instead of a fabricated camera count.
        guided = [x['exercise_id'] for x in LOWER_BACK['items']
                  if not EXERCISES_BY_ID[x['exercise_id']]['v2_ghost_supported']]
        self.assertEqual(guided, ['ex_adductor_squeeze'])


class _SeededTherapistMixin:
    """Seeded demo: Dr Shah (therapist) and Anika (managed patient)."""

    def setUp(self):
        super().setUp()
        cache.clear()  # login rate limiter lives in the process-wide cache
        call_command('seed_therapist_demo', stdout=StringIO())
        self.link = TherapistPatientLink.objects.get(patient__username='anika')
        self.client.force_login(self.link.therapist.user)
        self.week = max(
            self.link.current_week,
            self.link.prescriptions.aggregate(w=Max('week_number'))['w'] or 1,
        )

    def publish(self, items):
        resp = self.client.post(
            reverse('therapist_save_program', args=[self.link.id]),
            data=json.dumps({'week_number': self.week, 'items': items, 'publish': True}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()


class TestBuilderProtocolButton(_SeededTherapistMixin, TestCase):

    def test_builder_shows_one_click_protocol(self):
        url = reverse('therapist_patient_detail', args=[self.link.id]) + '?tab=builder'
        html = self.client.get(url).content.decode()
        self.assertIn('Pre-existing protocols', html)
        self.assertIn('Lower back protocol', html)
        self.assertIn('data-protocol-id="lower_back"', html)
        self.assertIn('Add all 8', html)
        self.assertIn('<input data-k="hold_seconds"', html)
        start = html.index('id="builder-protocols-data"')
        payload = html[html.index('>', start) + 1:html.index('</script>', start)]
        data = json.loads(payload)
        self.assertEqual(data[0]['items'], LOWER_BACK['items'])
        self.assertEqual(data[0]['names'], EXPECTED_NAMES)


class TestPublishProtocolWeek(_SeededTherapistMixin, TestCase):

    def protocol_items(self):
        # What the builder posts after one click: the protocol doses.
        return [dict(x, exercise_name=EXERCISES_BY_ID[x['exercise_id']]['name'], load='BW')
                for x in LOWER_BACK['items']]

    def test_publish_saves_the_therapists_edited_doses(self):
        items = self.protocol_items()
        items[0].update(sets=2, reps=12, hold_seconds=8, rest_seconds=45)  # therapist edits
        items[1]['hold_seconds'] = 999   # out of range -> clamped
        del items[2]['hold_seconds']     # missing -> no hold
        r = self.publish(items)
        self.assertEqual(r['item_count'], 8)
        saved = list(Prescription.objects.get(link=self.link, week_number=self.week)
                     .items.order_by('order'))
        self.assertEqual([s.exercise_name for s in saved], EXPECTED_NAMES)
        first = saved[0]
        self.assertEqual((first.sets, first.reps, first.hold_seconds, first.rest_seconds),
                         (2, 12, 8, 45))
        self.assertEqual(saved[1].hold_seconds, 300)
        self.assertEqual(saved[2].hold_seconds, 0)
        self.assertEqual(saved[4].hold_seconds, 10)  # knee to chest default

    def test_copy_last_week_keeps_the_holds(self):
        self.publish(self.protocol_items())
        self.client.post(reverse('therapist_copy_week', args=[self.link.id]))
        copied = Prescription.objects.get(link=self.link, week_number=self.week + 1)
        self.assertEqual([i.hold_seconds for i in copied.items.order_by('order')],
                         [x['hold_seconds'] for x in LOWER_BACK['items']])


class TestPatientWalksTheProtocol(_SeededTherapistMixin, TestCase):

    def test_patient_sees_each_exercise_with_demo_and_hold(self):
        self.publish([dict(x, load='BW') for x in LOWER_BACK['items']])
        self.client.logout()
        resp = self.client.post(reverse('patient_login'),
                                {'phone': '9000000001', 'password': 'patient'})
        self.assertEqual(resp.status_code, 302, 'patient login failed')

        today = self.client.get(reverse('therapist_session_today')).content.decode()
        for name in EXPECTED_NAMES:
            self.assertIn(name, today)
        self.assertIn('hold 10s', today)

        self.assertEqual(self.client.post(reverse('therapist_session_start')).status_code, 302)
        for idx, x in enumerate(LOWER_BACK['items']):
            entry = EXERCISES_BY_ID[x['exercise_id']]
            resp = self.client.get(reverse('therapist_session_exercise', args=[idx]))
            self.assertEqual(resp.status_code, 200, entry['name'])
            html = resp.content.decode()
            templates = {t.name for t in resp.templates if t.name}
            how_to = escape(entry['description'][:40])
            if entry['v2_ghost_supported']:
                # Camera coach page: its key, the camera-position card, the
                # catalog how-to text, and the therapist's hold.
                self.assertIn('strength_app/v1_exercise_execute.html', templates)
                self.assertIn(f'const EXERCISE_ID   = "{entry["v2_exercise_key"]}";', html)
                self.assertIn('id="camPositionCard"', html)
                self.assertIn('<strong>How to do it:</strong> ' + how_to, html)
                self.assertIn(f'const HOLD_SECONDS    = parseInt("{x["hold_seconds"]}", 10)', html)
                if x['hold_seconds']:
                    self.assertIn(f"· hold {x['hold_seconds']}s each", html)
                else:
                    self.assertNotIn('s each ·', html)
            else:
                self.assertIn('strength_app/therapist_session_exercise.html', templates)
                # A multi-line {# #} is not a Django comment: it leaked as
                # visible text above the demo clip until 2026-12.
                self.assertNotIn('{#', html)
                self.assertIn(f"videos/{entry['v2_exercise_key']}.mp4", html)
                # 2026-12 (Pawan's device test): the demo starts by itself
                # (muted autoplay, looping) — it no longer waits for a tap.
                tag = re.search(r'<video id="guidedDemoVideo"[^>]*>', html).group(0)
                for attr in ('autoplay', 'muted', 'playsinline', 'loop'):
                    self.assertIn(attr, tag)
                self.assertIn(how_to, html)
                self.assertIn('Hold each rep', html)
                self.assertIn(f"<strong>{x['hold_seconds']}s</strong>", html)
                # Adductor squeeze: the squeeze pacer, timed to the hold.
                self.assertIn('Count-along pacer', html)
                self.assertIn(f"squeeze {x['hold_seconds']}s, relax 3s", html)
