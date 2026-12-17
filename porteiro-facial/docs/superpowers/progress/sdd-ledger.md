# SDD ledger — plan: /home/user/superpowers/porteiro-facial/docs/superpowers/plans/2026-12-17-porteiro-facial.md

Spec: /home/user/superpowers/porteiro-facial/docs/specs/2026-12-17-reconhecimento-facial-porteiro-design.md
Branch: claude/busy-hopper-el3vui (not main). Project root: porteiro-facial/

## Pre-flight scan
| Rows | Produces / consumes | Finding |
|---|---|---|
| T1↔T2 | Tuning.absence_s/arrival_valid_s/max_scan_gap_s/scan_interface | consistent; scan_interface "" = auto (plan edited) |
| T1↔T4/5/9 | Tuning, Resident, Config | consistent |
| T2↔T4 | PresenceTracker.has_recent_arrival/consume_arrival | consistent |
| T3↔T9 | Face, Gallery.match, face_quality_ok, FrameVoter | consistent; App builds FrameVoter itself from Tuning (ruling R3) |
| T4↔T5 | decision.py shared, tokens t1.. | consistent |
| T4↔T7 | ButtonPressed | consistent |
| T4↔T8 | Log fields incl. jpeg | consistent |
| T6↔T9 | HikvisionClient.open_door / DoorError / is_doorbell | consistent |
| T1 self | tests vs code | ok |
| T2 self | seed rule vs spec "erro para não abrir" | DEFECT: phone napping at seed → false arrival 20 s later. Fixed in plan (R1) |
| T3 self | ok |
| T4 self | ok (cooldown 30 s → recognition at 740 not in cooldown) |
| T5 self | ok |
| T6 self | ok |
| T7 self | ok |
| T8 self | ok |
| T9 self | cv2 needed for imencode in tests; insightface not installable here (R2) |
| T10 self | plutil absent on Linux; plistlib fallback given | ok |

## Rulings
- R1: Seeding sets last_seen for every tracked MAC, seen or not; plan Task 2 edited — spec says err toward not opening — cost if wrong: a phone truly away at service start needs a full absence before it can trigger (≤10 min after a restart).
- R2: In this Linux container install numpy, requests, opencv-python-headless, pytest, responses only; engine.py imports insightface lazily inside FaceEngine so tests run without it — real engine verified only on the Mac — cost: engine bugs found later on hardware.
- R3: App constructs FrameVoter from Tuning internally — plan omitted it from the constructor — cost: trivial.
- R4: pyproject onnxruntime requirement: `onnxruntime<=1.23.2; sys_platform == "darwin" and platform_machine == "x86_64"` plus `onnxruntime; not (that)`; pip falls back to 1.19.2 on macOS 11–12 by itself — user's macOS version still unknown; only ≤10.15 would break — cost: install failure on Catalina or older.
- R5: Decider ignores Recognized names not in residents (logs "nome_desconhecido_na_galeria") — gallery folder/config mismatch must not open — cost: none.

## Tasks
Task 1: complete (commits 8f89067..40b0a3e, review clean). Deferred minors: raw TypeError/AttributeError on malformed TOML shapes, doorbell_event_types not type-checked, no tuning range checks, mixed MAC separators accepted.
Task 2: complete (commits 40b0a3e..2ee27fe, review clean). Deferred minors: gap-boundary test, route re-run per scan (Task 9 must budget scan time).
Task 3: review approved; follow-up hardening requested from implementer (NaN guard, NFC names) — minors 3-6 deferred (atomic save, heic hint, test gaps, enrollment quality).
Task 3 fix round 1 (3392d69): re-review partial — non-finite second-score bypass. Fix round 2 (dca7863): any non-finite per-person score → unknown.
Ruling: controller verified round-2 diff (6 lines) and suite (55 passed) directly instead of another re-review — trivially checkable — cost if wrong: final review catches it.
Task 3: complete (commits 2ee27fe..dca7863, review clean)
Task 4: complete (commits dca7863..2589ae9, review clean; named safety risk checked: no open path without face+own unconsumed arrival).
Ruling: Task 4 minors folded into Task 5 dispatch (same file): fix test_open_clears_pending, remove dead line, drop pending when arrival consumed in cooldown, log chegada_durante_espera only when arrival consumed, OpenFailed clears last_open (spec: cooldown "after any opening"; failed open is not an opening) — cost if wrong: minor alert noise.
Task 5: complete (commits 2589ae9..7309682, review clean; risks a/b checked clean). Deferred minors: token dict never pruned; literal MAC in one test; constant placement.
Ruling: Task 5 minor 1 (OpenFailed may erase a later button opening) handled in Task 9: App serializes all decider calls AND the door command they trigger under one lock, so OpenFailed is always fed back before any other event — cost if wrong: lost cooldown/doorbell suppression only, never an unauthorized open.
Task 6: complete (commits 7309682..35f3eaa, review clean; open_door fail-closed verified).
Carry to Task 9: alert-stream loop catches (DoorError, requests.RequestException) and reconnects with backoff; give alert_stream its own HikvisionClient/session separate from open_door; read-timeout watchdog deferred (minor).
Task 7: complete (commits 35f3eaa..1065e84, review clean). Deferred minors: self-referential keyboard assert; leak test only for ConnectionError; non-list result.
Carry to Task 9: logging setup sets urllib3 logger to WARNING (token in URL); Telegram poll loop backs off on empty/failed polls.
Task 8 fix round 1 (ee6f8da): re-review approved.
Task 8: complete (commits 1065e84..ee6f8da, review clean). Deferred to final fix wave: rollback on failed insert; orphan photos (partial write / unparseable row) — proposed fix: purge also deletes day folders fotos/YYYY-MM-DD older than cutoff regardless of rows.
Task 9: IN PROGRESS — implementer stopped by user mid-task. Partial files committed as WIP (unreviewed). BASE for Task 9 review = ee6f8da. Resume: re-dispatch Task 9 implementer with the same dispatch, telling it to continue from the WIP files.
