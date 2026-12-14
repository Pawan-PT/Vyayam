"""Step 8 fix 1: the footer line a stop page shows (A s5_24, 6a fix 1)."""
from django import template

register = template.Library()

DOCTOR_TEXT = 'Please speak with your doctor.'
# A s5_24 hold_scope: "current clinician-set stage until the treating clinician
# decides". No clearance, resume, fit or release word; no diagnosis or tissue.
THERAPIST_DECIDES_TEXT = 'Your therapist decides the next step.'
GREEN_TEXT = ('Please speak with your physiotherapist or GP. Once cleared, you can '
              'resume your programme from the dashboard.')


@register.simple_tag
def stop_footer(patient, safety_lane=None, back_lane=None):
    """The stop-page footer by lane. A page rendered without a lane (pain stop,
    error) reads it from the safety arbiter, so a held or back-lane athlete
    never sees the clearance line. Red or doctor lane: doctor only (6a fix 1).
    Hold or back lane: 'Results sent to your clinician.' while results are sent,
    else the therapist-decides line. Never raises: a stop page always renders."""
    try:
        from strength_app import safety_arbiter as sa
        from strength_app.rtp.return_lane import athlete_text
        if safety_lane == 'air':  # step 9: AQI stop, no referral; the stop text says it all
            return ''
        if patient is not None and not safety_lane:
            d = sa.decide(patient)
            safety_lane, back_lane = d['lane'], back_lane or d['back_lane']
        lane = (back_lane or {}).get('lane') if isinstance(back_lane, dict) else None
        if safety_lane == sa.RED or lane == 'doctor':
            return DOCTOR_TEXT
        if safety_lane in (sa.HOLD, sa.BACK) or lane == 'therapist':
            return (athlete_text(patient) if patient is not None else '') or THERAPIST_DECIDES_TEXT
        return GREEN_TEXT
    except Exception:
        return THERAPIST_DECIDES_TEXT
