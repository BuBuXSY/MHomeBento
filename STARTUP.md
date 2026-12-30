# 🔄 Native user-session startup / 原生用户会话自启

MHomeBento 的可选自启功能只生成本机**只读**网关模板，不会替你注册、启动、停止或升级系统服务，也不会改动防火墙、Tailscale、已有网关配置或米家账号。不是一键系统级开机启动，不新增家电控制权限。由当前所有者在自己的目标设备上执行和审核。

This is an opt-in **user-session startup template**, not a privileged boot service. The generator does not install, start or stop services, change networking, read token contents or contact appliances. Real service registration is a separate manual owner action.

| Host / 平台 | Template / 模板 | Starts / 何时启动 |
|---|---|---|
| macOS | launchd LaunchAgent plist | 当前所有者 GUI 登录后，不是 FileVault 解锁前或登录前 |
| Linux | systemd user service | 用户 manager/session 启动后；需要 systemd 用户服务 |
| Windows | Task Scheduler XML, current interactive user | 指定用户登录后；LeastPrivilege，不使用 SYSTEM 或账号密码 |
| OpenWrt | no generated startup artifact | 仅推荐所有者手动运行受支持的原生前台模式。未验证安全的非 root procd 配置，不生成或安装 root init 脚本 |
| Container | separate container deployment | 本工具不改变 Docker Compose 设置；见 [CONTAINER.md](CONTAINER.md) |

## 1. Preview → generate / 预览后生成

先使用已有的 **只读**家庭配置；每户使用独立私有目录、独立端口、独立实例名/只读令牌。第二家庭可用 `community_setup.py wizard --port 9272` 创建精确的 Host/Origin，然后仍使用本家庭的实际配置。原生运行需调用已安装项目代码和**实际使用的 Python 环境**（例如原有 venv 中的 Python），无需 HA 或 Docker 来运行社区只读模式。

支持 `standalone`、`demo`、`community_cloud`、可选只读 `ha`；要求显式 `allow_writes: false`，无写权限的 scoped clients，端口 1024–65535，配置的 Host 至少包含对应端口的 `127.0.0.1:<port>`，允许额外相同端口的 `localhost`；Origin 为空或对应的 HTTP loopback origins。拒绝通配符、远程 Host、端口不匹配、凭据文件不私有、符号链接/重解析、重复配置键。旧版 MIoT LAN 和 legacy community adapter 自启暂不支持。若已经为远程 Serve 自定义了 Host，不要为了通过生成检查删除已有白名单；请保持原有运行流程，另行验证安全范围后再选择自启。

先在项目目录执行（将绝对路径替换为用户自己的，macOS 如有 /var 路径用 `pwd -P` 获取物理路径）：

```bash
CFG="/absolute/private/home-a/config.json"
python3 startup.py plan --config "$CFG" --port 9271 --instance home-a
```

返回建议文件名、实例标签、平台和端口，不创建任何文件。默认 `--platform auto`，实际宿主平台自动选择；不能在 Linux 生成冒充 Windows/macOS 的本地用户配置。实例名仅允许 1–32 位小写字母、数字、连字符（字母开头），建议明确区分各家庭。路径应为绝对本地物理路径，可包含空格/Unicode，拒绝特殊服务替换字符（例如 `%`、`$`）、控制字符和网络路径。

例如 macOS 生成：

```bash
python3 startup.py plan --config "$CFG" --port 9271 --instance home-a \
  --output "$(dirname "$CFG")/local.mhomebento.home-a.plist"
```

Linux 为 `local.mhomebento.home-a.service`，Windows 为 `local.mhomebento.home-a.xml`。请使用预览实际建议的文件名；输出必须在已有的私有配置目录中且不存在，写入后仍为私有文件（POSIX 0600 或 NTFS 私有 ACL）。不保存 token 值、账户密码或设备 ID；模板含本机绝对路径、配置文件哈希和（Windows）当前 SID，仅在用户自己设备上保留，不上传 GitHub。生成时仅检查配置和凭据文件元数据，不读取凭据内容、不启动上游、不做云查询。Windows 只支持可核实的当前普通本地/域账号 SID，拒绝 SYSTEM/服务账号或无法核实的其他 SID 类型。

模板启动时调用 `startup.py run`，重新检查私有配置、端口、只读边界和**配置文件 SHA-256** 后才打开 127.0.0.1 监听。上游自行刷新 auth.json 内容不影响该配置哈希；不得自动扫码、替换凭据或恢复失效授权。读取凭据与后端的正常初始化仅发生于所有者实际运行网关时。任何 config.json 变化（哪怕改个房间名）都需重新审核和生成模板，避免旧模板无意引入新的配置或控制权限。启动脚本或 Python 被移走、授权失效、网络未连通、端口被占用，均可能无法启动或无法读取真实设备；不对外监听、不绕过鉴权，不自动启用其他协议。

## 2. Optional activation by owner / 所有者手动安装（单独选择）

先停止**目标家庭**当前 nohup/前台实例，确认端口未被占用、其他家庭不受影响。不要注册同名的已有服务；有旧版请先阅读旧配置、备份并确认后卸载或更换新实例名。下面是用户可自行执行的命令，并非生成器自动执行。

### macOS · launchd LaunchAgent

```bash
LABEL=local.mhomebento.home-a
SRC="$(dirname "$CFG")/$LABEL.plist"
plutil -lint "$SRC"
mkdir -p "$HOME/Library/LaunchAgents"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
# 先人工核对未存在，避免覆盖；文件应仍为 0600。
if test ! -e "$DEST" && test ! -L "$DEST"; then
  (umask 077; set -C; cat "$SRC" > "$DEST")
else
  echo "Existing LaunchAgent; do not overwrite"
fi
# 只在确认安装的是刚生成的正确文件时执行：
launchctl bootstrap "gui/$(id -u)" "$DEST"
launchctl print "gui/$(id -u)/$LABEL"
```

RunAtLoad、KeepAlive（仅失败重启）、ThrottleInterval 15s。退出当前用户会话可能停止进程；不保证系统休眠期间服务在线。停用：

```bash
launchctl bootout "gui/$(id -u)" "$DEST"
# 若希望取消以后登录自动启动，审核后移走该精确 plist；
# 不删除 config.json、令牌或其他家庭文件。
```

### Linux · systemd --user (not system service)

```bash
LABEL=local.mhomebento.home-a
SRC="$(dirname "$CFG")/$LABEL.service"
systemd-analyze --user verify "$SRC"
mkdir -p "$HOME/.config/systemd/user"
DEST="$HOME/.config/systemd/user/$LABEL.service"
if test ! -e "$DEST" && test ! -L "$DEST"; then
  (umask 077; set -C; cat "$SRC" > "$DEST")
else
  echo "Existing user service; do not overwrite"
fi
# 只在确认安装的是刚生成的正确文件时执行：
systemctl --user daemon-reload
systemctl --user enable --now "$LABEL.service"
systemctl --user status "$LABEL.service"
```

Restart=on-failure; RestartSec=15s；3 次/60 秒启动节流；NoNewPrivileges。没有启用 `loginctl enable-linger`，也不会申请 sudo，更不会创建系统级服务。停用 `systemctl --user disable --now "$LABEL.service"`。日志可用 `journalctl --user-unit "$LABEL.service"`。

### Windows · Task Scheduler interactive logon

PowerShell 在**当前普通账户**中执行；需真实 Windows 原生 Python，不在 WSL 生成 Windows 任务。

```powershell
$Cfg = "C:\Users\Owner\MHomeBento\private\config.json" # 改成真实路径
$Label = "local.mhomebento.home-a"
python startup.py plan --config $Cfg --port 9271 --instance home-a
$Xml = Join-Path (Split-Path $Cfg) "$Label.xml"
python startup.py plan --config $Cfg --port 9271 --instance home-a --output $Xml
# 阅读 XML；确认未注册同名任务。不要用 -Force 覆盖已有任务。
if (Get-ScheduledTask -TaskName $Label -ErrorAction SilentlyContinue) {
  throw "Existing task; do not overwrite"
}
Register-ScheduledTask -TaskName $Label -Xml (Get-Content -Raw -Encoding UTF8 $Xml)
Get-ScheduledTask -TaskName $Label
# 可选择首次手动启动；同一任务不启动多个副本：
Start-ScheduledTask -TaskName $Label
```

登录触发、InteractiveToken、LeastPrivilege、不保存密码、不申请提升。仅可在该账号的可用用户会话中运行。失败最多尝试重启 3 次、间隔 1 分钟。若需停用，先 `Stop-ScheduledTask -TaskName $Label`，再由所有者确认 `Unregister-ScheduledTask -TaskName $Label`。不在其他用户或系统账户下部署。

## 3. Acceptance / 验证

服务实际启动后，使用**该家庭**只读令牌与同一端口测试：

```bash
python3 mcp_client.py --url http://127.0.0.1:9271/mcp \
  --token-file "$(dirname "$CFG")/read.token" check
```

`verified` / write tools 空列表表示网关鉴权/MCP 协议通过，不证明所有家电均可读取。需要真正的米家授权和设备回执，使用 [COMMUNITY_CLOUD.md](COMMUNITY_CLOUD.md) 中的只读 audit。若要在 Tailscale 内远程读取，仍按此前验证的同端口 SSH 转发或单独由所有者设计 HTTPS 路径；本工具不启动 Tailscale、不更改网络、不添加远程 Host/Origin，也不承诺 NAS/手机/所有客户端开机前都可访问。

Cloud test coverage: plist/XML serializations parsed, generated systemd user-unit syntax checked in an isolated runtime directory, guarded demo loopback MCP tested with read-only and rejected control credentials; native launchd/task registration, real machine reboot, Tailscale and actual appliances were **not** activated. 用户先测试单户和双户实际登录后启动，再考虑 unattended 部署。


### 安全重启 / Safe restart

前台 `serve` 和受保护 `run` 均使用独占数字 loopback 监听。不要把“已发送停止信号”当作“进程已退出”；对自己启动的隔离网关等待该子进程退出，确认旧进程不再运行，新进程通过只读鉴权检查后再继续。端口仍占用时保留失败，检查原所有者，不自动关闭其他服务或绕过监听限制。Windows 连接尚未释放时可能需要等待。Neither command automatically kills another process or changes the configured port.
