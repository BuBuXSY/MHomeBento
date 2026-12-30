# 📜 Local event history / 本地状态历史

MHomeBento's existing [state observer](STATUS_WATCH.md) emits only foreground
read-only reports. The optional new `event_history.py` turns a **finite,
owner-invoked** watch session into a small offline history report. It never
connects to a gateway itself, starts a service or polling, requests credentials,
calls a device action, or sends a message to any destination.

**It does not enable community-cloud polling or replace Mi Home's cloud history,
notification service or event subscription.** The watcher still uses its existing
backend, scope, debounce, authorization and sample limits. Re-check those limits
before running it; no new MCP tools or permissions are exposed.

## 🧪 Try with the demo first

Run a demo gateway using the [README](README.md) instructions from a private
owner terminal. Capture the single readiness report in memory:

```sh
python3 status_watch.py --once --jsonl --token-file ./demo-config/read.token |
  python3 event_history.py capture
```

A report contains separate simulation and non-simulation groups, chronological
bounds of emitted records, categorical transition counts, watcher health
transition counts and UTC day counts. An empty stream means **no received
records**, not healthy devices, no outage, or zero changes in the actual home.
First readings and changes that do not meet the watcher confirmation threshold
are deliberately absent. Input records are untrusted reports, not
authenticated physical-device evidence. Add `--pretty` after `capture` or
`review` for a bilingual emoji summary; the default remains structured JSON.

## 💾 Optional local archive / 可选私有归档

Only specify an output path when you want to keep local history. Use a
new absolute path in a private, existing physical directory, outside Git
and any shared/synchronized folder. The parent and resulting file must satisfy
the same owner-only permissions as MHomeBento private configuration.

Linux/macOS, for example (Bash or Zsh):

```sh
# A new dedicated directory, never shared or placed inside Git.
umask 077
mkdir -m 700 "$HOME/.mhome-event-history"
HIST="$(cd "$HOME/.mhome-event-history" && pwd -P)"
set -o pipefail
python3 status_watch.py --watch --device living_room_light \
  --interval 60 --max-polls 10 --jsonl --token-file ./demo-config/read.token |
  python3 event_history.py capture --out "$HIST/session-001.json"
python3 event_history.py review --input "$HIST/session-001.json"
```

Replace the example device ID privately with an exact authorized enrolled ID;
use a matching read-only token and backend permitted by the watcher. For Windows
use `python -X utf8`, a new absolute path under an already-created owner-only
local NTFS private directory, and check both processes' exit results. The archive
tool refuses an already existing target; it never appends or overwrites. Use
a new filename each session.

Capture is a finite-session tool, not a crash-durable background logger. It
validates all input before creating any archive. An upstream process that
fails or stops early may still leave a finite, valid but incomplete stream;
check its exit status (for example, pipefail on Bash/Zsh). A report or archive
does not assert a complete observation interval. Use `--max-polls` on the
watcher to end naturally; interrupted or over-limit capture can terminate
without saving. No automatic pruning, retention, upload, or deletion is
performed. The owner controls how long files are retained.

### 🔒 Privacy and bounds

- Only exact existing JSONL watcher schemas are accepted. Arbitrary strings,
  additional fields, duplicate keys, NaN, false physical-verification claims
  and malformed UTC timestamps are rejected.
- Maximum 2,000 records, 4,096 bytes per input line and 4 MiB total input/archive.
  Offline review revalidates all records, rejects untrusted fields, symlinks,
  hardlinks and non-private files, and does not read any credential or device.
- The archive removes device IDs; no room/device names, serial numbers,
  tokens, network addresses, sensor measurements or original responses are
  saved. It retains a UTC timestamp and bounded categorical observation per
  event. These may still reveal household activity patterns; keep the archive
  private. Do not merge sessions from different homes and interpret those
  aggregates as unique devices or physical usage.
- Simulation cannot be combined with non-simulation counts. Unknown,
  unavailable and offline remain distinct from off. A readiness report is not
  a control receipt. The review never asserts device counts, exact outage
  duration, causal attribution, completeness or independent physical check.

## 🧭 Scene, automation and consumables boundary

Existing `mhome.py scenes` lists locally configured fixed scenes, and the
HTTP MCP gateway offers read-only scene preview without an execution ticket.
Scene execution still needs the existing independent control token and
specific consent; the stdio bridge does not forward previews or writes.
This history tool neither imports actual Mi Home scenes nor edits/triggers
automation, performs remote writes or turns an observation into an action.

Existing explicit read-only audit may show verified filter lifetime or
remaining days for exact supported device models. Not all models return these
fields; unknown is not zero. This tool intentionally records categorical
state and readiness only, not sensor/consumable measurements. Actual Mi Home
scene synchronization, notification delivery, complete cloud event history,
persistent subscriptions, consumable alerts and device-specific actions remain
future work requiring supported interfaces, actual capabilities and authorization.

## ✅ Verification

`python3 -m unittest -v test_event_history test_status_watch` exercises actual
local HTTP MCP demo readiness, watcher-to-capture CLI and offline review;
schema validation, privacy, simulation separation, finite bounds, exclusive
private archives, refusal of malformed input and existing watcher safeguards.
Nothing in these tests logs in to a real Mi Home account or controls a real
device. Native Windows ACL and real OpenWrt runtime remain platform/owner
acceptance boundaries.
