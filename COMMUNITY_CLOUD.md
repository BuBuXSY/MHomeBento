# 🏠 Independent community Mi Home provider (experimental, read-only)

This optional, no-Home-Assistant mode uses the separately installed community program
[Do1e/mijia-api](https://github.com/Do1e/mijia-api), pinned to
[mijiaAPI 5.0.0](https://pypi.org/project/mijiaAPI/5.0.0/).
Its upstream license is GPL-3.0-or-later. MHomeBento does not bundle, import,
redistribute or modify that program or its SDK; it calls four documented MCP tools
through a fixed local stdio process. This is not Xiaomi's official third-party
authorization API, and personal use/noncommercial use is not a guarantee of
permission, compatibility or account safety. Review upstream terms before choosing
this experimental path.

## 🔐 Authentication and configuration

Install the upstream provider separately in a dedicated virtual environment on
your own device. The upstream package's own instructions explain QR sign-in:
[documentation](https://mijia-api.do1e.com/) / [repository README](https://github.com/Do1e/mijia-api/blob/main/README.md).

From a private owner terminal, using the independently installed version:

```sh
python3 -m venv ~/.local/mijia-provider
~/.local/mijia-provider/bin/pip install 'mijiaAPI[mcp]==5.0.0'
umask 077
mkdir -m 700 ~/.config/mhomebento-community
~/.local/mijia-provider/bin/mijiaAPI login -p ~/.config/mhomebento-community/auth.json
chmod 600 ~/.config/mhomebento-community/auth.json
```

Run the login command yourself only; MHomeBento will not initiate authentication,
retrieve QR codes, collect your Xiaomi password, or parse credentials. If auth
expires, reauthenticate locally via the provider's own command. The upstream
provider performs its own credential refresh when called; the gateway cannot
guarantee the upstream account protocol, settings or services remain available.
On Windows use the virtual environment's `Scripts\mijiaAPI.exe` and an
owner-only local NTFS directory/ACL. Never use a public network share.

### 🧪 Two isolated Python environments / 两套独立环境

The provider and gateway are different processes. **Do not run the gateway using
the provider's Python.** Its resolved MCP SDK can be incompatible with the
gateway's pinned SDK even when provider sign-in itself succeeds. System Python
without the optional SDK is also unsuitable.

From the MHomeBento source directory, create a dedicated gateway environment:

```sh
python3 -m venv "$HOME/.local/mhomebento-gateway-venv"
GATEWAY_PY="$HOME/.local/mhomebento-gateway-venv/bin/python"
"$GATEWAY_PY" -m pip install -r requirements-community.txt
```

Windows PowerShell (from the source directory):

```powershell
python -m venv "$HOME\.local\mhomebento-gateway-venv"
$GatewayPy = "$HOME\.local\mhomebento-gateway-venv\Scripts\python.exe"
& $GatewayPy -m pip install -r requirements-community.txt
```

Use the exact gateway Python for setup, `check`, `serve`, `probe`,
`discover`, and the native startup plan. The provider executable must remain in
its own separate environment; never downgrade its dependencies to match the
gateway. The gateway pins MCP 1.29.0. `check` and `serve` reject missing or
incompatible local SDKs before opening a listener or attempting provider reads;
a successful check is not proof of cloud authorization.

**If a read-only sweep shows all devices unavailable**, first verify the local
environment and the categorized diagnostics. A fast whole-chunk failure is not
evidence the owner must scan a QR code again, nor that every appliance is offline.
Only `directory_reported_offline` is an explicit upstream-directory offline
observation. Transaction failures expose a bounded sanitized category without
paths, raw responses, tokens or guessed expiry; the singleton uses the same
diagnostic contract as a two-device chunk. Run a single existing authorized
read as a probe before a bounded sweep. No automatic retries or sign-in.

中文：网关与社区上游各自使用独立 venv；网关固定安装
`requirements-community.txt`，上游依赖不降级、不混用。缺包或不兼容时
启动即失败，不会开监听后把所有家电误报为离线。启动成功仍需授权只读探针；
批量失败的脱敏分类与属性回执分开统计，不能据此判断账号过期。自启模板须使用
相同虚拟环境，见 [STARTUP](STARTUP.md)。

### ✨ Guided setup / 扫码后的交互式向导

First sign in yourself using the independently installed provider's QR command
above. After installing `requirements-community.txt`, the following command
replaces separate home-list, config-prepare, discovery and import-preview steps.

```sh
EXE="$HOME/.local/mijia-provider/bin/mijiaAPI"
STATE="$(cd "$HOME/.config/mhomebento-community" && pwd -P)"
DEST="$(cd "$HOME" && pwd -P)/mhomebento-community-gateway"
"$GATEWAY_PY" community_setup.py wizard --executable "$EXE" --state-dir "$STATE" --dir "$DEST"
"$GATEWAY_PY" mhomebento.py check --config "$DEST/config.json"
"$GATEWAY_PY" mhomebento.py serve --config "$DEST/config.json"
# In another terminal, set GATEWAY_PY to the same absolute interpreter again:
"$GATEWAY_PY" mhome.py --token-file "$DEST/read.token" --json audit --limit 5
```

On Windows, use an absolute path to the provider venv's `Scripts\mijiaAPI.exe`,
its existing owner-only state directory, and a new local absolute configuration
directory. Run `& $GatewayPy -X utf8 community_setup.py wizard ...` from an
interactive PowerShell terminal. OpenWrt users need Python and the optional
SDK installed; actual router resource usage and device authorization still
require onsite verification.

向导先由使用者明确确认读取家庭，再通过编号选定一个家庭、查看覆盖统计、
按编号选择设备（或明确输入 ALL），最后输入 YES 创建新私有配置。
重复名称不会自动匹配，保存前重新核对选中设备的精确身份与型号，
目录改变则拒绝。一个家庭一个配置；若有两家，请分别运行，并在手动启动
不同网关时使用不同环回端口和各自私有凭证，按 [README](README.md)
配置精确允许的 Host/Origin；不自动合并家庭或创建公网监听。
本向导必须在现场交互终端运行，不接受管道或 AI 自动确认。
不会主动登录、读取凭据内容、启动网关、修改家电、打开控制权限或覆盖
已有配置。若中断导致新目录部分创建，请检查后选择另一新目录，不自动删除。
仅本地显示家庭/设备名称（防终端控制符），不会输出原始账号或设备 ID。
以下为详细的分步方式，仍然可用。

### 📲 MHomeBento owner setup / 本机扫码后配置

After upstream QR login, install the optional local MCP client dependency in the Python environment used by MHomeBento. The upstream provider remains in a **separate** virtual environment.

```sh
EXE="$HOME/.local/mijia-provider/bin/mijiaAPI"
STATE="$(cd "$HOME/.config/mhomebento-community" && pwd -P)"
DEST="$(cd "$HOME" && pwd -P)/mhomebento-community-gateway"
# Owner explicitly authorizes this private home-catalog read:
"$GATEWAY_PY" community_setup.py homes --executable "$EXE" --state-dir "$STATE" --confirm-owner
# Replace the placeholder with the selected exact home ID. Neither command logs in or reads devices:
"$GATEWAY_PY" community_setup.py prepare --dir "$DEST" --executable "$EXE" --state-dir "$STATE" --home-id OWNER_SELECTED_HOME_ID
"$GATEWAY_PY" community_setup.py prepare --dir "$DEST" --executable "$EXE" --state-dir "$STATE" --home-id OWNER_SELECTED_HOME_ID --apply
"$GATEWAY_PY" mhomebento.py check --config "$DEST/config.json"
# Owner-only read; saves exact supported candidates to a new private file:
"$GATEWAY_PY" mhomebento.py discover --config "$DEST/config.json" --output "$DEST/directory.json"
# Review directory locally, select exact community_did values (or explicitly all supported in this selected home):
"$GATEWAY_PY" mhomebento.py import-preview --config "$DEST/config.json" --directory "$DEST/directory.json" --output "$DEST/enrolled.json" --all
"$GATEWAY_PY" mhomebento.py check --config "$DEST/enrolled.json"
"$GATEWAY_PY" mhomebento.py serve --config "$DEST/enrolled.json"
# In a second terminal, set GATEWAY_PY to the same absolute interpreter again:
"$GATEWAY_PY" mhome.py --token-file "$DEST/read.token" menu
"$GATEWAY_PY" mhome.py --token-file "$DEST/read.token" overview --limit 5
```

使用者在自己的终端运行上游 QR 登录、列出家庭，选定一个准确家庭 ID；后续仅查询支持类别的设备并生成私有登记预览。原配置与运行服务不会被替换。Windows 使用 `& $GatewayPy -X utf8` 与本地私有 NTFS 目录，路径应换成绝对路径；不可从网络共享挂载。此流程原生版不需要 HA 或 Docker，容器镜像仍不捆绑第三方 provider。经设备所有者真实环境只读扫描验收，但未完成米家 App 对账、全部设备功能及物理控制验证。当上游登录失效时由使用者自行重新登录，MHomeBento 不代办扫码、不截获会话。

The upstream catalog may contain shared devices and MHomeBento must not infer ownership. Review the chosen home's directory privately; do not expose raw device IDs or account records to public logs.

The state directory contains `auth.json`. The gateway checks private filesystem
permissions and rejects unauthenticated setup instead of starting an interactive
login. Keep the credential path outside repository, logs, backups shared with
others, and public endpoints. Use separate per-client MHomeBento tokens; never
give the provider login session to Muse or another MCP client.

## 🧰 Supported and unsupported

The provider contract exposes exact home-ID catalog filtering, device ID/model/spec
identity, and exact property names. This bridge discovers only recognized device
categories, revalidates every read against the selected home and device identity,
and validates exact spec identity and unambiguous read-capable property descriptors before returning a bounded set of typed state metrics. Because version 5.0.0 omits unit metadata, numeric values without verified units/ranges are not exposed; ambiguous or unavailable status is reported as unknown. Missing or failed properties
are not a device state confirmation; unfamiliar devices are omitted rather than
classified by a guess. Raw provider data and auth error text are not forwarded.

| Capability | Bridge behavior |
| --- | --- |
| Home-scoped supported-device catalog and rooms | Read-only, owner chooses exact home ID |
| Device model/type | Exact MIoT spec identity |
| Power state and selected benign numeric metrics | On explicitly recognized types and supported properties |
| Scenes, arbitrary actions, speaker commands and login | Not forwarded |
| Device controls | Disabled, even with a control token |
| Locks, cameras and other unknown categories | Not enrolled |
| Xiaomi official independent authorization | Not claimed |

**Why no remote writes?** Version 5.0.0's `list_devices(home_id)` combines owned
and shared devices without proving ownership. Its specification summary flattens
property names and does not identify the original service by type. The setter also
returns a descriptive success string even when an upstream gateway merely accepts
a command without verifying the physical result. Thus a write cannot yet meet
the exact-owned-device, unique-service, verified-result requirement. This bridge
never calls the setter, even if a remote client requests it.

## 🧪 Verification

`python -m unittest test_community_backend -v` exercises synthetic catalogs,
duplicate identities, exact read verification, failed/offline states, payload
decoding and denial of auth, scene and write tools. The independently installed 5.0.0 wheel was also started in a disposable empty owner directory: actual stdio initialize/list_tools succeeded with 14 tool schemas, no login tool called, and no auth.json created. These tests do not represent live Xiaomi account or appliance validation. Provider compatibility must be
retested when updating the pin; optional community integrations must fail closed
rather than auto-upgrade or silently switch provider.

## 🔬 Exact-property cloud control research (not production MCP)

An independently licensed GPL-compatible [one-shot research worker](experiments/community-power-worker/README.md) is kept under experiments. It tests the documented raw DID/SIID/PIID property API with exact owner UID/home/model checks, shared-device refusal, a unique public light/fan power mapping, zero-retry transport, no redirect resend, exact response and fresh readback. It requires a separate explicit interactive owner pilot; never expose it as an MCP tool or run a real pilot without reviewing the actual appliance and accepting that an uncertain result is not success. The worker is excluded from source release packages and Docker images. No household account or appliance was involved in the offline tests.


## 📊 覆盖率与正式版验收 / Coverage & release gate

On the owner's own authenticated terminal, after selecting the exact home:

```sh
"$GATEWAY_PY" community_setup.py coverage --executable "$EXE" --state-dir "$STATE" --home-id OWNER_SELECTED_HOME_ID --confirm-owner
"$GATEWAY_PY" mhome.py --token-file "$DEST/read.token" --json audit --offset 0 --limit 5
```

The first report accounts for every returned provider row, including unsupported
categories, missing/invalid identities, unknown homes and different-home rows.
Duplicate identities in the selected home fail closed. It uses one directory
query only, with no property query or control action. The output is aggregate
counts and known categories only; no raw identifiers, credentials, addresses,
device names or unrelated household details. The provider's returned directory
may itself be incomplete: compare the selected-home count with the real app.

The second report checks at most five enrolled entries per page via the same
read-only MCP path as an AI client. It distinguishes reported/unavailable/unknown/query
failure, detected capabilities and token-permitted capabilities. A cloud readback
does not verify any cloud write; unsupported or unverified devices are not
represented as controllable. Keep reports local unless deliberately sharing them.
Follow `next_offset` until the selected room/home is covered. Review any nonzero
exit or missing row, then check actual app parity. Neither command can attest to
a physical change or mark 1.0.0 ready.


### 双家庭端口及状态缺口诊断

新家庭可在 `community_setup.py wizard` 或 `prepare` 中加 `--port 9272`，自动创建精确的 loopback Host/Origin 白名单；启动时也使用 `serve --port 9272`，客户端使用 `http://127.0.0.1:9272/mcp`。保留每家庭独立目录及令牌；旧配置不自动修改。异端口 SSH 转发不会自动放行，推荐同端口转发或所有者明确配置的 Tailscale HTTPS 地址。

`coverage` 现在额外按公开型号及规格类别聚合未支持目录，不输出设备名、ID、房间、家庭地址或令牌。统计只是目录证据，不因此启用新设备类型或任何写功能。

只读数值属性若上游扁平规格缺少单位，则通过固定公开 MIoT specification 的完整 URN、属性 SIID/PIID、格式及范围交叉验证；不匹配、歧义、规格不可用或读回值非法仍为 unknown。仅有数值回执标为 measurement（并非开关状态）。`audit` JSON 输出有限枚举的诊断原因，不能把未知状态当成断电。首次读取可能增加公开规格查询时间；公开规格本身按完整 URN 缓存，家电状态不缓存。

### 查询提速与隔离

社区 provider 的一次设备状态读取现在使用一个短生命周期 stdio MCP 进程，依次验证最新家庭目录、精确型号规格、只读属性；每次调用仍验证白名单、私有授权文件存在及权限、工具参数和响应，之后关闭该进程。此前同样三步分别启动进程。离线设备仍只查目录；设备不再匹配立即终止。不同设备、不同家庭、不同客户端不共享长驻会话、授权、目录、在线状态或测量值。任何失败都不会用旧值冒充最新状态。单次事务限时 42 秒，不重试，也不会并行冲击上游。真实耗时仍取决于网络、设备和上游，首次公开规格查询可能较慢；不要把本地模拟的时间当成家中速度。


### 扩展目录及同环境性能对账 / Expanded read-only inventory and timing

独立社区后端增加开关、插座、夜灯、人体/存在/门磁传感器、电视的只读目录候选；不包含门锁、摄像头、视频门铃、烹饪设备。候选不等于可读：事件型设备、重复属性或无有效回执仍为 unknown；多路开关不猜测通道。音箱、电视可尝试精确音量百分比、静音及播放状态码。传感器的枚举/布尔状态必须与公开完整 MIoT URN、SIID/PIID、格式以及枚举码集合（如适用）匹配；原始状态码作为观测，不推测人体存在、门窗开闭或设备电源。云写和动作始终禁用。

`audit --json` 输出 `elapsed_ms`、每台 `provider_timing_ms` 以及 `provider_timing_aggregate`（仅次数和毫秒汇总、无需分享私有设备信息）。各阶段为独立进程初始化+握手、最新目录、规格读取、属性查询、本地验证（含补充公开规格查询）、事务总耗时，不附网络地址/认证内容。缺阶段或失败时不可补零。退出码 0 代表本页全 reported；1 可能只是合法的部分回执，先解析 `status=page_checked`、counts、next_offset，不要将所有 1 当网络故障。

同一台普通用户主机、相同网络和固定 provider 版本，用隔离测试目录对同一组设备重复 `audit --offset 0 --limit 5`（分开冷/热运行）；不要同时启动多个访问同一 provider 授权的查询。仅比较相同可读设备及采样口径，匿名汇总阶段耗时和失败数，不公开 JSON 中的设备标识或配置。先诊断瓶颈再决定优化，不降低实时身份检查、不缓存家电状态，也不保证实际提速。上游扫码请明确 `login -p <state-dir>/auth.json`；不能自动迁移或修复其他目录中的认证文件。POSIX私有目录0700/文件0600，Windows owner-only ACL。

The independent provider now admits additional read-only switch/outlet, night-light, occupancy/motion/contact sensor and TV candidates. No camera, lock, doorbell or cooking-device access; event-only and ambiguous properties remain unknown. Media volume/mute and verified raw enum/boolean observations do not imply physical state or power. The audit reports bounded stage timings and aggregate counts; compare old and new builds on the same host/network/provider and same device sample, without concurrent queries or disclosure of private IDs. Exit 1 can denote a valid partial page, not a transport failure. Explicitly use the upstream login `-p <state-dir>/auth.json`; no credential migration or repair is automated.

### 逐通道开关与批量诊断（增量验收）

多路 switch 不再折叠成一个电源状态。仅当上游 5.0.0 返回的独立 `on-<siid>`（或 `on-<siid>-<piid>`）别名与**完整公开 MIoT URN** 中所有可读普通 switch/on 布尔属性逐一吻合、且无重复/错配时，才逐通道只读。设备状态为 `measurement`，属性 `switch_channel_states` 使用 `SIID:PIID` 键，值为 true/false；缺失或非布尔值用 null，整个设备仍判 unknown。SIID 并不代表面板的左/右/中键；用户应对照真实米家 App。公开规格核查覆盖 yoohoo.switch.bln32 / bln33 的 2/3 路。夜灯若只公开电池与照度，则读取这两项，不伪造开关或事件。

```sh
# 原逐台审计仍可用；仅本地私有检查实际回执值，不要上传原始 JSON。
"$GATEWAY_PY" mhome.py --url http://127.0.0.1:9270/mcp --token-file "$DEST/read.token" --json audit --limit 5 --values
# 可选双设备有界批量；同一只读口令/家庭、同一次 HTTP 内串行，两台使用36秒会话预算（为公开规格读取预留客户端超时余量）
"$GATEWAY_PY" mhome.py --url http://127.0.0.1:9270/mcp --token-file "$DEST/read.token" --json audit --limit 5 --batch --values
```

`--batch` 仅支持 owner read token，分页仍最多5台、分组2+2+1；每组仅复用一次隔离上游会话，但每台仍重新取家庭目录、核对登记身份、读取匹配规格和属性。没有跨请求缓存、跨用户/家庭共享或自动重试；一组失败则整组不可用/失败，不提交不完整的成功结果；scoped token 继续逐台读取。普通逐台审计保留。统计 `provider_batch_timing_aggregate` 是每组总阶段耗时/次数而非每台耗时；末单台仍有原 `provider_timing_aggregate`。比较相同设备、同主机、同 provider，在相同状态下三轮交替测量 `elapsed_ms`、失败数、逐台回执。新增 `--values` 的类型白名单回执供所有者本地对照 App；仅汇报是否一致及覆盖数量，不上报具体设备状态/标识。所有云控制保持禁用。真实网络提速尚待测量。

English: multi-channel switch reads require a complete one-to-one match against the exact public MIoT specification and pinned provider aliases. Individual boolean values are labeled by SIID:PIID; the device has no guessed combined power state. A partial response stays unknown. Night lights may report verified battery/illuminance only. Optional owner-only `audit --batch` groups up to two devices per isolated session, still rechecks fresh membership and identity for each device, preserves scoped single reads, and never retries. `--values` is local private evidence to compare against the Mi Home app; only anonymized counts should be shared. Batch timing is per session, not per-device latency. No physical or speed claims are made until tested.


### 增量验收与故障定位 / Incremental verification

- 对已核验的多路开关，`audit` 的有限诊断计数区分有效布尔值、缺失键、null、上游明确读取失败标记以及其他无效类型。原始错误文本与私有标识绝不输出；仍只有布尔读回才视为成功。若全部通道无回执，不猜测实际状态、不自动重试、不改变属性或授权。请仅反馈各型号的分类计数。
- 五台批量页的 `batch_chunks` 显示每一组的台数、耗时、回执计数及计时来源；`provider_batch_timing_aggregate` 仅汇总共享会话（2+2），`provider_chunk_timing_aggregate` 汇总共享和末单台事务（2+2+1），`provider_chunk_timing_coverage` 明示每种样本数/应有数。缺失记录为 missing，不补造或重复计数。若全部三组都有合法阶段回执，覆盖应为 3/3，原共享会话样本为 2/2。
- 冷查先停止**本次隔离测试网关**并等待它确实退出，再启动同端口新进程，确认新进程的只读 MCP 握手成功方可开始计时。若仍占用，记录失败并由所有者检查原进程，不自动杀进程、换端口或重试。前台与守护监听统一使用数字 loopback，不进行 DNS 查询，不允许共享活动监听端口。Windows 安全独占可能需要等旧连接释放。

For a verified multi-channel switch, the audit now counts actual booleans, missing keys, nulls, an explicit provider read-failure marker and other invalid types separately, without exposing provider strings or private identifiers. Unknown remains unknown.
A five-device batch reports every chunk's timing source and status counts: shared sessions (2+2) in the legacy aggregate, all transactions including the final singleton (2+2+1) in the new chunk aggregate, and explicit observed/expected coverage. No missing samples are invented. Wait for the exact isolated gateway process to exit before reusing a port, verify authenticated readiness before starting a cold benchmark, and record any bind failure rather than killing another service or retrying. Real appliance values and future network timings remain unverified until owner testing.


## 🧺 Appliance telemetry / 扩展设备状态诊断

Independent read-only candidates now include clothes airers, pet drinking fountains and water dispensers. They are enrolled as sensors and cannot publish control tools. The local allowlist resolves only exact public readable service/property + SIID/PIID, provider type, unit, numeric range and enum sets, with ambiguity rejected. The public specifications and independently installed provider 5.0.0 flattening were checked without any owner's account, using public examples feibit-lch01sd, mmgg-s1 and chunmi-tsa1. This is public metadata validation, not physical-device certification.

- `airer`: raw fault/status/position codes, remaining minutes; no motor, UV or dryer request.
- `pet-drinking-fountain`: raw fault/mode codes, filter remaining days; no power or feeding.
- `water-dispenser`: raw fault/status codes, current/target temperature, filter life percent; no heating, UV, water dispensing or power. Other appliances and all network/gateway credentials, camera and lock data remain out of scope.
- Multiple same-name properties, inaccessible data, metadata mismatch and provider failure remain unknown. A valid measurement does not verify every requested property, action or physical state.

```sh
"$GATEWAY_PY" mhome.py --token-file /private/read.token --json audit --batch --limit 5 --progress
```

`--progress` emits anonymous completed/total and status counts on stderr after each existing bounded chunk; stdout is still the same structured report with additive `read_diagnostic_totals` aggregated for the current page. No additional provider calls, parallel session sharing, state caching, retries, or public endpoint. Unsupported categories must be owner-reviewed and newly enrolled using a new private preview/config; existing installations are not changed. Repeated cloud polling remains disabled until a safe supported event interface is verified; [local status watch](STATUS_WATCH.md) remains opt-in for existing supported routes.

中文：新增晾衣机、宠物饮水机、饮水机为实验性只读候选，先确认公开规格，再在已授权家庭内重新选择登记。所有状态码保留原始值，不猜用途，不开启控制。进度与汇总只统计回执，不回传上游原始报错、账号/设备身份或认证数据。验收值 `--values` 仅在本地查看，分享前脱敏。实际设备是否支持与米家 App 对照仍需现场验证。

### 网关只读观测与上游错误原因细分 / Gateway observations and bounded provider failure reasons

独立社区目录新增 `gateway` 为只读 sensor 候选。仅允许完整公开规格 URN、唯一 SIID/PIID、可读类型和枚举／单位范围完全匹配的 `indicator-light/on`（原始指示灯码 `gateway_indicator_code`，绝不当作网关电源）及 `illumination-sensor/illumination`（`illumination_lux`）。对于公开 MGL03 v1 规格，厂商独立的 accidental-deletion/on-off 是另一属性，永不读取。普通灯、报警器、子设备清单、路由器、网络配置、密码、序列号和所有网关动作不因此开放。候选仍需设备回执与 App 对照，未知不等于关闭。

`audit --json` 保留既有 `provider_channel_read_error` / `provider_property_read_error` 次数，并附加 `provider_failure_reasons`（每台设备）及 `provider_failure_reason_totals`（本页汇总）用于定位真实错误原因。仅对固定 mijiaAPI 5.0.0 的已确认错误封装及有限公开错误码归类；例如上游报告属性不可读、设备离线/不存在、权限不足、超时。不能核实的代码或格式归为 `unclassified`。这些是属性失败次数，不是额外失败数、设备数或物理状态证据，不能凭此推断 15 台多路开关的故障原因。分类不会新增上游请求、重试、并发或泄露私有错误文本、账号信息、原始设备名/IP/DID/令牌。仅将所选家庭当前回执与米家 App 对照后再决定问题来源。来源：[小米 IoT 控制应用 API 错误码](https://iot.mi.com/new/doc/accesses/direct-access/other-platform-access/control-api)、[独立上游 mijiaAPI 5.0.0](https://pypi.org/project/mijiaAPI/5.0.0/)。

The gateway sensor-only contract admits verified indicator codes and illumination, not device power, alarm, network settings, child inventory, or actions. Router remains unsupported. New finite failure-reason counts report what the provider claimed, not root cause; unrecognized envelopes/codes are unclassified. No extra calls or retries, and no raw provider payloads are disclosed. Compare owner-observed Mi Home app readings before attributing faults.


### 🧭 网关与多路开关读取诊断 / Gateway and multichannel diagnostics

Public MIoT inventory/specification checks (no credentials or device calls):
`xiaomi-hub1` versions 1/2/3 declare Boolean `indicator-light/on` at 3:1;
none declares a readable `illumination-sensor/illumination`.
`qdhkl-lonink:1` declares Boolean `gateway/on` at 2:1, **not** an indicator
light, and does not declare that illumination property. The latter switch is
not queried or exposed as power. These public specifications do not establish
the exact installed version or real device capabilities; every read still
checks the precise enrolled URN. [Public inventory](https://miot-spec.org/miot-spec-v2/instances?status=all).

A missing approved readable property is now diagnosed separately from alias
ambiguity, provider errors, missing/null/invalid values and unknown
availability. See [field-level matrix diagnostics](CAPABILITY_MATRIX.md).
No new device queries, retry loops, credential access, control or inferred
channel labels are introduced.

### 🔬 单设备通道读形态对照 / Owner-only switch read comparison

A provider-reported timeout is **not** a directory offline observation, and
neither a missing property value nor an unrecognized provider error establishes
a timeout. Existing whole-home audits never issue extra requests for failed
channels. Unknown error formats and codes remain `unclassified`: a field can
be identified as the failed receipt without identifying the underlying cause.
There is no confirmed fix for provider-side timeout or unavailable responses
without new owner-observed evidence.

For **one already enrolled two- or three-channel switch**, the owner may
explicitly run this separate, value-free comparison from the dedicated gateway
venv. Select the exact local enrolled ID from your existing private device
directory/configuration, not the provider DID or a device name. Do not run this
as a scheduled job, inside an audit, or concurrently with other cloud sweeps.

```sh
"$GATEWAY_PY" community_setup.py switch-read-compare \
  --config "$DEST/config.json" \
  --device-id '<exact local enrolled switch ID>' \
  --confirm-owner-read
```

```powershell
& $GatewayPy -X utf8 community_setup.py switch-read-compare `
  --config "$Dest\config.json" `
  --device-id "<exact local enrolled switch ID>" `
  --confirm-owner-read
```

The command requires one existing owner-private configuration file with
`community_cloud`, explicit experimental access, and `allow_writes=false`.
It rejects ambiguous enrolled identities, other backends, non-switch targets,
and missing consent before the provider starts. It does not read the local MCP
token or inspect the provider's auth file contents, launch a gateway, configure
a service, reauthenticate, or change a device. The separately installed pinned
provider is still responsible for its own account protocol.

The comparison is an explicit bounded diagnostic of **property-list request
shape**, not a comparison of different household devices or different
permissions:

1. Establish exact enrollment, directory-reported online status, and a
   complete, unambiguous public `switch/on` Boolean channel contract.
2. Request the exact two or three approved aliases together once.
3. Before requesting each identical alias individually once, recheck the exact
   enrollment, online status and specification/alias contract. Stop if it
   changed or cannot be verified.

At most four property calls, four directory calls and four specification
calls use one isolated sequential provider session (90-second session
budget; the fixed public model-spec fetch has its existing timeout). The
gateway makes no repeat request on a whole transport/tool failure. It also
stops on directory-reported offline, unknown directory availability, an
unverified or changed mapping, or a reported permission, authorization or
service-unavailable error. It does not use the individual requests to bypass
permissions. The separately installed upstream implementation may perform
internal work or credential refresh; the gateway cannot guarantee what its
internals do.

Both arms contain counts and fixed public SIID/PIID field labels with receipt
status and recognized provider reasons, never Boolean states, device/home
IDs, names, addresses, credentials or raw errors. `comparison` counts how
many fields were valid in both, only grouped, only individual, or neither,
and how many had equal status/reason. A difference may be worth investigating,
but the sequential measurements differ in time as well as request shape.
Even consistent individual reads cannot establish the cause of grouped
failures or physical switch functionality. `root_cause_verified` and
`physical_verification` stay false.

Exit codes: **0** = both arms completed (not necessarily successful reads);
**1** = not comparable / stopped, with a fixed reason and only any completed
receipt diagnostics; **2** = refused or whole transaction failed, with a
sanitized failure category and no partial transport result.

中文：仅由用户明确发起，对已经登记的单台 2–3 路开关做一次属性列表形态对照；
一组读取一次，再逐通道分别读取一次，每次重核家庭归属、在线目录和公开规格。
不修改现有巡检、不自动重试，不尝试绕过权限/认证；上游明确权限/授权/服务错误
或整次调用失败立即停止。输出仅含脱敏回执类别、公开通道编号和统计，不含状态值。
若逐通道成功率与一组请求不同，只意味着本次对照结果不同，不能据此推断上游
真实故障原因，更不能标记已修复。无法识别的错误仍为 `unclassified`，必须结合
新的安全证据或米家 App 实测判断。

### 🧩 失败回执证据层级 / Provider receipt evidence basis

The pinned 5.0.0 provider's documented negative read/application error
codes also include invalid request parameters, insufficient resources,
internal error, invalid message format, invalid certificate, unavailable
feature, invalid ID, and invalid property value. The gateway recognizes
these only from the same bounded code envelopes already used by the read
adapter. Source cross-check: the [5.0.0 PyPI release](https://pypi.org/project/mijiaAPI/5.0.0/)
(`mijiaapi-5.0.0-py3-none-any.whl`, SHA-256
`31792ead21e8d641cbe3126ed197aa00252eb8f1b680f3873029646bf6c7c8b3`:
`mijiaAPI/errors.py`, `devices.py`, `mcp_server.py`) and
[XiaoMi's MIoT error definitions](https://github.com/XiaoMi/ha_xiaomi_home/blob/main/custom_components/xiaomi_home/miot/i18n/zh-Hans.json).
They are provider-reported meanings only. Unknown meanings, write/action/
subscribe-only codes, unfamiliar positive codes (even an HTTP-looking
number), and malformed envelopes do **not** become read causes. The
gateway does not parse free-form timeout/authorization claims or expose
raw code numbers, messages, IDs, labels or values.

Each newly diagnosed failed property or channel has the existing
`provider_reason` plus optional `provider_reason_basis`. This additional
basis is evidence shape, **not another error or a root cause**.

| Basis | Meaning / Safe next step |
| --- | --- |
| `exact_named_code` | An allowlisted code in the recognized named envelope, with exact current device-label/property binding. Follow the reported category; it is not a physical verification. |
| `generic_code` | An allowlisted code in the recognized generic envelope for the requested receipt. It is not an independent assertion about the whole account or home. |
| `exact_named_unclassified_code` / `generic_unclassified_code` | A code is present in a recognized envelope but has no allowed read meaning. Keep the cause unclassified. |
| `named_identity_mismatch` | Recognized named shape but current expected label/property does not agree. Review exact enrollment/label evidence locally; never fuzzy-match or attribute the code. |
| `malformed_or_unsupported_envelope` | Unrecognized exception or message shape; no causal interpretation. Inspect the sanitized report, not a raw/error-text upload. |
| `unsafe_envelope` | Oversized/control/format-character-containing text rejected for interpretation. Do not send or log the discarded text. |
| `binding_unavailable` | The expected binding itself is unsuitable for exact verification. Keep the cause unknown. |

Older field receipts without a basis remain valid historical evidence;
their missing basis cannot be reconstructed from an aggregate
`unclassified` count. No new routine reads, retries, authorization
attempts or credential access are introduced. On ordinary reads, the
existing field/key and reason receipt counts remain the denominator.
For an explicit switch comparison, the output includes per-arm
`provider_reason_basis_counts`; equal status/reason counts still compare
the original status and reason, not differences in envelope shape.

If the provider reports request/schema/ID/value errors, inspect the
dedicated gateway version and exact public property contract before
further manual diagnosis. If it reports resource/service/internal errors
or an unavailable feature, retain the error and check provider ownership/
service availability or the official App. A certificate/authorization
report does not justify disabling certificate validation or bypassing login;
any authorization check must remain owner-operated. The explicit switch
comparison stops before additional requests for these newly recognized
restrictions.

**Why group-versus-individual timeout can persist:** the inspected
5.0.0 high-level property-list tool internally iterates the requested aliases
and invokes its single-property API for each one. It is not a documented
atomic multi-property transaction. Equal timeout receipts in both arms
therefore are compatible with a shared upstream read path, not evidence
that a gateway batching change will repair the device or that a specific
network path, cloud component, or appliance failed. Use a single existing
owner-authorized App observation to compare symptoms; do not keep re-running
the diagnostic or claim restoration without a new valid receipt.

中文：新增错误类别基于已核验的 5.0.0 上游与小米公开错误定义；未知错误、
写入/动作专用错误、自由文本仍不猜测。新增 `provider_reason_basis` 用于区分
完整具名/通用代码封装、封装匹配但代码未知、身份/属性不一致、非预期或不安全
封装。原因仍为 `unclassified` 的回执不能通过此字段倒推出具体故障；历史缺失
证据不能回填。证书/授权、参数/ID/格式、资源不足等明确拒绝会停止人工对照，
不尝试绕过或重试。上游 5.0.0 的属性列表读取本身逐个调用单属性接口，因此成组和
逐通道均超时不能直接证明网关或设备故障，也不能宣称已修复。

## 🌬️ 空气净化器只读规格覆盖 / Air purifier read profile

以 2026-12-31 核对的 [公开型号注册表](https://miot-spec.org/miot-spec-v2/instances?status=all) 及 [zhimi-v6:1 原始公开规格](https://miot-spec.org/miot-spec-v2/instance?type=urn%3Amiot-spec-v2%3Adevice%3Aair-purifier%3A0000A007%3Azhimi-v6%3A1) 为例：

| 公开服务/属性 | v6:1 tuple | 类型 / 单位 | MHomeBento 读字段 |
|---|---|---|---|
| air-purifier/on | 2:1 | bool | state on/off |
| air-purifier/fan-level | 2:2 | uint8 enum {0,1,2} | purifier_fan_level_code |
| air-purifier/mode | 2:3 | uint8 enum {0,1,2} | purifier_mode_code |
| environment/relative-humidity | 3:1 | uint8 / percentage | humidity |
| environment/temperature | 3:3 | float / celsius | temperature |
| environment/pm2.5-density | 3:2 | float / **unit not declared** | excluded for this spec |
| filter/filter-life-level | 4:1 | uint8 / percentage | filter_life_percent |
| filter/filter-used-time | 4:2 | uint16 / hours | filter_used_hours |
| indicator-light/on | 5:1 | bool | deliberately not requested |

已核对公开规格及固定 mijiaAPI 5.0.0 的扁平属性名映射规则（重复名称带 SIID，必要时再带 PIID）。仅当公开可读属性唯一、别名和具体元组均唯一匹配、格式/枚举/单位/范围通过时，在原本一次属性读取中加入这些有限字段；指示灯 `on-5` 不被当作净化器电源。风档和模式码原样保留，不转换为百分比或执行动作。PM2.5 属性缺少明确单位仍拒绝（若其他精确型号明确声明 ug/m3 且匹配范围才读）。无法取得公开规格不发属性请求。未增加任意属性查询、云写、滤芯复位、UV、离子、网络或账号接口。其他型号仍逐字段严格验证，不保证设备实际在线或 App 全部功能。旧通用审计仍可离线使用。

Public schema inspection and synthetic pinned-provider-shaped tests establish only candidate compatibility, not actual device readback. No real household was queried. The read-only mapping does not enable controls, mode changes, filter reset, arbitrary services, or inferred fan percentages. Validate model-specific real observations only with the owner's existing authorization and bounded read-only acceptance.
