# voice-keyboard

Voice-controlled USB keyboard for **Helldivers 2** (PC).

Speak a command, and a Raspberry Pi acting as a USB HID keyboard taps the keys
on your gaming PC — call in stratagems, throw a grenade, or stim, all hands-free.
Recognition runs **offline** via [Vosk](https://alphacephei.com/vosk/) and is
locked to a small game vocabulary for reliability.

```
USB headset → Vosk (offline, vocabulary-locked) → command parser
            → USB HID keyboard reports → your gaming PC
```

## How it works

The Pi connects to your PC over USB and pretends to be a keyboard. It never
touches the game directly — it just types the keys you would have pressed, so
the game can't tell the difference and no PC-side software is required.

You can also run everything on a Mac/PC in **mock mode**, where it prints the
keystrokes it *would* send instead of sending them — perfect for testing
recognition and tuning commands without any hardware.

## Commands

There are two kinds:

### 1. Wake-word commands

Say a **wake word**, then a **command word**. The two can be in one breath or
split across a short pause (within `WAKE_TIMEOUT`, default 3s).

```
"stratagem reinforce"        → holds CTRL, taps U D R L U, releases CTRL
"stratagem five hundred"     → Eagle 500kg bomb
"communicate affirmative"    → taps your in-game affirmative bind
```

- **`stratagem <name>`** — fires a standard HD2 stratagem code (see full list
  below).
- **`communicate <name>`** — taps a key you've bound in-game (see full list
  below).

All commands — these and the instant ones below — are editable without touching
code via the [web UI](#editing-commands) or `commands.json`.

#### Stratagems (`stratagem <name>`)

**Mission / general**

| Say | Stratagem | Code |
|---|---|---|
| `reinforce` | Reinforce | U D R L U |
| `resupply` | Resupply | D D U R |
| `sos` | SOS Beacon | U D R U |
| `hell bomb` | Hellbomb | D U L D U R D U |

**Eagle (airstrikes)**

| Say | Stratagem | Code |
|---|---|---|
| `airstrike` | Eagle Airstrike | U R D R |
| `cluster` | Eagle Cluster Bomb | U R D D R |
| `napalm` | Eagle Napalm Airstrike | U R D U |
| `smoke` | Eagle Smoke Strike | U R U D |
| `rockets` | Eagle 110mm Rocket Pods | U R U L |
| `strafe` | Eagle Strafing Run | U R R |
| `five hundred` / `bomb` | Eagle 500kg Bomb | U R D D D |

**Orbital**

| Say | Stratagem | Code |
|---|---|---|
| `precision` | Orbital Precision Strike | R R U |
| `rail cannon` | Orbital Railcannon Strike | R U D D R |
| `orbital laser` | Orbital Laser | R D U R D |
| `gatling barrage` | Orbital Gatling Barrage | R D L U U |
| `gas` | Orbital Gas Strike | R R D R |
| `ems` | Orbital EMS Strike | R R L D |

**Support weapons**

| Say | Stratagem | Code |
|---|---|---|
| `machine gun` | Machine Gun | D L D U R |
| `stalwart` | Stalwart | D L D U U L |
| `anti material` | Anti-Materiel Rifle | D L R U D |
| `expendable` | EAT-17 | D D L U R |
| `recoil` | Recoilless Rifle | D L R R L |
| `flamethrower` | Flamethrower | D L U D U |
| `auto cannon` | Autocannon | D L D U U R |
| `rail gun` | Railgun | D R D U L R |
| `spear` | Spear | D D U D D |
| `quasar` | Quasar Cannon | D D U L R |
| `grenade launcher` | Grenade Launcher | D L U U D |
| `laser cannon` | Laser Cannon | D L D U L |
| `arc thrower` | Arc Thrower | D R D U L L |

**Backpacks**

| Say | Stratagem | Code |
|---|---|---|
| `jump pack` | Jump Pack | D U U D U |
| `supply pack` | Supply Pack | D L D U U D |
| `guard dog` | Guard Dog | D U L U R D |
| `shield pack` | Shield Generator Pack | D U L R L R |

**Sentries / emplacements**

| Say | Stratagem | Code |
|---|---|---|
| `machine gun sentry` | Machine Gun Sentry | D U R R U |
| `gatling sentry` | Gatling Sentry | D U R L |
| `mortar sentry` | Mortar Sentry | D U R R D |
| `auto cannon sentry` | Autocannon Sentry | D U R U L U |
| `rocket sentry` | Rocket Sentry | D U R R L |
| `tesla` | Tesla Tower | D U R U L R |

#### Communications (`communicate <name>`)

These tap a key you bind in-game — adjust them in the web UI or `commands.json`
to match your binds. Defaults:

| Say | Default key |
|---|---|
| `ping` | Q |
| `affirmative` | F1 |
| `negative` | F2 |
| `hello` | F3 |
| `thank you` | F4 |
| `follow` | F5 |
| `rally` | F6 |

### 2. Instant commands

Single words/phrases that fire immediately — **no wake word**:

```
"grenade"   "primary"   "secondary"   "support"   "stim stim"
```

Edit these in the [web UI](#editing-commands) or `commands.json`.

## Quick start

### Testing on a Mac/PC (no Pi, no HID device)

Mock mode turns on automatically on non-Linux platforms. (On desktop Linux,
pass `--mock` — on Linux a missing `/dev/hidg0` is treated as an error so a
broken Pi setup can't silently pretend to work.)

```bash
# Fire a single phrase through the parser — no mic, no dependencies needed:
python3 voice-keyboard.py --test "stratagem reinforce"

# Live: speak into your mic, watch the keystrokes print to stdout:
python3 voice-keyboard.py --list-audio        # find your mic index
python3 voice-keyboard.py                      # or: --device N
```

### Running on the Pi (real keyboard output)

One-time first: set up the USB HID gadget — see [Hardware](#hardware-pi-setup)
and [`setup/README.md`](setup/README.md). Then:

```bash
sudo python3 voice-keyboard.py --list-audio                          # find your mic
sudo python3 voice-keyboard.py --device 1 --test "stratagem reinforce"  # fire once
sudo python3 voice-keyboard.py --device 1                            # live listening
```

Run with `sudo`, or give your user write access to `/dev/hidg0`.

## Installation

### Dependency-free path

The `--test` one-shot path uses only the Python standard library — **nothing to
install**. It auto-runs in mock mode on a Mac/PC.

### Live mic + speech recognition

Requires Python 3, [Vosk](https://alphacephei.com/vosk/), PyAudio, and a Vosk
model on disk.

**macOS:**

```bash
brew install portaudio                  # PyAudio links against this
python3 -m pip install vosk pyaudio
```

If PyAudio can't find the PortAudio headers during the build:

```bash
python3 -m pip install \
  --global-option="build_ext" \
  --global-option="-I$(brew --prefix portaudio)/include" \
  --global-option="-L$(brew --prefix portaudio)/lib" \
  pyaudio
```

**Linux / Raspberry Pi:**

```bash
sudo apt install portaudio19-dev
python3 -m pip install vosk pyaudio
```

### Vosk model

The model is **not** bundled with the pip package — download and unzip one.
The script looks for it at `~/model/vosk-model-small-en-us-0.15` by default:

```bash
mkdir -p ~/model && cd ~/model
curl -LO https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
unzip vosk-model-small-en-us-0.15.zip
```

Point elsewhere with `--model /path/to/model`.

### Web UI (optional, for headless admin)

Only needed if you want the browser-based command editor:

```bash
python3 -m pip install flask
```

See [Editing commands](#editing-commands) below.

## Editing commands

Commands live in **`commands.json`** (next to the scripts). The defaults are
seeded from `vk_config.DEFAULT_CONFIG` on first run, so deleting `commands.json`
restores the stock loadout. Edit it two ways:

### Web UI (recommended — works headless)

`webui.py` is a small Flask admin panel, ideal for a Pi you reach over your
network. It edits the same `commands.json` the listener reads.

```bash
python3 webui.py                 # serves on http://0.0.0.0:5311
python3 webui.py --port 5311 --host 0.0.0.0    # (defaults shown)
```

Then browse to `http://<pi-ip>:5311` and add or remove:

- **Instant commands** — phrase → key tap, no wake word
- **Wake groups** — a wake word (plus optional alias spellings) and its
  following commands, each either a key tap or a stratagem direction code

> ⚠️ Changes are written to `commands.json` and take effect the **next time
> `voice-keyboard.py` restarts**. There is **no authentication** — only expose
> port 5311 on a trusted LAN.

### Editing commands.json directly

Same structure the web UI produces. Valid keys: `A`–`Z`, `0`–`9`, `F1`–`F12`,
`ENTER`, `ESC`, `BACKSPACE`, `TAB`, `SPACE`, `UP`/`DOWN`/`LEFT`/`RIGHT`.
Stratagem codes use only `U D L R`.

**Keep command words inside common English.** A word that isn't in the Vosk
model's vocabulary can never be recognized — the command silently never fires
(this is why the defaults say `hell bomb` and `rail cannon`, not `hellbomb`
and `railcannon`). After editing, verify with:

```bash
python3 voice-keyboard.py --check-vocab
```

The listener also runs this check at startup and prints a warning listing any
unrecognizable commands.

## Hardware & timing tunables

These stay at the top of `voice-keyboard.py` — they're about the keyboard
hardware and input timing, not the command set:

| Constant | What it controls |
|---|---|
| `STRAT_HOLD`, `STRAT_DIR_KEYS` | the stratagem menu key and direction keys |
| Timing (`KEY_DOWN_S`, `WAKE_TIMEOUT`, `COOLDOWN_S`, …) | press durations and gaps — tune if the game misses inputs |

> **Verify your keybinds.** The defaults assume standard HD2 bindings. Check
> each against your in-game Keybindings menu. Helldivers 2 selects emotes via a
> mouse wheel, so `communicate` commands map to keys you bind manually in-game.

## CLI reference

```
--model PATH      path to an unzipped Vosk model
                  (default: ~/model/vosk-model-small-en-us-0.15)
--device N        PyAudio input device index
--list-audio      list input devices and exit
--test PHRASE     fire a single phrase through the output and exit (no mic)
--mock            never touch /dev/hidg0; print keystrokes instead
--check-vocab     check every command word against the Vosk model's
                  vocabulary and exit (no mic, no HID device needed)
```

## Hardware (Pi setup)

The Pi must be configured as a USB HID gadget exposing `/dev/hidg0`, with its
**USB data port** (not the power-only port) connected to the gaming PC.
Everything needed lives in [`setup/`](setup/):

```bash
# one-time boot config first (see setup/README.md), then:
sudo ./setup/create_keyboard_gadget.sh                 # creates /dev/hidg0
sudo cp setup/vk-gadget.service /etc/systemd/system/   # optional: recreate at boot
sudo systemctl enable --now vk-gadget.service
```

See [`setup/README.md`](setup/README.md) for supported Pi models (Zero 2 W
recommended; Pi 3B can't do gadget mode at all), boot configuration,
end-to-end verification, and troubleshooting. If `/dev/hidg0` is missing on
the Pi, `voice-keyboard.py` exits with an error pointing here.
