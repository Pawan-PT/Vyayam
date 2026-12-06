"""Build step 6a (round5_review #9): forward only. Read-only dry run.
Step 7 adds the heart counts (red heart-key records, stored heart answers
with no heart hold). It still writes nothing.

Counts users whose OLD rows would change if the step 6a rules were applied
backwards. Step 6a itself changes no old row: a hold record opens only on a
new onboarding answer. The owner decides any backfill.

Writes nothing: every query is a read, and the whole run sits in a
transaction that is always rolled back.

Usage:
    python manage.py step6a_hold_dry_run
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from strength_app.models import PatientProfile, RedFlagEvent
from strength_app.rtp.models import AvailabilityStatus, HoldRecord


def counts():
    open_red = set(HoldRecord.objects.filter(
        closed_at__isnull=True, kind__in=HoldRecord.NO_LIFT_KINDS).values_list('patient_id', flat=True))
    stop_ids = set(PatientProfile.objects.filter(absolute_stop=True).values_list('pk', flat=True))
    # Newest stop event per user is a self-clear and the user is not stopped now.
    self_cleared = set()
    seen = set()
    for pid, change in (RedFlagEvent.objects
                        .filter(change_type__in=('absolute_stop_set', 'absolute_stop_cleared'))
                        .order_by('patient_id', '-changed_at', '-id')
                        .values_list('patient_id', 'change_type')):
        if pid in seen:
            continue
        seen.add(pid)
        if change == 'absolute_stop_cleared':
            self_cleared.add(pid)
    self_cleared -= stop_ids
    legacy_hold = set(AvailabilityStatus.objects.filter(medical_hold=True)
                      .values_list('patient_id', flat=True))
    with_any_record = set(HoldRecord.objects.filter(closed_at__isnull=True)
                          .values_list('patient_id', flat=True))
    # Step 7 (forward only): heart answers stored before step 7.
    from strength_app.red_triggers import ONBOARDING_HEART_KEYS
    from strength_app.v1_onboarding_views import ABSOLUTE_STOP_OPTIONS
    heart_labels = [label for key, label in ABSOLUTE_STOP_OPTIONS if key in ONBOARDING_HEART_KEYS]
    red_heart_keys = set(HoldRecord.objects.filter(
        closed_at__isnull=True, kind=HoldRecord.RED, source__in=list(ONBOARDING_HEART_KEYS))
        .values_list('patient_id', flat=True))
    open_heart = set(HoldRecord.objects.filter(closed_at__isnull=True, kind=HoldRecord.HEART)
                     .values_list('patient_id', flat=True))
    heart_answer = {pk for pk, reason in PatientProfile.objects.filter(absolute_stop=True)
                    .values_list('pk', 'absolute_stop_reason')
                    if any(label in (reason or '') for label in heart_labels)}
    heart_change = red_heart_keys | (heart_answer - open_heart)
    return {
        'heart_red_records_would_become_heart': len(red_heart_keys),
        'heart_stop_answer_without_heart_hold': len(heart_answer - open_heart),
        'users_would_change_step7': len(heart_change),
        'absolute_stop_without_red_hold': len(stop_ids - open_red),
        'self_cleared_stop_would_stop_again': len(self_cleared - open_red),
        'medical_hold_without_record': len(legacy_hold - with_any_record),
        'users_would_change': len(((stop_ids | self_cleared) - open_red)
                                  | (legacy_hold - with_any_record)),
    }


class Command(BaseCommand):
    help = 'Step 6a dry run: count users whose old rows a backfill would change. Writes nothing.'

    def handle(self, *args, **options):
        with transaction.atomic():
            result = counts()
            transaction.set_rollback(True)
        for key, value in result.items():
            self.stdout.write(f'{key}: {value}')
        self.stdout.write('Dry run only. No row was written. The owner decides any backfill.')
