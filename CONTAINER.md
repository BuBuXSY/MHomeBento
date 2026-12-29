# 🐳 MHomeBento 容器版 · Container Edition

这是 **MHomeBento 本体**的可选 Linux 容器运行方式，不是 Home Assistant 镜像，也不是独立的小米云 API。原生版和容器版使用同一套配置约定、设备白名单、MCP 鉴权与控制安全规则。容器版的真实米家设备必须通过已授权的官方 Xiaomi Home 集成；原生版另有明确标为社区实验的本地 MIoT 路线，详见 [MIOT_NATIVE.md](MIOT_NATIVE.md)。无需 HA 即可运行待授权独立模式或演示模式，但不能因此声称真实家电已连接。

| 环境 | 原生无容器版（优先低资源） | Gateway 容器版 |
| --- | --- | --- |
| Linux / macOS | Python 3.10+，原有本机安装 | Linux Docker Engine / Docker Desktop Linux VM；宿主私有目录权限需实测 |
| Windows | 原生 PowerShell + Python | 建议 WSL2 的 Linux 文件系统与 Docker Linux engine；不要从 /mnt/c 或共享盘挂载私有令牌 |
| OpenWrt | 推荐原生，低依赖，无须 Docker | 仅有足够资源、兼容架构与 Docker 的设备才考虑；真机未验证 |
| 真正的米家家电 | 已授权官方 HA；本机 HA Lite 可选；或有限的原生 MIoT 实验 | 已授权官方 HA，且容器能访问可信 HTTPS 地址；HA Lite 可为另一服务 |

> 默认只发布宿主机 127.0.0.1，不公开公网；容器内部监听桥接接口，不让原生服务监听所有接口。实际容器用户非 root，宿主机配置只读挂载，去掉全部 capabilities、禁用提权、根文件系统只读。无 privileged、host networking、Docker socket、自动安装或登录。

## 1️⃣ 本地构建和首次运行 / Build and prepare

从已验收的相应版本源码目录执行。不要使用不可信 Docker context，更不要将家庭配置或令牌复制进源码、镜像或 build context。命令由所有者在指定宿主机执行；工具不自动执行 Docker。

    python3 container_backend.py doctor
    VERSION="$(python3 mhomebento.py version)"
    IMAGE="mhomebento:$VERSION"
    # 确认新版本标签尚不存在，不覆盖旧的回滚镜像
    docker build --pull --tag "$IMAGE" .
    docker image inspect "$IMAGE" --format '{{.Id}}'

    DEST="$(cd "$HOME" && pwd -P)/mhomebento-container"
    python3 container_backend.py prepare --dir "$DEST" --mode standalone --image "$IMAGE"
    python3 container_backend.py prepare --dir "$DEST" --mode standalone --image "$IMAGE" --apply
    docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" config --quiet
    # 所有者审阅本地 Docker context、Compose 和端口之后才明确启动
    docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" up -d
    docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" ps

    python3 mcp_client.py check --url http://127.0.0.1:9271/mcp --token-file "$DEST/config/read.token"
    python3 status_watch.py --once --wait-ready 60 --url http://127.0.0.1:9271/mcp --token-file "$DEST/config/read.token" --jsonl

- doctor 只诊断本地 Docker context；遇到 DOCKER_HOST 或远程 context 不探测。生成配置不安装、启动或管理 Docker。
- 不要用 root 运行 prepare。Linux 容器 UID/GID 按宿主所有者设定；凭据和目录必须通过 POSIX owner-only 校验，不能为解决挂载失败而 chmod 777 或开放全员读取。
- Docker Desktop、rootless/userns-remap 引擎、非 Linux 文件系统的 UID/权限映射可能不同。容器读不到私有配置时核验映射或选原生版，不放松权限。真实 Mac/Windows Docker VM 和 OpenWrt 硬件未在此版验收。
- 同一私有目录只应由一个运行实例使用；prepare 拒绝覆盖、符号链接与不匹配的路径。可用 --port 19271 生成另一个宿主环回端口；客户端 URL 同步换端口，内部健康检查端口仍为 9271。
- Dockerfile 固定官方 [Python 3.12 slim-bookworm](https://hub.docker.com/_/python) 多架构 OCI index（2026-12-29 从 registry-1.docker.io/v2/library/python/manifests/3.12-slim-bookworm 的 Docker-Content-Digest 核验，包含 linux/amd64 与 linux/arm64）：sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2。使用明确 COPY 清单；.dockerignore 默认为拒绝所有其余内容。以后升级应重验安全公告与官方 digest；可通过 --build-arg PYTHON_BASE=python:3.12-slim-bookworm@sha256:<已核验真实digest> 选择另一个已审核的基础镜像，不能默默换为浮动标签。基础 digest 固定不等于宣称所有构建产物可逐字节复现。
- 本版不发布或自动拉取第三方 MHomeBento 镜像。生成 Compose 使用本地明确版本标签和 pull_policy: never，不自动升级；记录实际 docker image inspect 的 .Id。Tag 不能等同镜像 ID。

### 模式区别 / Backends

- --mode standalone：无需 HA，独立运行未授权，只有 2 个状态工具，无 control token、不建立假设备。
- --mode demo：只模拟设备，默认只读。
- --mode ha --ha-url https://ha.example.net:8443：明确选用已经拥有的官方 HA 后台；初始无上游 token，所有者授权绑定前不可启动。禁止 HTTP 跨 Docker 网络传递 HA bearer。历史实验 MIoT LAN / 第三方社区云不随容器打包。

## 2️⃣ 真实米家和可选 HA Lite / Official HA and optional Lite backend

已有正式 HA / HA Lite 时，在真实 HA 网页添加官方 Xiaomi Home，由用户本人审阅条款并登录授权。没有后台时，可按 [HA Lite 独立部署](LITE_BACKEND.md) 运行官方 HA Lite。

**同一台宿主机的 127.0.0.1 不等于容器内的 127.0.0.1。** 对于 HA Lite 只绑定宿主环回的结构，推荐原生 MHomeBento 网关，不必扩大网络权限。若选择 Docker gateway，可由所有者在独立可信环境中显式配置私网 HTTPS 路由（例如已授权的 Tailnet HTTPS），使该容器能访问证书可信的 HA origin；先确认 ACL、DNS、证书及路由，仅选择必要访问者。不要暴露 HA 到公网，不开 Funnel，不采用 host network，不用未经核实的 host.docker.internal HTTP 连接或跳过 TLS 检查。工具不会建立 Tailnet 路由或修改现有 HA。

新部署示例（替换成自己实际已核准且容器可访问的 origin）：

    DEST="$(cd "$HOME" && pwd -P)/mhomebento-ha-container"
    python3 container_backend.py prepare --dir "$DEST" --mode ha --ha-url https://ha.example.net:8443 --image "$IMAGE"
    python3 container_backend.py prepare --dir "$DEST" --mode ha --ha-url https://ha.example.net:8443 --image "$IMAGE" --apply

    # 在 HA 创建专用长期访问令牌，于本机隐藏输入，不粘贴到聊天或环境变量
    python3 container_backend.py bind-ha-token --dir "$DEST"
    python3 container_backend.py bind-ha-token --dir "$DEST" --apply
    python3 container_backend.py status --dir "$DEST"

    # 本机私有目录，选择确切登记对象，全部默认只读
    umask 077
    python3 mhomebento.py discover --config "$DEST/config/config.json" > "$DEST/config/discovery.json"
    python3 mhomebento.py import-preview --config "$DEST/config/config.json" --directory "$DEST/config/discovery.json" --entity light.example --output "$DEST/config/config-preview.json"

bind-ha-token --apply 的检查仅在宿主机验证可信 HTTPS 的 HA API、官方集成加载与目录格式，**不证明 Docker 网络可达、小米 OAuth 当前有效或物理家电状态**。首次无 HA token；绑定验证不通过不写入 token，已有 token 不覆盖。所有者本地审阅导入预览、备份并手动应用参数后才启动容器；所有设备默认无控制权限。启动后严格核实米家目录：

    docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" up -d
    python3 status_watch.py --once --wait-ready 60 --require-real-directory --url http://127.0.0.1:9271/mcp --token-file "$DEST/config/read.token" --jsonl

认证目录可访问且至少一个已登记实体核实才通过严格验收；不是实物联网或执行成功证明。控制仍遵循逐设备审核、控制 token 与明确用户意图。跨端 MCP HTTPS 沿用原有私网流程，配置只允许确切受批准的 Host/Origin（本地健康检查 Host 不删除），变动由所有者审阅及重启。

## 3️⃣ 后续升级、备份和回滚 / Version switch and rollback

原则：保留原版本源码/镜像、私有配置、部署元数据，不覆盖旧标签、不自动 pull latest、不做 down -v 或清理所有镜像。HA Lite 本身升级另外按 [维护流程](MAINTENANCE.md) 备份真正 HA 数据和官方插件，不能只备份网关。

1. 从可信新版本源码构建新的不同版本标签；示例 0.11.0 不代表该版本已发布。审阅变更说明、兼容性及基础镜像，记录老、新镜像实际 ID 并本机保留。本版生成器只是使用本地标签，不替用户验证其代码发布身份。
2. 暂停控制、选择维护窗口，停止本部署网关（不是整台机器/Docker）。用维护工具预览、创建并验证新私有快照；快照含 credentials，只留本机加密磁盘或受控加密备份，不上传。
3. 新建 compose-next.yaml 和 deployment-next.json；不改原 Compose、原元数据和持久配置，不启动。

    docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" stop
    BACKUP="$HOME/mhomebento-config-snapshot"  # 新绝对私有目录，按实际情况替换
    python3 maintenance.py backup --kind gateway --source "$DEST/config" --destination "$BACKUP"
    python3 maintenance.py backup --kind gateway --source "$DEST/config" --destination "$BACKUP" --stopped --apply
    python3 maintenance.py verify --snapshot "$BACKUP"

    NEXT_IMAGE="mhomebento:0.11.0"   # 仅示例：实际已核验发布、已本地构建
    docker image inspect "$NEXT_IMAGE" --format '{{.Id}}'
    python3 container_backend.py upgrade-preview --dir "$DEST" --image "$NEXT_IMAGE"
    python3 container_backend.py upgrade-preview --dir "$DEST" --image "$NEXT_IMAGE" --apply
    docker compose --project-directory "$DEST" -f "$DEST/compose-next.yaml" config --quiet
    docker compose --project-directory "$DEST" -f "$DEST/compose-next.yaml" up -d

    # 按实际目标版本替换；区分 MCP 就绪与真实米家目录
    python3 maintenance.py check-live --dir "$DEST/config" --port 9271 --expect-version 0.11.0
    python3 status_watch.py --once --wait-ready 60 --url http://127.0.0.1:9271/mcp --token-file "$DEST/config/read.token" --jsonl

upgrade-preview 拒绝覆盖任何原文件或旧 staged 文件，只允许不同明确版本标签，配置挂载仍只读、项目名和端口不变。status 检查本地原元数据和配置，不验证运行中镜像；运行版本要以实际 Compose/inspect 和 MCP 检查为准。真实 HA 路线还需严格目录验收。

失败或不确定时停止目标服务，直接用原 Compose 恢复旧镜像及原只读配置：

    docker compose --project-directory "$DEST" -f "$DEST/compose-next.yaml" stop
    docker compose --project-directory "$DEST" -f "$DEST/compose.yaml" up -d
    python3 status_watch.py --once --wait-ready 60 --url http://127.0.0.1:9271/mcp --token-file "$DEST/config/read.token" --jsonl

若所有者另外修改了原配置，用维护工具恢复到新私有目录、先检查，再安排切换；不要盲目覆盖线上目录。成功后可明确保留原 Compose/元数据备份、人工将审核过的新 pair 晋升为当前 pair；备份、验收、确认与回滚由所有者掌控。禁止自动回滚家电动作，已有未确认操作必须人工查验，不重试。

## 4️⃣ 断电后恢复与测试边界 / Recovery and verification

生成 Compose 使用 restart: unless-stopped 和内置已认证本地 MCP ping healthcheck。它只证明 gateway 进程与令牌连通；不会替用户启动 Docker、恢复 HA 或 Tailnet、自动控制设备，也不保证硬件实际断电后恢复。Docker daemon/VM 必须自己能重启；宿主机 status_watch.py --once --wait-ready 60 检查就绪，已授权 HA 追加 --require-real-directory。[状态观察](STATUS_WATCH.md) 由用户主动开启，不自动向云端或手机推送。

Container edition CI 验证 GitHub Linux Docker 实际构建、真实容器 MCP 鉴权、Host/Origin 拒绝、非 root、环回映射、外部私有配置只读持久化、删除/重新创建容器后原令牌生效、宿主健康检查及同一个测试镜像的另一 tag 切换/回滚；必须实际 CI 成功才能声称这些条件已通过。Tag 回滚是运行机制测试，而非实物断电、跨版本数据库迁移、真实家庭网络或设备操作验收。Mac/Windows Docker VM、家电、授权和资源占用仍需用户真实环境核验。
