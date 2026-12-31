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

先使用已有的 **只读**家庭配置；每户使用独立私有目录、独立端口、独立实例名/只读令牌。第二家庭可用 `community_setup.py wizard --port 9272` 创建精确的 Host/Origin，然后仍使用本家庭的实际配置。原生运行需调用已安装项目代码和**实际使用的 Python 环境**，无需 HA 或 Docker 来运行社区只读模式。

### Community runtime / 社区模式的两套环境

**网关和 provider 不要共用虚拟环境。** 网关自身需要项目锁定的 `requirements-community.txt`（MCP SDK 1.29.0）；独立安装的 `mijiaAPI[mcp]==5.0.0` provider 使用自己的 Python/MCP 依赖。两者版本可能不同，不能用 provider venv 或缺少 MCP 的系统 Python 运行 gateway。已有正确网关 venv 时直接复用其绝对 Python 路径；若需要新环境，只在不存在的自选本机目录中创建：

```bash
# POSIX，先进入项目目录。选择未使用的 venv 目录。
python3 -m venv "$HOME/.local/mhomebento-gateway-venv"
GW_PY="$HOME/.local/mhomebento-gateway-venv/bin/python"
"$GW_PY" -m pip install -r requirements-community.txt
```

Windows 使用原生 Python 在独立、尚不存在的目录创建 venv（例如 `python -m venv "$HOME\MHomeBento-gateway-venv"`），后续设 `$GwPy = "$HOME\MHomeBento-gateway-venv\Scripts\python.exe"`，用 `& $GwPy -m pip install -r requirements-community.txt` 安装其中的网关依赖。已安装的 provider 和已有授权文件不动。其他后端使用原本适合自己的 Python，而不是必须安装社区依赖。

Both `plan` and guarded `run` check the gateway's current MCP runtime locally for `community_cloud`. No provider launch, device call or auth content read is needed for this check. A successful preview reports `runtime_preflight: community_mcp_compatible` (not proof of account authorization). Missing or incompatible SDK causes refusal with exit 78 and fixed categories `gateway_dependency_missing` / `gateway_dependency_incompatible`, not a silent all-devices-unavailable report. Use the pinned **gateway** environment for the existing generated template; dependency failure is not a reason to rescan a QR code. Non-community templates report `not_required` and need no MCP client SDK.

支持 `standalone`、`demo`、`community_cloud`、可选只读 `ha`；要求显式 `allow_writes: false`，无写权限的 scoped clients，端口 1024–65535，配置的 Host 至少包含对应端口的 `127.0.0.1:<port>`，允许额外相同端口的 `localhost`；Origin 为空或对应的 HTTP loopback origins。拒绝通配符、远程 Host、端口不匹配、凭据文件不私有、符号链接/重解析、重复配置键。旧版 MIoT LAN 和 legacy community adapter 自启暂不支持。若已经为远程 Serve 自定义了 Host，不要为了通过生成检查删除已有白名单；请保持原有运行流程，另行验证安全范围后再选择自启。

先在项目目录执行（将绝对路径替换为用户自己的，macOS 如有 /var 路径用 `pwd -P` 获取物理路径）：

```bash
CFG="/absolute/private/home-a/config.json"
# GW_PY is the absolute path to the appropriate gateway Python above.
"$GW_PY" startup.py plan --config "$CFG" --port 9271 --instance home-a
```

返回建议文件名、实例标签、平台和端口，不创建任何文件。默认 `--platform auto`，实际宿主平台自动选择；不能在 Linux 生成冒充 Windows/macOS 的本地用户配置。实例名仅允许 1–32 位小写字母、数字、连字符（字母开头），建议明确区分各家庭。路径应为绝对本地物理路径，可包含空格/Unicode，拒绝特殊服务替换字符（例如 `%`、`$`）、控制字符和网络路径。

例如 macOS 生成：

```bash
"$GW_PY" startup.py plan --config "$CFG" --port 9271 --instance home-a \
  --output "$(dirname "$CFG")/local.mhomebento.home-a.plist"
```

Linux 为 `local.mhomebento.home-a.service`，Windows 为 `local.mhomebento.home-a.xml`。请使用预览实际建议的文件名；输出必须在已有的私有配置目录中且不存在，写入后仍为私有文件（POSIX 0600 或 NTFS 私有 ACL）。不保存 token 值、账户密码或设备 ID；模板含本机绝对路径、配置文件哈希和（Windows）当前 SID，仅在用户自己设备上保留，不上传 GitHub。生成时检查配置和凭据文件元数据、社区 MCP 本地依赖，不读取凭据内容、不启动上游、不做云查询。Windows 只支持可核实的当前普通本地/域账号 SID，拒绝 SYSTEM/服务账号或无法核实的其他 SID 类型。

**端口迁移容易踩坑：** 如果私有配置的 `allowed_hosts` 只包含 `127.0.0.1:9271`（或同端口 localhost），就不能直接以 9272 启动。同样检查批准的 `allowed_origins`。先用正确的旧端口；如果确实要切换端口，由所有者核对并备份该家庭配置，只修改需要迁移的精确 loopback Host/Origin，然后重新审核、生成模板。不要为通过检查添加 `*`、跨家庭端口、其他域名或放宽已有配置。预览或受保护启动遇到端口不匹配时会直接拒绝，退出码 78，固定错误 `loopback_host_port_mismatch` 或 `loopback_origin_port_mismatch`；不会启动进程或自动改配置。只读私有配置的静态端口错误优先于 POSIX root 拒绝：plan/run/verify 均返回 78；端口正确但以 root 执行 plan/run 时仍返回 2（`native_startup_requires_ordinary_owner`），不检查凭据元数据、不启动服务。 / Binding mismatch takes precedence over POSIX root refusal for an otherwise valid private read-only config. Valid binding under root still refuses plan/run with exit 2 and the distinct owner-only category, before token/provider metadata or startup.

模板启动时调用生成时记录的绝对 Python（保留 venv 的 Python 入口，而非解析成系统 Python），运行 `startup.py run`，重新检查私有配置、端口、只读边界、**配置文件 SHA-256** 及社区 MCP 本地依赖后才打开 127.0.0.1 监听。上游自行刷新 auth.json 内容不影响该配置哈希；不得自动扫码、替换凭据或恢复失效授权。读取凭据与后端的正常初始化仅发生于所有者实际运行网关时。任何 config.json 变化（哪怕改个房间名）都需重新审核和生成模板，避免旧模板无意引入新的配置或控制权限。启动脚本或 Python 被移走、授权失效、网络未连通、端口被占用，均可能无法启动或无法读取真实设备；不对外监听、不绕过鉴权，不自动启用其他协议。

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

Restart=on-failure; RestartSec=15s；3 次/60 秒启动节流；NoNewPrivileges。MCP 环境或精确 Host/Origin 端口不匹配（退出码 78）通过 RestartPreventExitStatus=78 停止无意义重启，修复后由所有者手动重启。没有启用 `loginctl enable-linger`，也不会申请 sudo，更不会创建系统级服务。停用 `systemctl --user disable --now "$LABEL.service"`。日志可用 `journalctl --user-unit "$LABEL.service"`。

### Windows · Task Scheduler interactive logon

PowerShell 在**当前普通账户**中执行；需真实 Windows 原生 Python，不在 WSL 生成 Windows 任务。

```powershell
$Cfg = "C:\Users\Owner\MHomeBento\private\config.json" # 改成真实路径
$Label = "local.mhomebento.home-a"
$GwPy = "$HOME\MHomeBento-gateway-venv\Scripts\python.exe" # 改为已有正确网关环境的绝对路径
& $GwPy startup.py plan --config $Cfg --port 9271 --instance home-a
$Xml = Join-Path (Split-Path $Cfg) "$Label.xml"
& $GwPy startup.py plan --config $Cfg --port 9271 --instance home-a --output $Xml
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

服务实际启动后，先执行**无令牌本地边界检查**，再使用**该家庭**只读令牌与同一端口测试：

```bash
"$GW_PY" startup.py verify --config "$CFG" --port 9271
```

Windows PowerShell 对应 `& $GwPy startup.py verify --config $Cfg --port 9271`。命令先重查私有配置、精确端口和本地 SDK，再仅连接固定的数字 loopback 地址（127.0.0.1）发送三次无 Authorization 的只读 MCP `tools/list` 探针；不读取令牌内容、不跟随重定向、不输出原始响应正文、不访问家电：

| Test / 检查 | 预期响应 | 含义 |
|---|---:|---|
| `no_token`，正确 Host | 401 | 已到达 HTTP/MCP 鉴权入口，但不允许匿名访问 |
| `foreign_host`，故意使用未允许 Host | 403 | Host 白名单仍生效 |
| `foreign_origin`，故意使用未允许 Origin | 403 | Origin 白名单仍生效 |

退出码 0 表示三个 HTTP 边界均通过；1 表示网络/HTTP 状态不符合预期，2 表示本地配置无效，78 表示 SDK 或精确端口配置需要修正。401 单独也可以由其他监听器返回，所以报告明确 `gateway_identity_verified:false`、`service_autostart_verified:false`，必须再做同户只读 token 的 MCP 鉴权/版本/模式验证。

若正确 Host 的无令牌请求出现 **403**，检查先前网关是否在旧端口、配置允许的端口与启动端口是否一致，以及是否连错服务；不要先要求重新扫码。此时请求尚未进入 provider 或米家授权校验；不能通过 403 证明米家账号失效。不要自动重写白名单来掩盖错误。

如仅需要单独验证 401，可用 POSIX curl（Windows 使用 curl.exe 并将 /dev/null 改为 NUL）：

```bash
curl -sS -o /dev/null -w '%{http_code}\n' \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  http://127.0.0.1:9271/mcp
```

401 是未授权请求的预期结果，不代表米家 provider 授权失效。

```bash
"$GW_PY" mcp_client.py --url http://127.0.0.1:9271/mcp \
  --token-file "$(dirname "$CFG")/read.token" check
```

`connection: verified` / `advertised_write_tools: []` / `gateway.mode: read_only` 表示网关鉴权/MCP 协议通过，不证明所有家电均可读取。需要真正的米家授权和设备回执，使用 [COMMUNITY_CLOUD.md](COMMUNITY_CLOUD.md) 中的只读 audit。若要在 Tailscale 内远程读取，仍按此前验证的同端口 SSH 转发或单独由所有者设计 HTTPS 路径；本工具不启动 Tailscale、不更改网络、不添加远程 Host/Origin，也不承诺 NAS/手机/所有客户端开机前都可访问。

Cloud test coverage: plist/XML serializations parsed, generated systemd user-unit syntax checked in an isolated runtime directory, guarded demo loopback MCP tested with read-only and rejected control credentials, including unauthenticated 401/403/403 probes, wrong-port refusal, and a second launch with unchanged token/config on POSIX; native launchd/task registration, real machine reboot, Tailscale and actual appliances were **not** activated. 用户先测试单户和双户实际登录后启动，再考虑 unattended 部署。


### 安全重启 / Safe restart

前台 `serve` 和受保护 `run` 均使用独占数字 loopback 监听。不要把“已发送停止信号”当作“进程已退出”；对自己启动的隔离网关等待该子进程退出，确认旧进程不再运行，新进程通过只读鉴权检查后再继续。端口仍占用时保留失败，检查原所有者，不自动关闭其他服务或绕过监听限制。Windows 连接尚未释放时可能需要等待。Neither command automatically kills another process or changes the configured port.


### VM reboot / 两家庭登录恢复验收清单

- 在旧网关仍运行时只预览、核对两个家庭各自的配置目录、端口和实例名；不能把一个家庭的令牌或授权目录用在另一个家庭。若已有旧模板使用了错误 Python，审核后停用、备份并以同一配置重新生成；不覆盖未知服务。
- 分家注册后，先 `startup.py verify` 验证每户 401/403/403 边界，再用同户 `read.token` 做上面的 `check`。确认只读工具列表，没有控制权限。不要在命令行中打印令牌内容，也不要上传原始设备日志。
- 所有者择时测试单一实例正常停止／重新启动，再次通过该验收。Linux 用 `systemctl --user restart "$LABEL.service"`，macOS 用 `launchctl kickstart -k "gui/$(id -u)/$LABEL"`（确认指定实例准确），Windows 用当前用户 Task Scheduler 中该任务的停止/启动；不影响其他服务。服务仍在线或端口归属不明时不要强行接管。
- 仅由所有者择时重启 VM 后，**按平台登录同一用户**，核查两个实例是否自动恢复。如果 Linux 未开启 linger、macOS 无 GUI 登录、Windows 无交互登录，则不能保证无人登录时的自启。这不是需要解除权限限制或开放网络的理由。
- 再从两个家庭各执行最多一次只读设备探针，例如 `"$GW_PY" mhome.py --url http://127.0.0.1:9271/mcp --token-file "$(dirname "$CFG")/read.token" --json audit --limit 1`（各自替换端口与路径）。只记录匿名成功/失败类别；专用网关启不来先查环境错误；已经启动但读取失败仍须区分 provider、授权、离线；不能仅凭错误申请重新扫码。
- Restart acceptance is evidence-driven: confirm both ports, authentication, read-only tool list and one bounded read per home after owner login; no write or all-device sweep is required. Linux dependency or connector-port configuration refusal (exit 78) stops service-manager retries; macOS may retry failures with throttle and Windows retries are bounded. Manually stop the affected instance if correcting its dependencies, and start it again only after a preview with the corrected interpreter. Generated templates never enable linger, privileged boot services, unattended logon, or network exposure. VM boot recovery is not claimed without a real owner-operated reboot check.

## 4. Reproducible offline test acceptance / 可复核的离线测试

在新源码 checkout 内、使用独立测试 Python 环境和普通 POSIX 用户（不是 root），运行以下命令。安装依赖请选择新测试 venv，不替换生产网关或 provider venv，不使用真实家庭数据。Windows 使用当前普通登录账户及对应 Python。测试工具只在源码仓库使用，不属于发布包或生产安装。

```bash
python -m pip install -r requirements-test.txt
python run_tests.py test_startup
python run_tests.py
```

Linux CI 全量任务还安装 `requirements-miot.txt` 以覆盖可选的 python-miio 适配器 mock 测试。独立 provider 握手是另外一个可选测试：如已安装固定版本 `mijiaAPI[mcp]==5.0.0` 的独立 provider，可由测试者选择其本地入口，在正确网关测试 Python 下运行下述单项。该测试只启动临时无凭据 provider、列出工具定义，不调用工具、不扫码，不读取或发送真实凭据。没有该入口时记录跳过原因，不需为了减少 skip 数申请米家授权。

```bash
MHOME_SMOKE_PROVIDER=/absolute/path/to/separate/test-venv/bin/mijiaAPI \
  python run_tests.py test_community_backend.IndependentProviderSmoke.test_uncredentialed_tool_contract
```

普通 POSIX 用户应通过全部适用于其平台和已安装依赖的 startup 用例；root 不用伪装成普通用户，实际 `plan/run` 拒绝、错误端口优先级、独占 loopback、渲染和无令牌边界用例仍有独立验证。仅在必须通过普通 owner 门禁才能执行的完整流程中报告明确 skip。不要使用 sudo 或改变生产 UID、权限、代码门禁来追求零 skip。真实 Linux/macOS/Windows 自动启动与 reboot 恢复仍需上一节的所有者验收。

测试输出保留逐项 `unittest -v` 风格日志，并追加单行 `MHOME_TEST_SUMMARY` JSON：Python 版本、平台、POSIX owner 类别、MCP/httpx/python-miio 安装版本或 null、是否配置独立 provider smoke（仅布尔值）、运行/通过/失败/错误/skip 计数及每项精确测试名和跳过原因。不报告用户名、路径或 provider 环境变量值。复核时请保存该摘要行及实际退出码，先逐项核对 skip，而不是只比较测试数。旧 PR23 的 Dot Linux 411 项中已知 3 个 skip：Win32 HANDLE、Windows DACL 和未安装可选 python-miio；Muse Linux 普通用户报告 4 个 skip，但缺少第四个具体测试名/原因，不能断言原因。未设置独立 provider smoke 入口会多跳过一项，是可核查的可能性之一，**不代表已确认 Muse 环境**。

Run the source-only harness from an independent checkout, in a separate test venv under an ordinary account. It executes the same unittest discovery or explicit selectors used by CI, preserves nonzero failure exit codes, and emits a bounded environment/skip summary. Missing optional dependencies, platform limitations and owner-only flows are distinguished. A root run must retain the binding/owner refusal tests; it deliberately cannot certify ordinary-user startup, and the installed gateway's root guard is unchanged. Compare exact skipped test IDs and reasons, not totals alone. A successful synthetic test suite with skips does not verify real account authorization, production service startup, appliance control or VM recovery.
