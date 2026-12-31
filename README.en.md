<div align="center">

<img src="web/brand.svg" alt="MHomeBento — Make your home speak MCP" width="100%">

# 🏠 MHomeBento

**Make your Mi Home speak MCP.**

Your home · Your terminal · Your permissions

[![CI](https://github.com/BuBuXSY/MHomeBento/actions/workflows/ci.yml/badge.svg)](https://github.com/BuBuXSY/MHomeBento/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-0.17.0-8b9dff?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-95f2cf?style=flat-square)

[🇨🇳 简体中文](README.md) · [🇬🇧 English](README.en.md) · [🧭 Setup](COMMUNITY_CLOUD.md) · [🧾 Changelog](CHANGELOG.md) · [🔐 Security](SECURITY.md)

</div>

🏡 A lightweight, owner-controlled **Mi Home terminal and private MCP gateway** for Linux, macOS, Windows and OpenWrt. Browse enrolled rooms, devices and device receipts; connect compatible AI clients such as Muse and Codex over a private network. No LLM or database on your router. Home Assistant is optional, not required for the native runtime. MHomeBento is independent and experimental, not an official Xiaomi product or complete replacement for the Mi Home app.

## ✨ What makes it different?

| Feature | Experience |
|:--|:--|
| 🏠 Device catalog | Browse selected homes, rooms, enrolled devices and capabilities |
| 📟 Terminal + Web | Emoji navigation, dark responsive dashboard, paged status reports |
| ⚡ MCP | Private Streamable HTTP, read-only stdio bridge and scoped credentials |
| 🪶 HA-independent | Optional community account reads and exact local MIoT enrollment |
| 🛡️ Owner-first | Read-only by default, explicit grants and no arbitrary actions |
| 🔔 Maintenance | Status watch, code staging, recovery and user startup templates |
| 💻 Multi-platform | Linux, macOS, Windows; OpenWrt BusyBox path with hardware verification pending |

## 🚀 Try a safe demo

From a reviewed source checkout (Python 3.10+):

```sh
python3 mhomebento.py init --dir ./demo-config
python3 mhomebento.py check --config ./demo-config/config.json
python3 mhomebento.py serve --config ./demo-config/config.json
```

In a second terminal:

```sh
python3 mhome.py --token-file ./demo-config/read.token menu
```

🖥️ Or open `http://127.0.0.1:9271/dashboard` and enter the local demo read.token in the password field. **All devices are simulated.** On Windows, use `python -X utf8`. Choose a new private config directory.

## 🧭 Explore the documentation

| Get connected | Operate and maintain |
|:--|:--|
| 🔑 [Community provider / owner QR](COMMUNITY_CLOUD.md) | 🧰 [Backup, upgrade, recovery](MAINTENANCE.md) |
| 📶 [Native MIoT LAN](MIOT_NATIVE.md) | ⚙️ [Native startup](STARTUP.md) |
| 🐳 [Containers](CONTAINER.md) | 🔔 [Status watch](STATUS_WATCH.md) |
| 🪶 [Optional HA Lite](LITE_BACKEND.md) | 🔐 [Security](SECURITY.md) |
| 🤖 [Muse example](examples/muse-code.json) | 📜 [Changelog](CHANGELOG.md) |

## 🧺 Expanded appliance telemetry (read-only pilot)

| New directory candidate | Verified public-spec observations, model-dependent |
|:--|:--|
| 🧺 Clothes airer | Raw status/fault/position codes, remaining minutes |
| 🐾 Pet drinking fountain | Raw fault/mode codes, filter remaining days |
| 💧 Water dispenser | Raw status/fault codes, current/target temperature, filter life percentage |

These are sensor-only community candidates, **not motor, UV, heating, dispensing, feeding or cloud write controls**. Exact public service/property, SIID/PIID, type, range, unit and enum checks are required. Raw codes are not inferred as physical state or safety.

```sh
python3 mhome.py --token-file /private/read.token --json audit --batch --limit 5 --progress
```

Progress goes to stderr; stdout remains JSON. `read_diagnostic_totals` aggregates missing/null/failed/invalid typed receipts without raw error strings. No additional network request is needed. See [community diagnostics](COMMUNITY_CLOUD.md).

### 🛡️ Multiple households: validate before launch

Keep each household's private configuration, read token and port separate. Preflight the actual port before startup; the listener never edits the Host allowlist:

```sh
python3 mhomebento.py check --config ./config/config.json --port 9271
python3 mhomebento.py serve --config ./config/config.json --port 9271
# No-token read-only boundary check in another terminal (private loopback-only configuration)
python3 startup.py verify --config ./config/config.json --port 9271
```

An old-port allowlist fails with `loopback_host_port_mismatch` before credential loading or upstream access, not Xiaomi authorization expiry. The boundary verifier requires 401 for the exact Host without a token, and 403 for unapproved Host and Origin. It does not operate appliances or prove service identity; verify the matching household's read token, version and MCP tool list separately. All three startup commands return 78 for a binding mismatch; correctly bound POSIX root plan/run still refuses with exit 2. 🧪 Disposable demo devices remain off with retained brightness 40% and fan speed 25%, enabling numeric acceptance after confirmed simulated power-on; real appliances are unaffected. See [native startup and recovery](STARTUP.md).

## 🔐 v0.17.0 · Backend authorization-path contract

- 🧭 Existing MCP gateway and connection reports include `authorization_path`: distinguish missing independent official authorization, read-only provider, simulation, read-only credential, disabled writes, missing grants and required live device preflight. Not an account or appliance verification.
- 🪶 Centralized backend write policy: only existing explicitly control-capable backends can configure writes. The summary counts visible enrolled devices and effective configured grants only; no appliance queries or credentials.
- 🎨 Terminal `auth` / `home` and dashboard display the reason without additional tools or upstream requests; retain older gateway compatibility. See [authorization path diagnostics](CONTROL_ACCEPTANCE.md#authorization-path).
- 🔒 The independent official authorization path remains pending; no Miloco/HA SDK, borrowed OAuth identity, unofficial cloud writes or physical control claim.

## 💡 v0.16.0 · Real-device control readiness

🎯 Check one exact ordinary light/fan over a separate read token and loopback MCP. Community cloud explicitly reports no control path. Readiness is neither authorization nor physical success; the owner separately approves one operation and compares fresh readback, Mi Home and physical observations. See [field acceptance](CONTROL_ACCEPTANCE.md). 🧪 Windows CI trials two parallel test shards, retaining every prior selector and the final required gate.

## 🛡️ v0.15.0 · Independent enum recheck and App review progress

- 🔍 Offline recheck for the exact public `zhimi.airpurifier.v6` v1 spec: fan-level and mode accept only raw codes 0, 1, 2, even when an audit claims a valid receipt. Other specs are explicitly shape-only, never inferred percentages or semantics.
- 📊 Private worklists separate device identity and feature review progress; feature counts include only owner-confirmed same-device rows.
- 🔒 No values exported, no v1 worksheet migration, upstream traffic, retry or control. See [offline review](CAPABILITY_MATRIX.md).

## 🧭 v0.14.0 · Device coverage review workbench

- 📋 [Private device review worklist](CAPABILITY_MATRIX.md): prioritize each enrolled row from existing same-home audit pages and owner-selected config, separating offline, timeout, spec/alias, missing receipts and unsampled rows. No rescan.
- 🔎 Optionally include the existing App v1 checklist to reconcile owner-confirmed visible features with captured gateway evidence. Preserve worksheet keys; a purifier raw fan-level code is never a percentage.
- 🔒 Write local enrollment IDs only into a new private worklist, with anonymous stdout summary. No retries, control, login refresh, access changes, root-cause claims or App parity promises.

## 🌿 v0.13.0 · Broader appliance coverage

| 🧭 Improvement | 🔍 Capability and evidence |
|:--|:--|
| 🌬️ [Air purifier](COMMUNITY_CLOUD.md) | Exact public MIoT service/tuple, alias, type and unit checks for power, raw fan-level and mode codes, temperature/humidity, explicitly unit-bearing PM2.5, filter life and used hours. Never confuse an indicator with power or guess units |
| 🧽 [Consumables](DAILY_PROFILE.md) | Historical local review flag for a typed filter-life percentage at or below 20%; no purchase, reset or control |
| 🩺 [Coverage review](CAPABILITY_MATRIX.md) | One prioritized advisory check per audited row; distinguish dependency, authorization, directory offline, upstream timeout, metadata and missing evidence. Anonymous counts, no automatic retry or change |
| 🎨 Terminal and Web | Read-only filter metrics and raw fan/mode codes; a level is not a percentage |

The public exact `zhimi.airpurifier.v6` v1 specification is the reference specimen. It declares no PM2.5 unit, so that field remains excluded. Other models must pass the same checks; old audits remain readable. These are not claims of real App parity or physical control.

## 🛠️ v0.12.1 · Field acceptance follow-up

| 🔧 Improvement | ✅ Behavior and boundaries |
|:--|:--|
| 🕒 [Cooldown receipts](CONTROL_ACCEPTANCE.md) | Distinguish a proven rejection from a possibly attempted operation; retain cooldown, one owner confirmation, and no automatic retry |
| 🔍 [Switch reconciliation](CAPABILITY_MATRIX.md) | Check mixed enrollment scope, exact channel evidence, and owner-entered app observations; do not claim actual app reconciliation |
| 🧪 [Test environment](STARTUP.md) | Use repository-only `python3 run_tests.py` for a comparable environment and skip summary without weakening production root refusal |

These improvements follow independent simulated acceptance. They do not grant new physical-device control, replace hands-on app review, or certify real appliance compatibility.

## ✨ v0.12.0 · A more dependable everyday home terminal

| Track | What is new |
|:--|:--|
| 🔍 [Device diagnostics](COMMUNITY_CLOUD.md) | Distinguish recognized upstream evidence from unattributed receipts without guessing a timeout root cause or retrying automatically |
| 🛡️ [Reliable control receipts](CONTROL_ACCEPTANCE.md) | Separate not-started, possibly-attempted dispatch, exact receipt and independent fresh gateway readback; never replay an uncertain command |
| 🏠 [Mi Home App reconciliation](CAPABILITY_MATRIX.md) | Owner-local manual feature checklist compared with existing audit snapshots; anonymized capability/evidence gaps, no assumed support |
| ⭐ [Daily favorites and review](DAILY_PROFILE.md) | Owner-local aliases and favorites, room summaries, historical offline and verified consumables evidence; sidecars are restricted to the same private directory before inspecting metadata; private labels opt-in, no automatic push or control |
| 📦 [Upgrade and recovery](MAINTENANCE.md) | Native/container source package validation, isolated restoration comparison and preview-first upgrade; exact installer file allowlists exclude stray private files |

> 🔒 The authorization boundary is unchanged. A reported gateway value, a simulated action, an owner-entered App observation and real physical control are distinct evidence. No mandatory full HA, unauthorized cloud writes, pairing, OTA or sharing management.

## 🧭 Five tracks toward Mi Home app functionality

The goal is broad daily terminal/MCP utility for authorized appliances. Inventory, reported observations, operation permission, and physical acceptance are separate evidence.

| Track | Implementation and next step |
|:--|:--|
| 🔍 Compatibility and diagnostics | Read-only gateway indicator/illuminance candidates, exact specifications and anonymized provider failure categories; continue model-specific verification |
| 📊 [Model/property capability matrix](CAPABILITY_MATRIX.md) | Offline counts and snapshot comparisons by exact model/version/field; cohort changes neither identify the same devices nor prove recovery |
| 🧭 [Exact read diagnostics](COMMUNITY_CLOUD.md) | Distinguish public-spec exclusions, typed receipts, channel timeouts and directory availability; optional owner-operated single-device grouped/individual comparison, with no added routine audit calls or automatic retries |
| 🎛️ [Low-risk control acceptance](CONTROL_ACCEPTANCE.md) | Local preview, one owner-confirmed already-authorized ordinary light/fan power, brightness, color temperature or fan percentage action where verified; fresh readback and App comparison, no physical numeric claim or cloud writes |
| 📜 [Local event history](EVENT_HISTORY.md) / [Scene editing](SCENE_PREVIEW.md) | Bounded foreground watcher review, private anonymized archive/emoji summary and offline fixed light/fan scene add/replace/remove proposals; no cloud pushes or execution |
| 🧩 [Official capability roadmap](OFFICIAL_CAPABILITIES.md) | Evidence, gaps and acceptance gates for pairing, sharing, firmware, scenes, consumables and product-specific features |

Offline matrix, scene-edit preview and history tools add no MCP calls. The control pilot requires the owner physically present for the specific authorized appliance and action; demo is not real-world control acceptance. A general authorized independent household API remains unconfirmed, so pairing, sharing, firmware updates and vendor-specific extensions stay in the official app.

## 🎯 Road to 1.0

Version **0.17.0** remains an enhanced pilot. Focus on exact model diagnostics for unknown/unavailable devices, app-state parity, measured latency, recovery, low-risk control acceptance and real cross-platform deployments. CI and simulated MCP tests do not establish physical appliance compatibility.

---

## 🔌 Choose a backend

| Backend | Runtime and scope |
|---|---|
| Standalone | No HA; authenticated MCP runtime with status tools only; real account authorization pending |
| Demo | Python 3.10+ standard library; simulated devices, safe to try |
| Home Assistant | Official Xiaomi Home integration and HA REST; reviewed enrollment, ordinary light/fan/cooling and robot vacuum controls |
| HA Lite (optional) | Genuine slim HA Container, preview-first setup, pinned official plugin and manual authorization |
| MIoT LAN (legacy experimental, opt-in) | Optional python-miio, compatible local devices only, exact model and reviewed power/property mapping |
| Community account (experimental, opt-in) | Separate pinned mijiaAPI 5.0.0 provider, owner QR flow, strictly read-only; not an official Xiaomi API |
| Legacy community adapter (opt-in) | Historical mijia-mcp 0.1.0 path; POSIX only, strictly read-only |

🩺 **Community gateway reliability:** install `requirements-community.txt` (MCP 1.29.0) in a dedicated gateway venv, separate from the provider venv. Use that interpreter for `check`, `serve` and owner startup plans. Missing or incompatible SDKs fail before listening; sanitized transaction failure categories are counted per affected row, not mistaken for device-offline reports or property receipts. Ordinary property labels are separately scoped, without inventing missing upstream causes. See [community setup](COMMUNITY_CLOUD.md) and [startup](STARTUP.md).

Two actual pre-authorization official-container A/B runs of the optional [Lite Backend](LITE_BACKEND.md) reduced median memory by about **20%–22%**. Both original measurements and run links are in the guide. Real appliances and household LAN still require validation.

## 📦 Choose an edition

| | 🪶 Native (no container required) | 🐳 Container |
|---|---|---|
| Runtime | Python 3.10+ on Linux, macOS, Windows, OpenWrt | Docker / Compose running Linux containers |
| Initial setup | Preview then explicit new private configuration directory | Preview then private configuration separate from image |
| Real Mi Home | Existing official HA integration; optional native MIoT lab for supported lights/fans | Reachable, verified official HA HTTPS backend |
| Standalone mode | MCP diagnostics only, official account authorization pending | Same diagnostic-only contract |
| Upgrade | Stage code separately, validate old configuration, manual cutover | Pin image/version, back up private config, validate, manual cutover |

The CI artifact `mhomebento-two-source-editions` contains versioned native and container-source ZIPs plus `SHA256SUMS`. The container-source ZIP is buildable source, not a published registry image. Build the reviewed version locally and retain the previous image and configuration. Run `python3 package_editions.py --out /absolute/new/directory` from the reviewed repository to reproduce both source archives and checksums; private config and tokens are not included.

Prefer native on constrained routers; use the container edition on a suitable Docker host. Neither bundles or silently installs HA. Official Mi Home account authorization takes place in the genuine HA instance. Optional native [MIoT LAN enrollment](MIOT_NATIVE.md) uses community python-miio with an owner-supplied exact device token, for supported local lights/fans only; no HA needed for this experimental route. A container cannot treat the host's loopback address as its own; see the [container guide](CONTAINER.md).

## 🧭 Guided owner onboarding

Once the owner signs in using the separate community provider's own QR flow, run `python3 community_setup.py wizard --executable <absolute-path> --state-dir <private-auth-directory> --dir <new-private-config-directory>`. Select exactly one home and explicit devices in a foreground terminal, then confirm creation of a new read-only configuration. A fresh identity check precedes saving; cancellation never creates the configuration, and the wizard performs no control or service startup. See [the setup guide](COMMUNITY_CLOUD.md), followed by `mhome.py audit`.

## 🏠 Independent experimental routes (no Home Assistant)

See [community account provider](COMMUNITY_CLOUD.md): an owner signs in using the independently installed mijiaAPI 5.0.0 QR flow, selects an exact home ID and reviews an enrolled read-only catalog. The upstream does not prove an unambiguous writable service or ownership, so cloud writes remain disabled. The [native LAN route](MIOT_NATIVE.md) supports exact owner-authorized IP/model/token and explicit control grants for ordinary supported lights/fans; extended sensor/purifier/humidifier mappings remain read-only. Each real household and physical operation needs separate owner-side acceptance. Terminal now has paged whole-home overview, optional foreground owner-confirmed controls and per-device capabilities.

## ✅ Road to 1.0.0: release acceptance (current version is 0.17.0)

Compare the owner's Mi Home app inventory with the selected-home provider coverage report, including unsupported and unmatched rows. Run `python3 mhome.py --token-file /private/read.token --json audit --limit 5` and follow `next_offset`. Each page is read-only and contains no raw account IDs, device IDs from Xiaomi, IPs, tokens, device names or state values. A nonzero exit means not all rows in the page reported; a successful page does not verify physical control. See [community coverage and release gate](COMMUNITY_CLOUD.md).

Before declaring 1.0.0, physically verify each claimed supported model and operation, independent owner sign-in and selected-home inventory, native and container deployments, rollback/recovery, and the actual Muse/Codex client over the owner's private Tailscale network on supported platforms. Keep unverified devices explicitly labeled, never equate an offline simulated test with a real household action, and do not expose research-only cloud writes as production tools.

## ⭐ v0.11: HA-independent providers and terminal experience

Target: permitted official Mi Home account authorization → MHomeBento → private Tailscale HTTPS → Muse/Codex. HA is an optional compatibility backend, not a runtime requirement. **Standalone mode has no real Xiaomi account connection yet.** It exposes two diagnostic tools only, never creates demo devices or a control credential, and rejects all appliance operations. An unavailable device directory is unknown, not an empty real house.

```sh
# Linux / macOS / OpenWrt
sh install.sh --standalone
sh install.sh --standalone --apply
cd "$HOME/.local/mhomebento"
python3 mhomebento.py serve --config ./config/config.json
# Second terminal: python3 mhome.py auth
```
```powershell
# Native Windows PowerShell
.\install.ps1 -Standalone
.\install.ps1 -Standalone -Apply
cd "$env:LOCALAPPDATA\MHomeBento"
python -X utf8 mhomebento.py serve --config .\config\config.json
# Second terminal: python -X utf8 mhome.py auth
```

Or initialize a new private directory with `python3 mhomebento.py init --mode standalone --dir ./config`. Existing installations are never overwritten. No packages, HA, service, firewall, network or Xiaomi account changes. Use the MCP checker's `--require-real-directory` for a stricter readiness check: it rejects standalone pending, demo and legacy backends; only a reachable official HA directory with verified enrolled entities passes. It does not verify physical control.

As of 2026-12-29, Xiaomi's [application access documentation](https://iot.mi.com/new/doc/accesses/direct-access/other-platform-access/application-access) restricts ordinary developers to products they integrated. The [HA integration license](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md) limits reuse of the supplied integration and cloud interface to HA use; [Miloco's license](https://github.com/XiaoMi/xiaomi-miloco/blob/main/LICENSE.md) does not grant general third-party application development rights. A supported, permitted general household API/authorization must be confirmed with Xiaomi before adding a real standalone backend. No private login emulation, borrowed client IDs or copied SDK.

## v0.8: scoped clients, batch actions and four-platform support

An owner may create a new config preview and independent expiring credential for a client (e.g. Muse). Only explicit enrolled device IDs can be read; control operations are a subset of existing owner permissions. A read-only client specifies no `--allow`. The preview changes neither current config nor the running service.

```sh
python3 mhomebento.py client-preview --config ./config/config.json --client muse --device living_room_light --device room_temperature --allow living_room_light:power --expires-hours 168 --output ./config/muse-preview.json
python3 mhomebento.py check --config ./config/muse-preview.json
python3 mhomebento.py client-preview --config ./config/config.json --client muse --revoke --output ./config/revoke-preview.json
```

Review and apply a compatible preview after backing up the private configuration, then restart manually. No secret is printed. Provide the generated local `client-muse.token` via the client's secure credential facility; never chat or Git. Expiry is enforced on each request and before dispatch; revocation takes effect when the reviewed config is applied and the service restarted. A global write-disable leaves existing scoped read access. Preview tickets are bound to the originating credential.

Batch preview/execution allows 1–5 distinct, exact enrolled ordinary light/fan actions with no wildcard, validates the entire group, revalidates before each action and stops at uncertainty. A single-use 60-second ticket cannot be reused or transferred between clients. Manual terminal batch uses a real TTY confirmation:
```sh
python3 mhome.py batch --actions-file ./actions.json --control-token-file ./config/control.token
```
The actions JSON is an array such as `[{"device_id":"living_room_light","operation":"power","value":true}]`. Preview is not user consent. The stdio bridge remains read-only.

### Native deployment
- Linux/macOS/OpenWrt: `sh doctor.sh`, `sh install.sh --prefix /new/dedicated/path`, and explicit `--apply`; use `--code-only` to stage upgrades without config.
- Windows: native Python 3.10+ and Windows PowerShell; `.\doctor.ps1`, `.\install.ps1` previews, `.\install.ps1 -Apply` creates a new demo-only directory under LocalAppData. No execution-policy, firewall, service, credential copying or package changes. `-CodeOnly` stages new code. Run `python -X utf8 mhomebento.py serve --config .\config\config.json` and `python -X utf8 mhome.py menu` on the installed directory.
- POSIX secret file modes and Windows NTFS owner/access rules are verified; broad allows and reparse points are refused. New Windows private config directories are created with a protected DACL and existing ACLs are never silently rewritten. Native Windows supports the core runtime; the newer independent provider uses a private local Windows configuration. The historical mijia-mcp adapter is POSIX-only.
- CI includes Ubuntu, macOS, Windows and BusyBox ash installation smoke. BusyBox smoke is not a real OpenWrt device or all-architecture claim. Physical appliances, Muse runtime and exact router hardware still need owner-authorized acceptance.

## v0.7: everyday Mi Home workflows

```sh
python3 mhome.py auth
python3 mhome.py room Living
python3 mhome.py profile living_room_light
python3 mhome.py history living_room_light --limit 10
```

Authentication diagnostics report MCP credential acceptance and official Xiaomi Home directory accessibility, not a verified Xiaomi OAuth token or appliance connectivity. The owner authorizes Xiaomi Home through the official HA integration browser OAuth flow. MHomeBento does not implement an independent Xiaomi login, reuse integration client IDs or call proprietary cloud APIs. The [upstream license](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md) restricts use beyond its HA integration; independent authorization needs a legitimate supported route. Gateway credentials are separate read/control token files.

Device profiles report available HA registry manufacturer/model/software/hardware metadata for enrolled devices and current capabilities without serial or raw device identifiers. Room overviews include enrolled type counts and a bounded current page, never treating a page as whole-home availability.

Recent history is a bounded in-memory journal of on-demand observations and attempted actions, not full Mi Home cloud history or a background poller. For real homes it is off by default. To enable, locally set top-level `history_enabled: true`, optional `history_limit` (16–1024, default 256), and explicitly set `record_history: true` per approved, registry-bound Xiaomi Home device. The demo enables simulated history. Reads only return recent selected device records (max 50), identity is rechecked and changed bindings fail closed. UTC receive times, limited status or numeric values with reported units, and command outcomes; no raw serials, credentials, database or flash writes. Restart clears history. No automation/actuation follows from a history entry.

## v0.6: Mi Home-only terminal

The official Xiaomi Home integration in HA is the supported route. Only its integration members can be read or controlled; the gateway rechecks membership and a reviewed HA device-registry ID before any write. Previously configured HA entities without a binding remain read-only after membership verification. Re-discover locally and review identity before filling `ha_device_id`; no automatic binding changes. Other HA integrations are out of scope. The two historical experimental Mi Home adapters require explicit `experimental_mi_home: true`, are not official, and are not accepted by manual terminal control. No non-Mi Home protocols, generic backend expansion, unofficial OAuth impersonation, or copy of the restricted [Miloco SDK](https://github.com/XiaoMi/xiaomi-miloco).

Use the same running gateway for AI and the terminal:
```sh
python3 mhome.py menu
python3 mhome.py devices --room Living --kind light
python3 mhome.py state living_room_light
python3 mhome.py compat living_room_light
python3 mhome.py scenes
python3 mhome.py --json devices
```
Default loopback HTTP and local read.token; specify `--url` and `--token-file` before the command as needed for a trusted private HTTPS endpoint.

Manual device control is a separate foreground command, using the owner's control token, exact verified compatibility and a real TTY confirmation:
```sh
python3 mhome.py set living_room_light power true --control-token-file ./config/control.token
```
An operator must type YES; no noninteractive confirmation, retries, or cloud experimental control. These commands are for explicitly authorized appliances; the stdio bridge remains read-only. Device names are sanitized for terminal display. Real devices and Muse still need acceptance.

## Quick start (demo)
```sh
python3 mhomebento.py init --dir ./config
python3 mhomebento.py check --config ./config/config.json
python3 mhomebento.py serve --config ./config/config.json
```
Visit `http://127.0.0.1:9271/dashboard` locally, enter the generated read token in the password field, and view simulated cards. The MCP endpoint is `/mcp`, Streamable HTTP with Bearer authentication (legacy initialize versions 2025-03-26/06-18/11-25). Use private Tailscale Serve with an exact Host/Origin allowlist and restricted grants. No public Funnel or WAN forwarding.

`sh doctor.sh` is read-only. `sh install.sh --prefix /opt/mhomebento` only previews an install; `--apply` creates files in a new directory and initializes read-only demo configuration. No package installs, services, network or firewall changes. Review device resources and ensure Python modules are available first.

## 🔌 v0.5: cross-client and device compatibility

Connecting to MCP is not proof that an appliance is reachable or supports every action. Use the optional standard-library read-only HTTP checker or stdio-to-HTTP adapter:

```sh
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token --device living_room_light
```

A stdio-only local client may launch `python3 /path/to/mcp_client.py stdio --url https://router.example.invalid/mcp --token-file /path/to/read.token` with absolute paths. The token remains in an owner-only file; only trusted HTTPS or loopback HTTP, no redirects, no control credentials, no arbitrary tool passthrough. Native HTTP clients are preferred on Windows; v0.8 also validates local credentials using NTFS ACLs, and both modes remain usable on other platforms when they support Streamable HTTP and Bearer authentication. Python SDK verification covers both HTTP and stdio-to-HTTP with a local demo/fake HA; Real client routing, router architectures and physical actions require separate acceptance. Cloud clients cannot use the private Tailnet unless their runtime has access; do not publish the household endpoint.

`get_device_compatibility` separates reported/unavailable/unknown state, backend limits, detected capabilities and verified operations under the current credential. Snapshot pages are capped at 10 demo / 3 HA / 1 MIoT LAN / 2 community cloud; always follow next_offset. A timeout is not an off state. MIoT library command retries are disabled (read-only discovery handshakes can still retry); fan speed requires feature evidence and a valid reported percentage.

Wi-Fi/Ethernet lights/fans may use the exact-model MIoT LAN mapping or HA. Zigbee, BLE Mesh and Matter devices require a compatible integration/gateway; no direct IP assumptions. Xiaomi's own integration documents limitations for Bluetooth, IR and virtual devices. Sensors, covers, humidifiers and media players remain read-only; ordinary cooling and vacuum actions require exact HA capability and owner enrollment. Locks, cameras, heaters and generic switches are not exposed. See the [compatibility matrix](README.md) and [Xiaomi official integration](https://github.com/XiaoMi/ha_xiaomi_home).

## v0.4: device management and deployment

Local-only commands generate a new owner-only preview beside the existing configuration. Rename or move an enrolled device, revoke an existing permission, or remove it with `--remove`. A scene reference blocks removal or relevant revocation; no privilege expansion or automatic application.

```sh
python3 mhomebento.py version
python3 mhomebento.py probe --config ./config/config.json --kind light --limit 5
python3 mhomebento.py device-preview --config ./config/config.json --device living_room_light --name DeskLamp --room Study --revoke brightness --output ./config/edit-preview.json
python3 mhomebento.py check --config ./config/edit-preview.json
```

The read-only probe reports only bounded enrolled IDs, requested page status and detected capabilities; no credential or backend address is shown. Follow `next_offset` for subsequent pages. Reported/unavailable/unknown counts describe this page, not whole-home online status. The dashboard has room/type filters, both paging directions, gateway backend and page status, and clears stale readings after failed requests or a token change. `get_gateway_info` returns configuration metadata rather than proof of connectivity.

Stage a new version without touching the existing deployment:
```sh
sh install.sh --prefix /opt/mhomebento-0.4.0 --code-only
sh install.sh --prefix /opt/mhomebento-0.4.0 --code-only --apply
python3 /opt/mhomebento-0.4.0/mhomebento.py check --config /opt/mhomebento/config/config.json
```
A fresh directory is required. No credentials are copied and no running service is restarted. Back up the existing private configuration, validate under its service user, test in demo and then read-only mode, and switch the service executable manually in a maintenance window. Retain the original version and compatible configuration for manual rollback. No real router, account or appliance is touched by the test suite.

## Owner-controlled setup
- Review [Chinese setup guide](README.md) and examples for HA, MIoT LAN, and optional cloud. Account authorization is always performed by the owner in the upstream integration. Never place Xiaomi/HA credentials, device tokens or home data in a Git repo or chat.
- `discover` and `import-preview` are local CLI commands. New devices are read-only; existing permissions are preserved. Only the owner applies the preview.
- Separate read and control credentials. Writes off by default. Per-device operation lists, state/range checks and explicit command intention are enforced. Curated light/fan scenes preview then consume a single-use ticket; partial failure stops, no automatic rollback or retry. No locks, security cameras, generic power switches, heaters or raw commands.
- The explicitly enabled legacy community cloud adapter is read-only even if a caller requests writing. Use Xiaomi's official HA integration where possible. Cloud credentials are managed by the separate upstream process; not exposed as MCP tools.
- The web dashboard is read-only: no persistent token storage, no external assets, no controls.

## Muse over private Tailscale

Use [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve), with reviewed exact Host allowlist and only approved nodes. Never enable public Funnel or WAN forwarding. Check from the actual AI runtime, not merely the phone or router. A local Muse Code runtime on a joined host can use the [official streamable_http configuration](https://dev.meta.ai/docs/muse-code/extending) and [example](examples/muse-code.json) with secure environment substitution. Consumer Muse custom connectors use their secure credential store; its separate cloud VM may not reach your Tailnet. Do not expose the household endpoint to solve connectivity.

```sh
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/control.token --expect-control --device living_room_light
```

The second command explicitly checks a control credential, advertised write tool catalog and selected current capability without dispatching a device command. The stdio bridge still rejects control credentials. Keep Muse's approval controls, and test in demo before any owner-approved physical action. Actual SDK integration covers every currently supported demo operation and curated scene, but is not a real Muse or appliance integration claim.

## Testing
```sh
python3 -m pip install -r requirements-test.txt -r requirements-miot.txt
python3 run_tests.py
```
MCP SDK handshake, mocked HA and MIoT transports, mocked cloud upstream, authentication and dashboard routes are tested. Public MIoT specification retrieval and the actual community server's tool discovery were verified without private credentials. Actual OpenWrt architecture, Muse, and real homes still require owner-authorized acceptance testing. Not a full replacement for the Mi Home app.

Original MHomeBento source: MIT. Optional separately installed third-party programs retain their respective licenses; see upstream links in the Chinese README.

🐾 **Pilot diagnostics:** use wizard `--port 9272` for a second household's exact loopback Host/Origin; coverage groups unsupported categories and models; audit reports read-only diagnostic reasons. See [community onboarding](COMMUNITY_CLOUD.md).

⚙️ [Native startup templates](STARTUP.md): owner-reviewed user-level configuration for macOS, Linux and Windows; no automatic activation or elevated service. OpenWrt retains unprivileged foreground setup.

- 📊 Expanded independent read-only directory candidates (switch/outlet, night-light, occupancy/contact/motion sensors, TV) and bounded audit stage timings; actual device support remains unverified. See [community guide](COMMUNITY_CLOUD.md).

🧪 Independent community updates: exact public-spec per-channel switch reads, night-light battery/illuminance, private `audit --values` and optional owner-only two-device `audit --batch`. See [community guide](COMMUNITY_CLOUD.md). Cloud writes remain disabled; actual latency and physical values require owner verification.

See [incremental verification](COMMUNITY_CLOUD.md#增量验收与故障定位--incremental-verification) and [safe restart](STARTUP.md#安全重启--safe-restart) for anonymous value diagnostics, full chunk timing coverage, and exclusive loopback startup.
