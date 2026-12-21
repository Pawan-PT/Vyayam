/*
 * 2026-07 dark camera coaches — node harness.
 * Run: node --test strength_app/tests/js/coach_dark.test.mjs
 *
 * Synthetic landmark frames drive each coach's checkAngles through
 * VyayamCV.computeMatchScore against its own phase targets (the same
 * signal the live phase machine gates on at >= 70), and each fault
 * observer through makeFaults' sustain/cooldown plumbing.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const cv = require('../../static/strength_app/js/cv_core.js');
const dark = require('../../static/strength_app/js/coach_dark.js');

const P = (x, y, visibility = 1) => ({ x, y, visibility });
const L = cv.LM;

/** Blank 33-landmark frame, everything visible at (0.5, 0.5). */
function frame() {
  return Array.from({ length: 33 }, () => P(0.5, 0.5, 1));
}

/** Score a frame against a named phase of a dark def. */
function scorePhase(def, phaseName, lm) {
  const phase = def.phases.find((p) => p.name === phaseName);
  assert.ok(phase, `phase ${phaseName} missing`);
  return cv.computeMatchScore(def.checkAngles(lm), phase.joints);
}

/** Drive a fault observer: run `test` frames then return cued ids. */
function runFaults(obs, frames, gs) {
  const cued = [];
  let now = 1_000_000;
  for (const lm of frames) {
    obs.frame(lm, gs, (id) => cued.push(id), now);
    now += 200;
  }
  return cued;
}

test('install never overwrites an existing registry key', () => {
  const registry = { SQUAT: { name: 'frozen' } };
  dark.install(registry);
  assert.equal(registry.SQUAT.name, 'frozen');
  for (const key of Object.keys(dark.PHASES)) {
    assert.ok(registry[key], `${key} not installed`);
  }
});

test('every dark def carries the full template contract', () => {
  for (const [key, def] of Object.entries(dark.PHASES)) {
    assert.ok(def.name, key);
    assert.ok(['standing', 'prone', 'supine', 'sidelying',
               'sidelying_clamshell'].includes(def.bodyOrientation),
              `${key}: bodyOrientation`);
    assert.ok(def.cameraPosition && def.cameraPosition.instruction, key);
    assert.ok(Array.isArray(def.setupCues) && def.setupCues.length >= 3, key);
    assert.ok(Array.isArray(def.phases) && def.phases.length >= 1, key);
    assert.equal(typeof def.checkAngles, 'function', key);
    assert.ok(def.cues && Object.keys(def.cues).length >= 1, key);
    // stanceCheck is soft-warning-only by design; may be null but the
    // property must exist so the template's reads are defined.
    assert.ok('stanceCheck' in def, `${key}: stanceCheck missing`);
  }
});

test('fault factory: sustain window, cooldown, hold vs rep gating', () => {
  const obs = dark.makeFaults([{
    cue: 'test_cue',
    modes: ['GUIDING'],
    minMs: 300,
    cooldownMs: 8000,
    test: (lm) => (lm[0].x > 0.9 ? ['11-23'] : null),
  }]);
  const bad = frame(); bad[0] = P(0.95, 0.5);
  const good = frame();
  const gs = { mode: 'GUIDING', isHoldExercise: true, repCount: 0 };

  // 1 frame (0ms elapsed) — sustain window not met, no cue, no amber
  assert.deepEqual(runFaults(obs, [bad], gs), []);
  // sustained (3 frames @200ms) — cue fires once, amber set
  obs.resetSet();
  const cued = runFaults(obs, [bad, bad, bad, bad], gs);
  assert.deepEqual(cued, ['test_cue']);
  assert.ok(obs.amberUntil > 0);
  assert.deepEqual(obs.amberSegs(), ['11-23']);
  // cooldown suppresses immediate refire even when fault persists
  const again = runFaults(obs, [bad, bad, bad], gs);
  assert.deepEqual(again, []);
  // clean frame resets the sustain clock
  obs.resetSet();
  assert.deepEqual(runFaults(obs, [bad, good, bad], gs), []);
});

// ══ per-exercise suites appended in build order ══════════════════════════

test('WALL_SIT_RX: hold pose scores, standing does not; depth + heel faults fire', () => {
  const def = dark.PHASES.WALL_SIT_RX;
  assert.equal(def.phases.length, 1, 'wall sit is a single-phase hold');

  // Side-view wall sit: thigh horizontal (hip→knee), shin vertical
  // (knee→ankle), torso vertical (shoulder above hip) → knee 90, hip 90.
  const sit = frame();
  sit[L.leftShoulder] = P(0.40, 0.30); sit[L.rightShoulder] = P(0.41, 0.30);
  sit[L.leftHip] = P(0.40, 0.50);      sit[L.rightHip] = P(0.41, 0.50);
  sit[L.leftKnee] = P(0.54, 0.50);     sit[L.rightKnee] = P(0.55, 0.50);
  sit[L.leftAnkle] = P(0.54, 0.66);    sit[L.rightAnkle] = P(0.55, 0.66);
  sit[L.leftHeel] = P(0.53, 0.68);     sit[L.rightHeel] = P(0.54, 0.68);
  sit[L.leftFootIndex] = P(0.58, 0.68); sit[L.rightFootIndex] = P(0.59, 0.68);
  assert.ok(scorePhase(def, 'hold', sit) >= 70,
            `hold pose scored ${scorePhase(def, 'hold', sit)}`);

  // Standing: everything vertical → knee/hip ~180 → nowhere near the hold.
  const stand = frame();
  stand[L.leftShoulder] = P(0.40, 0.20); stand[L.rightShoulder] = P(0.41, 0.20);
  stand[L.leftHip] = P(0.40, 0.50);      stand[L.rightHip] = P(0.41, 0.50);
  stand[L.leftKnee] = P(0.40, 0.70);     stand[L.rightKnee] = P(0.41, 0.70);
  stand[L.leftAnkle] = P(0.40, 0.90);    stand[L.rightAnkle] = P(0.41, 0.90);
  assert.ok(scorePhase(def, 'hold', stand) < 70,
            `standing scored ${scorePhase(def, 'hold', stand)}`);

  // Fault: thighs above parallel (knee angle ~135°) sustained → slide-down.
  const shallow = frame();
  shallow[L.leftHip] = P(0.40, 0.50);   shallow[L.rightHip] = P(0.41, 0.50);
  shallow[L.leftKnee] = P(0.50, 0.60);  shallow[L.rightKnee] = P(0.51, 0.60);
  shallow[L.leftAnkle] = P(0.50, 0.76); shallow[L.rightAnkle] = P(0.51, 0.76);
  const gs = { mode: 'GUIDING', isHoldExercise: true, repCount: 0 };
  const obs = dark.FAULTS.WALL_SIT_RX;
  obs.resetSet(); obs._lastAt = {};
  let cued = runFaults(obs, [shallow, shallow, shallow, shallow, shallow, shallow], gs);
  assert.deepEqual(cued, ['wall_sit_slide_down']);

  // Fault: heel rise (heel well above toe on facing side) → heels cue.
  const heels = frame();
  heels[L.leftHip] = P(0.40, 0.50);   heels[L.rightHip] = P(0.41, 0.50);
  heels[L.leftKnee] = P(0.54, 0.50);  heels[L.rightKnee] = P(0.55, 0.50);
  heels[L.leftAnkle] = P(0.54, 0.66); heels[L.rightAnkle] = P(0.55, 0.66);
  heels[L.leftHeel] = P(0.53, 0.62);  heels[L.rightHeel] = P(0.54, 0.62);   // lifted
  heels[L.leftFootIndex] = P(0.58, 0.68); heels[L.rightFootIndex] = P(0.59, 0.68);
  obs.resetSet(); obs._lastAt = {};
  cued = runFaults(obs, [heels, heels, heels, heels], gs);
  assert.deepEqual(cued, ['wall_sit_heels']);

  // Faults stay silent outside GUIDING (demo/waiting frames never cue).
  obs.resetSet(); obs._lastAt = {};
  cued = runFaults(obs, [shallow, shallow, shallow],
                   { mode: 'DEMO', isHoldExercise: true, repCount: 0 });
  assert.deepEqual(cued, []);
});

test('PLANK_RX: flat plank scores, standing does not; sag and pike fault', () => {
  const def = dark.PHASES.PLANK_RX;
  assert.equal(def.phases.length, 1);

  // Horizontal body: shoulder → hip → ankle in one flat line near floor.
  const plank = frame();
  plank[L.leftShoulder] = P(0.25, 0.68); plank[L.rightShoulder] = P(0.25, 0.69);
  plank[L.leftHip] = P(0.50, 0.70);      plank[L.rightHip] = P(0.50, 0.71);
  plank[L.leftAnkle] = P(0.75, 0.72);    plank[L.rightAnkle] = P(0.75, 0.73);
  assert.ok(scorePhase(def, 'hold', plank) >= 70);

  // Standing: ankles far below shoulders → plankLevel huge.
  const stand = frame();
  stand[L.leftShoulder] = P(0.50, 0.25); stand[L.rightShoulder] = P(0.51, 0.25);
  stand[L.leftHip] = P(0.50, 0.52);      stand[L.rightHip] = P(0.51, 0.52);
  stand[L.leftAnkle] = P(0.50, 0.92);    stand[L.rightAnkle] = P(0.51, 0.92);
  assert.ok(scorePhase(def, 'hold', stand) < 70);

  const gs = { mode: 'GUIDING', isHoldExercise: true, repCount: 0 };
  const obs = dark.FAULTS.PLANK_RX;

  // Sag: hip well below the shoulder-ankle line.
  const sag = frame();
  sag[L.leftShoulder] = P(0.25, 0.70); sag[L.leftHip] = P(0.50, 0.80);
  sag[L.leftAnkle] = P(0.75, 0.70);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [sag, sag, sag, sag, sag], gs), ['plank_hips_sag']);

  // Pike: hip well above the line.
  const pike = frame();
  pike[L.leftShoulder] = P(0.25, 0.70); pike[L.leftHip] = P(0.50, 0.60);
  pike[L.leftAnkle] = P(0.75, 0.70);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [pike, pike, pike, pike, pike], gs), ['plank_hips_pike']);

  // A straight plank never faults.
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [plank, plank, plank, plank], gs), []);
});

test('SIDE_PLANK_RX: straight lateral line scores; dropped hip faults', () => {
  const def = dark.PHASES.SIDE_PLANK_RX;
  assert.equal(def.phases.length, 1);

  // Straight side plank: shoulder-hip-ankle collinear near the floor.
  const hold = frame();
  hold[L.leftShoulder] = P(0.25, 0.66); hold[L.rightShoulder] = P(0.25, 0.64);
  hold[L.leftHip] = P(0.50, 0.68);      hold[L.rightHip] = P(0.50, 0.66);
  hold[L.leftAnkle] = P(0.75, 0.70);    hold[L.rightAnkle] = P(0.75, 0.68);
  assert.ok(scorePhase(def, 'hold', hold) >= 70,
            `hold scored ${scorePhase(def, 'hold', hold)}`);

  // Hip dropped toward the floor: line collapses well below 162.
  const drop = frame();
  drop[L.leftShoulder] = P(0.25, 0.62); drop[L.rightShoulder] = P(0.25, 0.60);
  drop[L.leftHip] = P(0.50, 0.78);      drop[L.rightHip] = P(0.50, 0.76);
  drop[L.leftAnkle] = P(0.75, 0.62);    drop[L.rightAnkle] = P(0.75, 0.60);
  assert.ok(scorePhase(def, 'hold', drop) < 70);

  const gs = { mode: 'GUIDING', isHoldExercise: true, repCount: 0 };
  const obs = dark.FAULTS.SIDE_PLANK_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [drop, drop, drop, drop, drop], gs),
                   ['side_plank_hip_drop']);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [hold, hold, hold, hold], gs), []);
});

test('BALANCE_RX: raised-knee hold scores; foot-down and hip-drop fault', () => {
  const def = dark.PHASES.BALANCE_RX;
  assert.equal(def.phases.length, 1);

  // Balancing: left knee lifted well above right, hips level.
  const hold = frame();
  hold[L.leftHip] = P(0.46, 0.50);  hold[L.rightHip] = P(0.54, 0.505);
  hold[L.leftKnee] = P(0.46, 0.58); hold[L.rightKnee] = P(0.54, 0.70);
  assert.ok(scorePhase(def, 'hold', hold) >= 70,
            `hold scored ${scorePhase(def, 'hold', hold)}`);

  // Both feet down: knees level → liftedKnee ~0 → misses the 0.10 target.
  const down = frame();
  down[L.leftHip] = P(0.46, 0.50);  down[L.rightHip] = P(0.54, 0.50);
  down[L.leftKnee] = P(0.46, 0.70); down[L.rightKnee] = P(0.54, 0.70);
  assert.ok(scorePhase(def, 'hold', down) < 70);

  const gs = { mode: 'GUIDING', isHoldExercise: true, repCount: 0 };
  const obs = dark.FAULTS.BALANCE_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [down, down, down, down, down], gs),
                   ['balance_foot_down']);

  // Hip drop while the knee stays up.
  const tilt = frame();
  tilt[L.leftHip] = P(0.46, 0.46);  tilt[L.rightHip] = P(0.54, 0.55);
  tilt[L.leftKnee] = P(0.46, 0.58); tilt[L.rightKnee] = P(0.54, 0.70);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [tilt, tilt, tilt, tilt], gs), ['hips_level']);

  // Clean hold: silent.
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [hold, hold, hold, hold], gs), []);
});

test('SLR_RX: rest/raise phases score in sequence; bent-knee lift faults', () => {
  const def = dark.PHASES.SLR_RX;
  assert.equal(def.phases.length, 4, 'SLR is a 4-phase rep cycle');

  // Supine side view, body horizontal. Flat: everything on one line.
  const flat = frame();
  flat[L.leftShoulder] = P(0.25, 0.70); flat[L.rightShoulder] = P(0.25, 0.71);
  flat[L.leftHip] = P(0.45, 0.70);      flat[L.rightHip] = P(0.45, 0.71);
  flat[L.leftKnee] = P(0.60, 0.70);     flat[L.rightKnee] = P(0.60, 0.71);
  flat[L.leftAnkle] = P(0.72, 0.70);    flat[L.rightAnkle] = P(0.72, 0.71);
  assert.ok(scorePhase(def, 'rest', flat) >= 70,
            `rest scored ${scorePhase(def, 'rest', flat)}`);
  assert.ok(scorePhase(def, 'raise', flat) < 70, 'flat must not pass raise');

  // Left leg raised ~45°, knee straight (hip→knee→ankle collinear).
  const raised = frame();
  raised[L.leftShoulder] = P(0.25, 0.70); raised[L.rightShoulder] = P(0.25, 0.71);
  raised[L.leftHip] = P(0.45, 0.70);      raised[L.rightHip] = P(0.45, 0.71);
  raised[L.leftKnee] = P(0.56, 0.59);     raised[L.rightKnee] = P(0.60, 0.71);
  raised[L.leftAnkle] = P(0.64, 0.51);    raised[L.rightAnkle] = P(0.72, 0.71);
  assert.ok(scorePhase(def, 'raise', raised) >= 70,
            `raise scored ${scorePhase(def, 'raise', raised)}`);
  assert.ok(scorePhase(def, 'rest', raised) < 70, 'raised must not pass rest');

  // Raised but knee bent: thigh up 45°, shank bent 50° down, foot still
  // off the floor.
  const bent = frame();
  bent[L.leftShoulder] = P(0.25, 0.70); bent[L.rightShoulder] = P(0.25, 0.71);
  bent[L.leftHip] = P(0.45, 0.70);      bent[L.rightHip] = P(0.45, 0.71);
  bent[L.leftKnee] = P(0.56, 0.59);     bent[L.rightKnee] = P(0.60, 0.71);
  bent[L.leftAnkle] = P(0.67, 0.60);    bent[L.rightAnkle] = P(0.72, 0.71);

  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.SLR_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [bent, bent, bent, bent], gs),
                   ['slr_knee_straight']);

  // Straight-leg raise never faults; flat leg never faults (nothing raised).
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [raised, raised, raised, raised], gs), []);
  assert.deepEqual(runFaults(obs, [flat, flat, flat, flat], gs), []);
});

test('SLR_RX 2026-12: the bent support leg is never the working leg', () => {
  // The standard start (Pawan's demo): other knee bent, foot flat on the
  // floor. Its hip angle (~125°) is smaller than the flat working leg's,
  // which made the old pick choose it: rest never scored, no rep counted.
  const def = dark.PHASES.SLR_RX;
  const hook = (workAnkle, workKnee) => {
    const lm = frame();
    lm[L.leftShoulder] = P(0.25, 0.70); lm[L.rightShoulder] = P(0.25, 0.71);
    lm[L.leftHip] = P(0.45, 0.70);      lm[L.rightHip] = P(0.45, 0.71);
    lm[L.leftKnee] = P(0.55, 0.58);     lm[L.leftAnkle] = P(0.62, 0.71);   // support: knee up, foot down
    lm[L.rightKnee] = workKnee;         lm[L.rightAnkle] = workAnkle;
    return lm;
  };
  const rest = hook(P(0.72, 0.71), P(0.60, 0.71));
  assert.ok(scorePhase(def, 'rest', rest) >= 70, `rest scored ${scorePhase(def, 'rest', rest)}`);
  const up = hook(P(0.64, 0.52), P(0.56, 0.60));
  assert.ok(scorePhase(def, 'raise', up) >= 70, `raise scored ${scorePhase(def, 'raise', up)}`);
  assert.ok(scorePhase(def, 'rest', up) < 70);
  // The support leg's bent knee must never trigger the knee-straight cue.
  const obs = dark.FAULTS.SLR_RX;
  obs.resetSet(); obs._lastAt = {};
  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  assert.deepEqual(runFaults(obs, [rest, rest, up, up, up, up], gs), []);
});

test('2026-12: every dark def names a camera view the position card knows', () => {
  for (const [key, def] of Object.entries(dark.PHASES)) {
    assert.ok(['side', 'front', 'feet'].includes(def.cameraPosition.view), `${key}: ${def.cameraPosition.view}`);
  }
});

test('PRONE_HIP_EXT_RX: flat/lifted phases score apart; bent-knee lift faults', () => {
  const def = dark.PHASES.PRONE_HIP_EXT_RX;
  assert.equal(def.phases.length, 4);
  // Prone side view, legs flat (Pawan's demo: 1-3° elevation).
  const flat = frame();
  flat[L.leftShoulder] = P(0.25, 0.70); flat[L.rightShoulder] = P(0.25, 0.71);
  flat[L.leftHip] = P(0.45, 0.70);      flat[L.rightHip] = P(0.45, 0.71);
  flat[L.leftKnee] = P(0.60, 0.70);     flat[L.rightKnee] = P(0.60, 0.71);
  flat[L.leftAnkle] = P(0.75, 0.70);    flat[L.rightAnkle] = P(0.75, 0.71);
  assert.ok(scorePhase(def, 'rest', flat) >= 70);
  assert.ok(scorePhase(def, 'lift', flat) < 70);
  // Left leg lifted straight ~14° (hip→knee→ankle collinear).
  const lifted = frame();
  lifted[L.leftShoulder] = P(0.25, 0.70); lifted[L.rightShoulder] = P(0.25, 0.71);
  lifted[L.leftHip] = P(0.45, 0.70);      lifted[L.rightHip] = P(0.45, 0.71);
  lifted[L.leftKnee] = P(0.595, 0.664);   lifted[L.rightKnee] = P(0.60, 0.71);
  lifted[L.leftAnkle] = P(0.74, 0.628);   lifted[L.rightAnkle] = P(0.75, 0.71);
  assert.ok(scorePhase(def, 'lift', lifted) >= 70, `lift scored ${scorePhase(def, 'lift', lifted)}`);
  assert.ok(scorePhase(def, 'rest', lifted) < 70);
  // A 5° wobble stays in "flat" — no rep from noise.
  const wobble = frame();
  wobble[L.leftShoulder] = P(0.25, 0.70); wobble[L.rightShoulder] = P(0.25, 0.71);
  wobble[L.leftHip] = P(0.45, 0.70);      wobble[L.rightHip] = P(0.45, 0.71);
  wobble[L.leftKnee] = P(0.60, 0.687);    wobble[L.rightKnee] = P(0.60, 0.71);
  wobble[L.leftAnkle] = P(0.75, 0.674);   wobble[L.rightAnkle] = P(0.75, 0.71);
  assert.ok(scorePhase(def, 'lift', wobble) < 70, `wobble scored ${scorePhase(def, 'lift', wobble)} on lift`);
  // Lifted with the knee bent ~45°: knee-straight cue.
  const bent = frame();
  bent[L.leftShoulder] = P(0.25, 0.70); bent[L.rightShoulder] = P(0.25, 0.71);
  bent[L.leftHip] = P(0.45, 0.70);      bent[L.rightHip] = P(0.45, 0.71);
  bent[L.leftKnee] = P(0.595, 0.664);   bent[L.rightKnee] = P(0.60, 0.71);
  bent[L.leftAnkle] = P(0.66, 0.53);    bent[L.rightAnkle] = P(0.75, 0.71);
  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.PRONE_HIP_EXT_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [bent, bent, bent, bent], gs), ['slr_knee_straight']);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [lifted, lifted, lifted, flat, flat], gs), []);
});

test('PELVIC_ROT_RX: knees up vs knees lowered to either side', () => {
  const def = dark.PHASES.PELVIC_ROT_RX;
  assert.equal(def.phases.length, 4);
  // Supine side view, knees bent and up (Pawan: ~0.45 body lengths high).
  const pose = (kneeY) => {
    const lm = frame();
    lm[L.leftShoulder] = P(0.20, 0.70); lm[L.rightShoulder] = P(0.20, 0.71);
    lm[L.leftHip] = P(0.45, 0.70);      lm[L.rightHip] = P(0.45, 0.71);
    lm[L.leftKnee] = P(0.58, kneeY);    lm[L.rightKnee] = P(0.58, kneeY + 0.01);
    lm[L.leftAnkle] = P(0.68, 0.71);    lm[L.rightAnkle] = P(0.68, 0.72);
    return lm;
  };
  const up = pose(0.48);       // ~0.46 body lengths
  const side = pose(0.62);     // knees dropped: ~0.17
  assert.ok(scorePhase(def, 'center', up) >= 70, `center scored ${scorePhase(def, 'center', up)}`);
  assert.ok(scorePhase(def, 'lower', up) < 70);
  assert.ok(scorePhase(def, 'lower', side) >= 70, `lower scored ${scorePhase(def, 'lower', side)}`);
  assert.ok(scorePhase(def, 'center', side) < 70);
  assert.deepEqual(runFaults(dark.FAULTS.PELVIC_ROT_RX, [up, side, up],
                             { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 }), []);
});

test('KNEE_TO_CHEST_RX: drawn-in knee scores the hold; flat legs do not', () => {
  const def = dark.PHASES.KNEE_TO_CHEST_RX;
  assert.equal(def.phases.length, 1);

  // Supine side view: left knee drawn toward the chest (hip angle ~55°).
  const drawn = frame();
  drawn[L.leftShoulder] = P(0.25, 0.70); drawn[L.rightShoulder] = P(0.25, 0.71);
  drawn[L.leftHip] = P(0.45, 0.70);      drawn[L.rightHip] = P(0.45, 0.71);
  // knee up-and-back toward the chest: ~55° from the shoulder direction
  drawn[L.leftKnee] = P(0.38, 0.58);     drawn[L.rightKnee] = P(0.60, 0.71);
  assert.ok(scorePhase(def, 'hold', drawn) >= 70,
            `drawn scored ${scorePhase(def, 'hold', drawn)}`);

  const flat = frame();
  flat[L.leftShoulder] = P(0.25, 0.70); flat[L.rightShoulder] = P(0.25, 0.71);
  flat[L.leftHip] = P(0.45, 0.70);      flat[L.rightHip] = P(0.45, 0.71);
  flat[L.leftKnee] = P(0.60, 0.70);     flat[L.rightKnee] = P(0.60, 0.71);
  assert.ok(scorePhase(def, 'hold', flat) < 70,
            `flat scored ${scorePhase(def, 'hold', flat)}`);
});

test('PRONE_KNEE_BEND_RX: flat/bent phases score in sequence; hip lift faults', () => {
  const def = dark.PHASES.PRONE_KNEE_BEND_RX;
  assert.equal(def.phases.length, 4);

  // Prone side view, body horizontal, legs flat.
  const flat = frame();
  flat[L.leftShoulder] = P(0.25, 0.70); flat[L.rightShoulder] = P(0.25, 0.71);
  flat[L.leftHip] = P(0.45, 0.70);      flat[L.rightHip] = P(0.45, 0.71);
  flat[L.leftKnee] = P(0.60, 0.70);     flat[L.rightKnee] = P(0.60, 0.71);
  flat[L.leftAnkle] = P(0.72, 0.70);    flat[L.rightAnkle] = P(0.72, 0.71);
  assert.ok(scorePhase(def, 'rest', flat) >= 70);
  assert.ok(scorePhase(def, 'bend', flat) < 70);

  // Left knee bent ~90°: shank rises vertically from the knee.
  const bent = frame();
  bent[L.leftShoulder] = P(0.25, 0.70); bent[L.rightShoulder] = P(0.25, 0.71);
  bent[L.leftHip] = P(0.45, 0.70);      bent[L.rightHip] = P(0.45, 0.71);
  bent[L.leftKnee] = P(0.60, 0.70);     bent[L.rightKnee] = P(0.60, 0.71);
  bent[L.leftAnkle] = P(0.60, 0.56);    bent[L.rightAnkle] = P(0.72, 0.71);
  assert.ok(scorePhase(def, 'bend', bent) >= 70,
            `bend scored ${scorePhase(def, 'bend', bent)}`);
  assert.ok(scorePhase(def, 'rest', bent) < 70);

  // Hip lift while bending: hip rises → working hip angle closes.
  const lifted = frame();
  lifted[L.leftShoulder] = P(0.25, 0.70); lifted[L.rightShoulder] = P(0.25, 0.71);
  lifted[L.leftHip] = P(0.45, 0.58);      lifted[L.rightHip] = P(0.45, 0.59);
  lifted[L.leftKnee] = P(0.60, 0.70);     lifted[L.rightKnee] = P(0.60, 0.71);
  lifted[L.leftAnkle] = P(0.60, 0.56);    lifted[L.rightAnkle] = P(0.72, 0.71);

  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.PRONE_KNEE_BEND_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [lifted, lifted, lifted, lifted], gs),
                   ['prone_hips_flat']);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [bent, bent, bent, bent], gs), []);
  assert.deepEqual(runFaults(obs, [flat, flat, flat], gs), []);
});

test('SUPINE_ABD_RX: center/out phases score by spread; pelvis shift faults', () => {
  const def = dark.PHASES.SUPINE_ABD_RX;
  assert.equal(def.phases.length, 4);

  // Feet-view supine: hips ~0.14 wide, ankles just outside the hips.
  const center = frame();
  center[L.leftHip] = P(0.43, 0.45);   center[L.rightHip] = P(0.57, 0.45);
  center[L.leftAnkle] = P(0.42, 0.80); center[L.rightAnkle] = P(0.58, 0.80);
  assert.ok(scorePhase(def, 'center', center) >= 70,
            `center scored ${scorePhase(def, 'center', center)}`);
  assert.ok(scorePhase(def, 'out', center) < 70);

  // Left leg slid out: ankle spread ~2x hip width.
  const out = frame();
  out[L.leftHip] = P(0.43, 0.45);   out[L.rightHip] = P(0.57, 0.45);
  out[L.leftAnkle] = P(0.30, 0.80); out[L.rightAnkle] = P(0.58, 0.80);
  assert.ok(scorePhase(def, 'out', out) >= 70,
            `out scored ${scorePhase(def, 'out', out)}`);
  assert.ok(scorePhase(def, 'center', out) < 70);

  // Pelvis shift: whole pelvis drifts left while legs stay put.
  const shifted = frame();
  shifted[L.leftHip] = P(0.33, 0.45);   shifted[L.rightHip] = P(0.47, 0.45);
  shifted[L.leftAnkle] = P(0.42, 0.80); shifted[L.rightAnkle] = P(0.58, 0.80);

  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.SUPINE_ABD_RX;
  obs.resetSet(); obs._lastAt = {};
  // First frame sets the baseline from the centered pose, then the shift
  // sustains past the window → one cue.
  assert.deepEqual(runFaults(obs, [center, shifted, shifted, shifted, shifted], gs),
                   ['pelvis_still']);
  // A clean set never faults.
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [center, out, center, out], gs), []);
});

test('SIDELYING_ABD_RX: stacked/lifted phases score; roll-back faults', () => {
  const def = dark.PHASES.SIDELYING_ABD_RX;
  assert.equal(def.phases.length, 4);

  // Sidelying front view: body horizontal, ankles stacked (~same y).
  const down = frame();
  down[L.leftShoulder] = P(0.25, 0.64); down[L.rightShoulder] = P(0.26, 0.62);
  down[L.leftAnkle] = P(0.75, 0.66);    down[L.rightAnkle] = P(0.75, 0.61);
  assert.ok(scorePhase(def, 'down', down) >= 70,
            `down scored ${scorePhase(def, 'down', down)}`);
  assert.ok(scorePhase(def, 'lift', down) < 70);

  // Top leg lifted ~45°: top ankle well above the bottom one.
  const lift = frame();
  lift[L.leftShoulder] = P(0.25, 0.64); lift[L.rightShoulder] = P(0.26, 0.62);
  lift[L.leftAnkle] = P(0.75, 0.66);    lift[L.rightAnkle] = P(0.72, 0.34);
  assert.ok(scorePhase(def, 'lift', lift) >= 70,
            `lift scored ${scorePhase(def, 'lift', lift)}`);
  assert.ok(scorePhase(def, 'down', lift) < 70);

  // Roll-back: shoulders splay apart horizontally (torso opening up).
  const rolled = frame();
  rolled[L.leftShoulder] = P(0.20, 0.64); rolled[L.rightShoulder] = P(0.40, 0.60);
  rolled[L.leftAnkle] = P(0.75, 0.66);    rolled[L.rightAnkle] = P(0.72, 0.34);

  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.SIDELYING_ABD_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [rolled, rolled, rolled, rolled], gs),
                   ['hips_stacked']);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [lift, lift, lift, lift], gs), []);
});

test('PRESS_DB_RX: rack/lockout phases score; asymmetric press faults', () => {
  const def = dark.PHASES.PRESS_DB_RX;
  assert.equal(def.phases.length, 4);

  // Front view. Racked: elbows bent ~85° at the shoulders.
  const rack = frame();
  rack[L.leftShoulder] = P(0.40, 0.30); rack[L.rightShoulder] = P(0.60, 0.30);
  rack[L.leftElbow] = P(0.38, 0.44);    rack[L.rightElbow] = P(0.62, 0.44);
  rack[L.leftWrist] = P(0.52, 0.42);    rack[L.rightWrist] = P(0.48, 0.42);
  const rackScore = scorePhase(def, 'rack', rack);
  assert.ok(rackScore >= 70, `rack scored ${rackScore}`);
  assert.ok(scorePhase(def, 'press', rack) < 70);

  // Lockout: both arms straight overhead.
  const up = frame();
  up[L.leftShoulder] = P(0.40, 0.30); up[L.rightShoulder] = P(0.60, 0.30);
  up[L.leftElbow] = P(0.40, 0.19);    up[L.rightElbow] = P(0.60, 0.19);
  up[L.leftWrist] = P(0.41, 0.08);    up[L.rightWrist] = P(0.59, 0.08);
  assert.ok(scorePhase(def, 'lockout', up) >= 70,
            `lockout scored ${scorePhase(def, 'lockout', up)}`);
  assert.ok(scorePhase(def, 'rack', up) < 70);

  // Asymmetric: left arm locked out, right still racked.
  const uneven = frame();
  uneven[L.leftShoulder] = P(0.40, 0.30); uneven[L.rightShoulder] = P(0.60, 0.30);
  uneven[L.leftElbow] = P(0.40, 0.19);    uneven[L.rightElbow] = P(0.62, 0.44);
  uneven[L.leftWrist] = P(0.41, 0.08);    uneven[L.rightWrist] = P(0.48, 0.42);

  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.PRESS_DB_RX;
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [uneven, uneven, uneven, uneven], gs),
                   ['press_even']);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [up, up, up, up], gs), []);
});

test('ROW_BAND_RX: reach/pull phases score; lean-back faults', () => {
  const def = dark.PHASES.ROW_BAND_RX;
  assert.equal(def.phases.length, 4);

  // Side view seated: trunk upright, arms long in front (elbow ~straight).
  const reach = frame();
  reach[L.leftShoulder] = P(0.40, 0.30); reach[L.rightShoulder] = P(0.41, 0.30);
  reach[L.leftHip] = P(0.40, 0.55);      reach[L.rightHip] = P(0.41, 0.55);
  reach[L.leftKnee] = P(0.55, 0.60);     reach[L.rightKnee] = P(0.56, 0.60);
  reach[L.leftElbow] = P(0.52, 0.36);    reach[L.rightElbow] = P(0.53, 0.36);
  reach[L.leftWrist] = P(0.64, 0.42);    reach[L.rightWrist] = P(0.65, 0.42);
  assert.ok(scorePhase(def, 'reach', reach) >= 70,
            `reach scored ${scorePhase(def, 'reach', reach)}`);
  assert.ok(scorePhase(def, 'pull', reach) < 70);

  // Pulled: elbow bent to ~70°, wrist back at the ribs.
  const pull = frame();
  pull[L.leftShoulder] = P(0.40, 0.30); pull[L.rightShoulder] = P(0.41, 0.30);
  pull[L.leftHip] = P(0.40, 0.55);      pull[L.rightHip] = P(0.41, 0.55);
  pull[L.leftKnee] = P(0.55, 0.60);     pull[L.rightKnee] = P(0.56, 0.60);
  pull[L.leftElbow] = P(0.44, 0.44);    pull[L.rightElbow] = P(0.45, 0.44);
  pull[L.leftWrist] = P(0.53, 0.38);    pull[L.rightWrist] = P(0.54, 0.38);
  assert.ok(scorePhase(def, 'pull', pull) >= 70,
            `pull scored ${scorePhase(def, 'pull', pull)}`);
  assert.ok(scorePhase(def, 'reach', pull) < 70);

  // Lean-back: shoulders travel behind the hips (trunk opens well past
  // the upright baseline).
  const lean = frame();
  lean[L.leftShoulder] = P(0.28, 0.34); lean[L.rightShoulder] = P(0.29, 0.34);
  lean[L.leftHip] = P(0.40, 0.55);      lean[L.rightHip] = P(0.41, 0.55);
  lean[L.leftKnee] = P(0.55, 0.60);     lean[L.rightKnee] = P(0.56, 0.60);
  lean[L.leftElbow] = P(0.44, 0.44);    lean[L.rightElbow] = P(0.45, 0.44);
  lean[L.leftWrist] = P(0.53, 0.38);    lean[L.rightWrist] = P(0.54, 0.38);

  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0 };
  const obs = dark.FAULTS.ROW_BAND_RX;
  obs.resetSet(); obs._lastAt = {};
  // Baseline set from the upright reach, then the lean sustains → one cue.
  assert.deepEqual(runFaults(obs, [reach, lean, lean, lean, lean], gs),
                   ['row_sit_tall']);
  // Clean rowing never faults.
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [reach, pull, reach, pull], gs), []);
});

// ══ 2026-12 Pawan's device test round ═════════════════════════════════════

const P3 = (x, y, z, visibility = 1) => ({ x, y, z, visibility });
const voteMove = (s, side, n = 4) => { for (let i = 0; i < n; i++) s.vote(side); return s.moveDone(); };

test('2026-12 sides: alternate — right then left is ONE rep; the wrong side never counts', () => {
  const s = dark.createSides({ mode: 'alternate', first: 'right', unit: 'leg' });
  s.reset(3);
  assert.equal(s.expected, 'right');
  assert.equal(s.startLine(), 'Right leg first.');
  // Left leg first: rejected, not counted, the right leg is still due.
  let v = voteMove(s, 'left');
  assert.deepEqual([v.accept, v.pairDone], [false, false]);
  assert.equal(v.line, 'That was your left leg. Use your right leg now.');
  assert.equal(s.expected, 'right');
  // Right leg: first half accepted, the left leg is due next.
  ['right', 'right', null, 'right'].forEach((x) => s.vote(x));
  v = s.moveDone();
  assert.deepEqual([v.accept, v.pairDone, v.side], [true, false, 'right']);
  assert.equal(v.line, 'Now your left leg.');
  assert.equal(s.label(), 'Now: LEFT leg');
  assert.equal(s.dueLine(), 'Left leg.');
  // The same side again: rejected.
  v = voteMove(s, 'right', 3);
  assert.equal(v.accept, false);
  assert.equal(v.line, 'That was your right leg. Use your left leg now.');
  // Left leg (75 % of readings): the pair is done — the counted rep.
  ['left', 'left', 'left', 'right'].forEach((x) => s.vote(x));
  v = s.moveDone();
  assert.deepEqual([v.accept, v.pairDone, v.side], [true, true, 'left']);
  assert.equal(s.expected, 'right');
  assert.equal(s.againLine(), 'Right leg.');
  // Too few readings = unknown: given the benefit of the doubt.
  s.vote('left'); s.vote('right');
  v = s.moveDone();
  assert.deepEqual([v.accept, v.pairDone, v.side], [true, false, 'right']);
  s.reset(3);
  assert.deepEqual([s.expected, s.half], ['right', 0]);
});

test('2026-12 sides: block — every rep on one side, roll over; a rep counts on side two', () => {
  const s = dark.createSides(dark.PHASES.SIDELYING_ABD_RX.sides);
  s.reset(2);
  assert.equal(s.startLine(), 'Left leg on top first.');
  let v = voteMove(s, 'left');
  assert.deepEqual([v.accept, v.pairDone, v.switched], [true, false, false]);
  v = voteMove(s, 'left');
  assert.deepEqual([v.accept, v.pairDone, v.switched], [true, false, true]);
  assert.equal(v.line, 'Left side done. Roll over — right leg on top.');
  assert.equal(s.label(), 'Left 2/2 · Right 0/2');
  assert.equal(s.dueLine(), 'Right leg on top.');
  v = voteMove(s, 'left');                 // did not roll over
  assert.equal(v.accept, false);
  assert.equal(v.line, 'Roll onto your other side — right leg on top.');
  v = voteMove(s, 'right');
  assert.deepEqual([v.accept, v.pairDone], [true, true]);
  v = voteMove(s, 'right');
  assert.deepEqual([v.accept, v.pairDone], [true, true]);
  assert.equal(s.label(), 'Left 2/2 · Right 2/2');
});

test('2026-12 sides: alternating direction — left first; the side is said with the count', () => {
  const s = dark.createSides(dark.PHASES.PELVIC_ROT_RX.sides);
  s.reset(5);
  assert.equal(s.startLine(), 'Knees to the left first, then to the right.');
  let v = voteMove(s, 'right');
  assert.equal(v.accept, false);
  assert.equal(v.line, 'Alternate sides — go to the left now.');
  v = voteMove(s, 'left');
  assert.equal(v.line, 'Left. Now to the right.');
  assert.equal(s.dueLine(), 'To the right.');
  v = voteMove(s, 'left');                 // same side twice
  assert.equal(v.accept, false);
  assert.equal(v.line, 'Alternate sides — go to the right now.');
  v = voteMove(s, 'right');
  assert.equal(v.pairDone, true);
  assert.equal(s.pairLine(v.side, 1), 'Right — one.');
  assert.equal(s.againLine(), 'To the left.');
  assert.equal(s.label(), 'Next: LEFT');
});

test('2026-12 sides: each lower back unilateral coach declares and reads its side', () => {
  const want = {
    SLR_RX: ['alternate', 'right', 'leg'], KNEE_TO_CHEST_RX: ['alternate', 'right', 'knee'],
    SUPINE_ABD_RX: ['alternate', 'right', 'leg'], PRONE_HIP_EXT_RX: ['alternate', 'left', 'leg'],
    SIDELYING_ABD_RX: ['block', 'left', 'leg'], PELVIC_ROT_RX: ['alternate', 'left', 'direction'],
  };
  for (const [key, [mode, first, unit]] of Object.entries(want)) {
    const d = dark.PHASES[key];
    assert.deepEqual([d.sides.mode, d.sides.first, d.sides.unit], [mode, first, unit], key);
    assert.equal(typeof d.sideOf, 'function', key);
  }
  assert.equal(dark.PHASES.KNEE_TO_CHEST_RX.sides.releaseEndSecs, 10);

  // SLR: the leg whose foot is off the floor; feet down = no side yet.
  const hook = (workAnkle, workKnee) => {
    const lm = frame();
    lm[L.leftShoulder] = P(0.25, 0.70); lm[L.rightShoulder] = P(0.25, 0.71);
    lm[L.leftHip] = P(0.45, 0.70);      lm[L.rightHip] = P(0.45, 0.71);
    lm[L.leftKnee] = P(0.55, 0.58);     lm[L.leftAnkle] = P(0.62, 0.71);
    lm[L.rightKnee] = workKnee;         lm[L.rightAnkle] = workAnkle;
    return lm;
  };
  assert.equal(dark.PHASES.SLR_RX.sideOf(hook(P(0.64, 0.52), P(0.56, 0.60))), 'right');
  assert.equal(dark.PHASES.SLR_RX.sideOf(hook(P(0.72, 0.71), P(0.60, 0.71))), null);

  // Knee to chest: the drawn-in knee; legs flat = none.
  const drawn = frame();
  drawn[L.leftShoulder] = P(0.25, 0.70); drawn[L.rightShoulder] = P(0.25, 0.71);
  drawn[L.leftHip] = P(0.45, 0.70);      drawn[L.rightHip] = P(0.45, 0.71);
  drawn[L.leftKnee] = P(0.38, 0.58);     drawn[L.rightKnee] = P(0.60, 0.71);
  assert.equal(dark.PHASES.KNEE_TO_CHEST_RX.sideOf(drawn), 'left');
  const flat = frame();
  flat[L.leftShoulder] = P(0.25, 0.70); flat[L.rightShoulder] = P(0.25, 0.71);
  flat[L.leftHip] = P(0.45, 0.70);      flat[L.rightHip] = P(0.45, 0.71);
  flat[L.leftKnee] = P(0.60, 0.70);     flat[L.rightKnee] = P(0.60, 0.71);
  flat[L.leftAnkle] = P(0.75, 0.70);    flat[L.rightAnkle] = P(0.75, 0.71);
  assert.equal(dark.PHASES.KNEE_TO_CHEST_RX.sideOf(flat), null);

  // Prone hip extension: the lifted leg (left, ~14°); flat = none.
  const lifted = frame();
  lifted[L.leftShoulder] = P(0.25, 0.70); lifted[L.rightShoulder] = P(0.25, 0.71);
  lifted[L.leftHip] = P(0.45, 0.70);      lifted[L.rightHip] = P(0.45, 0.71);
  lifted[L.leftKnee] = P(0.595, 0.664);   lifted[L.rightKnee] = P(0.60, 0.71);
  lifted[L.leftAnkle] = P(0.74, 0.628);   lifted[L.rightAnkle] = P(0.75, 0.71);
  assert.equal(dark.PHASES.PRONE_HIP_EXT_RX.sideOf(lifted), 'left');
  assert.equal(dark.PHASES.PRONE_HIP_EXT_RX.sideOf(flat), null);

  // Side-lying: the top leg while it is lifted; stacked = none.
  const side = frame();
  side[L.leftShoulder] = P(0.30, 0.50); side[L.rightShoulder] = P(0.30, 0.50);
  side[L.leftAnkle] = P(0.75, 0.40);    side[L.rightAnkle] = P(0.75, 0.62);
  assert.equal(dark.PHASES.SIDELYING_ABD_RX.sideOf(side), 'left');
  side[L.leftAnkle] = P(0.75, 0.61);
  assert.equal(dark.PHASES.SIDELYING_ABD_RX.sideOf(side), null);

  // Supine abduction (camera at the feet): the ankle slid off the midline.
  const feet = frame();
  feet[L.leftHip] = P(0.45, 0.50);   feet[L.rightHip] = P(0.55, 0.50);
  feet[L.leftAnkle] = P(0.47, 0.90); feet[L.rightAnkle] = P(0.75, 0.90);
  assert.equal(dark.PHASES.SUPINE_ABD_RX.sideOf(feet), 'right');
  feet[L.rightAnkle] = P(0.53, 0.90);
  assert.equal(dark.PHASES.SUPINE_ABD_RX.sideOf(feet), null);
});

test('2026-12 PELVIC_ROT_RX side: knees rolled toward the camera are the near side', () => {
  // Supine side view (Pawan's demo framing). z: MediaPipe depth, smaller =
  // closer to the camera. Head at the image left = the RIGHT side is near.
  const pose = (kneeY, kneeZ, noseX = 0.15) => {
    const lm = frame();
    lm[L.nose] = P3(noseX, 0.68, 0);
    lm[L.leftShoulder] = P3(0.20, 0.70, 0); lm[L.rightShoulder] = P3(0.20, 0.71, 0);
    lm[L.leftHip] = P3(0.45, 0.70, 0);      lm[L.rightHip] = P3(0.45, 0.71, 0);
    lm[L.leftKnee] = P3(0.58, kneeY, kneeZ); lm[L.rightKnee] = P3(0.58, kneeY + 0.01, kneeZ);
    lm[L.leftAnkle] = P3(0.68, 0.71, 0);    lm[L.rightAnkle] = P3(0.68, 0.72, 0);
    return lm;
  };
  const sideOf = dark.PHASES.PELVIC_ROT_RX.sideOf;
  assert.equal(sideOf(pose(0.62, -0.10)), 'right');   // toward the camera
  assert.equal(sideOf(pose(0.62, +0.12)), 'left');    // away from it
  assert.equal(sideOf(pose(0.62, -0.10, 0.85)), 'left');   // filmed from his other side
  assert.equal(sideOf(pose(0.62, 0.01)), null);       // depth too small to call
  assert.equal(sideOf(pose(0.48, -0.10)), null);      // knees still up
});

test('2026-12 PELVIC_ROT_RX: a straightened knee cues "knees bent"; bent or rolled knees never do', () => {
  const obs = dark.FAULTS.PELVIC_ROT_RX;
  assert.equal(obs.calibrationExempt, true);
  const gs = { mode: 'USER_FOLLOWS', isHoldExercise: false, repCount: 0, partialRomReps: 0 };
  const legs = (lKnee, lAnkle) => {
    const lm = frame();
    lm[L.leftShoulder] = P3(0.20, 0.70, 0); lm[L.rightShoulder] = P3(0.20, 0.71, 0);
    lm[L.leftHip] = P3(0.45, 0.70, 0);      lm[L.rightHip] = P3(0.45, 0.71, 0);
    lm[L.leftKnee] = lKnee;                 lm[L.leftAnkle] = lAnkle;
    lm[L.rightKnee] = P3(0.58, 0.49, 0);    lm[L.rightAnkle] = P3(0.68, 0.72, 0);
    return lm;
  };
  const bent = legs(P3(0.58, 0.48, 0), P3(0.68, 0.71, 0));
  const straight = legs(P3(0.58, 0.705, 0), P3(0.72, 0.71, 0));
  // Knees rolled toward the camera: the DRAWN angle is ~180°, the 3D angle
  // is ~67° (still bent) — the reason a 2D check would false-alarm.
  const rolled = legs(P3(0.55, 0.70, -0.15), P3(0.65, 0.70, 0));
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, Array(10).fill(bent), gs), []);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, Array(10).fill(rolled), gs), []);
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, Array(10).fill(straight), gs), ['pelvic_knees_bent']);
  assert.deepEqual(obs.amberSegs().sort(), ['23-25', '25-23', '25-27', '27-25'].sort());
  // A single straight frame among bent ones is noise, not a fault.
  obs.resetSet(); obs._lastAt = {};
  assert.deepEqual(runFaults(obs, [bent, bent, straight, bent, bent, bent, bent, bent], gs), []);
});

test('2026-12 tempo: every lower back lift/slide phase names its tempo kind or word', () => {
  const ph = (key, name) => dark.PHASES[key].phases.find((p) => p.name === name);
  // SLR 'raise' matched no tempo bucket: the lift ran as a silent "Pause".
  assert.equal(ph('SLR_RX', 'raise').tempoKind, 'con');
  assert.equal(ph('SLR_RX', 'raise').tempoWord, 'Lift.');
  assert.equal(ph('SUPINE_ABD_RX', 'out').tempoKind, 'con');
  assert.equal(ph('SUPINE_ABD_RX', 'in').tempoKind, 'ecc');
  for (const key of ['PRONE_HIP_EXT_RX', 'SIDELYING_ABD_RX']) {
    assert.equal(ph(key, 'lift').tempoWord, 'Lift.', key);   // not the squat's "Push up."
  }
  assert.equal(dark.angle3(P3(0, 0, 0), P3(1, 0, 0), P3(2, 0, 0)), 180);
});

// [VYAYAM-DARK-TESTS-END]
