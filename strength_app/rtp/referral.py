"""Build step 1: doctor referral storage for rules E-O1, E-O2 and E-O7.

Storage only. No rule, view or gate calls this module yet (build step 6 wires
it). A referral never lifts a hold, never clears an athlete, never changes a
stage, status or plan. Every write, allowed or denied, goes to AuditLog.

Under-18 athletes are refused until guardian consent (build step 2) ships:
storing a referral would store child health data before consent.
"""
from django.utils import timezone

from . import audit
from . import availability as av
from .models import DoctorProfile, ReferralRecord

ADULT_AGE = 18


def _deny(action, actor, role, patient, reason, **detail):
    audit.log(action, 'denied', actor=actor, role=role or '', patient=patient,
              reason=reason, **detail)
    return None


def is_minor(patient):
    """Fail closed: a missing or bad age counts as a minor."""
    age = getattr(patient, 'age', None)
    return not isinstance(age, int) or isinstance(age, bool) or age < ADULT_AGE


def create(patient, doctor, rule_id, urgency, *, actor=None, role=av.SYSTEM,
           source_red_flag=None, source_note=''):
    """Store one referral. The app ('system', no actor) or the athlete's therapist
    may write one. The role comes from the actor, never from the caller (F2).
    Returns the ReferralRecord, or None if denied."""
    action = 'referral_create'
    if av.is_doctor(actor):
        return _deny(action, actor, av.DOCTOR, patient, 'doctor_cannot_refer')
    if actor is None:
        if role != av.SYSTEM:
            return _deny(action, actor, role, patient, 'no_actor')
    else:
        if role == av.SYSTEM:
            return _deny(action, actor, role, patient, 'actor_claims_system')
        role = av.resolve_role(actor, patient)
        if role != av.THERAPIST:
            return _deny(action, actor, role, patient, 'therapist_or_system_only')
    if is_minor(patient):
        return _deny(action, actor, role, patient, 'minor_needs_consent')
    if not isinstance(doctor, DoctorProfile) or not doctor.is_active:
        return _deny(action, actor, role, patient, 'no_active_doctor')
    if rule_id not in dict(ReferralRecord.RULE_CHOICES):
        return _deny(action, actor, role, patient, 'bad_rule', rule_id=str(rule_id)[:8])
    if urgency not in dict(ReferralRecord.URGENCY_CHOICES):
        return _deny(action, actor, role, patient, 'bad_urgency', urgency=str(urgency)[:10])
    if source_red_flag is not None and source_red_flag.patient_id != patient.pk:
        return _deny(action, actor, role, patient, 'source_other_patient')
    row = ReferralRecord.objects.create(
        patient=patient, doctor=doctor, rule_id=rule_id, urgency=urgency,
        source_red_flag=source_red_flag, source_note=str(source_note)[:200],
        created_by_role=role)
    audit.log(action, 'allowed', actor=actor, role=role, patient=patient,
              referral_id=row.pk, rule_id=rule_id, urgency=urgency, doctor_id=doctor.pk)
    return row


def linked_doctor(patient):
    """Step 6a (conductor ruling): the doctor on THIS athlete's newest referral,
    if still active. No other link exists; never another athlete's doctor."""
    newest = (ReferralRecord.objects.filter(patient=patient)
              .select_related('doctor').order_by('-created_at', '-id').first())
    return newest.doctor if newest is not None else None


def refer_red(patient, urgency, rule_ids=(), router='E-O2'):
    """Step 6a: an E-O2 referral after a red hold opens. Never raises and never
    touches the hold, which stands whatever happens here. source_note carries
    the rule id only: the trigger key stays in the HoldRecord (A s5_25).
    Step 6b: rule_ids (the trigger rules, e.g. E-F2) follow 'E-O2'.
    Step 7: router is the rule's own E-O1 / E-O2 / E-O7."""
    if router not in dict(ReferralRecord.RULE_CHOICES):
        router = 'E-O2'  # fail closed to the red-flag route
    note = ' '.join([router] + [str(r) for r in rule_ids])[:200]
    try:
        doctor = linked_doctor(patient)
        if doctor is None:
            return _deny('referral_create', None, av.SYSTEM, patient, 'no_linked_doctor',
                         rule_id=router, source_note=note)
        from django.db import transaction
        with transaction.atomic():  # a failure here cannot undo the hold
            return create(patient, doctor, router, urgency, source_note=note)
    except Exception as exc:  # the hold must stand; record why no referral
        try:
            _deny('referral_create', None, av.SYSTEM, patient, 'error',
                  error=type(exc).__name__, rule_id=router, source_note=note)
        except Exception:
            pass
        return None


def for_doctor(doctor):
    """The only referrals a doctor may see: their own."""
    if not isinstance(doctor, DoctorProfile) or not doctor.is_active:
        return ReferralRecord.objects.none()
    return ReferralRecord.objects.filter(doctor=doctor)


def mark_seen(referral, *, actor):
    """The named doctor records that the athlete was seen. Nothing else changes:
    the hold, stage, status, clearances and plan stay as they are."""
    action = 'referral_seen'
    patient = referral.patient
    if not isinstance(actor, DoctorProfile) or not actor.is_active:
        return _deny(action, actor, av.resolve_role(actor, patient), patient, 'doctor_only',
                     referral_id=referral.pk) or False
    if referral.doctor_id != actor.pk:
        return _deny(action, actor, av.DOCTOR, patient, 'other_doctor',
                     referral_id=referral.pk) or False
    if referral.state != ReferralRecord.OPEN:
        return _deny(action, actor, av.DOCTOR, patient, 'not_open',
                     referral_id=referral.pk) or False
    referral.state, referral.seen_at = ReferralRecord.SEEN, timezone.now()
    referral.save(update_fields=['state', 'seen_at', 'updated_at'])
    audit.log(action, 'allowed', actor=actor, role=av.DOCTOR, patient=patient,
              referral_id=referral.pk)
    return True
