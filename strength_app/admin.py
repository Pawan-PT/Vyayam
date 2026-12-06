"""
VYAYAM STRENGTH TRAINING - DJANGO ADMIN
Admin interface configuration
"""

from django.contrib import admin
from .models import (
    PatientProfile, GateTestResult, WorkoutSession,
    ExerciseExecution, TherapistProfile, TherapistPrescription,
    ExerciseProgressionState, ProgressReport, StretchSession,
    StrengthProfile, PeriodisationState, SessionFeedback, AnonymisedSessionLog,
    CoachPatientLink, NutritionProfile, FoodItem, DailyFoodLog, MessEntry,
    FootballProfile, RedFlagEvent,
)


@admin.register(RedFlagEvent)
class RedFlagEventAdmin(admin.ModelAdmin):
    """DA-C5 audit trail — read-only: audit records must never be edited."""
    list_display = ['patient', 'change_type', 'source', 'old_stop', 'new_stop', 'changed_at']
    list_filter = ['change_type', 'source']
    search_fields = ['patient__name', 'patient__patient_id']

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PatientProfile)
class PatientProfileAdmin(admin.ModelAdmin):
    list_display = ['patient_id', 'name', 'age', 'lifestyle', 'prescription_mode', 'current_week', 'status', 'created_at']
    list_filter = ['prescription_mode', 'lifestyle', 'status', 'goal_type']
    search_fields = ['patient_id', 'name', 'phone', 'email']
    # Build step 4: youth fields are read-only here (unsigned, E-G4 off).
    readonly_fields = ['patient_id', 'created_at', 'age_band', 'growth_stage']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('patient_id', 'name', 'phone', 'email', 'age', 'created_at')
        }),
        ('8 Clusteral Parameters', {
            'fields': (
                'fitness_level_json', 'goals', 'goal_type', 'biomechanics',
                'difficulty_tolerance', 'lifestyle', 'occupation',
                'compliance_proven', 'adherence_rate', 'timeline'
            )
        }),
        ('Medical Information', {
            'fields': ('medical_conditions_json', 'contraindications_json')
        }),
        ('Youth (unsigned, read-only)', {
            'fields': ('age_band', 'growth_stage')
        }),
        ('Program Details', {
            'fields': (
                'prescription_mode', 'assigned_therapist', 'current_week',
                'program_start_date', 'program_end_date', 'status'
            )
        }),
    )


@admin.register(GateTestResult)
class GateTestResultAdmin(admin.ModelAdmin):
    list_display = ['patient', 'category', 'capability_level', 'reps_completed', 'difficulty_reported', 'test_date']
    list_filter = ['category', 'capability_level', 'test_date']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['test_date']


@admin.register(WorkoutSession)
class WorkoutSessionAdmin(admin.ModelAdmin):
    list_display = ['patient', 'week_number', 'session_date', 'total_green_reps_all', 'overall_session_form_score', 'patient_comfortable']
    list_filter = ['week_number', 'session_date', 'patient_comfortable', 'prescription_mode']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['session_date']


@admin.register(ExerciseExecution)
class ExerciseExecutionAdmin(admin.ModelAdmin):
    list_display = ['session', 'exercise_name', 'category', 'total_green_reps', 'overall_form_score']
    list_filter = ['category']
    search_fields = ['exercise_name', 'session__patient__name']


@admin.register(TherapistProfile)
class TherapistProfileAdmin(admin.ModelAdmin):
    list_display = ['therapist_id', 'name', 'license_number', 'specialization', 'email']
    search_fields = ['therapist_id', 'name', 'license_number', 'email']


@admin.register(TherapistPrescription)
class TherapistPrescriptionAdmin(admin.ModelAdmin):
    list_display = ['prescription_id', 'patient', 'therapist', 'created_date', 'active', 'completed']
    list_filter = ['active', 'completed', 'created_date']
    search_fields = ['prescription_id', 'patient__name', 'therapist__name']
    readonly_fields = ['created_date']


@admin.register(ExerciseProgressionState)
class ExerciseProgressionStateAdmin(admin.ModelAdmin):
    list_display = ['patient', 'exercise_category', 'current_level', 'current_sets', 'current_reps', 'threshold_met']
    list_filter = ['exercise_category', 'threshold_met', 'ready_to_advance']
    search_fields = ['patient__name', 'patient__patient_id']


@admin.register(ProgressReport)
class ProgressReportAdmin(admin.ModelAdmin):
    list_display = ['patient', 'report_period', 'report_date', 'overall_adherence_rate', 'average_form_score_period']
    list_filter = ['report_date', 'continue_current_program']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['report_date']


@admin.register(StretchSession)
class StretchSessionAdmin(admin.ModelAdmin):
    list_display = ['patient', 'protocol_name', 'session_date', 'stretches_completed', 'total_stretches', 'camera_used']
    list_filter = ['session_date', 'camera_used']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['session_date']


@admin.register(StrengthProfile)
class StrengthProfileAdmin(admin.ModelAdmin):
    list_display = ['patient', 'assessment_number', 'assessed_at', 'squat_score', 'hinge_score', 'push_score', 'pull_score', 'core_score', 'rotate_score', 'lunge_score']
    list_filter = ['assessed_at']
    search_fields = ['patient__name', 'patient__patient_id']


@admin.register(PeriodisationState)
class PeriodisationStateAdmin(admin.ModelAdmin):
    list_display = ['patient', 'current_phase', 'current_week', 'macrocycle_number', 'weeks_since_deload']
    list_filter = ['current_phase']
    search_fields = ['patient__name']


@admin.register(SessionFeedback)
class SessionFeedbackAdmin(admin.ModelAdmin):
    list_display = ['patient', 'perceived_difficulty', 'sleep_last_night', 'pain_reported', 'traffic_light', 'created_at']
    list_filter = ['traffic_light', 'perceived_difficulty', 'pain_reported']
    search_fields = ['patient__name']


@admin.register(AnonymisedSessionLog)
class AnonymisedSessionLogAdmin(admin.ModelAdmin):
    list_display = ['age_bracket', 'biological_sex', 'goal_type', 'session_phase', 'traffic_light', 'created_at']
    list_filter = ['biological_sex', 'goal_type', 'session_phase', 'traffic_light']
    readonly_fields = ['created_at']


@admin.register(CoachPatientLink)
class CoachPatientLinkAdmin(admin.ModelAdmin):
    list_display = ['coach', 'patient', 'linked_at', 'is_active']
    list_filter = ['is_active']
    search_fields = ['coach__name', 'patient__name', 'patient__patient_id']
    readonly_fields = ['linked_at']


@admin.register(NutritionProfile)
class NutritionProfileAdmin(admin.ModelAdmin):
    list_display = ['patient', 'nutrition_goal', 'activity_level', 'target_calories', 'target_protein_g', 'target_carbs_g', 'target_fat_g', 'mess_mode']
    list_filter = ['nutrition_goal', 'activity_level', 'mess_mode']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['created_at', 'updated_at']


@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = ['name', 'name_hindi', 'category', 'calories_per_100g', 'protein_per_100g', 'carbs_per_100g', 'fat_per_100g', 'serving_size_g', 'is_mess_common', 'is_active']
    list_filter = ['category', 'is_mess_common', 'is_active']
    search_fields = ['name', 'name_hindi']


@admin.register(DailyFoodLog)
class DailyFoodLogAdmin(admin.ModelAdmin):
    list_display = ['patient', 'food_item', 'log_date', 'meal_type', 'quantity_g', 'calories_logged', 'protein_logged']
    list_filter = ['log_date', 'meal_type']
    search_fields = ['patient__name', 'food_item__name']
    readonly_fields = ['logged_at', 'calories_logged', 'protein_logged', 'carbs_logged', 'fat_logged']


@admin.register(MessEntry)
class MessEntryAdmin(admin.ModelAdmin):
    list_display = ['patient', 'entry_date', 'meal_type', 'logged_at']
    list_filter = ['entry_date', 'meal_type']
    search_fields = ['patient__name', 'raw_description']
    readonly_fields = ['logged_at']


@admin.register(FootballProfile)
class FootballProfileAdmin(admin.ModelAdmin):
    list_display = [
        'patient', 'football_level', 'fv_tendency', 'lsi_flag',
        'hsr_current_phase', 'plyometric_cleared', 'assessed_at',
    ]
    list_filter = ['football_level', 'fv_tendency', 'lsi_flag', 'plyometric_cleared', 'hsr_current_phase']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['assessed_at', 'updated_at']


# --- RTP Tier 1 ---------------------------------------------------------------
from .rtp.models import (  # noqa: E402
    AuditLog, CoachTherapistLink, AvailabilityStatus,
    RehabPathway, RehabStage, InjuryEpisode,
)


class _ReadOnlyAdmin(admin.ModelAdmin):
    """Audit trail and availability are written by strength_app/rtp services only."""
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(AuditLog)
class AuditLogAdmin(_ReadOnlyAdmin):
    list_display = ['created_at', 'actor_role', 'action', 'outcome', 'patient']
    list_filter = ['outcome', 'action', 'actor_role']
    search_fields = ['patient__name', 'patient__patient_id']


@admin.register(AvailabilityStatus)
class AvailabilityStatusAdmin(_ReadOnlyAdmin):
    list_display = ['patient', 'base_status', 'stage_number', 'medical_hold', 'updated_at']
    list_filter = ['base_status', 'medical_hold']
    search_fields = ['patient__name', 'patient__patient_id']


@admin.register(CoachTherapistLink)
class CoachTherapistLinkAdmin(admin.ModelAdmin):
    list_display = ['coach', 'therapist', 'is_active', 'linked_at']
    list_filter = ['is_active']
    readonly_fields = ['linked_at']


@admin.register(RehabPathway)
class RehabPathwayAdmin(admin.ModelAdmin):
    list_display = ['key', 'name']


@admin.register(RehabStage)
class RehabStageAdmin(admin.ModelAdmin):
    list_display = ['pathway', 'number', 'name']
    list_filter = ['pathway']


@admin.register(InjuryEpisode)
class InjuryEpisodeAdmin(admin.ModelAdmin):
    list_display = ['patient', 'pathway', 'opened_by', 'opened_at', 'closed_at']
    list_filter = ['pathway']
    search_fields = ['patient__name', 'patient__patient_id']
    readonly_fields = ['opened_at']


# --- Build step 1: doctor role + referral record --------------------------------
from .rtp.models import DoctorProfile, ReferralRecord  # noqa: E402


@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    """The only way a DoctorProfile is created: no sign-up view exists. Needs the
    model's add permission (superuser or a granted staff user)."""
    list_display = ['name', 'registration_number', 'registration_council', 'is_active', 'created_at']
    list_filter = ['is_active']
    search_fields = ['name', 'registration_number']
    readonly_fields = ['created_at']


@admin.register(ReferralRecord)
class ReferralRecordAdmin(_ReadOnlyAdmin):
    """Written by strength_app/rtp/referral.py only."""
    list_display = ['created_at', 'patient', 'doctor', 'rule_id', 'urgency', 'state']
    list_filter = ['rule_id', 'urgency', 'state']
    search_fields = ['patient__name', 'patient__patient_id', 'doctor__name']


# --- Build step 6a: hold records (read-only; no admin release) -------------------
from .rtp.models import HoldRecord  # noqa: E402


@admin.register(HoldRecord)
class HoldRecordAdmin(_ReadOnlyAdmin):
    """Written by strength_app/rtp/availability.py only. Read-only here, so the
    admin can never close a red or heart hold."""
    list_display = ['opened_at', 'patient', 'kind', 'rule_id', 'scope', 'closed_at']
    list_filter = ['kind', 'scope']


# --- Build step 8: return lane (read-only; service functions write these) --------
from .rtp.models import ReturnCriterion, ReturnEscalation  # noqa: E402


@admin.register(ReturnCriterion)
class ReturnCriterionAdmin(_ReadOnlyAdmin):
    list_display = ['entered_at', 'patient', 'region', 'met_at']
    list_filter = ['region']


@admin.register(ReturnEscalation)
class ReturnEscalationAdmin(_ReadOnlyAdmin):
    list_display = ['created_at', 'patient', 'kind', 'rule_id', 'region', 'voided_at']
    list_filter = ['kind']


# --- Build step 2: guardian consent (pending / withdrawn only) -------------------
from .rtp.models import GuardianConsent, GuardianNoticeRoute  # noqa: E402


@admin.register(GuardianConsent)
class GuardianConsentAdmin(_ReadOnlyAdmin):
    """Written by strength_app/rtp/guardian.py only. Read-only here, so the admin
    can never mark a consent verified (E-G4 off)."""
    list_display = ['created_at', 'scope', 'version', 'status', 'granted_at', 'withdrawn_at']
    list_filter = ['status', 'scope']


@admin.register(GuardianNoticeRoute)
class GuardianNoticeRouteAdmin(_ReadOnlyAdmin):
    """Written by strength_app/rtp/guardian.py only."""
    list_display = ['created_at', 'consent']


# --- Build step 4: youth repeat heights (no row can be stored while E-G4 is off) --
from .rtp.models import YouthHeightRecord  # noqa: E402


@admin.register(YouthHeightRecord)
class YouthHeightRecordAdmin(_ReadOnlyAdmin):
    """Written only through the guardian consent gate. Read-only here."""
    list_display = ['measured_on', 'patient', 'height_cm', 'created_at']
