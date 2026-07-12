#!/usr/bin/env python3
"""
webui.py  --  Super Earth voice-command admin UI.

A small Flask app for administering the voice keyboard headlessly (e.g. on a
Raspberry Pi reachable over your LAN). It edits the same commands.json that
voice-keyboard.py reads, so you can manage:

    * INSTANT commands   -- single words/phrases that fire with no wake word
    * WAKE GROUPS        -- a wake word, then a following command

Run:
    python3 webui.py                 # serves on http://0.0.0.0:5311
    python3 webui.py --port 5311 --host 0.0.0.0

NOTE: there is no authentication -- expose this only on a trusted LAN.
Changes are written to commands.json and take effect the next time the voice
keyboard process (voice-keyboard.py) starts.
"""

import argparse

from flask import Flask, jsonify, request

import vk_config

app = Flask(__name__)

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Super Earth // Voice Command Admin</title>
<style>
  :root {
    --se-yellow: #ffe401;
    --se-yellow-dim: #c9b400;
    --se-ink: #0c0c0a;
    --se-panel: #16160f;
    --se-panel-2: #1f1e14;
    --se-line: #3a3722;
    --se-text: #f3eecf;
    --se-muted: #b6ad84;
    --se-red: #e0322b;
    --se-blue: #2b6cff;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background:
      radial-gradient(circle at 50% -10%, #23210f 0%, var(--se-ink) 60%);
    color: var(--se-text);
    font-family: "Helvetica Neue", Arial, sans-serif;
    min-height: 100vh;
  }
  .hazard {
    height: 12px;
    background: repeating-linear-gradient(
      45deg, var(--se-yellow) 0 22px, #0c0c0a 22px 44px);
  }
  header {
    padding: 22px 24px 18px;
    border-bottom: 2px solid var(--se-line);
    background: linear-gradient(180deg, #1c1b10, #100f09);
  }
  header .eagle { font-size: 30px; line-height: 1; }
  header h1 {
    margin: 8px 0 2px;
    font-size: 26px;
    letter-spacing: 4px;
    text-transform: uppercase;
    color: var(--se-yellow);
    text-shadow: 0 2px 0 #000;
  }
  header .sub {
    margin: 0;
    font-size: 12px;
    letter-spacing: 3px;
    text-transform: uppercase;
    color: var(--se-muted);
  }
  main { max-width: 940px; margin: 0 auto; padding: 24px 18px 120px; }
  section {
    background: var(--se-panel);
    border: 1px solid var(--se-line);
    border-radius: 4px;
    margin: 18px 0;
    overflow: hidden;
  }
  .sec-head {
    display: flex; align-items: center; gap: 12px;
    padding: 12px 16px;
    background: linear-gradient(180deg, #26240f, #1a1810);
    border-bottom: 1px solid var(--se-line);
  }
  .sec-head h2 {
    margin: 0; font-size: 15px; letter-spacing: 3px; text-transform: uppercase;
    color: var(--se-yellow);
  }
  .sec-head .desc { font-size: 12px; color: var(--se-muted); }
  .sec-body { padding: 14px 16px; }
  .row {
    display: flex; gap: 10px; align-items: center;
    padding: 8px 0; border-bottom: 1px dashed #2b2916;
  }
  .row:last-child { border-bottom: none; }
  input, select {
    background: var(--se-panel-2);
    color: var(--se-text);
    border: 1px solid var(--se-line);
    border-radius: 3px;
    padding: 8px 10px;
    font-size: 14px;
    font-family: inherit;
  }
  input:focus, select:focus { outline: 2px solid var(--se-yellow); }
  input.phrase { flex: 1 1 auto; min-width: 120px; }
  input.aliases { flex: 1 1 auto; min-width: 120px; }
  input.stratval { flex: 1 1 auto; min-width: 120px; letter-spacing: 3px; text-transform: uppercase; }
  select.key { width: 130px; }
  select.type { width: 110px; }
  label.lbl {
    font-size: 11px; letter-spacing: 2px; text-transform: uppercase;
    color: var(--se-muted); min-width: 56px;
  }
  button {
    cursor: pointer; font-family: inherit; font-weight: 700;
    letter-spacing: 1px; text-transform: uppercase;
    border-radius: 3px; border: 1px solid var(--se-line);
    background: var(--se-panel-2); color: var(--se-text);
    padding: 8px 12px; font-size: 12px;
  }
  button:hover { border-color: var(--se-yellow); }
  button.add { color: var(--se-yellow); }
  button.del {
    border-color: #5a2420; color: #ff9a93; padding: 6px 10px; font-size: 16px;
    line-height: 1;
  }
  button.del:hover { background: var(--se-red); color: #fff; border-color: var(--se-red); }
  .group {
    border: 1px solid var(--se-line); border-radius: 4px;
    margin-bottom: 14px; background: var(--se-panel-2);
  }
  .group-head {
    display: flex; gap: 10px; align-items: center;
    padding: 10px 12px; border-bottom: 1px solid var(--se-line);
    background: #211f12;
  }
  .group-head .wake { font-weight: 700; }
  .group-body { padding: 6px 12px 12px; }
  .cmds-label {
    font-size: 11px; letter-spacing: 2px; text-transform: uppercase;
    color: var(--se-muted); margin: 8px 0 2px;
  }
  footer {
    position: fixed; left: 0; right: 0; bottom: 0;
    display: flex; align-items: center; justify-content: space-between;
    gap: 16px; padding: 12px 20px;
    background: linear-gradient(180deg, #1a1810, #0c0c0a);
    border-top: 2px solid var(--se-line);
  }
  button.save {
    background: var(--se-yellow); color: #1a1500; border-color: var(--se-yellow);
    font-size: 14px; padding: 12px 26px;
  }
  button.save:hover { background: #fff15a; }
  #toast {
    font-size: 13px; letter-spacing: 1px; min-height: 18px;
  }
  #toast.ok { color: var(--se-yellow); }
  #toast.err { color: #ff9a93; }
  .note {
    font-size: 12px; color: var(--se-muted); letter-spacing: 1px;
    border-left: 3px solid var(--se-yellow-dim); padding: 6px 12px; margin: 4px 0 0;
  }
</style>
</head>
<body>
  <div class="hazard"></div>
  <header>
    <div class="eagle">&#129413;</div>
    <h1>Voice Command Admin</h1>
    <p class="sub">Super Earth &middot; Managed Democracy Loadout Console</p>
  </header>
  <main>
    <p class="note">Edits are saved to <code>commands.json</code> and take effect
      the next time the voice keyboard service restarts. Spread Democracy responsibly.</p>

    <section>
      <div class="sec-head">
        <h2>Instant Commands</h2>
        <span class="desc">single word/phrase &rarr; key tap, no wake word</span>
      </div>
      <div class="sec-body">
        <div id="instant-rows"></div>
        <button class="add" id="add-instant">+ Add instant command</button>
      </div>
    </section>

    <section>
      <div class="sec-head">
        <h2>Wake Groups</h2>
        <span class="desc">wake word &rarr; following command</span>
      </div>
      <div class="sec-body">
        <div id="group-list"></div>
        <button class="add" id="add-group">+ Add wake group</button>
      </div>
    </section>
  </main>
  <footer>
    <span id="toast"></span>
    <button class="save" id="save">Deploy Changes</button>
  </footer>

<script>
let KEYS = [];
let DIRS = [];
let config = { instant: {}, wake_groups: {} };

function el(tag, cls, attrs) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (attrs) for (const k in attrs) e[k] = attrs[k];
  return e;
}

function keySelect(value) {
  const s = el("select", "key");
  for (const k of KEYS) {
    const o = el("option", null, { value: k, textContent: k });
    if (k === String(value).toUpperCase()) o.selected = true;
    s.appendChild(o);
  }
  return s;
}

// ---- INSTANT ----
function renderInstant() {
  const host = document.getElementById("instant-rows");
  host.innerHTML = "";
  const entries = Object.entries(config.instant);
  if (!entries.length) host.appendChild(el("div", "cmds-label", { textContent: "No instant commands yet." }));
  for (const [phrase, key] of entries) addInstantRow(phrase, key);
}

function addInstantRow(phrase, key) {
  const host = document.getElementById("instant-rows");
  const row = el("div", "row");
  const p = el("input", "phrase", { type: "text", placeholder: "say this…", value: phrase });
  const lbl = el("label", "lbl", { textContent: "Key" });
  const k = keySelect(key || "G");
  const del = el("button", "del", { textContent: "✕", title: "Remove" });
  del.onclick = () => row.remove();
  row.append(p, lbl, k, del);
  host.appendChild(row);
}

// ---- WAKE GROUPS ----
function renderGroups() {
  const host = document.getElementById("group-list");
  host.innerHTML = "";
  for (const [wake, grp] of Object.entries(config.wake_groups)) addGroup(wake, grp);
}

function addGroup(wake, grp) {
  grp = grp || { aliases: [], commands: {} };
  const host = document.getElementById("group-list");
  const box = el("div", "group");

  const head = el("div", "group-head");
  const wlbl = el("label", "lbl", { textContent: "Wake" });
  const w = el("input", "wake", { type: "text", placeholder: "wake word", value: wake });
  const albl = el("label", "lbl", { textContent: "Aliases" });
  const a = el("input", "aliases", { type: "text", placeholder: "comma,separated",
                                     value: (grp.aliases || []).join(", ") });
  const delg = el("button", "del", { textContent: "✕", title: "Remove group" });
  delg.onclick = () => box.remove();
  head.append(wlbl, w, albl, a, delg);

  const body = el("div", "group-body");
  body.appendChild(el("div", "cmds-label", { textContent: "Following commands" }));
  const cmds = el("div", "cmds");
  body.appendChild(cmds);
  const addCmd = el("button", "add", { textContent: "+ Add command" });
  addCmd.onclick = () => addCmdRow(cmds);
  body.appendChild(addCmd);

  box.append(head, body);
  host.appendChild(box);
  box._cmds = cmds;

  for (const [phrase, action] of Object.entries(grp.commands || {})) {
    addCmdRow(cmds, phrase, action);
  }
}

function addCmdRow(cmds, phrase, action) {
  action = action || { type: "key", value: "Q" };
  const row = el("div", "row");
  const p = el("input", "phrase", { type: "text", placeholder: "say this…", value: phrase || "" });
  const type = el("select", "type");
  for (const t of ["key", "strat"]) {
    const o = el("option", null, { value: t, textContent: t === "key" ? "Key tap" : "Stratagem" });
    if (t === action.type) o.selected = true;
    type.appendChild(o);
  }
  const valHost = el("span", "valhost");
  function renderVal() {
    valHost.innerHTML = "";
    if (type.value === "key") {
      valHost.appendChild(keySelect(action.type === "key" ? action.value : "Q"));
    } else {
      const t = el("input", "stratval", { type: "text", placeholder: "U D R L U",
        value: action.type === "strat" ? action.value : "" });
      valHost.appendChild(t);
    }
  }
  type.onchange = renderVal;
  renderVal();
  const del = el("button", "del", { textContent: "✕", title: "Remove" });
  del.onclick = () => row.remove();
  row.append(p, type, valHost, del);
  cmds.appendChild(row);
}

// ---- COLLECT + SAVE ----
function collect() {
  const out = { instant: {}, wake_groups: {} };
  document.querySelectorAll("#instant-rows .row").forEach(r => {
    const phrase = r.querySelector("input.phrase").value.trim().toLowerCase();
    const key = r.querySelector("select.key").value;
    if (phrase) out.instant[phrase] = key;
  });
  document.querySelectorAll("#group-list .group").forEach(g => {
    const wake = g.querySelector("input.wake").value.trim().toLowerCase();
    if (!wake) return;
    const aliases = g.querySelector("input.aliases").value
      .split(",").map(s => s.trim().toLowerCase()).filter(Boolean);
    const commands = {};
    g._cmds.querySelectorAll(".row").forEach(r => {
      const phrase = r.querySelector("input.phrase").value.trim().toLowerCase();
      if (!phrase) return;
      const type = r.querySelector("select.type").value;
      if (type === "key") {
        commands[phrase] = { type: "key", value: r.querySelector("select.key").value };
      } else {
        commands[phrase] = { type: "strat",
          value: r.querySelector("input.stratval").value.trim().toUpperCase() };
      }
    });
    out.wake_groups[wake] = { aliases, commands };
  });
  return out;
}

function toast(msg, ok) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = ok ? "ok" : "err";
}

async function save() {
  const payload = collect();
  try {
    const res = await fetch("/api/config", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (res.ok) { config = data.config; toast("✔ Orders received. " +
      data.count + " commands deployed.", true); }
    else { toast("✖ " + (data.error || "Save failed"), false); }
  } catch (e) { toast("✖ " + e, false); }
}

async function init() {
  const meta = await (await fetch("/api/meta")).json();
  KEYS = meta.keys; DIRS = meta.dirs;
  const res = await fetch("/api/config");
  const data = await res.json();
  if (res.ok) config = data;
  else toast("✖ " + (data.error || "Failed to load config"), false);
  renderInstant();
  renderGroups();
  document.getElementById("add-instant").onclick = () => addInstantRow("", "G");
  document.getElementById("add-group").onclick = () => addGroup("", { aliases: [], commands: {} });
  document.getElementById("save").onclick = save;
}
init();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return PAGE


@app.route("/api/meta")
def meta():
    return jsonify({"keys": vk_config.VALID_KEYS, "dirs": vk_config.VALID_DIRS})


@app.route("/api/config", methods=["GET"])
def get_config():
    try:
        return jsonify(vk_config.load_config())
    except ValueError as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/config", methods=["POST"])
def post_config():
    cfg = request.get_json(force=True, silent=True)
    if cfg is None:
        return jsonify({"error": "Invalid JSON payload"}), 400
    try:
        saved = vk_config.save_config(cfg)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except OSError as e:
        return jsonify({"error": "Could not write commands.json: %s" % e}), 500
    except Exception as e:  # malformed structure the validator didn't name
        return jsonify({"error": "Invalid config: %s" % e}), 400
    count = len(saved["instant"]) + sum(
        len(g["commands"]) for g in saved["wake_groups"].values())
    return jsonify({"config": saved, "count": count})


def main():
    ap = argparse.ArgumentParser(description="Super Earth voice-command admin UI")
    ap.add_argument("--host", default="0.0.0.0", help="bind address (default 0.0.0.0)")
    ap.add_argument("--port", type=int, default=5311, help="port (default 5311)")
    ap.add_argument("--debug", action="store_true", help="enable Flask debug reloader")
    args = ap.parse_args()
    print("Super Earth admin UI on http://%s:%d  (commands.json: %s)"
          % (args.host, args.port, vk_config.CONFIG_PATH))
    app.run(host=args.host, port=args.port, debug=args.debug)


if __name__ == "__main__":
    main()
