<div align="center">

<img src="web/brand.svg" alt="MHomeBento — Make your home speak MCP" width="100%">

# 🏠 MHomeBento

**让米家，成为 AI 可以理解的家。**

轻量米家终端 · 私有 MCP 网关 · 你的设备，你的权限

[![CI](https://github.com/BuBuXSY/MHomeBento/actions/workflows/ci.yml/badge.svg)](https://github.com/BuBuXSY/MHomeBento/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-0.17.0-8b9dff?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-95f2cf?style=flat-square)

[🇨🇳 简体中文](README.md) · [🇬🇧 English](README.en.md) · [🧭 快速接入](COMMUNITY_CLOUD.md) · [🧾 更新记录](CHANGELOG.md) · [🔐 安全边界](SECURITY.md)

</div>

> 🏡 **把家庭设备、终端与 AI 连接在一起。** MHomeBento 专注米家生态，用同一个网关浏览已登记家庭设备、房间、状态和能力，通过 MCP 连接 Muse、Codex 等兼容客户端。默认只读，不需要在路由器运行大模型、数据库或完整 Home Assistant。独立社区查询、原生 LAN 与官方 HA 兼容路线可按需选择；非小米官方产品，不等同于米家 App 全功能。

## ✨ 为什么选择 MHomeBento？

| 🧩 功能 | 💡 体验 |
|:--|:--|
| 🏠 家庭设备目录 | 选择家庭、发现房间和兼容设备、按类型筛选 |
| 📟 终端 + Web | 彩色风格暗色面板、Emoji 菜单、分页回执与能力诊断 |
| ⚡ MCP | Streamable HTTP、只读 stdio 桥、独立客户端权限 |
| 🪶 无 HA 也可用 | 独立社区上游扫码后的只读目录；本地 MIoT 按设备核验 |
| 🛡️ 权限由你掌握 | 默认只读、精确设备白名单、独立令牌、危险功能不开放 |
| 🔔 可维护 | 状态监测、备份恢复、隔离升级、用户级自启模板 |
| 💻 跨平台 | Linux / macOS / Windows；OpenWrt BusyBox 安装路径，实机仍需验收 |

## 🚀 60 秒了解项目：先体验 Demo

在可信仓库源码目录，Python 3.10+：

```sh
python3 mhomebento.py init --dir ./demo-config
python3 mhomebento.py check --config ./demo-config/config.json
python3 mhomebento.py serve --config ./demo-config/config.json
```

在另一个终端执行：

```sh
python3 mhome.py --token-file ./demo-config/read.token menu
```

🖥️ 或打开本机 `http://127.0.0.1:9271/dashboard`，在页面密码框输入本机 demo-config/read.token 文件中的令牌。**这是模拟家庭，无真实设备控制。** Windows 使用 `python -X utf8`；初始化必须选择新目录。

## 🗺️ 真实设备路线怎么选？

| 接入方式 | 是否需要 HA | 当前真实用途 |
|:--|:--:|:--|
| 🧪 Demo | 否 | 模拟测试，不接真实电器 |
| 🔌 Standalone | 否 | MCP 连通性与授权状态；无官方账号接入 |
| 🌐 [社区账户](COMMUNITY_CLOUD.md) | 否 | 经独立上游扫码与家庭选择的实验性只读访问，非官方 SDK |
| 📶 [MIoT LAN](MIOT_NATIVE.md) | 否 | 精确授权局域网设备；低风险控制按型号和授权核验 |
| 🏠 [官方 Xiaomi Home + HA](LITE_BACKEND.md) | 是，可远程部署 | 官方集成授权的兼容设备，读写按白名单 |

**不会自动扫码、收集小米密码、开放公网或开启云写控制。** 先本地只读验收，再按实际设备能力选择低风险控制。

## 🧭 文档导航

| 开始使用 | 进阶与维护 |
|:--|:--|
| 🔑 [扫码与独立社区账户](COMMUNITY_CLOUD.md) | 🧰 [备份、升级、恢复](MAINTENANCE.md) |
| 📶 [本地 MIoT](MIOT_NATIVE.md) | ⚙️ [原生启动模板](STARTUP.md) |
| 🐳 [容器部署](CONTAINER.md) | 🔔 [设备状态监测](STATUS_WATCH.md) |
| 🪶 [可选 HA Lite](LITE_BACKEND.md) | 🔒 [安全设计](SECURITY.md) |
| 🤖 [Muse MCP 示例](examples/muse-code.json) | 📜 [版本演进](CHANGELOG.md) |

## 🧺 设备能力扩展 · 只读试用

| 新增候选类别 | 已验证公开规格所允许的读取字段（因型号而异） |
|:--|:--|
| 🧺 晾衣机 | 原始状态码、故障码、位置码、剩余分钟 |
| 🐾 宠物饮水机 | 原始故障/模式码、滤芯剩余天数 |
| 💧 饮水机 | 原始状态/故障码、当前/目标温度、滤芯寿命百分比 |

这些设备在独立社区路线中仅作为传感器登记；**不开放加热、出水、升降、UV、喂食或任何云写入**。位置和故障码保留原始编码，不自行解释成开关或安全结论。每次读数仍核对精确公开 MIoT 的服务、属性、SIID/PIID、格式、单位、范围及枚举集合。

📊 新的本地进度与匿名属性错误汇总（不增加网络请求）：

```sh
python3 mhome.py --token-file /private/read.token --json audit --batch --limit 5 --progress
```

进度只在 stderr 输出；stdout 仍是完整 JSON。🩺 网关启动前检查 SDK；整批和单台读取失败均提供脱敏类别，区分上游目录报离线与读取链路故障；普通属性失败按精确允许的属性名归因，未知上游原因仍标未分类。新增 `read_diagnostic_totals` 分类统计，区分缺字段、空值、上游读取失败和非法数值；有效部分读数不代表全功能正常。详见 [社区诊断文档](COMMUNITY_CLOUD.md)。

### 🛡️ 多家庭部署：先检查再启动

为每个家庭保留独立私有配置、读令牌与端口。启动前用实际端口预检；监听器不会自行修改 Host 白名单：

```sh
python3 mhomebento.py check --config ./config/config.json --port 9271
python3 mhomebento.py serve --config ./config/config.json --port 9271
# 只读、无令牌边界检查（另一个终端；适用于私有环回只读配置）
python3 startup.py verify --config ./config/config.json --port 9271
```

若私有配置仍允许旧端口，启动在加载凭据和连接上游之前报 `loopback_host_port_mismatch`；不是米家授权过期。只读边界检查必须同时获得 401（正确 Host 的无令牌请求）和两个 403（陌生 Host、陌生 Origin），不发送设备操作；随后仍需核对同户只读令牌与 MCP 版本、工具列表。`startup.py plan/run/verify` 端口不符统一退出 78；正确端口下 root 仍禁止 plan/run（退出 2）。🧪 独立 Demo 默认关闭，记忆亮度 40%、风速 25%，先确认模拟开机再验收数值调节；不影响真实家电。详见 [原生启动与恢复](STARTUP.md)。

## 🔐 v0.17.0 · 独立授权路径与后端能力契约

- 🧭 已有 MCP `get_gateway_info`、`get_connection_status` 增加 `authorization_path`：区分独立模式待授权、社区仅只读、模拟、当前凭证只读、网关禁写、无许可与实时实机预检待完成，明确不是账号或设备验证。
- 🪶 控制后端策略集中管理：只有明确支持控制的现有后端才可能配置写入；社区云和独立空网关保持不可写。仅统计当前凭证可见范围及有效配置许可，不读取家电或暴露凭据。
- 🎨 终端 `auth`、`home` 与 Web 面板展示明确原因；兼容旧网关，不增加 MCP 工具或上游访问。见 [授权路径诊断](CONTROL_ACCEPTANCE.md#authorization-path)。
- 🔒 预留独立官方授权边界，未引入 Miloco/HA SDK、非官方新云端写接口或 OAuth 应用身份。未宣称真实设备控制成功。

## 💡 v0.16.0 · 真实控制验收就绪检查

🎯 单台普通灯/风扇、独立 read.token、只读 MCP 精确能力与状态核验；社区云直接说明无控制路径。就绪不等于授权或实际控制，随后由所有者在隔离网关单次确认并对照 App/现场。详见 [现场验收](CONTROL_ACCEPTANCE.md)。🧪 Windows CI 拆为两个并行测试片，保留原有全量选择器和最终必过门槛。

## 🛡️ v0.15.0 · 双重规格复核与 App 对账进度

- 🔍 对已知精确 `zhimi.airpurifier.v6` v1 公开规格，离线再次校验风档/模式原始码（0、1、2）；历史审计即使写有有效回执也不能绕过。其他型号或规格版本只做形状检查，明确未复核枚举，不猜含义或百分比。
- 📊 私有工作清单新增设备对账进度和已确认同台设备的功能审核计数；身份未确认、功能待检查、已检查及未提供工作表分别展示。
- 🔒 原始值不输出、旧 v1 工作表不迁移、不访问上游、不重试或控制家电。详见 [离线复核](CAPABILITY_MATRIX.md)。

## 🧭 v0.14.0 · 设备覆盖排查工作台

- 📋 [私有设备复核清单](CAPABILITY_MATRIX.md)：从同户既有审计页与对应登记配置离线生成有序清单，网关依赖、离线、上游超时、规格与别名、回执缺口和未采样逐台区分。无需重扫。
- 🔎 可叠加原有米家 App v1 对账表，仅对所有者确认的同台设备显示可见功能与本地已采样证据；旧 worksheet 键不变。净化器风档原始码与百分比严格分离。
- 🔒 清单含本地登记 ID，仅存全新私有文件；终端只输出匿名统计。不重试、不控制、不重新扫码或改变权限，不声称修复上游超时或达到 App 全量功能。

## 🌿 v0.13.0 · 真正的设备覆盖提升

| 🧭 改进 | 🔍 能力与证据 |
|:--|:--|
| 🌬️ [空气净化器](COMMUNITY_CLOUD.md) | 基于精确公开的 MIoT 规格校验电源、风档原始码、模式原始码、温湿度、带明确单位的 PM2.5、滤芯余量和已用小时；不将指示灯当电源，不猜未声明的单位 |
| 🧽 [耗材](DAILY_PROFILE.md) | 滤芯余量 ≤20% 的已保存有效百分比回执可在本地历史摘要提示复核，不自动购买、重置或控制 |
| 🩺 [覆盖复核](CAPABILITY_MATRIX.md) | 每设备一项优先检查，区分网关依赖、授权、目录离线、上游超时、规格/别名、缺回执及未采样；匿名汇总，不自动重试或修改 |
| 🎨 终端与 Web | 新增滤芯与风档/模式原始码的只读展示；不假定风档等于百分比 |

以公开 `zhimi.airpurifier.v6` 的精确 v1 规格为代表核对，PM2.5 无公开单位仍排除。旧审计保持可读，其他型号须满足相同严格规格、别名和类型校验。本轮不是米家 App 对账或真实物理控制验收。

## 🛠️ v0.12.1 · 现场验收反馈修复

| 🔧 改进 | ✅ 体验与边界 |
|:--|:--|
| 🕒 [控制冷却回执](CONTROL_ACCEPTANCE.md) | 明确拒绝与真正可能已经发出的操作分离；保留冷却与单次确认，不自动重试 |
| 🔍 [开关对账](CAPABILITY_MATRIX.md) | 检查混合登记范围、精确通道证据和所有者 App 观察；不冒充已完成真实对账 |
| 🧪 [测试环境](STARTUP.md) | 源码仓库可用 `python3 run_tests.py` 输出统一环境与跳过原因；保留真实服务禁止 root 的保护 |

这些是上一轮独立模拟验收反馈的改进，不扩大真实设备控制权限。仍需所有者现场核对 App 与物理操作。

## ✨ v0.12.0 · 更可靠的日常米家终端

| 方向 | 本次增强 |
|:--|:--|
| 🔍 [设备诊断](COMMUNITY_CLOUD.md) | 精确区分已识别上游原因与无法归因的回执，保留证据边界；不盲目重试或声称超时根因已修复 |
| 🛡️ [控制可靠性](CONTROL_ACCEPTANCE.md) | 区分本地未开始发送、可能已发送、精确回执及独立新读回；禁止同一次验收自动重发，数值物理效果仍需现场核实 |
| 🏠 [米家 App 对账](CAPABILITY_MATRIX.md) | 由所有者本地记录 App 功能存在性，与已有审计快照逐项比较；输出匿名能力与证据缺口，不把未核实能力算作支持 |
| ⭐ [日常收藏与家庭摘要](DAILY_PROFILE.md) | 独立本地中文别名、收藏、房间摘要、历史离线及已核实耗材指标；侧车只允许同一私有目录，跨目录先拒绝；默认不输出隐私标签，不发自动推送、不自动控制 |
| 📦 [升级与恢复](MAINTENANCE.md) | 原生/容器源包校验、隔离恢复对照及升级预览；安装仅复制明确列出的文件，不覆盖原配置或误带私有文件 |

> 🔒 以上增强均保留现有授权边界。已报告的网关值、模拟控制、所有者 App 记录与真实物理控制是不同证据。新功能不需要安装完整 HA，也不提供未经授权的云写、配网、OTA或设备共享。

## 🧭 米家 App 功能对齐 · 五项推进

目标是让已授权米家家电的日常终端/MCP 使用体验尽可能完整。能力、授权和实物验收分别记录。

| 方向 | 已落地与下一步 |
|:--|:--|
| 🔍 设备兼容与诊断 | 新增网关指示灯码/照度只读候选；上游失败原因分类，不猜测状态；持续验证剩余型号 |
| 📊 [型号与属性能力矩阵](CAPABILITY_MATRIX.md) | 离线汇总和前后快照差异；默认仅按型号版本与精确字段比较计数，不推断同一设备或真实恢复 |
| 🧭 [精确读取诊断](COMMUNITY_CLOUD.md) | 区分规格未声明、属性回执、通道超时和目录可用性；独立的所有者单设备分组/逐通道比较（普通巡检不增加请求，不自动重试） |
| 🎛️ [低风险控制验收](CONTROL_ACCEPTANCE.md) | 已授权普通灯/风扇：电源、亮度、色温、风速百分比按实际能力预检、本人单次确认与 App 对账；数值物理效果仍需独立验证，社区云无写权限 |
| 📜 [本地事件历史](EVENT_HISTORY.md) / [场景编辑](SCENE_PREVIEW.md) | 有限前台观察匿名归档与 Emoji 摘要；固定灯/风扇场景新增、替换与删除私有预览，不执行、不接管云推送 |
| 🧩 [官方能力与授权路线](OFFICIAL_CAPABILITIES.md) | 配网、共享、固件、场景、耗材和专属设备的可行性/缺口与验收门槛 |

离线矩阵、场景编辑预览和历史统计不新增 MCP 调用。控制验收需使用者本人在现场对单台已授权设备明确确认，**先用 Demo 验证，不代表已完成真实控制**。官方通用独立全屋授权接口仍未确认；本项目不替代米家 App 的配网、共享、固件或专属插件。

## 🎯 迈向 1.0.0

当前 **0.17.0** 是增强试用阶段。优先完善剩余未知/不可用回执的型号诊断、真实设备与 App 对照、查询耗时和恢复验证、低风险控制闭环，以及四平台真实部署。不把模拟、CI 或 MCP 连通性当成真实设备控制验收。现有只读模式与安全护栏始终保留。

---

## 📦 两种运行方式，同一套 MCP

| | 🪶 原生版（无容器） | 🐳 容器版 |
|---|---|---|
| 运行环境 | Python 3.10+；Linux、macOS、Windows、OpenWrt | Docker / Compose；Linux 容器环境 |
| 初始配置 | 默认预览，仅显式创建新私有目录 | 默认预览，私有配置与镜像分离 |
| 真实米家 | 独立社区账号只读、原生 MIoT 实验或官方 HA 集成 | 容器可达且经核验的官方 HA HTTPS 后台 |
| 独立模式 | 未获官方米家账号授权，仅MCP诊断；另有独立社区云/局域网实验后端 | 同样的待授权诊断模式，不自动启用真设备 |
| 日常升级 | 新目录暂存代码、校验旧配置、人工切换 | 固定版本构建/镜像、私有配置备份、核验后人工切换 |

下载：CI 的 `mhomebento-two-source-editions` 产物含版本化 `native.zip` 和 `container-source.zip` 及 `SHA256SUMS`。容器压缩包是可构建源码，不是已发布的镜像；自行从可信版本构建，保留旧镜像和配置。也可以在可信源码目录自行运行 `python3 package_editions.py --out /绝对路径/新目录` 生成两套压缩包与校验和，不会打包私有配置或令牌。

**建议**：OpenWrt 或资源受限机器选原生版；Docker 主机选容器版。两种均不强制捆绑 HA，真正的官方米家账号授权只在 HA 完成；原生版还提供明确标为社区实验的独立账号后端和本地 MIoT，使用所有者提供的精确设备信息与授权令牌，不需要 HA 但不是通用账号登录。容器版不能直接把宿主机环回地址当作容器自身的环回地址；参见 [容器部署文档](CONTAINER.md)。运行时分离与低内存不等于已取得官方授权。

## 🧭 扫码后的一次性接入向导

首次自行使用独立社区上游扫码登录后，为 MHomeBento 单独建立网关 venv 并安装 `requirements-community.txt`（MCP 1.29.0），不要混用上游 venv。使用该网关的 Python 执行 `community_setup.py wizard --executable <绝对路径> --state-dir <私有授权目录> --dir <新私有配置目录>`，交互选择一个家庭与明确设备，确认后生成只读配置；保存前复核身份，取消不落盘，不启动服务或发送控制。详细 [安装、扫码和向导命令](COMMUNITY_CLOUD.md)，随后用 `mhome.py audit` 查看真实回执覆盖情况。

## 🏠 不使用 HA 的两条实验路线

- 🔑 [社区账号后端](COMMUNITY_CLOUD.md)：使用者自己安装独立上游 mijiaAPI 5.0.0 并扫码登录；选择准确家庭 ID、登记支持设备、通过 MCP/终端只读查询。上游不能可靠校验写入目标属性与共享设备所有权，暂不开放云写工具。该路线并非小米官方 SDK。
- 🪶 [原生局域网 MIoT](MIOT_NATIVE.md)：不需要账号云登录或 HA，只对用户已获授权的具体 IP、令牌和精确型号进行只读探测。普通灯/风扇可明确逐设备批准支持的控制；温湿度、空气质量等扩展状态只读。实际兼容性取决于设备与网络。
- 📟 终端新增全屋状态分页、按房间筛选、支持能力检查、可选现场手动控制菜单；所有控制前再检查能力并让操作者确认，不直接打开写权限。

## ✅ v1.0.0 正式版验收路线（当前仍为 0.17.0）

不以模拟通过代替真实设备验收；对照米家 App 的每个家庭与设备类别，记录**目录覆盖、状态回执、已验证控制、真实功能**四种不同证据。未知、离线、不支持或未授权设备不能从分母偷偷删除。

- ① 在设备主人的终端扫码登录独立社区后端，并运行 [覆盖率检查](COMMUNITY_CLOUD.md)；按选定家庭对照米家 App 台数，找出未匹配类别。
- ② 启动网关后运行 `python3 mhome.py --token-file /私有目录/read.token --json audit --limit 5`；按 `next_offset` 翻页。仅查询设备回执与检测能力，输出不含原始家庭 ID、DID、IP、令牌、名称或状态值。任意页面异常返回非零；全部回执也不代表物理功能正常。
- ③ 每个已宣称支持的设备型号及功能，现场先只读核查，再由使用者明确选择安全设备、手动确认单项动作、对照真实状态与回执。云写研究程序尚未成为 MCP 控制接口，不向门锁、摄像头等扩大权限。未实测的型号保持明确标注。
- ④ 完成 Linux/macOS/Windows/OpenWrt 实机、原生与容器版、升级恢复和 Muse/Codex 在实际 Tailscale 远端的端到端验收；未实测硬件和账号继续列为待验收。全部满足后才变更为 1.0.0，不声称全生态无条件支持。

## ⭐ v0.11 · 无 HA 独立后端与终端体验

目标：`已获许可的米家官方授权 → MHomeBento → Tailscale 私网 HTTPS → Muse / Codex`。HA 不是核心运行依赖，只是目前支持真实米家设备的可选兼容路线。

| 模式 | 是否要求 HA | 实际设备读写 |
|---|---|---|
| `standalone` | 否 | 尚未接入官方账号；仅 MCP 连通性及授权状态诊断 |
| `demo` | 否 | 仅模拟数据 |
| `ha` | 是，可位于另一台主机 | 官方 Xiaomi Home 集成已授权并登记的支持设备 |
| HA Lite（可选） | 真实精简 HA 容器 | 同 `ha`，一键预览、独立目录配置、官方插件及手动授权 |

💡 [Lite Backend](LITE_BACKEND.md) 两轮官方 HA 容器未授权 A/B 实验均取得约 **20%–22%** 的内存节省。具体原始数据和运行链接见文档；真实设备及局域网仍待验收。

**独立模式不是完成账号授权的米家客户端**：不用 HA 或其他平台即可启动、验证 MCP HTTP/stdio 链接，但不生成模拟设备、不生成控制 token、不宣称已连接米家，并且仅公布 `get_gateway_info` 与 `get_connection_status`。无官方授权时设备列表、控制、场景全部拒绝，不能将未知设备目录当作零台设备。

Linux / macOS / OpenWrt（预览后明确应用）：
```sh
sh install.sh --standalone
sh install.sh --standalone --apply
cd "$HOME/.local/mhomebento"
python3 mhomebento.py serve --config ./config/config.json
# 第二个终端，在同一目录：
python3 mhome.py auth
python3 mcp_client.py check --url http://127.0.0.1:9271/mcp --token-file ./config/read.token
```

Windows（原生 PowerShell + Python 3.10+）：
```powershell
.\install.ps1 -Standalone
.\install.ps1 -Standalone -Apply
cd "$env:LOCALAPPDATA\MHomeBento"
python -X utf8 mhomebento.py serve --config .\config\config.json
# 第二个终端：
python -X utf8 mhome.py auth
```

亦可用源码目录 `python3 mhomebento.py init --mode standalone --dir ./config` 新建私有配置。与旧安装一样，现有目录不会覆盖；使用新路径或旧版已有的 code-only 升级流程。安装不会自动启服务、开端口、改 Tailnet、安装 HA 或请求米家账号。对于真机部署，用 MCP checker 的 `--require-real-directory` 额外确认有官方目录及至少一个已验证登记实体；独立待授权、模拟、旧实验后端都返回失败。连通不等于实际授权或物理控制。

### 🔑 独立官方授权的当前边界

- [Xiaomi Home 集成许可证](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md)：该集成及相关云接口的许可针对 HA 使用。不拆出其账号授权 SDK、不复用 client ID。
- [小米 IoT 控制应用文档](https://iot.mi.com/new/doc/accesses/direct-access/other-platform-access/application-access)：普通控制应用针对开发者自己接入平台的产品，不提供对任意账号下全屋设备的通用第三方权限。
- [Miloco 官方项目许可证](https://github.com/XiaoMi/xiaomi-miloco/blob/main/LICENSE.md)：个人非商业使用与独立软件二次开发的授权范围不同；不直接嵌入其 SDK/接口或模拟其客户端身份。
- 截至 2026-12-29 尚未确认可供第三方独立客户端、面向普通米家账号全屋设备的官方受许可接口。需要小米确认授权范围、应用注册/登录、令牌撤销、设备目录、读写权限及适用地区后，才新增真实的独立后端。暂不使用私有扫码协议、社区逆向云接口来冒充官方。

## v0.8 · 独立权限、批量控制与跨平台

### 🔐 一客户端一凭证（例如 Muse / Codex）

所有者在本地生成权限配置预览，**不会立即生效或修改正在运行的服务**。指定精确已登记设备、可选控制操作与有效期（1–720小时），生成独立随机 token 文件（不打印 token）和另一份配置。所有权限必须是所有者既有设备白名单的子集；没有 `--allow` 则纯只读。真实运行需由所有者审核、备份、应用预览并重启服务。客户端不能查询或更改其他客户端的凭证。

```sh
python3 mhomebento.py client-preview --config ./config/config.json --client muse --device living_room_light --device room_temperature --allow living_room_light:power --expires-hours 168 --output ./config/muse-preview.json
# 按当前已登记设备 ID/allowed_ops 修改示例；写入必须已由所有者启用
python3 mhomebento.py check --config ./config/muse-preview.json
```

把 `config/client-muse.token` **仅通过 Muse 安全凭据输入机制**提供给这一客户端；不要发到聊天、提交到 Git 或给其他 AI。应用后它只能看到两个已登记设备，其中客厅灯仅允许开关（温度计只读），无法直接猜 ID 访问其他房间、设备、历史或场景。到期自动拒绝请求；关闭全局 allow_writes 可以保留查询但立即在重启后关闭写入。撤销也采用独立预览：

```sh
python3 mhomebento.py client-preview --config ./config/config.json --client muse --revoke --output ./config/revoke-preview.json
```

审核应用并重启后该客户端凭证失效，不影响其他客户端。Token 文件仍保留用于所有者自行安全清理，不会自动删除。配置中的真实家庭数据、预览与凭证只存在私有配置目录，绝不提交 Git。已有客户端引用的设备/操作要先审核相应授权，再移除设备或撤销该操作。

### 🎛️ 米家批量操作

`preview_batch` / `run_batch`：一次最多5台已授权普通灯/风扇，每个设备仅一个动作，必须精确 ID；预览核验全部状态与范围。短期60秒票据绑定发起客户端、固定操作列表、单次消费；其他客户端不能借用。全量预检后逐台复核，任意异常停止，不自动重试或回滚。预览不代表本人确认，保留 Muse 的操作审批。不能用通配符或执行任意服务。

终端同样支持所有者前台确认（JSON 文件示例仅模拟设备）：
```json
[{"device_id":"living_room_light","operation":"power","value":true}]
```
```sh
python3 mhome.py batch --actions-file ./actions.json --control-token-file ./config/control.token
```
必须在真实终端输入 YES，管道不能自动确认。只读 stdio 桥仍不转发写操作。

### 💻 四个平台统一使用方式

核心、原生 HTTP MCP、终端、服务配置和凭证检查走同一套 Python 3.10+ 代码，不要求 Docker、数据库、Node.js 或大模型。Linux/macOS/OpenWrt 使用 POSIX 权限；Windows 使用本机 Windows PowerShell 与 NTFS DACL 验证，不用 chmod 假装安全。

| 平台 | 安装入口 | 兼容边界 |
|---|---|---|
| Linux | `sh install.sh` | 原生 Python；官方 HA/demo 与历史实验后端测试 |
| macOS | `sh install.sh` | 原生 Python；官方路线及客户端纳入原生 CI |
| Windows | `powershell` 运行 `.\install.ps1` | 原生 Windows Python 和 ACL 安全目录；官方 HA/demo，旧 mijia-mcp subprocess 适配不支持；独立新版社区路线见专门文档 |
| OpenWrt | `sh doctor.sh` 和 `sh install.sh` | BusyBox shell 验证；实际 CPU 架构、可用空间、Python 模块及 procd 仍须在路由器验收 |

Linux、macOS、OpenWrt：
```sh
sh install.sh --prefix "$HOME/.local/mhomebento"
sh install.sh --prefix "$HOME/.local/mhomebento" --apply
cd "$HOME/.local/mhomebento"
python3 mhomebento.py serve --config ./config/config.json
# 第二个终端：python3 mhome.py menu
```

Windows（在源码目录、系统安装 Python 3.10+，安装脚本不修改执行策略或防火墙）：
```powershell
.\doctor.ps1
.\install.ps1
.\install.ps1 -Apply
cd "$env:LOCALAPPDATA\MHomeBento"
python -X utf8 mhomebento.py serve --config .\config\config.json
# 第二个终端：python -X utf8 mhome.py menu
```

两边默认预览，使用明确的新目录才安装 demo。Windows 配置初始化通过受保护的 DACL 新建私有目录；已有路径 ACL 不符合时拒绝而不是降低权限。Windows NTFS 本地路径，拒绝 UNC、文件重解析点和非受信用户的允许 ACE；凭证验证失败需所有者人工审核。代码升级用 `--code-only` 或 `-CodeOnly` 暂存到新路径，不复制凭证、不重启服务。macOS/Windows CI 包含模拟 REST/SDK、凭证与 CLI；CI 不等于所有真实账号、型号或物理控制验收。OpenWrt 仅验证 BusyBox shell 与相同标准库运行路径，不声称测试了全部 ARM/MIPS 型号。

## v0.7 · 米家日常使用与授权状态

- 🔐 `auth`：核对 MCP 凭证及官方 Xiaomi Home 设备目录是否可读，分别统计已登记且归属验证通过的实体、已绑定身份的实体。不触发扫码/登录/刷新 token，不读取米家账号信息；目录可读不证明云端 OAuth token 或设备当前在线。
- 🧩 `profile`：已登记设备的厂商、型号、软硬件版本来自 HA 官方集成的设备注册表（数据存在时），结合当前真实状态/能力。未知不猜测型号或功能，不转发序列号、真实 DID 或账号。
- 🏡 `room`：按精确房间名展示已登记类型分布和分页状态回执。按实际后端页大小继续查询，当前页回执不是全屋在线率。
- 📜 `history`：可选、有限的本次网关运行记录，记录已授权设备的按需读取与命令尝试/回执。不抓取米家历史、不后台轮询、不自动执行、不写数据库或闪存；重启清空。

```sh
python3 mhome.py auth
python3 mhome.py room 客厅
python3 mhome.py room 客厅 --offset 3
python3 mhome.py profile living_room_light
python3 mhome.py history living_room_light --limit 10
```

真实家庭的历史默认关闭。所有者若需要，必须在本地配置中同时设置顶层 `"history_enabled": true`（`history_limit` 全局 16–1024，默认256）和所选设备 `"record_history": true`，审核后重启。只有已登记、绑定身份的官方 HA Xiaomi Home 实体可以记录（模拟设备例外）。每次返回最多50条最近事件，身份变化则拒绝历史查询。记录是 UTC 接收时间、内部设备 ID、有限状态/确切单位的数值和命令结果；不保存原始属性、凭证、账号或序列号。控制结果区分请求、回执一致、未验证和不确定，不等于实际物理结果；历史不会自动触发控制。

### 🔑 两层认证（不是自行复制米家登录）

1. **米家账号授权**：由官方 [Xiaomi Home 集成](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/doc/README_zh.md) 在 HA 内完成小米账号 OAuth 浏览器登录，并由所有者选择家庭和设备。MHomeBento 不读取小米密码/云 token，不仿制扫码、不借用该集成的 OAuth client ID 或私有云 API。[小米官方集成许可证](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/LICENSE.md) 对第三方开发有限制，合法独立授权接口仍需确认。
2. **终端和 MCP 授权**：独立的本机 read.token / control.token 与私有 HTTP(S) MCP；通过 `mhome.py auth` 验证当前会话可达官方设备目录。授权不等于每个设备可用，先按型号与实体绑定核验。需要重新授权时在 HA 官方界面处理，不在本终端自动登录。

## v0.6 · 米家专用终端
- 🖥️ `mhome.py` 提供中文交互菜单、全屋概要、房间、设备筛选、单设备状态、兼容性、场景目录，以及 JSON 输出。终端和 AI 使用同一网关、同样的设备白名单。
- 🔒 正式路线限定为小米官方 Xiaomi Home 的 HA 集成：按官方集成归属验证，非米家 HA 实体拒绝读取和控制。写入时再次核验实体与所有者审核的 HA 设备注册表 ID；没有绑定的旧配置只读，身份变化拒绝控制。
- 🎛️ 终端手动控制必须使用独立 control.token、当前设备能力通过验证，并在真实交互终端输入 YES；禁止管道自动确认、重发、原始服务调用。不改变 stdio 只读限制。
- 📦 旧版 MIoT LAN / 社区云适配器仅作为历史实验兼容，需明确 `experimental_mi_home: true`；不是官方接口，不纳入新终端控制路线。不复制小米账号 token，不加入无关协议。
 
### 🚀 像米家 App 一样使用

首次安装先用模拟模式，启动服务后另开终端：

```sh
python3 mhomebento.py init --dir ./config
python3 mhomebento.py serve --config ./config/config.json
# 另一个终端
python3 mhome.py menu
python3 mhome.py rooms
python3 mhome.py devices --room 客厅 --kind light
python3 mhome.py state living_room_light
python3 mhome.py compat living_room_light
python3 mhome.py scenes
python3 mhome.py --json devices
```

默认连接环回 9271 和 `./config/read.token`。私网远程可在命令名前加 `--url https://router.example.invalid/mcp --token-file /path/to/read.token`，凭证仅存服务用户可读文件。设备名是数据，终端移除控制字符；模糊查询仅列候选，不自动选择设备。

手动操作仅在所有者已核准官方设备（或 demo）、开启写入及逐项授权时可用：

```sh
python3 mhome.py set living_room_light power true --control-token-file ./config/control.token
```

终端先展示精确设备、房间、操作和值，然后要求本人输入 YES。没有 TTY、未获得能力证据或未明确确认均不执行；失败或结果不明绝不重试。可通过同一 MCP 接入已授权 AI，独立 stdio 桥始终只读。

小米官方另有 [Miloco](https://github.com/XiaoMi/xiaomi-miloco) 和终端，但其许可限制第三方软件开发；本项目不复制、不打包或接入其受限 SDK，不冒用官方 OAuth 客户端。正式路径仍是用户自行授权 [Xiaomi Home 集成](https://github.com/XiaoMi/ha_xiaomi_home)，本项目通过 HA 公共接口操作限定范围。独立官方授权需要有许可的接口，尚未实现。

```text
mhome.py 终端 / Muse / Codex 等 MCP 客户端
                  │ HTTPS + Bearer token (Tailnet 私网)
           Tailscale Serve（可选，已授权设备）
                  │ http://127.0.0.1:9271/mcp
          MHomeBento（OpenWrt）
             ├─ demo：模拟设备
             └─ ha：Home Assistant REST → 小米官方 Xiaomi Home 集成 → 米家
             （历史实验适配器仅显式启用，不是正式路线）
```

## ✨ 正式路线与历史兼容

| 后端 | 路由器单机 | 设备覆盖 | 验证状态 |
|---|---|---|---|
| demo | 是，Python 标准库 | 模拟灯和温度 | 本地测试 |
| ha | 需另有 Home Assistant，例如家中 Mac mini | 官方米家集成支持的设备；含网关/云端支持的型号 | 真实 MCP 客户端 + 模拟 HA REST |
| mijia_cloud（历史实验，需显式启用） | 需 Python 3.11+ 和独立社区 MCP 依赖 | 已授权家庭中的已知设备状态（只读） | 真实上游工具握手与模拟数据，未登录或控制真实设备 |
| miot_lan（可选原生社区实验，[登记指南](MIOT_NATIVE.md)） | 是，但需可运行 python-miio 的系统与合法设备 token | 明确型号、已核实 SIID/PIID 和范围、支持本地 MIoT 的普通灯/风扇开关及属性 | 真实 python-miio 0.5.12 API + 模拟协议传输测试；未测试实际电器 |

米家官方 [Xiaomi Home for Home Assistant](https://github.com/XiaoMi/ha_xiaomi_home) 使用小米授权登录；本地控制取决于中枢网关、地区、设备型号与网络。HA 本身也有 [MCP Server](https://www.home-assistant.io/integrations/mcp_server/)；如果已有 HA 且不需要额外白名单网关，可以直接用现成官方 HA MCP。MHomeBento 的差异是轻量路由器端、自定义设备白名单和独立读写凭证。

路由器模式不自动抓包、提取 token、绕过米家认证或扫描所有家庭设备；不保证所有米家设备可以路由器直连。社区 [python-miio](https://github.com/rytilahti/python-miio) 不是小米官方 SDK。社区云端 [mijia-mcp](https://pypi.org/project/mijia-mcp/) 依赖非官方云接口；v0.3 新增单独进程只读适配器，明确不开放登录/控制/场景工具、不直接保存米家账号密码。建议优先选择官方 Xiaomi Home/HA。

## v0.5.0 · MCP 跨端兼容与设备验收

MCP 已连接不代表所有电器都可用：需要分别确认 **客户端 → MCP 服务 → 米家后端 → 设备能力** 四层。

- 🔌 **连接检查 + stdio 桥**：`mcp_client.py check` 验证 HTTPS、Bearer 权限、旧版 MCP 握手、工具与网关只读角色。可选 `--device` 单独检查真实已登记 ID。支持仅接受 stdio 的本地 MCP 客户端通过只读桥访问路由器，禁止转发写命令、跳转、登录和原始 RPC。
- 🧩 **逐设备兼容性**：`get_device_compatibility` 区分状态已报告/不可用/未知、后端限制、检测到的能力、由当前角色允许且当前状态支持的操作；检测能力不等于已授权。
- ⚠️ **慢设备分批**：一次请求最多 3 个 HA 设备、1 个 LAN 设备、2 个社区云设备（demo 最多 10）；必须跟随 `next_offset`，面板支持实际页大小，不漏标的。单设备仍可能超时，未知/不可用绝不是关闭。
- 🛑 **MIoT 防重发**：将 python-miio 命令重试设为 0；发现握手仍可能重复，但不自动重发设备读写命令。HA 风速须同时具备明确的速度特性与有效百分比，制冷温度拒绝非法范围。
- ✅ Python MCP SDK 的原生 Streamable HTTP 与 stdio→实际本地 HTTP 两条路径均进行测试，使用模拟设备/模拟 HA REST，不代表 Muse、真实 OpenWrt 或实际米家账号已通过验收。

### 🔗 客户端接入与检查

| 客户端类型 | 建议接入 | 验收边界 |
|---|---|---|
| 支持 Streamable HTTP + 自定义 Bearer 的本地 AI 客户端（Mac/Windows/手机） | 私有 Tailnet HTTPS 地址，read.token | Python MCP SDK 已实测；各产品实际版本、网络、凭据功能需现场验证 |
| 仅支持 stdio 的 Linux/macOS/Windows 本地 MCP 客户端 | 运行下面的 `mcp_client.py stdio` | Python MCP SDK stdio→HTTP 已实测，只读 |
| Muse 等云端 SaaS | 仅当运行位置能访问该私网且支持同一传输时才可用 | 以实际运行环境的私网连通性和工具权限核验为准，不公开家庭接口来解决连通性 |
| 仅 OAuth 或旧 SSE 的客户端 | 暂不兼容；选择支持现有传输的受信客户端 | 本项目没有实现 OAuth 授权服务器、旧 SSE 或 2026-07-28 新版协议 |

在受信客户端本地保存独立 read.token（POSIX 文件 0600；Windows 检查 DACL），不把 token 当成命令参数、不用 control.token；将示例地址替换为已获许可的私有 HTTPS 域名。

```sh
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token --device living_room_light
```

仅支持 stdio 的本地 MCP 客户端可参考此配置（客户端字段需核对其版本），Python 与脚本均使用真实绝对路径：
```json
{
  "mcpServers": {
    "mhomebento-read": {
      "command": "/usr/bin/python3",
      "args": ["/path/to/mcp_client.py", "stdio", "--url", "https://router.example.invalid/mcp", "--token-file", "/path/to/read.token"]
    }
  }
}
```

桥接程序始终只读，不传递预览场景、写操作等请求；拒绝 control.token、非环回明文 HTTP 与跳转。Windows v0.8 通过原生 ACL 支持相同的凭证验证；优先原生 HTTP 或已测试的本地只读桥。连接检查成功仅证明 MCP 路径，不证明所有电器可控制。先查兼容性，再由所有者按实际设备核验、单项授权。

### 🏡 设备类型与协议兼容矩阵

| 家电/协议 | 推荐后端 | 当前能力 |
|---|---|---|
| 普通 Wi-Fi/网线灯、风扇、净化器 | HA；支持已核实 MIoT 的灯/风扇可 LAN | 开关；仅型号与实时能力证实才允许亮度、色温、风速 |
| 空调 | HA | 读取；仅已处于制冷模式、明确摄氏度范围的温度调整，不启动、不改模式 |
| 扫地机 | HA | 已支持并逐项授权的开始、暂停、回充；不提供地图/分区、远程任意动作 |
| 温湿度、人体感应等传感器 | HA/社区云（只读，视型号） | 状态/支持的指标；不用于安全告警或自动动作 |
| 窗帘、加湿器、媒体设备 | HA/社区云 | 只读，不控制机械移动、电源或任意服务 |
| Zigbee/BLE Mesh 子设备、Matter | 由兼容网关及 HA 集成提供实体 | 不直接连接路由器 IP；仅已登记且真实集成可用的安全类型，不保证米家 App 全功能 |
| 纯蓝牙、红外遥控、虚拟设备 | 需要其他合法兼容集成 | 小米官方 Xiaomi Home 集成说明当前不支持这些类别；本项目不猜测指令 |
| 门锁、摄像头、报警器、热水器、通用插座及危险负载 | 不开放 | 不允许伪装成普通灯具或风扇 |

参考 [小米官方 Xiaomi Home 集成（中文）](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/doc/README_zh.md)（其 LAN 直连只适用于同网段 IP 设备；中枢和云依赖按型号而异）、[MCP 标准传输](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)。设备连接失败时，先用米家 App/HA 核验设备是否在线，再检查区域、家庭、网关、实体、实际型号与属性；不自动尝试控制、不绕过授权。

## v0.4.0 · 设备管理与可维护部署
- 🧩 本地设备管理：按精确 ID 修改名称和房间、撤销已授权操作、移除设备，全部生成独立预览；拒绝覆盖原配置、禁止扩大权限，场景引用冲突必须先审核。
- 📡 有界只读诊断：`probe` 按房间、类型和分页读取已登记设备，分别统计已报告、不可用、未知；不会打印 token 或后端真实地址，不发送控制命令。
- 🖥️ 面板新增网关版本/后端查询、设备类型过滤、双向分页及当前页回执统计；读取失败/退出/切换令牌时清理旧状态，避免把缓存当实时数据。
- 📦 新版本代码可单独暂存到新目录，不复制凭据、不覆盖配置、不重启已有服务；旧版本仍可作为回退。

### 🛠️ 本地维护示例（只读或预览）

```sh
python3 mhomebento.py version
python3 mhomebento.py probe --config ./config/config.json --kind light --limit 5
python3 mhomebento.py device-preview --config ./config/config.json --device living_room_light --name 书桌灯 --room 书房 --revoke brightness --output ./config/edit-preview.json
python3 mhomebento.py check --config ./config/edit-preview.json
```

`--device` 必须是已登记 ID；可用 `--remove` 生成移除预览。若灯具被固定场景引用，撤销该操作或移除会失败，先人工审核场景。预览文件保存在原配置同目录且仅服务用户可读；不自动应用，所有者确认、备份配置并停止服务后可手工替换。检查通过仅代表配置合法，不代表已连接电器。诊断按后端限制每页 1–10 台，逐设备查询，慢速后端请减小分页；需要后续页时使用返回的 `next_offset`。不把状态回执当成真实在线率。

### 📦 无覆盖升级路径

从经过审核的新版本源码目录运行（示例旧版路径 `/opt/mhomebento`，新目录必须不存在）：

```sh
sh install.sh --prefix /opt/mhomebento-0.4.0 --code-only
sh install.sh --prefix /opt/mhomebento-0.4.0 --code-only --apply
python3 /opt/mhomebento-0.4.0/mhomebento.py check --config /opt/mhomebento/config/config.json
```

代码暂存不会复制 token、修改旧配置或切换服务。以原服务用户执行检查，先备份配置（私密本地存放）、用 demo 验证，再由所有者在维护窗口停止旧服务并修改启动路径；配置路径仍指向原目录。真实设备先只读验收。回退时停止新服务，将启动路径恢复为旧代码，使用兼容的备份配置；不会自动重启或回滚路由器。

## v0.3.0 新增
- 可选社区云端独立适配器：无需 HA，利用所有者单独安装并授权的 mijia-mcp 0.1.0；严格只读、精确家庭/DID/型号、排除共享设备，过滤返回的私密字段；授权由上游本机客户端处理。
- 🏠 Web 家庭面板：本地 /dashboard、房间筛选、分页设备卡、状态及场景目录、退出清空令牌；不提供 Web 写操作，不存储令牌，不加载外部脚本。
- 🧪 GitHub CI、完整中英文说明、安全边界、发布记录；没有真实账号、凭据或现场设备参与测试。

## v0.2.0 功能
- 米家专属设备导入：从已有 HA Xiaomi Home 获取实体与实际房间，生成只读候选；本地 import-preview 生成新配置供审核，保留原权限和场景、不覆盖配置。
- 精确房间/名称搜寻，重复名称返回全部候选，能力查询区分检测到的能力、所有者允许的操作、当前可执行操作。
- 色温（Kelvin）、亮度、风速范围与状态验证；HA 扫地机器人开始/暂停/回充，仅 feature flags 和当前状态支持且所有者逐项授权时可用。
- MIoT 规格助手可查询官方公开规格或读取本地 JSON，列出 SIID/PIID、读写权限、范围、步长，唯一匹配才生成候选；不自动写入设备。
- 安全场景：仅所有者预先配置的普通灯/风扇固定动作；预览、60 秒单次执行票据、全量预检、每设备再次验证，异常即中止，不自动回滚/重试。
- 轻量安装脚本：默认预览，显式 --apply 才安装至新目录，默认只读模拟模式，不改系统和网络。

## 🚀 先本地验证（不会控制电器）

要求 Python 3.10+。可先运行 `sh install.sh --prefix /opt/mhomebento` 预览，确认没有目录冲突、具备依赖与空间后加 `--apply`；不会自动安装软件包或启动服务，已有目录一律拒绝覆盖。检查路由器内存与存储空间。OpenWrt 不同架构/版本的 Python 包拆分不同，先运行只读 `sh doctor.sh`。若缺 Python，审核本机软件源和可用空间后选择 `apk add python3 ca-bundle` 或旧版 `opkg install python3 ca-bundle`；不要在空间不足的路由器上强装。安装与部署由用户确认，脚本不自动改路由器。

```sh
python3 mhomebento.py init --dir ./config
python3 mhomebento.py check --config ./config/config.json
python3 mhomebento.py serve --config ./config/config.json
```

另一个终端验证，只有模拟查询。不要把 token 输出给聊天或提交到 Git：

```sh
TOKEN="$(cat ./config/read.token)"
curl -fsS http://127.0.0.1:9271/mcp \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}'
unset TOKEN
```

## 🔗 接入真实米家（需要所有者授权）

### A. 官方米家集成（优先）
在已有 Home Assistant 中安装 Xiaomi Home 集成，按官方流程授权米家账号，选择正确地区和家庭。查看实际 entity ID，创建专用 HA 用户及长效访问 token（不要使用管理员账号，按可用权限最小化）。HA token 本身可能具有比网关白名单更广的权限，应只保存在服务用户可读的 token 文件里；网关绝不会转发该 token。
先备份 demo 配置，参考 `examples/ha.json` 修改 `config/config.json`，把自己的 HA token 安全存入 `config/ha.token`（文件权限 0600、归服务用户所有）。远程 HA 必须使用有可信证书的 HTTPS；同主机 loopback HTTP 才允许。默认禁用写操作。
运行以下命令，将官方米家集成实体和 HA 房间整理为只读候选目录，然后生成新配置预览。仅查询官方 Xiaomi Home 集成；v0.6 已禁用 `--all-integrations`，不会纳入其他 HA 集成或猜房间。现有配置、设备授权和场景不会被覆盖，新设备 allowed_ops 始终为空，必须本地审核后才纳入、逐项授权。
 
```sh
python3 mhomebento.py discover --config ./config/config.json > ./config/directory.json
# 选定设备（可以重复 --entity）；--all 明确将全部安全域候选标记为只读加入预览
python3 mhomebento.py import-preview --config ./config/config.json --directory ./config/directory.json --entity light.example --output ./config/proposed.json
```
 
预览文件需和原配置同目录；手动审核与备份后才能替换原配置。发现目录会包含 HA 的设备注册表 ID（[device_id 文档](https://www.home-assistant.io/template-functions/device_id/)），新设备预览保存为 `ha_device_id`。原有未绑定的配置仍可在官方集成归属验证后读状态，但不会执行控制。若需要恢复原有已授权操作，请在本地审核发现目录中同一 entity_id 与真实电器身份，填入对应 `ha_device_id`，不要复制示例 ID；运行 check 并先只读验收。已登记身份变化时必须重新审核，禁止自动改绑定。每次单设备读取或分页快照均刷新官方集成归属，单页内短时复用；每次写入前再强制刷新并匹配设备 ID。目录/预览含家庭名称和实体 ID，不要上传公共仓库。
支持白名单灯具和风扇的开关、亮度/风速、色温（设备状态必须证明支持），可选已处于制冷模式的空调 18–28°C 温度调整（设备明确报告摄氏温标才启用；不启动/改变模式）；传感器、窗帘、加湿器、媒体设备仅支持状态查询；扫地机器人开始、暂停、回充均需逐项授权且 HA 明确支持对应动作/当前状态，不能偷偷自动清扫。HA 状态回执并非独立物理确认。

<details>
<summary>历史实验适配器（不再是正式路线，需明确启用）</summary>

### B. 不装 HA 的局域网直连（历史实验）

旧配置必须经所有者确认加入 `"experimental_mi_home": true` 才能启动；不能作为官方接口宣称。
使用兼容路由器的、单独安装的 `python-miio==0.5.12`（参考 requirements-miot.txt）（需验证依赖、架构和资源；小内存/MIPS 可改用 HA 后端）。仅配置本人设备、实际 RFC1918 IP、确切型号、手动核验的 MIoT 电源属性 SIID/PIID，以及通过合法方式获得的 32 位十六进制设备 token 本地文件（0600）。参考 `examples/miot-lan.json`；占位属性 [0,0] 会被拒绝，不能猜属性或把通用插座当灯。此版允许已核实普通灯/风扇开关，及已开机状态下的明确映射属性（亮度百分比、色温 Kelvin、风速百分比）；必须现场读取验证，不能盲填 SIID/PIID。尚无独立云端自动发现/扫码登录，不支持蓝牙、Zigbee 网关子设备直连。先读后验证实际状态和型号，再考虑允许写入。无自动试错控制。

MIoT 规格查询例（公共型号，不涉及私人设备）：
```sh
python3 miot_spec.py --urn urn:miot-spec-v2:device:light:0000A001:xiaomi-lamp30:1
# 或已经保存的官方规格
python3 miot_spec.py --file /path/to/spec.json
```
返回属性、读写标记、范围和唯一匹配候选（不自动开通控制）。`miot_properties` 只允许经过所有者核验的 SIID/PIID 和原生百分比/Kelvin范围；参考 `examples/miot-lan.json`，其中无真实地址、型号或 token。

### C. 米家云端独立接入（历史实验，只读）

同样需明确 `experimental_mi_home: true`。

适合没有 HA、又需要通过米家云读取设备的场景。它使用社区、非官方 [mijia-mcp 0.1.0](https://github.com/hurole/mijia-mcp) 的公开 MCP 接口，云接口/风控变化可能导致不可用；用户名、密码、二维码、认证凭证始终留在上游客户端。路由器内存或架构不足时建议将独立适配器运行在家中受信主机，而非强装。
 
1. 所有者独立安装固定版本的社区服务（Python 3.11+，先核对上游与依赖）及 `requirements-cloud.txt` 的客户端库。按照上游 README 在自己受信的本地 MCP 客户端完成扫码授权，选择正确地区/家庭。不在远程 AI 聊天粘贴 token 或二维码，不开放上游 MCP 公网地址。
2. 准备专用私有状态目录（0700），上游 config TOML 与已授权 auth 文件（0600，服务用户所有）。参考 `examples/mijia-readonly.toml`：control.enabled、allow_dangerous、allow_scenes 三项 **均设为 false**。用户本地授权生成 auth 文件后才可以进入下一步。
3. 使用 `examples/mijia-cloud.json`：填写 exact cloud_home、已安装 executable 的绝对路径及私有文件路径。allow_writes 必须为 false；config check 不启动上游进程、不访问账号。
4. `discover --config ...` 在本地列已选择家庭的候选；`import-preview --config ... --directory ... --all --output ...` 生成新配置预览，所有新增设备始终只读。仅精确 DID、型号、家庭、类型吻合且非共享设备才可读。不会把上游原始响应、私密身份或凭据发给 AI。不可写，即使客户端尝试直接调用控制。
5. 独立官方 OAuth（无需 HA 或社区依赖）尚未完成/验证；不冒充其他官方客户端、不反向提取账号凭据。建议优先使用 HA 官方米家集成。
 
</details>

## 🖥️ Web 家庭面板（只读）
 
Demo 初始化后启动服务，访问 `http://127.0.0.1:9271/dashboard`，本地输入 read.token。实际后端需所有者将 dashboard_enabled 设为 true 并填入明确的 allowed_hosts 和 allowed_origins（例如已授权的私有 HTTPS origin）。没有公网访问、无外部 JS、令牌只存在页面内存；退出清空状态。页面不执行家电操作，状态来自 MCP 只读工具，刷新由用户触发。
 
## 🔐 连接 Muse 和其他 AI

服务固定监听 127.0.0.1，提供 /mcp 与可选的 /dashboard。只用授权私有 Tailnet；**不要使用 Funnel、公网映射或放开 WAN 防火墙。** 在确认现有路由器 Serve/HTTPS 配置、不与其他服务冲突后，按 [Tailscale Serve 官方说明](https://tailscale.com/docs/features/tailscale-serve) 配置独立的私有 HTTPS 代理指向 127.0.0.1:9271。把实际代理转发的 Host（精确域名及端口，如需要）加入配置 allowed_hosts；默认拒绝浏览器 Origin，确有需求时精确允许可信来源。保持 Tailnet grants 最小化，仅许可负责控制的客户端。不要覆盖已有 Serve 配置。
MCP 客户端需要能访问私网 HTTPS 且支持 Streamable HTTP + Bearer token。Muse 若运行于不在 Tailnet 的 SaaS 云中，不能直接访问私人 .ts.net 域名，应选受信本地客户端/官方连接能力，不能为此暴露家电接口到公网。
示例配置（不同客户端字段名可能不同，务必使用其凭据存储）：
```json
{
  "mcpServers": {
    "mhomebento": {
      "url": "https://your-router.your-tailnet.ts.net/mcp",
      "headers": {"Authorization": "Bearer <在客户端安全存储中配置 read.token>"}
    }
  }
}
```

- 默认用 read.token：只展示 get_gateway_info / get_device_compatibility / list_devices / list_rooms / get_device_state / get_device_capabilities / get_home_snapshot / find_devices / list_scenes / preview_scene；全屋状态分页、按房间与设备类型筛选，仅返回白名单设备。HA 本地候选发现不对 MCP 客户端开放。
- 需要操作时由所有者亲自在 config.json 设 allow_writes = true，逐项 allowed_ops 并重启；只将独立 control.token 发给可信客户端的安全凭据字段。明确用户意图后才可操作。撤销授权：关闭 allow_writes、重启并轮换控制 token；不需要给 AI 小米密码、HA token、设备 token。
- 不开放门锁、摄像头、报警器、加热器、通用插座、电源总闸、原始 RPC、任意命令、HA 任意原生场景/脚本或网络控制。不要在设备白名单伪装高风险电器。控制有 3 秒冷却、严格类型和范围、操作记录、读回校验；回执不确定时不自动重试。程序不会监听聊天或主动启动任何电器。
- 作为小型原型，它不支持 OAuth、旧 SSE、2026-07-28 的新版无初始化协议或任意网络访问；仅已测试的 MCP Streamable HTTP 旧版握手与工具协议。无生产渗透测试；不要用于安全关键装置。低风险控制仍需本人确认授权和用途。

## 🧪 Muse + Tailscale 私网接入验收

家中代理服务仅绑定环回；路由器使用 **Tailscale Serve 私有 HTTPS**（核对现有 Serve 配置、HTTPS 与精确 Host allowlist 后由所有者配置），让 Tailnet 已授权设备访问 `https://<router>.<tailnet>.ts.net/mcp`。不使用公网 Funnel、不修改路由或防火墙、不把家电管理权限开放给不需要的 Tailnet 节点。参考 [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) 和 [Meta Muse Code MCP 配置](https://dev.meta.ai/docs/muse-code/extending)。

Muse Code 运行在已入 Tailnet 的电脑时可以使用 [配置示例](examples/muse-code.json)：替换实际私网域名，凭证通过客户端安全环境变量/凭据管理提供，先用 read.token。不要把真实 token 写入配置示例或聊天。原生 Muse 手机/Web 的 Custom Connector 由 [Meta 的安全凭证存储](https://www.meta.com/help/superintelligence/1687253048996149/) 管理，但 **手机加入 Tailnet 不代表 Muse 云端 VM 已加入**。只在官方允许且实际运行环境能访问私网的前提下配置；不公开接口作为 workaround。

从实际 AI 运行主机（不是仅在路由器自身）确认私网 DNS、HTTPS、MCP 握手和工具角色：

```sh
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/read.token
# 所有者逐项授权后，在受信主机用独立控制令牌检查工具目录与指定真实设备能力；不会发送写操作
python3 mcp_client.py check --url https://router.example.invalid/mcp --token-file /path/to/control.token --expect-control --device living_room_light
```

`--expect-control` 仅用于 check，验证 control 角色、公布的 set_device/run_scene 以及当前设备允许的操作，不触发电器。stdio 桥仍只读且拒绝控制令牌。Muse Code 可运行 `/mcp` 查看连接的工具；消费者 Muse 可请求创建自定义连接器并使用其安全凭证提示，先验证列表和状态。保留客户端的确认与权限控制；测试写操作应先用 demo，再由所有者本人选定低风险电器确认一次控制和回执。所有已支持且已授权的动作通过同一 MCP 暴露；摄像头、门锁、危险负载和未知/未授权能力不会开放。公开连接器审核不是当前项目目标。

真实 MCP SDK 在模拟设备上逐项验证灯具开关/亮度/色温、风扇开关/风速、制冷温度、扫地机开始/暂停/回充，以及固定场景与单次票据、只读凭证拒绝直接写入。**不代表真实 Muse、Tailnet 路由、米家账号或所有实际型号已经验证。**

## 🎬 安全场景

`examples/scenes.json` 展示固定动作列表，仅普通灯/风扇，每个设备一个动作、最多五个设备。将对应场景配置本地加入 config.json 并确保每项设备动作已获授权。
1. `list_scenes` 查场景。
2. `preview_scene` 显示动作；控制 token 才可获得 60 秒单次 preview ID。预览不是用户同意。
3. 用户明确要求执行时，控制客户端调用 `run_scene`。全体设备预检后逐项执行、读取回执；失败即停，明确显示未执行数，绝不自动回滚或重试。场景不支持门锁、摄像头、通用电源、任意 HA 物理联动、扫地机等其他设备；无自动化后台触发。

## 🧩 OpenWrt 服务化

`examples/mhomebento.procd` 只提供模板，未安装。先完成只读验收；确认 /opt 空间，已有专用低权限 mhomebento 用户及相应最小文件权限，按实际路径修改模板，再由所有者安装/启用 service。保留停止/删除服务和撤销凭证的方法。没有自动修改你的 WAN、ACL、路由、DNS 或 Tailscale。

## ✅ 测试

源码仓库内运行 `python3 run_tests.py`（SDK 集成测试需 `mcp` + `httpx`；路由器运行时无这些依赖）。
CI 覆盖 Python 3.11/3.12、Linux、macOS、Windows、BusyBox 安装、双源码包、Docker 和 HA Lite。真实 MCP SDK 与模拟设备验证握手、授权、分页、回执及安全控制；固定版本独立社区 provider 的无账号工具握手亦纳入验证。真实物理设备与 OpenWrt 硬件须另行验收；以 [实时 CI](https://github.com/BuBuXSY/MHomeBento/actions) 为准，不把测试数或模拟数据等同于实际兼容范围。

## 🗺️ 功能演进路线（目标为米家终端与 MCP，不做通用家居平台）
 
- 0.1 ✅ 网关、三后端、设备/房间目录、分页状态与属性、HA本地发现、普通灯/风扇/已制冷空调的受控操作。
- 0.2 ✅ HA 米家实体与房间导入预览、官方 MIoT 规格检查、实时能力/范围验证、色温、扫地机控制、灯/风扇固定场景、预览安装。独立 MIoT 云端 OAuth、房间云同步仍需后续开发和授权。
- 0.3 ✅ 社区云端独立只读接入、私有网页面板、GitHub CI、文档安全治理。
- 0.4 ✅ 本地管理预览、分类型与分页诊断、面板回执、无覆盖代码升级；仍需官方独立 OAuth、真实米家账号及现场设备验证。
- 0.5 ✅ 只读 MCP stdio/HTTP 桥与连接检查、逐设备兼容性、慢后端分页、MIoT 禁止命令自动重发。
- 后续 ⚙️ 扩展扫地机分区/吸力、窗帘、空气净化器、加湿器等型号，所有移动部件及设备能力分别做风险与真实验收；仅允许所有者审核过的安全场景、预览、审计与状态核验。
- 0.6 ✅ 米家终端、官方 Xiaomi Home 实体归属与设备绑定核验、用户在终端手动确认控制；历史实验后端显式开启。
- 0.7 ✅ 认证目录检查、官方设备型号与固件档案、房间分页回执、按需内存历史和控制记录。
- 0.8 ✅ 独立限权客户端凭证/有效期、绑定客户端的批量预览、Windows 原生 NTFS 凭证 ACL 与安装脚本，多平台 CI。
- 后续 🔔 事件订阅、离线提醒、历史记录、设备状态变化、授权撤销与配置备份；自动化默认只读，不让 AI 自行建立持续控制规则。
- 0.6 📦 OpenWrt 专用包、跨架构 CI、资源限制、非管理员运行、可选 Web 配置向导。官方不开放或涉及隐私/安全的能力（监控视频、门锁等）不承诺替代米家 App。

Refs: [MCP transport spec](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [HA REST API](https://developers.home-assistant.io/docs/api/rest/), [Official Xiaomi Home integration](https://github.com/XiaoMi/ha_xiaomi_home).

## English quick start

MHomeBento is an experimental, loopback-only MCP home gateway. It runs on Python 3.10+ (no third-party runtime libraries for demo or HA). Initialize with `python3 mhomebento.py init --dir config`, run `check`, then `serve --config config/config.json`. Use the generated read token for a private Streamable HTTP endpoint. Remote access requires a trusted HTTPS reverse proxy such as private Tailscale Serve and exact host validation. Real HA/Xiaomi Home or optional native LAN MIoT devices must be explicitly enrolled by their owner. Writes are off by default, with separate credentials and per-device operation allowlists. This is a prototype; not suitable for security-critical equipment.


**许可证：** MHomeBento 原创代码采用 MIT；python-miio、社区 mijia-mcp 等另外安装的独立依赖保留各自许可证。

🐾 **联调诊断：** 第二家庭可用向导 `--port 9272` 自动生成本地 Host/Origin；`coverage` 按未支持类别/型号计数，`audit` 输出只读状态原因。详见 [社区云接入](COMMUNITY_CLOUD.md)。

⚙️ [原生自启模板](STARTUP.md)：macOS、Linux、Windows 用户级配置，所有者审阅后手动启用，不提升权限、不自动启动。OpenWrt 保持非特权前台运行。

- 📊 独立社区目录新增只读开关/插座、夜灯、人体/门磁传感器、电视候选；`audit` 提供阶段耗时与合法部分回执诊断，实际设备仍需核验。详见 [社区接入](COMMUNITY_CLOUD.md)。

🧪 独立米家社区版增量：多路开关按公开规格逐通道只读、夜灯电量/照度、`audit --values` 本地核对实际回执、owner 专用 `audit --batch` 双设备会话优化。详见 [社区接入指南](COMMUNITY_CLOUD.md#逐通道开关与批量诊断增量验收)，仍不开放云控制，实际提速与物理状态须现场验证。

更多真实回执诊断、批量计时覆盖与安全重启说明见 [独立米家接入](COMMUNITY_CLOUD.md#增量验收与故障定位--incremental-verification) 和 [原生自启](STARTUP.md#安全重启--safe-restart)。
