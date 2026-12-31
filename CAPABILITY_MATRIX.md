# 🧩 设备型号与属性能力矩阵 / Device capability evidence matrix

**离线、只读、无额外上游查询。** `capability_matrix.py` summarises existing
private `mhome.py --json audit` responses into counts by gateway kind, and
optionally the exact configured community model and integer public specification
version (`spec_version`). Different known specification versions remain separate
cohorts; unresolved metadata leaves the model/version unset. It does not connect to a
gateway, read account credentials, perform a new probe, or send an action.
A model label must agree with the structured MIoT URN in the optional owner
configuration; otherwise the report omits it. This is a configured identity,
not an independently authenticated model name.

## 📋 同一次验收 / One household, one sweep

For a local reader, first use the existing private gateway and read token. The
owner chooses a **new private local directory** for temporary audit reports. Do
not store or paste raw audit JSON publicly; it contains local device IDs and,
with `--values`, private measurements.

Example on Linux/macOS/OpenWrt, after choosing physical absolute paths:

```sh
umask 077
REPORT_DIR="$(mktemp -d)"
REPORT_DIR="$(cd "$REPORT_DIR" && pwd -P)"
# Example: existing owner gateway on local port 9271.
# Use --values only for the independent community backend.
python3 mhome.py --url http://127.0.0.1:9271/mcp \
  --token-file /absolute/private/config/read.token --json \
  audit --offset 0 --limit 5 --values --batch --progress > "$REPORT_DIR/page0.json"
# If next_offset is 5, continue the SAME gateway / credential / home / sweep:
python3 mhome.py --url http://127.0.0.1:9271/mcp \
  --token-file /absolute/private/config/read.token --json \
  audit --offset 5 --limit 5 --values --batch --progress > "$REPORT_DIR/page5.json"
# Reuse any existing completed audit files instead of repeating these queries.
python3 capability_matrix.py --audit "$REPORT_DIR/page0.json" \
  --audit "$REPORT_DIR/page5.json" \
  --community-config /absolute/private/config/config.json
```

For ordinary non-community backends, omit `--values`, `--batch` and
`--community-config`. For a scoped client omit `--batch`. Private local files
and their containing directory must satisfy the project's existing owner-only
POSIX or Windows ACL checks (Windows: use an owner-only local NTFS directory;
invoke `python -X utf8`). Inputs must be existing physical absolute files,
not shared drives, symlinks or hard links. No input is modified.
A nonzero exit of the audit command can still represent a valid partially
reported page; inspect the JSON counts rather than repeating the same query.

`--community-config` is optional and reads only the explicitly selected
community gateway JSON for its configured identity grouping. It never follows
any paths in that configuration, requests the provider, or reads token or
authorization files. The same internal IDs and kinds must match all audited
rows. Public-looking model labels and the numeric public specification version
are emitted only when the model and full URN's vendor/model/category components
are consistent. This does not report the full URN, a firmware version, or a
physical binding. For the most
privacy-preserving result, omit this option to group by kind only.
Model labels themselves can reveal what products a household owns, so even
aggregates should only be shared after the owner reviews the output.

Optionally add `--coverage /absolute/private/coverage.json` from an existing
`community_setup.py coverage` report. Its directory counts remain a **separate
snapshot**, not a denominator silently mixed with another audit or proof of
full Mi Home App enrollment.

## 📊 如何读矩阵 / Reading the evidence

- `reported_typed_observation`: count of devices reporting this sanitized
  field on this audit. Only presence/typing is counted, **never its value**.
  Switch channels use exact `SIID:PIID` labels, not guessed ordinal positions.
- `partial_typed_observation`: validated boolean switch-channel values on a
  device still reported as overall unknown. This does not promote the device
  to reported or imply device-wide power.
- `not_reported_in_sample`: field absent, null, invalid, or not reported by
  a sampled device. It does not establish unsupported capability.
- `not_sampled`: page lacked `--values` or request returned no observation.
- `provider_failure_reason_totals`: optional, sanitized secondary attribute/
  channel failure classifications; row counts must sum to the existing primary
  provider read errors and match supplied page totals. No raw provider text is
  accepted. These are not additional errors or additional devices. Older audit
  pages without reason fields remain usable.
- `provider_failure_reason_basis_counts` is a separate finite histogram
  of the classification evidence, never an extra provider error or inferred
  cause. `exact_named_code` / `generic_code` distinguish accepted envelope
  shapes carrying recognized public error codes; `exact_named_unclassified_code`
  and `generic_unclassified_code` retain unclassified public-code shape only.
  `named_identity_mismatch`, `malformed_or_unsupported_envelope`,
  `unsafe_envelope` and `binding_unavailable` deliberately contain no
  raw code, message, provider name or property alias.
  `provider_failure_reason_basis_coverage` reconciles classified basis
  receipts plus `without_basis` with counted provider errors. Missing basis
  is unknown/legacy evidence, **not** a new inferred failure reason.
  Where exact field diagnostics carry basis evidence, the same counts and
  coverage are available per field, per group and overall. Existing primary
  reason totals and channel/property/unattributed attribution remain separate.
- `gateway_candidate`: category/kind allowlist considers this property; it
  does not prove the model declares it. `declared_model_support` is unknown
  from these audit inputs. New static fields follow the actual backend
  allowlist, not a separate expanding list of arbitrary remote methods.
- `detected_in_current_state`: gateway verified an operation could fit
  this current state and capability evidence, not that it can be executed.
- `currently_verified_for_read_token`: intentionally zero in this workflow.
  Input claiming write authorization is rejected. `owner_control_permission`
  is not inferred; `physically_verified` is always zero.
- `complete_for_matching_scope`: all expected offsets supplied exactly once;
  filtered/limited scopes are not an overall home inventory. A gap, duplicate
  internal ID or contradictory metadata is not silently counted as complete.
  Pages must originate from ONE sweep; offline files cannot prove unchanged
  identity or capture timestamps. `complete_for_enrolled_scope` additionally
  requires the matching count to equal the enrolled count for that credential.
- `all_audited_status_reported` can be true for a partial scan. Both coverage
  and observed-status quality must be evaluated deliberately.

The CLI returns 0 only when the matching scope is fully represented and all
audited states are reported, 1 for partial/unreported/pending/no-device results,
and 2 for invalid/unreadable/inconsistent input. No exit code is a release gate
or proof of MIoT App parity. JSON is aggregate only, with no names, IDs, room
labels, raw provider responses, actual values, token paths or credentials.

## 🧭 字段级诊断 / Field-level diagnostics

New audit pages keep fixed `field_diagnostics` outcomes for sensor-only
appliance properties and validated switch channels. The matrix exports only
counts by public property or exact `switch_channel:SIID:PIID`, never observed
values, identifiers, error text or device names.

- `field_detail_counts`: `public_readable_property_not_declared` means the
  exact current public specification does not advertise that approved readable
  service/property, not proof of absent hardware. `public_property_ambiguous`,
  `provider_alias_missing`, `provider_alias_ambiguous`, and
  `public_spec_unavailable` describe separate metadata checks. An unverified
  property is **not requested**.
- `channel_receipt_counts`: total equals valid + missing + null + invalid
  + provider_error. A null/missing channel is not automatically a timeout.
  `property_receipt_counts` uses the same disjoint buckets for ordinary property
  receipts; metadata rejections are separate and not attempted reads. Both
  summaries appear per group and globally.
- `receipt_reconciliation` (aggregate and per group) explicitly accounts for
  **recorded diagnostics**, not all possible MIoT capabilities:
  `counted_diagnostics_total = channel_receipts_total + property_receipts_total
  + metadata_exclusions.total`. Metadata exclusions include
  `missing_or_ambiguous_property`, `unverified_numeric_metadata`,
  `unverified_enum_metadata` and `unverified_appliance_metadata`; they are
  excluded from `property_receipt_counts.total` and its missing/error buckets.
  They are not failed provider reads. For example 4 blocked metadata checks
  plus 2 returned property receipts are 6 recorded diagnostics, not 6 property
  requests.
- In the same section, `provider_errors_total = provider_errors_with_reason +
  provider_errors_without_reason`. The latter covers older evidence without
  secondary reason counts, not a classified timeout.
  `provider_reasons_by_scope` splits reported reason counts by exact channel,
  exact property, and unattributed (legacy/general field), retaining each
  recognized reason. A returned `unclassified` reason differs from an absent
  secondary reason; unattributed is not presumed to be channel failure.
- `provider_failure_reason_attribution_counts`: channel/property/unattributed
  totals reconcile with the all-error reason count; older pages and general
  properties without per-field evidence remain unattributed.
- `read_reason_counts`: `directory_reported_offline` means the fresh provider
  directory explicitly returned false, `directory_online_unknown` means no
  verified boolean, and `unavailable_or_query_failed` remains unresolved.
  None proves an appliance is physically offline; unavailable observations are
  not counted as sampled values. `gateway_query_failed` means the terminal
  did not obtain a validated reply; it is separate from a provider or
  directory-reported unavailable result.
- `read_failure_category_counts` is an independent, finite histogram of
  **affected device rows**, not distinct incidents or property receipts.
  Provider-side failures (including the gateway's optional SDK dependency)
  use `gateway_dependency_missing`, `gateway_dependency_incompatible`,
  `authorization_unverified`, `provider_timeout`, `provider_unreachable`,
  `provider_contract_mismatch`, `provider_response_invalid`,
  `provider_read_failed`, or `unclassified` only with
  `unavailable_or_query_failed`; it does not assert that credentials expired.
  Terminal-side failures use `gateway_read_failed` (link/read failed,
  specific cause unresolved) or `gateway_reply_invalid` (local reply
  validation failed), and have status `query_failed`. Neither proves
  an appliance is offline. Explicit directory-offline reports remain
  under `read_reason_counts`, not these failure categories. The matrix
  validates any supplied page count against row categories and aggregates
  both overall and per group. Older pages without this category evidence
  remain valid; missing category counts are not retroactively invented.
  A two-device failed batch and a failed singleton count two and one
  affected rows respectively; they add zero property/channel errors.
  Raw error text is neither copied nor classified by string guessing.
- For ordinary readable property requests and counted metadata exclusions,
  `field_kind=provider_property_receipt` distinguishes the exact fixed
  `property:<allowlisted-key>` field from a canonical typed observation.
  It supplies `field_diagnostic_sampled` and field reason counts, but
  deliberately leaves typed observations unsampled for the alias itself.
  Canonical output fields retain their separate typed observation counts.
  Where there is an explicit gateway mapping and the canonical observation
  was retained by the audit, the receipt must agree with that observation;
  absent sanitized values do not contradict a valid receipt. An attributed property
  error is not a channel error. Legacy generic
  property evidence without exact labels remains unattributed.

旧审计数据可继续使用，不重新访问上游、不补造字段归因。新字段必须与本设备的计数
及已保留的类型化状态一致；无法验证的字段诊断不应被计作有效证据。

## 🏡 全量只读验收 / Full enrolled-scope verification

Use a separate private directory per household and **one uninterrupted sweep**
per directory. Start at offset 0, follow `next_offset` once per page, verify
both completion flags and `audited_devices == enrolled_total`. Use existing
authorized loopback readers, bounded pages (1–5 devices), no extra retries
for unknown values. If the enrollment changes midway, retain the partial
snapshot separately; do not splice surveys. Report only aggregates, including
status/read reasons, read failure categories, channel and property receipt buckets, metadata exclusions,
provider reasons by scope, without_reason count, and the remaining
unattributed count; retain the original pages privately. Differences from a
previous survey may reflect provider availability or inventory changes, not
proof that a fault is repaired. A successful complete sweep can still return 1
if any device did not report. No control, permission change or credential export.

## 🔄 两次审计对照 / Offline comparison of two sweeps

Reuse the two already captured private audit directories. No new scan or
provider query is performed, and no authentication file is opened.
Use the same supported backend and scope; incompatible backends/scopes are
rejected. Repeat `--audit` for every current page and `--previous-audit`
for every earlier page (one household/sweep per input, do not reuse the same
page file in the two sweeps).

```sh
python3 capability_matrix.py \
  --previous-audit /absolute/private/previous/page0.json \
  --previous-audit /absolute/private/previous/page5.json \
  --audit /absolute/private/current/page0.json \
  --audit /absolute/private/current/page5.json
```

By default this is **cohort counts only**, never a same-device join. If the
owner has both sweep-time configurations, add both
`--previous-community-config /absolute/private/previous/config.json` and
`--community-config /absolute/private/current/config.json`. Both are required
for model/spec-version granularity; use neither for kind-only reporting.
If enrollment/config changed, use the separately captured corresponding
configuration rather than assigning the current model to the old audit.
A cohort that appears in only one sweep has a null opposing cohort rather
than an invented zero or a repair. Per-cohort count deltas are the observed
counts, not normalized improvement rates. Coverage flags explicitly expose
partial/filtered sweeps, enrolled and audited totals, missing rows, and
gateway-version changes. The top-level raw deltas and cohort-level status,
read-reason and whole-read/receipt-failure deltas are not evidence of causality.

- `timeout_classification` and `whole_read_timeout_classification` distinguish
  receipt reason `reported_timeout` from the whole-read category
  `provider_timeout`. Timeouts in both cohorts might refer to unrelated devices.
- `timeout_fields` uses exact approved per-field labels (including the
  switch `SIID:PIID` channel); it reports diagnostic count, timeout receipts
  and valid receipts from each snapshot. Missing classification or fewer
  sampled channels is not recovery. Legacy unattributed errors cannot be
  assigned to a particular field.
- `current_follow_up` summarizes the current explicit directory-offline
  rows, unknown/unavailable/query-failed rows, whole-read timeout rows and
  property/channel timeout counts for each cohort. These help the owner
  choose targeted bounded follow-up; they are not commands to poll again.

**Optional owner-attested exact local matching.** If the two configs come from
the same household and credential/enrollment identity, the owner may explicitly
add `--match-same-enrollment` to the above comparison with both configuration
arguments. This is an attestation, not detected account identity. The local
tool verifies equal configured home IDs, unambiguous private DID entries,
consistent enrolled counts and exact unchanged sampled row-ID + DID + full
model/specification/category/kind bindings. Invalid/changed/unverified model
bindings are not matched. Only the common audited rows are considered, even
if either sweep is incomplete. If the history or household identity cannot
be established, omit this option.

`exact_sampled_comparison` contains only aggregate status transitions and
matched/unmatched counts, by public model and specification version when
known. It emits no identifiers or stable pseudonyms, no token or state values.
A transition from directory-reported offline / unknown to reported proves
only a later reported observation. For an exact sampled field,
`timeout_in_both_exact_fields` identifies recurring reported timeouts,
`timeout_then_valid_receipt` a valid later receipt, and
`prior_timeout_field_not_resampled` an unresolved gap in evidence.
A later nonvalid diagnostic is not a recovered receipt. Whole-read timeouts
and field timeouts remain distinct. None proves an appliance physically
recovered, an upstream bug was repaired, or a control operation works.

Exit 0 in comparison mode means **both** matching scopes are fully represented
and all audited rows reported; 1 means partial/unreported/pending evidence,
not a refusal. Exit 2 means invalid/unreadable/inconsistent input. The
`--coverage` single-snapshot option is not mixed into two-sweep evidence.
All results remain aggregate-only but model/spec information and small cohort
counts can reveal what the household owns; review before sharing publicly.

## 📱 米家 App 人工对账 / Owner-operated App feature reconciliation

This optional offline workflow compares one existing owner-private audit
sweep and its exact owner-wide enrollment configuration with a manually
reviewed **feature visibility** checklist. It is useful for identifying
App features that the current gateway does not map or did not successfully
observe, particularly for AC units, curtains, air purifiers, vacuums and
single-/multi-channel switches and outlets. Switch-kind enrollment already
uses the fixed `switch` feature profile (including the `outlet` category);
it is not an unsupported App checklist category.
Do not sign into an account via this tool, read raw device data from the App,
press control buttons, or ask an AI to manipulate the device for this exercise.
The owner manually opens the normal App UI and checks whether the listed
feature exists. No current temperature, battery value, power state, room
name, screenshot, token or arbitrary notes should be recorded.

### 1. 创建本地私有清单 / Create a blank private worksheet

Use the already captured pages from one sweep and the matching original
owner configuration. Choose an **existing private directory** (POSIX 0700 /
owner-only NTFS ACL on Windows). The new worksheet uses only local enrollment
IDs, fixed feature labels, public-looking community model/specification
version when verified by the configured metadata, and blank review states.
It does not include raw DIDs, credentials, values, names or rooms.
The file is created exclusively; an existing file is never overwritten.
Its own private salted enrollment receipts bind exact configured identity
metadata (selected home for community, local device target, model/spec,
kind/category, applicable registry binding, and configured grant state).
These are stale-input consistency receipts—not authentication or proof
of actual device identity. Keep both local IDs and receipts private;
neither the receipt, salt, target nor ID is printed or exported.
If the enrollment, owner grants, or selected gateway configuration changes,
regenerate a new worksheet instead of editing the receipt or reusing old
audit evidence.

```sh
python3 capability_matrix.py \
  --audit /absolute/private/current/page0.json \
  --audit /absolute/private/current/page5.json \
  --app-owner-config /absolute/private/current/config.json \
  --new-app-checklist /absolute/private/current/app-checklist.json
```

The only stdout result is an aggregate template-created confirmation.
`app_feature_profile_counts` counts enrolled rows by the fixed prompt
profile in the template and reconciliation report. The counts include
switches and outlets even before any owner review and are not evidence of
hardware support or successful readings. Existing valid version-1 worksheets,
feature keys and private binding receipts remain unchanged.
The same config and read-only audit must be selected for the completed review.
Scoped/mismatched enrollment counts, ambiguous duplicate bindings, and
unexpected fields are refused. Partial audit pages of the exact owner roster
remain usable; unsampled devices stay explicitly unsampled. Simulation
fixtures are labeled simulation, not real household evidence.

若开关混合清单被拒绝，请先核对输入而不是删除开关行。命令仍返回
退出码 2，并在校验阶段输出固定的脱敏原因类别：
`app_owner_config_invalid`、`app_enrollment_kind_unsupported`、
`app_enrollment_category_kind_mismatch`、`app_audit_or_enrollment_invalid`、
`app_audit_scope_mismatch`、`app_enrollment_binding_invalid`、
`app_profile_unsupported` 或 `app_worksheet_stale_or_invalid`。
类别不包含私有 ID、原始设备属性或凭据。不完整的分页与仅筛选某类
设备的审计不同：前者仍可使用，后者若 `matching_total` 不等于
`enrolled_total` 则不能作为全屋 App 清单的审计输入。
文件权限或 JSON 读取失败仍返回通用拒绝提示。

### 2. 仅人工核对可见功能 / Review visibility, not device values or commands

Edit the worksheet **privately** using the fixed choices:

- Set `owner_attested_same_household_and_enrollment` to true only if the
  owner confirms the selected App household/credential and enrolled-device
  scope genuinely correspond to the saved audit and configuration.
  Do not infer matching identity from similar names, model labels or room.
- For each local enrollment ID, choose `app_device_status` from:
  `confirmed_same_device` (owner has positively matched the App device),
  `not_found_in_app` (owner looked but did not see that exact device),
  `identity_uncertain` or `unreviewed`. If unsure, keep it uncertain.
- Only for a `confirmed_same_device` row, replace each fixed feature's
  `unreviewed` with `visible_in_app` or `not_seen_in_app` after looking.
  Leave anything ambiguous unreviewed. "Not seen" is not a hardware
  unsupported claim. Feature names are review prompts, not proof of
  manufacturer support or the equivalence of App modes, ranges, units,
  discrete levels and numerical controls. In particular cooling temperature
  is not arbitrary HVAC control, and percentage fan-speed is not a mode
  or discrete fan-level mapping.
- For switches/outlets, the four prompts remain `power_read`,
  `multiple_channel_states_read`, `power_control` and
  `multiple_channel_controls`. Review only what is visible in the App.
  A single-channel switch does not need an affirmative multi-channel review:
  choose `not_seen_in_app` only after looking, or leave `unreviewed`
  if uncertain. Never record channel names or infer left/middle/right from
  SIID/PIID, and never press a switch to complete the review.
- Optional `app_only_kind_counts` records positive manual counts of App
  entries not enrolled in this gateway, by approved gateway kind (e.g.
  `"vacuum":1` or `"air_purifier":2`; use `"unknown"` when unsure). Do not
  add names/models/IDs or count a device again merely because its identity is
  uncertain. Set `app_inventory_review_complete` true **only** after the
  entire selected App inventory was manually reconciled with all enrolled
  rows, all enrolled identities are either confirmed or not found,
  and all App-only entries counted. An empty App-only map means zero only
  under that explicit completion attestation. Incomplete inventory is
  unknown, not a reported deficiency.
- Do not alter the schema, identity metadata, salt, local binding receipts
  or feature keys. The tool refuses unrecognized free-form fields/statuses.
  Neither an App-visible feature nor a config grant proves actual control.

### 3. 生成匿名对账结果 / Aggregate the completed worksheet

```sh
python3 capability_matrix.py \
  --audit /absolute/private/current/page0.json \
  --audit /absolute/private/current/page5.json \
  --app-owner-config /absolute/private/current/config.json \
  --app-checklist /absolute/private/current/app-checklist.json
```

The report contains anonymous groups by configured kind and, where
validated, community category/model/specification version, plus the
selected feature profile. The `device_status_cross_counts` and each
`app_visibility_gateway_cross_counts` keep owner App evidence separate
from the gateway audit, rather than asserting that two independent counts
refer to the same device. Exact local IDs are joined only within the
owner-attested roster and validated worksheet binding. Reported gateway
data is **the captured sample**, not live refreshed state.

Read evidence distinguishes typed observations, partial typed observations,
valid receipt without retained typed sample, metadata exclusions and checked
public-spec absence, provider errors, unavailable, unknown, unsampled,
and unimplemented community read mapping. For non-community backends the
current audit does not capture property values, so it honestly reports
`property_detail_not_audited_for_backend` rather than treating a detected
operation as readback. An unsupported gateway route does not prove an
unsupported product.

Switch-specific evidence is deliberately stricter than matching an arbitrary
boolean property. Only the `switch` **category** (not `outlet`) has the
community backend's exact multi-channel mapping. A recorded multi-channel
observation must have at least two distinct tuples and matching per-channel
receipts to count as `typed_observation_reported` (all sampled channels
valid) or `partial_typed_observation` (incomplete/unknown sample).
Older value-only samples with no matching field receipts remain
`channel_observation_without_complete_receipts`; a single tuple or no
recorded multichannel mapping is `multiple_channel_mapping_not_established`.
The multi-channel path never establishes whole-device power, even when every
observed boolean agrees: `power_read` is then
`device_wide_power_not_established_by_channel_receipts`. A separately
observed ordinary single-power property may still have its own typed
evidence. The anonymous App comparison exports neither channel tuples nor
values and makes no physical/control verification claim. These are
captured audit classifications, not a new public specification fetch or
independent proof of the real device's channel map.

Control evidence distinguishes detected, not detected, not sampled, unknown
or unavailable, unimplemented operation, and strictly read-only backend.
The separate `owner_config_permission_counts` reflects configured operation
allowlist and global writes state, not a newly granted permission or
effective credential access. The read-only audit never verified a control
credential: `current_read_token_verified_control_rows` and
`physically_verified_rows` are always zero. No actual action or permission
change occurs. To test safe physical control later, use a separately
authorized and specifically supported owner-operated procedure; do not run
anything from this comparison report.

A complete inventory total is emitted only under the explicit owner review
attestation. Neither App-only counts, unreviewed features, unknown reads nor
unimplemented routes are automatically a project defect. Incomplete
audit/owner review produces exit 1 (usable partial evidence); exit 0 means
the recorded inventory review, enrolled audit coverage and confirmed-device
feature review are complete—not that capabilities agree or physical control
passed. Exit 2 means refused input. Creating a blank worksheet successfully
returns 0. Use these flags separately from the two-sweep comparison and
provider coverage snapshot options. The aggregate still includes anonymous
model/feature/inventory counts that may reveal what a household owns; review
before sharing. Never share the worksheet or source audit/config files.

## 🧪 本地测试 / Verification

`python -m unittest -v test_capability_matrix` exercises real demo HTTP MCP
`mhome.py audit` -> private JSON -> matrix CLI, private input rejection,
deduplication, pagination gaps, model mismatch omission, typed states,
unreported values, failed-link/whole-read category reconciliation, finite
ordinary property receipt labels, separate reason basis receipt counts,
private owner App visibility worksheet / offline aggregate CLI, supported
appliance profiles, mixed lights/single and multichannel switches/outlets,
exact channel receipt evidence and no whole-device power inference,
stale/ambiguous identity, tampering and cross-scope refusal checks,
independent sweep/partial coverage comparisons,
owner-attested exact sampled transitions, unresolved field omissions,
adversarial identity/scope/reason rejection, and role/physical-verification
boundaries. No real Xiaomi
account, actual home appliance, remote write or App UI used.

## 🩺 设备覆盖复核 / Coverage review (v0.13.0)

Community matrix outputs `coverage_review` and each group's `coverage_action_counts`. One suggested next check is assigned to every audited row, with disjoint counts; the existing per-field receipts, reason and metadata exclusions remain separate. No extra network calls, no automatic retry, no control or configuration change. `unobserved_matching_rows` and `outside_matching_scope_rows` identify missing coverage separately, so partial pages cannot become a full-household success.

优先检查按证据归类：明确的网关依赖问题→隔离测试环境，授权报告→所有者检查已有授权，目录报告离线→设备在线性检查，读链路失败→连接诊断，报告超时→保留上游证据并选择性排查，其他上游错误→核对分类，规格缺失/别名冲突→核对精确公开规格，缺失/空值/类型错误→回执检查，未采样或旧证据不足→后续经授权收集，已报告且未计入问题→仅代表这份快照。不是根因判定，不建议重新扫码或重试设备，除非所有者明确选择。

For the purifier profile, raw fan-level and mode codes, typed temperature/humidity and filter receipts are separable; filter-life App feature visibility uses the existing worksheet key, without changing worksheet v1 or claiming App reconciliation. Older generic `property:` evidence remains accepted. For two homes, keep independent audit/config inputs and compare anonymous counts separately; do not join unrelated rosters or export private IDs.


## 🧭 私有设备复核清单 / Private device review worklist (v0.14.0)

For an existing **community_cloud** household, use the original owner-private audit JSON pages and matching full enrollment config. Partial pages are supported only when the audit matching scope is the full enrollment; missing rows are explicitly `not_sampled`. The existing owner App v1 worksheet is optional and must match the current enrolled bindings. Do not copy an unverified or stale worksheet to another home. No network, account, provider, or device access.

```sh
python3 capability_matrix.py \
  --audit /absolute/private/home/page0.json \
  --audit /absolute/private/home/page5.json \
  --app-owner-config /absolute/private/home/config.json \
  --new-review-worklist /absolute/private/home/review-worklist.json
```

If an existing reviewed v1 App checklist is available, add `--review-app-checklist /absolute/private/home/app-checklist.json`. This does not write or migrate the original worksheet. A new file inside an existing verified-private directory is required; an existing path, unsafe permissions, symlink, mismatched scope or stale App binding is refused. Successful creation exits 0 even with unresolved issues; invalid input exits 2. The worklist is advisory, **not an executable action list**.

- `next_check_counts` contains one disjoint next check for every enrolled row, including the separately unsampled rows. It reconciles with the original audited `coverage_review`. Prioritize environment, authorization, connection, directory offline, upstream timeouts/errors, verified specification/alias exclusions and missing receipts in that order.
- The private per-device rows contain only local enrollment ID, public-looking model/category labels and finite field diagnostics (including exact field timeout reason when captured). No raw error text, reading values, upstream DID, name, room, credentials, tokens or account lookup. Keep this file private. Only the anonymous counts go to stdout; they are counts of historical evidence, not new scans or proof of cause.
- If an App worksheet is supplied, the tool validates its exact local identity binding and owner attestation through the existing worksheet validator. Only confirmed same-device rows contribute App-visible feature evidence; unreviewed or ambiguous devices remain separate. Counts for read and control visibility are separate feature-row counts, not distinct devices or verified controls. A purifier `fan_speed_read` may now report `raw_level_code_reported_not_percentage` with a typed integer value and exact receipt, or `raw_level_observation_without_exact_receipt` for legacy observations. An enum code does not establish speed percentage, RPM, App equality or real action.
- 先在本地私密清单定位异常字段，再由所有者在米家 App 查看对应设备是否在线、功能是否可见；不按键、不批量重试、不刷新授权、不自动修复。上游超时与规格未声明的检查路径不同；历史超时不是当前故障或已验证根因。与其他家庭的历史记录分别核对。

`--new-review-worklist` cannot be combined with snapshot comparison, coverage input or the other App report modes. Existing audit, comparison and App worksheet schemas remain compatible. Output stays bounded by the existing private JSON limit.

### 🛡️ v0.15.0 · Exact offline enum recheck and review progress

For the exact `zhimi.airpurifier.v6` model and full URN `urn:miot-spec-v2:device:air-purifier:0000A007:zhimi-v6:1`, the [public MIoT specification](https://miot-spec.org/miot-spec-v2/instance?type=urn%3Amiot-spec-v2%3Adevice%3Aair-purifier%3A0000A007%3Azhimi-v6%3A1) declares SIID 2 / PIID 2 (fan-level) and PIID 3 (mode), each uint8 with values 0, 1, 2 (checked 2026-12-31). The offline matrix rejects any other code, including legacy observations without exact receipts. All raw purifier enums require strict bounded integer shape. Without the matching full model/spec enrollment, no exact enum recheck claim is made. No online metadata fetch; no extrapolation to another spec revision.

- `purifier_enum_recheck_counts` counts reported field observations, not devices or verified hardware: `exact_public_spec_enum_rechecked` or `shape_only_spec_not_rechecked`. Available in the community matrix, App report and worklist. Private worklist rows include only field-class labels, not the codes themselves. Exact enum membership does not establish source authenticity, current state or physical control.
- `owner_app_review_progress_counts` is one mutually exclusive progress bucket per enrolled row: no worksheet, unreviewed, identity uncertain, not found, confirmed features pending, or confirmed features reviewed. Separate `owner_app_confirmed_feature_counts` counts visible/not seen/unreviewed features only on same-device confirmed rows; never treat unresolved rows as missing features or coverage.
- 中文：仅精确型号/完整规格版本可获得二次枚举校验；没有对应规格的原始码仅通过形状检查，不推断档位含义。工作清单单独计数设备与功能复核进度，原 v1 表不变，不输出真实值、不访问设备。
