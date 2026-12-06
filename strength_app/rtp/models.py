"""RTP models. Tier 1: S1 AuditLog, S2 CoachTherapistLink, S3 AvailabilityStatus,
S6 RehabPathway / RehabStage / InjuryEpisode. Tier 2: S5 ClearanceRecord,
S7 Checkpoint / CheckpointMeasure. Build step 1: DoctorProfile / ReferralRecord.
Build step 2: GuardianConsent / GuardianNoticeRoute.

Registered under the strength_app app label (imported at the bottom of
strength_app/models.py). FKs are strings so this module imports nothing from it.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class AuditLog(models.Model):
    """S1. Append-only record of RTP writes, allowed or denied."""
    OUTCOME_CHOICES = [('allowed', 'Allowed'), ('denied', 'Denied')]

    created_at = models.DateTimeField(auto_now_add=True)
    actor_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    actor_role = models.CharField(max_length=12, blank=True, default='')  # therapist / coach / system
    action = models.CharField(max_length=40)
    outcome = models.CharField(max_length=10, choices=OUTCOME_CHOICES)
    patient = models.ForeignKey('strength_app.PatientProfile', null=True, blank=True,
                                on_delete=models.SET_NULL, related_name='+')
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.actor_role} {self.action} {self.outcome}"


class CoachTherapistLink(models.Model):
    """S2. A coach is supervised by a therapist. The therapist-athlete link is the
    existing PatientProfile.assigned_therapist; the coach-athlete link is the
    existing CoachPatientLink."""
    coach = models.ForeignKey('strength_app.TherapistProfile', on_delete=models.CASCADE,
                              related_name='supervising_links')
    therapist = models.ForeignKey('strength_app.TherapistProfile', on_delete=models.CASCADE,
                                  related_name='supervised_links')
    is_active = models.BooleanField(default=True)
    linked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('coach', 'therapist')

    def clean(self):
        if self.coach_id and self.coach_id == self.therapist_id:
            raise ValidationError('A coach cannot supervise themselves.')

    def __str__(self):
        return f"{self.coach.name} supervised by {self.therapist.name}"


class AvailabilityStatus(models.Model):
    """S3. One row per athlete. A hold overlays the base status, so the stage
    number survives a hold and is never touched by it."""
    BASE_CHOICES = [
        ('available', 'Available'),
        ('modified', 'Modified'),
        ('rehab_stage', 'Rehab stage'),
        ('restricted', 'Restricted'),
    ]
    patient = models.OneToOneField('strength_app.PatientProfile', on_delete=models.CASCADE,
                                   related_name='availability')
    base_status = models.CharField(max_length=12, choices=BASE_CHOICES, default='available')
    stage_number = models.PositiveSmallIntegerField(null=True, blank=True)
    medical_hold = models.BooleanField(default=False)
    restrictions = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        # Step 6a: medical_hold stays true while any hold record is open.
        if self.pk and not self.medical_hold and HoldRecord.objects.filter(
                patient_id=self.patient_id, closed_at__isnull=True).exists():
            self.medical_hold = True
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.patient_id}: {'medical_hold' if self.medical_hold else self.base_status}"


class HoldRecord(models.Model):
    """Build step 6a (round5_review #7). One open record per reason a hold is set.
    Written only by strength_app/rtp/availability.py. AvailabilityStatus.medical_hold
    stays true while any record is open. Red and heart records are never closed in
    the app (E-C14, E-C23 UNRESOLVED -- HUMAN REVIEW): lift_hold refuses them for
    every role. Step 7 moves the heart keys to kind heart."""
    RED, HEART, FEEDBACK = 'red', 'heart', 'feedback'
    # Step 8: a hold a coach or therapist placed by hand (place_hold with no kind).
    CLINICIAN = 'clinician'
    KIND_CHOICES = [(RED, 'Red'), (HEART, 'Heart'), (FEEDBACK, 'Feedback'),
                    (CLINICIAN, 'Clinician or coach')]
    NO_LIFT_KINDS = (RED, HEART)
    ALL_TRAINING = 'all_training'
    SCOPE_CHOICES = [(ALL_TRAINING, 'All training')]

    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.PROTECT,
                                related_name='hold_records')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    rule_id = models.CharField(max_length=12)
    source = models.CharField(max_length=60)  # trigger key or event code, never a label
    scope = models.CharField(max_length=20, choices=SCOPE_CHOICES, default=ALL_TRAINING)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # Step 8 (A s1_13): the clinician who owns this hold. Only that clinician can
    # release it, with a complete release record. None = the record cannot show an
    # owner, so no one can release it (no cross-role substitution, A s4_15).
    owner = models.ForeignKey('strength_app.TherapistProfile', null=True, blank=True,
                              on_delete=models.PROTECT, related_name='+')

    class Meta:
        ordering = ['-opened_at', '-id']
        # Closed in the database too, so queryset update() cannot close one.
        constraints = [models.CheckConstraint(
            check=~models.Q(kind__in=['red', 'heart'], closed_at__isnull=False),
            name='holdrecord_red_heart_never_closed')]

    def save(self, *args, **kwargs):
        if self.kind in self.NO_LIFT_KINDS and self.closed_at is not None:
            raise ValidationError('A red or heart hold cannot be closed in the app.')
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.patient_id} {self.kind} {self.source} {'closed' if self.closed_at else 'open'}"


class RehabPathway(models.Model):
    """S6. A pathway container. Content is blank until the clinician provides it."""
    key = models.SlugField(max_length=30, unique=True)
    name = models.CharField(max_length=80, blank=True, default='')

    def __str__(self):
        return self.key


class RehabStage(models.Model):
    """S6. One rung of the generic ladder. Criteria are BLANK by spec."""
    pathway = models.ForeignKey(RehabPathway, on_delete=models.CASCADE, related_name='stages')
    number = models.PositiveSmallIntegerField()
    name = models.CharField(max_length=80, blank=True, default='')
    entry_criteria = models.JSONField(default=list, blank=True)
    exit_criteria = models.JSONField(default=list, blank=True)

    class Meta:
        unique_together = ('pathway', 'number')
        ordering = ['pathway', 'number']

    def __str__(self):
        return f"{self.pathway.key} stage {self.number}"


class InjuryEpisode(models.Model):
    """S6. An athlete has an active episode while closed_at is null. The stage
    number lives on AvailabilityStatus and changes only by therapist action."""
    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='injury_episodes')
    pathway = models.ForeignKey(RehabPathway, null=True, blank=True, on_delete=models.PROTECT,
                                related_name='episodes')
    opened_by = models.ForeignKey('strength_app.TherapistProfile', null=True, blank=True,
                                  on_delete=models.SET_NULL, related_name='+')
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-opened_at']

    def __str__(self):
        return f"{self.patient_id} episode {'open' if self.closed_at is None else 'closed'}"


class ClearanceRecord(models.Model):
    """S5. A therapist's decision. Only a therapist writes one; nothing approves
    automatically. A red flag or a hold invalidates an approved row. A clearance
    never loosens a gate or lifts a hold: no gate reads it."""
    APPROVED, DECLINED = 'approved', 'declined'
    DECISION_CHOICES = [(APPROVED, 'Approved'), (DECLINED, 'Declined')]

    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='clearances')
    decision = models.CharField(max_length=10, choices=DECISION_CHOICES)
    restrictions = models.JSONField(default=list, blank=True)
    note = models.TextField(blank=True, default='')
    decided_by = models.ForeignKey('strength_app.TherapistProfile', null=True,
                                   on_delete=models.SET_NULL, related_name='+')
    decided_at = models.DateTimeField(auto_now_add=True)
    invalidated_at = models.DateTimeField(null=True, blank=True)
    invalidated_reason = models.CharField(max_length=40, blank=True, default='')

    class Meta:
        ordering = ['-decided_at', '-id']

    @classmethod
    def active_for(cls, patient):
        return cls.objects.filter(patient=patient, decision=cls.APPROVED,
                                  invalidated_at__isnull=True)

    @classmethod
    def invalidate_active(cls, patient, reason):
        """Returns how many approved clearances were invalidated."""
        from django.utils import timezone
        return cls.active_for(patient).update(invalidated_at=timezone.now(),
                                              invalidated_reason=reason)

    def __str__(self):
        return f"{self.patient_id} {self.decision}"


class Checkpoint(models.Model):
    """S7. A gate check opened by a therapist. Due while passed_at is null.
    Passing it never changes the stage number: set_stage is a separate act."""
    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='checkpoints')
    stage_number = models.PositiveSmallIntegerField(null=True, blank=True)
    opened_by = models.ForeignKey('strength_app.TherapistProfile', null=True,
                                  on_delete=models.SET_NULL, related_name='+')
    opened_at = models.DateTimeField(auto_now_add=True)
    passed_by = models.ForeignKey('strength_app.TherapistProfile', null=True, blank=True,
                                  on_delete=models.SET_NULL, related_name='+')
    passed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-opened_at', '-id']

    def __str__(self):
        return f"{self.patient_id} checkpoint {'passed' if self.passed_at else 'due'}"


class CheckpointMeasure(models.Model):
    """S7. One measure on a checkpoint. A coach-entered measure stays pending
    until a therapist confirms it."""
    PENDING, CONFIRMED = 'pending', 'confirmed'
    STATUS_CHOICES = [(PENDING, 'Pending'), (CONFIRMED, 'Confirmed')]
    MEASURE_CHOICES = [
        ('hop', 'Hop'), ('sprint', 'Sprint'), ('nordic', 'Nordic'),
        ('range', 'Range'), ('manual_strength', 'Manual strength'), ('palpation', 'Palpation'),
    ]

    checkpoint = models.ForeignKey(Checkpoint, on_delete=models.CASCADE, related_name='measures')
    measure = models.CharField(max_length=20, choices=MEASURE_CHOICES)
    value = models.CharField(max_length=60)
    entered_by = models.ForeignKey('strength_app.TherapistProfile', null=True,
                                   on_delete=models.SET_NULL, related_name='+')
    entered_by_role = models.CharField(max_length=12)  # therapist / coach
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    confirmed_by = models.ForeignKey('strength_app.TherapistProfile', null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.measure} {self.status}"


class Notification(models.Model):
    """S10. In-app notice for a therapist. Written only by strength_app/rtp/notify.py.
    The body is fixed text chosen by `kind`. It never carries a raw answer
    (swelling, giving way, tightness, locking), so any role may see a row."""
    HOLD_PLACED = 'hold_placed'
    # Step 8: return-lane notices to the treating clinician (A s4_17 / s5_24,
    # A s5_26). Fixed text, body area only (A s5_25).
    RETURN_RESULTS, CRITERIA_REQUEST = 'return_results', 'criteria_request'
    KIND_CHOICES = [(HOLD_PLACED, 'Hold placed'), (RETURN_RESULTS, 'Return results sent'),
                    (CRITERIA_REQUEST, 'Return criteria requested')]

    therapist = models.ForeignKey('strength_app.TherapistProfile', on_delete=models.CASCADE,
                                  related_name='rtp_notifications')
    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='+')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    body = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f"{self.therapist_id} {self.kind} {'read' if self.read_at else 'unread'}"


class DoctorProfile(models.Model):
    """Build step 1. A real doctor who receives referrals. Created in the Django
    admin only: there is no sign-up view. A doctor is not a TherapistProfile and
    never resolves to a role in availability.resolve_role, so a doctor cannot lift
    a hold, change a stage or status, or record a clearance or checkpoint."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='doctor_profile')
    name = models.CharField(max_length=200)
    registration_number = models.CharField(max_length=60, unique=True)
    registration_council = models.CharField(max_length=80, blank=True, default='')  # NMC / state council
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        from strength_app.models import TherapistProfile
        if self.user_id and TherapistProfile.objects.filter(user_id=self.user_id).exists():
            raise ValidationError('This user is a therapist and cannot also be a doctor.')

    def save(self, *args, **kwargs):
        self.clean()  # F1: also refused outside the admin form
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.registration_number})"


class ReferralRecord(models.Model):
    """Build step 1. Storage only for rules E-O1, E-O2 and E-O7: no rule reads it,
    no view writes it, and it never lifts a hold, clears an athlete or changes a
    plan. Written only by strength_app/rtp/referral.py. The source fields are
    fixed once saved."""
    RULE_CHOICES = [('E-O1', 'E-O1 not healthy'), ('E-O2', 'E-O2 red flag'),
                    ('E-O7', 'E-O7 hold open')]
    URGENT, ROUTINE = 'urgent', 'routine'
    URGENCY_CHOICES = [(URGENT, 'Urgent'), (ROUTINE, 'Routine')]
    OPEN, SEEN, CLOSED = 'open', 'seen', 'closed'
    STATE_CHOICES = [(OPEN, 'Open'), (SEEN, 'Seen'), (CLOSED, 'Closed')]
    SOURCE_FIELDS = ('patient_id', 'rule_id', 'source_red_flag_id', 'source_note')

    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.PROTECT,
                                related_name='referrals')
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name='referrals')
    rule_id = models.CharField(max_length=8, choices=RULE_CHOICES)
    source_red_flag = models.ForeignKey('strength_app.RedFlagEvent', null=True, blank=True,
                                        on_delete=models.PROTECT, related_name='+')
    source_note = models.CharField(max_length=200, blank=True, default='')
    urgency = models.CharField(max_length=10, choices=URGENCY_CHOICES)
    state = models.CharField(max_length=10, choices=STATE_CHOICES, default=OPEN)
    created_by_role = models.CharField(max_length=12)  # therapist / system
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    seen_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def save(self, *args, **kwargs):
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).values(*self.SOURCE_FIELDS).first()
            if old and any(old[f] != getattr(self, f) for f in self.SOURCE_FIELDS):
                raise ValidationError('A referral source cannot change.')
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.patient_id} {self.rule_id} {self.state}"


class GuardianConsent(models.Model):
    """Build step 2: guardian consent for rules E-G1 and E-G2 and the consent gate
    in E-O9. Written only by strength_app/rtp/guardian.py.

    Status is pending or withdrawn ONLY. There is no verified or valid status, and
    no code path may add or set one: rule E-G4 (parent identity method) is off
    until the owner picks a DPDP Rules 2025 rule-10 route. So no consent is ever
    valid yet, and every gate that asks fails closed. save() refuses any other
    status and refuses a withdrawn record going back to pending.

    Holds only guardian contact, scope, consent-text version, grant and withdrawal
    times, and audit times. It holds no child name, health or camera data, and no
    link to a child row (no child row may exist: PatientProfile is 18+).

    Withdrawal blocks new writes only. It deletes nothing: retention is a legal
    decision (rule E-G5 is off)."""
    PENDING, WITHDRAWN = 'pending', 'withdrawn'
    STATUS_CHOICES = [(PENDING, 'Pending'), (WITHDRAWN, 'Withdrawn')]
    # E-G2: child tracking (camera, behaviour monitoring) is blocked, so it is no scope.
    TRAINING_LOG = 'training_log'
    SCOPE_CHOICES = [(TRAINING_LOG, 'Training log')]

    guardian_contact = models.CharField(max_length=254)  # phone digits or email
    scope = models.CharField(max_length=20, choices=SCOPE_CHOICES)
    version = models.CharField(max_length=20)  # consent text version shown
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=PENDING)
    granted_at = models.DateTimeField()  # when the guardian said yes (identity unverified)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']
        # Fix 1 (review F4): closed in the database too, so queryset update(),
        # bulk_create() and bulk_update() cannot store verified / valid / granted,
        # and a withdrawn row cannot go back to pending while withdrawn_at is set.
        constraints = [
            models.CheckConstraint(check=models.Q(status__in=['pending', 'withdrawn']),
                                   name='guardian_consent_status_closed'),
            models.CheckConstraint(
                check=(models.Q(status='pending', withdrawn_at__isnull=True)
                       | models.Q(status='withdrawn', withdrawn_at__isnull=False)),
                name='guardian_consent_withdrawn_at_matches'),
        ]

    def save(self, *args, **kwargs):
        if self.status not in dict(self.STATUS_CHOICES):
            raise ValidationError('Guardian consent is pending or withdrawn only (E-G4 off).')
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).values_list('status', flat=True).first()
            if old == self.WITHDRAWN and self.status != self.WITHDRAWN:
                raise ValidationError('A withdrawn consent cannot be reopened.')
        super().save(*args, **kwargs)

    def __str__(self):
        return f"consent {self.pk} {self.scope} {self.status}"


class GuardianNoticeRoute(models.Model):
    """Build step 2: where a guardian notice would go (E-O9 needs a stored route).
    Address only: it sets no timing and no channel, and nothing sends to it
    (E-G3 is off). Written only by strength_app/rtp/guardian.py, and refused
    once its consent is withdrawn."""
    consent = models.ForeignKey(GuardianConsent, on_delete=models.PROTECT,
                                related_name='notice_routes')
    contact = models.CharField(max_length=254)  # phone digits or email
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"route {self.pk} for consent {self.consent_id}"

class _ChildWriteQuerySet(models.QuerySet):
    """Bulk writes skip save(), so they skip the consent gate: refuse them."""
    def bulk_create(self, *args, **kwargs):
        raise ValidationError('Child data needs valid guardian consent (E-G4 off).')

    def bulk_update(self, *args, **kwargs):
        raise ValidationError('Child data needs valid guardian consent (E-G4 off).')

    def update(self, **kwargs):
        raise ValidationError('Child data needs valid guardian consent (E-G4 off).')


class YouthHeightRecord(models.Model):
    """Build step 4 (E02): one repeat height measurement for a youth athlete.

    Kept apart from PatientProfile.height_cm. Every write goes through
    rtp.guardian.child_write_allowed(), which is always False while E-G4 is off,
    so no row can be stored today. Nothing reads these rows: no growth stage,
    band, maturity offset or predicted adult height is worked out from them
    (parent heights would be guardian data, and no formula is signed)."""
    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='youth_heights')
    # No reverse accessor: GuardianConsent itself keeps no link to child data.
    consent = models.ForeignKey(GuardianConsent, on_delete=models.PROTECT,
                                related_name='+')
    height_cm = models.FloatField()
    measured_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    objects = _ChildWriteQuerySet.as_manager()

    class Meta:
        ordering = ['measured_on', 'id']

    def save(self, *args, **kwargs):
        from .guardian import child_write_allowed
        consent = self.consent if self.consent_id else None
        if not child_write_allowed(consent, where='youth_height'):
            raise ValidationError('Child data needs valid guardian consent (E-G4 off).')
        super().save(*args, **kwargs)  # unreachable while E-G4 is off

    def __str__(self):
        return f"height {self.pk} for {self.patient_id}"

class ReturnCriterion(models.Model):
    """Build step 8 (A s4_17, s5_24, s5_26). One return criterion the treating
    clinician entered for this athlete and body area. Only the treating
    clinician enters it or logs it met (strength_app/rtp/return_lane.py). The
    app sets no default and never judges a criterion met by itself."""
    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='return_criteria')
    region = models.CharField(max_length=40)  # a body area (back_lane.BODY_AREAS value)
    criterion = models.CharField(max_length=200)  # the clinician's own words; clinician-facing
    entered_by = models.ForeignKey('strength_app.TherapistProfile', null=True,
                                   on_delete=models.SET_NULL, related_name='+')
    entered_at = models.DateTimeField(auto_now_add=True)
    met_at = models.DateTimeField(null=True, blank=True)
    met_logged_by = models.ForeignKey('strength_app.TherapistProfile', null=True, blank=True,
                                      on_delete=models.SET_NULL, related_name='+')

    class Meta:
        ordering = ['entered_at', 'id']

    def __str__(self):
        return f"{self.patient_id} {self.region} {'met' if self.met_at else 'open'}"


class ReturnEscalation(models.Model):
    """Build step 8. What the return lane sent to the treating clinician:
    'results_sent' (A s4_17 / s5_24: the full criteria log, time since injury
    and pain history; the stage is kept) or 'criteria_requested' (A s5_26).
    A new hold voids an active one (availability.place_hold)."""
    RESULTS_SENT, CRITERIA_REQUESTED = 'results_sent', 'criteria_requested'
    KIND_CHOICES = [(RESULTS_SENT, 'Results sent'), (CRITERIA_REQUESTED, 'Criteria requested')]

    patient = models.ForeignKey('strength_app.PatientProfile', on_delete=models.CASCADE,
                                related_name='return_escalations')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES)
    rule_id = models.CharField(max_length=20)
    region = models.CharField(max_length=40, blank=True, default='')
    stage_number = models.PositiveSmallIntegerField(null=True, blank=True)
    sent_to = models.ForeignKey('strength_app.TherapistProfile', null=True,
                                on_delete=models.SET_NULL, related_name='+')
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_reason = models.CharField(max_length=40, blank=True, default='')

    class Meta:
        ordering = ['-created_at', '-id']

    @classmethod
    def active(cls, patient, kind=None):
        rows = cls.objects.filter(patient=patient, voided_at__isnull=True)
        return rows.filter(kind=kind) if kind else rows

    @classmethod
    def void_active(cls, patient, reason):
        from django.utils import timezone
        return cls.active(patient).update(voided_at=timezone.now(), voided_reason=reason)

    def __str__(self):
        return f"{self.patient_id} {self.kind} {self.region}"
