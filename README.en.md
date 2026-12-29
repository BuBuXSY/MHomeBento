# 🏠 MHomeBento 0.5.0

[简体中文](README.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

MHomeBento is an experimental lightweight **owner-controlled MCP gateway** for OpenWrt and Linux. Connect an AI client to a home via a private HTTPS endpoint. It does not run an LLM, expose a public home network, or automatically control devices.

| Backend | Runtime and scope |
|---|---|
| Demo | Python 3.10+ standard library; simulated devices, safe to try |
| Home Assistant | Official Xiaomi Home integration and HA REST; reviewed enrollment, ordinary light/fan/cooling and robot vacuum controls |
| MIoT LAN | Optional python-miio, compatible local devices only, exact model and reviewed power/property mapping |
| Community Mi Home cloud | Python 3.11+ and separately installed mijia-mcp 0.1.0; strictly read-only, owner-authorized upstream only; not an official Xiaomi API |

## Quick start (demo)
```sh
python3 mhomebento.py init --dir ./config
python3 mhomebento.py check --config ./config/config.json
python3 mhomebento.py serve --config ./config/config.json
```
Visit `http://127.0.0.1:9271/dashboard` locally, enter the generated read token in the password field, and view simulated cards. The MCP endpoint is `/mcp`, Streamable HTTP with Bearer authentication (legacy initialize versions 2025-03-26/06-18/11-25). Use private Tailscale Serve with an exact Host/Origin allowlist and restricted grants. No public Funnel or WAN forwarding.

`sh doctor.sh` is read-only. `sh install.sh --prefix /opt/mhomebento` only previews an install; `--apply` creates files in a new directory and initializes read-only demo configuration. No package installs, services, network or firewall changes. Review device resources and ensure Python modules are available first.

## 🔌 v0.5: cross-client and device compatibility

Connecting to MCP is not proof that an appliance is reachable or supports every action. Use the optional standard-library POSIX read-only HTTP checker or stdio-to-HTTP adapter:

```sh
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token --device living_room_light
```

A stdio-only local client may launch `python3 /path/to/mcp_client.py stdio --url https://router.example.invalid/mcp --token-file /path/to/read.token` with absolute paths. The token remains in an owner-only file; only trusted HTTPS or loopback HTTP, no redirects, no control credentials, no arbitrary tool passthrough. Native HTTP clients are preferred on Windows and remain usable on other platforms when they support Streamable HTTP and Bearer authentication. Python SDK verification covers both HTTP and stdio-to-HTTP with a local demo/fake HA; Muse, router architectures and physical appliances remain untested. Cloud clients cannot use the private Tailnet unless their runtime has access; do not publish the household endpoint.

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
- The optional community cloud adapter is read-only even if a caller requests writing. Use Xiaomi's official HA integration where possible. Cloud credentials are managed by the separate upstream process; not exposed as MCP tools.
- The web dashboard is read-only: no persistent token storage, no external assets, no controls.

## Testing
```sh
python3 -m pip install -r requirements-test.txt -r requirements-miot.txt
python3 -m unittest -v
```
MCP SDK handshake, mocked HA and MIoT transports, mocked cloud upstream, authentication and dashboard routes are tested. Public MIoT specification retrieval and the actual community server's tool discovery were verified without private credentials. Actual OpenWrt architecture, Muse, and real homes still require owner-authorized acceptance testing. Not a full replacement for the Mi Home app.

Original MHomeBento source: MIT. Optional separately installed third-party programs retain their respective licenses; see upstream links in the Chinese README.
