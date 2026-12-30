# ✅ 低风险设备控制现场验收 / Owner power acceptance

MHomeBento's one-device acceptance pilot does **not** turn an API acknowledgment
into a claim of physical control. It reuses the existing terminal's single
approved operation, and keeps gateway evidence separate from explicitly entered
owner observations. No new remotely callable MCP control tool, permission,
credentials, account authorization, scene execution or cloud write is added.

本工具用于米家 App 对账及逐设备现场验收：仅普通灯和普通风扇的布尔电源操作。
没有新增权限、云写接口、自动切换、自动回滚、设备配网、固件更新或门锁/摄像头控制。
不要在有危险负载、旋转部件接触风险、自动化冲突、其他人在操作或无法现场确认安全
时使用。选择一个账户和设备已明确授权的普通设备，由所有者本人操作；社区云读模式
不支持本验收写入。必须先按既有 HA 或精确本地 MIoT 流程合法登记该设备、明确启用
该设备的 power 权限并准备控制凭证。既有 read.token 不能执行此验收；绝不因此升级其
权限。使用独立私有控制凭证，确保凭证不是聊天消息或共享日志的一部分。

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

## 3. 回执及模拟 / Receipts and simulation

stdout 输出固定字段的 JSON：设备类别、后端、请求电源状态、前后网关状态、用户自述
观察、发送状态和状态分类。不包含设备 ID、家庭/房间/名称、原始响应、账号、令牌或
网络地址。提示走 stderr，实际执行需操作者的终端输入；可审阅后只分享脱敏 JSON，
不要共享终端完整记录（其中确切设备名/ID 仅供现场核对）。状态分类：

| Status | Meaning |
|---|---|
| `preview_ready` | Read-only readiness, no power request |
| `already_in_requested_state` | No meaningful transition to test, no request |
| `preflight_refused` / `owner_baseline_unverified` / `cancelled` | No request attempted |
| `dispatch_uncertain` | A request may have been dispatched; do not retry |
| `gateway_readback_unverified` | Receipt or fresh gateway state failed to match; no retry |
| `owner_observation_unverified` | Gateway readback alone; owner comparison unverified |
| `owner_observed_match` | Owner-reported physical/App observations match the exact request and gateway evidence |
| `simulation_match` | Explicit demo-only exercise; never physical success |

Exit 0 represents only preview readiness, simulation match or owner-reported match,
depending on the explicit mode; exit 1 is other receipts, exit 2 is CLI/configuration
refusal. `physical_verification` deliberately stays false because no independent
physical observer is supplied by this program. `owner_observation_matches` separately
records the owner’s input. Never count simulation or preview as actual appliance support.

To exercise a disposable demo with already-approved local demo power rights, add
`--demo`. The real mode rejects demo, and demo mode rejects all real backends.
Do not manually enable control on an existing home for testing. Real physical
verification remains pending until an appliance owner performs the above field
comparison for that exact device and supported operation. It proves neither
every model nor every capability of Mi Home.

## 🧪 Local verification

`python3 -m unittest -v test_control_acceptance` verifies the actual loopback demo
transport and CLI preview, POSIX PTY demo single-operation flow, pipe refusal, read
token refusal, wrong device/backend refusal, cancellation, state drift,
uncertain/mismatched response with no repeat, and synthetic owner reporting.
No real MIoT devices, HA household accounts, cloud credentials or physical appliances
were accessed.
