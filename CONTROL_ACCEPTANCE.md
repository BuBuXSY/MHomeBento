# ✅ 低风险设备控制现场验收 / Owner control acceptance

MHomeBento's one-device acceptance pilot does **not** turn an API acknowledgment
into a claim of physical control. It reuses the existing terminal's single
approved operation, and keeps gateway evidence separate from explicitly entered
owner observations. No new remotely callable MCP control tool, permission,
credentials, account authorization, scene execution or cloud write is added.

本工具用于米家 App 对账及逐设备现场验收：仅普通灯和普通风扇的布尔电源操作，以及已授权且当前开启设备的亮度、风速百分比和有可靠 Kelvin 读回的灯具色温设置。
没有新增权限、云写接口、自动切换、自动回滚、设备配网、固件更新或门锁/摄像头控制。
不要在有危险负载、旋转部件接触风险、自动化冲突、其他人在操作或无法现场确认安全
时使用。选择一个账户和设备已明确授权的普通设备，由所有者本人操作；社区云读模式
不支持本验收写入。必须先按既有 HA 或精确本地 MIoT 流程合法登记该设备、明确启用
该设备的具体操作权限并准备控制凭证。既有 read.token 不能执行此验收；绝不因此升级其
权限。使用独立私有控制凭证，确保凭证不是聊天消息或共享日志的一部分。

<a id="authorization-path"></a>

## 🔐 v0.17.0 授权路径诊断 / Authorization-path diagnostics

已有 `get_gateway_info` 与 `get_connection_status` 返回附加 `authorization_path`
(schema version 1)，不增加工具或额外上游请求。前者完全基于已加载配置，后者原有目录
检查仍可能访问上游；嵌套摘要的 `summary_network_calls=0` 只描述摘要自身。
`mhome.py ... home` 与 `auth`、Web 面板显示固定分类；旧网关保留既有行为。

| status | 含义 / Meaning |
|---|---|
| `awaiting_official_authorization` | 独立空网关，尚无官方授权 / Independent authorization pending |
| `provider_read_only` | 社区目录后端，严格只读 / Community read only |
| `simulation_only` | 演示，不连接设备 / Simulation only |
| `no_visible_enrollment` | 当前凭证范围没有设备 / No visible device enrollment |
| `gateway_writes_disabled` | 网关未启用写入 / Writes disabled |
| `credential_read_only` | 当前读取凭证无控制 / Read credential |
| `no_visible_operation_grants` | 当前可见设备无操作许可 / No visible operation grants |
| `live_device_preflight_required` | 有配置许可，实际状态和能力仍未核验 / Configured grant, live preflight still required |

`backend_has_real_control_route` 仅描述现有后端类别是否有真实控制实现，
**不**表示已获得上游授权或某台设备已可控；`credential_control_catalog` 表示当前凭证
现有的工具目录策略，不保证任何单台设备的实际可控性。各计数仅限当前可见范围；
`upstream_authorization_verified`、`device_capability_verified` 和
`physical_verification` 固定为 false；独立模式设备数为 null 而非已核实的零。
本功能不新增第三方 OAuth 应用身份、SDK、云写权限、设备探测、登录、摄像头或自动化。
仍按下文单台真实设备流程；不从 Miloco 或官方 HA 集成借用账号身份或令牌。

The summary is strictly local configuration evidence. Existing directory checks are unchanged.
Its backend route classification is not account authorization or physical readiness;
only the existing exact-device, owner-approved live preflight can establish additional evidence.
No new provider, credential workflow, control operation, or appliance query is added.

## 0. 🧭 真实设备就绪检查 / Read-only readiness (v0.16.0)

先只选择一台能现场观察的普通灯；无 HA 的用户先按
[MIoT_NATIVE.md](MIOT_NATIVE.md) 使用已合法持有的精确设备令牌、IP 和型号创建
隔离只读 LAN 配置。不要修改原两套社区网关，也不要从社区云读值推断可写。
在所有者本机、确认这台设备属于自己后，仅对该 ID 执行：

```sh
python3 control_acceptance.py --readiness --url http://127.0.0.1:9271/mcp \
  --read-token-file ./config/read.token --device example_lamp
```

仅使用独立 read.token；不允许 --target、--apply、control.token 或远端地址。
检查 MCP 握手、只读工具目录、精确设备身份、报告状态及当前检测到的布尔电源能力。
不扫描、无控制请求，不返回设备名/ID/房间/地址、状态值或凭证。需要时独立读取
两次，不能把读数当物理效果或授权。社区云直接报告
`community_read_only_no_control_path`，不访问设备；独立空网关报告
`authorization_pending`。Demo 必须显式 --demo，结果为 `simulation_readiness_only`。
真实后端只有 `ready_for_owner_grant_review` 表示可以进入所有者审核，**不是已授权、
已控制或物理验收成功**。状态不明、能力不明、身份冲突、令牌角色错误即停止。
退出 0 仅代表所选路径就绪；1 是未就绪；2 是参数/本机凭证拒绝。

就绪后由主人另行确认一个设备的 power 权限（LAN 见 native_grant.py 的新私有预览），
在隔离环回网关执行下方单次操作；检查原米家网关不变。首轮只做电源开/关，各次
分别由本人确认，再根据准确读回逐项评估亮度和色温；没有合法 LAN 令牌或支持
的直连设备则记录 blocked，不尝试提取凭据、启用云写或安装 HA 作为默认替代。
真实回执只有 `owner_observed_match` 才记录所有者报告的电源变化一致；
数值结果仅为 App/网关设置一致。不能把就绪、模拟或历史记录计作完成。

For the first field pilot, check one owner-selected exact ordinary light through
a loopback read-only gateway. Community cloud stops before device queries.
A ready result means grant review may be considered, not control permission or
physical verification. Only after separate owner approval of a specific operation
use the existing interactive command below; no credential extraction, cloud write,
automatic retry, production migration or remote AI action.

## 1. 本机只读预检 / Local preview (default)

在安装代码目录、已启动的本机网关所在主机执行（替换为真实精确 ID、私有路径和端口）：

```sh
python3 control_acceptance.py --url http://127.0.0.1:9271/mcp \
  --control-token-file ./config/control.token --device living_room_light --target on
```

Windows PowerShell 使用 `python -X utf8`，每条命令写在一行或使用 PowerShell 自己
的续行符。容器版在宿主机终端执行，使用所有者已经映射的精确本机环回端口，不在
容器内公开其他端口。OpenWrt 必须已有真实兼容 HA/MIoT 测试部署及前台终端。
只接受数值环回地址（127.0.0.1 或 [::1]），不通过公网、远端 MCP 或不受信网络
做物理验收；不通过 Tailscale 远程叫 AI 代执行。

预检检查已存在的控制凭证、合法后端、设备 ID、类别、已授权 operation、当下可验证
布尔能力和明确 on/off 状态。它不发送操作。若本就处于目标状态，
`already_in_requested_state` 不能证明一次物理状态变化；选择新的明确现场测试目标前，
先评估安全。状态未知不能视为关闭。需要现场确认时，请在同一终端运行同一命令加
`--apply`。

## 2. 单次、现场交互执行 / One interactive operation

```sh
python3 control_acceptance.py --url http://127.0.0.1:9271/mcp \
  --control-token-file ./config/control.token --device living_room_light --target on --apply
```

该命令要求真实交互终端（stdin 与 stderr 的 TTY），不接受管道自动确认，也不得让 AI
用伪终端替本人确认。明确核对房间、设备、ID 和动作。分别输入当前肉眼/现场观察及米家
App 中的电源状态（`on`、`off` 或 `unknown`）；两者必须与新读取的原始状态一致，
否则不发送操作。确认一次具体动作输入 `YES`；其他答案取消。提交前重新核对精确身份、
权限及原始状态，再使用现有 `ManualControlLink.control_once`，由网关自身执行最后
的设备与授权检查；不能排除动作期间来自其他客户端的变化，现场请停止其他操作。

单次发出后核对网关返回的目标设备和状态，再读取一次当前状态。只有回执与新状态均一致，
才请求本人再次分别输入现场及 App 的观察结果。所有观察都符合目标时，
`owner_observed_match` 表示**所有者报告的物理与 App 对账一致**，不表示机器人独立
目测。若 App 延迟、读回失败、接收状态不确定或有人改变设备，记录该次结果为未验证；
不要自动重发、不要自动反向开关。恢复此前状态如确实需要，应由所有者另外确认并
从原有手动工具发出单独动作；本工具不自动恢复。

## 3. 已开启设备的单次数值设置 / One setting on an already-on device

保留原来的 `--target on/off` 电源用法（`--operation power` 可省略）。
数值设置必须指定 `--operation` 和整数目标：灯具亮度 `brightness`
（百分比）、普通风扇 `percentage`（百分比）或灯具
`color_temperature`（Kelvin）。单位从既有实时可验证能力中核对，
不会把米家档位、转速、色温滑块、摄氏温度或百分比互相推算。
每个操作都要求自己的既有权限，不会代为授予或扩大控制范围。

```sh
# 只读预检，不发送操作；需已经开启且存在明确亮度回读的普通灯
python3 control_acceptance.py --url http://127.0.0.1:9271/mcp \
  --control-token-file ./config/control.token --device living_room_light --operation brightness --target 60
# 类似，以真实已登记设备和已授权的单位为准
python3 control_acceptance.py --url http://127.0.0.1:9271/mcp \
  --control-token-file ./config/control.token --device ordinary_fan --operation percentage --target 50
python3 control_acceptance.py --url http://127.0.0.1:9271/mcp \
  --control-token-file ./config/control.token --device living_room_light --operation color_temperature --target 4500
```

如预检成功，所有者在设备旁再次运行明确的同一条命令加 `--apply`；
不要让 Muse 或其他 AI 代为确认。一旦设备关闭、权限失效、实际数值或步长
不可核实、超出实时范围、目标值已相同、身份/启用状态/设置值/范围变化，则
本次不执行设置。HA 的色温需同时在明确的 `color_temp` 模式且有 Kelvin
属性，避免把 RGB 颜色模式的旧色温当成当前设置；HA 风扇需报告明确、整数兼容的
`percentage_step` 或 `speed_count`（百分比步长必须整除 100，两项都存在时需相符），
与当前能力范围求交，只允许该整数档位网格上的当前值和目标值。缺失元数据、三档等
无法准确整除 100 的步长、互相冲突的元数据均拒绝，不将档位四舍五入；MIoT 要有经过验证且一致的
准确属性范围。亮度沿用网关已知的 0–255 整数比例转换到最接近的整数百分比，
风扇及色温使用严格整数百分比和 Kelvin 读回。对账采取严格的归一化值等于目标，
即使网关自身回执允许少量误差，现场试验仍可能判未验证。

确认前要求用户分别确认现场设备电源为 `on` 及米家 App 当前展示的整数设置值；
若 App 只显示档位、不提供该单位/数值，输入 `unknown`，不要猜测。输入
`YES` 后立即再次检查当前设备仍开启、精确权限、值和范围仍一致，再调用原有
单次操作工具。不同客户端同时操作仍可能造成读取与执行之间的竞争条件；
不是原子锁，必须确保无人或自动化改变该设备，尤其 HA 设置服务可能唤醒刚被
关闭的灯。无需为此停用原有自动化或改动账号权限；不满足现场安全条件就不执行。

操作后只有原控制回执和新查询的数值都准确匹配且设备仍报告开启，才要求用户
再次录入现场观察的电源状态及 App 整数设置值。**亮度、风速、色温的真实物理量
不能凭肉眼或听觉核准**；`owner_app_match_physical_value_unverified` 表示
所有者报告 App 设置值及前后电源观察与网关证据相符，不表示测出了实际流明、
转速或色温。数值回执 `physical_numeric_verification`、
`physical_verification`、`owner_observation_matches` 都固定为 false，
独立的 `owner_app_value_matches` 与 `owner_power_observation_matches`
记录用户自述对账。当数据或能力不可靠时拒绝或报告未核实；没有自动重试、反向操作、
自动恢复或额外控制，也不开放任何独立云写路径。

## 4. 回执及模拟 / Receipts and simulation

stdout 输出固定字段的 JSON：设备类别、后端、请求电源状态或数值/单位与已核实范围、前后网关状态/设置值、用户自述
观察、发送状态和状态分类。不包含设备 ID、家庭/房间/名称、原始响应、账号、令牌或
网络地址。提示走 stderr，实际执行需操作者的终端输入；可审阅后只分享脱敏 JSON，
不要共享终端完整记录（其中确切设备名/ID 仅供现场核对）。状态分类：

| Status | Meaning |
|---|---|
| `preview_ready` | Read-only readiness, no power request |
| `already_in_requested_state` | No meaningful transition to test, no request |
| `preflight_refused` / `owner_baseline_unverified` / `cancelled` | No request attempted |
| `dispatch_not_started` | Local client evidence shows the write never reached the transport-open call; no request sent by this pilot |
| `gateway_cooldown_refused` | Exact gateway-local cooldown refusal received after transport; this request did not reach backend dispatch. Exit 1; do not retry automatically |
| `dispatch_uncertain` | Write transport may have been attempted, but exact outcome not verified; do not retry |
| `gateway_readback_unverified` | Receipt or fresh gateway state failed to match; no retry |
| `owner_observation_unverified` | Gateway readback alone; owner comparison unverified |
| `owner_observed_match` | Owner-reported physical/App observations match the exact request and gateway evidence |
| `owner_app_match_physical_value_unverified` | Owner-reported App setting and physical on-state match exact numerical evidence; actual physical magnitude remains unknown |
| `simulation_match` | Explicit demo-only exercise; never physical success |

Exit 0 represents only preview readiness, simulation match or owner-reported power/App setting match,
depending on the explicit mode; exit 1 is other receipts, exit 2 is CLI/configuration
refusal. `physical_verification` deliberately stays false because no independent
physical observer is supplied by this program. `owner_observation_matches` separately
records the owner’s input. Never count simulation or preview as actual appliance support.

To exercise a disposable demo with already-approved local demo power rights, add
`--demo`. The real mode rejects demo, and demo mode rejects all real backends.
In a disposable demo only, the retained brightness and fan percentage start at 40% and 25% while devices remain off; first use an explicitly confirmed demo power-on, then preview the numeric operation. No fixture injection is required. / 模拟设备默认保持关闭，记忆亮度 40%、风速 25%；先确认模拟开机，再预览数值操作。
Do not manually enable control on an existing home for testing. Real physical
verification remains pending until an appliance owner performs the above field
comparison for that exact device and supported operation. It proves neither
every model nor every capability of Mi Home.

## 5. 控制故障阶段 / Local dispatch evidence

电源与数值验收均追加固定枚举 `dispatch_stage` 及布尔字段（保留原回执格式和
`command_dispatch` 语义）。这是本次客户端内存中真实观察到的执行阶段，
不是分析设备日志或预测命令是否到达。预检读查询、握手和控制后读回不会覆盖
单次 `set_device` 发送阶段。不创建持久日志，不记录请求 ID、URL、设备标识、
令牌、原始请求/响应或异常文字。不自动重试，即使确认本次没有开始发送。

| `dispatch_stage` | Evidence |
|---|---|
| `not_started` | This pilot never prepared a write request; e.g. preview, refused/cancelled preflight |
| `request_preparing` | Local write request preparation started, but transport-open invocation did not start |
| `transport_open_started` | Transport invocation started; any connection or TLS failure is **possibly attempted**, not proof of non-execution |
| `http_response_started` | HTTP response handling began, but exact write receipt could not be verified |
| `http_error_response_received` | HTTP error response observed; not sufficient to prove appliance non-execution |
| `rpc_envelope_received` | Matching JSON-RPC envelope received, but no exact decoded write receipt yet |
| `gateway_pre_dispatch_cooldown_rejected` | Exact, error-only, correlated gateway cooldown evidence; request reached gateway, not backend dispatch |
| `exact_receipt_received` | Exact enrolled target receipt decoded; not necessarily matched, and fresh readback may have failed |
| `fresh_gateway_readback_matches` | Command receipt and separate fresh gateway readback both matched; physical verification remains separate |

`owner_confirmation_received` 只表示用户输入了 YES；`final_preflight_passed`
表示确认后的精确身份、当前状态/值及能力检查通过；`gateway_fresh_readback_matches`
表示已取得匹配回执且独立新读回一致。YES 或预检通过**不表示已经发出**命令。
只有本次客户端的 write transport 入口未被调用才可报告 `not_attempted`；
本地构建请求失败可返回 `dispatch_not_started`。只要调用了该入口，即使连接拒绝、
HTTP 错误、普通 JSON-RPC 拒绝、缺失服务端记录或设备值未变化，也不能据此判定从未发送、
从未执行，必须保留 `possibly_attempted`，不要自动重发、反向操作或恢复。
唯一新增的明确拒绝类别是本机网关既有 3 秒设备写入冷却限制：网关在授权和值检查之后、
后端发送之前拒绝单个 `set_device` 请求时，以对应 JSON-RPC ID 的错误回执携带固定
`_meta["mhomebento/pre_dispatch_rejection"]`，内容只含版本 1、`device_cooldown`、
`before_dispatch: true`。验收程序严格核对完整错误信封、类型、枚举与内容形状，才报告
`gateway_cooldown_refused`，阶段 `gateway_pre_dispatch_cooldown_rejected`，
`command_dispatch=rejected_before_dispatch`。这不表示传输没开始，也不代表设备整体状态已核实。
不凭错误文字、上游异常、旧网关回复、其他错误或群组部分执行推断冷却；证据缺失/不合格仍不确定。
仍然禁止自动重试，冷却结束后如确需测试，应由操作者再次预检并单次确认。
若取得精确回执但后续读取不一致，保留 `receipt_received` 并报告未核实。
任何旧版不确定回执都不能通过本更新事后重新定性；如果仍需测试，先由所有者
重新核对实际状态和环境并独立确认新的单次操作，不沿用此前确认。

若只需向维护者提供匿名故障信息，请仅分享 `status`、`command_dispatch`、
`dispatch_stage` 和上述三个布尔字段（以及 `simulation`），不要分享完整终端记录、
真实设置值、设备名称、地址、标识或凭证。不额外落盘或自动上传任何审计信息。

The additive client-side phase field and three booleans are observations of
this one pilot, not device logs. Owner confirmation and fresh preflight
success do not imply that a write was sent. Only a recorded failure before
invoking the HTTP transport can be classified as not attempted by this
client. After that invocation, even a generic refusal, transport fault, error
response, missing gateway log or unchanged device state cannot prove that the write
was not sent or executed. The sole new specific refusal is a matching exact
single-device gateway error receipt with fixed, versioned
`_meta["mhomebento/pre_dispatch_rejection"]` (schema 1, reason
`device_cooldown`, before_dispatch true). It is emitted only from the unchanged
local three-second device cooldown guard before backend dispatch. The pilot reports
`gateway_cooldown_refused` (exit 1), `gateway_pre_dispatch_cooldown_rejected`
and `rejected_before_dispatch`, not `not_attempted`. This does not imply local
transport never started or verify the overall device state. Legacy text-only,
malformed, uncorrelated, provider and group failures do not establish this
proof; they retain uncertainty where applicable. A cooldown refusal still
does not authorize an automatic retry; any later operation requires a new
preflight and confirmation. A decoded exact receipt is also distinct from the
separate fresh gateway readback; both can match without independent physical
verification. `untracked` is reserved for a link lacking this local observer;
it never upgrades an uncertain attempt into proven non-dispatch. The pilot
forbids a second write attempt within the same run, does not auto-retry or
restore, and cannot retrospectively reclassify an earlier uncertain receipt.
For anonymous troubleshooting, share only the fixed status/phase and Boolean
fields listed above, not actual requested/observed values or terminal logs.
No additional audit file, telemetry, private identity, request payload or
credential is retained or transmitted by this feature.

## 🧪 Local verification

`python3 -m unittest -v test_control_acceptance` verifies the actual loopback demo
transport and CLI preview, POSIX PTY demo single-operation flow, pipe refusal, read
token refusal, wrong device/backend refusal, cancellation, state drift,
uncertain/mismatched response with no repeat, and synthetic owner reporting.
Also exercises verified typed percentage/Kelvin values, invalid unit/step/readbacks, already-off refusal, setting changes during confirmation, real CLI numeric preview and POSIX PTY demo brightness, fan percentage and Kelvin settings after ordinary demo power-on, and owner App mismatch cases.
Also injects local request-build failure, transport-open failure without any observed server invocation,
HTTP error, partial response loss after a simulated action, JSON-RPC tool rejection and failed fresh
readback, with one-attempt/no-repeat assertions and privacy-safe phase receipts. No real MIoT devices,
HA household accounts, cloud credentials or physical appliances
were accessed.
