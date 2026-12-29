# 🧪 MHomeBento Lite Backend experiment

**Not a replacement Xiaomi client.** Keep the genuine official Home Assistant
runtime and use Xiaomi's unmodified official integration only from within HA for
personal noncommercial testing. The MHomeBento adapter uses HA's public
authenticated REST API, not Xiaomi's internal API, SDK or OAuth credentials.

This experiment compares two fresh **same-image** HA Container instances on a
disposable Linux GitHub-hosted runner. Configuration, plugin release and
resources are equal except that the default profile also loads the
`default_config` meta-integration. The lite profile explicitly enables the
frontend/onboarding, REST API, config and plugin dependencies without the full
default set. This is not a trimmed container image; disk image size does not
change merely from disabling integrations. Both profiles use a throwaway HA
test account and open the Xiaomi Home plugin's initial local EULA form only;
no EULA acceptance, Xiaomi credentials, OAuth, real homes, real devices,
network configuration or production host changes.

The benchmark records:
- elapsed seconds up to the HA REST and MHomeBento MCP readiness probe;
- HA loaded component names/count; five post-readiness Docker stats CPU and
  memory working set samples, median and maximum;
- official image size (uncompressed Docker-reported) and config disk KiB;
- explicitly unverified Xiaomi account and no physical appliances.

The same official stable HA Container 2026.12.4 amd64 digest and Xiaomi Home
v0.5.0 release are used for both. Container port binding is loopback-only;
no host-network mode, no privileged container, no host's credentials. The
plugin is downloaded only on the disposable hosted runner for use within HA,
not incorporated or distributed in this repository. The benchmark artifact
contains measurements only. Run via pull request CI, not on a user's router,
NAS, Mac or Windows host. A successful run verifies an import/config-flow
surface and genuine REST interoperability, not actual Mi Home authorization,
MQTT connectivity, mDNS on a household LAN, camera capability or physical
control. Real low-load hardware measurement would be a separate, owner-approved
acceptance milestone.

Official references:
- [HA default_config](https://www.home-assistant.io/integrations/default_config/)
- [HA container](https://www.home-assistant.io/installation/how-home-assistant-runs/)
- [Xiaomi manifest](https://github.com/XiaoMi/ha_xiaomi_home/blob/v0.5.0/custom_components/xiaomi_home/manifest.json)
- [Xiaomi integration license](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md)
- [Xiaomi legal notice](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LegalNotice.md)

Deployment helper and owner-operated instructions: [Lite Backend](../../LITE_BACKEND.md).
