/*
 * 2026-07 FINAL SESSION: VyayamDark — dark-shipped camera coaches.
 *
 * Eleven prescription-tier exercises get camera-ghost coaches here, each
 * behind a NEW `<name>_rx` registry key. DARK MECHANISM (proofs in
 * CODEBASE_HEALTH_2026-07.md / PHASE3 notes):
 *   - the therapist path opens the camera only when the catalog entry has
 *     BOTH v2_ghost_supported=True AND a v2_exercise_key
 *     (v1_therapist_session_views.py:263). All 11 flags remain False.
 *   - self-serve reaches only progression-chain/warmup keys; no chain
 *     references any *_rx key.
 *   - flip day per exercise = set v2_ghost_supported True. One line.
 *
 * This file follows the cv_core/coach_core UMD pattern so node can unit-test
 * every checkAngles + fault observer (coach_dark.test.mjs). It depends ONLY
 * on VyayamCV. The execute template:
 *   1. installs PHASES into its EXERCISE_PHASES registry (install() never
 *      overwrites an existing key — the frozen audited templates win), and
 *   2. dispatches FAULTS[exerciseType].frame(lm, ghostState, coachCue, now)
 *      once per pose frame (inert for every existing js_type).
 *
 * Coaching rules honoured (locked): amber-first — every fault cue here is
 * class 'primary'/'refinement', NEVER safety/red; tempo never colors form;
 * cue ids exist in coach_core.js CUES and report_builder.py CUE_TEXT
 * (forever-rule sync, asserted by tests).
 * DETECTION BOUNDARY: nothing here touches the shared rep state machine,
 * angle math, or MediaPipe setup — new data + observers only.
 */
(function (root, factory) {
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = factory(require('./cv_core.js'));
  } else {
    root.VyayamDark = factory(root.VyayamCV);
  }
})(typeof self !== 'undefined' ? self : this, function (CV) {
  'use strict';

  var LM = CV.LM;
  var calcAngle = CV.calcAngle;

  // ── helpers ─────────────────────────────────────────────────────────────
  function vis(p) {
    return p ? (p.visibility === undefined ? 1 : p.visibility) : 0;
  }
  function allVisible(lm, idxs, floor) {
    floor = floor || 0.4;
    for (var i = 0; i < idxs.length; i++) {
      if (vis(lm[idxs[i]]) < floor) return false;
    }
    return true;
  }
  // Both key orders — the skeleton painter's segment keys are order-proof
  // this way (same convention as SquatFaults._kneeSegsFor).
  function segs(pairs) {
    var out = [];
    for (var i = 0; i < pairs.length; i++) {
      out.push(pairs[i][0] + '-' + pairs[i][1]);
      out.push(pairs[i][1] + '-' + pairs[i][0]);
    }
    return out;
  }
  var HIP_SEGS = segs([[11, 23], [12, 24], [23, 25], [24, 26], [23, 24]]);
  function kneeShinSegs(left) {
    return left ? segs([[23, 25], [25, 27]]) : segs([[24, 26], [26, 28]]);
  }
  function armSegs(left) {
    return left ? segs([[11, 13], [13, 15]]) : segs([[12, 14], [14, 16]]);
  }
  var TRUNK_SEGS = segs([[11, 23], [12, 24], [11, 12]]);

  // ── fault-observer factory ──────────────────────────────────────────────
  // checks: [{ cue, modes, minMs, cooldownMs, test(lm, gs) -> segs[]|null }]
  // Amber-first: observers only ever paint amber (the template applies them
  // through the same worst-color contest as SquatFaults ambers; there is no
  // red channel here by design — none of these movements has a camera-
  // detectable danger state, and red is reserved for the safety cue class.
  function makeFaults(checks) {
    return {
      _since: {},
      _lastAt: {},
      _cuedRepKey: null,
      _segs: [],
      amberUntil: 0,
      amberSegs: function () { return this._segs; },
      resetSet: function () {
        this._since = {};
        this._cuedRepKey = null;
        this.amberUntil = 0;
      },
      frame: function (lm, gs, cue, now) {
        if (!lm || !gs) return;
        now = now || Date.now();
        var repKey = (gs.repCount || 0) + ':' + (gs.partialRomReps || 0);
        for (var i = 0; i < checks.length; i++) {
          var c = checks[i];
          if (c.modes && c.modes.indexOf(gs.mode) === -1) {
            this._since[c.cue] = 0;
            continue;
          }
          var hit = null;
          try { hit = c.test(lm, gs); } catch (e) { hit = null; }
          if (!hit) { this._since[c.cue] = 0; continue; }
          if (!this._since[c.cue]) this._since[c.cue] = now;
          if (now - this._since[c.cue] < (c.minMs || 300)) continue;
          this._segs = hit;
          this.amberUntil = now + 600;
          // Rep exercises: max one fault cue per rep (holds have no rep
          // boundary — the per-cue cooldown alone gates them).
          if (!gs.isHoldExercise && this._cuedRepKey === repKey) continue;
          if (now - (this._lastAt[c.cue] || 0) < (c.cooldownMs || 8000)) continue;
          this._lastAt[c.cue] = now;
          this._cuedRepKey = repKey;
          if (typeof cue === 'function') cue(c.cue);
        }
      },
    };
  }

  // 3D angle at b (degrees) — MediaPipe's z rides the same scale as x.
  // Fault observers only; the phase machine keeps the 2D calcAngle.
  function angle3(a, b, c) {
    var ux = a.x - b.x, uy = a.y - b.y, uz = (a.z || 0) - (b.z || 0);
    var vx = c.x - b.x, vy = c.y - b.y, vz = (c.z || 0) - (b.z || 0);
    var n = Math.sqrt(ux * ux + uy * uy + uz * uz) * Math.sqrt(vx * vx + vy * vy + vz * vz);
    if (!n) return NaN;
    return Math.acos(Math.max(-1, Math.min(1, (ux * vx + uy * vy + uz * vz) / n))) * 180 / Math.PI;
  }

  // ── 2026-12 sides layer (Pawan's device test) ──────────────────────────
  // A unilateral coach declares `sides: { mode, first, unit }` and a
  // `sideOf(lm)` reader ('left' | 'right' | null — the patient's own side,
  // as MediaPipe labels it; checked on Pawan's clips, filmed and mirrored).
  // The template feeds one reading per frame while a movement runs and
  // calls moveDone() when the movement (a rep half, a block rep or one
  // hold) ends. Pure: no DOM, no voice, no clock — node-tested.
  //   alternate — the first side, then the other side = ONE counted rep;
  //               a movement on the wrong side never counts.
  //   block     — every rep on the first side, then roll over and the same
  //               reps on the other side (side-lying: rolling over for every
  //               rep is not how the exercise is done). A rep counts once
  //               BOTH sides have done it, so the count rises on side two.
  var NUMBER_WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six',
    'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve', 'thirteen',
    'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen',
    'twenty'];
  function numberWord(n) { return NUMBER_WORDS[n] || String(n); }
  function otherSide(s) { return s === 'left' ? 'right' : 'left'; }
  function capWord(s) { return s.charAt(0).toUpperCase() + s.slice(1); }

  function createSides(spec) {
    spec = spec || {};
    var unit = spec.unit || 'leg';
    var dir = unit === 'direction';
    var t = {
      mode: spec.mode === 'block' ? 'block' : 'alternate',
      first: spec.first === 'left' ? 'left' : 'right',
      unit: unit,
      expected: 'right',
      half: 0,
      done: { left: 0, right: 0 },
      targetReps: 10,
      _votes: { left: 0, right: 0 },
      reset: function (targetReps) {
        if (targetReps > 0) this.targetReps = targetReps;
        this.expected = this.first;
        this.half = 0;
        this.done = { left: 0, right: 0 };
        this.clearVotes();
      },
      clearVotes: function () { this._votes = { left: 0, right: 0 }; },
      vote: function (side) {
        if (side === 'left' || side === 'right') this._votes[side] += 1;
      },
      // The side this movement used: a clear (>= 70 %) majority of at least
      // three readings, else null (unknown — given the benefit of the doubt).
      detected: function () {
        var l = this._votes.left, r = this._votes.right, n = l + r;
        if (n < 3) return null;
        if (l >= 0.7 * n) return 'left';
        if (r >= 0.7 * n) return 'right';
        return null;
      },
      moveDone: function () {
        var seen = this.detected();
        var exp = this.expected;
        this.clearVotes();
        if (seen && seen !== exp) {
          return { accept: false, pairDone: false, side: seen, expected: exp,
                   line: this.wrongLine(seen, exp) };
        }
        if (this.mode === 'block') {
          this.done[exp] += 1;
          var counted = exp !== this.first;
          var switched = false;
          if (!counted && this.done[exp] >= this.targetReps) {
            this.expected = otherSide(this.first);
            switched = true;
          }
          return { accept: true, pairDone: counted, side: exp, switched: switched,
                   line: switched ? this.switchLine() : null };
        }
        if (this.half === 0) {
          this.half = 1;
          this.expected = otherSide(this.first);
          return { accept: true, pairDone: false, side: exp, line: this.nextLine(exp) };
        }
        this.half = 0;
        this.expected = this.first;
        return { accept: true, pairDone: true, side: exp, line: null };
      },
      startLine: function () {
        if (dir) return 'Knees to the ' + this.first + ' first, then to the ' + otherSide(this.first) + '.';
        if (this.mode === 'block') return capWord(this.first) + ' ' + unit + ' on top first.';
        return capWord(this.first) + ' ' + unit + ' first.';
      },
      againLine: function () {
        if (dir) return 'To the ' + this.first + '.';
        return capWord(this.first) + ' ' + unit + '.';
      },
      // The side due right now (said when a movement starts mid-set).
      dueLine: function () {
        if (dir) return 'To the ' + this.expected + '.';
        return capWord(this.expected) + ' ' + unit + (this.mode === 'block' ? ' on top.' : '.');
      },
      nextLine: function (justDone) {
        if (dir) return capWord(justDone) + '. Now to the ' + otherSide(justDone) + '.';
        return 'Now your ' + otherSide(justDone) + ' ' + unit + '.';
      },
      pairLine: function (side, count) {
        return capWord(side) + ' — ' + numberWord(count) + '.';
      },
      wrongLine: function (seen, exp) {
        if (dir) return 'Alternate sides — go to the ' + exp + ' now.';
        if (this.mode === 'block') return 'Roll onto your other side — ' + exp + ' ' + unit + ' on top.';
        return 'That was your ' + seen + ' ' + unit + '. Use your ' + exp + ' ' + unit + ' now.';
      },
      switchLine: function () {
        return capWord(this.first) + ' side done. Roll over — ' + otherSide(this.first) + ' ' + unit + ' on top.';
      },
      label: function () {
        if (this.mode === 'block') {
          var o = otherSide(this.first);
          return capWord(this.first) + ' ' + this.done[this.first] + '/' + this.targetReps +
                 ' · ' + capWord(o) + ' ' + this.done[o] + '/' + this.targetReps;
        }
        if (dir) return 'Next: ' + this.expected.toUpperCase();
        return 'Now: ' + this.expected.toUpperCase() + ' ' + unit;
      },
    };
    t.reset(10);
    return t;
  }

  var PHASES = {};
  var FAULTS = {};
  // Cue text mirror for the sync tests (source of truth for SPEECH is
  // coach_core.js CUES; report copy is report_builder.py CUE_TEXT).
  var CUE_IDS = [];

  // ══ DARK COACH DEFINITIONS — one block per exercise, appended in build
  //    order. INSERTION MARKER below; do not remove. ══════════════════════

  // ── wall_sit_rx — isometric wall hold, side view ────────────────────────
  // Primary: knee depth band (90°) + hip stacked under shoulder. Faults:
  // thighs-above-parallel drift, heel rise. Hold-time counting comes from
  // the template's single-phase hold machinery (phases.length === 1).
  function _legKnee(lm, left) {
    var hp = lm[left ? LM.leftHip : LM.rightHip];
    var kn = lm[left ? LM.leftKnee : LM.rightKnee];
    var ak = lm[left ? LM.leftAnkle : LM.rightAnkle];
    var v = Math.min(vis(hp), vis(kn), vis(ak));
    return { vis: v, angle: calcAngle(hp, kn, ak) };
  }

  PHASES.WALL_SIT_RX = {
    name: 'Wall Sit',
    bodyOrientation: 'standing',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side. Your whole body and the wall must be visible.' },
    setupCues: [
      'Back flat against the wall. Feet about hip width.',
      'Walk your feet forward, then slide down the wall.',
      'Stop when your thighs are level with the floor.',
      'Knees above your ankles. Hold and breathe.',
    ],
    stanceCheck: { kneeOverAnkle: true, label: 'Back on the wall, knees over ankles' },
    phases: [
      { name: 'hold', duration: 0, joints: { knee: 90, hip: 95 }, voice: 'Slide down and hold' },
    ],
    checkAngles: function (lm) {
      var knee = (calcAngle(lm[LM.leftHip], lm[LM.leftKnee], lm[LM.leftAnkle]) +
                  calcAngle(lm[LM.rightHip], lm[LM.rightKnee], lm[LM.rightAnkle])) / 2;
      var hip = (calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftKnee]) +
                 calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightKnee])) / 2;
      return { knee: knee, hip: hip };
    },
    cues: { knee: 'Slide to a right angle at the knee', hip: 'Back against the wall' },
    forceArrows: [],
  };

  FAULTS.WALL_SIT_RX = makeFaults([
    {
      // Depth band drift: thighs above parallel for >700ms.
      cue: 'wall_sit_slide_down', modes: ['GUIDING'], minMs: 700,
      test: function (lm) {
        var l = _legKnee(lm, true), r = _legKnee(lm, false);
        var best = (l.vis >= r.vis) ? l : r;
        if (best.vis < 0.4 || best.angle <= 112) return null;
        return segs([[23, 25], [24, 26]]);
      },
    },
    {
      // Heel rise on the camera-facing side.
      cue: 'wall_sit_heels', modes: ['GUIDING'], minMs: 500,
      test: function (lm) {
        var lVis = Math.min(vis(lm[LM.leftHeel]), vis(lm[LM.leftFootIndex]));
        var rVis = Math.min(vis(lm[LM.rightHeel]), vis(lm[LM.rightFootIndex]));
        if (Math.max(lVis, rVis) < 0.4) return null;
        var left = lVis >= rVis;
        var heel = lm[left ? LM.leftHeel : LM.rightHeel];
        var toe = lm[left ? LM.leftFootIndex : LM.rightFootIndex];
        if ((toe.y - heel.y) <= 0.03) return null;
        return left ? segs([[25, 27], [27, 29], [27, 31]])
                    : segs([[26, 28], [28, 30], [28, 32]]);
      },
    },
  ]);
  CUE_IDS.push('wall_sit_slide_down', 'wall_sit_heels');

  // ── plank_hold_rx — forearm plank, side view ────────────────────────────
  // Primary: body line (shoulder-hip-ankle ~180) + horizontal body. Faults:
  // hip sag / hip pike via the hip's deviation from the shoulder-ankle line
  // (same construct as cv_core's bodyLine stance check).
  function _plankDeviation(lm) {
    var sh = lm[LM.leftShoulder], hp = lm[LM.leftHip], ak = lm[LM.leftAnkle];
    if (Math.min(vis(sh), vis(hp), vis(ak)) < 0.4) return null;
    var bodyLen = Math.abs(ak.y - sh.y) + Math.abs(ak.x - sh.x);
    if (bodyLen < 0.15) return null;
    var midY = (sh.y + ak.y) / 2;
    return (hp.y - midY) / bodyLen;   // + below the line (sag), - above (pike)
  }

  PHASES.PLANK_RX = {
    name: 'Plank Hold',
    bodyOrientation: 'prone',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side at floor level so your whole body is visible.' },
    setupCues: [
      'Forearms on the ground. Elbows under your shoulders.',
      'Legs straight behind you, toes tucked.',
      'Squeeze your glutes — one straight line, head to heels.',
      'Breathe steadily and hold.',
    ],
    stanceCheck: { shoulderShrug: true, bodyLine: true, label: 'Elbows under shoulders, body straight' },
    phases: [
      { name: 'hold', duration: 0, joints: { bodyLine: 178, plankLevel: 0.05 }, voice: 'Hold a straight line' },
    ],
    checkAngles: function (lm) {
      var bodyLine = (calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftAnkle]) +
                      calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightAnkle])) / 2;
      var plankLevel = Math.abs(
        (lm[LM.leftShoulder].y + lm[LM.rightShoulder].y) / 2 -
        (lm[LM.leftAnkle].y + lm[LM.rightAnkle].y) / 2);
      return { bodyLine: bodyLine, plankLevel: plankLevel };
    },
    cues: { bodyLine: 'Straighten your body', plankLevel: 'Get into plank on the floor' },
    forceArrows: [],
  };

  FAULTS.PLANK_RX = makeFaults([
    {
      cue: 'plank_hips_sag', modes: ['GUIDING'], minMs: 600,
      test: function (lm) {
        var dev = _plankDeviation(lm);
        if (dev === null || dev <= 0.12) return null;
        return HIP_SEGS;
      },
    },
    {
      cue: 'plank_hips_pike', modes: ['GUIDING'], minMs: 600,
      test: function (lm) {
        var dev = _plankDeviation(lm);
        if (dev === null || dev >= -0.12) return null;
        return HIP_SEGS;
      },
    },
  ]);
  CUE_IDS.push('plank_hips_sag', 'plank_hips_pike');

  // ── side_plank_rx — lateral hold, front view ────────────────────────────
  // Primary: lateral body line (the supporting side reads closest to 180°)
  // + horizontal body. Fault: hip drop (line collapses below ~162°).
  function _lateralLine(lm) {
    var leftLine = calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftAnkle]);
    var rightLine = calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightAnkle]);
    return (Math.abs(leftLine - 180) < Math.abs(rightLine - 180)) ? leftLine : rightLine;
  }

  PHASES.SIDE_PLANK_RX = {
    name: 'Side Plank',
    bodyOrientation: 'sidelying',
    cameraPosition: { view: 'front', instruction: 'Place camera in front of you at floor level so it sees your whole side-on body.' },
    setupCues: [
      'Lie on your side. Elbow directly under your shoulder.',
      'Stack your feet, or stagger them for balance.',
      'Lift your hips — one straight line from head to feet.',
      'Breathe steadily and hold.',
    ],
    stanceCheck: { hipLevel: true, label: 'Elbow under shoulder, hips lifted' },
    phases: [
      { name: 'hold', duration: 0, joints: { lateralLine: 178, plankLevel: 0.05 }, voice: 'Hips up — hold the line' },
    ],
    checkAngles: function (lm) {
      var plankLevel = Math.abs(
        (lm[LM.leftShoulder].y + lm[LM.rightShoulder].y) / 2 -
        (lm[LM.leftAnkle].y + lm[LM.rightAnkle].y) / 2);
      return { lateralLine: _lateralLine(lm), plankLevel: plankLevel };
    },
    cues: { lateralLine: 'Lift your hip', plankLevel: 'Get into side plank on the floor' },
    forceArrows: [],
  };

  FAULTS.SIDE_PLANK_RX = makeFaults([
    {
      cue: 'side_plank_hip_drop', modes: ['GUIDING'], minMs: 600,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftShoulder, LM.leftHip, LM.leftAnkle])) return null;
        if (_lateralLine(lm) >= 162) return null;
        return HIP_SEGS;
      },
    },
  ]);
  CUE_IDS.push('side_plank_hip_drop');

  // ── single_leg_balance_rx — one-leg hold, front view ────────────────────
  // Primary: lifted knee clearly raised + hips level + tall trunk. Faults:
  // foot back on the ground (hold clock stalls — tell them why) and hip
  // drop (reuses the existing hips_level cue id).
  PHASES.BALANCE_RX = {
    name: 'Single-Leg Balance',
    bodyOrientation: 'standing',
    cameraPosition: { view: 'front', instruction: 'Place camera in front of you. Full body visible including both feet.' },
    setupCues: [
      'Stand tall. Fix your eyes on one point ahead.',
      'Lift one foot clearly off the ground.',
      'Standing knee soft, not locked.',
      'Hips level — hold as still as you can.',
    ],
    stanceCheck: { maxFootRotation: 0.18, hipLevel: true, label: 'Standing foot straight, hips level' },
    phases: [
      { name: 'hold', duration: 0, joints: { hipLevel: 0.03, liftedKnee: 0.10 }, voice: 'Balance — stay tall and still' },
    ],
    checkAngles: function (lm) {
      return {
        hipLevel: Math.abs(lm[LM.leftHip].y - lm[LM.rightHip].y),
        liftedKnee: Math.abs(lm[LM.leftKnee].y - lm[LM.rightKnee].y),
      };
    },
    cues: { hipLevel: 'Level your hips', liftedKnee: 'Lift your foot off the ground' },
    forceArrows: [],
  };

  FAULTS.BALANCE_RX = makeFaults([
    {
      // Foot back on the floor: knees level again while the hold runs.
      cue: 'balance_foot_down', modes: ['GUIDING'], minMs: 700,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftKnee, LM.rightKnee])) return null;
        if (Math.abs(lm[LM.leftKnee].y - lm[LM.rightKnee].y) >= 0.05) return null;
        return kneeShinSegs(true).concat(kneeShinSegs(false));
      },
    },
    {
      // Pelvis tilt: one hip clearly below the other.
      cue: 'hips_level', modes: ['GUIDING'], minMs: 600,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftHip, LM.rightHip])) return null;
        if (Math.abs(lm[LM.leftHip].y - lm[LM.rightHip].y) <= 0.06) return null;
        return HIP_SEGS;
      },
    },
  ]);
  CUE_IDS.push('balance_foot_down');

  // ── straight_leg_raise_rx — supine hip-flexion reps, side view ──────────
  // Primary: working hip angle (shoulder-hip-knee) cycling 172° → 128°.
  // Fault: the raised leg\'s knee bending during the lift (the movement\'s
  // defining error — the lift must come from the hip).
  // 2026-12 (Pawan's filmed SLR, real camera page): the old pick (smaller
  // hip angle) chose the BENT support leg — knee up, foot flat, hip ~125°
  // all the time — so no rep could ever count, and the knee-bend fault
  // would have fired on that support leg. Now: a foot clearly off the floor
  // marks the working leg; with both feet down it is the straighter leg.
  // Raised straight leg read 124-127°, flat 172-179° (4:3 frame).
  function _slrWorking(lm) {
    var bl = _bodyLen(lm);
    var legs = [true, false].map(function (left) {
      var sh = lm[left ? LM.leftShoulder : LM.rightShoulder];
      var hp = lm[left ? LM.leftHip : LM.rightHip];
      var kn = lm[left ? LM.leftKnee : LM.rightKnee];
      var ak = lm[left ? LM.leftAnkle : LM.rightAnkle];
      return { left: left, hip: calcAngle(sh, hp, kn), knee: calcAngle(hp, kn, ak),
               lift: (hp.y - ak.y) / bl };
    });
    var a = legs[0], b = legs[1];
    var aUp = a.lift > 0.08, bUp = b.lift > 0.08;
    if (aUp !== bUp) return aUp ? a : b;
    if (aUp && bUp) return a.lift >= b.lift ? a : b;
    return a.knee >= b.knee ? a : b;
  }

  PHASES.SLR_RX = {
    name: 'Straight Leg Raise',
    bodyOrientation: 'supine',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side at floor level while you lie on your back. Full body visible.' },
    setupCues: [
      'Lie on your back. Working leg straight, other knee bent, foot flat.',
      'Tighten the thigh — lock the knee dead straight.',
      'Lift the straight leg to the height of the bent knee.',
      'Lower slowly. The knee never bends.',
    ],
    stanceCheck: null,
    // 2026-12: 'raise' matched none of the tempo guide's name buckets, so
    // the lift ran as a silent, blank "Pause" chip — the rep seemed to jump
    // straight to hold and lower. tempoKind/tempoWord name it explicitly.
    phases: [
      { name: 'rest',  duration: 0,    joints: { workingHip: 172 }, voice: 'Leg flat, knee locked' },
      { name: 'raise', duration: 2000, joints: { workingHip: 128 }, voice: 'Lift the leg — knee straight',
        tempoKind: 'con', tempoWord: 'Lift.' },
      { name: 'hold',  duration: 800,  joints: { workingHip: 128 }, voice: 'Hold' },
      { name: 'lower', duration: 2000, joints: { workingHip: 172 }, voice: 'Lower slowly' },
    ],
    checkAngles: function (lm) {
      return { workingHip: _slrWorking(lm).hip };
    },
    cues: { workingHip: 'Lift to the height of your bent knee' },
    forceArrows: [],
    // 2026-12 sides layer: right leg, then the left leg = one rep. The
    // working leg is the one whose foot is off the floor.
    sides: { mode: 'alternate', first: 'right', unit: 'leg' },
    sideOf: function (lm) {
      var w = _slrWorking(lm);
      return w.lift > 0.08 ? (w.left ? 'left' : 'right') : null;
    },
  };

  FAULTS.SLR_RX = makeFaults([
    {
      // Knee bend while the leg is raised (hip clearly flexed).
      cue: 'slr_knee_straight', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 400,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftHip, LM.leftKnee, LM.leftAnkle,
                             LM.rightHip, LM.rightKnee, LM.rightAnkle])) return null;
        var w = _slrWorking(lm);
        if (w.hip > 160) return null;        // leg not raised — nothing to judge
        if (w.knee >= 155) return null;      // straight enough
        return kneeShinSegs(w.left);
      },
    },
  ]);
  CUE_IDS.push('slr_knee_straight');

  // ── knee_to_chest_rx — supine hip-flexion hold, side view ───────────────
  // Primary: working hip angle drawn to ~62°. Position loss simply pauses
  // the hold clock (score falls under the 40-point hold gate); no separate
  // fault channel — the movement has no reliable camera-visible error
  // beyond losing the position (fewer honest checks over noisy ones).
  // 2026-12: target 55° → 62°. Pawan's filmed holds read 65-80° (4:3
  // frame), so 55° only settled on his deepest hold.
  PHASES.KNEE_TO_CHEST_RX = {
    name: 'Knee to Chest',
    bodyOrientation: 'supine',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side at floor level while you lie on your back. Full body visible.' },
    setupCues: [
      'Lie on your back, both legs straight.',
      'Draw one knee up toward your chest.',
      'Clasp your hands around the knee and ease it in gently.',
      'Breathe slowly and hold the stretch.',
    ],
    stanceCheck: null,
    phases: [
      { name: 'hold', duration: 0, joints: { workingHip: 62 }, voice: 'Draw the knee in and hold' },
    ],
    checkAngles: function (lm) {
      var lHip = calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftKnee]);
      var rHip = calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightKnee]);
      return { workingHip: Math.min(lHip, rHip) };
    },
    cues: { workingHip: 'Draw the knee a little closer' },
    forceArrows: [],
    // 2026-12 (Pawan's device test): one rep = a hold on the right knee,
    // then the same hold on the left. A hold ends at the prescribed time,
    // or when the knee has been out of the position for releaseEndSecs.
    sides: { mode: 'alternate', first: 'right', unit: 'knee',
             releaseEndSecs: 10, defaultHoldSecs: 30 },
    sideOf: function (lm) {
      var lHip = calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftKnee]);
      var rHip = calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightKnee]);
      if (Math.min(lHip, rHip) >= 110) return null;   // no knee drawn in
      return lHip <= rHip ? 'left' : 'right';
    },
  };

  FAULTS.KNEE_TO_CHEST_RX = makeFaults([]);   // hold-loss handled by the hold gate

  // ── prone_knee_bend_rx — prone knee-flexion reps, side view ─────────────
  // Primary: working knee angle cycling 172° → 90°. Fault: hips lifting
  // off the floor (compensation — the thigh must stay down).
  function _pkbWorking(lm) {
    var lKnee = calcAngle(lm[LM.leftHip], lm[LM.leftKnee], lm[LM.leftAnkle]);
    var rKnee = calcAngle(lm[LM.rightHip], lm[LM.rightKnee], lm[LM.rightAnkle]);
    var left = lKnee <= rKnee;
    return {
      left: left,
      knee: left ? lKnee : rKnee,
      hip: left ? calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftKnee])
                : calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightKnee]),
    };
  }

  PHASES.PRONE_KNEE_BEND_RX = {
    name: 'Prone Knee Bend',
    bodyOrientation: 'prone',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side at floor level while you lie face down. Full body visible.' },
    setupCues: [
      'Lie face down, both legs straight.',
      'Bend the working knee — heel toward your buttock.',
      'Hips stay flat. Only the knee moves.',
      'Lower back down slowly.',
    ],
    stanceCheck: null,
    phases: [
      { name: 'rest',  duration: 0,    joints: { workingKnee: 172 }, voice: 'Legs flat' },
      { name: 'bend',  duration: 2000, joints: { workingKnee: 90 },  voice: 'Heel toward your buttock' },
      { name: 'hold',  duration: 800,  joints: { workingKnee: 90 },  voice: 'Hold' },
      { name: 'lower', duration: 2000, joints: { workingKnee: 172 }, voice: 'Lower slowly' },
    ],
    checkAngles: function (lm) {
      return { workingKnee: _pkbWorking(lm).knee };
    },
    cues: { workingKnee: 'Bring the heel a little closer' },
    forceArrows: [],
  };

  FAULTS.PRONE_KNEE_BEND_RX = makeFaults([
    {
      // Hip lift: working-side hip angle closes while the knee bends.
      cue: 'prone_hips_flat', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 400,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftShoulder, LM.leftHip, LM.leftKnee,
                             LM.rightShoulder, LM.rightHip, LM.rightKnee])) return null;
        var w = _pkbWorking(lm);
        if (w.knee > 150) return null;       // not bending — nothing to judge
        if (w.hip >= 155) return null;       // hips still flat
        return HIP_SEGS;
      },
    },
  ]);
  CUE_IDS.push('prone_hips_flat');

  // ── supine_hip_abduction_rx — supine leg slide, camera at the feet ──────
  // Primary: ankle spread as a % of hip width (CLAMSHELL\'s x100 convention
  // so the 70-point phase gate has real resolution). Fault: pelvis shifting
  // sideways instead of the leg sliding.
  function _supAbd(lm) {
    var hipW = Math.abs(lm[LM.leftHip].x - lm[LM.rightHip].x);
    if (hipW < 0.02) return null;
    return {
      spreadPct: Math.min(400, (Math.abs(lm[LM.leftAnkle].x - lm[LM.rightAnkle].x) / hipW) * 100),
      hipMidX: (lm[LM.leftHip].x + lm[LM.rightHip].x) / 2,
    };
  }

  // 2026-12: start position follows Pawan's filmed demo (other knee bent,
  // hands on chest). His clip is filmed from the side, where the slide is
  // invisible, so this coach is NOT yet checked on film — it needs a clip
  // taken from the feet.
  PHASES.SUPINE_ABD_RX = {
    name: 'Supine Hip Abduction',
    bodyOrientation: 'supine',
    cameraPosition: { view: 'feet', instruction: 'Place camera on the floor beyond your feet, looking up your body. Both legs and hips visible.' },
    setupCues: [
      'Lie on your back, hands on your chest.',
      'Bend the other knee, foot flat. Working leg straight, toes up.',
      'Slide the working leg out along the floor.',
      'Slide slowly back to the middle. Pelvis stays still.',
    ],
    stanceCheck: null,
    phases: [
      { name: 'center', duration: 0,    joints: { legSpreadPct: 110 }, voice: 'Legs together, toes up' },
      { name: 'out',    duration: 2000, joints: { legSpreadPct: 200 }, voice: 'Slide the leg out',
        tempoKind: 'con', tempoWord: 'Slide out.' },
      { name: 'hold',   duration: 800,  joints: { legSpreadPct: 200 }, voice: 'Hold' },
      { name: 'in',     duration: 2000, joints: { legSpreadPct: 110 }, voice: 'Slide back to the middle',
        tempoKind: 'ecc', tempoWord: 'Slide back in.' },
    ],
    checkAngles: function (lm) {
      var m = _supAbd(lm);
      return { legSpreadPct: m ? m.spreadPct : 110 };
    },
    cues: { legSpreadPct: 'Slide the leg a little further out' },
    forceArrows: [],
    // 2026-12 sides layer: right leg out and back, then the left = one rep.
    // From the feet the slid leg is the ankle farther from the hip midline.
    sides: { mode: 'alternate', first: 'right', unit: 'leg' },
    sideOf: function (lm) {
      var m = _supAbd(lm);
      if (!m || m.spreadPct < 150) return null;
      return Math.abs(lm[LM.leftAnkle].x - m.hipMidX) > Math.abs(lm[LM.rightAnkle].x - m.hipMidX)
        ? 'left' : 'right';
    },
  };

  var _supAbdBaseX = { v: null };
  FAULTS.SUPINE_ABD_RX = makeFaults([
    {
      // Pelvis shift: hip midpoint drifting sideways from its set baseline.
      cue: 'pelvis_still', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 400,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftHip, LM.rightHip])) return null;
        var m = _supAbd(lm);
        if (!m) return null;
        if (_supAbdBaseX.v === null) { _supAbdBaseX.v = m.hipMidX; return null; }
        if (Math.abs(m.hipMidX - _supAbdBaseX.v) <= 0.05) return null;
        return HIP_SEGS;
      },
    },
  ]);
  // Baseline resets with the observer (new set = new lie-down position).
  var _supAbdReset = FAULTS.SUPINE_ABD_RX.resetSet.bind(FAULTS.SUPINE_ABD_RX);
  FAULTS.SUPINE_ABD_RX.resetSet = function () { _supAbdBaseX.v = null; _supAbdReset(); };
  CUE_IDS.push('pelvis_still');

  // ── sidelying_hip_abduction_rx — top-leg raise, front view ──────────────
  // Primary: ankle vertical separation as a % of body length (shoulder mid
  // to ankle mid), so the reading does not change with camera distance.
  // Fault: torso rolling back (shoulders un-stacking → x-spread jumps).
  // Reuses the existing hips_stacked cue id.
  // 2026-12 (Pawan's filmed demo, real camera page): legs stacked read
  // 1-5, top leg up 45-54. The old raw x100 unit put "down" and "up"
  // inside one 20-point match band (fake reps possible), and the template's
  // 'sidelying' orientation gate (fixed 0.15 shoulder spread) read him as
  // prone/supine on every frame, so it blocked every rep. Same pose family
  // as the clamshell, which opts out of that gate the same way.
  function _bodyLen(lm) {
    var sx = (lm[LM.leftShoulder].x + lm[LM.rightShoulder].x) / 2;
    var sy = (lm[LM.leftShoulder].y + lm[LM.rightShoulder].y) / 2;
    var ax = (lm[LM.leftAnkle].x + lm[LM.rightAnkle].x) / 2;
    var ay = (lm[LM.leftAnkle].y + lm[LM.rightAnkle].y) / 2;
    return Math.max(0.05, Math.sqrt((sx - ax) * (sx - ax) + (sy - ay) * (sy - ay)));
  }

  PHASES.SIDELYING_ABD_RX = {
    name: 'Side-lying Hip Abduction',
    bodyOrientation: 'sidelying_clamshell',
    cameraPosition: { view: 'front', instruction: 'Lie on your side facing the camera. Your full body from head to feet must be visible.' },
    setupCues: [
      'Lie on your side. Bottom knee bent for support.',
      'Top leg straight, in line with your body.',
      'Toes point forward, not up.',
      'Lift the top leg toward the ceiling, then lower slowly.',
    ],
    stanceCheck: null,
    phases: [
      { name: 'down',  duration: 0,    joints: { legLiftPct: 4 },  voice: 'Legs stacked' },
      { name: 'lift',  duration: 2000, joints: { legLiftPct: 42 }, voice: 'Lift the top leg',
        tempoWord: 'Lift.' },
      { name: 'hold',  duration: 800,  joints: { legLiftPct: 42 }, voice: 'Hold' },
      { name: 'lower', duration: 2000, joints: { legLiftPct: 4 },  voice: 'Lower slowly' },
    ],
    checkAngles: function (lm) {
      return {
        legLiftPct: Math.min(60, Math.abs(lm[LM.leftAnkle].y - lm[LM.rightAnkle].y) / _bodyLen(lm) * 100),
      };
    },
    cues: { legLiftPct: 'Lift the leg a little higher' },
    forceArrows: [],
    // 2026-12 sides layer: all reps with the left leg on top (Pawan's demo
    // lies on his right side), then roll over for the right leg. The top
    // leg is the higher ankle while it is lifted.
    sides: { mode: 'block', first: 'left', unit: 'leg' },
    sideOf: function (lm) {
      var lift = Math.abs(lm[LM.leftAnkle].y - lm[LM.rightAnkle].y) / _bodyLen(lm) * 100;
      if (lift < 20) return null;
      return lm[LM.leftAnkle].y < lm[LM.rightAnkle].y ? 'left' : 'right';
    },
  };

  FAULTS.SIDELYING_ABD_RX = makeFaults([
    {
      // Roll-back: shoulders un-stack — their x-separation opens up.
      cue: 'hips_stacked', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 500,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftShoulder, LM.rightShoulder])) return null;
        if (Math.abs(lm[LM.leftShoulder].x - lm[LM.rightShoulder].x) <= 0.16) return null;
        return TRUNK_SEGS;
      },
    },
  ]);

  // ── db_shoulder_press_rx — overhead press reps, front view ──────────────
  // Primary: average elbow angle cycling 85° (rack) → 168° (lockout).
  // Fault: asymmetric press (one arm lagging >25°). Shoulder shrug rides
  // the soft stanceCheck.
  function _elbows(lm) {
    return {
      left: calcAngle(lm[LM.leftShoulder], lm[LM.leftElbow], lm[LM.leftWrist]),
      right: calcAngle(lm[LM.rightShoulder], lm[LM.rightElbow], lm[LM.rightWrist]),
    };
  }

  PHASES.PRESS_DB_RX = {
    name: 'Dumbbell Shoulder Press',
    bodyOrientation: 'standing',
    cameraPosition: { view: 'front', instruction: 'Place camera in front of you at chest height. Head, arms and hips visible.' },
    setupCues: [
      'Sit or stand tall. A dumbbell at each shoulder.',
      'Palms forward, elbows under your wrists.',
      'Press both arms up together to almost straight.',
      'Lower with control to shoulder height.',
    ],
    stanceCheck: { shoulderShrug: true, label: 'Shoulders down, dumbbells racked' },
    phases: [
      { name: 'rack',    duration: 0,    joints: { elbow: 85 },  voice: 'Dumbbells at your shoulders' },
      { name: 'press',   duration: 1800, joints: { elbow: 168 }, voice: 'Press up together' },
      { name: 'lockout', duration: 700,  joints: { elbow: 168 }, voice: 'Reach tall' },
      { name: 'lower',   duration: 1800, joints: { elbow: 85 },  voice: 'Lower with control' },
    ],
    checkAngles: function (lm) {
      var e = _elbows(lm);
      return { elbow: (e.left + e.right) / 2 };
    },
    cues: { elbow: 'Press all the way up' },
    forceArrows: [],
  };

  FAULTS.PRESS_DB_RX = makeFaults([
    {
      // One arm lagging the other by >25° mid-press.
      cue: 'press_even', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 400,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftShoulder, LM.leftElbow, LM.leftWrist,
                             LM.rightShoulder, LM.rightElbow, LM.rightWrist])) return null;
        var e = _elbows(lm);
        if (Math.abs(e.left - e.right) <= 25) return null;
        return armSegs(e.left < e.right);   // amber the LAGGING (more bent) arm
      },
    },
  ]);
  CUE_IDS.push('press_even');

  // ── band_row_rx — seated/standing band row, side view ───────────────────
  // Primary: average elbow angle cycling 165° (reach) → 70° (pull).
  // Fault: leaning back to cheat the pull — trunk angle drifting from its
  // per-set baseline by >15°.
  var _rowBase = { v: null };
  function _rowTrunk(lm) {
    return (calcAngle(lm[LM.leftShoulder], lm[LM.leftHip], lm[LM.leftKnee]) +
            calcAngle(lm[LM.rightShoulder], lm[LM.rightHip], lm[LM.rightKnee])) / 2;
  }

  PHASES.ROW_BAND_RX = {
    name: 'Resistance Band Row',
    bodyOrientation: 'standing',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side. Torso, arms and hips must be visible.' },
    setupCues: [
      'Sit tall, band anchored around your feet.',
      'Arms long, band just taut.',
      'Pull to your lower ribs — elbows brush your sides.',
      'Squeeze your shoulder blades, then return slowly.',
    ],
    stanceCheck: { shoulderShrug: true, label: 'Sit tall, shoulders down' },
    phases: [
      { name: 'reach',   duration: 0,    joints: { elbow: 165 }, voice: 'Arms long, band taut' },
      { name: 'pull',    duration: 1500, joints: { elbow: 70 },  voice: 'Pull to your ribs' },
      { name: 'squeeze', duration: 700,  joints: { elbow: 70 },  voice: 'Squeeze the shoulder blades' },
      { name: 'return',  duration: 1500, joints: { elbow: 165 }, voice: 'Slowly return' },
    ],
    checkAngles: function (lm) {
      var e = _elbows(lm);
      return { elbow: (e.left + e.right) / 2 };
    },
    cues: { elbow: 'Pull all the way to your ribs' },
    forceArrows: [],
  };

  FAULTS.ROW_BAND_RX = makeFaults([
    {
      // Lean-back cheat: trunk opens >15° past its set baseline.
      cue: 'row_sit_tall', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 400,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftShoulder, LM.leftHip, LM.leftKnee,
                             LM.rightShoulder, LM.rightHip, LM.rightKnee])) return null;
        var trunk = _rowTrunk(lm);
        if (_rowBase.v === null) { _rowBase.v = trunk; return null; }
        if (trunk - _rowBase.v <= 15) return null;
        return TRUNK_SEGS;
      },
    },
  ]);
  var _rowReset = FAULTS.ROW_BAND_RX.resetSet.bind(FAULTS.ROW_BAND_RX);
  FAULTS.ROW_BAND_RX.resetSet = function () { _rowBase.v = null; _rowReset(); };
  CUE_IDS.push('row_sit_tall');

  // ══ 2026-12 lower back protocol coaches — targets measured on Pawan's
  //    filmed demos run through the real camera page (4:3 frame). ════════

  // ── prone_hip_extension_rx — prone straight-leg lift, side view ─────────
  // Primary: the lifted leg's elevation above the floor line (hip→ankle),
  // in degrees x3.5, capped at 18°. The lift is small (Pawan: flat 1-3°,
  // lifted 12-20°), so the x3.5 spreads "flat" and "lifted" apart enough
  // that the 20-point match band of one never covers the other (flat
  // matches up to ~7°, lifted from ~8.6°). Fault: the lifted knee bending.
  function _pheWorking(lm) {
    var legs = [true, false].map(function (left) {
      var hp = lm[left ? LM.leftHip : LM.rightHip];
      var kn = lm[left ? LM.leftKnee : LM.rightKnee];
      var ak = lm[left ? LM.leftAnkle : LM.rightAnkle];
      return {
        left: left,
        elev: Math.atan2(hp.y - ak.y, Math.abs(ak.x - hp.x) + 1e-6) * 180 / Math.PI,
        knee: calcAngle(hp, kn, ak),
      };
    });
    return legs[0].elev >= legs[1].elev ? legs[0] : legs[1];
  }

  PHASES.PRONE_HIP_EXT_RX = {
    name: 'Prone Hip Extension',
    bodyOrientation: 'prone',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side at floor level while you lie face down. Full body visible, head to feet.' },
    setupCues: [
      'Lie face down, legs straight, head resting on your folded arms.',
      'Tighten your buttock on the working side.',
      'Lift the straight leg a few inches off the floor, then hold.',
      'Lower slowly. Hips stay flat on the floor.',
    ],
    stanceCheck: null,
    phases: [
      { name: 'rest',  duration: 0,    joints: { legLift: 5 },  voice: 'Legs flat' },
      { name: 'lift',  duration: 2000, joints: { legLift: 50 }, voice: 'Lift the leg — knee straight',
        tempoWord: 'Lift.' },
      { name: 'hold',  duration: 800,  joints: { legLift: 50 }, voice: 'Hold' },
      { name: 'lower', duration: 2000, joints: { legLift: 5 },  voice: 'Lower slowly' },
    ],
    checkAngles: function (lm) {
      return { legLift: Math.min(18, Math.max(0, _pheWorking(lm).elev)) * 3.5 };
    },
    cues: { legLift: 'Lift the straight leg a few inches' },
    forceArrows: [],
    // 2026-12 sides layer: left leg (as in Pawan's demo), then the right
    // leg = one rep, so both legs are always trained.
    sides: { mode: 'alternate', first: 'left', unit: 'leg' },
    sideOf: function (lm) {
      var w = _pheWorking(lm);
      return w.elev >= 8 ? (w.left ? 'left' : 'right') : null;
    },
  };

  FAULTS.PRONE_HIP_EXT_RX = makeFaults([
    {
      // Knee bend while the leg is clearly lifted (the lift must come from
      // the hip with a straight leg). Reuses the SLR knee cue id.
      cue: 'slr_knee_straight', modes: ['USER_FOLLOWS', 'GHOST_LEADS'], minMs: 400,
      test: function (lm) {
        if (!allVisible(lm, [LM.leftHip, LM.leftKnee, LM.leftAnkle,
                             LM.rightHip, LM.rightKnee, LM.rightAnkle])) return null;
        var w = _pheWorking(lm);
        if (w.elev < 8) return null;         // leg not lifted — nothing to judge
        if (w.knee >= 145) return null;      // straight enough
        return kneeShinSegs(w.left);
      },
    },
  ]);

  // ── pelvic_rotation_rx — supine knee rolls, side view ───────────────────
  // Primary: height of the higher knee above the hip line, as a share of
  // body length (shoulder mid to ankle mid) x180. Knees up read 74-88 on
  // Pawan's demo, knees lowered to either side 20-47.
  // 2026-12 (Pawan's device test): left, then right = one rep. The side
  // comes from depth: knees rolled toward the camera sit in front of the
  // hips (MediaPipe z below the hips' z), away from it behind. On Pawan's
  // demo the six rolls read knee-minus-hip z of -0.08..-0.09 and
  // +0.10..+0.13, alternating, filmed and mirrored. "Shoulders down" and
  // "knees together" stay unchecked: not reliably visible from the side.
  function _pelvicKneeHeight(lm) {
    var hipY = (lm[LM.leftHip].y + lm[LM.rightHip].y) / 2;
    var kneeY = Math.min(lm[LM.leftKnee].y, lm[LM.rightKnee].y);
    return Math.max(0, Math.min(100, (hipY - kneeY) / _bodyLen(lm) * 180));
  }

  PHASES.PELVIC_ROT_RX = {
    name: 'Pelvic Rotation',
    bodyOrientation: 'supine',
    cameraPosition: { view: 'side', instruction: 'Place camera to your side at floor level while you lie on your back with knees bent. Full body visible.' },
    setupCues: [
      'Lie on your back, knees bent, feet flat, hands behind your head.',
      'Keep your knees together and both shoulders on the floor.',
      'Slowly lower both knees to one side.',
      'Bring them back to the middle, then go to the other side.',
    ],
    stanceCheck: null,
    phases: [
      { name: 'center', duration: 0,    joints: { kneeHeight: 80 }, voice: 'Knees up, together' },
      { name: 'lower',  duration: 2500, joints: { kneeHeight: 30 }, voice: 'Lower both knees to one side' },
      { name: 'hold',   duration: 800,  joints: { kneeHeight: 30 }, voice: 'Hold' },
      { name: 'return', duration: 2500, joints: { kneeHeight: 80 }, voice: 'Back to the middle',
        tempoWord: 'Back to the middle.' },
    ],
    checkAngles: function (lm) {
      return { kneeHeight: _pelvicKneeHeight(lm) };
    },
    cues: { kneeHeight: 'Move both knees together, slowly' },
    forceArrows: [],
    sides: { mode: 'alternate', first: 'left', unit: 'direction' },
    sideOf: function (lm) {
      if (_pelvicKneeHeight(lm) >= 55) return null;   // knees up: no side yet
      var dz = (lm[LM.leftKnee].z + lm[LM.rightKnee].z) / 2 -
               (lm[LM.leftHip].z + lm[LM.rightHip].z) / 2;
      if (!isFinite(dz) || Math.abs(dz) < 0.03) return null;
      // Supine, camera at the side: head at the image left means the
      // person's RIGHT side faces the camera (head at the right: the left).
      var headLeft = lm[LM.nose].x < (lm[LM.leftHip].x + lm[LM.rightHip].x) / 2;
      var near = headLeft ? 'right' : 'left';
      return dz < 0 ? near : otherSide(near);
    },
  };

  // 2026-12 (Pawan's device test): straightening a knee went unflagged.
  // The 2D knee angle cannot judge it here — rolling the knees toward the
  // camera opens the drawn angle to 160-180° with the knee still bent. On
  // the better-seen leg the 3D angle >= 135° AND the 2D angle >= 145°, in
  // 6 of the last 8 frames: on Pawan's demo (filmed and mirrored) that
  // never fired on his bent knees; on his straight SLR leg it fired on
  // 86-96 % of frames. The far leg is not judged (its landmarks are
  // guesses from the side).
  var _pelvicKneeWin = [];
  FAULTS.PELVIC_ROT_RX = makeFaults([
    {
      cue: 'pelvic_knees_bent', modes: ['WAITING', 'GHOST_LEADS', 'USER_FOLLOWS'], minMs: 400,
      test: function (lm) {
        var left = vis(lm[LM.leftKnee]) + vis(lm[LM.leftAnkle]) >=
                   vis(lm[LM.rightKnee]) + vis(lm[LM.rightAnkle]);
        var hp = lm[left ? LM.leftHip : LM.rightHip];
        var kn = lm[left ? LM.leftKnee : LM.rightKnee];
        var ak = lm[left ? LM.leftAnkle : LM.rightAnkle];
        var straight = vis(kn) > 0.7 && vis(ak) > 0.7 &&
                       angle3(hp, kn, ak) >= 135 && calcAngle(hp, kn, ak) >= 145;
        _pelvicKneeWin.push(straight);
        if (_pelvicKneeWin.length > 8) _pelvicKneeWin.shift();
        var n = 0;
        for (var i = 0; i < _pelvicKneeWin.length; i++) if (_pelvicKneeWin[i]) n++;
        return n >= 6 ? kneeShinSegs(left) : null;
      },
    },
  ]);
  // Technique, not a range judgment: this cue and its amber also run in
  // the first-set calibration window (coach_core cue flag).
  FAULTS.PELVIC_ROT_RX.calibrationExempt = true;
  var _pelvicReset = FAULTS.PELVIC_ROT_RX.resetSet.bind(FAULTS.PELVIC_ROT_RX);
  FAULTS.PELVIC_ROT_RX.resetSet = function () { _pelvicKneeWin.length = 0; _pelvicReset(); };
  CUE_IDS.push('pelvic_knees_bent');

  // [VYAYAM-DARK-DEFS-END]

  return {
    PHASES: PHASES,
    FAULTS: FAULTS,
    CUE_IDS: CUE_IDS,
    createSides: createSides,
    angle3: angle3,
    makeFaults: makeFaults,   // exported for node tests
    install: function (registry) {
      for (var key in PHASES) {
        if (!registry[key]) registry[key] = PHASES[key];
      }
    },
  };
});
