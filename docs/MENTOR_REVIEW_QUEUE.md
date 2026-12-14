# MENTOR REVIEW QUEUE — patient-facing clinical wording awaiting physio-mentor sign-off

Standing rule (CLAUDE.md): patient-facing clinical wording changes get flagged for
Pawan's physio mentor before shipping. Strings tagged **interim-live pending mentor**
are live in the product now (R6 demo) and must be reviewed at the next mentor session.
Remove a row once the mentor approves it (or replace the string and re-tag).

## R6-P2 — spoken exercise briefing, `commonMistake` lines (v1_exercise_execute.html)

| Exercise def | String | Tag |
|---|---|---|
| SQUAT | "Most common mistake: letting your knees drift past your toes. Sit your hips back and keep your knees behind your toes." | author: Pawan — live |
| SQUAT_PARTIAL | "Most common mistake: going deeper than feels comfortable. Only go as far down as you can without pain." | interim-live pending mentor |
| HINGE | "Most common mistake: bending the knees and turning it into a squat. Push your hips back and keep your knees only softly bent." | interim-live pending mentor |
| LUNGE | "Most common mistake: taking too short a step. Take a big step so your front knee stays over your foot." | interim-live pending mentor |
| SL_RDL | "Most common mistake: rushing and losing balance. Move slowly, and keep your standing foot pressed into the floor." | interim-live pending mentor |
| GLUTE_BRIDGE_SUPINE | "Most common mistake: pushing through your toes. Keep your heels down and drive through them as you lift." | interim-live pending mentor |

## R6-P2 — briefing frame lines

| Context | String | Tag |
|---|---|---|
| Briefing, tempo (has tempo) | "We'll go slowly down [for a slow {three…ten} count], hold, then push up." | interim-live pending mentor |
| Briefing, tempo (no tempo) | "Move at a steady, controlled pace." | interim-live pending mentor |
| Briefing, therapist note | "Your therapist adds: {note}." | interim-live pending mentor (frame only — note text is the therapist's own) |
| Briefing, close | "When you're ready, begin." | interim-live pending mentor |
| Set 2+ | "Set {n}. Same rhythm." | interim-live pending mentor |

## R6-P3 — movement-synced tempo phrases (tier flow; tempo never affects form color/score)

| Context | String | Tag |
|---|---|---|
| Eccentric 1s / 2s / 3s+ | "Down." / "Slowly down." / "Slowly… all the way down." | interim-live pending mentor |
| Hold (+60% elapsed if ≥2s) | "Hold." / "…good." | interim-live pending mentor |
| Concentric 1s / 2s / 3s+ | "Up." / "Push up." / "Slowly push up, squeeze." | interim-live pending mentor |
| Pause/top (if >0s) | "Reset." | interim-live pending mentor |
| Pace nudge (ecc <50% prescribed ×2 consecutive reps, once/set) | "Slower on the way down — control it." | interim-live pending mentor |

## R6-P4 — squat named-fault cues (coach_core.js CUES; amber-first, never red)

| Cue id | String | Tag |
|---|---|---|
| squat_knee_over_toe | "Knees drifting past your toes — sit your hips back." | author: Pawan — live |
| squat_heel_rise | "Keep your heels down. Weight through mid-foot." | interim-live pending mentor |
| squat_depth_gentle | "You can go a little deeper if it's comfortable." | interim-live pending mentor (comfort-conditional — never commands depth) |

## R6-HOTFIX — squat SAFETY fault cues (safety class: red allowed while cue live)

| Cue id | String | Tag |
|---|---|---|
| squat_too_deep | "Too deep — come up a little. Stay in your range." | author: Pawan — live |
| squat_asymmetry | "Uneven — you're loading one side more. Even out both knees." | author: Pawan — live |

---

# §2026-07 — Final-examination clinical wording queue (Agent A audit, 2026-07-10)

Items below are NOT live changes — they are existing strings (or policy
questions) the audit flagged. Each row cites the ledger id in
CODEBASE_HEALTH_2026-07.md where the file:line + proof lives.

## Wording rulings needed

| Ledger | Surface | Current string (verbatim) | Question / proposed |
|---|---|---|---|
| A3 | exercise_catalog.py:370 (renders on patient session pages) | "ACL injury-prevention drill — trains single-leg deceleration without knee valgus." | Is a prevention claim acceptable in patient copy? Proposed: "Trains single-leg deceleration and landing control without knee collapse." |
| A5 | session report mode chip | plyo camera sets labeled `camera (landing checks)` as of this cycle (label fix shipped) | Should Form% ALSO be suppressed for PLYO_* sets, or is the qualified label sufficient? |
| A6 | gap_fill heel_drop content (LATENT — dead keys) | "This will be painful or achy in the tendon — this is safe and therapeutic." · "Stopping when it aches — mild tendon ache during the exercise is normal and therapeutic." · "Heel drops are the gold standard treatment for Achilles tendinopathy…" | Alfredson-protocol framing vs the app's own pain-stop protocol; needs mentor rewrite. **Blocks ledger A8** (content-key fix) — approving these unblocks a one-line fix that lights up instructions/cues on all camera + library pages. |
| A7 | gap_fill:2186,2252 + exercise_content.py:143 (LATENT `language_*` fields) | "Tight ankles limit squat depth and increase injury risk." · "Tight adductors increase groin injury risk." · "Useful for patellar tendinopathy rehab…" | Batch-review all `language_*` strings before any surface ever renders them. |
| A10 | football_assessment_results.html:102 | "You need a Nordic hold of 4+ seconds and a Pogo score of 3+ before explosive jump training is safe for your tendons." | Proposed readiness wording: "…before your programme unlocks explosive jump training." |
| A11 | v1_warmup.html:195 | "Skipping warm-up increases injury risk. Recommended only if you've already warmed up separately." | Proposed: "Warming up prepares your joints and tendons for loading. Skip only if you've already warmed up separately." |
| A14 | v1_session_detail.html:39 | History card colors form_score<55 red | Does rule 7 (red = safety only) bind stats displays, or only live coaching? If yes → amber floor. |

## Policy rulings needed (Pawan + mentor)

| Ledger | Question |
|---|---|
| B-X1 | Managed-patient self-serve account deletion is now BLOCKED (fix shipped: therapist-managed patients are told to ask their therapist). Ruling needed on the permanent policy: PROTECT clinical records vs patient data-rights deletion (anonymize-not-delete?). Self-serve (non-managed) patients retain full delete. |
| A9 | Does locked decision 4 (PainEvent is the only pain source in REPORTS) bind the patient progress page + weekly therapist PDF too? Both currently average direct patient-entered ratings (SessionLogItem.pain / SessionLog.overall_pain) — real data, but a different source than PainEvent. If yes → rebuild both from PainEvent next cycle. |

## Phase-3 dark-coach cue strings (2026-07-10 build — DARK, not patient-visible until flag flip)

All new coach cue ids ship dark behind per-exercise catalog flags that remain
False. Strings follow the ≤8-words/no-fault-label/amber-first rules; none are
safety/red class. Review before any flag flips:

| Cue id | String |
|---|---|
| wall_sit_slide_down | "Slide down — thighs level with the floor" |
| wall_sit_heels | "Keep both heels on the floor" |
| plank_hips_sag | "Lift your hips — straight line" |
| plank_hips_pike | "Lower your hips — straight line" |
| side_plank_hip_drop | "Push your hip up" |
| balance_foot_down | "Lift your foot to restart the clock" |
| slr_knee_straight | "Keep that knee locked straight" |
| prone_hips_flat | "Keep your hips on the floor" |
| pelvis_still | "Keep your pelvis still" |
| press_even | "Press both arms up together" |
| row_sit_tall | "Sit tall — pull with your back" |

## Build step 1 - doctor referral words (2026-12, storage only, not patient-visible)

These labels exist only in the Django admin and in stored rows. No patient or
therapist page shows them yet. Review before build step 6 shows any of them:

| Where | Words |
|---|---|
| ReferralRecord.rule_id labels | "E-O1 not healthy", "E-O2 red flag", "E-O7 hold open" |
| ReferralRecord.urgency | "Urgent", "Routine" |
| ReferralRecord.state | "Open", "Seen", "Closed" |
| Doctor role name | "doctor" (a registered medical practitioner; registration number required) |

## Build step 2 - age refusal words (2026-12, patient and coach visible)

New error words. Review before release:

| Where | Words |
|---|---|
| Patient sign-up, blank or bad age | "Please enter your age in years." |
| Coach Add athlete, age under 18 | "Athletes must be 18 or older." |
| Coach Add athlete, blank, bad or over-100 age (fix 1) | "Please enter the athlete's age in years (18-100)." |
| Therapist invite or onboarding edit, blank, bad or over-100 age (fix 1) | "Please enter the patient's age in years (18-100)." |
| Therapist invite or onboarding edit, age under 18 (fix 1) | "Patients must be 18 or older." |
| Therapist Simulate accept, invite age missing or not 18-100 (fix 1) | "Patient not activated: the invite needs an age of 18-100." |

## Build step 3a - back-lane words (2026-12, patient and coach visible)

An injured user (therapist lane) or a user with a medical or unknown key
(doctor lane) gets no app plan. These words replace the plan. No diagnosis is
named. Source: strength_app/back_lane.py and the templates below. Review
before release:

| Where | Words |
|---|---|
| Therapist lane, published plan (stop_reason) | "Your therapist has set your plan. Please train only from your therapist's plan. The app will not add or change exercises." |
| Therapist lane, no published plan (stop_reason) | "You told us about an injury or pain. Please see a physiotherapist before you train. The app will not make a plan for you. When your therapist sets your plan, it will show here." |
| Doctor lane (stop_reason) | "You told us about a health condition. Please see a doctor before you train. The app will not make a plan for you." |
| v1_stopped.html and athlete_today.html link | "Open your therapist's plan" |
| coach_override.html, doctor lane | "This athlete reported a health condition. The app makes no plan. They need a doctor first." |
| coach_override.html, therapist lane | "This athlete reported an injury or pain. The app makes no plan. Only their therapist's published plan applies." |

The old swap note in v1_prescription_engine.py ("... swapped to a safer
alternative based on your screening.") can no longer show: a user with any
red-flag key never reaches it, and a user with none gets no swap.

Fix 1 adds no new words. The library exercise page, the pre-match stretch
pages, the onboarding camera test page and the result-save calls now show the
same three lane texts above (pages) or return them as the refusal message
(save calls) for a back-lane user.

Fix 2: v1_stopped.html footer for the doctor lane now reads "Please speak with your doctor." (was "Please speak with your physiotherapist or GP. Once cleared, you can resume your programme from the dashboard.", which the therapist lane and other stops keep). The pre-match stretch overview, cooldown, session-complete, post-session feedback and legacy gate-test pages show the same lane texts or send the user to the session page.

Fix 3 adds no new words. The football test battery, onboarding strength tests, asymmetry and onboarding complete pages show the same lane texts for a back-lane user; onboarding complete no longer shows "Your Starting Plan" to them.

## Build step 3b - therapist handoff words (2026-12, therapist visible)

A linked user who self-reports an injury key gets no app plan (step 3a). Their
treating therapist (latest active link) gets one alert in the therapist Alerts
inbox. Fix 1 (A s5_25): the alert names a body area only. It quotes no
onboarding answer and names no diagnosis, tissue or grade. Review before
release:

| Where | Words |
|---|---|
| Alert type label | "Injury reported: therapist plan needed" |
| Alert message | "Patient reported pain or an injury in the app: <body area(s)>. The app has stopped its own plan for them. Only a plan you publish will run." |
| Body areas (fixed map, every therapist key) | "knee", "lower back", "shoulder", "ankle", "wrist", "elbow" |
| Alerts inbox link | "Open Program Builder to publish their plan" |

## Build step 4 - youth field labels and youth-block words (2026-12, admin and stop page)

No under-18 user can sign up yet (18-100 only; guardian consent can never be
valid while E-G4 is off). Adults see no youth question. The field labels below
show only in the admin (read-only). The youth-block text shows only if a stored
age is missing or outside 18-100. It stops training and names no doctor.
Review before release:

| Where | Words |
|---|---|
| Admin, PatientProfile.age_band | "Unknown", "Y1 (unsigned)", "Y2 (unsigned)", "Y3 (unsigned)" |
| Admin, PatientProfile.growth_stage | "Unknown", "Pre-PHV (unsigned)", "Circa-PHV (unsigned)", "Post-PHV (unsigned)" |
| Admin fieldset title | "Youth (unsigned, read-only)" |
| Youth block (stop_reason, strength_app/youth.py) | "Your plan needs a valid adult age (18 to 100). The app will not make a plan until your profile has one." |

## Build step 5 - safety arbiter stop words (2026-12, athlete visible)

One safety arbiter (strength_app/safety_arbiter.py) decides red > hold > back >
amber > green on every plan path. Red, hold and back show no exercises. The
hold text was "Your training is paused. Please check with your therapist.",
which is wrong for a doctor or heart hold (only a doctor clears a heart flag),
so it now names no owner. No diagnosis or body tissue is named (A s5_25).
Review before release:

| Where | Words |
|---|---|
| Medical hold (stop_reason, rtp/config.py ATHLETE_HOLD_TEXT; also the RTP status card) | "Your training is paused. Please check with the doctor or therapist treating you before you train again." |
| Fail closed: arbiter error or missing / malformed profile (stop_reason) | "The app cannot check your safety details right now, so it will not show a plan. Please try again later." |
| Youth block (stop_reason; see step 4) | "Your plan needs a valid adult age (18 to 100). The app will not make a plan until your profile has one." |

The absolute-stop text is unchanged (the user's own red-flag answers, or
"Absolute stop flag is set. Please consult your clinician."). The back-lane
texts are the step 3a texts above. Pages guarded by stop_response (library,
stretch, football tests, onboarding tests, saves) now also show the red and
hold texts.

## Build step 5 fix 1 - lane-true therapist alert and youth referral line (2026-12)

The therapist alert now follows the safety arbiter's lane. Back lane keeps the
step 3b alert. Hold lane gets the alert below. Any red lane (age stop, doctor
lane, absolute stop, error) gets no alert. A stored under-18 user with a
self-reported injury key sees the youth block plus the referral line below
(A s1_21); nothing is stored. Body area only; no diagnosis, tissue or hold
reason (A s5_25). Review before release:

| Where | Words |
|---|---|
| Therapist alert, hold lane | "Patient reported pain or an injury in the app: <body area(s)>. Their training is paused by a hold. A plan you publish will not run until the hold is cleared." |
| Youth block + injury key (stop_reason, after the youth text) | "You told us about an injury or pain. Please see a registered physiotherapist or doctor before you train." |

## Build step 6a - red hold record, no self-clear, doctor stop text (2026-12)

An absolute-stop answer now opens a red hold that an untick cannot close. The
athlete never sees the stored option labels (they can name a diagnosis), only
the doctor text below. Therapist texts name no answer, key, diagnosis or body
part (A s5_25). Review before release:

| Where | Words |
|---|---|
| Absolute stop or red hold (stop_reason, safety_arbiter.py ABSOLUTE_STOP_DEFAULT; also the onboarding stop card) | "One of your answers means you need to see a doctor before you train. The app will not show a plan for now." |
| Onboarding stop card heading and line (non-urgent) | "Please See a Doctor First" / "Please see a doctor before you start training." |
| Onboarding stop card footer | "This is for your safety. Training stays paused - your data is saved." |
| Onboarding change-answer box | "You are changing a safety answer" / "You earlier gave an answer that means you need to see a doctor before training. Changing it is recorded, and your coach or therapist (if you have one) will be told. Training stays paused after this change." / "I understand. Please record my changed answer." |
| Therapist alert and link note after an untick | "Patient unticked an absolute-stop answer (self-service). Training stays paused and the red hold stays open. Review the audit trail." |
| Therapist hold notice, red hold (rtp/notify.py, RTP on) | "Training paused for <name>. A safety answer needs a doctor first." |

Not changed here: the onboarding question labels themselves (the athlete
reads them to answer). UNRESOLVED -- HUMAN REVIEW: whether those question
labels may keep diagnosis words such as "cancer" or "epilepsy".

## Build step 6a fix 1 - doctor-lane red flags hold; red stop footer (2026-12)

A doctor-lane red-flag answer now opens the same red hold as an absolute stop, so an untick cannot clear it. The stopped page footer follows the safety arbiter's lane. A red lane (absolute stop, red hold, doctor lane, youth block, fail closed) shows the doctor line only, with no clearance or resume promise (E-C14, E-C23). Other lanes keep their text. No diagnosis or body tissue is named (A s5_25). Review before release:

| Where | Words |
|---|---|
| Stopped page footer, red lane (v1_stopped.html) | "Please speak with your doctor." |

## Build step 6b - pre-session red-trigger check (2026-12)

Before every session start an adult answers these yes/no questions (rules E-F2, E-F3, E-F4, A s4_02, s4_03, s4_04, s4_06). Any yes opens a red hold the app cannot lift and shows the 6a doctor text. Each question names a body area and what the athlete feels; no diagnosis or tissue word (A s5_25). The emergency line ships only after the mentor OKs it. Review before release:

| Where | Words |
|---|---|
| Pre-session page heading and intro | "Before You Train" / "Please answer each question for how you feel today." |
| Pre-session page, missing answer | "Please answer yes or no to every question." |
| Pre-session question, E-F2 | "Do you have pain in one spot on your body that hurts when you walk or stand, when you rest, or at night?" |
| Pre-session question, E-F3 | "Does it hurt when you hop, or when you rise up onto your toes?" |
| Pre-session question, E-F4 | "Do you have pain at the front of your shin, on the top of your foot on the inner side, or on the outer edge of your foot near the middle?" |
| Pre-session question, s4_02 | "Since a knock to your head, neck or body, did you black out or have a fit, or do you have neck pain, a neck that is sore to touch, or weakness, tingling or numbness in your arms or legs?" |
| Pre-session question, s4_03 | "Since a knock to your head or a hard jolt to your neck, do you have a headache, feel dizzy or confused, or feel "not right"?" |
| Pre-session question, s4_04 | "Since a knock to your head, has a headache got worse, have you been sick (vomited), do you feel more confused or hard to wake, or do you have new weakness, numbness or a fit?" |
| Pre-session question, s4_06 | "After exercise in hot or humid weather, do you now feel very tired, dizzy or sick, or have a headache or cramps?" |
| Stop page right after a yes to s4_02 or s4_04 (emergency now, rules_A routing), shown first | "Get emergency help now. Call 112 for an ambulance." (s4_02 adds "Stay still. Do not move."; fix 1: words from the rules' routing fields only) |
| JSON refusal, no check yet | "Please answer the safety questions first." |

UNRESOLVED -- HUMAN REVIEW: how long a follow-up after a head knock is asked (s4_04 "last days"); whether 112 is the right number for every club location.

## Build step 7 - heart screening, doctor-only heart holds (2026-12; fix 1)

The pre-session check and the onboarding health screen ask these heart questions (rules E-H1 to E-H6, E-A5, A s4_10). Fix 1: each rule's questions ask every item in its trigger with no added limit; a rule may have several questions. A yes opens a kind=heart hold that no one can release in the app (E-C14 UNRESOLVED), then a doctor referral or an audited denial. A question may use a condition word its own trigger names (asthma; heart muscle disease for cardiomyopathy), because the athlete reports a condition they know. What the app says when it refers (hold note, referral, therapist alert, stop page) names no diagnosis or tissue (A s5_25). No heart rule shows an emergency line (s4_01 is parked: observer-only). Review before release:

| Where | Words |
|---|---|
| Onboarding section heading | "Heart and breathing check" |
| Heart question, E-H1 (pre-session check and onboarding) | "When you exercise, have you ever fainted, or had chest pain or unusual breathlessness?" |
| Heart question, E-H1 (pre-session check and onboarding) | "Have you ever fainted without knowing why?" |
| Heart question, E-H1 (pre-session check and onboarding) | "Do you ever feel your heart racing, pounding or skipping, at any time?" |
| Heart question, E-H1 (pre-session check and onboarding) | "Has a parent, brother, sister or child of yours died suddenly before age 50?" |
| Heart question, E-H1 (pre-session check and onboarding) | "Have you, or anyone in your family, been told of a heart problem that runs in families?" |
| Heart question, E-H2 (pre-session check and onboarding) | "Have you fainted or passed out during exercise?" |
| Heart question, E-H3 (pre-session check and onboarding) | "Have you fainted or passed out just after exercise?" |
| Heart question, E-H4 (pre-session check and onboarding) | "During or after a session, have you had new chest discomfort, felt faint or nearly fainted, had a racing or skipping heartbeat, or been unusually short of breath?" |
| Heart question, E-H5 (pre-session check and onboarding) | "Do you have a fever, or a chest infection, today?" |
| Heart question, E-H6 (pre-session check and onboarding) | "Has anyone in your family died suddenly?" |
| Heart question, E-H6 (pre-session check and onboarding) | "Has anyone in your family been told they have a heart muscle disease (cardiomyopathy)?" |
| Heart question, E-H6 (pre-session check and onboarding) | "Have you been told you have a heart muscle disease (cardiomyopathy)?" |
| Heart question, E-A5 (pre-session check and onboarding) | "Do you have asthma, or a heart or lung condition?" |
| Heart question, s4_10 (pre-session check and onboarding) | "Since a recent infection or illness, do you get chest pain, breathlessness, a pounding or racing heartbeat, or feel faint, at rest or when you exercise?" |

UNRESOLVED -- HUMAN REVIEW: the E-H6 "young" age limit (asked of every adult); the s4_10 "recent" infection window; referral urgency for E-H rules (routine; the rules set none).

## Build step 8 - therapist return lane (2026-12)

The return lane follows only the published plan of the treating therapist. The app never sets a stage, passes a gate or releases an athlete. These words are shown or sent (A s4_17, s5_24, s5_26). Body area only, no diagnosis or tissue (A s5_25), and no clearance wording. Review before release:

| Where | Words |
|---|---|
| Athlete, therapist plan page, after all criteria are logged met (s5_24's own words) | "Results sent to your clinician." |
| Treating therapist notice, all criteria met (s4_17 / s5_24) | "Return results for <name> (<body area>): every criterion you entered is logged as met. The criteria log, time since injury and pain history are in the app. The stage is unchanged." |
| Treating therapist notice, no criteria at a set stage (s5_26) | "Return criteria needed for <name> (<body area>): the plan is at a stage you set and no criteria are entered for this area." |
| Athlete, stop page footer, hold or back lane when no results are sent (step 8 fix 1, A s5_24; replaces "Please speak with your physiotherapist or GP. Once cleared, you can resume your programme from the dashboard." on these lanes) | "Your therapist decides the next step." |
| Athlete, stop page footer, hold or back lane after results are sent (step 8 fix 1, s5_24's own words) | "Results sent to your clinician." |

No screen yet lets a therapist enter return criteria or a release (service functions only, owner ruling 2026-12-06).
## Build step 9 - air quality (E-A1 to E-A6)

Sign-off: the sports physician AND the product owner both sign E-A1 to E-A6 (round6_review #5; signoff_pack.md:58 and :169). The step 9 PR stays unmerged until both sign.

The athlete enters an optional CPCB AQI with its date and source on the pre-session check. A reading counts only on the day it is entered and only when it is dated that day. Red AQI stops outdoor work only (training location outdoor or mixed, and the pitch tests: 20 m sprint and 505 change of direction). It is not a red-flag stop: no doctor text, no referral, no hold. Review before release:

| Where | Words shown | Rule and its action text (rules_E.yaml) |
|---|---|---|
| Session page note, outdoor or mixed athlete, AQI 101-200; pitch test page | "Air quality today: AQI <n>. Shorten or ease prolonged outdoor work, or move hard work indoors." | E-A2: "amber ease load: shorten or ease prolonged outdoor work, or move hard work indoors" |
| Stop page, outdoor or mixed athlete or pitch test, AQI 201-300 | "Air quality today: AQI <n>. No outdoor training today. Use an indoor session or rest." | E-A3: "red stop, no referral: no outdoor training today; use an indoor session or rest" |
| Stop page, outdoor or mixed athlete or pitch test, AQI 301-500 | "Air quality today: AQI <n>. No outdoor training. Avoid mornings and late evenings most." | E-A4: "red stop, no referral: no outdoor training; avoid mornings and late evenings most" |
| Session page note, outdoor or mixed athlete, and pitch test page, no reading for today | "No air quality reading for today. You can add today's CPCB AQI on the safety check." | None. The rules are silent on missing or old readings (round6_review #2): no AQI action, only this note. |
| Pre-session check, the AQI box | "Air quality today (optional)", "CPCB AQI (0-500)", "Date of the reading", "Where the reading is from" | Input for E-A1 to E-A4. |
| Pre-session check, bad AQI entry | "Air quality: enter a whole number from 0 to 500, its date and its source, or leave all three empty." | Input check. |

AQI 0-100 (E-A1: "green progress: train as planned") shows nothing. E-A6 ("red stop, no referral: keep the AQI rule; a mask does not change the lane"): there is no mask input, so nothing can override a red AQI day; it shows no words. E-A5 is unchanged from step 7 (its heart question is listed above). Step 9 fix 1: the same AQI stop words also show on the cool-down, exercise library, pre-match stretch and session-complete pages, and on the post-session feedback page when no exercise result was saved before the red reading (then nothing is recorded). Results the athlete saved earlier the same day, before the red reading, are recorded with their pain reports; results from another day or another athlete are not (fix 2). On an AQI stop page the step 6a line "Your safety is our priority. Based on your reported symptoms, ..." and the footer line are not shown.
## Build step 12 - supplement and anti-doping guardrails (E-S1, E-S2, E-S3, E-S7, E-S8)

Sign-off: a sports dietitian and Pawan's physio mentor sign these words before merge (signoff_pack.md:172). E-S4 and E-S6 are off. E-S5 is held until signed and cannot be reached (the supplement pages refuse under-18 profiles; no guardian notice is built). A supplement log never changes training: no load change, no lane, no hold, no referral record (conflicts_E.md E-C20, E-GAP-19). Referral is text only.

| Where | Words shown | Rule and its action text (rules_E.yaml) |
|---|---|---|
| Supplements page, after any log | "Strict liability: you are responsible for any banned substance found in your body, even if it came from a supplement. Please ask a doctor or a sports dietitian to review any supplement you use." | E-S1: "amber ease load: show strict-liability notice and suggest doctor or sports-dietitian review" |
| Supplements page, after a pre-workout, weight-loss or muscle-building log | "We advise against pre-workout, weight-loss and muscle-building products. Please talk to a doctor or a sports dietitian about this product. Your training does not stop." | E-S2: "amber ease load: advise against use and refer to a doctor or sports dietitian; do not stop training" |
| Supplements page, after an adult's log | "If you choose to use a supplement, use only products that an independent third party has audited. No supplement is fully safe." | E-S3: "amber ease load: point only to third-party-audited products and state none is fully safe" |
| Banned-list page | "For the banned list, use the live official pages:" then two links, "WADA Prohibited List" (https://www.wada-ama.org/en/prohibited-list) and "NADA India" (https://nadaindia.yas.gov.in/) | E-S7: "amber ease load: link the live WADA list and official NADA India at nadaindia.yas.gov.in only; never store a copied list and never link nadaindia.org" (URLs from oncall_report.md:130-131) |
| Dose page | "The app gives no supplement dose. Please ask a sports dietitian." | E-S8: "amber ease load: give no dose and refer to a sports dietitian" |
| Page and form labels | "Supplements", "Log a supplement", "What kind of product is it?", "Pre-workout", "Weight-loss", "Muscle-building", "Something else", "Log it", "Logged.", "See the banned list", "Ask about a dose", "Back to supplements"; nutrition page button "Supplements" | Input and navigation for E-S1, E-S2, E-S7, E-S8. |

The rules' "amber ease load" label is not applied to training (E-C20 and E-GAP-19 say no load change and no stop). No test scheme, brand or product is named (E-S3; E-S4 is off). No dose, amount or unit appears anywhere.
## Build step 11 - heat notices (E-E1, E-E4, E-E5) and the A s4_07 heat-policy gate

Sign-off (signoff_pack.md): the named club sports physician and Pawan's physio mentor sign these words before merge (row 11, line 171; the mentor signs all heat wording, line 44). The sports physician also approves E-E1 to E-E8 (line 58) and owns the club heat policy (line 59). The policy ships empty, so A s4_07 holds for every outdoor athlete: the app makes no increase and keeps every ease; the session is never stopped. No number is set anywhere (no temperature, heat band, fluid volume, load cut or time limit). E-E2 and E-E6 (behind an approved s4_07 policy), E-E7 (under-18) and E-E8 (covered by A s4_05 / E14) are never shown; E-E3 is off.

| Where | Words shown | Rule and its action text |
|---|---|---|
| Pre-session check, heat box | "Heat today (optional)", "IMD heat alert for your district today" ("No IMD heat alert", "Heat wave", "Severe heat wave"), "Are you new to training in hot weather?" ("Yes", "No"), "Heat-stress level (WBGT), if you have one", "How was it found?" ("Measured with a WBGT device", "Phone or app estimate") | Input for E-E1, E-E4, E-E5 and A s4_07 |
| Pre-session check, bad heat entry | "Heat: choose an IMD alert, and give the WBGT with how it was found, or leave the WBGT empty." | Input check |
| Session page, outdoor athlete, IMD alert entered | "IMD heat alert you entered for today: <Heat wave / Severe heat wave>." | E-E1: "green progress: show the official alert only; do not invent a training change" |
| Session page, outdoor athlete, WBGT entered | "Heat-stress level (WBGT) you entered: <value> (estimated)." or "(measured)." only when the athlete chose "Measured with a WBGT device" | E-E4: "amber ease load: label it estimated and never treat it as measured" |
| Session page, outdoor athlete, an IMD alert or "new to heat" = yes | "Heat adaptation: your body takes time to adapt to training in heat. The app does not change your plan for this." | E-E5: "amber ease load: show a heat-adaptation notice; set no automatic load cut" |
| Session page, outdoor athlete, no heat-stress level today | "Heat check: no heat-stress level is entered for today. The app will not make your training harder today. You can add it on the safety check." | A s4_07: "ask for more data"; "A Tier 0 safety-data gate blocks modifiers and progression in its affected scope." |
| Session page, outdoor athlete, a level with no club policy step | "Heat check: there is no approved club heat policy step for the level you entered. The app will not make your training harder today." | A s4_07 (same) |

Indoor athletes see none of these. On a red-AQI day an outdoor athlete gets the step 9 AQI stop instead.