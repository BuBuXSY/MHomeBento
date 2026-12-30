# 🧭 米家能力与授权路线 / Mi Home capability and authorization roadmap

**Document revision 1.0 · Evidence baseline: MHomeBento v0.11.0 · Reviewed 2026-12-30**

目标是为用户提供尽可能完整的米家终端与 MCP 使用体验，而不是把目录发现、MCP 连通、模拟测试或某次成功回执视为米家 App 功能全覆盖。此表对照公开文档及本项目当前接口，**不代表实际所有设备已接通、不授予新的设备权限**。MHomeBento 是独立社区项目，非小米官方应用。

Our goal is broad Mi Home terminal/MCP utility, not a claim of parity based on inventory, a handshake, simulation or a single response. This is a documented capability gap and authorization assessment, not a feature release or a grant of permissions. MHomeBento is independent, not an official Xiaomi product.

## 🔑 接入的四种含义 / Four different access paths

- **米家 App / Mi Home app**：所有者正常登录并按型号使用官方配网、管理、设备扩展程序及联动功能；适用性依设备、固件、地区与权限而异。 The owner uses the official app; capabilities still vary by model, firmware, region and permissions.
- **官方开发者应用 / Official developer application**：小米的公开控制应用接入文档限定已将自有产品接入平台的开发者控制其自身产品，并有审核和相应服务授权；小米账号 OAuth 并不自动授予普通第三方已有全屋设备访问权限。[A]  The documented developer control-app path is for eligible developers' own connected products and approved services. Account login alone does not establish arbitrary household control rights.
- **官方 HA 集成 / Official HA integration**：在 Home Assistant 内由所有者完成小米 OAuth、选择家庭与设备，使用 HA 的正式接口处理已暴露实体。集成及相关云接口许可明确限定为非商业性 HA 用途；不把其代码、接口、客户端凭证拆到独立软件中。[B][C]  Owner authorization happens inside HA. Use authorized, exposed HA entities through HA interfaces; do not transplant the integration or its related cloud API into an independent application.
- **独立原生 / Independent native**：分别是用户自行安装并授权的独立社区 provider（目录及有限状态只读，非官方第三方 SDK），或明确 IP、令牌、型号的本地实验 LAN 后端（有限低风险控制）。不冒充官方身份、猜测秘密接口或自动扩大权限。 Community and LAN backends are distinct experimental paths. The QR-based provider is read-only in the production bridge; LAN control is limited to individually enrolled, verified devices.

小米 Miloco 也具有智能家居能力，但其项目许可没有把这些接口授权给任意独立软件复用。[D]  Miloco is a separate product subject to its own license; its feature set does not establish reusable third-party API rights.

## 📊 逐项差距 / Feature matrix

Legend: ✅ implemented within stated scope · 🟡 partial · 🔴 not implemented · ⛔ excluded from current production scope.
“开发者”列仅指有相应审核、产品归属和服务权限的开发者，不代表个人用户家庭授权。 “Developer” means the eligible, approved own-product path, not arbitrary household access.

| 功能 / Feature | 米家 App / official app | 官方开发者 / own-product developer | 官方 HA 集成 / HA route | MHomeBento v0.11 基线 / baseline |
|---|---|---|---|---|
| 登录、授权与导入 / Sign-in and import | 官方账号、家庭 / official account and homes | Eligible app + OAuth/service review [A] | Owner OAuth, choose homes/devices [B] | ✅ Gateway tokens + owner community setup; HA optional; official independent account API not established |
| 配网、绑定及解绑 / Provisioning and binding | 型号对应配网、识别与绑定 / model-specific discovery and binding [E] | 产品级配置及开发者调试；非普通家庭设备管理 API / product onboarding configuration | Import already-added devices; no generic onboarding documented [B] | 🔴 Guide owner to App; no binding/reset/credential extraction |
| 家庭、房间、设备管理 / Home, room & inventory | App manages homes and device organization [F] | Product scope only [A] | Import selected homes into HA areas [B] | ✅ Selected-home catalog, local labels/room preview; 🟡 not App cloud room editing or cross-home shared administration |
| 状态及属性 / State & properties | Model-specific status and functions [F][G] | Defined model properties, methods, events [G] | Type/entity mappings, filters and model-specific exceptions [B] | 🟡 Precise read allowlists and diagnostics; unsupported/no-response stays unknown |
| 普通设备控制 / Ordinary device control | Supported model functions | Approved product and supported writable properties/methods [A][G] | Exposed entities, model restrictions [B][H] | 🟡 Explicit LAN/HA operations (device and capability dependent); independent community cloud writes disabled; no claim of physical verification |
| 场景及自动化 / Scenes & automation | Conditions and linked actions [I] | Define supported own-product triggers/actions [I] | HA entities/events can support separately configured HA logic; not documented universal Mi Home scene editing [B] | 🟡 Local fixed scene proposal editing and preview/execution where authorized; no arbitrary cloud scenes, event-driven automation or scene-account management |
| 消息、事件、历史 / Notifications, events, history | Device/app event and history presentation varies [G][I] | Product-scoped features and notifications [G] | Authorized HA integration receives subscribed events/changes [B] | 🟡 Bounded optional local observation/history and owner-private anonymized offline archive; no independent background cloud polling or Mi Home push/history parity |
| 耗材 / Consumables | Compatible products offer consumable information/reminders [J] | Product-level consumable configuration [J] | Only exposed compatible entity values [B] | 🟡 Exact, typed readable properties when available; no universal consumable reset, forecast or purchase actions |
| 家庭/设备共享 / Home or device sharing | Sharing availability and permission vary by product [K] | Product sharing policy configurable; not household admin authority [K] | Import access is separate from ownership; no household sharing-admin API confirmed [A][B] | 🔴 No App sharing administration; separate MCP tokens and local allowlist are not Xiaomi account shares |
| 固件 / Firmware | Model/owner-specific update UI or supported auto OTA [L] | Upload/update own-product firmware; configured permissions [L] | Device control/import is distinct from Xiaomi device OTA; no generic OTA path confirmed in reviewed docs [B] | 🟡 Display version if backend supports it; 🔴 no OTA checking/install/rollback; gateway software upgrade is a different task |
| 专用插件、大型数据 / Product-specific functions | Maps, video, advanced UI subject to model | Products may offer custom UI/data [G] | Explicit limitations include camera video, robot maps, speaker conversation history, automotive/mobile devices [H] | ⛔ No camera/doorbell video, locks or private audio, robot map/decryption, arbitrary actions, vehicle/mobile control |
| MCP / AI remote access | App is not this project's MCP endpoint | No general independent household MCP authority confirmed [A] | Authorized exposed HA functions can be bridged locally | ✅ Scoped HTTP/stdio gateway paths and isolated read/control token model; deployment and remote client acceptance still required |

PR17 merged with all 12 CI jobs passing. Its airer, pet drinking fountain and water dispenser support is **read-only telemetry**, not motor/UV/heater/dispensing capability; physical devices and App comparisons still require owner verification.

## 🛣️ 工程推进及验收 / Implementation track and acceptance

| 优先级 / Priority | 可落实路线 / Implementable path | 完成门槛 / Exit criteria |
|---|---|---|
| P0 · 目录与规格 / inventory + spec | 用公开完整 MIoT URN 与服务、属性 ID、访问方式、类型、单位、取值范围核验读能力；所有者在自己终端通过现有 provider wizard 和审计工具逐家庭对照 App。 / Validate exact typed specifications; owner compares each authorized home's catalog in private. | All returned rows accounted for, deduplicated; App denominator separately recorded; unknown, unavailable, unrecognized and failed all separate; no private identifiers or guesses in exported aggregate report. |
| P0 · 控制闭环 / control loop | 先对已单项授权的普通灯或风扇使用现有受支持 LAN/HA 控制；只读预检、本人确认具体动作、单次指令、回读和本人现场核实。 / Start with enrolled low-risk light/fan controls; preview, owner decision, single action, readback, physical observation. | Exact device/property, supported range and role, owner approval and expected state; ambiguous/failure stops; no automatic resend, no broad cloud setter; simulated and physical results recorded separately. |
| P1 · 场景、事件、耗材 / scenes, events, consumables | 先扩展本地只读报告、有限显式订阅和具备权限的固定场景；米家官方 HA 有可用事件时通过 HA 消费，不移植云接口。耗材从精确规格的真实只读数值开始。 / Read-only local reporting, bounded event access via supported interfaces, known scene operations; exact read-only consumables. | Test stale/missing values, disconnect/reconnect, permission changes and duplicate events; no inferred state, ambient household tracking or unauthorized action; physical comparison required for real claims. |
| P2 · 配网 / onboarding | 提供安全的 App 配网指南与已添加设备的重新发现/登记预览；不模拟扫描或绑定协议。 / Document owner App onboarding and re-discovery; no simulated protocol or binding request. | Owner adds device in official App, confirms home and model, independently verifies newly enrolled read; existing configs remain intact. For actual independent pairing, require a documented authorized interface for that model and explicit owner approval. |
| P2 · 共享 / sharing | 保留本地 MCP 独立凭证与最小设备范围；App 分享、撤销仍由所有者自己完成。 / Keep scoped MCP roles; actual Xiaomi sharing stays in the App. | Separate owner/shared roles, explicit granted/revoked scope; reject unknown ownership and cross-home access. Real sharing admin requires documented owner-authorized interface and explicit confirmation; no changes to others' access based on catalog membership. |
| P2 · 固件 / firmware | 仅显示可核实版本并指向官方 App 更新入口；维护本项目升级与备份另行验收。 / Show supported version data; official app handles device update, independently of gateway releases. | For any future OTA: published model-specific API/authorization, owner-only operation, signed vendor release evidence, eligibility, power/recovery requirements, expected version and verified outcome, explicit approval before execution; cannot claim safe rollback unless supported. |
| P3 · 深度插件 / product-specific | 仅在有合法、受许可、公开记录的专用接口、型号证据及测试设备时设计新功能。高隐私与高风险保持拒绝。 / Only evaluate documented, licensed, model-specific interfaces; preserve high-risk and privacy exclusions. | Capability reviewed individually; no keys/private SDK extraction or workaround for encrypted media/maps; no false claims derived from generic MIoT specs. |

## ✅ 1.0.0 的证据标准 / Evidence gates for 1.0.0

预定正式版是**明确支持范围内**的发行门槛，而非无条件覆盖全部品牌和所有米家功能的承诺。

- 对每个已声明支持的型号与操作分开记录：目录登记、收到状态、App 对照、已检测能力、当前授权能力、真实控制结果；不可将“候选”计为功能成功。 / Track inventory, receipts, App comparison, discovered capability, permission and actual physical result separately.
- 对相同环境的普通用户部署、实际 MCP 客户端、重启恢复、数据新鲜度及权限跨家庭隔离做真实验收；Linux/macOS/Windows/OpenWrt 实机证据分开。 / Verify actual platforms, clients, restart recovery, freshness and scope isolation separately.
- 无官方通用独立全屋接口应继续明确标为未确认，不关闭这项阻塞来制造完成率。 / Keep the unconfirmed independent official household interface explicitly unresolved.
- 仅发布已通过的功能、保留不支持/未验收项，README、英文 README、更新日志与能力表随发布同步。 / Keep both READMEs, changelog and matrix aligned with tested reality.

### 📋 官方独立接口评估清单 / Official-independent interface admission checklist

若后续出现小米公开发布的新接口，先核对发布主体、版本与权限文档，并验证以下条件后再考虑实现，不以网页存在或普通 OAuth 成功代替授权：

1. 可注册的独立第三方应用及与 MHomeBento 相符的许可范围（尤其普通家庭内既有第三方品牌设备）。 / Eligible registered independent app and permitted use, including applicable existing third-party products.
2. 所有者登录、批准、撤销、过期及更新流程；明确地区、家庭、设备的范围与共享权属。 / Owner consent, revocation, expiry/refresh, region, home, device and sharing scope.
3. 与功能对应的受支持接口、类型/错误语义、容量限制、事件交付规则及安全配置。 / Documented endpoints, types/errors, quotas, event semantics and security.
4. 实际型号单项权限、拒绝流程及设备/用户级证据；本地无账号测试后，由所有者在自己的环境完成必要的现场步骤。 / Model-scoped permission and denial evidence, offline tests first; owner handles onsite steps.

本次调研未接入任何真实账号、设备或测试平台，也未向小米发出申请。以上是依据公开资料的工程范围判断，不是法律意见或对第三方服务授权的保证。

This review did not access any account, appliance or test platform, or submit an application to Xiaomi. Its conclusions are engineering scope assessments based on published documentation, not legal advice or guarantees of permission.

## 🔗 参考 / Official primary sources

All sources reviewed on 2026-12-30. Documentation and firmware support may change; recheck before expanding a feature.

[A]: https://iot.mi.com/new/doc/accesses/direct-access/other-platform-access/application-access "Xiaomi IoT developer control-app access"
[B]: https://github.com/XiaoMi/ha_xiaomi_home/blob/main/doc/README_zh.md "Official Xiaomi Home for HA documentation"
[C]: https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md "Xiaomi Home Integration license"
[D]: https://github.com/XiaoMi/xiaomi-miloco/blob/main/LICENSE.md "Miloco license"
[E]: https://iot.mi.com/v2/new/doc/configuration/advance-configure/network-distribution "Product onboarding configuration"
[F]: https://home.mi.com/ "Mi Home product overview"
[G]: https://iot.mi.com/v2/new/doc/configuration/define-features "Product capability definitions"
[H]: https://github.com/XiaoMi/ha_xiaomi_home/wiki/Features-that-will-not-be-implemented "Official HA integration limitations"
[I]: https://iot.mi.com/v2/new/doc/configuration/advance-configure/automation "Automation configuration"
[J]: https://iot.mi.com/v2/new/doc/configuration/advance-configure/consumable-material "Consumable configuration"
[K]: https://iot.mi.com/v2/new/doc/configuration/configuration "Product configuration and sharing policy"
[L]: https://iot.mi.com/v2/new/doc/plugin/basic/ota "Firmware update configuration"

- [A] · [B] · [C] · [D]
- [E] · [F] · [G] · [H]
- [I] · [J] · [K] · [L]
