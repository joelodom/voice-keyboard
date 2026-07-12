#!/usr/bin/env python3
"""
voice-keyboard.py  --  Voice-controlled USB keyboard for Helldivers 2 (PC)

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
   sudo python3 voice-keyboard.py --list-audio        # find your mic index
   sudo python3 voice-keyboard.py --device 1 --test "stratagem reinforce"   # no mic, just fire once
   sudo python3 voice-keyboard.py --device 1          # live listening (on the Pi)

Testing on a Mac/PC (no Pi, no HID device)
------------------------------------------
   python3 voice-keyboard.py --list-audio             # find your mic
   python3 voice-keyboard.py                          # live: speak, watch stdout
   python3 voice-keyboard.py --test "stratagem reinforce"   # one-shot, no mic
   Mock mode turns on automatically on non-Linux platforms (e.g. a Mac); it
   PRINTS the keystrokes it would have sent instead of sending them.
   On Linux/the Pi, a missing /dev/hidg0 is an ERROR unless you pass --mock,
   so a broken gadget setup can't silently pretend to work.

(On the Pi, run with sudo or give your user write access to /dev/hidg0.)

Requirements:  pip3 install vosk pyaudio   (+ a Vosk model unzipped on disk)
   On macOS, install PortAudio first:  brew install portaudio
   then:  pip3 install vosk pyaudio
"""

import argparse
import atexit
import json
import os
import signal
import sys
import time

import vk_config

# ============================================================================
#  1. STRATAGEM MENU KEYS  --  how a stratagem code gets typed
#     Per-command keys/codes now live in commands.json (seeded from
#     vk_config.DEFAULT_CONFIG); edit them in the web UI or that file.
#
#     Default HD2 action -> key, for reference when filling those in
#     (>>> VERIFY against your in-game Keybindings menu <<<):
#         primary 1   secondary 2   support 3   grenade G   stim 5 (CHECK)
#         reload R    interact E    melee C (CHECK)
# ============================================================================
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
#  3. COMMAND TABLES  --  loaded from commands.json (see vk_config.py)
#     Each command is a list of "steps". Helpers build them:
#         STRAT("U D R L U") -> stratagem code
#         TAP("G")           -> tap one key
#         COMBO("CTRL","W")  -> hold modifier, tap key, release
#     Edit commands live in the web UI (webui.py, port 5311) or in
#     commands.json; the defaults are seeded from vk_config.DEFAULT_CONFIG.
# ============================================================================
def STRAT(seq):  return [("strat", seq)]
def TAP(k):      return [("key", k)]
def TAPS(*ks):   return [("key", k) for k in ks]
def COMBO(m, k): return [("combo", m, k)]

def action_to_steps(action):
    """Turn a commands.json action ({"type": "key"/"strat", "value": ...})
    into the step list run_steps() understands."""
    kind = action.get("type")
    if kind == "key":
        return TAP(action["value"])
    if kind == "strat":
        return STRAT(action["value"])
    raise ValueError("Unknown action type %r" % kind)

def build_tables(cfg):
    """Build the runtime INSTANT table and WAKE_GROUPS map from config."""
    instant = {phrase: TAP(key) for phrase, key in cfg["instant"].items()}
    wake_groups = {}
    for wake, grp in cfg["wake_groups"].items():
        table = {phrase: action_to_steps(action)
                 for phrase, action in grp.get("commands", {}).items()}
        for name in [wake] + grp.get("aliases", []):   # wake word + its aliases
            wake_groups[name] = (wake, table)
    return instant, wake_groups

# Populated at startup from commands.json (see load_commands() / main()).
INSTANT = {}
# Wake word -> (group name, command table)
WAKE_GROUPS = {}

def load_commands():
    """Read commands.json (seeding defaults if absent) into the globals the
    Controller and grammar builder use. A file the HID layer couldn't fire
    is a clean startup error here, not a crash at fire time mid-game."""
    global INSTANT, WAKE_GROUPS
    try:
        cfg = vk_config.load_config()
    except ValueError as e:
        sys.exit("ERROR in %s: %s\n"
                 "Fix the file (or delete it to restore the defaults) and retry."
                 % (vk_config.CONFIG_PATH, e))
    INSTANT, WAKE_GROUPS = build_tables(cfg)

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
        try:
            self.f = open(self.path, "wb", buffering=0)
        except OSError as e:
            sys.exit("ERROR: could not open %s (%s).\n"
                     "If this is a permission error, run with sudo or give your "
                     "user write access to the device." % (self.path, e))
        # Non-blocking: writes to /dev/hidg0 block forever if the host stops
        # polling (PC asleep, cable half-out). Better to drop the command
        # with a message than to freeze the listener.
        os.set_blocking(self.f.fileno(), False)

    def _sleep(self, secs):
        if not self.mock:
            time.sleep(secs)

    def _report(self, modifier=0, keys=()):
        report = bytearray(8)
        report[0] = modifier
        for i, k in enumerate(list(keys)[:6]):
            report[2 + i] = k
        n = self.f.write(bytes(report))
        if n != 8:  # None (would-block) or short write
            raise OSError("PC is not accepting keystrokes "
                          "(asleep, or USB data cable disconnected?)")

    def release(self):
        """All keys and modifiers up. Best effort: this runs on error and
        exit paths, so it must never raise."""
        if self.mock or self.f is None:
            return
        try:
            self._report(0, [])
        except OSError:
            pass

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
        """Run a command's steps. A failure mid-sequence (bad step, host not
        polling) must neither kill the listener nor leave the stratagem
        modifier held down on the PC -- hence the catch-all and the
        unconditional release."""
        try:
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
        except Exception as e:
            print("  !! could not send keystrokes: %s" % e)
        finally:
            self.release()

# ============================================================================
#  5. COMMAND PARSER
# ============================================================================
def normalize(text):
    return " ".join(text.lower().split())

def find_subseq(toks, phrase_toks):
    """Index of phrase_toks as a contiguous run inside toks, or -1."""
    n = len(phrase_toks)
    for i in range(len(toks) - n + 1):
        if toks[i:i + n] == phrase_toks:
            return i
    return -1

def longest_match(table, toks):
    """Return (key, steps) for the longest table phrase (most words) that
    appears as a contiguous run of whole words in toks. Matching on word
    boundaries (not substrings) keeps 'bomb' from matching inside
    'hellbomb' and 'grenade' from matching inside 'grenade launcher'."""
    best_key, best_n = None, 0
    for key in table:
        ktoks = key.split()
        if len(ktoks) > best_n and find_subseq(toks, ktoks) >= 0:
            best_key, best_n = key, len(ktoks)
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
        toks = text.split()
        now = time.time()

        # (a) already armed from an earlier utterance? try to complete it.
        if self.armed_group and now - self.armed_at <= WAKE_TIMEOUT:
            gname, table = self.armed_group
            key, steps = longest_match(table, toks)
            if steps:
                self._fire("%s: %s" % (gname, key), steps)
                return
            # not a valid command for that group -- fall through (maybe a new wake/instant)

        # (b) wake word (+ optional command) inside this utterance.
        #     Checked BEFORE instant commands so that an instant word inside a
        #     wake phrase ("stratagem grenade launcher") can't hijack it.
        hits = []   # (position, wake token count, wake, group name, table)
        for wake, (gname, table) in WAKE_GROUPS.items():
            wtoks = wake.split()
            pos = find_subseq(toks, wtoks)
            if pos >= 0:
                hits.append((pos, len(wtoks), wake, gname, table))
        hits.sort(key=lambda h: (h[0], -h[1]))   # leftmost first, longer wake wins ties
        for pos, n, wake, gname, table in hits:
            key, steps = longest_match(table, toks[pos + n:])
            if steps:
                self._fire("%s: %s" % (gname, key), steps)
                return
        if hits:
            # heard a wake word but no (valid) command yet -> arm and wait
            pos, n, wake, gname, table = hits[0]
            self.armed_group = (gname, table)
            self.armed_at = now
            print("  .. armed [%s] -- say the command" % gname)
            return

        # (c) instant commands -- only when no wake word was in the utterance
        key, steps = longest_match(INSTANT, toks)
        if steps:
            self._fire("instant: %s" % key, steps)
            return

# ============================================================================
#  6. AUDIO + VOSK
# ============================================================================
def grammar_words():
    """Map each word the grammar needs -> the commands that need it."""
    words = {}
    def add(word, where):
        words.setdefault(word, set()).add(where)
    for phrase in INSTANT:
        for w in phrase.split():
            add(w, "instant '%s'" % phrase)
    for wake, (gname, table) in WAKE_GROUPS.items():
        for w in wake.split():
            add(w, "wake word '%s'" % wake)
        for phrase in table:
            for w in phrase.split():
                add(w, "%s '%s'" % (gname, phrase))
    return words

def build_grammar():
    """Lock recognition to only the words we care about (huge reliability win)."""
    return json.dumps(sorted(grammar_words()) + ["[unk]"])

def find_oov_words(model):
    """Grammar words the model can NEVER emit: Kaldi silently drops grammar
    words missing from the model's lexicon, so their commands just never
    fire, with nothing in the UX saying why. Returns (missing, supported);
    missing is a list of (word, [affected commands]), supported is False if
    this vosk build has no word-lookup API."""
    lookup = (getattr(model, "vosk_model_find_word", None)
              or getattr(model, "FindWord", None))
    if lookup is None:
        return [], False
    words = grammar_words()
    missing = []
    for w in sorted(words):
        try:
            if lookup(w) < 0:
                missing.append((w, sorted(words[w])))
        except Exception:
            return [], False
    return missing, True

def print_oov_warning(missing):
    print("\n" + "!" * 74)
    print("WARNING: %d word(s) are NOT in this Vosk model's vocabulary."
          % len(missing))
    print("The recognizer can never output them, so these commands CANNOT fire:")
    for w, contexts in missing:
        print("  %-18s needed by: %s" % (w, "; ".join(contexts)))
    print("Rename those phrases (web UI or commands.json) using common English")
    print("words, then re-run: python3 voice-keyboard.py --check-vocab")
    print("!" * 74 + "\n")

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
    missing, supported = find_oov_words(model)
    if missing:
        print_oov_warning(missing)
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
    ap.add_argument("--check-vocab", action="store_true",
                    help="check every command word against the Vosk model's "
                         "vocabulary and exit (no mic, no HID device needed)")
    args = ap.parse_args()

    if args.list_audio:
        list_audio()
        return

    # Load command definitions from commands.json (web UI / vk_config defaults).
    load_commands()

    if args.check_vocab:
        try:
            from vosk import Model, SetLogLevel
        except ImportError:
            sys.exit("ERROR: vosk is not installed (python3 -m pip install vosk).")
        if not os.path.isdir(args.model):
            sys.exit("ERROR: Vosk model not found at %s" % args.model)
        SetLogLevel(-1)
        missing, supported = find_oov_words(Model(args.model))
        if not supported:
            sys.exit("This vosk build has no word-lookup API; cannot check. "
                     "Upgrade vosk (pip install -U vosk) and retry.")
        if missing:
            print_oov_warning(missing)
            sys.exit(1)
        print("Vocabulary check OK: all %d words used by your commands are in "
              "the model." % len(grammar_words()))
        return

    # Mock mode: explicit with --mock, automatic on non-Linux platforms.
    # On Linux (the Pi), a missing /dev/hidg0 is a hard ERROR -- silently
    # falling back to mock there would look alive in the console while the
    # game receives nothing.
    if args.mock:
        mock = True
    elif sys.platform != "linux":
        mock = True
        print("(non-Linux platform -- mock mode; keystrokes will be printed, not sent)")
    else:
        mock = False
        if not os.path.exists(HID_DEVICE):
            sys.exit(
                "ERROR: %s not found -- the USB HID keyboard gadget is not set up.\n"
                "Run setup/create_keyboard_gadget.sh as root (see setup/README.md),\n"
                "and connect the Pi's USB data port (not PWR) to the PC.\n"
                "To test without sending keystrokes, pass --mock." % HID_DEVICE)

    kbd = Keyboard(HID_DEVICE, mock=mock)
    kbd.open()
    # Never leave the PC with a key stuck down: release on every exit path,
    # including systemd's SIGTERM and crashes anywhere in the listen loop.
    atexit.register(kbd.release)
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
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
