"""Build step 12: supplement pages (E-S1, E-S2, E-S3, E-S7, E-S8).

Information and a kind-only log. Nothing here reads or writes a plan, a
lane, a hold or a referral (supplement_guard docstring). A youth_block()
profile is sent to the dashboard, so E-S5 cannot be reached.
"""
from django.shortcuts import redirect, render

from . import supplement_guard as sg
from .v1_nutrition_views import _require_patient
from .youth import youth_block


def _patient_or_stop(request):
    patient, err = _require_patient(request)
    if err:
        return None, err
    if youth_block(patient):  # E-S5 held: no supplement page for under-18s
        return None, redirect('v1_dashboard')
    return patient, None


def _render(request, patient, page, **extra):
    ctx = {'patient': patient, 'page': page, 'page_text': sg.PAGE_TEXT,
           'e_s7': sg.TEXT['E-S7'], 'e_s8': sg.TEXT['E-S8'],
           'choices': sg.CATEGORY_CHOICES, 'links': sg.OFFICIAL_LINKS}
    ctx.update(extra)
    return render(request, 'strength_app/v1_supplements.html', ctx)


def v1_supplements(request):
    patient, err = _patient_or_stop(request)
    if err:
        return err
    cards = []
    logged = False
    if request.method == 'POST':
        category = str(request.POST.get('category') or '')[:40]
        if sg.record_log(patient, category) is not None:
            logged = True
            cards = sg.log_cards(patient, category)
    return _render(request, patient, 'log', cards=cards, logged=logged)


def v1_supplement_banned_list(request):
    """E-S7: the two official links only."""
    patient, err = _patient_or_stop(request)
    if err:
        return err
    return _render(request, patient, 'banned')


def v1_supplement_dose(request):
    """E-S8: no dose; a sports dietitian."""
    patient, err = _patient_or_stop(request)
    if err:
        return err
    return _render(request, patient, 'dose')
