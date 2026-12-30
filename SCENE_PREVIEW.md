# 🎬 Fixed-scene edit proposal / 固定场景编辑预览

MHomeBento supports locally configured fixed scenes (up to five distinct
ordinary light/fan actions). The new owner-local `scene_preview.py` provides
a small offline add/replace/remove workflow. It **never initializes a backend,
connects to a home, reads a token, requests a control ticket, executes a scene,
enables rights, changes a running config, restarts a service or imports Mi Home
cloud automation**. Existing live execution and permission checks are unchanged.

## 🔐 Prepare an exact local proposal

Use only a private owner terminal, a trusted local config, and a private
JSON file containing **one** exact scene object. An illustrative demo scene:

```json
{
  "id": "evening_lamp",
  "name": "晚上阅读灯",
  "actions": [
    {"device_id":"living_room_light", "operation":"brightness", "value":20}
  ]
}
```

Use device IDs and operations you already enrolled and authorized;
do not guess IDs or copy unreviewed actions supplied by another program.
The new tool checks that owner writes are **already enabled** for add and
replace, and each action is already in its device permission list. A scene
may involve existing clients that already have permissions for all its
devices; review which clients can see and run the proposed scene before
applying. The tool does not change existing client/device grants. Demo
installs are read-only by default; this tool deliberately cannot enable
owner writes. Do not enable real-device writes merely to create a scene.
A read-disabled owner config may still remove one existing scene.

Use absolute paths under a dedicated private physical directory; the scene
input itself can live in another private directory. For POSIX it must be
owner-owned and mode 0600 or stricter; parent mode 0700 or stricter.
For Windows use protected owner-only local NTFS ACLs. Do not share the
configuration or proposal, including in Git.

## 👀 Preview first, save only if explicitly requested

```sh
P="$(cd ./config && pwd -P)"
# The owner creates and reviews $P/my-scene.json privately first.
# Dry-run: only anonymous counts, no saved file.
python3 scene_preview.py --config "$P/config.json" add --scene-file "$P/my-scene.json"

# Save a NEW private sibling configuration; existing config/service untouched.
python3 scene_preview.py --config "$P/config.json" --output "$P/scene-proposal.json" \
  add --scene-file "$P/my-scene.json"

# Replace an existing exact scene ID with the complete reviewed scene object.
python3 scene_preview.py --config "$P/config.json" --output "$P/replace-proposal.json" \
  replace --scene-file "$P/my-scene.json"

# Propose removing one existing exact scene ID.
python3 scene_preview.py --config "$P/config.json" --output "$P/remove-proposal.json" \
  remove --scene-id evening_lamp
```

The replace/remove examples apply only if that scene already exists in the
input configuration; a saved add proposal does **not** itself create a live scene.
On Windows use `python -X utf8` and absolute physical paths. All commands
return anonymized counts, not names, IDs, values, config contents or credentials.

Review a generated sibling proposal privately, including the full difference
and existing client scene permissions. Back up the original and follow the
owner-controlled [maintenance process](MAINTENANCE.md) only if you intend to
adopt the proposal. Keep original tokens and exact device identity bindings
under their existing controls; nothing is copied to a separate deployment.
There is no apply-live, execute, account login, discovery, force or overwrite
option. Invalid input produces no proposal. Use a new output filename each run.

## 🧩 Boundaries

- Supports only explicit Demo, HA Xiaomi Home configuration, or explicitly
  enrolled experimental native MIoT LAN; community-cloud and pending
  standalone modes are refused. Scene edits are **static** config validation
  only, not verification of current capabilities, device status, cloud
  ownership, credential validity or actual authorization.
- Uses the gateway's existing operation enrollment/value rules. New native
  actions must also fit the existing exact configured property map, range and
  step; HA needs an existing device registry binding. Two actions on the same
  device/backend target are rejected. No generic sockets, arbitrary commands,
  unknown devices, lock/camera actions, moving/heating devices or custom
  write operations are introduced.
- Only the `scenes` catalog changes in the proposed config, preserving all
  other fields. Rejects unexpected scene/action fields, malformed JSON,
  duplicate keys, excess size, duplicate scene/device IDs, invalid grants,
  unsafe paths, symlinks/hardlinks and existing output paths.
- Actual gateway startup still checks configuration and credentials; live
  preflight revalidates target identity, current state, capabilities and
  permitted range with explicit owner-approved control before execution.
  Offline success does not prove a scene can run in the physical home.
  Mi Home cloud scene synchronization, timed automation and remote event
  triggers remain separate unsupported features.

## 🧪 Verification

`python3 -m unittest -v test_scene_preview` covers private local file checks,
exact add/replace/remove, no runtime backend or credential read, malformed
and unsafe actions, static HA/LAN mappings, real CLI preview output and
actual Demo Gateway loading of the new proposal without any execution ticket
or device command. No actual home account, appliance, native Windows hardware
or OpenWrt hardware was tested by this offline suite.
