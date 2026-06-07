#!/usr/bin/env python3
"""
vk_config.py  --  shared command configuration for the voice keyboard.

Both voice-keyboard.py (the listener) and webui.py (the admin UI) import this
module so they agree on the command set. Commands live in a JSON file
(commands.json, next to this module). If that file is missing, the built-in
DEFAULT_CONFIG below is used and written out on first load.

Schema (commands.json):
    {
      "instant": {                      # single words/phrases, no wake word
        "<phrase>": "<KEY>"             #   phrase -> key name (see VALID_KEYS)
      },
      "wake_groups": {                  # wake word, then a following command
        "<wake_word>": {
          "aliases": ["<other wake spellings>"],
          "commands": {
            "<phrase>": {"type": "key",   "value": "<KEY>"},
            "<phrase>": {"type": "strat", "value": "U D R L U"}
          }
        }
      }
    }
"""

import copy
import json
import os

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "commands.json")

# Valid key NAMES the HID layer understands. Keep in sync with _build_keymap()
# in voice-keyboard.py (these are the names, the keymap holds their USB codes).
VALID_KEYS = (
    [c.upper() for c in "abcdefghijklmnopqrstuvwxyz"]
    + list("0123456789")
    + ["ENTER", "ESC", "BACKSPACE", "TAB", "SPACE", "UP", "DOWN", "LEFT", "RIGHT"]
    + ["F%d" % i for i in range(1, 13)]
)

# Directional tokens allowed in a stratagem code.
VALID_DIRS = ["U", "D", "L", "R"]

# ---------------------------------------------------------------------------
# Built-in defaults (seed). Edited copies are persisted to commands.json.
# ---------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "instant": {
        "grenade":   "G",
        "primary":   "1",
        "secondary": "2",
        "support":   "3",
        "stim stim": "5",   # two-word phrase avoids accidental stims
    },
    "wake_groups": {
        "stratagem": {
            "aliases": ["strategem"],   # common transcription
            "commands": {
                # Mission / general
                "reinforce":          {"type": "strat", "value": "U D R L U"},
                "resupply":           {"type": "strat", "value": "D D U R"},
                "sos":                {"type": "strat", "value": "U D R U"},
                "hellbomb":           {"type": "strat", "value": "D U L D U R D U"},
                # Eagle
                "airstrike":          {"type": "strat", "value": "U R D R"},
                "cluster":            {"type": "strat", "value": "U R D D R"},
                "napalm":             {"type": "strat", "value": "U R D U"},
                "smoke":              {"type": "strat", "value": "U R U D"},
                "rockets":            {"type": "strat", "value": "U R U L"},
                "strafe":             {"type": "strat", "value": "U R R"},
                "five hundred":       {"type": "strat", "value": "U R D D D"},
                "bomb":               {"type": "strat", "value": "U R D D D"},
                # Orbital
                "precision":          {"type": "strat", "value": "R R U"},
                "railcannon":         {"type": "strat", "value": "R U D D R"},
                "orbital laser":      {"type": "strat", "value": "R D U R D"},
                "gatling barrage":    {"type": "strat", "value": "R D L U U"},
                "gas":                {"type": "strat", "value": "R R D R"},
                "ems":                {"type": "strat", "value": "R R L D"},
                # Support weapons
                "machine gun":        {"type": "strat", "value": "D L D U R"},
                "stalwart":           {"type": "strat", "value": "D L D U U L"},
                "anti material":      {"type": "strat", "value": "D L R U D"},
                "expendable":         {"type": "strat", "value": "D D L U R"},
                "recoilless":         {"type": "strat", "value": "D L R R L"},
                "flamethrower":       {"type": "strat", "value": "D L U D U"},
                "autocannon":         {"type": "strat", "value": "D L D U U R"},
                "railgun":            {"type": "strat", "value": "D R D U L R"},
                "spear":              {"type": "strat", "value": "D D U D D"},
                "quasar":             {"type": "strat", "value": "D D U L R"},
                "grenade launcher":   {"type": "strat", "value": "D L U U D"},
                "laser cannon":       {"type": "strat", "value": "D L D U L"},
                "arc thrower":        {"type": "strat", "value": "D R D U L L"},
                # Backpacks
                "jump pack":          {"type": "strat", "value": "D U U D U"},
                "supply pack":        {"type": "strat", "value": "D L D U U D"},
                "guard dog":          {"type": "strat", "value": "D U L U R D"},
                "shield pack":        {"type": "strat", "value": "D U L R L R"},
                # Sentries / emplacements
                "machine gun sentry": {"type": "strat", "value": "D U R R U"},
                "gatling sentry":     {"type": "strat", "value": "D U R L"},
                "mortar sentry":      {"type": "strat", "value": "D U R R D"},
                "autocannon sentry":  {"type": "strat", "value": "D U R U L U"},
                "rocket sentry":      {"type": "strat", "value": "D U R R L"},
                "tesla":              {"type": "strat", "value": "D U R U L R"},
            },
        },
        "communicate": {
            "aliases": [],
            "commands": {
                "ping":        {"type": "key", "value": "Q"},
                "affirmative": {"type": "key", "value": "F1"},
                "negative":    {"type": "key", "value": "F2"},
                "hello":       {"type": "key", "value": "F3"},
                "thank you":   {"type": "key", "value": "F4"},
                "follow":      {"type": "key", "value": "F5"},
                "rally":       {"type": "key", "value": "F6"},
            },
        },
    },
}


def load_config(write_default=True):
    """Load commands.json, or seed it from DEFAULT_CONFIG if it doesn't exist."""
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "r") as f:
            cfg = json.load(f)
        return _normalize(cfg)
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if write_default:
        try:
            save_config(cfg)
        except OSError:
            pass  # read-only filesystem etc. -- still usable in memory
    return cfg


def save_config(cfg):
    """Validate and atomically write the config to commands.json."""
    cfg = _normalize(cfg)
    validate_config(cfg)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.replace(tmp, CONFIG_PATH)
    return cfg


def _normalize(cfg):
    """Fill in any missing top-level structure so callers can rely on it."""
    cfg = copy.deepcopy(cfg)
    cfg.setdefault("instant", {})
    cfg.setdefault("wake_groups", {})
    for grp in cfg["wake_groups"].values():
        grp.setdefault("aliases", [])
        grp.setdefault("commands", {})
    return cfg


def validate_config(cfg):
    """Raise ValueError on anything the HID layer couldn't fire."""
    for phrase, key in cfg["instant"].items():
        if not phrase.strip():
            raise ValueError("Instant command phrase cannot be empty")
        _check_key(key, phrase)
    for wake, grp in cfg["wake_groups"].items():
        if not wake.strip():
            raise ValueError("Wake word cannot be empty")
        for phrase, action in grp.get("commands", {}).items():
            if not phrase.strip():
                raise ValueError("Command phrase under '%s' cannot be empty" % wake)
            kind = action.get("type")
            if kind == "key":
                _check_key(action.get("value", ""), "%s / %s" % (wake, phrase))
            elif kind == "strat":
                _check_strat(action.get("value", ""), "%s / %s" % (wake, phrase))
            else:
                raise ValueError("Unknown action type %r for '%s / %s'"
                                 % (kind, wake, phrase))
    return True


def _check_key(key, where):
    if str(key).upper() not in VALID_KEYS:
        raise ValueError("Invalid key %r for '%s'. Valid keys: %s"
                         % (key, where, ", ".join(VALID_KEYS)))


def _check_strat(code, where):
    toks = str(code).replace(",", " ").split()
    if not toks:
        raise ValueError("Stratagem code for '%s' is empty" % where)
    bad = [t for t in toks if t.upper() not in VALID_DIRS]
    if bad:
        raise ValueError("Invalid direction(s) %s for '%s'. Use only U D L R."
                         % (", ".join(bad), where))
