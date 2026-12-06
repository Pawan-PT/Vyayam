"""Build step 4: youth age band, growth stage and the youth gate
(research/E/build_order.md step 4; E02 and the E-O9 field gate).

No child row can exist today (sign-up is 18-100, E-G4 off), so step 4 is
schema plus one gate. Minors here are made with objects.create(age=15):
model validators do not run on save().
"""
import importlib
import os
import re
from datetime import date

from django.contrib.admin.sites import site as admin_site
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase

from strength_app.models import PatientProfile
from strength_app.rtp.models import AuditLog, YouthHeightRecord
from strength_app.rtp import guardian
from strength_app.youth import YOUTH_BLOCK_TEXT, youth_block

_n = [0]
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(APP_DIR)


def make(pid, age, **extra):
    _n[0] += 1
    return PatientProfile.objects.create(
        patient_id=pid, name='Youth ' + pid, phone='94%08d' % _n[0],
        goals='Strength', age=age, **extra)


def _source_files():
    for top in ('strength_app', 'therapist_app', 'vyayam_project'):
        for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, top)):
            dirnames[:] = [d for d in dirnames
                           if d not in ('tests', 'migrations', '__pycache__')]
            for name in filenames:
                if name.endswith('.py'):
                    yield os.path.join(dirpath, name)


class MigrationDefaults(TestCase):

    def test_new_row_defaults_unknown(self):
        p = make('Y4D1', 30)
        p.refresh_from_db()
        self.assertEqual(p.age_band, 'unknown')
        self.assertEqual(p.growth_stage, 'unknown')

    def test_migration_adds_unknown_defaults(self):
        mig = importlib.import_module(
            'strength_app.migrations.0034_youth_fields').Migration
        fields = {op.name: op.field for op in mig.operations
                  if op.__class__.__name__ == 'AddField'}
        self.assertEqual(fields['age_band'].default, 'unknown')
        self.assertEqual(fields['growth_stage'].default, 'unknown')
        made = [op.name for op in mig.operations
                if op.__class__.__name__ == 'CreateModel']
        self.assertEqual(made, ['YouthHeightRecord'])

    def test_every_band_and_stage_value_is_marked_unsigned(self):
        for choices in (PatientProfile.AGE_BAND_CHOICES,
                        PatientProfile.GROWTH_STAGE_CHOICES):
            for value, label in choices:
                if value != 'unknown':
                    self.assertIn('(unsigned)', label)


class YouthBlockCases(TestCase):

    def test_valid_adult_ages_pass(self):
        for age in (18, 30, 100):
            self.assertIsNone(youth_block(make('Y4A%d' % age, age)))

    def test_bad_ages_block(self):
        for age, reason in ((15, 'under_18'), (17, 'under_18'), (0, 'under_18'),
                            (-1, 'under_18'), (101, 'over_100')):
            p = make('Y4B%d' % (age + 10), age)
            self.assertEqual(youth_block(p), reason, age)

    def test_missing_or_malformed_age_blocks(self):
        self.assertEqual(youth_block(None), 'no_patient')
        self.assertEqual(youth_block(object()), 'age_missing')
        for raw in (None,):
            self.assertEqual(youth_block(PatientProfile(age=raw)), 'age_missing')
        for raw in ('30', 30.5, True):
            self.assertEqual(youth_block(PatientProfile(age=raw)), 'age_invalid', raw)

    def test_fields_never_change_the_result(self):
        adult = make('Y4F1', 30, age_band='y2', growth_stage='circa_phv')
        self.assertIsNone(youth_block(adult))
        for band, stage in (('unknown', 'unknown'), ('y3', 'post_phv')):
            minor = make('Y4F' + band + stage[:3], 15,
                         age_band=band, growth_stage=stage)
            self.assertEqual(youth_block(minor), 'under_18')

    def test_text_is_not_a_referral(self):
        low = YOUTH_BLOCK_TEXT.lower()
        self.assertIn('18 to 100', low)
        for word in ('doctor', 'physio', 'therapist', 'clinician', 'injury'):
            self.assertNotIn(word, low)


class NoAutomaticBand(TestCase):

    def test_minor_with_height_stays_unknown(self):
        p = make('Y4N1', 13, height_cm=160.0)
        p.height_cm = 168.0
        p.save()
        p.refresh_from_db()
        self.assertEqual((p.age_band, p.growth_stage), ('unknown', 'unknown'))

    def test_no_code_sets_band_or_stage(self):
        pat = re.compile(r"\b(age_band|growth_stage)\s*=(?!=)|"
                         r"['\"](age_band|growth_stage)['\"]\s*:")
        hits = []
        for path in _source_files():
            if path.endswith(os.path.join('strength_app', 'models.py')):
                continue  # the field definitions
            with open(path, encoding='utf-8', errors='replace') as fh:
                for i, line in enumerate(fh, 1):
                    if pat.search(line):
                        hits.append('%s:%d' % (path, i))
        self.assertEqual(hits, [])


class NoMaturityOffset(TestCase):

    def test_no_maturity_offset_or_adult_height_code(self):
        pat = re.compile(r'maturity_offset|predicted_adult|adult_height|'
                         r'years_from_phv|peak_height|mirwald|khamis', re.I)
        hits = []
        for path in _source_files():
            with open(path, encoding='utf-8', errors='replace') as fh:
                for i, line in enumerate(fh, 1):
                    if pat.search(line):
                        hits.append('%s:%d' % (path, i))
        self.assertEqual(hits, [])

    def test_youth_block_reads_age_only(self):
        src = open(os.path.join(APP_DIR, 'youth.py'), encoding='utf-8').read()
        code = src.split('def youth_block', 1)[1].split('"""')[2]  # body, no docstring
        for word in ('age_band', 'growth_stage', 'height'):
            self.assertNotIn(word, code)


class RepeatHeightWrites(TestCase):

    def setUp(self):
        self.minor = make('Y4H1', 15)

    def test_create_refused_without_consent(self):
        with self.assertRaises(ValidationError):
            YouthHeightRecord.objects.create(
                patient=self.minor, height_cm=160, measured_on=date(2026, 12, 1))
        self.assertFalse(YouthHeightRecord.objects.exists())
        self.assertTrue(AuditLog.objects.filter(
            action='child_write', outcome='denied').exists())

    def test_create_refused_with_pending_consent(self):
        consent = guardian.record_pending('9876543210', 'training_log', 'v1')
        self.assertIsNotNone(consent)
        with self.assertRaises(ValidationError):
            YouthHeightRecord.objects.create(
                patient=self.minor, consent=consent, height_cm=160,
                measured_on=date(2026, 12, 1))
        self.assertFalse(YouthHeightRecord.objects.exists())

    def test_bulk_writes_refused(self):
        consent = guardian.record_pending('9876543210', 'training_log', 'v1')
        row = YouthHeightRecord(patient=self.minor, consent=consent,
                                height_cm=160, measured_on=date(2026, 12, 1))
        with self.assertRaises(ValidationError):
            YouthHeightRecord.objects.bulk_create([row])
        with self.assertRaises(ValidationError):
            YouthHeightRecord.objects.all().update(height_cm=1)
        with self.assertRaises(ValidationError):
            YouthHeightRecord.objects.bulk_update([row], ['height_cm'])
        self.assertFalse(YouthHeightRecord.objects.exists())


class AdminReadOnly(TestCase):

    def test_youth_fields_read_only_and_heights_locked(self):
        req = RequestFactory().get('/admin/')
        pp_admin = admin_site._registry[PatientProfile]
        ro = pp_admin.get_readonly_fields(req)
        self.assertIn('age_band', ro)
        self.assertIn('growth_stage', ro)
        h_admin = admin_site._registry[YouthHeightRecord]
        self.assertFalse(h_admin.has_add_permission(req))
        self.assertFalse(h_admin.has_change_permission(req))
        self.assertFalse(h_admin.has_delete_permission(req))


class AdultFlowUnchanged(TestCase):

    def test_no_template_asks_growth_questions(self):
        pat = re.compile(r'age_band|growth_stage|PHV|growth spurt|'
                         r'maturity|height velocity', re.I)
        hits = []
        for dirpath, _, filenames in os.walk(os.path.join(APP_DIR, 'templates')):
            for name in filenames:
                if name.endswith('.html'):
                    path = os.path.join(dirpath, name)
                    with open(path, encoding='utf-8', errors='replace') as fh:
                        if pat.search(fh.read()):
                            hits.append(path)
        self.assertEqual(hits, [])

    def test_onboarding_code_has_no_youth_fields(self):
        src = open(os.path.join(APP_DIR, 'v1_onboarding_views.py'),
                   encoding='utf-8', errors='replace').read()
        for word in ('age_band', 'growth_stage', 'YouthHeightRecord'):
            self.assertNotIn(word, src)

    def test_adult_is_not_blocked(self):
        self.assertIsNone(youth_block(make('Y4U1', 28)))
