# Experimental standalone community worker (research only)

This is a **research-only** experiment, not part of the packaged MHomeBento v0.11 MCP runtime. It is an original, separately licensed GPL-3.0-or-later prototype for a separately installed [mijiaAPI 5.0.0](https://github.com/Do1e/mijia-api), not a Xiaomi official integration. No third-party source or credentials are bundled. Owner account login, acceptance of upstream terms and exact device enrollment are separate local tasks. No live account/device tests have been conducted.

## Contract

* Documented upstream methods: [get_homes_list, get_devices_list, get_shared_devices_list, get_devices_prop, set_devices_prop](https://github.com/Do1e/mijia-api/blob/main/docs/reference/mijia-api.md).
* Pin 5.0.0: upstream public method docstrings describe home/device `uid` as owning user IDs and raw property responses with exact DID/SIID/PIID, code, value and updateTime (read).
* Owner attests exact Xiaomi UID, home ID, DID, model, spec URN and reviewed power tuple. No account UID extracted from auth tokens. Owner must use locally verified own UID only. Live home and device owner IDs must equal attested UID; shared DID excluded; live catalog verified twice.
* Public MIoT registry spec fetched via fixed HTTPS URL without redirects; verifies exact light/fan service, a unique readable/writable bool power property, correct raw IID mapping.
* Limited one-shot power transaction is strictly boolean. The experimental CLI requires explicit `--owner-pilot --power on|off`, a real local terminal, and typed YES confirmation before creating an upstream client. It is not an MCP tool. No arbitrary raw RPC, scenes, login, or action endpoint. Raw property get before, one raw set, same raw get after. No send if state already equals desired. Require exact successful code 0; code 1, timeout, wrong response identity, old/missing readback timestamp or any failure after send yields ambiguous and never retries. Readback is device-reported, not independent physical verification.
* Reviewed pinned SDK internally uses a `requests.Session`, but that transport attribute is **not documented as a public stable API**. This experimental adapter checks exact Session type, disables redirects, mounts zero-retry bounded adapters, and refuses any upstream session replacement (including during refresh). This can cause auth-expired requests to fail; owner must reauthenticate separately. No private auth or endpoint logic implemented.
* Worker deadline 45 seconds; caller must also set bounded subprocess timeout and treat any lost response as ambiguous. No replays. An isolated host account and one process per authorized device are required before production integration.
* Current prototype private path verification is POSIX only; no Windows claim or real router/device coverage.

## Verify offline

Use an isolated environment with separately installed pinned upstream package and its dependency versions. Tests only use synthetic fake API responses and a loopback HTTP server:

```sh
python -m unittest -v
```

Actual local synthetic POST redirect tests verified responses 307 and 308 do not issue a second request with the hardened Session. Fake transport replacement is denied. Tests do not validate Xiaomi cloud behavior or any actual ownership response, and are not authorization to operate a device.

**Do not deploy or expose this prototype as production MCP.** A separate reviewed integration/permission layer, exclusive access to the owner profile, transport/SDK review upon every update, and user-controlled real-device pilot are still required.

## Owner-controlled pilot (not part of release packages)

No pilot was run by the developers. Review the code and terms, independently install pinned dependencies in a separate venv, complete the upstream provider's own QR login, and prepare an owner-only local enrollment JSON with exact owner UID, home ID, DID, model, public spec URN and unique power SIID/PIID. If the selected device is genuinely your own, you may choose a single ordinary lamp/fan pilot locally after verifying the target and confirming YES. Do not supply the credentials or actual identifiers in AI chat or public logs. Refused, ambiguous, timed-out or stale results must be checked physically, never automatically repeated. This experiment is not an advertised MHomeBento cloud control feature.
