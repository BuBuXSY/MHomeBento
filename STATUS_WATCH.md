# 🩺 MHomeBento 本地健康检查与状态观察 / Local readiness & state watch

这里新增的是**所有者主动启动的本地、前台、只读观察器**，不是米家 App 的云端推送替代品。不会自动安装服务、创建计划任务、修改配置、远程传输事件、操作家电或通知手机。所有事件只写到当前终端／可选 JSONL 标准输出；关闭进程即停止，内存状态不持久化。Native and Docker editions use the same MCP contract.

## 1. 重启或升级后的就绪检查 / Readiness after restart

从 MHomeBento 安装目录运行，先由所有者启动原生网关或容器。`--once` 只做认证、只读工具目录和连接状态检查，不读取单个设备状态，也不执行写工具：

```sh
python3 status_watch.py --once --token-file ./config/read.token --jsonl
# 等待已启动的服务恢复；最多重试 60 秒，另加当前尚未完成的网络请求时间。
python3 status_watch.py --once --wait-ready 60 --token-file ./config/read.token --jsonl
# 实际米家设备目录验收：必须是已授权官方 HA 路线，至少一个登记实体已核实。
python3 status_watch.py --once --wait-ready 60 --require-real-directory --token-file ./config/read.token --jsonl
```

Windows PowerShell 使用 `python -X utf8` 替代 `python3`。状态含义：

| `status` | 含义 / Meaning |
|---|---|
| `authorization_pending` | 独立模式只有 MCP 连通，真实米家未授权。普通 `--once` 返回 0；`--require-real-directory` 返回非零。 |
| `simulation` | Demo 的 MCP 只读链路通过；模拟数据不是家中设备。 |
| `official_directory_ready` | 官方 HA 目录可访问且至少一个已登记实体匹配；不是实时 OAuth 或实体物理状态证明。 |
| `no_verified_devices` | 目录可访问但已核实登记数量为零；不满足真实目录要求。 |
| `directory_unavailable` | 官方目录不可访问；不报告家电关闭或在线，检查退出非零。 |
| `local_enrollment_ready` | Native MIoT 精确登记存在；仅网关连通，通过读取才核实单设备。可主动选择本地观察。 |
| `community_directory_ready` | 独立社区云选定目录可访问并有精确匹配登记；非官方授权/物理验证。仅就绪检查，不支持后台自动云轮询。 |
| `experimental_not_monitored` | 旧社区云适配器仅验证 MCP 连通；不启用观察。 |
| `connection_or_read_failed` | 本轮完整读取/认证未完成；不会复用过期数据推断设备状态。 |

`ready` 表示所选检查门槛成立（默认网关认证连通性；`--require-real-directory` 为真实官方目录要求），**永远不等于实际可控制家电**。`real_directory_verified` 和 `physical_verification` 分开；后者始终为 false。`--wait-ready` 仅做有界重试（2 秒起、最多 30 秒间隔）；没有自动启动、重启、重装或恢复命令。断电演练建议由所有者在有维护窗口时手动启动/重启部署，再依次检查无容器运行、容器运行与真实目录（若已授权），最后让原生／容器的 `mcp_client.py check --require-real-directory` 完成相同的只读验证。不保证断电后硬件、Docker Desktop、HA 或 Tailscale 自动可用；真实重启需单独测试。

### 🐳 容器版 / Docker edition

观察器通常在**容器宿主机**运行，使用该次部署生成的私有配置目录里的 `read.token`，连接映射到宿主机环回地址的 MCP 端口。例如映射 127.0.0.1:19271，且该端口已在 `allowed_hosts` 内：

```sh
python3 status_watch.py --url http://127.0.0.1:19271/mcp --token-file /path/to/private/config/read.token --once --wait-ready 60 --jsonl
```

示例路径与映射端口须替换成真实部署值；不要复制令牌进入镜像、环境变量或命令行。容器内检查使用容器自身环回监听端口（不是宿主机发布端口）和已挂载的私有配置。观察器只允许 `127.0.0.1` 或 `[::1]` 的精确 `/mcp` HTTP(S) URL；不访问远程 HTTP/HTTPS、DNS 主机名、公网、代理或重定向，也不放松 TLS。原生远程 MCP 客户端原有的私网 HTTPS 使用方法不变。不要把健康检查端口暴露到公网。

## 2. 只读设备变化观察 / Read-only change observation

默认不开启。先用 `mhome.py devices` 核对**精确已登记 ID**和合法设备范围，优先使用只允许读取指定设备的独立 scoped client credential（不授予控制操作）。然后显式选择一个或多个 ID：

```sh
python3 status_watch.py --watch --device living_room_light --interval 60 --stable-polls 2 --token-file ./config/read.token --jsonl
# 或者明确选择该只读凭证当前可见的全部设备（最多 20 台）
python3 status_watch.py --watch --all-visible --interval 60 --token-file ./config/client-viewer.token --jsonl
```

- 首次状态、重新连接、授权角色变化或设备加入后的新基线全部静默。仅持续 2–5 次完整采样的变化才输出一次，默认两次。轮询间隔 15–300 秒，默认 60 秒，从完整读取结束后计时；不是实时 WS，也不保证捕获短暂的状态变化。
- 独立未授权、旧实验后端、默认 control.token 和网关当前公布控制权限的凭证被拒绝，不尝试控制。仅 Demo 或正式官方 HA 路线使用当前只读目录。认证/授权范围以网关执行为准；每轮重新检查凭证、设备目录和精确 ID。若指定 ID 不再可见，整轮标为 `selected_scope_incomplete`，丢掉旧基线；不报告隐藏设备旧状态。`--all-visible` 允许可见集合变化，新加入设备静默建立基线、消失的设备静默移除。
- 只记录最多 20 个当前观察设备的固定类别状态（如 `on/off/cleaning/paused`、`unknown/unavailable/offline`）；不是任意原始字符串。数值型或其他非类别传感器状态只归为 `reported`，不会反复输出温度、湿度等敏感/高频数值；属性、设备名、房间名、账号、令牌不进入输出。未知和不可用从不等于关闭；整个请求失败不是家电状态变化。
- 失败后指数退避至最多 300 秒，连续失败达到确认门槛仅输出一次 `watch_health/not_ready`，恢复后输出一次 `watch_health/ready` 并重新建立静默基线，避免把离线期间未观察到的变化硬推成实际动作。
- `Ctrl+C` 停止。`--max-polls N` 可做有限次数前台验收，末次状态不就绪则退出 1。所有样本均为网关报告的状态，没有独立物理验证；不等于实际设备命令或用户行为。

示例**模拟**事件：

```json
{"event":"state_change","time":"2026-12-29T12:00:00+00:00","device_id":"living_room_light","previous":"off","state":"on","simulated":true,"physical_verification":false}
```

JSON Lines is opt-in (`--jsonl`) for owner-controlled local integrations. It can contain exact enrolled device IDs and their categorical state changes; do not redirect output to public logs or a third party without separately reviewing access and authorization. Muse/Codex may retrieve the same read-only states through MCP, but this foreground tool does not imply that their clients support unsolicited background pushes. No webhook, cloud destination, automatic daemon, appliance writes or external notification transport is provided.

## 3. 测试与边界 / Verification boundary

`python3 -m unittest -v test_status_watch` 使用本机一次性 Demo／独立模式网关、隔离的只读凭证和模拟的官方目录响应，覆盖 CLI、端口 Host allowlist、去重、抖动过滤、故障恢复、范围撤销、控制凭证拒绝、数据最小化和远程地址拒绝。没有登录真实米家账号、调用实际家电、验证家庭断电、测试真实 OpenWrt 硬件或投递手机推送。
