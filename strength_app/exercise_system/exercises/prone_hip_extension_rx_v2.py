"""Prone Hip Extension — prescription tier (2026-12 lower back protocol).

Subclasses ProneHipExtensionV2 verbatim. Distinct key so the therapist-tier
camera coach (js_type PRONE_HIP_EXT_RX: side-view straight-leg lift, targets
measured on Pawan's filmed demo) does not change the existing
`prone_hip_extension` entry, which stays MANUAL for self-serve.
"""

from .prone_hip_extension_v2 import ProneHipExtensionV2


class ProneHipExtensionRxV2(ProneHipExtensionV2):
    pass
