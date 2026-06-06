#!/usr/bin/env python3
"""
helldivers_voice.py  --  Voice-controlled USB keyboard for Helldivers 2 (PC)

Pipeline:  USB headset  ->  Vosk (offline, vocabulary-locked)  ->  command parser
           ->  USB HID keyboard reports written to /dev/hidg0  ->  your PC

How commands work
-----------------
1) WAKE GROUPS    : a wake word, then a command word.
       "stratagem reinforce"   -> holds CTRL, taps the U/D/R/L/U code, releases CTRL
       "communicate affirmative"
   The wake word and command can be in one breath OR split across two
   (say "stratagem", pause, say "reinforce" within WAKE_TIMEOUT seconds).

2) INSTANT COMMANDS : single words/phrases that fire with NO wake word.
       "grenade"      "primary"      "secondary"      "stim stim"

Quick start
-----------
   sudo python3 helldivers_voice.py --list-audio        # find your mic index
   sudo python3 helldivers_voice.py --device 1 --test "stratagem reinforce"   # no mic, just fire once
   sudo python3 helldivers_voice.py --device 1          # live listening (on the Pi)

Testing on a Mac/PC (no Pi, no HID device)
------------------------------------------
   python3 helldivers_voice.py --list-audio             # find your mic
   python3 helldivers_voice.py                          # live: speak, watch stdout
   python3 helldivers_voice.py --test "stratagem reinforce"   # one-shot, no mic
   Mock mode turns on automatically when there is no /dev/hidg0 (i.e. on a Mac).
   It PRINTS the keystrokes it would have sent instead of sending them.

(On the Pi, run with sudo or give your user write access to /dev/hidg0.)

Requirements:  pip3 install vosk pyaudio   (+ a Vosk model unzipped on disk)
   On macOS, install PortAudio first:  brew install portaudio
   then:  pip3 install vosk pyaudio
"""

import argparse
import json
import os
import sys
import time

# ============================================================================
#  1. KEYBINDS  --  game action  ->  the keyboard key your game uses
#     >>> VERIFY each of these against your in-game Keybindings menu. <<<
#     Items marked CHECK are the ones most likely to differ on your setup.
# ============================================================================
KB = {
    "primary":   "1",     # select primary weapon
    "secondary": "2",     # select secondary/sidearm
    "support":   "3",     # select support weapon (the one you call down)
    "grenade":   "G",     # throw grenade
    "stim":      "5",     # CHECK: stim / heal key (varies by setup)
    "reload":    "R",
    "interact":  "E",
    "melee":     "C",     # CHECK
}

# Stratagem menu: hold this, then tap directions, then release it.
STRAT_HOLD = "CTRL"                                  # default HD2 = Left Ctrl
STRAT_DIR_KEYS = {"U": "W", "D": "S", "L": "A", "R": "D"}
# If you rebound stratagem input to the arrow keys instead, use:
# STRAT_DIR_KEYS = {"U": "UP", "D": "DOWN", "L": "LEFT", "R": "RIGHT"}

# ============================================================================
#  2. TIMING  --  tune these if the game misses inputs
# ============================================================================
KEY_DOWN_S   = 0.045   # how long each key is held
KEY_GAP_S    = 0.045   # gap between taps in a sequence
HOLD_SETTLE_S= 0.06    # pause after pressing CTRL before first direction
WAKE_TIMEOUT = 3.0     # seconds to say the command word after the wake word
COOLDOWN_S   = 0.45    # ignore new commands this long after firing one
HID_DEVICE   = "/dev/hidg0"

# ============================================================================
#  3. COMMAND TABLES
#     Each value is a list of "steps". Helpers build them:
#         STRAT("U D R L U") -> stratagem code
#         TAP("G")           -> tap one key
#         TAPS("1","1")      -> tap several keys in order
#         COMBO("CTRL","W")  -> hold modifier, tap key, release
#     Add your own lines freely. Keep command words inside the Vosk lexicon
#     (common English words recognize best; weird names may need an alias).
# ============================================================================
def STRAT(seq):  return [("strat", seq)]
def TAP(k):      return [("key", k)]
def TAPS(*ks):   return [("key", k) for k in ks]
def COMBO(m, k): return [("combo", m, k)]

# --- 3a. Stratagems:  say "stratagem <name>" --------------------------------
#     Codes are the standard HD2 sequences (U=up D=down L=left R=right).
STRATAGEMS = {
    # --- Mission / general ---
    "reinforce":            STRAT("U D R L U"),
    "resupply":             STRAT("D D U R"),
    "sos":                  STRAT("U D R U"),       # SOS Beacon
    "hellbomb":             STRAT("D U L D U R D U"),

    # --- Eagle (airstrikes) ---
    "airstrike":            STRAT("U R D R"),        # Eagle Airstrike
    "cluster":              STRAT("U R D D R"),      # Eagle Cluster Bomb
    "napalm":               STRAT("U R D U"),        # Eagle Napalm Airstrike
    "smoke":                STRAT("U R U D"),        # Eagle Smoke Strike
    "rockets":              STRAT("U R U L"),        # Eagle 110mm Rocket Pods
    "strafe":               STRAT("U R R"),          # Eagle Strafing Run
    "five hundred":         STRAT("U R D D D"),      # Eagle 500kg Bomb
    "bomb":                 STRAT("U R D D D"),      # (alias for 500kg)

    # --- Orbital ---
    "precision":            STRAT("R R U"),          # Orbital Precision Strike
    "railcannon":           STRAT("R U D D R"),      # Orbital Railcannon Strike
    "orbital laser":        STRAT("R D U R D"),      # Orbital Laser
    "gatling barrage":      STRAT("R D L U U"),      # Orbital Gatling Barrage
    "gas":                  STRAT("R R D R"),        # Orbital Gas Strike
    "ems":                  STRAT("R R L D"),        # Orbital EMS Strike

    # --- Support weapons ---
    "machine gun":          STRAT("D L D U R"),
    "stalwart":             STRAT("D L D U U L"),
    "anti material":        STRAT("D L R U D"),      # Anti-Materiel Rifle
    "expendable":           STRAT("D D L U R"),      # EAT-17
    "recoilless":           STRAT("D L R R L"),
    "flamethrower":         STRAT("D L U D U"),
    "autocannon":           STRAT("D L D U U R"),
    "railgun":              STRAT("D R D U L R"),
    "spear":                STRAT("D D U D D"),
    "quasar":               STRAT("D D U L R"),      # Quasar Cannon
    "grenade launcher":     STRAT("D L U U D"),
    "laser cannon":         STRAT("D L D U L"),
    "arc thrower":          STRAT("D R D U L L"),

    # --- Backpacks ---
    "jump pack":            STRAT("D U U D U"),
    "supply pack":          STRAT("D L D U U D"),
    "guard dog":            STRAT("D U L U R D"),
    "shield pack":          STRAT("D U L R L R"),    # Shield Generator Pack

    # --- Sentries / emplacements ---
    "machine gun sentry":   STRAT("D U R R U"),
    "gatling sentry":       STRAT("D U R L"),
    "mortar sentry":        STRAT("D U R R D"),
    "autocannon sentry":    STRAT("D U R U L U"),
    "rocket sentry":        STRAT("D U R R L"),
    "tesla":                STRAT("D U R U L R"),    # Tesla Tower

    # >>> Add more here, e.g.:
    # "three eighty":       STRAT("R D U U L D D"),  # Orbital 380mm HE Barrage
}

# --- 3b. Communications / emotes:  say "communicate <name>" ------------------
#     NOTE: Helldivers 2 selects emotes via a WHEEL (hold a key + move the
#     mouse), which a keyboard can't drive. So these map to KEYS you bind in
#     game (many players bind individual emotes/pings to keys). Set the keys
#     below to match YOUR binds, then add more. The ping line uses your
#     interact-style "look here" bind -- adjust as needed.
COMM_KEYS = {
    "ping":        "Q",   # CHECK: "look here" / notice ping
    "affirmative": "F1",  # bind these in game to whatever you like
    "negative":    "F2",
    "hello":       "F3",
    "thank you":   "F4",
    "follow":      "F5",
    "rally":       "F6",
}
COMMUNICATIONS = {name: TAP(key) for name, key in COMM_KEYS.items()}

# --- 3c. Instant commands:  no wake word needed -----------------------------
INSTANT = {
    "grenade":   TAP(KB["grenade"]),
    "primary":   TAP(KB["primary"]),
    "secondary": TAP(KB["secondary"]),
    "support":   TAP(KB["support"]),
    "reload":    TAP(KB["reload"]),
    "stim stim": TAP(KB["stim"]),   # the two-word phrase you asked for
    "stim":      TAP(KB["stim"]),   # also fires on a single "stim"
}

# Wake word  ->  (group name, command table)
WAKE_GROUPS = {
    "stratagem":   ("stratagem",   STRATAGEMS),
    "strategem":   ("stratagem",   STRATAGEMS),   # common misspelling/transcription
    "communicate": ("communicate", COMMUNICATIONS),
}

# ============================================================================
#  4. USB HID KEYBOARD OUTPUT
# ============================================================================
MODIFIERS = {"CTRL": 0x01, "SHIFT": 0x02, "ALT": 0x04, "GUI": 0x08}

def _build_keymap():
    m = {}
    for i, c in enumerate("abcdefghijklmnopqrstuvwxyz"):
        m[c] = 0x04 + i
    for i, c in enumerate("123456789"):
        m[c] = 0x1E + i
    m["0"] = 0x27
    m.update({
        "ENTER": 0x28, "ESC": 0x29, "BACKSPACE": 0x2A, "TAB": 0x2B,
        "SPACE": 0x2C, "RIGHT": 0x4F, "LEFT": 0x50, "DOWN": 0x51, "UP": 0x52,
    })
    for i in range(1, 13):  # F1..F12
        m["F%d" % i] = 0x3A + (i - 1)
    return m

KEYMAP = _build_keymap()

def keycode(name):
    code = KEYMAP.get(str(name).lower() if len(str(name)) == 1 else str(name).upper())
    if code is None:
        raise ValueError("Unknown key name: %r" % name)
    return code

class Keyboard:
    """Sends real USB HID reports on the Pi. In mock mode (e.g. on a Mac with
    no /dev/hidg0) it PRINTS the keystrokes it would send instead of sending
    them -- so you can test recognition + parsing anywhere."""
    def __init__(self, path, mock=False):
        self.path = path
        self.mock = mock
        self.f = None

    def open(self):
        if self.mock:
            print("[mock keyboard] no HID device touched -- keystrokes are printed only\n")
            return
        if not os.path.exists(self.path):
            sys.exit("ERROR: %s not found. Run create_keyboard_gadget.sh first "
                     "(and connect the Pi's USB -- not PWR -- port to the PC).\n"
                     "To test on a Mac/PC, just run without a Pi -- mock mode turns "
                     "on automatically (or pass --mock)." % self.path)
        self.f = open(self.path, "wb", buffering=0)

    def _sleep(self, secs):
        if not self.mock:
            time.sleep(secs)

    def _report(self, modifier=0, keys=()):
        report = bytearray(8)
        report[0] = modifier
        for i, k in enumerate(list(keys)[:6]):
            report[2 + i] = k
        self.f.write(bytes(report))

    def release(self):
        if self.mock:
            return
        self._report(0, [])

    def tap(self, name, modifier=0):
        if self.mock:
            mods = [m for m, bit in MODIFIERS.items() if modifier & bit]
            combo = "+".join(mods + [str(name).upper()]) if mods else str(name).upper()
            print("      [send] KEY  %s" % combo)
            return
        self._report(modifier, [keycode(name)])
        self._sleep(KEY_DOWN_S)
        self._report(0, [])
        self._sleep(KEY_GAP_S)

    def combo(self, modifier_name, key_name):
        self.tap(key_name, MODIFIERS[modifier_name.upper()])

    def stratagem(self, seq):
        """Hold STRAT_HOLD, tap each mapped direction, release."""
        dirs = seq.replace(",", " ").split()
        if self.mock:
            taps = " ".join("%s(%s)" % (d, STRAT_DIR_KEYS[d]) for d in dirs)
            print("      [send] HOLD %s -> %s -> RELEASE %s"
                  % (STRAT_HOLD, taps, STRAT_HOLD))
            return
        mod = MODIFIERS[STRAT_HOLD.upper()]
        # press and hold the menu key
        self._report(mod, [])
        self._sleep(HOLD_SETTLE_S)
        for d in dirs:
            kc = keycode(STRAT_DIR_KEYS[d])
            self._report(mod, [kc])      # direction down, menu key still held
            self._sleep(KEY_DOWN_S)
            self._report(mod, [])        # direction up, menu key still held
            self._sleep(KEY_GAP_S)
        self.release()                   # release menu key
        self._sleep(KEY_GAP_S)

    def run_steps(self, steps):
        for step in steps:
            kind = step[0]
            if kind == "strat":
                self.stratagem(step[1])
            elif kind == "key":
                self.tap(step[1])
            elif kind == "combo":
                self.combo(step[1], step[2])
            else:
                print("  (skipping unknown step %r)" % (step,))

# ============================================================================
#  5. COMMAND PARSER
# ============================================================================
def normalize(text):
    return " ".join(text.lower().split())

def longest_match(table, text):
    """Return the steps for the longest table key that appears in text."""
    best_key, best_len = None, -1
    for key in table:
        if key in text and len(key) > best_len:
            best_key, best_len = key, len(key)
    return (best_key, table[best_key]) if best_key else (None, None)

class Controller:
    def __init__(self, kbd):
        self.kbd = kbd
        self.armed_group = None      # (name, table)
        self.armed_at = 0.0
        self.last_fire = 0.0

    def _fire(self, label, steps):
        now = time.time()
        if now - self.last_fire < COOLDOWN_S:
            return False
        print("  >> %s" % label)
        self.kbd.run_steps(steps)
        self.last_fire = time.time()
        self.armed_group = None
        return True

    def handle(self, text):
        text = normalize(text)
        if not text:
            return
        now = time.time()

        # (a) already armed from an earlier utterance? try to complete it.
        if self.armed_group and now - self.armed_at <= WAKE_TIMEOUT:
            gname, table = self.armed_group
            key, steps = longest_match(table, text)
            if steps:
                self._fire("%s: %s" % (gname, key), steps)
                return
            # not a valid command for that group -- fall through (maybe a new wake/instant)

        # (b) instant commands, no wake word required
        key, steps = longest_match(INSTANT, text)
        if steps:
            self._fire("instant: %s" % key, steps)
            return

        # (c) wake word (+ optional command) inside this utterance
        for wake, (gname, table) in WAKE_GROUPS.items():
            if wake in text:
                after = text.split(wake, 1)[1].strip()
                if after:
                    key, steps = longest_match(table, after)
                    if steps:
                        self._fire("%s: %s" % (gname, key), steps)
                        return
                # heard the wake word but no (valid) command yet -> arm and wait
                self.armed_group = (gname, table)
                self.armed_at = now
                print("  .. armed [%s] -- say the command" % gname)
                return

# ============================================================================
#  6. AUDIO + VOSK
# ============================================================================
def build_grammar():
    """Lock recognition to only the words we care about (huge reliability win)."""
    words = set()
    sources = [WAKE_GROUPS.keys(), STRATAGEMS.keys(),
               COMMUNICATIONS.keys(), INSTANT.keys()]
    for src in sources:
        for phrase in src:
            words.update(phrase.split())
    grammar = sorted(words) + ["[unk]"]
    return json.dumps(grammar)

def list_audio():
    import pyaudio
    pa = pyaudio.PyAudio()
    print("Available input devices:")
    for i in range(pa.get_device_count()):
        info = pa.get_device_info_by_index(i)
        if info.get("maxInputChannels", 0) > 0:
            print("  [%d] %s" % (i, info["name"]))
    pa.terminate()

def listen_loop(model_path, device_index, controller):
    import pyaudio
    from vosk import Model, KaldiRecognizer

    if not os.path.isdir(model_path):
        sys.exit("ERROR: Vosk model not found at %s\n"
                 "Download e.g. vosk-model-small-en-us-0.15 and unzip it there." % model_path)

    model = Model(model_path)
    rec = KaldiRecognizer(model, 16000, build_grammar())
    rec.SetWords(True)

    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=1, rate=16000, input=True,
                     input_device_index=device_index, frames_per_buffer=8000)
    stream.start_stream()

    print("\nListening. Try: 'stratagem reinforce', 'grenade', 'stim stim'.  Ctrl+C to quit.\n")
    try:
        while True:
            data = stream.read(4000, exception_on_overflow=False)
            if rec.AcceptWaveform(data):
                text = json.loads(rec.Result()).get("text", "")
                if text:
                    print("heard: %s" % text)
                    controller.handle(text)
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()

# ============================================================================
#  7. MAIN
# ============================================================================
def main():
    ap = argparse.ArgumentParser(description="Helldivers 2 voice keyboard")
    ap.add_argument("--model", default=os.path.expanduser("~/model/vosk-model-small-en-us-0.15"),
                    help="path to an unzipped Vosk model")
    ap.add_argument("--device", type=int, default=None, help="PyAudio input device index")
    ap.add_argument("--list-audio", action="store_true", help="list input devices and exit")
    ap.add_argument("--test", metavar="PHRASE",
                    help="fire a single phrase through the HID output and exit (no mic)")
    ap.add_argument("--mock", action="store_true",
                    help="never touch /dev/hidg0; print keystrokes instead (for Mac/PC testing)")
    args = ap.parse_args()

    if args.list_audio:
        list_audio()
        return

    # Use mock mode if asked, or automatically when there's no real HID device
    # (i.e. you're on a Mac/PC rather than the configured Pi).
    mock = args.mock or sys.platform != "linux" or not os.path.exists(HID_DEVICE)
    if mock and not args.mock:
        print("(no %s found -- running in mock mode; keystrokes will be printed)" % HID_DEVICE)

    kbd = Keyboard(HID_DEVICE, mock=mock)
    kbd.open()
    controller = Controller(kbd)

    if args.test is not None:
        print("test phrase: %r" % args.test)
        controller.handle(args.test)
        kbd.release()
        return

    listen_loop(args.model, args.device, controller)
    kbd.release()

if __name__ == "__main__":
    main()
