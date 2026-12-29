# 🔒 Security and deployment boundaries

MHomeBento is experimental software for owner-operated, private smart homes. It must not be used as a safety-critical controller or publicly exposed.

- The HTTP MCP server binds only to loopback. If remotely accessible, use an authenticated private Tailnet reverse proxy with a trusted HTTPS certificate, exact Host/Origin allowlists, and restricted grants. No public Funnel.
- New installations are simulated and read-only. Use separate random read/control tokens, and only give explicit per-device operations to an owner-approved client. Control can affect the physical world; no background autonomous controls or native arbitrary scenes.
- Never enroll locks, security cameras, alarms, generic power switches/critical loads, heaters or similar devices. Do not disguise a hazardous device as a supported type.
- The Web dashboard serves a static page and only makes read tool requests; a read token is entered into page memory, not local storage or a URL. No external scripts/resources.
- Home Assistant credentials and local device tokens remain in local private files (owner-only). Community cloud adapter is optional, separately installed, read-only, never forwards upstream control/login tools, and requires explicit upstream configuration to disable writes. Its dependency uses unofficial Xiaomi cloud interfaces: use at your discretion; the official HA integration is preferred.
- Reported state is not independent evidence of physical state. A timeout or partial scene is uncertain; never retry automatically. Preserve a manual physical control path.
- The POSIX stdio bridge is a read-only local client, not a new listener. It requires an owner-only read token, trusted HTTPS or loopback, refuses redirects and control-mode credentials, and forwards only explicitly permitted read tools. Never expose the bridge or gateway to the public WAN. No write retransmission through the MIoT command layer; a discovery handshake may retry without operating an appliance.
- Local device-management previews may only rename, move, revoke or remove an existing enrollment. They cannot expand permissions, silently alter scenes or overwrite the original configuration. Review and protect previews as private configuration. Code-only installation stages fresh application files, never migrates credentials or changes the running service.
- Do not publish tokens, QR codes, device IDs, household directories, logs or real configuration. Rotate credentials and revoke access when needed.

Please use GitHub private vulnerability reporting if available. Otherwise open a minimal, non-sensitive issue requesting a private reporting channel; do not post credentials, real appliance records, personal information or detailed exploitation instructions.
