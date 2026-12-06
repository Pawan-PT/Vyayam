"""S3 availability service + S4 guards. The one place that decides who may change what.

Authority is therapist > coach > app.
- Only a therapist lifts a hold, changes a stage number, or loosens a status.
- A coach can add restriction or a hold, never remove one. A coach is locked out
  completely while the athlete is on medical hold or in a rehab stage.
- The app ('system') can only place a hold. It never lifts one, never declares an
  athlete fit, and never touches the stage number.
Every denied write is written to AuditLog as "denied".

Pain for gating comes from the session feedback record, never PainEvent.
Everything here is inert unless settings.RTP_ENABLED is on.
"""
from django.conf import settings

from . import audit, config
from .models import (AvailabilityStatus, ClearanceRecord, CoachTherapistLink, DoctorProfile,
                     HoldRecord, InjuryEpisode)

AVAILABLE, MODIFIED, REHAB_STAGE, RESTRICTED = 'available', 'modified', 'rehab_stage', 'restricted'
MEDICAL_HOLD = 'medical hold'

THERAPIST, COACH, SYSTEM = 'therapist', 'coach', 'system'
# Build step 1: a doctor receives referrals only. Never returned by resolve_role,
# and it overrides any role a caller passes, so it can never pass a therapist check.
DOCTOR = 'doctor'


def is_doctor(actor):
    """True for a DoctorProfile, and for any profile whose user also has one
    (F1: fail closed whichever profile was added first)."""
    if actor is None:
        return False
    if isinstance(actor, DoctorProfile):
        return True
    user_id = getattr(actor, 'user_id', None)
    return user_id is not None and DoctorProfile.objects.filter(user_id=user_id).exists()


def _role_for(actor, patient, role):
    if is_doctor(actor):
        return DOCTOR
    return role or resolve_role(actor, patient)

# Loosest to tightest. A coach may only move to an equal or higher rank.
_RANK = {AVAILABLE: 0, MODIFIED: 1, RESTRICTED: 2}

# Keys a flag review must never carry. A flag review cannot change status.
_STATUS_KEYS = {'status', 'set_status', 'override', 'stage', 'stage_number',
                'medical_hold', 'availability', 'base_status'}

LOCKED_MESSAGE = 'Locked. This athlete is under therapist control.'
REDUCE_ONLY_MESSAGE = 'This athlete is restricted. You can only remove exercises.'


def enabled():
    return bool(getattr(settings, 'RTP_ENABLED', False))


# --- reads ------------------------------------------------------------------

def _row(patient):
    return AvailabilityStatus.objects.filter(patient=patient).first()


def effective_status(patient):
    """'available', 'modified', 'rehab stage N', 'restricted' or 'medical hold'. Hold wins."""
    row = _row(patient)
    if row is None:
        return AVAILABLE
    if row.medical_hold:
        return MEDICAL_HOLD
    if row.base_status == REHAB_STAGE:
        return f'rehab stage {row.stage_number}' if row.stage_number else 'rehab stage'
    return row.base_status


def is_held(patient):
    if not enabled():
        return False
    row = _row(patient)
    return bool(row and row.medical_hold)


def has_active_episode(patient):
    return InjuryEpisode.objects.filter(patient=patient, closed_at__isnull=True).exists()


def resolve_role(actor, patient):
    """therapist, coach or None. `actor` is a TherapistProfile."""
    if actor is None or is_doctor(actor):
        return None
    if patient.assigned_therapist_id == actor.id:
        return THERAPIST
    supervised = CoachTherapistLink.objects.filter(
        therapist=actor, is_active=True,
        coach__athletes__patient=patient, coach__athletes__is_active=True,
    ).exists()
    if supervised:
        return THERAPIST
    if patient.coaches.filter(coach=actor, is_active=True).exists():
        return COACH
    return None


# --- writes -----------------------------------------------------------------

def _deny(action, actor, role, patient, reason, **detail):
    audit.log(action, 'denied', actor=actor, role=role or '', patient=patient,
              reason=reason, **detail)
    return False


def _get_or_create(patient):
    row, _ = AvailabilityStatus.objects.get_or_create(patient=patient)
    return row


def open_red_holds(patient):
    """Step 6a: open red or heart hold records. No role can lift these."""
    return HoldRecord.objects.filter(patient=patient, closed_at__isnull=True,
                                     kind__in=HoldRecord.NO_LIFT_KINDS)


def treating_clinician(patient):
    """Step 8: the TherapistProfile of the treating clinician: the therapist (same
    user) who owns the published therapist_app plan on the active link, and no one
    else. Fix 1: None in every other case (no assigned-therapist fallback: A s4_17,
    s5_24 route to the clinician who owns the return plan)."""
    from ..back_lane import published_therapist_plan
    from ..models import TherapistProfile
    rx = published_therapist_plan(patient)
    if rx is not None:
        return TherapistProfile.objects.filter(user_id=rx.link.therapist.user_id).first()
    return None


def is_owner(actor, patient):
    """Step 8: True only for the treating clinician themselves. A doctor by role,
    another therapist, a coach, the athlete or the app is never the owner."""
    from ..models import TherapistProfile
    if not isinstance(actor, TherapistProfile) or is_doctor(actor):
        return False
    owner = treating_clinician(patient)
    return owner is not None and owner.pk == actor.pk


def held_now(patient):
    """Step 8 (A s4_15): a hold is open, read directly, RTP_ENABLED on or off."""
    return (AvailabilityStatus.objects.filter(patient=patient, medical_hold=True).exists()
            or HoldRecord.objects.filter(patient=patient, closed_at__isnull=True).exists())


def _open_record(patient, kind, rule_id, source, owner=None):
    """One open record per kind and source. Returns (record, created)."""
    rec = HoldRecord.objects.filter(patient=patient, kind=kind, source=source,
                                    closed_at__isnull=True).first()
    if rec is not None:
        return rec, False
    return HoldRecord.objects.create(patient=patient, kind=kind, rule_id=rule_id,
                                     source=str(source)[:60], owner=owner), True


def place_hold(patient, *, actor=None, role=SYSTEM, reason='', kind=None, rule_id='',
               source=''):
    """Any known role may place a hold. Never touches the stage number.
    Step 6a: with a kind, the app ('system') also opens a HoldRecord.
    Step 8: every hold opens a record with an owner (A s1_13): a feedback hold
    is owned by the treating clinician; a hold a therapist places by hand is
    theirs; a hold a coach places shows no clinician owner. Red and heart holds
    have no owner and stay unliftable."""
    if role != SYSTEM:
        role = resolve_role(actor, patient)
        if role is None:
            return _deny('place_hold', actor, None, patient, 'no_link')
    if kind is not None:
        if role != SYSTEM:
            return _deny('place_hold', actor, role, patient, 'record_system_only', kind=kind)
        owner = treating_clinician(patient) if kind == HoldRecord.FEEDBACK else None
        _open_record(patient, kind, rule_id, source or reason, owner=owner)
    else:
        owner = actor if role == THERAPIST and is_owner(actor, patient) else None
        _open_record(patient, HoldRecord.CLINICIAN, 'S9', reason or role or 'hold', owner=owner)
    row = _get_or_create(patient)
    newly_held = not row.medical_hold
    if newly_held:
        row.medical_hold = True
        row.save(update_fields=['medical_hold', 'updated_at'])
    # S5: a red flag invalidates an approved clearance. The therapist must decide again.
    invalidated = ClearanceRecord.invalidate_active(patient, 'red_flag')
    # Step 8: a new hold of any kind also voids a "results sent" return state.
    from .models import ReturnEscalation
    voided = ReturnEscalation.void_active(patient, 'new_hold')
    audit.log('place_hold', 'allowed', actor=actor, role=role, patient=patient, reason=reason,
              clearances_invalidated=invalidated, return_voided=voided)
    if newly_held:
        from . import notify  # S10: a hold is never silent
        notify.hold_placed(patient, reason)
    return True


def place_red_hold(patient, source, rule_id='E-O2', kind=HoldRecord.RED):
    """Step 6a: an absolute stop or red flag. The app places it whatever
    RTP_ENABLED says. Returns True when a new record was opened.
    Step 7: kind=HoldRecord.HEART for a heart answer (same no-lift rules)."""
    if kind not in HoldRecord.NO_LIFT_KINDS:
        raise ValueError('place_red_hold opens red or heart records only')
    created = not HoldRecord.objects.filter(
        patient=patient, kind=kind, source=source, closed_at__isnull=True).exists()
    place_hold(patient, role=SYSTEM, reason='red_flag', kind=kind,
               rule_id=rule_id, source=source)
    return created


RELEASE_FIELDS = ('registration_id', 'released_at', 'scope', 'conditions')


def release_missing(actor, release):
    """A s1_13: the release fields that are missing or wrong. The named clinician
    is the actor; the registration ID must be the actor's own on record."""
    from django.utils import timezone
    release = release if isinstance(release, dict) else {}
    missing = []
    reg = str(release.get('registration_id') or '').strip()
    if not reg or reg != str(getattr(actor, 'license_number', '') or '').strip():
        missing.append('registration_id')
    at = release.get('released_at')
    if not hasattr(at, 'tzinfo') or at.tzinfo is None or at > timezone.now():
        missing.append('released_at')
    if release.get('scope') != HoldRecord.ALL_TRAINING:
        missing.append('scope')
    if not str(release.get('conditions') or '').strip():
        missing.append('conditions')
    return missing


def lift_hold(patient, *, actor, role=None, release=None):
    """The only release path. Step 6a: refused for every role while a red or
    heart record is open (E-C14, E-C23). Step 8 (A s1_13): closes the open holds
    only when every one is owned by this clinician and the release carries every
    s1_13 field (registration ID, release time, release scope, conditions).
    Anyone else (athlete, coach, HoP, parent, another therapist, a doctor by
    role, any app engine) is refused and audited; the hold stays."""
    role = _role_for(actor, patient, role)
    if open_red_holds(patient).exists():
        return _deny('lift_hold', actor, role, patient, 'red_or_heart_hold')
    from ..models import TherapistProfile
    if not isinstance(actor, TherapistProfile) or is_doctor(actor):
        return _deny('lift_hold', actor, role, patient, 'not_hold_owner')
    records = list(HoldRecord.objects.filter(patient=patient, closed_at__isnull=True))
    if not records:
        return _deny('lift_hold', actor, role, patient, 'owner_unknown')
    if any(r.owner_id is None for r in records):
        return _deny('lift_hold', actor, role, patient, 'owner_unknown')
    if any(r.owner_id != actor.pk for r in records):
        return _deny('lift_hold', actor, role, patient, 'not_hold_owner')
    # Fix 1 (owner ruling, reading b): the hold's owner must also be the treating
    # clinician now (active link with the published plan). Else fail closed.
    if not is_owner(actor, patient):
        return _deny('lift_hold', actor, role, patient, 'not_treating_now')
    missing = release_missing(actor, release)
    if missing:
        return _deny('lift_hold', actor, role, patient, 'incomplete_release', missing=missing)
    HoldRecord.objects.filter(pk__in=[r.pk for r in records]).update(
        closed_at=release['released_at'])
    row = _get_or_create(patient)
    row.medical_hold = False
    row.save(update_fields=['medical_hold', 'updated_at'])
    audit.log('lift_hold', 'allowed', actor=actor, role=role, patient=patient,
              registration_id=release['registration_id'],
              released_at=release['released_at'].isoformat(), scope=release['scope'],
              conditions=str(release['conditions'])[:200],
              records=[r.pk for r in records])
    return True


def set_stage(patient, number, *, actor, role=None):
    """The only path that writes a stage number. Step 8: the treating clinician
    only, and never while a hold is open (A s4_15 stage freeze)."""
    role = _role_for(actor, patient, role)
    if not is_owner(actor, patient):
        return _deny('set_stage', actor, role, patient, 'owner_only', stage=number)
    if held_now(patient):
        return _deny('set_stage', actor, role, patient, 'hold_active', stage=number)
    if not isinstance(number, int) or isinstance(number, bool) or number < 1:
        return _deny('set_stage', actor, role, patient, 'bad_stage', stage=number)
    row = _get_or_create(patient)
    old = row.stage_number
    row.base_status, row.stage_number = REHAB_STAGE, number
    row.save(update_fields=['base_status', 'stage_number', 'updated_at'])
    audit.log('set_stage', 'allowed', actor=actor, role=role, patient=patient,
              old_stage=old, new_stage=number)
    from . import return_lane  # A s5_26: a return stage with no criteria asks for them
    return_lane.request_missing_criteria(patient)
    return True


def set_base_status(patient, new_status, *, actor, role=None):
    """available / modified / restricted. Rehab stage goes through set_stage.
    The app can never call this successfully. Step 8: a therapist must be the
    treating clinician and no hold may be open (A s4_15); a coach may only
    tighten, as before."""
    role = _role_for(actor, patient, role)
    if new_status not in _RANK:
        return _deny('set_status', actor, role, patient, 'bad_status', requested=new_status)
    if role not in (THERAPIST, COACH):
        return _deny('set_status', actor, role, patient, 'not_permitted', requested=new_status)
    row = _get_or_create(patient)
    if role == COACH:
        if row.medical_hold or row.base_status == REHAB_STAGE:
            return _deny('set_status', actor, role, patient, 'coach_locked', requested=new_status)
        if _RANK[new_status] < _RANK.get(row.base_status, 0):
            return _deny('set_status', actor, role, patient, 'coach_cannot_loosen',
                         requested=new_status)
    else:
        if not is_owner(actor, patient):
            return _deny('set_status', actor, role, patient, 'owner_only', requested=new_status)
        if held_now(patient):
            return _deny('set_status', actor, role, patient, 'hold_active', requested=new_status)
    old = row.base_status
    row.base_status = new_status
    if old == REHAB_STAGE:
        row.stage_number = None
    row.save(update_fields=['base_status', 'stage_number', 'updated_at'])
    audit.log('set_status', 'allowed', actor=actor, role=role, patient=patient,
              old=old, new=new_status)
    return True

# --- S4 guards on the coach screens -----------------------------------------
# These screens are coach screens, so the actor is always treated as a coach here.

def override_lock_message(patient):
    """Message when the override screen is fully locked, else None. Read-only, no audit."""
    if not enabled():
        return None
    row = _row(patient)
    if row and (row.medical_hold or row.base_status == REHAB_STAGE):
        return LOCKED_MESSAGE
    return None


def override_reduce_only(patient):
    if not enabled():
        return False
    row = _row(patient)
    return bool(row and not row.medical_hold and row.base_status == RESTRICTED)


def check_coach_override(patient, actor, items):
    """(allowed, message). Hold or rehab stage: reject all. Restricted: only
    'remove' (and 'keep', which changes nothing) pass.
    Step 8 (A s4_15, return lane): while a hold is open, at a clinician-set
    rehab stage, or on the treating therapist's published plan, a coach changes
    no plan, RTP on or off."""
    from ..back_lane import published_therapist_plan
    row = _row(patient)
    if (held_now(patient) or (row and row.base_status == REHAB_STAGE)
            or published_therapist_plan(patient) is not None):
        _deny('coach_override', actor, COACH, patient, 'locked',
              status=effective_status(patient))
        return False, LOCKED_MESSAGE
    if not enabled():
        return True, ''
    locked = override_lock_message(patient)
    if locked:
        _deny('coach_override', actor, COACH, patient, 'locked',
              status=effective_status(patient))
        return False, locked
    if override_reduce_only(patient):
        for item in items if isinstance(items, list) else []:
            action = item.get('action', 'add') if isinstance(item, dict) else 'add'
            if action not in ('remove', 'keep'):
                _deny('coach_override', actor, COACH, patient, 'restricted_reduce_only',
                      requested_action=str(action)[:20])
                return False, REDUCE_ONLY_MESSAGE
    return True, ''


def check_flag_review(patient, actor, post):
    """(allowed, message). A flag review may acknowledge, never change status."""
    if not enabled():
        return True, ''
    attempted = sorted(k for k in post.keys() if k in _STATUS_KEYS)
    if attempted:
        _deny('flag_review', actor, COACH, patient, 'status_change_attempt', keys=attempted)
        return False, 'A flag review cannot change status.'
    return True, ''


# --- hold rule (SPINE_SPEC S9 hold rule only; not wired to any view yet) -----

def feedback_triggers_hold(patient, feedback):
    """Newest session feedback only. A null never holds. Swelling and giving way
    count only for an athlete with an active episode. So do a red light and locking."""
    if feedback is None:
        return False
    if has_active_episode(patient):
        # Pawan's ruling: red holds only with an active episode (guardrail 1 beats the spec list).
        # Same ruling for locking_or_catching: SPINE_SPEC lists it unqualified; episode-only here.
        if getattr(feedback, 'locking_or_catching', None) is True:
            return True
        if getattr(feedback, 'traffic_light', None) == 'red':
            return True
        if config.HOLD_ON_SWELLING and getattr(feedback, 'swelling_today', None) is True:
            return True
        if config.HOLD_ON_GIVING_WAY and getattr(feedback, 'giving_way', None) is True:
            return True
    return False


def apply_feedback_hold(patient, feedback):
    """Hold and notify only. Never changes the stage number or any load."""
    if not enabled():
        return False
    if feedback_triggers_hold(patient, feedback):
        return place_hold(patient, role=SYSTEM, reason='session_feedback',
                          kind=HoldRecord.FEEDBACK, rule_id='S9')
    if feedback_is_worse(patient, feedback):
        return place_hold(patient, role=SYSTEM, reason='worse_feedback',
                          kind=HoldRecord.FEEDBACK, rule_id='S11')
    return False


def feedback_is_worse(patient, feedback):
    """S11: the comparator says the newest answers are worse than the one before.
    Only for an athlete with an active episode; pain_severity is noisy for the rest."""
    if feedback is None or not config.HOLD_ON_WORSE or not has_active_episode(patient):
        return False
    from .comparator import WORSE, compare_pain_feedback
    from .visibility import last_two_feedbacks
    previous, newest = last_two_feedbacks(patient)
    if newest is None or newest.pk != getattr(feedback, 'pk', None):
        return False
    return compare_pain_feedback(previous, newest) == WORSE
