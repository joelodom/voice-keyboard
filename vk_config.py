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
import sys
import time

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
            "aliases": [],   # (the "strategem" misspelling is not in the Vosk lexicon)
            "commands": {
                # Mission / general
                "reinforce":          {"type": "strat", "value": "U D R L U"},
                "resupply":           {"type": "strat", "value": "D D U R"},
                "sos":                {"type": "strat", "value": "U D R U"},
                "hell bomb":          {"type": "strat", "value": "D U L D U R D U"},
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
                "rail cannon":        {"type": "strat", "value": "R U D D R"},
                "orbital laser":      {"type": "strat", "value": "R D U R D"},
                "gatling barrage":    {"type": "strat", "value": "R D L U U"},
                "gas":                {"type": "strat", "value": "R R D R"},
                "ems":                {"type": "strat", "value": "R R L D"},
                # Support weapons
                "machine gun":        {"type": "strat", "value": "D L D U R"},
                "stalwart":           {"type": "strat", "value": "D L D U U L"},
                "anti material":      {"type": "strat", "value": "D L R U D"},
                "expendable":         {"type": "strat", "value": "D D L U R"},
                "recoil":             {"type": "strat", "value": "D L R R L"},
                "flamethrower":       {"type": "strat", "value": "D L U D U"},
                "auto cannon":        {"type": "strat", "value": "D L D U U R"},
                "rail gun":           {"type": "strat", "value": "D R D U L R"},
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
                "auto cannon sentry": {"type": "strat", "value": "D U R U L U"},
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
    """Load, canonicalize, and VALIDATE commands.json.

    Seeds DEFAULT_CONFIG if the file is missing. A corrupt (unparseable)
    file is renamed to commands.json.bad-<timestamp> and defaults are
    reseeded so the listener can still start; the user's edits stay in the
    renamed file. Raises ValueError if the file parses but contains
    commands the HID layer couldn't fire -- catching that here beats a
    crash at fire time, mid-game."""
    raw = None
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as f:
                raw = json.load(f)
        except ValueError as e:
            backup = "%s.bad-%d" % (CONFIG_PATH, int(time.time()))
            try:
                os.replace(CONFIG_PATH, backup)
                kept = "your edits were saved to %s" % backup
            except OSError:
                kept = "the file was left in place"
            sys.stderr.write(
                "WARNING: %s is not valid JSON (%s);\n"
                "         %s -- restoring defaults.\n"
                % (CONFIG_PATH, e, kept))
    if raw is None:
        cfg = _normalize(copy.deepcopy(DEFAULT_CONFIG))
        validate_config(cfg)
        if write_default:
            try:
                save_config(cfg)
            except OSError:
                pass  # read-only filesystem etc. -- still usable in memory
        return cfg
    cfg = _normalize(raw)
    validate_config(cfg)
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


def _norm_phrase(p):
    """Lowercase and collapse whitespace -- the same shape utterances are
    matched in by the listener."""
    return " ".join(str(p).lower().split())


def _normalize(cfg):
    """Canonicalize a config into the exact shapes the HID layer fires:
    phrases lowercased, key names uppercased, stratagem codes uppercased
    space-separated tokens, aliases a deduplicated list of phrases.
    Raises ValueError when the structure isn't the documented schema."""
    if not isinstance(cfg, dict):
        raise ValueError("Config root must be a JSON object")
    out = {"instant": {}, "wake_groups": {}}
    instant = cfg.get("instant", {})
    if not isinstance(instant, dict):
        raise ValueError("'instant' must be an object of phrase -> key")
    for phrase, key in instant.items():
        norm = _norm_phrase(phrase)
        if norm in out["instant"]:
            raise ValueError("Duplicate instant phrase %r" % norm)
        out["instant"][norm] = str(key).upper()
    wake_groups = cfg.get("wake_groups", {})
    if not isinstance(wake_groups, dict):
        raise ValueError("'wake_groups' must be an object of wake word -> group")
    for wake, grp in wake_groups.items():
        if not isinstance(grp, dict):
            raise ValueError("Wake group %r must be an object" % wake)
        aliases = grp.get("aliases", [])
        if isinstance(aliases, str):
            aliases = [aliases]
        if not isinstance(aliases, list):
            raise ValueError("Aliases of wake group %r must be a list" % wake)
        seen, alias_list = set(), []
        for a in aliases:
            a = _norm_phrase(a)
            if a and a not in seen:
                seen.add(a)
                alias_list.append(a)
        commands_in = grp.get("commands", {})
        if not isinstance(commands_in, dict):
            raise ValueError("Commands of wake group %r must be an object" % wake)
        commands = {}
        for phrase, action in commands_in.items():
            if not isinstance(action, dict):
                raise ValueError("Action for '%s / %s' must be an object"
                                 % (wake, phrase))
            kind = action.get("type")
            value = action.get("value", "")
            if kind == "key":
                value = str(value).upper()
            elif kind == "strat":
                value = " ".join(str(value).replace(",", " ").upper().split())
            norm = _norm_phrase(phrase)
            if norm in commands:
                raise ValueError("Duplicate phrase %r under wake group %r"
                                 % (norm, wake))
            commands[norm] = {"type": kind, "value": value}
        norm_wake = _norm_phrase(wake)
        if norm_wake in out["wake_groups"]:
            raise ValueError("Duplicate wake group %r" % norm_wake)
        out["wake_groups"][norm_wake] = {"aliases": alias_list,
                                         "commands": commands}
    return out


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
    # Cross-table name collisions. Without these checks the runtime tables
    # would resolve the clash by silent overwrite (build_tables), or a wake
    # word would shadow an instant command (wake parsing runs first).
    owner = {}
    for wake, grp in cfg["wake_groups"].items():
        for name in [wake] + grp.get("aliases", []):
            if name in owner and owner[name] != wake:
                raise ValueError("Wake word/alias %r is claimed by both %r and %r"
                                 % (name, owner[name], wake))
            owner[name] = wake
    for phrase in cfg["instant"]:
        if phrase in owner:
            raise ValueError("Instant phrase %r collides with a wake word/alias "
                             "of group %r (wake words shadow instant commands)"
                             % (phrase, owner[phrase]))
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
