# 🏠 MHomeBento Lite Backend · 可选精简后台

> **仍使用真实 Home Assistant 容器**，不是米家账号的独立第三方登录协议。
> MHomeBento 本体不必安装 HA；这里提供一个独立、可选的 HA 官方集成后台。
> 仅适用于个人非商业米家授权使用。米家 SDK/私有云接口不被复制或集成到 MHomeBento。

## 📊 实验记录（2026-12-29）

使用同一 HA Container 2026.12.4 linux/amd64 官方镜像与 Xiaomi Home v0.5.0。
两次独立真实 GitHub Actions A/B 均在**未登录米家、未接入真实设备**阶段测量；仅测试容器就绪和官方首次授权界面。

| 运行 | 默认内存中位 (MiB) | Lite (MiB) | 内存节省 | 默认就绪 (s) | Lite (s) |
|---|---:|---:|---:|---:|---:|
| [首次 A/B](https://github.com/BuBuXSY/MHomeBento/actions/runs/52526516490) | 397.5 | 317.3 | 20.18% | 20.86 | 17.10 |
| [v0.9 联合 CI 复测](https://github.com/BuBuXSY/MHomeBento/actions/runs/52551352177) | 402.4 | 314.6 | 21.82% | 22.53 | 15.39 |

两次均由 138 个已加载组件降为 116 个；每组 5 次就绪后采样。对外仅概括为「未授权实验阶段内存降低约 20%–22%」；不要混用两次测量的基线。
相同镜像报告 693,403,196 bytes，**不是**镜像瘦身。真实家电、区域授权、路由器硬件或 macOS/Windows Docker VM 总负载仍待单独实测。

## 1️⃣ 选择后台主机

- ✅ Linux amd64/arm64，常开的 Mac mini 或 Windows 机器（后两者 Docker Desktop 运行 Linux 虚拟机）。
- 💾 建议至少预留 2GiB RAM 和 5GiB 可用磁盘；实际 Docker 虚拟机及历史数据可能更多。
- 🛜 OpenWrt 仍作为轻量 MCP 客户端/网关；有足够资源的 64 位路由器理论上可运行 Docker，但不建议在主路由器默认启动 HA，MIPS/32位不能运行本官方镜像。
- 🔒 推荐**同一台常开主机**运行 HA Lite 和 MHomeBento，HA 只绑定环回 8123；客户端经 Tailscale 私网访问 MHomeBento HTTPS MCP。Docker 默认 bridge 适合云端模式；局域网中枢网关发现、组播与本地模式尚需真实网络验收，不承诺 bridge 穿透组播。
- 不开放公网，不使用 Funnel，不挂载 Docker socket，不使用 privileged 或 host-network。

## 2️⃣ 准备配置及安装官方米家插件（均默认预览）

在 MHomeBento 源码目录执行。Linux/macOS：

```sh
python3 lite_backend.py doctor
DEST="$(cd "$HOME" && pwd -P)/mhomebento-lite"
python3 lite_backend.py prepare --dir "$DEST"    # 仅预览
python3 lite_backend.py prepare --dir "$DEST" --apply
python3 lite_backend.py plugin --dir "$DEST"    # 仅预览官方来源和版本
python3 lite_backend.py plugin --dir "$DEST" --apply
docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" config --quiet
# 仅在所有者已核验 Docker 和配置后，明确启动：
docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" up -d
```

Windows PowerShell：

```powershell
python -X utf8 lite_backend.py doctor
$Dest = Join-Path $env:LOCALAPPDATA 'MHomeBento-Lite'
python -X utf8 lite_backend.py prepare --dir $Dest
python -X utf8 lite_backend.py prepare --dir $Dest --apply
python -X utf8 lite_backend.py plugin --dir $Dest
python -X utf8 lite_backend.py plugin --dir $Dest --apply
docker compose --project-directory $Dest -f "$Dest/compose.yaml" config --quiet
docker compose --project-directory $Dest -f "$Dest/compose.yaml" up -d
```

`--port` 可以在 prepare 时选择其它本地 HA 端口（1024–65535）；拒绝覆盖旧目录；路径必须使用真实物理目录，拒绝符号链接及 Windows reparse point。
`doctor` 只读取本地 Docker 上下文与资源，如果 `DOCKER_HOST` 或远程 context 存在则不探测远程服务。
`prepare --apply` 仅写入新私有目录、固定官方多架构镜像和网关配置，默认禁止写入设备。
`plugin --apply` 从 [小米官方发布](https://github.com/XiaoMi/ha_xiaomi_home/releases/tag/v0.5.0)
下载原版插件，验证完整提交 SHA、保留上游许可证且仅复制至专用 HA 配置目录；不执行上游安装脚本，
不写进 MHomeBento 源码，不覆盖已运行 HA。无自动容器启动、系统包安装、服务、网络或账号操作。
镜像和插件均固定到已实验版本；升级需要另行复核新的官方版本与安全公告，不能无限使用旧版本。

## 3️⃣ 正式授权和接入（用户本地完成）

1. 在**后台所在主机**浏览器打开 `http://127.0.0.1:8123`（对应实际端口），建立本地 HA 用户。
2. 在 HA 设置 → 设备与服务 → 添加 Xiaomi Home；按官方界面审阅条款、浏览器登录小米账号、选择家庭。无需给 Muse/Codex 发送小米账号密码。
3. 创建一个 HA 长期访问令牌，尽量使用独立专用 HA 用户，不把令牌提供给聊天或远程 AI。HA 权限由官方控制，网关只在其设备白名单内使用。
4. 在本地真实交互终端输入该令牌（隐藏输入）。未通过真实 HA 认证及 Xiaomi Home 集成加载/目录核验，不写入 token；无需传命令行明文。

```sh
python3 lite_backend.py bind-token --dir "$DEST"       # 预览
python3 lite_backend.py bind-token --dir "$DEST" --apply
python3 lite_backend.py status --dir "$DEST"
python3 lite_backend.py catalog --dir "$DEST"
python3 lite_backend.py enroll-preview --dir "$DEST" --entity light.example
# 或显式 --all；它只生成 gateway/config-preview.json，新设备默认只读。
# 审核、备份、手动将预览应用到 gateway/config.json，再启动：
python3 mhomebento.py serve --config "$DEST/gateway/config.json"
# 在另一个终端验证本机 MCP（只读）：
python3 mhome.py --token-file "$DEST/gateway/read.token" auth
python3 mcp_client.py check --url http://127.0.0.1:9271/mcp --token-file "$DEST/gateway/read.token"
```

Windows 同样用 `python -X utf8`，路径用 `$Dest\gateway\config.json`。
HA 自带 onboarding 可能额外创建若干默认集成，可在首次登录后按需通过 HA 官方界面审阅移除，不自动清理。
`catalog` 只在本地显示官方集成限定的候选；无授权时失败，不把未核实目录当成已连接设备。
已有设备的权限、单独 AI token 与真机操作仍遵循 MHomeBento 原有白名单和批准机制。
`status` 表示 API/目录可读，不承诺小米 OAuth 当前有效或家电物理状态。

## 4️⃣ 停止与恢复

```sh
docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" stop
# 所有者需要重新启动时，使用同一专用目录 up -d
```

不自动删除容器数据或卷，不使用 `down -v`。HA 的 `config/`、MHomeBento 的 `gateway/` 均包含私有数据，
不要提交 Git；需要迁移时由所有者停止服务、加密备份、检查权限后恢复。原有独立模式、Demo 和其他 HA 实例不受影响。

官方来源：[HA 容器安装](https://www.home-assistant.io/installation/how-home-assistant-runs/) ·
[小米集成官方说明](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/doc/README_zh.md) ·
[小米授权条款](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md).
