# Porteiro Facial Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Python service on the household Mac mini (older Intel model, macOS) that watches the Hikvision DS-KB8112-IM video, auto-opens the door for 3 residents when their face matches **and** their phone just arrived on the home Wi-Fi, and sends Telegram alerts (with an "Abrir" button) for everything else.

**Architecture:** Hardware adapters (camera, face engine, Hikvision ISAPI, arp-scan, Telegram) are thin and sit behind small interfaces. All decisions (frame voting, phone-arrival tracking, open/notify rules, buttons, cooldowns) live in pure modules that take `now: float` as an argument and are tested without hardware. `app.py` wires them together with a few threads; `__main__.py` exposes CLI commands.

**Tech Stack:** Python 3.12 (Homebrew `python@3.12`), numpy, opencv-python-headless, insightface + onnxruntime (`buffalo_s` model pack; Intel macOS wheels of onnxruntime stop at 1.23.2, which needs macOS ≥ 13 — pin `onnxruntime<=1.23.2`, or `<=1.19.2` on macOS 11–12; `insightface` builds from source, so Xcode Command Line Tools are required), requests, SQLite (stdlib), tomllib (stdlib), arp-scan (Homebrew), launchd. Dev: pytest, responses.

**Spec:** `docs/specs/2026-12-17-reconhecimento-facial-porteiro-design.md`

All paths below are relative to the project root `porteiro-facial/`. Run all commands from there. Target machine: the household Mac mini (older Intel x86_64, macOS); code must not assume Linux.

## Global Constraints

- Never open the door "by default": any error, timeout or missing data → do not open; notify only when the failure blocks an opening.
- Unknown face never auto-opens.
- Auto-open requires: face of X recognized (majority of window, above threshold, unambiguous) **and** X's phone in "recent arrival": unseen ≥ 600 s, back on the network < 120 s ago, not yet used.
- Each arrival opens the door at most once.
- Wait up to 20 s for the phone while the face keeps being recognized.
- Cooldown after any opening: 30 s. "Abrir" button valid for 120 s and single-use. Only the residents' Telegram IDs may use it; other clicks are ignored and logged.
- Event photos kept 30 days, then deleted. No face data or video leaves the Mac mini except the photos attached to Telegram alerts.
- All durations use `time.monotonic()` values passed in as `now`; wall clock is used only for log timestamps and photo retention (the clock can jump after boot or NTP sync).
- Telegram or internet failures must never stop door opening for residents, and must never crash the service.
- User-facing text is Brazilian Portuguese, exactly as written in this plan.
- Config file holds secrets: refuse to start if it is readable by group/others (`mode & 0o077 != 0`).

## Review Focus

1. **Service restart / Mac reboot** — phones already at home must not become "recent arrival" on the first scan after start. (Task 2: `test_first_scan_seeds_without_arrival`)
2. **arp-scan outage** — if scans fail for minutes, a phone that was home the whole time must not look like it just arrived. (Task 2: `test_scan_gap_reseeds`)
3. **Door command fails** (timeout, 401) — no retry storm, arrival is consumed, residents get "Não consegui abrir…" with a fresh button. (Task 4: `test_open_failure_notifies_with_button`)
4. **Two residents press the same "Abrir"** (or one presses twice) — door opens once; the second gets a reply. (Task 5: `test_button_single_use`)
5. **Unknown person standing at the door for minutes** — one alert, not one per second; a new visit after 60 s of quiet alerts again. (Task 5: `test_unknown_dedupe`)

---

## File Structure

```
porteiro-facial/
  pyproject.toml
  config.example.toml
  README.md                     # pt-BR install + usage (Task 10)
  docs/runbook-testes-porta.md  # manual door test script (Task 10)
  deploy/com.porteiro.facial.plist  # launchd daemon (Task 10)
  deploy/sudoers-porteiro           # lets the service run arp-scan (Task 10)
  deploy/install.sh             # (Task 10)
  porteiro/
    __init__.py
    __main__.py      # CLI (Task 9)
    config.py        # TOML → dataclasses + validation (Task 1)
    presence.py      # PresenceTracker + arp-scan parsing (Task 2)
    gallery.py       # resident embeddings + matching (Task 3)
    voting.py        # face quality filter + FrameVoter (Task 3)
    decision.py      # events, actions, Decider (Tasks 4–5)
    hikvision.py     # ISAPI open door, alert stream, RTSP URL (Task 6)
    telegram.py      # TelegramClient (Task 7)
    eventlog.py      # SQLite log + photo retention (Task 8)
    engine.py        # insightface wrapper (Task 9)
    camera.py        # RTSP FrameSource thread (Task 9)
    app.py           # wiring, threads, health (Task 9)
  tests/
    test_config.py  test_presence.py  test_gallery.py  test_voting.py
    test_decision_open.py  test_decision_alerts.py  test_hikvision.py
    test_telegram.py  test_eventlog.py  test_app.py
```

---

### Task 1: Project skeleton and config

**Files:**
- Create: `pyproject.toml`, `config.example.toml`, `porteiro/__init__.py`, `porteiro/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Resident(name: str, mac: str, telegram_id: int)` frozen dataclass; `mac` normalized to lowercase `aa:bb:cc:dd:ee:ff`.
  - `DeviceConfig(host: str, user: str, password: str, door_id: int = 1, rtsp_channel: int = 102, doorbell_event_types: list[str] = [])`
  - `Tuning` dataclass with these fields and defaults: `threshold=0.50, margin=0.05, window=5, min_votes=3, min_face_px=60, min_det_score=0.6, max_yaw_ratio=0.35, absence_s=600, arrival_valid_s=120, phone_wait_s=20, scan_interval_s=20, fast_scan_interval_s=3, max_scan_gap_s=90, cooldown_s=30, button_ttl_s=120, unknown_quiet_s=60, doorbell_wait_s=5, video_alert_after_s=300, retention_days=30, scan_interface=""` (empty = auto: the `interface:` line of `route -n get default`)
  - `Config(device: DeviceConfig, telegram_token: str, residents: list[Resident], tuning: Tuning, data_dir: Path)`
  - `load_config(path: Path) -> Config`; raises `ConfigError(str)` (message in pt-BR).

TOML layout (`config.example.toml`), Portuguese keys mapped to the fields above in order: `[porteiro] host usuario senha porta canal_rtsp tipos_evento_campainha`, `[telegram] token`, `[[moradores]] nome mac telegram_id`, `[ajustes] limiar margem janela_quadros votos_minimos rosto_min_px deteccao_min desvio_max ausencia_min_s chegada_valida_s espera_celular_s intervalo_varredura_s varredura_rapida_s lacuna_max_varredura_s espera_apos_abrir_s validade_botao_s silencio_desconhecido_s espera_campainha_s alerta_video_s retencao_dias interface_varredura`, top-level `pasta_dados` (default `"/usr/local/var/porteiro"`). `[ajustes]` and each of its keys are optional.

- [ ] **Step 1: Write `pyproject.toml`** — package `porteiro`, `requires-python = ">=3.11"`, deps `numpy, opencv-python-headless, insightface, onnxruntime, requests`; optional `dev = ["pytest", "responses"]`. Create a venv and `pip install -e '.[dev]'` (on a dev machine without the face libs, `pip install numpy requests pytest responses` is enough for every test except Task 9's engine).

- [ ] **Step 2: Write the failing tests**

```python
def test_loads_example(tmp_path):        # copy config.example.toml, chmod 600
    cfg = load_config(p)
    assert cfg.device.door_id == 1 and cfg.device.rtsp_channel == 102
    assert len(cfg.residents) == 3
    assert cfg.tuning.absence_s == 600 and cfg.tuning.arrival_valid_s == 120

def test_mac_normalized(tmp_path):       # mac = "AA-BB-CC-DD-EE-01"
    assert cfg.residents[0].mac == "aa:bb:cc:dd:ee:01"

def test_rejects_world_readable(tmp_path):   # chmod 644
    with pytest.raises(ConfigError, match="permiss"): load_config(p)

def test_rejects_duplicate_mac(tmp_path):
    with pytest.raises(ConfigError, match="MAC repetido"): ...

def test_rejects_bad_mac(tmp_path):      # mac = "zz:..."
    with pytest.raises(ConfigError, match="MAC inválido"): ...

def test_rejects_no_residents(tmp_path):
    with pytest.raises(ConfigError, match="morador"): ...
```

- [ ] **Step 3: Run** `pytest tests/test_config.py -v` → FAIL (module missing).
- [ ] **Step 4: Implement `config.py`** and `config.example.toml` (3 example residents, placeholder secrets, comment on each `[ajustes]` key in pt-BR).
- [ ] **Step 5: Run** `pytest tests/test_config.py -v` → PASS.
- [ ] **Step 6: Commit** `git add -- pyproject.toml config.example.toml porteiro tests && git commit -m "config loading and validation"`

---

### Task 2: Phone presence tracking

**Files:**
- Create: `porteiro/presence.py`
- Test: `tests/test_presence.py`

**Interfaces:**
- Consumes: `Tuning.absence_s`, `arrival_valid_s`, `max_scan_gap_s`, `scan_interface`.
- Produces:
  - `class PresenceTracker(macs: Iterable[str], absence_s: float, arrival_valid_s: float, max_scan_gap_s: float)`
    - `observe(seen: set[str], now: float) -> None`
    - `has_recent_arrival(mac: str, now: float) -> bool`
    - `consume_arrival(mac: str) -> None`
  - `parse_arp_scan(output: str) -> set[str]` — lines `ip<TAB>mac`, ignores anything else, returns lowercase MACs.
  - `scan(interface: str) -> set[str]` — empty `interface` means auto-detect from the `interface:` line of `route -n get default`; runs `sudo -n <arp-scan> --interface <if> --localnet --retry 3 --quiet --plain` (arp-scan path from `shutil.which`, falling back to `/usr/local/bin/arp-scan`), timeout 15 s. Do not use `arp -a` instead: the macOS ARP cache keeps entries for ~20 min, which would hide departures; raises `ScanError` on non-zero exit/timeout.

Rules (`observe`):
- If never observed, or `now - last_observe > max_scan_gap_s`: **seed** — set `last_seen[mac] = now` for **every tracked MAC, seen or not** (a phone napping at startup must not later look like an arrival), create no arrivals.
- Otherwise, for each seen tracked MAC: if `now - last_seen[mac] >= absence_s`, set `arrived_at[mac] = now`, `consumed = False`. Then `last_seen[mac] = now`.
- `last_observe = now` after every call.
- `has_recent_arrival`: `arrived_at` set, `now - arrived_at < arrival_valid_s`, not consumed.

- [ ] **Step 1: Write the failing tests**

```python
MAC = "aa:bb:cc:dd:ee:01"
def t(): return PresenceTracker([MAC], absence_s=600, arrival_valid_s=120, max_scan_gap_s=90)

def test_first_scan_seeds_without_arrival():
    p = t(); p.observe({MAC}, 0)
    assert not p.has_recent_arrival(MAC, 1)

def test_short_gap_is_not_arrival():          # phone napping
    p = t(); p.observe({MAC}, 0)
    for s in range(20, 400, 20): p.observe(set(), s)
    p.observe({MAC}, 400)
    assert not p.has_recent_arrival(MAC, 401)

def test_arrival_after_absence():
    p = t(); p.observe({MAC}, 0)
    for s in range(20, 700, 20): p.observe(set(), s)
    p.observe({MAC}, 700)
    assert p.has_recent_arrival(MAC, 700)
    assert p.has_recent_arrival(MAC, 819)
    assert not p.has_recent_arrival(MAC, 820)

def test_phone_missing_at_start_is_not_arrival_soon_after():   # phone napping during seed
    p = t(); p.observe(set(), 0); p.observe({MAC}, 20)
    assert not p.has_recent_arrival(MAC, 20)

def test_phone_missing_at_start_arrives_after_absence():
    p = t(); p.observe(set(), 0)
    for s in range(20, 620, 20): p.observe(set(), s)
    p.observe({MAC}, 620)
    assert p.has_recent_arrival(MAC, 620)

def test_consume_arrival():
    ...arrive at 700...; p.consume_arrival(MAC)
    assert not p.has_recent_arrival(MAC, 701)

def test_staying_home_after_arrival_does_not_renew():
    ...arrive at 700...; p.observe({MAC}, 720)
    assert not p.has_recent_arrival(MAC, 821)

def test_scan_gap_reseeds():                  # scanner broken 15 min, phone home all along
    p = t(); p.observe({MAC}, 0)
    p.observe({MAC}, 900)
    assert not p.has_recent_arrival(MAC, 900)

def test_parse_arp_scan():
    out = "192.168.1.10\tAA:BB:CC:DD:EE:01\n\nInterface: eth0\n192.168.1.11\t11:22:33:44:55:66\n"
    assert parse_arp_scan(out) == {"aa:bb:cc:dd:ee:01", "11:22:33:44:55:66"}
```

- [ ] **Step 2: Run** `pytest tests/test_presence.py -v` → FAIL.
- [ ] **Step 3: Implement `presence.py`.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"phone arrival tracking"`

---

### Task 3: Gallery matching and frame voting

**Files:**
- Create: `porteiro/gallery.py`, `porteiro/voting.py`
- Test: `tests/test_gallery.py`, `tests/test_voting.py`

**Interfaces:**
- Produces:
  - `Face(bbox: tuple[float,float,float,float], det_score: float, kps: np.ndarray  # (5,2): l-eye, r-eye, nose, l-mouth, r-mouth
    , embedding: np.ndarray)` dataclass in `voting.py` (engine in Task 9 returns these).
  - `class Gallery(entries: dict[str, np.ndarray])` — each value `(n, d)` L2-normalized.
    - `match(embedding: np.ndarray, threshold: float, margin: float) -> tuple[str | None, float]`: cosine vs every stored vector, per person max; best person wins; returns `(None, best)` if `best < threshold` **or** `best - second_person_best < margin`.
    - `save(path: Path)` / `Gallery.load(path: Path)` via `np.savez`.
    - `Gallery.build(embed: Callable[[np.ndarray], list[Face]], cadastro_dir: Path, imread=cv2.imread) -> Gallery`: one subfolder per resident name; each image must give exactly one face; raises `CadastroError` naming the file otherwise, and if a person ends with fewer than 3 usable photos.
  - `face_quality_ok(face: Face, min_px: int, min_det: float, max_yaw: float) -> bool`: width ≥ `min_px`, `det_score ≥ min_det`, and `abs(nose_x - eyes_mid_x) / eye_dist <= max_yaw`.
  - `FrameResult(names: list[str | None], scores: list[float])` — one entry per quality face; `None` = unknown.
  - `VoteOutcome(name: str | None, score: float, companion: bool)`
  - `class FrameVoter(window: int, min_votes: int, reset_after_s: float = 2.0)` with `push(result: FrameResult, now: float) -> VoteOutcome | None`.

Voting rules: frames with no faces are not added; if the last face frame is older than `reset_after_s`, clear the window first. Over the last `window` face frames: a known name present in ≥ `min_votes` frames → outcome for the name with most frames (tie → higher mean score), `companion = (frames containing an unknown face) >= min_votes`. Else, if frames containing only unknown faces ≥ `min_votes` → `VoteOutcome(None, max_score, False)`. Else `None`.

- [ ] **Step 1: Write the failing tests** (unit vectors built with numpy; no model needed)

```python
def test_match_above_threshold():     # stored e1 for "Ana"; query ≈ e1 (cos 0.8)
    assert g.match(q, 0.5, 0.05) == ("Ana", pytest.approx(0.8, abs=1e-3))
def test_match_below_threshold_is_unknown():   # cos 0.4
    assert g.match(q, 0.5, 0.05)[0] is None
def test_ambiguous_is_unknown():     # Ana 0.62, Bia 0.60
    assert g.match(q, 0.5, 0.05)[0] is None
def test_save_load_roundtrip(tmp_path): ...
def test_build_rejects_photo_with_two_faces(tmp_path):
    with pytest.raises(CadastroError, match="foto2.jpg"): Gallery.build(fake_embed, d, imread=fake_imread)
def test_build_requires_three_photos(tmp_path):
    with pytest.raises(CadastroError, match="Ana"): ...

def test_quality_rejects_small_face(): ...
def test_quality_rejects_turned_face():    # nose far from eye midpoint
    assert not face_quality_ok(f, 60, 0.6, 0.35)

def test_voter_needs_majority():
    v = FrameVoter(5, 3)
    assert v.push(FrameResult(["Ana"], [0.7]), 0.0) is None
    assert v.push(FrameResult(["Ana"], [0.7]), 0.1) is None
    assert v.push(FrameResult(["Ana"], [0.7]), 0.2) == VoteOutcome("Ana", pytest.approx(0.7), False)
def test_voter_companion(): # 3 frames with ["Ana", None] → companion True
def test_voter_unknown():   # 3 frames [None] → VoteOutcome(None, ..., False)
def test_voter_resets_after_gap():   # 2 Ana frames, then push at +3 s → None
def test_voter_mixed_does_not_decide():  # Ana, Bia, None, Ana, Bia → None
```

- [ ] **Step 2: Run** `pytest tests/test_gallery.py tests/test_voting.py -v` → FAIL.
- [ ] **Step 3: Implement `gallery.py` and `voting.py`.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"gallery matching and frame voting"`

---

### Task 4: Decider — auto-open path

**Files:**
- Create: `porteiro/decision.py`
- Test: `tests/test_decision_open.py`

**Interfaces:**
- Consumes: `PresenceTracker` (Task 2), `Resident`, `Tuning` (Task 1).
- Produces (all frozen dataclasses in `decision.py`):
  - Events: `Recognized(name: str, score: float, companion: bool, jpeg: bytes)`, `UnknownSeen(score: float, jpeg: bytes)`, `Doorbell(jpeg: bytes | None)`, `ButtonPressed(telegram_id: int, token: str, callback_id: str)`, `OpenFailed(reason: str, for_name: str | None)`
  - Actions: `OpenDoor(for_name: str | None, by_telegram_id: int | None)`, `Notify(text: str, jpeg: bytes | None, button_token: str | None)`, `Reply(callback_id: str, text: str)`, `Log(kind: str, name: str | None = None, score: float | None = None, phone_arrived: bool | None = None, opened: bool = False, by_telegram_id: int | None = None, jpeg: bytes | None = None)`
  - `class Decider(residents: list[Resident], presence: PresenceTracker, tuning: Tuning, new_token: Callable[[], str] = lambda: secrets.token_urlsafe(8))`
    - `handle(event, now: float) -> list[Action]`
    - `tick(now: float) -> list[Action]` — called ~1×/s by the app
    - `wants_fast_scan(now: float) -> bool` — True while any phone confirmation is pending
    - `issue_button(now: float) -> str` — creates a token valid `button_ttl_s`

Exact texts:
- `"Porta aberta para {X}."` / with companion: `"Porta aberta para {X}. {X} chegou com acompanhante."`
- `"Parece ser {X}, mas o celular de {X} não acabou de chegar."` (with button)
- `"Não consegui abrir a porta para {X}: {reason}"` / when `for_name is None`: `"Não consegui abrir a porta: {reason}"` (with a new button)

Rules:
- `Recognized(X)` during cooldown (`now - last_open < cooldown_s`): if X has a recent arrival, consume it; return only `Log("chegada_durante_espera", X)`. No open, no notify.
- `Recognized(X)` with recent arrival → consume arrival, `last_open = now`, clear pending X, return `[OpenDoor(X, None), Notify(text, jpeg, None), Log("abertura_automatica", X, score, True, True, jpeg=jpeg)]`.
- `Recognized(X)` without arrival → if X not pending, store `pending[X] = (now, score, companion, jpeg)`; return `[]`. (Pending re-checks happen on every later `Recognized(X)`.)
- `tick`: for each pending X with `now - started >= phone_wait_s` → drop pending, and unless X was notified in the last `unknown_quiet_s`, return `Notify("Parece ser…", jpeg, issue_button(now))` + `Log("sem_chegada", X, score, False, False, jpeg=jpeg)`.
- `OpenFailed` → `Notify("Não consegui abrir…", None, issue_button(now))` + `Log("falha_abrir", for_name)`. The arrival stays consumed.

- [ ] **Step 1: Write the failing tests** (helper builds a Decider with a real `PresenceTracker` and puts Ana's phone in arrival at t=700 as in Task 2; tokens from a counter `"t1","t2",…`)

```python
def test_opens_on_face_and_arrival():
    acts = d.handle(Recognized("Ana", 0.7, False, b"J"), 705)
    assert OpenDoor("Ana", None) in acts
    assert Notify("Porta aberta para Ana.", b"J", None) in acts

def test_companion_text():
    assert Notify("Porta aberta para Ana. Ana chegou com acompanhante.", b"J", None) in d.handle(Recognized("Ana", 0.7, True, b"J"), 705)

def test_arrival_opens_once():
    d.handle(Recognized("Ana", .7, False, b"J"), 705)
    acts = d.handle(Recognized("Ana", .7, False, b"J"), 740)   # after cooldown
    assert not any(isinstance(a, OpenDoor) for a in acts)

def test_no_arrival_waits_then_notifies():       # Ana home all along
    assert d.handle(Recognized("Ana", .7, False, b"J"), 1000) == []
    assert d.wants_fast_scan(1001)
    assert d.tick(1019) == []
    acts = d.tick(1020)
    assert Notify("Parece ser Ana, mas o celular de Ana não acabou de chegar.", b"J", "t1") in acts

def test_phone_arrives_while_waiting():          # recognized at 690, phone arrives 700
    d.handle(Recognized("Ana", .7, False, b"J"), 690)
    presence.observe({MAC_ANA}, 700)
    assert OpenDoor("Ana", None) in d.handle(Recognized("Ana", .7, False, b"J"), 701)

def test_cooldown_consumes_second_resident_silently():   # Ana and Bia both arrived
    d.handle(Recognized("Ana", .7, False, b"J"), 705)
    acts = d.handle(Recognized("Bia", .7, False, b"J"), 708)
    assert not any(isinstance(a, (OpenDoor, Notify)) for a in acts)
    assert not presence.has_recent_arrival(MAC_BIA, 709)

def test_open_failure_notifies_with_button():
    d.handle(Recognized("Ana", .7, False, b"J"), 705)
    acts = d.handle(OpenFailed("tempo esgotado", "Ana"), 706)
    assert Notify("Não consegui abrir a porta para Ana: tempo esgotado", None, "t1") in acts
    assert not any(isinstance(a, OpenDoor) for a in d.handle(Recognized("Ana", .7, False, b"J"), 740))
```

- [ ] **Step 2: Run** `pytest tests/test_decision_open.py -v` → FAIL.
- [ ] **Step 3: Implement the auto-open part of `decision.py`.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"decider: auto-open on face + phone arrival"`

---

### Task 5: Decider — unknown, doorbell and "Abrir" button

**Files:**
- Modify: `porteiro/decision.py`
- Test: `tests/test_decision_alerts.py`

**Interfaces:**
- Consumes/extends: everything from Task 4.

Exact texts: `"Pessoa desconhecida na porta."`, `"Campainha tocada."`, `"Porta aberta por {nome do morador}."`, replies `"Abrindo a porta."`, `"Esse botão expirou. A porta não foi aberta."`, `"Esta porta já foi aberta por este aviso."`

Rules:
- `UnknownSeen`: suppressed during cooldown. Otherwise, if `now - last_unknown_seen >= unknown_quiet_s` (or never seen) → `Notify("Pessoa desconhecida na porta.", jpeg, issue_button(now))` + `Log("desconhecido", score=…, jpeg=…)`. Always update `last_unknown_seen = now`.
- `Doorbell`: record `doorbell_at = now` and its jpeg; return `[]`. In `tick`, once `now - doorbell_at >= doorbell_wait_s`: if no door opening happened since `doorbell_at` → `Notify("Campainha tocada.", jpeg, issue_button(now))` + `Log("campainha", jpeg=…)`; then clear. A second doorbell within 30 s of the last doorbell notify is ignored.
- `ButtonPressed`: telegram_id not a resident → only `Log("clique_nao_autorizado", by_telegram_id=…)`. Unknown or expired token (`now - issued >= button_ttl_s`) → `Reply(cb, "Esse botão expirou. A porta não foi aberta.")`. Already used → `Reply(cb, "Esta porta já foi aberta por este aviso.")`. Otherwise mark used, `last_open = now`, return `[Reply(cb, "Abrindo a porta."), OpenDoor(None, tid), Notify("Porta aberta por {nome}.", None, None), Log("abertura_manual", name=nome, opened=True, by_telegram_id=tid)]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_unknown_alert():
    assert Notify("Pessoa desconhecida na porta.", b"J", "t1") in d.handle(UnknownSeen(.3, b"J"), 10)

def test_unknown_dedupe():
    d.handle(UnknownSeen(.3, b"J"), 10)
    for s in range(11, 200, 5):                     # stays at the door ~3 min
        assert not any(isinstance(a, Notify) for a in d.handle(UnknownSeen(.3, b"J"), s))
    assert any(isinstance(a, Notify) for a in d.handle(UnknownSeen(.3, b"J"), 260))  # 65 s quiet

def test_unknown_suppressed_in_cooldown(): ...  # resident opened at 705, unknown at 710 → no Notify

def test_doorbell_alert_after_wait():
    d.handle(Doorbell(b"J"), 10)
    assert d.tick(14) == []
    assert Notify("Campainha tocada.", b"J", "t1") in d.tick(15)

def test_doorbell_no_alert_if_resident_opened():
    d.handle(Doorbell(b"J"), 703); d.handle(Recognized("Ana", .7, False, b"J"), 705)
    assert not any(isinstance(a, Notify) for a in d.tick(709))

def test_button_opens():
    tok = d.issue_button(10)
    acts = d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 20)
    assert OpenDoor(None, ANA_TID) in acts and Reply("cb1", "Abrindo a porta.") in acts
    assert Notify("Porta aberta por Ana.", None, None) in acts

def test_button_single_use():
    tok = d.issue_button(10); d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 20)
    acts = d.handle(ButtonPressed(BIA_TID, tok, "cb2"), 21)
    assert acts == [Reply("cb2", "Esta porta já foi aberta por este aviso.")]

def test_button_expired():
    tok = d.issue_button(10)
    assert d.handle(ButtonPressed(ANA_TID, tok, "cb1"), 130) == [Reply("cb1", "Esse botão expirou. A porta não foi aberta.")]

def test_button_stranger_ignored():
    tok = d.issue_button(10)
    acts = d.handle(ButtonPressed(999, tok, "cb1"), 20)
    assert acts == [Log("clique_nao_autorizado", by_telegram_id=999)]
```

- [ ] **Step 2: Run** `pytest tests/test_decision_alerts.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest tests/test_decision_open.py tests/test_decision_alerts.py -v` → PASS.
- [ ] **Step 5: Commit** `"decider: unknown, doorbell and Abrir button"`

---

### Task 6: Hikvision ISAPI client

**Files:**
- Create: `porteiro/hikvision.py`
- Test: `tests/test_hikvision.py` (uses `responses`)

**Interfaces:**
- Consumes: `DeviceConfig`.
- Produces:
  - `class HikvisionClient(device: DeviceConfig, timeout_s: float = 5.0, session: requests.Session | None = None)`
    - `open_door() -> None` — `PUT http://{host}/ISAPI/AccessControl/RemoteControl/door/{door_id}`, body `<RemoteControlDoor><cmd>open</cmd></RemoteControlDoor>`, `HTTPDigestAuth`. Raises `DoorError` with pt-BR reason: `"tempo esgotado"` (timeout/connection), `"senha ou usuário recusados"` (401), `"resposta {status}"` (other non-200), `"porteiro recusou o comando"` (200 but `<statusCode>` ≠ 1).
    - `rtsp_url() -> str` — `rtsp://{quote(user)}:{quote(password)}@{host}:554/Streaming/Channels/{rtsp_channel}`
    - `alert_stream() -> Iterator[dict]` — streams `GET /ISAPI/Event/notification/alertStream` (no read timeout), splits multipart parts, yields `parse_alert_part(...)` results that are not None.
  - `parse_alert_part(body: bytes, content_type: str) -> dict | None` — XML (`EventNotificationAlert`) or JSON; returns `{"eventType": str, "eventState": str, "raw": str}` for every parseable part (filtering is `is_doorbell`'s job); None if unparseable.
  - `is_doorbell(event: dict, doorbell_types: list[str]) -> bool` — `eventType in doorbell_types and eventState != "inactive"`.

- [ ] **Step 1: Write the failing tests**

```python
@responses.activate
def test_open_door_ok():
    responses.put("http://10.0.0.5/ISAPI/AccessControl/RemoteControl/door/1",
                  body="<ResponseStatus><statusCode>1</statusCode></ResponseStatus>")
    client.open_door()
    assert b"<cmd>open</cmd>" in responses.calls[0].request.body   # send the XML as bytes

@responses.activate
def test_open_door_401():   with pytest.raises(DoorError, match="senha ou usuário recusados")
@responses.activate
def test_open_door_timeout():  # body=requests.exceptions.ConnectTimeout() → match "tempo esgotado"
@responses.activate
def test_open_door_status_not_ok():  # statusCode 4 → match "porteiro recusou"

def test_rtsp_url_quotes_password():   # senha "a@b:c" → "a%40b%3Ac"
def test_parse_xml_event():            # EventNotificationAlert with eventType X → {"eventType": "X", ...}
def test_parse_garbage_returns_none()
def test_is_doorbell():                # configured types only; "inactive" ignored
```

- [ ] **Step 2: Run** → FAIL.  **Step 3: Implement.**  **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"hikvision ISAPI client"`

---

### Task 7: Telegram client

**Files:**
- Create: `porteiro/telegram.py`
- Test: `tests/test_telegram.py` (uses `responses`)

**Interfaces:**
- Consumes: `ButtonPressed` (Task 4).
- Produces: `class TelegramClient(token: str, chat_ids: list[int], session=None, timeout_s: float = 10.0)`
  - `notify(text: str, jpeg: bytes | None, button_token: str | None) -> int` — for each chat: `sendPhoto` (multipart, `caption=text`) when jpeg, else `sendMessage`; with button, `reply_markup = {"inline_keyboard": [[{"text": "Abrir", "callback_data": token}]]}`. Per-chat errors are logged (`logging`) and swallowed. Returns chats delivered.
  - `poll(offset: int | None, timeout_s: int = 25) -> tuple[list[ButtonPressed], int | None]` — `getUpdates` with `allowed_updates=["callback_query"]`; maps `callback_query.from.id`, `.data`, `.id`. Network errors → `([], offset)`.
  - `answer(callback_id: str, text: str) -> None` — `answerCallbackQuery`; errors swallowed.

- [ ] **Step 1: Failing tests:** `test_notify_photo_with_button` (asserts multipart has caption and the inline keyboard JSON with `"callback_data": "t1"`), `test_notify_text_only_uses_sendMessage`, `test_notify_survives_network_error` (ConnectionError → returns 0, no raise), `test_poll_parses_callback` (→ `ButtonPressed(123, "t1", "cbid")`, offset = update_id + 1), `test_poll_network_error_keeps_offset`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"telegram client"`

---

### Task 8: Event log and photo retention

**Files:**
- Create: `porteiro/eventlog.py`
- Test: `tests/test_eventlog.py`

**Interfaces:**
- Consumes: `Log` action (Task 4).
- Produces: `class EventLog(data_dir: Path)`
  - `record(entry: Log, wall_time: datetime) -> None` — SQLite `data_dir/eventos.db`, table `eventos(id INTEGER PK, quando TEXT ISO, tipo, nome, pontuacao REAL, celular_chegou INTEGER, abriu INTEGER, por_telegram_id INTEGER, foto TEXT)`. If `entry.jpeg`, write `data_dir/fotos/YYYY-MM-DD/<uuid4>.jpg` and store the relative path. Photos created with mode 0o600, dirs 0o700.
  - `purge(wall_time: datetime, retention_days: int) -> int` — deletes rows older than the cutoff and their photo files (and empty day folders); returns rows deleted.
  - `recent(limit: int = 20) -> list[dict]`

- [ ] **Step 1: Failing tests:** `test_record_with_photo` (row exists, file exists, mode 0o600), `test_record_without_photo`, `test_purge_removes_old_rows_and_files` (31-day-old entry gone, 29-day-old kept, returns 1), `test_recent_orders_newest_first`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"event log with 30-day photo retention"`

---

### Task 9: Engine, camera, app wiring and CLI

**Files:**
- Create: `porteiro/engine.py`, `porteiro/camera.py`, `porteiro/app.py`, `porteiro/__main__.py`
- Test: `tests/test_app.py` (fakes only; no camera, model or network)

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `class FaceEngine(det_size=(320, 320))` — wraps `insightface.app.FaceAnalysis(name="buffalo_s", providers=["CPUExecutionProvider"], allowed_modules=["detection", "recognition"])`; `faces(frame_bgr: np.ndarray) -> list[Face]` with `embedding` L2-normalized (`normed_embedding`).
  - `class FrameSource(url: str)` — background thread reading with `cv2.VideoCapture(url, cv2.CAP_FFMPEG)`, keeps only the latest frame, reconnects with backoff 1→30 s; `latest() -> tuple[np.ndarray, float] | None` (frame, monotonic time); `stop()`.
  - `class App(cfg, engine, gallery, door, notifier, log, presence, decider, clock=time.monotonic, wall=datetime.now)` with step methods (each catches and logs its own exceptions):
    - `process_frame(frame, now)` — faces → `face_quality_ok` filter → `gallery.match` → `FrameVoter.push` → `Recognized` / `UnknownSeen` (jpeg = `cv2.imencode(".jpg", frame)` full frame, quality 85) → `execute(decider.handle(...))`. Frames with no quality face push an empty `FrameResult`.
    - `process_presence(seen: set[str] | None, now)` — `None` means scan failed (skip observe, log warning).
    - `process_doorbell(event: dict, now)` — if `is_doorbell` → `Doorbell(jpeg of latest frame or None)`.
    - `process_buttons(presses: list[ButtonPressed], now)`
    - `tick(now)` — `decider.tick`, video health: no frame for `video_alert_after_s` → one `Notify("Sem vídeo do porteiro há 5 minutos. O reconhecimento está parado; o porteiro e o Hik-Connect continuam funcionando.", None, None)` until a frame arrives again; daily `log.purge`.
    - `execute(actions)` — `OpenDoor` → `door.open_door()`; on `DoorError` feed `OpenFailed(str(e), for_name)` back into the decider and execute the result. `Notify` → `notifier.notify`. `Reply` → `notifier.answer`. `Log` → `log.record`. One failing action never prevents the next.
    - `run()` — threads: frame loop (~as fast as the engine allows on the latest frame), presence loop (`fast_scan_interval_s` while `decider.wants_fast_scan`, else `scan_interval_s`), alert-stream loop (reconnect with backoff, only if `doorbell_event_types` non-empty), Telegram poll loop; main thread calls `tick` every 1 s. SIGTERM stops cleanly.
  - CLI `python -m porteiro <cmd> [--config /usr/local/etc/porteiro/config.toml]`:
    - `run` — the service.
    - `capturar <nome> [--quantidade 8 --intervalo 1.5]` — saves frames with exactly one quality face to `{data_dir}/cadastro/<nome>/`.
    - `cadastrar` — builds the gallery from `{data_dir}/cadastro` into `{data_dir}/galeria.npz`, prints photos used per resident.
    - `calibrar` — live: prints best name and score per face, for threshold tuning.
    - `testar-porta` — asks "Abrir a porta agora? (s/N)" then `open_door()`.
    - `presenca` — one `scan()`, prints which resident phones are seen.
    - `sondar-eventos` — prints raw alert-stream events (to find the doorbell `eventType`).
    - `testar-aviso` — sends `"Teste do porteiro: avisos funcionando."` to all residents.

- [ ] **Step 1: Failing tests** in `tests/test_app.py` with `FakeEngine` (returns preset `Face`s), `FakeDoor` (records opens / raises `DoorError`), `FakeNotifier` (records / raises `ConnectionError`), real `Decider` + `PresenceTracker` + `EventLog(tmp_path)`:
  - `test_resident_with_arrival_opens_after_three_frames` — 3 `process_frame` calls → `door.opens == 1`, notifier got `"Porta aberta para Ana."`.
  - `test_notifier_down_still_opens` — notifier raises on every call; door still opens; no exception escapes.
  - `test_door_error_sends_failure_notice` — door raises `DoorError("tempo esgotado")` → notifier got `"Não consegui abrir a porta para Ana: tempo esgotado"` with a button token.
  - `test_failed_scan_does_not_observe` — `process_presence(None, t)` leaves tracker unchanged.
  - `test_video_loss_alert_once` — `tick` at +301 s and +400 s with no frames → exactly one video notice.
- [ ] **Step 2: Run** `pytest tests/test_app.py -v` → FAIL.
- [ ] **Step 3: Implement `engine.py`, `camera.py`, `app.py`, `__main__.py`.**
- [ ] **Step 4: Run the whole suite** `pytest -v` → all PASS.
- [ ] **Step 5: Commit** `"app wiring, camera, face engine and CLI"`

---

### Task 10: Deployment and on-door test runbook

**Files:**
- Create: `deploy/com.porteiro.facial.plist`, `deploy/sudoers-porteiro`, `deploy/install.sh`, `README.md`, `docs/runbook-testes-porta.md`

**Interfaces:**
- Consumes: CLI from Task 9.

- [ ] **Step 1: `deploy/com.porteiro.facial.plist`** — LaunchDaemon (installed to `/Library/LaunchDaemons/`, so it runs with no one logged in and is exempt from macOS Local Network privacy prompts): `Label=com.porteiro.facial`, `UserName=_porteiro`, `ProgramArguments=[/usr/local/opt/porteiro/venv/bin/python, -m, porteiro, run, --config, /usr/local/etc/porteiro/config.toml]`, `RunAtLoad=true`, `KeepAlive=true`, `ThrottleInterval=5`, `StandardOutPath`/`StandardErrorPath` = `/usr/local/var/log/porteiro.log`.
- [ ] **Step 2: `deploy/sudoers-porteiro` and `deploy/install.sh`** — sudoers line `_porteiro ALL=(root) NOPASSWD: /usr/local/bin/arp-scan` (validated with `visudo -cf` before copying to `/etc/sudoers.d/porteiro`, mode 0440). `install.sh` (idempotent, run with sudo): check Xcode Command Line Tools and Homebrew are present (print how to install and exit if not); `brew install python@3.12 arp-scan` as the invoking user (`SUDO_USER`); create hidden service user `_porteiro` with `sysadminctl`/`dscl` if missing; copy project to `/usr/local/opt/porteiro`, venv + `pip install .`; create `/usr/local/etc/porteiro` (0700, owner `_porteiro`) and copy `config.example.toml` → `config.toml` (0600) only if missing; create `/usr/local/var/porteiro` (0700, owner `_porteiro`); install sudoers file; `pmset -a sleep 0 disksleep 0 autorestart 1` (never sleep, restart after power loss); copy the plist (owner root:wheel, 0644) but do not load it yet.
- [ ] **Step 3: `README.md` (pt-BR)** — what it does; hardware; how to: turn off private Wi-Fi address on iPhone/Android for the home network and find each phone's MAC; create a Telegram bot with @BotFather and get each resident's ID; fill `config.toml`; `presenca`, `testar-aviso`, `testar-porta`, `sondar-eventos` (press the bell, copy `eventType` to `tipos_evento_campainha`); `capturar` ×3 residents (day and night) → `cadastrar` → `calibrar`; start the service with `sudo launchctl bootstrap system /Library/LaunchDaemons/com.porteiro.facial.plist` (stop: `bootout`); where logs/photos live; how to stop it (the door station keeps working). Note that the commands `capturar`, `calibrar`, `presenca` are run as `sudo -u _porteiro` so they read the protected config.
- [ ] **Step 4: `docs/runbook-testes-porta.md`** — a checklist from spec §9 with expected outcome per row: each resident day/night/backlight arriving with phone (opens once); resident whose phone was home > 2 min (no open, "Parece ser…" alert); photo of a resident on a phone screen held to the camera while that resident's phone is home (must **not** open); non-registered person (unknown alert, once); resident with a stranger (opens, "acompanhante" text); bell (alert after 5 s); "Abrir" pressed twice and after 2 min; Mac mini turned off (Hik-Connect still opens); Mac mini rebooted (service comes back by itself, nobody logged in). Include how to raise `limiar` if any false match appears.
- [ ] **Step 5: Verify** `bash -n deploy/install.sh` → no output; `plutil -lint deploy/com.porteiro.facial.plist` → OK (on macOS; elsewhere `python -c "import plistlib;plistlib.load(open('deploy/com.porteiro.facial.plist','rb'))"`); `pytest -v` → all PASS.
- [ ] **Step 6: Commit** `"deployment files, README and door test runbook"`

The on-door runbook itself is run by the residents on the real hardware after Task 10; it is not part of the automated suite.
