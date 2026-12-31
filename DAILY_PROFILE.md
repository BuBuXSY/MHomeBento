# ⭐ 本地日常工具 / Owner-local daily profile

> 🔒 **无需登录、无需新请求、无需新权限。** 这是一组所有者在本地终端手动运行的离线功能，不是新的 MCP 工具或远程控制接口。  
> **No login, requests or new permissions.** This is an offline owner-operated terminal workflow, not a new MCP tool, automatic controller, cloud cache or push service.

## 🏠 1. 配置收藏与中文别名 / Favorites and aliases

Use the reviewed, absolute local path to the household's existing owner-private
configuration. Substitute real, exact **enrolled local IDs** from your own
existing enrollment. Never copy another household's configuration, credential
or device identifier into an external chat. Examples below use demo IDs.

建议先在独立 Demo 配置中试用。以下 `$CFG`、`$PREFS` 指向私有本地路径。
POSIX shell 示例；Windows PowerShell 中变量与引号写法按本地终端调整，使用
绝对物理 NTFS 路径。

```sh
CFG=/absolute/private/config.json
PREFS=/absolute/private/home.profile.json

# 👀 Preview only — no file created.
python3 daily_profile.py profile --config "$CFG" \
  --alias "主灯" living_room_light \
  --favorite living_room_light --show-private-labels

# ⭐ Explicitly create a NEW private sidecar (never overwrite).
python3 daily_profile.py profile --config "$CFG" \
  --alias "主灯" living_room_light \
  --favorite living_room_light \
  --output "$PREFS"

# 🔎 Local exact alias lookup. Returns a private local ID, not an authorization.
python3 daily_profile.py --json resolve --config "$CFG" \
  --profile "$PREFS" --alias "主灯"

# Create an edited sibling after reviewing the previous profile; existing files unchanged.
python3 daily_profile.py profile --config "$CFG" --profile "$PREFS" \
  --alias "室温表" room_temperature --favorite room_temperature \
  --output /absolute/private/home-v2.profile.json
```

- **别名/收藏**：只允许已登记设备的精确 ID；不模糊匹配、不自动选择。别名使用
  Unicode NFKC 规范化、大小写折叠和空格归一化来检测冲突，不能与已有别名、登记 ID、
  设备名或房间名重名；不能自动替换同名条目。可先预览、再创建新文件。使用
  `--remove-alias LABEL` / `--unfavorite EXACT_ID` 生成删除后的新侧车。
- **Aliases/favorites:** Each alias resolves only to one exact configured ID.
  Aliases are explicitly managed and collisions are refused, including
  normalization-equivalent labels and existing IDs/names/rooms. There is no
  substring matching, automatic replacement, or cloud/device call. Remove entries
  by creating a new sidecar with the flags shown above.
- **Review existing settings:** use the `profile` command with `--profile "$PREFS"
  --show-private-labels` and no edits/output to review local selections. Never
  include private-label output in a shared report.
- **安全约束 / Security:** The sidecar is stored as a new `.profile.json` sibling
  in the **same private directory**. Cross-directory requests are refused before inspecting unrelated path metadata or Windows ACLs. / 跨目录请求在检查无关路径或 ACL 前直接拒绝。 It contains private IDs/aliases and a local
  digest of the exact configuration bytes (not of credentials referenced by the
  configuration). The digest is not printed. Any configuration byte change
  invalidates this profile; review and create a fresh profile for the changed
  configuration. Binding does not independently prove which household or device
  an ID corresponds to. No credential/token files are read, permissions remain
  unchanged, and aliases are **not** accepted by the gateway as control targets.
  Use existing gateway permission checks for any separately authorized action.

## 📊 2. 离线房间与耗材复核 / Offline historical room and consumable review

如果已经在用户明确授权的本地只读网关中保存了审计页，不必再次采集。
只接收同一个配置、同一轮完整登记范围（未按房间筛选）的
`mhome.py --json audit` 私有分页文件；只读社区后端的
`audit --values` 可额外保留经既有公开规格验证的数值字段。
**不要为生成报告自动全屋扫描、登录或重试。**
仅按已经存在的分页文件复核；不存在的页就是未采样。

The owner explicitly attests that supplied unfiltered audit pages belong to that
configuration and the **same collection**, not merely that their timestamps or
counts look similar. Pages must match the configured device order/ID/kind,
backend, simulation flag, total, pagination and version. Non-overlapping private
pages may cover only part of the enrollment; unobserved devices stay
`unsampled`. Unverified source authenticity or capture time is always explicit:
a locally supplied label is not a live observation.

```sh
# 📋 Anonymous aggregate by room number, no new data collection.
python3 daily_profile.py --json summary --config "$CFG" --profile "$PREFS" \
  --audit /absolute/private/page1.json --audit /absolute/private/page2.json \
  --confirm-same-enrollment

# 🕒 Optional owner-supplied capture time, still not verified freshness.
python3 daily_profile.py summary --config "$CFG" --profile "$PREFS" \
  --audit /absolute/private/page1.json --confirm-same-enrollment \
  --captured-at 2026-12-30T12:00:00Z --favorites-only

# 🏡 Only for your local terminal: include private room/name/alias/IDs.
python3 daily_profile.py summary --config "$CFG" --profile "$PREFS" \
  --audit /absolute/private/page1.json --confirm-same-enrollment \
  --room "客厅" --show-private-labels
```

If no audit file is supplied, the report is a local configured-device inventory
by room, all rows unsampled. It is not a health check. With
`--favorites-only`, only explicitly selected favorites are shown.
`--show-private-labels` is opt-in and exposes local labels and IDs, so avoid
sharing that output. The default report omits device IDs, underlying IDs,
household names, alias strings, room names, credentials, digest, raw values and
provider errors; room numbers are **report-local**, not durable identifiers.

| 历史标签 / Historical label | Meaning / 含义 |
|---|---|
| `reported` | A saved audit row reported valid evidence; not proof of current online/physical state. |
| `directory_reported_offline` | Existing community directory explicitly reported offline during that collection; not inferred from missing values. |
| `other_unavailable` | Other incomplete/unavailable report; could be environment, authorization, upstream or connectivity. Not necessarily offline. |
| `unknown`, `query_failed` | Unknown or failed evidence; never infer on/off. |
| `unsampled` | No selected saved row. Do not count as unavailable or missing physical capability. |

### 🔔 耗材复核提醒 / historical consumable review flags

| Exact category and typed report field | Review threshold (inclusive) |
|---|---|
| Community sensor `water-dispenser`, `filter_life_percent` | ≤20% |
| Community fan `air-purifier`, exact `filter_life_percent` | ≤20% |
| Community sensor `pet-drinking-fountain`, `filter_remaining_days` | ≤7 days |

Only an existing `reported` measurement (or purifier on/off report) with the exact unit-bearing field and a
`valid_property_value` receipt can trigger a historical review flag. Validate
the finite numeric range (percentage 0–100, days 0–36500), keep flags and
counts only, and never display the actual value or infer capacity, date of
replacement, deterioration, or action from a flag. These fixed review
thresholds are a local convenience, not device/vendor requirements or service
life guarantees. Missing/invalid/ambiguous fields, unverified metadata, errors,
or unsampled candidates count as **filter_value_not_verified_in_snapshot**, not
as low or healthy consumables. Other categories/fields are not supported by
this review yet, including ambiguous generic `filter_life` values.

仅在具备已保存、带明确单位并且字段级回执有效的历史报告时提示复核。
这不是型号的官方维护要求，不应据此自动购买耗材、更换滤芯或复位计数器。
没有明确采样时不认定健康/异常。

## 📜 3. 已匿名的观察器历史 / Anonymous watcher archive

Optional: supply an **existing** `event_history.py capture` archive, not a raw
watcher JSONL stream. Only fixed historical event counts are recorded for
transitions into reported offline/unavailable and monitor not-ready, with
simulation/non-simulation separated. This archive has no identity mapping and
is **not joined to** device records; one device may generate many events.
Related inputs do not prove current status, coverage or cause.

```sh
python3 daily_profile.py summary --config "$CFG" \
  --watch-history /absolute/private/watch-history.json
```

不会启动观察器、后台任务、主动消息、WebHook 或查询上游；不读取真实账号。
本地复核完成后退出。与既有 `status_watch.py`、`event_history.py` 及
`mhome.py` 保持独立。

## 🧪 测试、边界 / Tests and evidence boundaries

`python3 -m unittest -v test_daily_profile` exercises real terminal invocation
with a **disposable loopback demo gateway**, captures a real read-only demo audit,
stops that gateway, then verifies that local review still succeeds without
network or token access. A second integration drives the real community provider
read generator with synthetic public specifications and typed receipts, captures
`mhome.py --json audit --batch --values` over a disposable loopback gateway,
then reviews it offline and validates both filter flags. Demo itself correctly
refuses `--values`, which is a community-only option. No actual provider or
upstream request. Additional private synthetic fixtures verify aliases,
collisions, non-overwriting sibling output, exact config binding, audit page
scope/order, absent and invalid filter receipts, anonymous watcher counts and
private-path refusals. The local workflow uses the same private pathname/identity
and exclusive creation guards used by maintenance; real host ACL/OS behavior
is verified only where the native platform tests execute.

- Bounds: ≤500 configured devices, ≤500 aliases, ≤500 audit pages, 32 MiB aggregate
  audit input, 2 MiB/page, 128 KiB profile, 1 MiB configuration. The watcher
  archive has its own finite 4 MiB/2,000-event limits.
- Exit 0 means valid local processing, **not** proof that all devices are healthy
  or that alerts are current. Exit 2 means invalid/unsafe input or a refused write;
  no partially populated successful report. The profile command only creates an
  explicitly requested new sibling. It never applies config changes.
- No real devices, production gateway, HA account, Xiaomi cloud, account
  credentials or live control tested here. Local aggregate evidence is not
  equivalent to the Mi Home App's proprietary consumables, automations or
  real-time health service.
