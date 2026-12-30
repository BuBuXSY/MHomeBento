# 🧰 MHomeBento 生命周期：安全升级、备份与恢复 / Lifecycle

适用于 Linux、macOS、OpenWrt、Windows 原生 Python 3.10+，也适用于 Docker 版的**持久配置目录**。HA Lite 是另一个可选的官方 Home Assistant Container 后台，不是独立的米家登录协议。所有操作均由本机所有者执行。默认预览；不会自动停止/启动服务、升级镜像、安装程序、调用家电或修改防火墙/Tailscale。

**重要：** 备份包括本地配置和令牌（HA Lite 还包括 HA 配置/数据库、授权和私人设备数据）；不是加密备份。新目录采用 POSIX 0700/0600 或私有 Windows NTFS ACL，仍须保存至所有者可访问的加密磁盘/离线存储，禁止上传到 GitHub、聊天、公开共享或容器构建上下文。SHA-256 只能核对内容是否变化，不能证明备份来源、操作者已停机或数据库一致性。恢复可能重新带回过期/撤销的访问令牌或旧权限，必须重新审查。

## 1️⃣ 冷备份（原生与容器通用）

配置目录是安装目录内的 `config/`（或用户专用挂载目录），不是整个 HOME、路由器根目录、镜像缓存或代码目录。支持 standalone、demo、官方 HA gateway，以及原生的显式只读 community_cloud gateway（其他 legacy 后端仍需单独手动审查）。选择一个新的私有快照目录，其父目录必须已存在。路径须使用真实物理绝对路径（macOS 如 `pwd -P`），拒绝符号链接、NTFS reparse point、hard link、UNC、目录穿越、冲突文件名和覆盖。

Linux/macOS/OpenWrt 示例（以下路径只是示例，请改成实际部署）：

```sh
CFG="$(cd "$HOME/.local/mhomebento/config" && pwd -P)"
SNAP="$(cd "$HOME" && pwd -P)/mhomebento-cold-backup-01"
python3 maintenance.py backup --source "$CFG" --destination "$SNAP"
# 使用原来的服务管理方式或 Docker Compose stop，确认所有写入者停止后：
python3 maintenance.py backup --source "$CFG" --destination "$SNAP" --stopped --apply
python3 maintenance.py verify --snapshot "$SNAP"
```

PowerShell（本地 NTFS）：

```powershell
$Cfg = Join-Path $env:LOCALAPPDATA 'MHomeBento\config'
$Snap = Join-Path $env:LOCALAPPDATA 'MHomeBento-cold-backup-01'
python -X utf8 maintenance.py backup --source $Cfg --destination $Snap
# 停止 MHomeBento/容器及全部写入者后：
python -X utf8 maintenance.py backup --source $Cfg --destination $Snap --stopped --apply
python -X utf8 maintenance.py verify --snapshot $Snap
```

`--stopped` 仅是所有者的停机确认，不表示程序检测了服务状态。预览报告仅包含范围、数量与大小，不输出文件名、内容、令牌、设备 ID。程序拒绝读取网关配置引用的外部/绝对令牌路径。原生社区后端的独立 provider 例外仅是路径元数据保留，不跟随其外部路径；具体边界见下方。快照包含完整文件树和私有 `manifest.json`；备份后会重新核对文件集合、大小、SHA-256。默认上限 1024 MiB、2 万项；可调整 `--max-mib`（1–32768），执行前检查目标剩余空间，并预留元数据空间；仍需人工规划磁盘容量。以其他 UID 创建的不可读文件会明确失败，不自动切换 sudo 或改原权限。对不可信主机/同一用户恶意进程不提供并发隔离或加密保障。 Windows 使用原生文件句柄核对卷与 128 位文件 ID、链接数、reparse 状态、大小及原生最后写入/元数据变更/创建时间；拒绝无法读取可靠身份信息的文件系统，读取期间禁止共享写入/删除。

中途磁盘故障、写入变化、进程中断时可能留下**新目标中的部分文件**，不会删除原数据，也不会自动清理；不要把部分目录当成有效备份。下次选新的目标；仅在 `verify` 成功后视为完整。在新主机迁移后可能需重新授权。

## 2️⃣ 安全升级（双版本）

### 🪶 原生
1. 从可信项目 release 获取新源码，保留当前代码；核对版本、变更、来源、平台和校验信息。
2. 完成上面的冷备份并核对。
3. 对**可信源码**仅检查静态版本（不执行候选代码）并生成升级计划：

```sh
python3 maintenance.py upgrade-plan --kind native \
  --current-version 0.9.0 --target-version 0.10.0 \
  --snapshot "$SNAP" --candidate /absolute/trusted/mhomebento-source
# 进入已核对的新版源码目录，用安装器预览、再 code-only：
sh install.sh --code-only --prefix /absolute/mhomebento-next
sh install.sh --code-only --prefix /absolute/mhomebento-next --apply
```

Windows 使用 `python -X utf8` 和 `install.ps1 -CodeOnly -Prefix ... [-Apply]`。规划命令不会执行候选源文件或自动下载。推荐加用下方成对 source release 清单及恢复演练。快照格式目前为 schema 1；不能导入未知格式。版本是所有者提供的当前/目标版本，静态版本检查不是来源、迁移或兼容性证明。请按版本发布说明核对配置变更。

### 🐳 MHomeBento Docker 容器版
配置保留在镜像外侧。升级前记录旧 Compose/部署元数据和**确切的旧镜像**（镜像 ID、版本/digest），不要使用 `latest` 或删除旧镜像。对于有仓库 digest 的正式镜像，生成只读升级计划：

```sh
python3 maintenance.py upgrade-plan --kind container \
  --current-version 0.9.0 --target-version 0.10.0 --snapshot "$SNAP" \
  --current-image 'REGISTRY/PROJECT:VERSION@sha256:OLD_64_HEX' \
  --target-image 'REGISTRY/PROJECT:VERSION@sha256:NEW_64_HEX'
```

上面是占位字符串，必须使用实际核验过的完整镜像 digest；要求同一镜像仓库、与当前和目标明确版本匹配的标签、不同 digest；不会接受标签 `latest` 或可变标签替代 digest。若使用本机从源码构建的镜像，请遵循容器部署文档，保留人工核验的本地镜像 ID 和版本化 Compose，不能声称有官方 registry digest。保留原 Compose 与部署元数据于私有位置，备份仅复制**持久配置**。不替用户构建、pull、启动、停止或删除容器。

### 🏠 HA Lite 后台（可选）
使用专用 HA Lite 部署目录的完整冷备份，**先停止 MHomeBento gateway 和 HA 容器，并确认数据库写入停止**；不要在线直接复制 SQLite。

```sh
python3 maintenance.py backup --kind ha-lite --source "$DEST" --destination "$SNAP"
# 由所有者停机；确认指定本地 Docker context 后，按原 compose 明确 stop：
docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" stop
# 还需停止宿主机 gateway 及其他写入者
python3 maintenance.py backup --kind ha-lite --source "$DEST" --destination "$SNAP" --stopped --apply
python3 maintenance.py verify --snapshot "$SNAP"
```

仅接受 `lite_backend.py prepare` 生成的专用 schema 1 布局（`deployment.json`、`compose.yaml`、`config/`、`gateway/`、可选 `.gitignore`）；其他根级内容拒绝，须人工确认清理或迁移后再备份。配置/数据库可能由 Docker 容器 UID 拥有：若当前操作者不能读取，程序失败，不绕过权限。多数情况下也应采用 HA 官方备份/恢复机制；本地这里的文件快照不是 Home Assistant 官方全量备份格式，不承诺真实数据库迁移通过。

升级必须核对目标官方 Home Assistant 版本、release notes、官方镜像 digest 和 Xiaomi Home 插件是否兼容，保留旧镜像、官方插件提交 SHA 和旧配置。规划命令 `--kind ha-lite --current-version 2026.12.4 --target-version YYYY.M.P --current-image ... --target-image ... --snapshot ...` 仅接受 `ghcr.io/home-assistant/home-assistant:版本@sha256:...` 且当前镜像需与备份元数据一致。它不会更新实际镜像/插件，不自动重写部署元数据；迁移须使用已验收并支持目标镜像/插件的 MHomeBento release 或按其官方升级说明手动部署。不可把升级后 HA 数据库直接换回旧 HA 镜像，因为可能不兼容。

## 3️⃣ 恢复到新目录、手工切换和验证

```sh
REST="$(cd "$HOME" && pwd -P)/mhomebento-recovered-01"
python3 maintenance.py restore --snapshot "$SNAP" --destination "$REST"
python3 maintenance.py restore --snapshot "$SNAP" --destination "$REST" --apply
# 对 gateway 快照：只校验本地配置，不连接真实设备。
python3 maintenance.py check-config --dir "$REST"
# HA Lite 完整快照的网关则位于 "$REST/gateway"
```

恢复不会覆盖已有旧配置；新输出重新建立私有权限，没有任何 daemon 被启动。新增 `restore-review` 可独立核对未改写的新目录；`migration-preview` 比较用户准备的候选配置，不自动迁移，详见下方。检查恢复后的每台设备角色和权限、已撤销/过期 token、HA endpoint、Compose project name/host port/volume 路径。使用已审核的目标版本 `mhomebento.py check --config ...` 验证恢复副本；升级验证时先明确禁用写权限，重新审核后才恢复控制。若需要迁移配置 schema，使用目标版本明确支持的迁移方式，不手工猜字段或对旧数据就地迁移。容器版应使用经审查的新的持久目录，HA Lite 副本不能和原部署同时使用相同项目名与 host port，也不能并行使用同一米家授权。

在所有者明确启用新版并手工启动后，从本机用只读 token 验证 MCP 运行版本与后端（只访问固定本地 loopback，不调用任何写工具，不打印设备/家庭或 token 内容）：

```sh
python3 maintenance.py check-live --dir "$REST" --port 9271 --expect-version 0.10.0
# 官方 HA 设备目录需单独授权后验证：
python3 mcp_client.py check --url http://127.0.0.1:9271/mcp \
  --token-file "$REST/read.token" --require-real-directory
```

`check-config` 对 standalone/demo/HA 只能证明该工具当前版本的本地配置构造能够成功，缺少 HA 本地 token 会报告 pending，不是通过实际连接；对 community_cloud 仅检查结构及本地文件元数据（`local_community_metadata_checked_provider_review_required`、`configuration_verified:false`），不启动 provider、不读取外部 state、不验证授权/API。`check-live` 只证明对应运行版本的 loopback MCP 和只读角色，不证明真实设备/HA 上游目录、开机自启或授权续期。最后一条须明确已授权且有登记的真实米家设备才会成功；独立模式则只能校验两项诊断工具。

🛑 若新版验证失败：保持旧代码/镜像及原配置数据不变，停止失败的新版实例；回到旧版本与原未迁移配置，必要时先从旧快照恢复到另一新目录，再由所有者手动启动和复查；不能复用新版已迁移的数据库做旧版回滚。不要在未确认新实例停止情况下直接启动老实例，避免端口/项目名冲突和同时控制。**程序不会自动删除原数据、改写服务、自启、回滚物理家电动作或重放命令。**

## 4️⃣ 断电恢复演练

- 容器版用明确的本机 Docker Engine/Compose 服务及已审查的重启策略；Docker Desktop 还要求 VM 已成功启动。重启策略不等于宿主机一定自动开机。
- 原生版由用户在选择的系统服务管理器中配置（Linux systemd / OpenWrt procd / macOS launchd / Windows 启动任务），必须保持原专用用户、固定版本路径及私有配置，勿在配置文件中内嵌令牌。项目不会自动写入服务、守护进程、启动项或重新授权。
- 只在所有者许可、真实电器安全且不会影响其他家庭成员时模拟服务停止/启动；本机 `check-config` + `check-live` 复核，再分别核验真实目录、仅查看设备。未经所有者许可，不实测断电、远程控制或物理家电。
- 若断电时发生不确定的写操作，不自动重试、不回放历史场景；先直接确认设备状态。


## 5️⃣ 升级演练与迁移差异预览 / Offline upgrade rehearsal

### 🧾 成对源码清单与恢复目标预览

推荐使用从可信渠道独立核对了来源与校验值的当前/目标 release 包（各自目录中的项目生成 `manifest.json` + 对应 source-only ZIP）。版本、目录均请替换为实际值：

```sh
python3 maintenance.py upgrade-plan --kind native \
  --current-version 0.11.0 --target-version 0.12.0 \
  --snapshot "$SNAP" --candidate /absolute/trusted/extracted-target-native \
  --current-release /absolute/trusted/current-release \
  --target-release /absolute/trusted/target-release \
  --restore-to /absolute/new-private-restore
```

- `--current-release` / `--target-release` 可选但必须成对给出；校验所选 edition ZIP 的 SHA-256、文件数、静态 VERSION、成员路径与普通文件类型，比较源文件新增/移除/改变/不变数量。原生候选目录在提供 manifest 时必须准确匹配目标 native ZIP 内容，拒绝额外文件或内容不符。只核对所选 edition，不声称验证另一 ZIP。**不执行候选源码、不把 ZIP 解压到文件系统、不安装、不访问网络。** 同目录 manifest/hash 并非独立签名或发布者可信证明，也不能确认当前实际运行的代码或镜像。未提供成对 manifest 时原静态版本计划仍可用；结果会明确标注未做源码清单校验。
- `snapshot_tool_version` 是生成快照的工具版本，不等于运行程序版本；与用户申报 current-version 不等时须另行解释，不能自动推断迁移需求。当前私有网关 JSON 无统一目标版本 schema 契约；`config_preview` 仅检查本版已知结构、设备/客户端/场景数量、已配置的写权限和本地令牌文件元数据，并统计未识别顶层字段（不输出字段名、值、ID、endpoint 或路径）。目标 schema/SDK/运行时兼容仍未验证，必须人工核对发布说明。
- `--restore-to` 检查新的私有恢复目标路径、非重叠和可用空间；无论结果如何都不创建目录、不改任何文件。实际复制仍需下一步明确 `restore --apply`。

### 🐳 Docker 同一流程

固定 registry digest 的容器升级计划可加相同成对清单（校验 container-source ZIP）及 `--restore-to`，保留原来的手工版本切换。若是本项目文档中的**本机源码构建**镜像，另可明确提供两个不同的、由所有者独立核实并记录的完整 SHA256 image ID，并要求使用准确版本标签与成对 source 清单：

```sh
python3 maintenance.py upgrade-plan --kind container \
  --current-version 0.11.0 --target-version 0.12.0 --snapshot "$SNAP" \
  --current-image 'mhomebento:0.11.0' --target-image 'mhomebento:0.12.0' \
  --current-local-image-id "$OLD_IMAGE_ID" --target-local-image-id "$NEW_IMAGE_ID" \
  --current-release /absolute/trusted/current-release \
  --target-release /absolute/trusted/target-release \
  --restore-to /absolute/new-private-restore
```

`OLD_IMAGE_ID/NEW_IMAGE_ID` 使用完整 `sha256:<64位十六进制>`。这只是所有者记录的 ID 格式/区分校验；不会连接 Docker Engine、构建、pull、启动或声称镜像与源码实际绑定。源码包版本与镜像来源须人工核对。当前容器限定 standalone/demo/官方 HA 的持久配置，要求固定内部健康 Host `127.0.0.1:9271`、不同本地令牌文件名、HA HTTPS origin（如适用）；原生社区网关不能直接迁入当前容器镜像。HA Lite 则依原有官方 HA 镜像 digest + 专用部署快照流程，不把 MHomeBento 源包版本当 HA 版本。

### 🔍 未改写恢复副本与拟议迁移

```sh
python3 maintenance.py restore --snapshot "$SNAP" --destination "$REST"
python3 maintenance.py restore --snapshot "$SNAP" --destination "$REST" --apply
python3 maintenance.py restore-review --snapshot "$SNAP" --restored "$REST" --kind native
# 容器使用 --kind container；HA Lite 使用 --kind ha-lite。
```

`restore-review` 独立核对快照及新副本完整文件集合、权限、大小、SHA-256，再检查对应部署类型的配置元数据。只用于完全未改写的副本；任何额外文件、新增、更改、删除或权限失效均拒绝。通过不意味着目标实际运行、数据库一致或上游授权。若确需迁移，先由所有者根据可信目标版说明在快照之外独立私有目录中准备候选 JSON（0600 / 私有 ACL），不改原快照与原配置：

```sh
python3 maintenance.py migration-preview --snapshot "$SNAP" --kind native \
  --proposed-config /absolute/private-review/config-next.json
```

比较字段增删/改变/类型变化次数、后端、设备/客户端/场景数量与控制状态；只依据快照目录校验候选引用的本地令牌文件元数据。任何改动仍须人工复核客户端、设备权限、网关端口、endpoint 与上游依赖。此命令不猜测迁移、不生成文件、不应用配置、不输出值、令牌或设备身份，不声称兼容目标 schema；可信目标版验证和所有者手工切换仍必须进行。命令失败退出非零，旧目录与快照保持原样。

### 🔐 社区网关的恢复范围

网关和独立 community provider 不共用备份边界。只读原生 community_cloud 的备份可复制明确选择的 gateway 私有目录；**不会沿 community_executable 或绝对 community_state_dir 去读取/复制外部 provider 或授权文件**。相对 provider state 若在专用目录内，会随完整冷备份复制；但授权与路径仍须审核。绝对引用在恢复后仍是原引用（即使旧 state 位于源目录内），不自动搬迁或重新授权。报告 `complete_provider_state_backup_verified:false`、`provider_reference_relocated:false`、`provider_authorization_verified:false`；不能将 gateway 快照当作 provider 完整恢复。不要把旧绝对路径用于另一个家庭、或与原部署同时使用同一授权。外部登录/session 和两个独立虚拟环境须由所有者单独保护、恢复、验证。社区 `check-config` 只查本地元数据，不启动 provider 或读取其外部授权，不等于真实设备恢复。

English: paired source release comparison checks local package checksums, member counts, static versions and source differences without executing or extracting source. Local image IDs are owner-reported and not engine-verified. Restore review verifies exact untouched data; migration preview compares a separate proposed config without completing a migration. The checker validates baseline metadata, not target-schema compatibility, publisher authenticity, the running image, or household authorization. Native community snapshots never follow external provider paths, and the container deliberately does not adopt this backend. Upgrade, switching, reboot and device testing remain owner-operated.

## English summary

The maintenance CLI uses new private directories and SHA-256 integrity manifests. `backup` and `restore` are previews by default. Actual backups require the operator to stop all writers and pass `--stopped --apply`; restore always requires a new destination. Snapshots include secrets and are **not encrypted**. Store them privately on encrypted storage, never in source control. For a container deployment snapshot its mounted configuration and retain exact Compose metadata and old image separately; for optional HA Lite cold-back up the dedicated deployment only. Validate official release notes, digests and plugin compatibility before switching manually. `upgrade-plan` produces a plan, not an upgrade; `check-live` verifies local MCP read role and version, not real device operation, upstream authorization or automatic boot. In case of failure retain old code/image and untouched old configuration; restore into a fresh directory if necessary. No automatic service, image, firewall, network or appliance changes. Actual physical OpenWrt hardware, live HA databases and household outages require separate owner-approved validation.
