# voice-keyboard — Roadmap

*Drafted 2026-07-12 from a full review of `voice-keyboard.py`, `webui.py`, and
`vk_config.py`. Revised the same day after shipping the entire **Now** tier.
Status: all known correctness bugs fixed and verified in mock mode + unit
harnesses; **not yet tested on real Pi hardware.***

Two horizons remain (item IDs are stable across revisions; the original Now
tier is preserved under [Shipped](#shipped)):

- **Next** — the improvements that turn a working demo into a reliable
  appliance: a regression net, latency, misfire resistance, boot-to-ready
  service management, and the feedback loops that make the system
  trustworthy mid-game.
- **Later** — product maturity: architectural consolidation, a richer action
  model, profiles, and distribution.

Each pending item has a **Why** (the argument and its priority), a **What**
(what changes), and a **How** (a technical plan).

| ID | Item | Category |
|----|------|----------|
| X9 | Test suite + CI *(promoted to first)* | Tech |
| X1 | Cut speech→keystroke latency | Improvement |
| X2 | Misfire hardening: confidence gating + armed-state grammar | Improvement |
| X3 | Voice mute/standby ("cease fire" / "weapons free") | UX |
| X4 | systemd services, udev permissions, boot-to-ready | Improvement |
| X5 | Hot-reload `commands.json` | Improvement |
| X6 | Audio device by name, native sample rate, mic recovery | Improvement |
| X7 | Web UI v2: settings coverage, auth token, event log | UX / Security |
| X8 | Audible feedback tones | UX |
| L1 | Unify listener + web UI into one daemon with a control API | Architecture |
| L2 | Action schema v2: sequences, holds, delays, chat text | Improvement |
| L3 | Loadout profiles | UX |
| L4 | Per-phrase aliases | UX |
| L5 | Composite HID gadget: keyboard + mouse | Idea |
| L6 | Restructure into an installable package; code health | Tech |
| L7 | One-command Pi installer | Tech |

---

## Shipped

### 2026-07-12 — the Now tier (correctness + first-hardware-session blockers)

| Item | Commit | What landed |
|---|---|---|
| N7 | `a194bc1` | Web UI port default fixed to the documented 5311; stale `helldivers_voice.py` docstring corrected; `requirements.txt` added |
| N2 | `55e5d4a` | Matching rebuilt on whole-word token runs; wake-group parsing now precedes instant commands ("stratagem grenade launcher" no longer throws a grenade); multi-word wake words supported |
| N4 | `0cf0583` | Config validated + canonicalized on every load (keys/strat codes uppercased, phrases lowercased); corrupt JSON backed up and reseeded; duplicate and cross-table collisions rejected; web UI returns 400s with real messages |
| N5 | `9c16213` | CTRL can never stay stuck on the PC: release on every exit path (finally/atexit/SIGTERM); `/dev/hidg0` opened non-blocking so a sleeping PC can't freeze the listener |
| N3 | `dd74b62` | On Linux, missing `/dev/hidg0` is a hard error pointing at the setup kit (no more silent mock fallback on the Pi); non-Linux still auto-mocks |
| N6 | `a01d601` | Empirical vocabulary audit against `vosk-model-small-en-us-0.15`; six OOV names renamed (`hell bomb`, `rail cannon`, `auto cannon`, `auto cannon sentry`, `rail gun`, `recoil`; dead `strategem` alias dropped); startup OOV warning + `--check-vocab` flag |
| N1 | `dd95f85` | `setup/` bring-up kit: idempotent configfs gadget script with the canonical 63-byte boot-keyboard descriptor, `vk-gadget.service`, and a Pi setup guide (models, boot config, verification, troubleshooting) |

**What we learned shipping it:**

- The OOV problem was *smaller than feared*: only 6 of 63 words were missing
  from the small model's lexicon. `stratagem`, `stim`, `ems`, `sos`,
  `quasar`, `napalm`, `stalwart`, and `gatling` all checked clean, so no
  awkward renames were needed — and the startup check now catches any future
  regressions, including in user-added commands.
- The vosk Python binding exposes `Model.vosk_model_find_word()` directly
  (returns −1 for OOV) — no cffi gymnastics needed.
- **If you ran the listener before this change, delete `commands.json`** so
  the fixed defaults re-seed; there is no migration mechanism yet (L2 owns
  schema versioning).
- Not done (needs the game, not the repo): verifying the stratagem *codes*
  against the current HD2 patch — codes drift with game updates. On the
  checklist for the first live session.

---

## Next — from working demo to reliable appliance

### X9. Test suite + CI *(promoted: do this first)*

**Why.** Promoted to the front of Next: the parser was just rewritten
(N2) and the config layer grew real validation logic (N4), all verified by
ad-hoc scripts that lived only in the shell history. Those checks — the
precedence battery, the fake-HID-device stuck-key tests, the bad-config
matrix — are exactly a pytest suite; writing them down is cheap now and
every remaining Next item (partials, hot reload, settings) will churn the
same code. The core is almost entirely pure logic with deliberate lazy
imports, so tests need no vosk/pyaudio.

**What.** pytest coverage of the parser, config, grammar, and HID byte
encoding; ruff linting; GitHub Actions running both on pushes.

**How.**
- The hyphenated filename can't be imported (`import voice-keyboard` is a
  syntax error): rename to `voice_keyboard.py` and keep a thin
  `voice-keyboard.py` shim (or a console script via L6) so documented
  commands keep working. (The shipped ad-hoc tests loaded it via
  `importlib.util.spec_from_file_location` — workable, but the rename is
  cleaner.)
- Testability seams: inject a clock into `Controller` (`now_fn=time.time`
  default) so wake-timeout/cooldown tests don't sleep; a fake keyboard
  records `run_steps` calls.
- Cases (most already exist as throwaway scripts from the Now tier — port
  them): N2 precedence matrix ("stratagem grenade launcher" fires the
  stratagem; "supported" fires nothing; "hell bomb" vs "bomb"; alias
  resolution; armed-timeout expiry; cooldown); N4 config matrix (bad key,
  lowercase strat canonicalization, string aliases coerced, duplicate and
  cross-table collision rejection, corrupt-JSON backup + reseed); N5 HID
  byte assertions against a fake device (exact 8-byte reports for `tap` and
  a full `stratagem`, all-zeros release last, would-block mid-sequence still
  releases); `build_grammar()` contents; `webui` via Flask's `test_client`
  (GET/POST round-trip, invalid payload → 400).
- CI: Actions matrix on Python 3.11 (Pi OS Bookworm) and 3.13; `ruff check`
  + `pytest`. No audio deps needed — preserve the lazy-import property.

### X1. Cut speech→keystroke latency

**Why.** Latency is *the* quality metric for this product: in a horde
shooter, "stim" needs to land now, not in a second and a half. Today a
command waits on (a) 250 ms audio chunks (`stream.read(4000)` at 16 kHz,
`frames_per_buffer=8000`), and (b) Vosk's end-of-utterance silence detection
(~0.5–0.8 s) before `AcceptWaveform()` returns a final result — roughly
0.6–1 s of avoidable delay before the first HID report, worst exactly when
the user is panicking and speaking fast. Highest-value improvement now that
correctness is locked down.

**What.** Fire instant commands from *partial* recognition results, shrink
the audio buffering, and tighten Vosk's endpointing so wake-flow finals
arrive sooner.

**How.**
- Reduce chunking: `frames_per_buffer=1600`, `stream.read(1600)` (100 ms);
  profile CPU on the target Pi before going lower (50 ms is realistic on a
  Zero 2 W with the small model).
- Partial fast path: when `AcceptWaveform()` returns false, parse
  `rec.PartialResult()`. If a complete instant phrase appears in the partial
  — the N2 token matcher applies unchanged to partial text — fire
  immediately, then `rec.Reset()` so the pending final can't double-fire,
  with `COOLDOWN_S` as a second guard. To avoid acting on decoder flicker,
  require the same match in two consecutive partials (adds ≤100 ms). Start
  with instant commands only — they are the panic buttons; wake flows keep
  using finals until this is proven.
- Endpointing: with vosk ≥ 0.3.45 (already the `requirements.txt` floor),
  use `SetEndpointerMode(...SHORT)` or `SetEndpointerDelays()` to shorten
  trailing-silence detection for finals.
- Instrument first: log timestamps (audio-chunk arrival → recognition →
  fire) so before/after numbers are real. Target: instant commands ≤300 ms
  from end of word; wake commands under ~700 ms.

### X2. Misfire hardening: confidence gating + armed-state grammar

**Why.** The flip side of X1: a voice keyboard that occasionally fires the
*wrong* stratagem teaches the user to stop trusting it. Two cheap levers.
First, `rec.SetWords(True)` is already enabled but the per-word confidences
in the result JSON are ignored. Second, the grammar always contains all ~60
words of every group; while armed for "stratagem," words from "communicate"
and the instant table are still active and confusable. Shrinking the active
vocabulary to the current parse state is a large accuracy win for free.

**What.** Reject low-confidence finals instead of firing them; switch the
recognizer to the armed group's vocabulary while armed; log every decision
so tuning is data-driven.

**How.**
- Confidence gate: average (or min) the `conf` values in
  `json.loads(rec.Result())["result"]` for the tokens that matched the
  phrase; below a threshold (start ~0.7, make it a setting in X7), don't
  fire — log `rejected: <phrase> conf=<x>`. Partials carry no confidences,
  so the X1 fast path relies on exact token match + double-partial
  confirmation instead.
- Dynamic grammar: on arming, swap to a grammar of just that group's command
  words + `[unk]`; on fire/timeout, swap back to the idle grammar (wake
  words + instant phrases). Use `rec.SetGrammar()` where the installed vosk
  exposes it; otherwise recreate `KaldiRecognizer` (cheap — the `Model`
  stays loaded). Track the armed-timeout expiry in the loop so the grammar
  reverts even when the user says nothing.
- Structured event log (also feeds X7): append JSONL records
  `{ts, heard, partial|final, matched, action, conf, fired|rejected|armed}`
  to a size-capped `events.log`.

### X3. Voice mute/standby ("cease fire" / "weapons free")

**Why.** The mic is always hot. Say "grenade" to a teammate on voice chat
and the Pi throws one. Every real session includes talking, so accidental
fires are a *when*, not an *if* — this is the missing control that makes the
system livable, and it is small to build.

**What.** A built-in standby toggle: a mute phrase stops all firing, an
unmute phrase restores it; state is visible (console, event log, later the
web UI and a tone from X8). Optionally a GPIO button/LED for a physical
override.

**How.**
- Add reserved phrases (defaults `"cease fire"` → standby, `"weapons free"`
  → active) stored in a new `settings` section of `commands.json` (X7
  introduces the section); validate they don't collide with command phrases
  (extend N4's collision checks) and pass `--check-vocab`.
- Implement standby *via the grammar*, not just a flag: while muted, rebuild
  the grammar to contain only the unmute phrase + `[unk]` (mechanism shared
  with X2). This makes false fires while chatting literally impossible
  rather than merely filtered.
- Optional hardware: `gpiozero.Button` toggling the same state and an LED
  reflecting it (guard the import so non-Pi platforms skip it).

### X4. systemd services, udev permissions, boot-to-ready

**Why.** The end state is an appliance: plug the Pi into the PC, put on the
headset, play. That requires the listener (and web UI) to start at boot,
restart on failure, and log somewhere inspectable — and it should not run as
root just to write to `/dev/hidg0` (the shipped `open()` error message
already promises "a udev rule is on the roadmap"; this is that item). Also
the backstop for X6's recovery story.

**What.** `voice-keyboard.service` and `vk-webui.service` units, ordered
after the shipped `vk-gadget.service`; a udev rule granting a dedicated
group access to the HID device; install docs in `setup/README.md`
(superseded eventually by L7's installer).

**How.**
- udev: `/etc/udev/rules.d/99-hidg.rules` with
  `KERNEL=="hidg[0-9]*", MODE="0660", GROUP="voicekbd"`; create the group,
  add the service user to it (plus `audio` for the mic).
- `voice-keyboard.service`: `After=vk-gadget.service sound.target`,
  `Requires=vk-gadget.service`, `User=<user>`, `Restart=on-failure`,
  `RestartSec=2`, `WorkingDirectory=` the repo, `ExecStart=python3
  voice-keyboard.py --device-name '<mic>'` (X6). Stdout/err to journald;
  document `journalctl -u voice-keyboard -f` as the debugging front door.
  The shipped SIGTERM handling (N5) makes stops clean — no stuck keys.
- `vk-webui.service`: plain `multi-user.target` unit, enabled optionally.

### X5. Hot-reload `commands.json`

**Why.** The web UI's "Deploy Changes" doesn't deploy — edits take effect
"next time voice-keyboard.py restarts," which under X4 means ssh-ing in to
`systemctl restart`. The edit→try loop is the core tuning workflow (rename a
phrase Vosk mishears, adjust a key, retry), and today it has a manual
restart in the middle. Cheap to fix, large quality-of-life gain.

**What.** The listener notices config changes within ~a second and rebuilds
its tables and grammar; the web UI copy changes from "takes effect on
restart" to "live."

**How.** The listen loop is single-threaded — reloading between reads is
race-free. Each loop iteration, `os.stat(CONFIG_PATH)` and compare
`st_mtime_ns` (debounce ~0.5 s; the atomic `os.replace()` in `save_config()`
makes torn reads impossible). On change: `load_commands()`, rebuild the idle
grammar, swap the recognizer (mechanism from X2), clear any armed state,
log "commands reloaded (N commands)". Also handle `SIGHUP` → force reload.
If a reload fails N4's validation, keep the old tables and log the error —
never kill a running session over a bad edit (note: `load_commands()`
currently exits on invalid config, correct at startup; the reload path needs
the raising variant of `vk_config.load_config()` instead).

### X6. Audio device by name, native sample rate, mic recovery

**Why.** Three real-world Pi failure modes. (1) PyAudio device *indexes* are
not stable across boots or replugs, so `--device 1` in a systemd unit will
eventually select the wrong device. (2) `listen_loop()` hardcodes 16 kHz; a
USB headset that only does 44.1/48 kHz fails to open with a cryptic
PortAudio error. (3) If the headset is unplugged or hiccups,
`stream.read()` raises and the listener dies mid-mission.

**What.** Select the mic by name substring, open it at its native rate, and
survive device loss with automatic reconnection.

**How.**
- `--device-name <substr>` (case-insensitive match against
  `get_device_info_by_index()['name']`, error listing candidates on
  no/multiple match); keep `--device N` for explicitness. Prefer name in
  docs and units.
- Query `defaultSampleRate`, open the stream at that rate, and pass the same
  rate to `KaldiRecognizer(model, rate, grammar)` — Vosk resamples in its
  feature pipeline; models don't require 16 kHz input.
- Wrap the read loop: on `OSError`/PortAudio errors, close the stream,
  `pa.terminate()`, re-enumerate with fresh indexes (this is where by-name
  selection pays off), reopen with exponential backoff (0.5 s → 5 s cap),
  and log each attempt. systemd `Restart=` (X4) remains the backstop.

### X7. Web UI v2: settings coverage, auth token, event log

**Why.** Three gaps in the admin story. (1) The hardware/timing tunables
users are told to tune (`STRAT_HOLD`, `STRAT_DIR_KEYS`, `KEY_DOWN_S`,
`WAKE_TIMEOUT`, `COOLDOWN_S`…) live as constants in `voice-keyboard.py` —
the README literally instructs editing source, which contradicts the "edit
everything in the web UI" promise and breaks players who rebind stratagem
input to arrow keys. (2) The UI has zero authentication while being able to
make the device type *arbitrary keystrokes into the gaming PC* — "trusted
LAN" deserves at least a token. (3) There's no visibility: you can't see
what the listener heard or why something didn't fire without a console.

**What.** A `settings` section in `commands.json` (timings, stratagem
hold/direction keys, mute phrases, confidence threshold, tones) edited in a
new UI panel; a shared-secret token on all endpoints; a read-only "recent
events" panel fed by X2's `events.log`. Client-side duplicate-phrase
warnings.

**How.**
- Schema: `{"settings": {...}, "instant": ..., "wake_groups": ...}` with
  defaults and range validation in `vk_config` (e.g. `key_down_s` ∈
  [0.01, 0.5]; `strat_dir_keys` values ∈ `VALID_KEYS`). The listener reads
  settings at load/reload (X5) instead of module constants.
- Auth: on first run generate `secrets.token_urlsafe(32)` into the config;
  print it at webui startup. A minimal `/login` form sets it as a cookie;
  every `/api/*` route checks it with `hmac.compare_digest`. Document that
  `--debug` (Werkzeug debugger) must never be exposed beyond localhost.
- Events panel: `GET /api/log?n=100` returns the JSONL tail; the page polls
  every ~2 s. Duplicate warnings: the server (since N4) rejects duplicates
  that survive JSON encoding, but `collect()` builds JS objects, so two rows
  with the same phrase still silently merge *client-side before POST* — warn
  in the UI when rows share a phrase/wake word. (Live streaming, armed-state
  indicator, and test-fire need a control channel — that's L1.)

### X8. Audible feedback tones

**Why.** The user is in-game, on the PC's screen — the Pi's console is
invisible. Today the only confirmation that "stratagem" armed or "reinforce"
fired is watching the game react (or not). A 50 ms tone in the headset
closes the loop instantly: armed, fired, rejected, muted each get a distinct
sound. Cheapest trust-building feature available, and the headset speaker on
the Pi is otherwise idle.

**What.** Short distinct tones on arm / fire / reject / mute-toggle,
generated locally, with a settings toggle (X7) and graceful no-op when no
output device exists.

**How.** Pre-generate small PCM buffers at startup (`math.sin`, no numpy):
arm = 880 Hz 60 ms, fire = two quick 1200 Hz blips, reject = 220 Hz 100 ms.
Play via a lazily-opened PyAudio output stream (or shell out to `aplay` with
pre-rendered WAVs — simpler, avoids a second PortAudio stream; measure which
behaves better on the Pi). Hook into `Controller._fire`, the arm branch,
X2's rejection path, and X3's toggle. Never let playback errors propagate —
feedback must not break firing.

---

## Later — product maturity and bigger swings

### L1. Unify listener + web UI into one daemon with a control API

**Why.** The two-process, restart-coupled design causes most of the
remaining friction: the web UI can't show live state (armed? what was just
heard?), can't test-fire a command through the real HID path, and can't
show a mic meter — everything crosses a file-and-restart boundary (softened
by X5, not removed). One process with an in-memory control surface makes
all of those one-liners and simplifies deployment to a single systemd unit.

**What.** A single daemon (`vkd`) running the audio loop in a thread and
the web app (Flask behind `waitress`, pure-Python) in the main thread,
sharing the `Controller`; the web UI gains live event streaming, an armed
indicator, a mic level meter, and per-command "Test fire" buttons.
`webui.py` remains as a thin standalone editor or is retired.

**How.** Audio thread owns recognizer + `Keyboard` exclusively; a
`queue.Queue` carries control messages (`reload`, `fire(phrase)`,
`mute/unmute`) processed between audio reads so all HID writes stay on one
thread; a `threading.Lock` guards config swaps. Events publish to an
in-memory ring buffer + queue fan-out backing a Server-Sent-Events endpoint
(`/api/events`) — SSE keeps the frontend dependency-free. Test-fire = POST
`/api/fire {"phrase": ...}` → enqueue → normal `handle()` path, gated
behind X7's auth. Mic meter: RMS of each audio chunk, throttled onto the
event stream. Move the inline `PAGE` string into `templates/` + `static/`
while touching it. Single `vkd.service` replaces the two units.

### L2. Action schema v2: sequences, holds, delays, chat text

**Why.** The action model is one key tap or one stratagem code. Instant
commands are even narrower — a bare key name, so you can't bind an instant
stratagem ("reinforce!" without the wake word) even though the engine could
fire one. Real HD2 play wants more: hold-to-interact keys, paced multi-key
macros, and canned chat lines ("communicate extraction" → Enter, type
"Extracting, regroup!", Enter). The `COMBO`/`TAPS` helpers already hint at
this direction but nothing can reach them from config. Versioning also
fixes a gap the Now tier exposed: when `DEFAULT_CONFIG` changes (as N6's
renames did), an existing `commands.json` keeps the stale values and the
only story is "delete it to re-seed" — a version field plus migrations is
the grown-up answer.

**What.** A versioned schema where every command — instant or wake — maps
to an action; new step kinds `sequence`, `hold` (key + ms), `wait` (ms),
`combo`, and `text`; UI step editor; transparent migration of v1 files.

**How.** Add `"version": 2`; migrate v1 on load (`instant` string →
`{"type": "key"}`), idempotently, keeping N4's validation per step kind.
Extend `action_to_steps()`/`run_steps()` with the new kinds — `hold` =
report(key down), sleep ms, report(up); `wait` = sleep; `text` = per-char
taps, which requires extending `KEYMAP` with punctuation and a shift-bit
lookup for uppercase/symbols (straightforward HID usage-table work). The
web UI renders an action as an ordered step list with add/remove/reorder.
Cap sequence length/duration in validation so a config error can't type
forever (and X3's mute is the runtime abort).

### L3. Loadout profiles

**Why.** A HD2 player brings ~4 stratagems to a mission, but the grammar
always carries all ~40 — every extra active word is a misrecognition
candidate (X2 shrinks by parse state; profiles shrink by *content*).
Profiles also fit the game's structure: a bugs build, a bots build, a
defense build — and, later, other games entirely.

**What.** Multiple named command sets in the config with one active; switch
from the web UI or by voice ("loadout bravo"); the active profile drives
tables and grammar.

**How.** Schema: `{"profiles": {"<name>": {instant, wake_groups}},
"active": "<name>", "settings": {...}}` (settings stay global), with a
v2→v3 migration wrapping the existing tables as profile "default".
Switching = update `active`, persist, rebuild tables/grammar via the X5/X2
reload path. Voice switching uses a reserved wake group ("loadout") whose
command names are the profile names — validated against collisions like
X3's phrases (and `--check-vocab`, so profile names stay pronounceable).
UI: profile dropdown + duplicate-profile button.

### L4. Per-phrase aliases

**Why.** Wake words have aliases; command phrases don't. The 500 kg bomb
needs two duplicate entries ("five hundred", "bomb") that can drift apart.
With the OOV problem now solved by the checker (N6), the remaining value is
*mishearing* tolerance and natural variety: several things you might
actually say for one command ("five hundred", "big bomb", "five k"), or an
alternate phrase when Vosk keeps mishearing the canonical one — currently
impossible without duplicating whole entries.

**What.** An optional `"aliases": [...]` list on every command (instant and
wake-group), expanded at table build; UI gains the same comma-separated
field wake groups already have; defaults deduplicated.

**How.** In `build_tables()`, register each alias as an additional table
key pointing at the same steps, labeled with the canonical name for
logging; include alias words in `build_grammar()` and the OOV check;
validate aliases against the same collision rules as phrases (extend N4's
`owner` map). Migrate the "five hundred"/"bomb" duplicate into one entry
with an alias.

### L5. Composite HID gadget: keyboard + mouse

**Why.** Some HD2 actions are mouse-bound — most notably the emote/comms
wheels, which is why `communicate` currently requires manual key rebinding
in-game. A composite gadget that also exposes a mouse unlocks wheel
selections and scroll actions, closing the gap to "anything you could do by
hand." Speculative payoff, real bring-up cost — firmly Later, after the
keyboard path is rock solid on hardware.

**What.** Extend the shipped gadget script with a second HID function
(relative mouse: buttons, X/Y, wheel) at `/dev/hidg1`; generalize
`Keyboard` into an output device owning both; new step kinds (`wheel`,
`mouse_move`, `mouse_button`) composable in L2 sequences.

**How.** Add `functions/hid.usb1` with a standard 4-byte relative-mouse
report descriptor (3 buttons + X + Y + wheel) alongside the keyboard
function in `setup/create_keyboard_gadget.sh`. Split the output layer:
`HidKeyboard` and `HidMouse` share a report-writing base (including the
non-blocking write guard from N5); `run_steps()` dispatches per step kind.
Emote wheel = hold wheel key (keyboard), mouse-move vector to the sector,
release — per-game tuning that L2's `wait`/`hold` steps and X7's settings
make data, not code. Exploratory footnote: the same composite could expose
UAC2 audio so one headset serves both PC game audio and the Pi's mic —
investigate latency/complexity before committing.

### L6. Restructure into an installable package; code health

**Why.** Three top-level scripts with globals (`INSTANT`, `WAKE_GROUPS`
mutated by `load_commands()`) is right for a prototype and will strain
under X1–X7: the recognizer/grammar lifecycle, settings, event bus, and
daemon threads each want a home with clear seams (X9's tests already push
this way — the import-a-hyphenated-file workaround is the first symptom).
Packaging also unlocks `pip install` + console scripts, which L7 builds on.

**What.** A `voice_keyboard/` package — `config.py`, `parser.py`
(Controller + matching), `hid.py`, `audio.py` (device selection/recovery),
`recognizer.py` (vosk lifecycle: grammar swaps, partials, vocab checks),
`web/` — with console entry points (`vk-listen`, `vk-web`, later `vkd`);
`pyproject.toml`; type hints with mypy and ruff in CI.

**How.** Mechanical extraction along the seams that already exist (the
file's numbered sections name the modules). Replace the table globals with
a `CommandSet` object passed to `Controller` and swapped atomically on
reload — this deletes the `global` statements and makes X5 cleaner. Add
hints module-by-module (config and parser first — they're pure); wire
`mypy --strict` for those modules into X9's CI. Keep the zero-dependency
`--test` path working from a bare checkout: lazy imports stay at the
audio/vosk boundary.

### L7. One-command Pi installer

**Why.** Current setup on a fresh Pi: flash OS, edit two boot files, create
a gadget, install portaudio, pip-install into the right environment,
download and unzip a model, write udev rules, install and enable systemd
units, find the mic name. The Now tier and X4 create these pieces; this
item makes them one command so the next SD card (or the next user) doesn't
relive the scavenger hunt.

**What.** `setup/install.sh`: idempotent, run-as-root installer performing
boot config, gadget + udev + services, a venv with pinned deps, model
download with checksum, mic detection (X6's by-name listing, interactive
pick), and a final self-test; plus an uninstall/upgrade path.

**How.** Plain bash, structured as check-then-do steps so reruns are safe
(skip what's already done; `--force` to redo). Model download from the
official Vosk URL with SHA256 verification into `/opt/voice-keyboard/model`.
Write a `settings` seed with the chosen mic name. Self-test: `--check-vocab`,
a `--test "grenade"` through the real HID device with the user watching a
text editor on the PC, and `systemctl status` checks. Print a summary card:
web UI URL + auth token (X7), journalctl commands, next steps. If demand
justifies it later, bake the same steps into a pi-gen stage for a
flash-and-go SD image — the installer script is the prerequisite either way.

---

## Sequencing notes

- **First Pi session checklist** (everything it needs is now shipped):
  1. Clone the repo on the Pi, install deps
     (`pip install -r requirements.txt`) and the Vosk model (README).
  2. One-time boot config, then `sudo ./setup/create_keyboard_gadget.sh`
     (`setup/README.md`) — enable `vk-gadget.service` if you want it at boot.
  3. `python3 voice-keyboard.py --check-vocab` → expect "Vocabulary check OK".
  4. Cable the **data** port to the PC, open a text editor there,
     `sudo python3 voice-keyboard.py --test "grenade"` → a `g` appears.
  5. `--list-audio`, then go live with `--device N`. In HD2, verify your
     keybinds — and spot-check the stratagem codes against the current game
     patch (they drift with updates and can't be verified from the repo).
- **Dependencies:** X2/X3/X5 share the grammar-swap mechanism — build it
  once (X2) and reuse. X7's settings section is the home for X1/X2/X3/X8
  knobs. L1 unblocks the live-UI features deliberately deferred from X7.
  L2's schema versioning should land before L3 piles profiles on top.
- **Philosophy** (all four now enforced by shipped code, keep it that way):
  wrong keystrokes are worse than no keystrokes; silence is worse than
  failure; the PC must always be releasable; every tunable the README says
  to tune belongs in the config, not the source (X7 finishes this one).
