"""Build step 2: guardian consent for rules E-G1, E-G2 and the consent gate in E-O9.

The 18+ wall stays: PatientProfile.age has MinValueValidator(18), onboarding and
coach add refuse under-18 ages. This gate sits behind that wall and fails closed.

No consent can be valid yet. Rule E-G4 (parent identity method) is off until the
owner picks a DPDP rule-10 route, so GuardianConsent is pending or withdrawn only
and child_write_allowed() never returns True. Opening under-18 sign-up is an
owner + legal decision, not this step. Nothing here stores child data.

Withdrawal blocks new writes only; it deletes nothing (E-G5 off).
Every write, allowed or denied, goes to AuditLog via rtp.audit.
"""
import re

from django.utils import timezone

from . import audit
from .models import GuardianConsent, GuardianNoticeRoute

SYSTEM = 'system'
_EMAIL = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def _deny(action, reason, **detail):
    audit.log(action, 'denied', role=SYSTEM, reason=reason, **detail)
    return None


def _clean_contact(value):
    """Phone (10-15 digits) or email. None if neither."""
    value = str(value or '').strip()
    if '@' in value:
        return value if len(value) <= 254 and _EMAIL.match(value) else None
    digits = re.sub(r'[^0-9]', '', value)
    return digits if 10 <= len(digits) <= 15 else None


def record_pending(guardian_contact, scope, version):
    """Store a guardian's consent as PENDING (identity unverified, E-G4 off).
    Returns the GuardianConsent, or None if refused."""
    action = 'guardian_consent_create'
    contact = _clean_contact(guardian_contact)
    if contact is None:
        return _deny(action, 'bad_contact')
    if scope not in dict(GuardianConsent.SCOPE_CHOICES):
        return _deny(action, 'scope_blocked', scope=str(scope)[:20])  # E-G2: no tracking scope
    version = str(version or '').strip()
    if not version or len(version) > 20:
        return _deny(action, 'bad_version')
    row = GuardianConsent.objects.create(guardian_contact=contact, scope=scope,
                                         version=version, granted_at=timezone.now())
    audit.log(action, 'allowed', role=SYSTEM, consent_id=row.pk, scope=scope, version=version)
    return row


def add_notice_route(consent, contact):
    """Store where a guardian notice would go. No timing, no channel, nothing sends
    (E-G3 off). Refused once the consent is withdrawn."""
    action = 'guardian_route_create'
    if not isinstance(consent, GuardianConsent) or consent.pk is None:
        return _deny(action, 'no_consent')
    consent.refresh_from_db(fields=['status'])
    if consent.status != GuardianConsent.PENDING:
        return _deny(action, 'withdrawn', consent_id=consent.pk)
    contact = _clean_contact(contact)
    if contact is None:
        return _deny(action, 'bad_contact', consent_id=consent.pk)
    row = GuardianNoticeRoute.objects.create(consent=consent, contact=contact)
    audit.log(action, 'allowed', role=SYSTEM, consent_id=consent.pk, route_id=row.pk)
    return row


def withdraw(consent):
    """Mark the consent withdrawn. Blocks new writes; deletes nothing (E-G5 off)."""
    action = 'guardian_consent_withdraw'
    if not isinstance(consent, GuardianConsent) or consent.pk is None:
        return _deny(action, 'no_consent') or False
    consent.refresh_from_db(fields=['status'])
    if consent.status != GuardianConsent.PENDING:
        return _deny(action, 'not_pending', consent_id=consent.pk) or False
    consent.status, consent.withdrawn_at = GuardianConsent.WITHDRAWN, timezone.now()
    consent.save(update_fields=['status', 'withdrawn_at', 'updated_at'])
    audit.log(action, 'allowed', role=SYSTEM, consent_id=consent.pk)
    return True


def child_write_allowed(consent=None, scope=GuardianConsent.TRAINING_LOG, where=''):
    """The consent gate. Fails closed: always False while E-G4 is off, because no
    consent can be valid. Logs the refusal (no child data in the log)."""
    if scope not in dict(GuardianConsent.SCOPE_CHOICES):
        reason = 'tracking_blocked'  # E-G2
    elif not isinstance(consent, GuardianConsent) or consent.pk is None:
        reason = 'no_consent'
    elif GuardianConsent.objects.filter(pk=consent.pk).values_list(
            'status', flat=True).first() != GuardianConsent.PENDING:  # stored status, not memory
        reason = 'withdrawn'
    else:
        reason = 'identity_unverified'  # E-G4 off: pending is never enough
    _deny('child_write', reason, where=str(where)[:40],
          consent_id=getattr(consent, 'pk', None))
    return False
