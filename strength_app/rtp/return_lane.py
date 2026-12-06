"""Build step 8: the therapist return lane (rules_A s4_17, s5_24, s5_26; E-O7).

The treating clinician is availability.treating_clinician(): the therapist who
owns the published therapist_app plan on the active link. Only they enter a
return criterion or log one as met. The app sets no default criterion and
never judges one met by itself (s5_26: no default LSI, strength benchmark or
pain threshold).

- s4_17 / s5_24: when every criterion the clinician entered for this athlete
  and body area is logged as met, send the full criteria log, the time since
  injury and the pain history to that clinician. Keep the clinician-set stage.
  The athlete sees "results sent to your clinician". The app cannot clear or
  return the athlete; no clearance wording is shown.
- s5_26: at a clinician-set stage with no criteria for a body area, request
  the clinician's criteria.
- A s4_15 / runtime guard "a red flag or clinical hold wins": while any hold is
  open, nothing here acts. A new hold voids an active escalation
  (availability.place_hold).
- Under-18 athletes get no return-lane action (s1_12, s1_14, s5_32 and the
  s5_24 guardian copy have no user yet: no guardian channel is built).

Service functions only: no screen calls these yet (owner ruling, 2026-12-06).
Texts name a body area only (A s5_25); listed in docs/MENTOR_REVIEW_QUEUE.md.
"""
from django.utils import timezone

from . import audit
from . import availability as av
from .models import InjuryEpisode, Notification, ReturnCriterion, ReturnEscalation

ATHLETE_RESULTS_TEXT = 'Results sent to your clinician.'  # s5_24's own words
RESULTS_BODY = ('Return results for {name} ({region}): every criterion you entered is '
                'logged as met. The criteria log, time since injury and pain history '
                'are in the app. The stage is unchanged.')
CRITERIA_BODY = ('Return criteria needed for {name} ({region}): the plan is at a stage you '
                 'set and no criteria are entered for this area.')


def regions():
    """The body areas a criterion may name (back_lane.BODY_AREAS values)."""
    from ..back_lane import BODY_AREAS
    return sorted(set(BODY_AREAS.values()))


def _deny(action, actor, patient, reason, **detail):
    audit.log(action, 'denied', actor=actor, role='', patient=patient, reason=reason, **detail)
    return None


def _blocked(patient):
    """Reason the return lane does nothing for this athlete, else None."""
    from ..youth import youth_block
    if youth_block(patient):
        return 'youth'
    if av.held_now(patient):
        return 'hold_active'
    if av.treating_clinician(patient) is None:
        return 'no_treating_clinician'
    return None


def enter_criterion(patient, region, criterion, *, actor):
    """The treating clinician enters one return criterion for a body area."""
    if not av.is_owner(actor, patient):
        return _deny('return_criterion', actor, patient, 'owner_only')
    from ..youth import youth_block
    if youth_block(patient):
        return _deny('return_criterion', actor, patient, 'youth')
    if region not in regions() or not str(criterion or '').strip():
        return _deny('return_criterion', actor, patient, 'bad_criterion')
    row = ReturnCriterion.objects.create(patient=patient, region=region,
                                         criterion=str(criterion).strip()[:200], entered_by=actor)
    audit.log('return_criterion', 'allowed', actor=actor, role=av.THERAPIST, patient=patient,
              region=region, criterion_id=row.pk)
    return row


def log_met(criterion, *, actor):
    """The treating clinician logs one criterion as met (never the app, a coach
    or another therapist). Refused while a hold is open (A s4_15)."""
    patient = criterion.patient
    if not av.is_owner(actor, patient):
        return _deny('return_criterion_met', actor, patient, 'owner_only') or False
    if av.held_now(patient):
        return _deny('return_criterion_met', actor, patient, 'hold_active') or False
    if criterion.met_at is None:
        criterion.met_at, criterion.met_logged_by = timezone.now(), actor
        criterion.save(update_fields=['met_at', 'met_logged_by'])
    audit.log('return_criterion_met', 'allowed', actor=actor, role=av.THERAPIST,
              patient=patient, criterion_id=criterion.pk)
    evaluate(patient, criterion.region)
    return True


def _pain_history(patient, since):
    """Pain fields from the athlete's session feedback since the episode opened
    (all feedback when no episode is recorded). Clinician-facing only."""
    from ..models import SessionFeedback
    rows = SessionFeedback.objects.filter(patient=patient)
    if since is not None:
        rows = rows.filter(created_at__gte=since)
    return [{'date': r.created_at.isoformat(), 'pain_reported': r.pain_reported,
             'pain_severity': r.pain_severity, 'traffic_light': r.traffic_light}
            for r in rows.order_by('created_at', 'pk')]

def evaluate(patient, region):
    """s4_17 / s5_24: every criterion for this body area is logged as met ->
    send results to the treating clinician once. Returns the escalation or None."""
    blocked = _blocked(patient)
    if blocked:
        if blocked == 'no_treating_clinician':  # fix 1: no recipient, sent to no one
            _deny('return_results_sent', None, patient, blocked, region=region)
        return None
    rows = list(ReturnCriterion.objects.filter(patient=patient, region=region))
    if not rows:
        return request_criteria(patient, region)
    if any(r.met_at is None for r in rows):
        return None
    if ReturnEscalation.active(patient, ReturnEscalation.RESULTS_SENT).filter(region=region).exists():
        return None
    owner = av.treating_clinician(patient)
    # Fix 1: the current episode (newest open one). Episodes store no body area,
    # so the newest open episode stands for this return.
    episode = (InjuryEpisode.objects.filter(patient=patient, closed_at__isnull=True)
               .order_by('-opened_at', '-id').first())
    since = episode.opened_at if episode else None
    status = av._row(patient)
    payload = {
        'criteria_log': [{'criterion': r.criterion, 'entered_at': r.entered_at.isoformat(),
                          'met_at': r.met_at.isoformat()} for r in rows],
        'time_since_injury_days': (timezone.now() - since).days if since else None,
        'pain_history': _pain_history(patient, since),
    }
    esc = ReturnEscalation.objects.create(
        patient=patient, kind=ReturnEscalation.RESULTS_SENT, rule_id='s4_17 s5_24', region=region,
        stage_number=status.stage_number if status else None, sent_to=owner, payload=payload)
    Notification.objects.create(therapist=owner, patient=patient, kind=Notification.RETURN_RESULTS,
                                body=RESULTS_BODY.format(name=patient.name, region=region)[:200])
    audit.log('return_results_sent', 'allowed', role=av.SYSTEM, patient=patient,
              rule_id='s4_17 s5_24', region=region, escalation_id=esc.pk)
    return esc


def request_criteria(patient, region):
    """s5_26: request the treating clinician's criteria for this body area, once."""
    if _blocked(patient):
        return None
    if ReturnCriterion.objects.filter(patient=patient, region=region).exists():
        return None
    if ReturnEscalation.active(patient, ReturnEscalation.CRITERIA_REQUESTED).filter(
            region=region).exists():
        return None
    owner = av.treating_clinician(patient)
    status = av._row(patient)
    esc = ReturnEscalation.objects.create(
        patient=patient, kind=ReturnEscalation.CRITERIA_REQUESTED, rule_id='s5_26', region=region,
        stage_number=status.stage_number if status else None, sent_to=owner)
    Notification.objects.create(therapist=owner, patient=patient,
                                kind=Notification.CRITERIA_REQUEST,
                                body=CRITERIA_BODY.format(name=patient.name, region=region)[:200])
    audit.log('return_criteria_requested', 'allowed', role=av.SYSTEM, patient=patient,
              rule_id='s5_26', region=region, escalation_id=esc.pk)
    return esc


def patient_regions(patient):
    """Body areas of the athlete's therapist-lane keys (body area only)."""
    from ..back_lane import BODY_AREAS, _flags
    return sorted({BODY_AREAS[k] for k in _flags(patient) if k in BODY_AREAS})


def request_missing_criteria(patient):
    """After the clinician sets a stage: ask for criteria for each body area
    that has none (s5_26). Never raises: the stage write stands."""
    try:
        return [e for e in (request_criteria(patient, r) for r in patient_regions(patient)) if e]
    except Exception:
        return []


def athlete_text(patient):
    """The only return-lane words the athlete sees: s5_24's own words, while a
    'results sent' escalation is active. Never any clearance wording."""
    if ReturnEscalation.active(patient, ReturnEscalation.RESULTS_SENT).exists():
        return ATHLETE_RESULTS_TEXT
    return ''
