"""
Pelvic Rotation (supine knee rolls) — prescription tier (2026-12 lower back
protocol).

Lying on the back, knees bent and together, feet flat: both knees lower to
one side and come back to the middle, then go to the other side. Each side
counts as one rep.

Signal (same as the web coach, js_type PELVIC_ROT_RX): height of the higher
knee above the hip line as a share of body length (shoulder mid to ankle
mid), x180. Side view. Knees up read ~80, knees lowered to either side ~30
on Pawan's filmed demo.
"""

import math

import cv2  # noqa: F401  (same import pattern as every exercise module)
from ..core.pose_analyzer import PoseAnalyzer  # noqa: F401
from ..core.voice_coach_v2 import VoiceCoachV2
from ..core.ar_overlay_v2 import AROverlayV2
from ..core.form_calculator import FormCalculator, StabilityDetector, TempoDetector


class PelvicRotationRxV2:
    """Pelvic Rotation — supine lumbar rotation mobility.

    Level: foundation
    Category: mobility
    Movement Pattern: mobility
    Target: lumbar rotation range, obliques

    Key Landmarks (MediaPipe): shoulders (11, 12), hips (23, 24),
    knees (25, 26), ankles (27, 28).
    """

    REFERENCE_VIDEO_URL = ""

    def __init__(self, target_reps=10):
        self.target_reps = target_reps
        self.rep_count = 0
        self.phase = "center"
        self.last_phase = "center"
        self.form_scores = []
        self.current_rep_form_scores = []
        self.stability_detector = StabilityDetector()
        self.tempo_detector = TempoDetector()
        self.voice = VoiceCoachV2()
        self.ar = AROverlayV2()

    def calculate_angles(self, analyzer, results, shape):
        lm = analyzer.mp_pose.PoseLandmark
        ls = analyzer.get_coords(results, lm.LEFT_SHOULDER, shape)
        rs = analyzer.get_coords(results, lm.RIGHT_SHOULDER, shape)
        lh = analyzer.get_coords(results, lm.LEFT_HIP, shape)
        rh = analyzer.get_coords(results, lm.RIGHT_HIP, shape)
        lk = analyzer.get_coords(results, lm.LEFT_KNEE, shape)
        rk = analyzer.get_coords(results, lm.RIGHT_KNEE, shape)
        la = analyzer.get_coords(results, lm.LEFT_ANKLE, shape)
        ra = analyzer.get_coords(results, lm.RIGHT_ANKLE, shape)
        body = math.hypot((ls[0] + rs[0] - la[0] - ra[0]) / 2,
                          (ls[1] + rs[1] - la[1] - ra[1]) / 2) or 1.0
        hip_y = (lh[1] + rh[1]) / 2
        knee_y = min(lk[1], rk[1])
        knee_height = max(0.0, min(100.0, (hip_y - knee_y) / body * 180))
        return {
            'knee_height': knee_height,
            'joints_coords': {'ls': ls, 'rs': rs, 'lh': lh, 'rh': rh,
                              'lk': lk, 'rk': rk, 'la': la, 'ra': ra},
        }

    def get_target_poses(self):
        return {
            'center': {'knee_height': 80, 'tolerance': 15},
            'lowering': {'knee_height': 50, 'tolerance': 15},
            'side': {'knee_height': 30, 'tolerance': 15},
            'returning': {'knee_height': 60, 'tolerance': 15},
        }

    def validate_form(self, angles, phase):
        return {}

    def update_rep_counter(self, angles, feedback, voice):
        rep_done = False
        height = (angles if isinstance(angles, dict) else {}).get('knee_height', 80)
        if self.phase == "center" and height < 65:
            self.phase = "lowering"
            self.tempo_detector.start_phase('lowering')
        elif self.phase == "lowering" and height <= 40:
            self.phase = "side"
        elif self.phase == "side" and height > 45:
            self.phase = "returning"
            self.tempo_detector.start_phase('returning')
        elif self.phase == "returning" and height >= 70:
            rep_done = True
            self.phase = "center"
            form_score = self._calculate_rep_form_score()
            self.rep_count += 1
            self.form_scores.append(form_score)
            voice.announce_rep(self.rep_count, self.target_reps, form_score)
        self.last_phase = self.phase
        return rep_done, self.phase, []

    def _calculate_rep_form_score(self):
        if self.current_rep_form_scores:
            avg = sum(self.current_rep_form_scores) / len(self.current_rep_form_scores)
            self.current_rep_form_scores = []
            return avg
        return 85.0

    def calculate_real_time_form_score(self, angles, joints_coords):
        self.stability_detector.update(joints_coords)
        form_score = FormCalculator.calculate_form_score(
            angles=angles, target_angles=self.get_target_poses()[self.phase],
            stability=self.stability_detector.get_stability_data(),
            tempo=self.tempo_detector.check_tempo(),
        )
        self.current_rep_form_scores.append(form_score)
        return form_score

    def draw_ar_overlay(self, frame, angles, joints_coords, form_score):
        return self.ar.draw_counted_mode(frame, joints_coords, form_score)

    def get_summary(self):
        avg_form = sum(self.form_scores) / len(self.form_scores) if self.form_scores else 0
        return {
            'rep_count': self.rep_count,
            'avg_form_score': round(avg_form, 1),
            'form_scores': self.form_scores,
            'target_reps': self.target_reps,
        }
