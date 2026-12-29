# 🪶 独立本地 MIoT（可选社区实验） / Independent local MIoT (experimental)

此路径 **不需要 Docker 或 Home Assistant**，也不是小米官方米家账号授权。它使用社区维护的 [python-miio](https://github.com/rytilahti/python-miio) 和可公开查询的 MIoT 型号规范，只连接所有者已合法取得设备令牌且明确指定的局域网设备。未复制小米 HA 插件或私有云端认证接口。

This optional path needs neither Docker nor Home Assistant. It uses the community python-miio library with an owner-supplied LAN device token and a reviewed exact model specification; it is not general Xiaomi account authorization. A private IPv4 address alone does not authorize access. The operator must own or be authorized to access the exact device.

**边界 / Limits**

- 只支持 RFC1918 IPv4 私有局域网、明确型号、唯一的普通灯或风扇开/关属性和可核对的有限可选属性。新增纯只读温湿度/环境/空气质量传感器、空气净化器、加湿器的有限白名单指标（见下表）。不扫描网络、不取账号密码、不提取任何设备或浏览器凭据、不执行云端登录。BLE、Zigbee、无法直接响应本地 MIoT 的设备不支持。
- 配置预览默认**不写入文件**；指定 `--apply-preview` 后也仅创建新的私有预览文件，保留原配置。预览从不访问家电；仅当选择 `--urn` 而未提供本地规范文件时，查询固定的公开规范服务。
- `probe` 必须显式确认是自己已授权的确切设备；仅执行信息查询和属性读取、核对实际返回型号，绝不发送设置属性的写指令。只验证网关报告的状态，不证明物理状态或可安全控制。
- 新预览无控制令牌配置、`allow_writes=false`、全部 `allowed_ops=[]`，只监听本机环回地址。禁止把令牌文件、配置预览或设备清单上传到 GitHub、聊天或公开日志。需获得官方米家账号级别能力时仍建议官方 HA 集成。
- Linux/macOS、Windows 和 OpenWrt 可运行原生 Python 网关；本路径还需要可安装 python-miio 及其依赖的 Python 环境。OpenWrt 特定架构和真实设备尚未验收。Windows 本地 NTFS 私有配置权限由共享安全检查处理，网络文件路径不支持。

## 🧪 v0.11: 扩展纯只读设备类型 / Extended read-only models

| 接入类别 | MHomeBento kind | 允许读取的属性 |
|---|---|---|
| 温湿度、环境、空气质量类传感器 | `sensor` | 温度（摄氏）、相对湿度、电池百分比、可明确单位的 PM2.5/PM10 |
| 空气净化器 | `air_purifier` | 唯一布尔开关**状态**、可验证的环境指标、电池/滤芯剩余百分比 |
| 加湿器 | `humidifier` | 唯一布尔开关**状态**、可验证的环境指标、电池/滤芯剩余百分比 |

使用与原生灯/风扇完全相同的 `preview` 和 `probe` 命令，仅替换为已核实的精确型号与 URN。模型规范中必须有唯一且兼容白名单的可读属性，无法识别的服务、属性名、单位、格式或范围不猜测；多义映射拒绝。传感器至少需要一个可用数值指标，空气净化器和加湿器至少需要一个唯一布尔电源状态属性。任何类别的扩展接入都不会生成控制属性，`allowed_ops` 强制为空。没有摄像头、门锁、报警、安全状态或任意属性读取。

运行时每次先核对设备实际报告型号，再读取明确映射；传感器的主要状态使用已核验的首个可用数值及单位，其他白名单指标在 attributes 中；净化器和加湿器显示报告的 on/off。错误、不匹配、NaN、超出安全显示范围或无法可靠读取时不得假报关机。无法读取的可选指标省略。规范不保证设备支持 LAN 访问，也不证明物理状态。Owner must separately verify the spec/model, local connectivity and physical device. Native-only, no HA/cloud credential, no writes, and no general device support claim.

## 1️⃣ 准备私有目录 / Prepare a private local directory

在本机标准 Python 3.10+ 环境运行，下例仅供所有者自己执行。安装可选依赖前，先核查可信来源和宿主机兼容性。

```sh
python3 -m pip install -r requirements-miot.txt
# 新目录，不覆盖已存在的配置或凭据。
python3 mhomebento.py init --mode standalone --dir ./config
CFG="$(cd ./config && pwd -P)"
```

Windows 请用 `python -X utf8` 和本地 NTFS 路径；在 PowerShell 中以 `(Resolve-Path .\config).Path` 获取实际目录。独立初始化生成本机随机 `read.token`；不是米家设备令牌。所有者在此目录通过自己的可信本地方法保存**已合法获得**的对应令牌文件（例 `lamp.token`），仅包含 32 个十六进制字符，POSIX 文件 0600，原生 Windows 使用已验证私有 ACL。不要将真实令牌粘贴到命令行或聊天。若无法取得合法令牌，不启用该设备路径。

## 2️⃣ 预览 / Exact model enrollment preview

示例参数均为占位值或未核实设备范例；替换 IP、设备 ID、型号及 URN 为自己已确认的真实设备。MIoT URN 模型 ID 必须与精确型号一致；常见的三段型号 `xiaomi.light.lamp30` 对应公开规范中 `xiaomi-lamp30` 型号部分。若映射不能唯一校验，程序拒绝，不猜测。

```sh
python3 miot_enrollment.py preview --dir "$CFG" --id example_lamp \
  --name 'Example light' --room 'Example room' --ip 192.168.1.200 \
  --model xiaomi.light.lamp30 --token-file lamp.token \
  --urn urn:miot-spec-v2:device:light:0000A001:xiaomi-lamp30:1
```

可以加 `--spec-file /absolute/public-model-spec.json` 使用所有者审查的公开规范本地副本，避免在线查询。该文件仍必须包含与 `--urn` 完全一致的型号规范。检查结果后，以相同参数加 `--apply-preview --output miot-lamp-preview.json` 才写入新文件。输出为只读能力提示，不泄露令牌、IP、房间名或设备名称。

追加第二个设备时，用同样命令替换第二台设备的精确参数，加 `--base miot-lamp-preview.json --output miot-two-preview.json --apply-preview`。原文件不会被改动；最多 20 个设备、禁止重复 ID/IP/令牌文件。仅接受未改变安全边界的只读预览。

## 3️⃣ 明确探测与本机只读网关 / Explicit probe and read-only gateway

仅当所有者已确认上述 IP 指向自己的被授权设备时，可将同一条命令的 `preview` 改成 `probe`，去掉 `--apply-preview/--output/--base`，加入 `--confirm-owner-probe`。此操作仅尝试精确目标上的本地只读协议，不扫描网络，不写家电。报告返回型号匹配结果、开关报告状态以及已验证的可选属性范围名称。

在核对预览和设备报告后，所有者可用这个独立新预览直接启动网关，原配置不变：

```sh
python3 mhomebento.py check --config "$CFG/miot-lamp-preview.json"
python3 mhomebento.py serve --config "$CFG/miot-lamp-preview.json"
```

另外终端验证只读 MCP：

```sh
python3 mcp_client.py check --url http://127.0.0.1:9271/mcp --token-file "$CFG/read.token"
```

上述流程没有打开控制权限。扩展纯只读类别永远不允许写入。普通灯具和风扇的后续控制若有需要，只能由所有者另行核对精确属性、实际设备、控制风险和独立控制令牌，并按 MHomeBento 原有的显式批准流程开启许可和手动操作；不要将网络成功或读回数据当作默认写权限。

## ✅ 验证范围 / Verification

`python3 -m unittest -v test_miot_enrollment`：本地真实 CLI 生成、追加私有预览，不覆盖、模型规范不匹配/重复映射/公网 IP/路径穿越拒绝，以及模拟 python-miio 信息和只读属性调用、型号不符时拒绝下一步；覆盖纯只读指标、非法映射、不可用不等于关闭、扩展类别拒绝设置属性。无真实米家帐号、家电、LAN 网络请求、厂商官方授权或 OpenWrt 硬件验证。实际安装兼容性与家电型号需由所有者在现场逐台验收。


## 🧩 原生版的受控写权限预览（v0.11）

仅普通灯/风扇。已经确认精确自有设备登记、设备读回与属性支持后，先预览：

```sh
python3 native_grant.py --config "$CFG/miot-lamp-preview.json" --output "$CFG/grant-preview.json" --device example_lamp --operation power
# 所有者确认自己有权操作该确切设备，再执行明确的只读能力探测以及新配置预览：
python3 native_grant.py --config "$CFG/miot-lamp-preview.json" --output "$CFG/grant-preview.json" --device example_lamp --operation power --confirm-owner --apply-preview
python3 mhomebento.py check --config "$CFG/grant-preview.json"
# 由所有者停止旧服务并核对授权后手动启动新预览，不自动切换：
python3 mhomebento.py serve --config "$CFG/grant-preview.json"
# 第二个终端，真实交互式确认每次操作：
python3 mhome.py --token-file "$CFG/read.token" menu --control-token-file "$CFG/control-native.token"
```

不自动控制、不写原配置；首个授权生成私有且独立的控制 token，拒绝覆盖或激活其他潜伏授权。仅可在当前读回实际支持时授权，若需亮度/风速且设备关机，先由所有者确认并操作设备状态，再重新读取。已授权旧配置按其原控制 token 文件使用。温湿度、净化器、加湿器扩展映射全部只读。真实设备仍由所有者独立验收。
