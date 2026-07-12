# voice-keyboard — Roadmap

*Drafted 2026-07-12, from a full review of `voice-keyboard.py`, `webui.py`, and
`vk_config.py`. Status at time of writing: works in mock mode on a Mac; **not
yet tested on the Pi.***

The roadmap is organized into three horizons:

- **Now** — bugs and blockers. Everything here either breaks the first real
  session on the Pi, crashes the listener, or produces wrong keystrokes. Do
  these before (or during) hardware bring-up.
- **Next** — the improvements that turn a working demo into a reliable
  appliance: latency, misfire resistance, boot-to-ready service management,
  and the feedback loops that make the system trustworthy mid-game.
- **Later** — product maturity: architectural consolidation, a richer action
  model, profiles, and distribution.

Each item has a **Why** (the argument and its priority), a **What** (what
changes), and a **How** (a technical plan).

| ID | Item | Category |
|----|------|----------|
| N1 | Ship the USB HID gadget bring-up kit | Bugfix / blocker |
| N2 | Fix command precedence and word-boundary matching | Bugfix |
| N3 | Hard-fail when `/dev/hidg0` is missing on Linux | Bugfix |
| N4 | Validate config at load; make firing crash-proof | Bugfix |
| N5 | Stuck-key and blocked-write protection | Bugfix |
| N6 | Vocabulary audit + out-of-vocabulary startup check | Bugfix |
| N7 | Housekeeping: port default, stale names, requirements | Bugfix / docs |
| X1 | Cut speech→keystroke latency | Improvement |
| X2 | Misfire hardening: confidence gating + armed-state grammar | Improvement |
| X3 | Voice mute/standby ("cease fire" / "weapons free") | UX |
| X4 | systemd services, udev permissions, boot-to-ready | Improvement |
| X5 | Hot-reload `commands.json` | Improvement |
| X6 | Audio device by name, native sample rate, mic recovery | Improvement |
| X7 | Web UI v2: settings coverage, auth token, event log | UX / Security |
| X8 | Audible feedback tones | UX |
| X9 | Test suite + CI | Tech |
| L1 | Unify listener + web UI into one daemon with a control API | Architecture |
| L2 | Action schema v2: sequences, holds, delays, chat text | Improvement |
| L3 | Loadout profiles | UX |
| L4 | Per-phrase aliases | UX |
| L5 | Composite HID gadget: keyboard + mouse | Idea |
| L6 | Restructure into an installable package; code health | Tech |
| L7 | One-command Pi installer | Tech |

---

## Now — correctness and first-hardware-session blockers

### N1. Ship the USB HID gadget bring-up kit

**Why.** The error message in `Keyboard.open()` tells the user to "Run
create_keyboard_gadget.sh first" — but that script does not exist in the repo,
and the README says gadget setup "is outside this script." Without the gadget,
`/dev/hidg0` never appears and nothing works on the Pi. This is the single
biggest blocker for the first hardware test, and it is exactly the kind of
fiddly, error-prone setup a repo should own rather than delegate. Highest
priority: everything else assumes this works.

**What.** Add `setup/create_keyboard_gadget.sh` (configfs gadget creation), a
`setup/README.md` (or README section) covering boot configuration, and a
oneshot systemd unit so the gadget survives reboots. Document which Pi models
can do gadget mode at all.

**How.**
- Boot config (Raspberry Pi OS Bookworm): add `dtoverlay=dwc2` to
  `/boot/firmware/config.txt` and `modules-load=dwc2` after `rootwait` in
  `/boot/firmware/cmdline.txt`.
- The script: `modprobe libcomposite`, then build the gadget under
  `/sys/kernel/config/usb_gadget/voicekbd/`: set `idVendor`/`idProduct`
  (0x1d6b/0x0104 test IDs are fine), `strings/0x409/*`, one config, and a
  `functions/hid.usb0` with `protocol=1`, `subclass=1`, `report_length=8`, and
  the standard 63-byte boot-keyboard `report_desc` (the canonical blob:
  `05010906a101050719e029e71500250175019508810295017508810395057501050819012905910295017503910395067508150025650507190029658100c0`,
  written with `printf`/`echo -ne`). Finish with `ls /sys/class/udc > UDC`.
  This descriptor matches the 8-byte `[modifier, reserved, k1..k6]` reports
  `Keyboard._report()` already writes.
- Add `setup/vk-gadget.service` (`Type=oneshot`, `RemainAfterExit=yes`,
  `After=systemd-modules-load.service`) so the gadget exists before the
  listener starts (X4 depends on this ordering).
- Docs: gadget mode requires a Pi whose USB data port wires directly to the
  SoC — Pi Zero / Zero 2 W / A+ / 3A+ / 4 / 5 (USB-C). Pi 3B/3B+ cannot do
  it. Note performance expectations: the small Vosk model is comfortable on a
  Zero 2 W or better; the original Zero is too slow. Remind the user to use
  the data port, not PWR.

### N2. Fix command precedence and word-boundary matching

**Why.** This is a live, demonstrable wrong-keystroke bug with the default
config: saying **"stratagem grenade launcher" throws a grenade** instead of
calling in the grenade launcher. `Controller.handle()` checks instant commands
*before* wake-word parsing (`voice-keyboard.py:279` vs `:285`), and
`longest_match()` matches raw substrings, so the instant phrase "grenade"
matches inside "grenade launcher". Wrong output in combat is the worst failure
mode this product has — worse than no output. Substring matching is also a
latent trap for any user-added phrase that contains another phrase.

**What.** Reorder matching so wake-group parsing wins over instant commands,
and match phrases on word (token) boundaries instead of substrings, in both
the armed-completion and instant paths.

**How.**
- Tokenize once in `handle()`: `toks = text.split()`. Replace
  `longest_match(table, text)` with a token-subsequence matcher: a phrase
  matches iff its token list appears contiguously in `toks`; longest phrase
  (in tokens) wins.
- New precedence: (a) armed-group completion, unchanged; (b) wake-word parse —
  scan `toks` for any wake word/alias, and match the group's commands against
  the tokens *after* it (current arm-and-wait behavior when no command
  follows); (c) instant commands, only if no wake word appeared in the
  utterance.
- Keep the existing behavior where a fire clears the armed state and where an
  utterance that arms a group returns immediately.
- Add regression tests (see X9): "stratagem grenade launcher" fires the
  stratagem; "grenade" alone still fires instantly; "hellbomb" vs "bomb"
  longest-match; armed "communicate" followed by "stratagem airstrike" still
  re-parses the new wake word.

### N3. Hard-fail when `/dev/hidg0` is missing on Linux

**Why.** `main()` computes `mock = args.mock or sys.platform != "linux" or not
os.path.exists(HID_DEVICE)` (`voice-keyboard.py:381`). On the Pi, a broken or
forgotten gadget setup prints one notice line and then happily runs in mock
mode — the service looks alive, the console says "heard: reinforce", and the
game receives nothing. On test day (and forever after, under systemd where
nobody watches stdout) this soft fallback converts a configuration error into
a silent mystery. The `sys.exit` branch inside `Keyboard.open()` that was
meant to catch this is currently unreachable, because `mock` is already true
whenever the path is missing.

**What.** On Linux, a missing `/dev/hidg0` becomes a fatal startup error
pointing at the gadget script/unit from N1, unless `--mock` is passed
explicitly. Auto-mock remains the default only on non-Linux platforms.

**How.** Change the mock decision to: `--mock` → mock; non-Linux → auto-mock
with the current notice; Linux + device missing → `sys.exit()` with a message
naming `setup/create_keyboard_gadget.sh` and the systemd unit, and mentioning
`--mock` for desktop-Linux testing. Fold the now-dead error branch in
`Keyboard.open()` into this check (open failures — permissions — get their own
clear message pointing at the udev rule from X4).

### N4. Validate config at load; make firing crash-proof

**Why.** `vk_config.load_config()` normalizes but never calls
`validate_config()` — validation only runs on *save*. A hand-edited
`commands.json` therefore loads happily and detonates at the worst possible
moment, mid-game, at fire time: an unknown key name raises `ValueError` in
`keycode()`; a lowercase stratagem code (`"u d r l u"` — which
`_check_strat()` would even accept, since it uppercases only for comparison)
raises `KeyError` at `STRAT_DIR_KEYS[d]` (`voice-keyboard.py:212`); an
`aliases` value that is a string instead of a list makes `build_tables()`
crash at startup; a corrupt JSON file kills the listener with a raw traceback.
None of these should be able to take down the listener once it is running.

**What.** Validate and canonicalize on every load path (listener startup, web
UI GET/POST); make `run_steps()` unable to crash the listen loop; handle
corrupt JSON gracefully; reject duplicate/colliding names.

**How.**
- In `_normalize()`, canonicalize: phrases/wake words lowercased and
  whitespace-collapsed (match `normalize()`), key values uppercased, strat
  codes uppercased with commas converted to spaces, `aliases` coerced to a
  list of non-empty strings.
- Call `validate_config()` from `load_config()`. On failure in the listener:
  exit with the same human-readable message the web UI shows. In `webui.py`,
  catch broad exceptions in `post_config()`/`get_config()` and return 400
  rather than a Werkzeug 500 page (a malformed payload like
  `{"wake_groups": {"x": 5}}` currently reaches `_normalize()` and raises
  `AttributeError`).
- Corrupt JSON: catch `json.JSONDecodeError` in `load_config()`, rename the
  bad file to `commands.json.bad-<timestamp>`, reseed defaults, and print a
  loud warning telling the user their edits are preserved in the renamed file.
- Extend `validate_config()` to reject cross-table collisions that
  `build_tables()` currently resolves by silent overwrite: an alias equal to
  another group's wake word (or alias), and a wake word equal to an instant
  phrase (which, after N2's precedence fix, would shadow the instant command).
- Belt-and-braces: wrap the body of `Keyboard.run_steps()` in
  `try/except Exception` that logs the offending step and continues listening
  (with `finally: self.release()` — see N5).

### N5. Stuck-key and blocked-write protection

**Why.** `stratagem()` holds CTRL across a multi-second key sequence. If the
process dies between the press and the release — a crash from N4's bugs, a
`kill`, a systemd restart, an unplugged mic raising mid-sequence — **the
gaming PC is left with CTRL held down** until the gadget resets. A stuck
modifier on the host is uniquely nasty to debug from the couch. Separately,
writes to `/dev/hidg0` block indefinitely when the host stops polling (PC
asleep, cable half-out), which would freeze the listener with no diagnostic.

**What.** Guarantee an all-keys-up report on every exit path, and make HID
writes non-blocking with a sensible degradation when the host is away.

**How.**
- Wrap `run_steps()` in `try/finally: self.release()` so any exception
  releases held modifiers.
- Register `atexit.register(kbd.release)` and install `SIGTERM`/`SIGINT`
  handlers that release and exit cleanly (systemd sends SIGTERM on stop;
  KeyboardInterrupt already covers Ctrl-C interactively).
- Open the device with `os.open(path, os.O_RDWR | os.O_NONBLOCK)` wrapped in a
  file object (or keep `open()` and set `O_NONBLOCK` via `fcntl`). On
  `BlockingIOError`/`EAGAIN` during a write, treat it as "host not polling":
  abort the current step sequence, log one line ("PC not accepting input —
  asleep or disconnected?"), and drop back to listening rather than freezing.
  Retry opening/writing on the next fire.

### N6. Vocabulary audit + out-of-vocabulary startup check

**Why.** `build_grammar()` locks Vosk to the command words, but a grammar word
that is not in the model's lexicon is silently dropped by Kaldi (at most a
stderr warning) — the phrase becomes **unrecognizable and nothing in the UX
says so**. Several defaults are likely out-of-vocabulary for
`vosk-model-small-en-us-0.15`: `hellbomb`, `railcannon`, probably `ems`, and
the deliberately misspelled alias `strategem` (an OOV alias is dead weight —
Vosk can only ever emit in-lexicon spellings). The user would discover this on
the Pi as "some commands just never work," which is corrosive to trust and
expensive to debug by trial and error.

**What.** Audit every default phrase against the small model, rename the
losers to in-vocabulary word sequences (`hellbomb` → `hell bomb`,
`railcannon` → `rail cannon`, `ems` → e.g. `stun strike` — pick natural
words), drop useless aliases, and add an automated OOV check so user-added
phrases get flagged at startup instead of failing silently.

**How.**
- Vosk's C API exposes `vosk_model_find_word()` (returns −1 for OOV). If the
  installed Python wrapper doesn't surface it as a method, call it through the
  binding's cffi handle; if that proves brittle across vosk versions, fall
  back to parsing the model's `graph/words.txt` when present.
- At `listen_loop()` startup, check every grammar word and print a prominent
  warning listing unrecognizable phrases and which command they belong to.
  Add a `--check-vocab` CLI flag that runs only this check and exits (useful
  after editing commands), and surface the same list in the web UI later (X7).
- While auditing, verify the stratagem codes themselves against the current
  HD2 patch — codes drift with game updates, and a wrong code fires the wrong
  stratagem (note the source/date of the table in `vk_config.py`).

### N7. Housekeeping: port default, stale names, requirements

**Why.** Small inconsistencies, but each one costs the user real time on
setup day. The web UI docstring and README say the server runs on **5311**;
the actual argparse default is **4311** (`webui.py:430`) — the documented URL
simply won't load. The `voice-keyboard.py` docstring still calls the file
`helldivers_voice.py` and shows commands under that name. There is no
`requirements.txt`, so Pi installation is a scavenger hunt through the README.

**What.** One consistency pass: make the port default 5311 everywhere (the
value all the docs agree on), fix the docstring filename and examples, and add
dependency manifests.

**How.** Change `webui.py`'s `--port` default to 5311; update the docstring in
`voice-keyboard.py` (lines 2–29) to the real filename; add `requirements.txt`
(`vosk`, `pyaudio`, with a comment that they're only needed for live listening)
and `requirements-web.txt` (`flask`) — or a single file with comments, given
the deliberate lazy imports that keep `--test` dependency-free. Pin known-good
versions for the Pi (e.g. `vosk>=0.3.45` once X1/X2 rely on its endpointer and
grammar APIs).

---

## Next — from working demo to reliable appliance

### X1. Cut speech→keystroke latency

**Why.** Latency is *the* quality metric for this product: in a horde shooter,
"stim" needs to land now, not in a second and a half. Today a command waits on
(a) 250 ms audio chunks (`stream.read(4000)` at 16 kHz,
`frames_per_buffer=8000`), and (b) Vosk's end-of-utterance silence detection
(~0.5–0.8 s) before `AcceptWaveform()` returns a final result — roughly 0.6–1 s
of avoidable delay before the first HID report, worst exactly when the user is
panicking and speaking fast. This is the highest-value improvement after the
Now bugs.

**What.** Fire instant commands from *partial* recognition results, shrink the
audio buffering, and tighten Vosk's endpointing so wake-flow finals arrive
sooner.

**How.**
- Reduce chunking: `frames_per_buffer=1600`, `stream.read(1600)` (100 ms);
  profile CPU on the target Pi before going lower (50 ms is realistic on a
  Zero 2 W with the small model).
- Partial fast path: when `AcceptWaveform()` returns false, parse
  `rec.PartialResult()`. If a complete instant phrase (token-boundary match,
  per N2) appears in the partial, fire immediately, then call `rec.Reset()` so
  the pending final can't double-fire, and rely on `COOLDOWN_S` as a second
  guard. To avoid acting on decoder flicker, require the same match in two
  consecutive partials (adds ≤100 ms). Start with instant commands only — they
  are the panic buttons; wake flows keep using finals until this is proven.
- Endpointing: with vosk ≥ 0.3.45, use `SetEndpointerMode(...SHORT)` or
  `SetEndpointerDelays()` to shorten trailing-silence detection for finals.
- Instrument first: log timestamps (audio-chunk arrival → recognition → fire)
  so before/after numbers are real. Target: instant commands ≤300 ms from end
  of word; wake commands under ~700 ms.

### X2. Misfire hardening: confidence gating + armed-state grammar

**Why.** The flip side of X1: a voice keyboard that occasionally fires the
*wrong* stratagem teaches the user to stop trusting it. Two cheap levers exist.
First, `rec.SetWords(True)` is already enabled but the per-word confidences in
the result JSON are ignored. Second, the grammar always contains all ~90 words
of every group; while armed for "stratagem," words from "communicate" and the
instant table are still active and confusable. Shrinking the active vocabulary
to the current parse state is a large accuracy win for free.

**What.** Reject low-confidence finals instead of firing them; switch the
recognizer to the armed group's vocabulary while armed; log every decision so
tuning is data-driven.

**How.**
- Confidence gate: average (or min) the `conf` values in
  `json.loads(rec.Result())["result"]` for the tokens that matched the phrase;
  below a threshold (start ~0.7, make it a setting in X7), don't fire — log
  `rejected: <phrase> conf=<x>`. Partials carry no confidences, so the X1 fast
  path instead relies on exact token match + double-partial confirmation.
- Dynamic grammar: on arming, swap to a grammar of just that group's command
  words + `[unk]`; on fire/timeout, swap back to the idle grammar (wake words +
  instant phrases). Use `rec.SetGrammar()` where the installed vosk exposes
  it; otherwise recreate `KaldiRecognizer` (cheap — the `Model` stays loaded).
  Track the armed-timeout expiry in the loop so the grammar reverts even when
  the user says nothing.
- Structured event log (also feeds X7): append JSONL records
  `{ts, heard, partial|final, matched, action, conf, fired|rejected|armed}` to
  a size-capped `events.log`.

### X3. Voice mute/standby ("cease fire" / "weapons free")

**Why.** The mic is always hot. Say "grenade" to a teammate on voice chat and
the Pi throws one. Every real session includes talking, so accidental fires
are a *when*, not an *if* — this is the missing control that makes the system
livable, and it is small to build.

**What.** A built-in standby toggle: a mute phrase stops all firing, an unmute
phrase restores it; state is visible (console, event log, later the web UI and
a tone from X8). Optionally a GPIO button/LED for a physical override.

**How.**
- Add reserved phrases (defaults `"cease fire"` → standby, `"weapons free"` →
  active) stored in a new `settings` section of `commands.json` (X7 introduces
  the section); validate they don't collide with command phrases.
- Implement standby *via the grammar*, not just a flag: while muted, rebuild
  the grammar to contain only the unmute phrase + `[unk]` (mechanism shared
  with X2). This makes false fires while chatting literally impossible rather
  than merely filtered, and it's more robust than gating in `handle()`.
- Optional hardware: `gpiozero.Button` toggling the same state and an LED
  reflecting it (guard the import so non-Pi platforms skip it).

### X4. systemd services, udev permissions, boot-to-ready

**Why.** The end state is an appliance: plug the Pi into the PC, put on the
headset, play. That requires the listener (and web UI) to start at boot,
restart on failure, and log somewhere inspectable — and it should not run as
root just to write to `/dev/hidg0`. This is also the backstop for X6's
recovery story (crash → systemd restarts → back in the fight).

**What.** `voice-keyboard.service` and `vk-webui.service` units, ordered after
N1's `vk-gadget.service`; a udev rule granting a dedicated group access to the
HID device; install docs (superseded by L7's installer).

**How.**
- udev: `/etc/udev/rules.d/99-hidg.rules` with
  `KERNEL=="hidg[0-9]*", MODE="0660", GROUP="voicekbd"`; create the group, add
  the service user to it (plus `audio` for the mic).
- `voice-keyboard.service`: `After=vk-gadget.service sound.target`,
  `Requires=vk-gadget.service`, `User=<user>`, `Restart=on-failure`,
  `RestartSec=2`, `WorkingDirectory=` the repo, `ExecStart=python3
  voice-keyboard.py --device-name '<mic>'` (X6). Stdout/err go to journald;
  document `journalctl -u voice-keyboard -f` as the debugging front door.
  SIGTERM handling from N5 makes stops clean (no stuck keys).
- `vk-webui.service`: plain `multi-user.target` unit, enabled optionally.

### X5. Hot-reload `commands.json`

**Why.** The web UI's "Deploy Changes" doesn't deploy — edits take effect
"next time voice-keyboard.py restarts," which under X4 means ssh-ing in to
`systemctl restart`. The edit→try loop is the core tuning workflow (rename a
phrase Vosk mishears, adjust a key, retry), and today it has a manual restart
in the middle. Cheap to fix, large quality-of-life gain.

**What.** The listener notices config changes within ~a second and rebuilds
its tables and grammar; the web UI copy changes from "takes effect on restart"
to "live."

**How.** The listen loop is single-threaded — reloading between reads is
race-free. Each loop iteration (≤10×/s after X1), `os.stat(CONFIG_PATH)` and
compare `st_mtime_ns` (debounce ~0.5 s to let `os.replace()` settle — the
atomic write in `save_config()` makes torn reads impossible). On change:
`load_commands()`, rebuild the idle grammar, swap the recognizer (mechanism
from X2), clear any armed state, print/log "commands reloaded (N commands)".
Also handle `SIGHUP` → force reload, for scripted edits. If a reload fails
N4's validation, keep the old tables and log the error — never kill a running
session over a bad edit.

### X6. Audio device by name, native sample rate, mic recovery

**Why.** Three real-world Pi failure modes. (1) PyAudio device *indexes* are
not stable across boots or replugs, so `--device 1` in a systemd unit will
eventually select the wrong device. (2) `listen_loop()` hardcodes 16 kHz; a
USB headset that only does 44.1/48 kHz fails to open with a cryptic PortAudio
error. (3) If the headset is unplugged or hiccups, `stream.read()` raises and
the listener dies mid-mission.

**What.** Select the mic by name substring, open it at its native rate, and
survive device loss with automatic reconnection.

**How.**
- `--device-name <substr>` (case-insensitive match against
  `get_device_info_by_index()['name']`, error listing candidates on no/multi
  match); keep `--device N` for explicitness. Prefer name in docs and units.
- Query `defaultSampleRate`, open the stream at that rate, and pass the same
  rate to `KaldiRecognizer(model, rate, grammar)` — Vosk resamples in its
  feature pipeline; models don't require 16 kHz input.
- Wrap the read loop: on `OSError`/PortAudio errors, close the stream,
  `pa.terminate()`, re-enumerate with fresh indexes (this is where by-name
  selection pays off), reopen with exponential backoff (0.5 s → 5 s cap), and
  log each attempt. systemd `Restart=` (X4) remains the backstop for
  unrecoverable states.

### X7. Web UI v2: settings coverage, auth token, event log

**Why.** Three gaps in the admin story. (1) The hardware/timing tunables that
users are told to tune (`STRAT_HOLD`, `STRAT_DIR_KEYS`, `KEY_DOWN_S`,
`WAKE_TIMEOUT`, `COOLDOWN_S`…) live as constants in `voice-keyboard.py` — the
README literally instructs editing source, which contradicts the "edit
everything in the web UI" promise and breaks players who rebind stratagem
input to arrow keys. (2) The UI has zero authentication while being able to
make the device type *arbitrary keystrokes into the gaming PC* — "trusted LAN"
deserves at least a token. (3) There's no visibility: you can't see what the
listener heard or why something didn't fire without a console.

**What.** A `settings` section in `commands.json` (timings, stratagem hold/
direction keys, mute phrases, confidence threshold, tones) edited in a new UI
panel; a shared-secret token on all endpoints; a read-only "recent events"
panel fed by X2's `events.log`. Client-side duplicate-phrase warnings.

**How.**
- Schema: `{"settings": {...}, "instant": ..., "wake_groups": ...}` with
  defaults and range validation in `vk_config` (e.g. `key_down_s` ∈
  [0.01, 0.5]; `strat_dir_keys` values ∈ `VALID_KEYS`). The listener reads
  settings at load/reload (X5) instead of module constants; per-command
  cooldown can ride along later.
- Auth: on first run generate `secrets.token_urlsafe(32)` into the config;
  print it at webui startup. A minimal `/login` form sets it as a cookie;
  every `/api/*` route checks it with `hmac.compare_digest`. Document that
  `--debug` (Werkzeug debugger) must never be exposed beyond localhost.
- Events panel: `GET /api/log?n=100` returns the JSONL tail; the page polls
  every ~2 s. Duplicate detection: `collect()` builds JS objects, so duplicate
  phrases silently overwrite *client-side* before the server can see them —
  warn in the UI when two rows share a phrase/wake word. (Live streaming,
  armed-state indicator, and test-fire need a control channel — that's L1.)

### X8. Audible feedback tones

**Why.** The user is in-game, on the PC's screen — the Pi's console is
invisible. Today the only confirmation that "stratagem" armed or "reinforce"
fired is watching the game react (or not). A 50 ms tone in the headset closes
the loop instantly: armed, fired, rejected, muted each get a distinct sound.
This is the cheapest trust-building feature available, and the headset speaker
connected to the Pi is otherwise idle.

**What.** Short distinct tones on arm / fire / reject / mute-toggle, generated
locally, with a settings toggle (X7) and graceful no-op when no output device
exists.

**How.** Pre-generate small PCM buffers at startup (`math.sin`, no numpy
needed): e.g. arm = 880 Hz 60 ms, fire = two quick 1200 Hz blips, reject = 220
Hz 100 ms. Play via a PyAudio output stream opened lazily on the headset
device (or shell out to `aplay` with pre-rendered WAVs — simpler and avoids a
second PortAudio stream; measure which behaves better on the Pi). Hook the
calls into `Controller._fire`, the arm branch, X2's rejection path, and X3's
toggle. Never let playback errors propagate — feedback must not break firing.

### X9. Test suite + CI

**Why.** The parser precedence bug (N2) is exactly the class of regression a
test would have caught, and the config layer now (post-N4) has real validation
logic worth locking down. The core is almost entirely pure logic with
deliberate lazy imports — cheap to test without vosk/pyaudio installed. As the
Next-tier features land (partials, hot reload, settings), a safety net stops
each one from re-breaking matching semantics.

**What.** pytest coverage of the parser, config, grammar, and HID byte
encoding; ruff linting; GitHub Actions running both on pushes.

**How.**
- The hyphenated filename can't be imported (`import voice-keyboard` is a
  syntax error): rename to `voice_keyboard.py` and keep a thin
  `voice-keyboard.py` shim (or a console script via L6) so documented commands
  keep working.
- Testability seams: inject a clock into `Controller` (`now_fn=time.time`
  default) so wake-timeout/cooldown tests don't sleep; a `FakeKeyboard`
  records `run_steps` calls.
- Cases: N2 regression matrix (precedence, token boundaries, longest match,
  alias resolution, armed-timeout expiry, cooldown); `vk_config` matrix (bad
  key, lowercase strat, string aliases, duplicate/collision rejection, corrupt
  JSON recovery, canonicalization round-trip); `build_grammar()` contents;
  HID report bytes by pointing `Keyboard` at a `BytesIO` — assert exact 8-byte
  sequences for `tap` and a full `stratagem`, including the all-zero release
  reports (this pins the stuck-key fix from N5); `webui` via Flask's
  `test_client` (GET/POST round-trip, invalid payload → 400, auth required).
- CI: Actions matrix on Python 3.11 (Pi OS Bookworm) and 3.13; `ruff check` +
  `pytest`. No audio deps needed — preserve the lazy-import property.

---

## Later — product maturity and bigger swings

### L1. Unify listener + web UI into one daemon with a control API

**Why.** The two-process, restart-coupled design causes most of the remaining
friction: the web UI can't show live state (armed? what was just heard?),
can't test-fire a command through the real HID path, and can't show a mic
meter — everything crosses a file-and-restart boundary (softened by X5, not
removed). One process with an in-memory control surface makes all of those
one-liners and simplifies deployment to a single systemd unit.

**What.** A single daemon (`vkd`) running the audio loop in a thread and the
web app (Flask behind `waitress`, pure-Python) in the main thread, sharing the
`Controller`; the web UI gains live event streaming, an armed indicator, a mic
level meter, and per-command "Test fire" buttons. `webui.py` remains as a
thin standalone editor or is retired.

**How.** Audio thread owns recognizer + `Keyboard` exclusively; a
`queue.Queue` carries control messages (`reload`, `fire(phrase)`,
`mute/unmute`) processed between audio reads so all HID writes stay on one
thread; a `threading.Lock` guards config swaps. Events publish to an
in-memory ring buffer + `queue` fan-out backing a Server-Sent-Events endpoint
(`/api/events`) — SSE keeps the frontend dependency-free (no websockets lib).
Test-fire = POST `/api/fire {"phrase": ...}` → enqueue → normal `handle()`
path, gated behind X7's auth. Mic meter: RMS of each audio chunk, throttled
onto the event stream. Move the inline `PAGE` string into `templates/` +
`static/` while touching it. Single `vkd.service` replaces the two units.

### L2. Action schema v2: sequences, holds, delays, chat text

**Why.** The action model is one key tap or one stratagem code. Instant
commands are even narrower — a bare key name, so you can't bind an instant
stratagem ("reinforce!" without the wake word) even though the engine could
fire one. Real HD2 play wants more: hold-to-interact keys, paced multi-key
macros, and canned chat lines ("communicate extraction" → Enter, type
"Extracting, regroup!", Enter). The `COMBO`/`TAPS` helpers already hint at
this direction but nothing can reach them from config.

**What.** A versioned schema where every command — instant or wake — maps to
an action; new step kinds `sequence`, `hold` (key + ms), `wait` (ms), `combo`,
and `text`; UI step editor; transparent migration of v1 files.

**How.** Add `"version": 2`; migrate v1 on load (`instant` string → `{"type":
"key"}`), idempotently, keeping N4's validation per step kind. Extend
`action_to_steps()`/`run_steps()` with the new kinds — `hold` = report(key
down), sleep ms, report(up); `wait` = sleep; `text` = per-char taps, which
requires extending `KEYMAP` with punctuation and a shift-bit lookup for
uppercase/symbols (straightforward HID usage-table work). The web UI renders
an action as an ordered step list with add/remove/reorder. Cap sequence
length/duration in validation so a config error can't type forever (and X3's
mute is the runtime abort).

### L3. Loadout profiles

**Why.** A HD2 player brings ~4 stratagems to a mission, but the grammar
always carries all ~40 — every extra active word is a misrecognition
candidate (X2 shrinks by parse state; profiles shrink by *content*). Profiles
also fit the game's structure: a bugs build, a bots build, a defense build —
and, later, other games entirely.

**What.** Multiple named command sets in the config with one active; switch
from the web UI or by voice ("loadout bravo"); the active profile drives
tables and grammar.

**How.** Schema: `{"profiles": {"<name>": {instant, wake_groups}}, "active":
"<name>", "settings": {...}}` (settings stay global), with a v2→v3 migration
wrapping the existing tables as profile "default". Switching = update
`active`, persist, rebuild tables/grammar via the X5/X2 reload path. Voice
switching uses a reserved wake group ("loadout") whose command names are the
profile names — validated against collisions like X3's phrases. UI: profile
dropdown + duplicate-profile button (start from a copy, tweak four
stratagems).

### L4. Per-phrase aliases

**Why.** Wake words have aliases; command phrases don't. Today the 500 kg
bomb needs two duplicate entries ("five hundred", "bomb") that can drift
apart, and N6's OOV renames force awkward canonical names when a user might
prefer several natural things to say ("five hundred", "big bomb", "five k").
Alternate pronunciations are the cheap fix for phrases Vosk keeps mishearing —
currently impossible without duplicating whole entries.

**What.** An optional `"aliases": [...]` list on every command (instant and
wake-group), expanded at table build; UI gains the same comma-separated field
wake groups already have; defaults deduplicated.

**How.** In `build_tables()`, register each alias as an additional table key
pointing at the same steps, labeled with the canonical name for logging;
include alias words in `build_grammar()` and N6's OOV check; validate aliases
against the same collision rules as phrases. Migrate the "five hundred"/
"bomb" duplicate into one entry with an alias.

### L5. Composite HID gadget: keyboard + mouse

**Why.** Some HD2 actions are mouse-bound — most notably the emote/comms
wheels, which is why `communicate` currently requires manual key rebinding
in-game. A composite gadget that also exposes a mouse unlocks wheel
selections and scroll actions, closing the gap to "anything you could do by
hand." Speculative payoff, real bring-up cost — firmly Later, after the
keyboard path is rock solid.

**What.** Extend N1's gadget with a second HID function (relative mouse:
buttons, X/Y, wheel) at `/dev/hidg1`; generalize `Keyboard` into an output
device owning both; new step kinds (`wheel`, `mouse_move`, `mouse_button`)
composable in L2 sequences.

**How.** Add `functions/hid.usb1` with a standard 4-byte relative-mouse
report descriptor (3 buttons + X + Y + wheel) alongside the keyboard function
under the same config. Split the output layer: `HidKeyboard` and `HidMouse`
share a report-writing base; `run_steps()` dispatches per step kind. Emote
wheel = hold wheel key (keyboard), mouse-move vector to the sector, release —
needs per-game tuning, which L2's `wait`/`hold` steps and X7's settings make
data, not code. Exploratory footnote: the same composite could expose UAC2
audio so one headset serves both PC game audio and the Pi's mic — investigate
latency/complexity before committing; it may not be worth it.

### L6. Restructure into an installable package; code health

**Why.** Three top-level scripts with globals (`INSTANT`, `WAKE_GROUPS`
mutated by `load_commands()`) is right for a prototype and will strain under
X1–X7: the recognizer/grammar lifecycle, settings, event bus, and daemon
threads each want a home with clear seams (X9's tests already push this way).
Packaging also unlocks `pip install` + console scripts, which L7 builds on.

**What.** A `voice_keyboard/` package — `config.py`, `parser.py` (Controller +
matching), `hid.py`, `audio.py` (device selection/recovery), `recognizer.py`
(vosk lifecycle: grammar swaps, partials), `web/` — with console entry points
(`vk-listen`, `vk-web`, later `vkd`); `pyproject.toml`; type hints with mypy
and ruff in CI.

**How.** Mechanical extraction along the seams that already exist (file
sections 1–7 name the modules). Replace the table globals with a `CommandSet`
object passed to `Controller` and swapped atomically on reload — this deletes
the `global` statements and makes X5 cleaner. Add hints module-by-module
(config and parser first — they're pure); wire `mypy --strict` for those
modules into X9's CI. Keep the zero-dependency `--test` path working from a
bare checkout: lazy imports stay at the audio/vosk boundary.

### L7. One-command Pi installer

**Why.** Current setup on a fresh Pi: flash OS, edit two boot files, create a
gadget, install portaudio, pip-install into the right environment, download
and unzip a model, write udev rules, install and enable three systemd units,
find the mic name. Every step is a place to lose a future user (or yourself,
on the next SD card). The Now/Next items create these pieces; this item makes
them one command.

**What.** `setup/install.sh`: idempotent, run-as-root installer that performs
boot config (N1), gadget + udev + services (N1/X4), a venv with pinned deps
(N7/L6), model download with checksum, mic detection (X6's by-name listing,
interactive pick), and a final self-test; plus an uninstall/upgrade path.

**How.** Plain bash, structured as check-then-do steps so reruns are safe
(skip what's already done; `--force` to redo). Model download from the
official Vosk URL with SHA256 verification into `/opt/voice-keyboard/model`.
Write a `settings` seed with the chosen mic name. Self-test: `--check-vocab`
(N6), a `--test "stratagem reinforce"` through the real HID device with the
user watching a text editor on the PC, and `systemctl status` checks. Print a
summary card: web UI URL + auth token (X7), journalctl commands, next steps.
If demand justifies it later, bake the same steps into a pi-gen stage for a
flash-and-go SD image — the installer script is the prerequisite either way.

---

## Sequencing notes

- **Before the first Pi session:** N1 is the hard blocker; N3 and N5 prevent
  the two most confusing/dangerous failure modes on hardware (silent mock,
  stuck CTRL); N7's port fix avoids a dumb detour. N2/N4/N6 are testable in
  mock mode on the Mac today.
- **Dependencies:** X2/X3/X5 share the grammar-swap mechanism — build it once
  (X2) and reuse. X7's settings section is the home for X1/X2/X3/X8 knobs.
  L1 unblocks the live-UI features deliberately deferred from X7. L2's schema
  versioning should land before L3 piles profiles on top.
- **Philosophy:** wrong keystrokes are worse than no keystrokes (N2, X2);
  silence is worse than failure (N3, N6, X7's log); the PC must always be
  releasable (N5); and every tunable the README says to tune belongs in the
  config, not the source (X7).
