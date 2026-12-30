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

## 🧪 本地测试 / Verification

`python -m unittest -v test_capability_matrix` exercises real demo HTTP MCP
`mhome.py audit` -> private JSON -> matrix CLI, private input rejection,
deduplication, pagination gaps, model mismatch omission, typed states,
unreported values, failed-link/whole-read category reconciliation, finite
ordinary property receipt labels, independent sweep/partial coverage comparisons,
owner-attested exact sampled transitions, unresolved field omissions,
adversarial identity/scope/reason rejection, and role/physical-verification
boundaries. No real Xiaomi
account, actual home appliance, remote write or App UI used.
