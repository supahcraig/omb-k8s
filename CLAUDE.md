# omb-k8s

A cloud-native benchmarking platform for Redpanda and Kafka-compatible clusters
using the OpenMessaging Benchmark (OMB) framework.

See `docs/architecture.md` for a full architectural reference before making
changes to the control plane, worker, Helm chart, or Terraform modules.

## Current environment

- **Cloud:** AWS (EKS)
- **Kubernetes namespace:** `omb`
- Use `kubectl -n omb` for all kubectl commands in this project.
- Use `helm install omb charts/omb -n omb ...` when deploying.

## Deliberate decisions not obvious from the code

**There is no global cluster setting. Clusters are targets.** A target
(`targets` table, `/api/targets`, the Targets page) is a named cluster: its
connectivity, its Prometheus scrape config and a display-only `zones` list.
Every run and sweep records `target_id` plus a `target_name` snapshot. The old
`cluster` and `prometheus` rows in `settings` are ignored and were deliberately
not migrated; do not read them or add a fallback to them.

**Anything that acts on a cluster must load the run's own target.** Topic
cleanup (`_delete_run_topics`) and the broker probe (`_load_broker_targets`) do
nothing when a run has no target or its target was deleted. Never fall back to
"the only target" or "the first target" there: that deletes topics on the wrong
cluster. The single-target default exists only when *creating* a run.

**`target_name` is a snapshot and `target_id` has no FK constraint**, so history
survives a rename or delete. Do not join runs to targets to display the name.

**Run topics are matched as `omb-r{run_id}-`, with the trailing dash.** Without
it, cleanup of run 2 also deletes run 20's topics.

**Scrape job names are generated from the target id (`redpanda-target-<id>`),
not its name,** and BYOC job names are checked for collisions at save. Prometheus
rejects the whole scrape config on a duplicate job name, which would stop every
target being scraped. The target's name travels in the `omb_target` label.

**Every Grafana dashboard query must filter on `omb_target=~"$omb_target"`.**
After replacing `charts/omb/dashboards/redpanda.json`, re-run
`scripts/dashboard_target_filter.py`; a test fails if a query is unfiltered.

**OMB only ever reads from the cluster manager.** The Redpanda cluster manager's
API has no login and can bring clusters up and down. `services/cluster_manager.py`
is the only code that calls it and its one request helper sends GET; never add
another verb or call it from anywhere else. Tests use the `cluster_manager`
fixture, which fails a test that sends anything but GET.

**Refresh of an imported target replaces only `bootstrap_servers`,
`scrape_targets` and `zones`.** A target imported from the cluster manager has
a `source` (JSON: `kind`, `cluster_id`, `cluster_name`, `refreshed_at`); one made
by hand has none and never calls the cluster manager. The name, TLS, SASL and
anything else the user edited are never overwritten. A refresh writes nothing
when the cluster is gone, not running or has no brokers; it keeps stored scrape
targets when the cluster reports none, keeps zones when it has no zone, and does
not touch BYOC scrape YAML. A `PUT` that omits `source` keeps the stored one.

**A refresh must never be the reason a run fails.** `refresh_for_launch` runs in
`create_run` and `create_sweep` before anything is stored, is bounded by
`LAUNCH_REFRESH_SECONDS`, and never raises: a failure is logged, stored as
`runs.launch_warning` (the run page shows it) and the run uses the stored values.
Because the driver YAML carries the brokers, it also rewrites `bootstrap.servers`
there, but only when the line still holds the target's old brokers; a value typed
by hand is kept, with a warning. A sweep refreshes once, when it is created,
because all of its runs are created then.

**A cluster's zones are `zones`, never `zone`.** The cluster manager sends a
`zones` list (one, three, or none while it holds no machines); `zone` is null for
a three-zone cluster and exists only for older callers. `cluster_zones` in
`services/cluster_manager.py` is the one place that reads them, falling back to
`zone` only when the `zones` key is missing (an older cluster manager). An empty
list on refresh keeps the stored zones.

**Run zones are labels, captured after the workers answer.** `target_zones` and
`worker_zones` on `runs` are set by `services/run_zones.py`, started from
`OmbRunner.start` once `_probe_workers` passes, as a background task bounded by
`CAPTURE_SECONDS` that never raises. A run must never fail or wait for it. Worker
zones are all of the pool's pods or nothing: one unknown worker zone stores null,
because a partial set could claim "one zone" wrongly. Null shows as "unknown".
The summary line is derived in the frontend (`lib/runZones.js`), not stored. Do
not break metrics down by zone, and do not change where workers run here.

**The control plane is told its own network; it does not discover it.**
Terraform outputs (`region`, `vpc_id`, `caller_cidrs`) go through `make deploy`
and `controlPlane.network.*` into `OMB_CLOUD`, `OMB_REGION`, `OMB_VPC_ID` and
`OMB_CALLER_CIDRS`. All are optional and default to empty ("unknown" in the UI):
local development and installs made before the outputs existed must still start
and still deploy, so `make deploy` falls back to empty for a missing output. Do
not make any of them required.

**`caller_cidrs` must be the narrowest correct ranges,** because the user pastes
them into the cluster manager and a caller there gets its whole API. AWS: the
private subnets, never the VPC range. GCP: the node subnet plus the pod range
read from the cluster (`cluster_ipv4_cidr`), not `var.pod_cidr`, which the
cluster is not told to use. Azure: the AKS node subnet, for information only
(the cluster manager does not run on Azure).

**Three names on the Settings page are fixed** because the cluster manager's own
screen and README use them: the section "This install's network", the field
"Cluster manager address", and "Settings, API callers" for the place in the
cluster manager. Do not reword them.

**The cluster manager Test reports a different network as information, not as an
error.** "Same network" is claimed only when cloud and VPC ID match exactly. A
peered network is legitimate and the two tools may format a VPC's ID differently.
The Test checks the address as typed, before it is saved, like the target form.

**SASL password is stored plaintext in SQLite.** Encryption was removed because
the password ends up in a k8s ConfigMap anyway — encryption provided no real
security benefit and caused runs to break silently after pod restarts due to
ephemeral key rotation. The targets API returns `sasl_password` in GET responses
so `DriverForm` can embed it directly in the generated YAML.

**`sampleRateMillis` defaults to 1000 ms in WorkloadForm.** OMB's own default is
10 000 ms. The UI overrides this to 1000 ms for better live chart resolution. Do
not revert to 10 000 — SEs can increase it manually for very long runs.

**The version is built into the image, never passed at deploy time.** The
Dockerfile's last stage takes `OMB_BUILD_VERSION`, `OMB_BUILD_COMMIT` and
`OMB_BUILD_TIME` as build args (OCI labels too) and `GET /api/meta` returns them
under `build`. The publish workflow decides "release or not": a push to `main`
whose `VERSION` tag is not yet on ghcr publishes `:<version>` and labels the
image `0.1.0`; anything else is `0.1.0+<sha7>`. `make image` labels
`…+<sha7>.local[.dirty]`; a plain `docker build` says `dev`. Do not add a chart
value or env override for these: it could claim a version the image is not.
Nothing checks a registry or GitHub at run time.

## Frontend design decisions

**DriverForm and WorkloadForm never own YAML display.** Both are pure form inputs
that call `onChange` with the built YAML string. The parent (NewRunPage) holds
`driverYaml`/`workloadYaml` state and renders the YAML textareas. Do not add a
YAML preview or override/lock mechanism back — `isOverride = true` caused all
fields to lock on re-open.

**The target picker lives on NewRunPage, not in DriverForm.** It defaults to
the target of the run being re-run, else the last target used
(`localStorage` key `omb_last_target_id`), else the only target. With several
targets and no history it starts empty on purpose, so a run is never pointed at
a cluster by accident. `SettingsContext` exposes `targets` / `hasTargets`; the
gate is "add a target first".

**Import opens `TargetForm` on an unsaved draft with a fresh `key`.**
`ClusterSection` and `PrometheusSection` read `initial` only when they mount, so
TargetsPage bumps `formKey` for every draft and after a form Refresh (which saves
and reopens the form on the refreshed target). `TargetForm` sends
`initial.source` back on save.

**The cluster and Prometheus form sections live in `components/TargetForm.jsx`**
(moved from SettingsPage). Each reports its config to the parent through
`onChange`; the Targets page saves the target as a whole. SettingsPage holds the
link to the cluster manager (this install's network, the cluster manager
address) and benchmark behaviour, which currently has nothing to configure.

**Copy buttons go through `lib/copyText.js`, not `navigator.clipboard` directly.**
The UI is served over plain HTTP, where browsers do not provide the clipboard
API; `copyText` falls back to a hidden textarea.

**New Run and New Sweep share a single page at `/runs/new`.** A pill toggle enables
the Parameter Sweep section. `/sweeps/new` redirects here for backward compatibility.
Do not add a separate sweep form page.

**Parameter Sweep axes are split into Driver (left) and Workload (right) panels.**
Axes stored separately in localStorage as `workloadAxes` and `driverAxes`. The old
format (single `axes` array with a `type` field) is migrated on first read.

**`RunDetailPage` sweep nav bar behavior.**
- Each pill computes cooling state independently from `prevRun.completed_at +
  sweep.cooldown_seconds` — do NOT use the shared `cooldownRemaining` state.
- `wsSignaledDoneRef` is only set when `wsHasDataRef` is true — guards against
  false auto-advance when `is_done()` returns true for unregistered run IDs.
- `activeRunIdRef` prevents stale async callbacks: every `loadRun`/`pollUntilFinished`
  captures `expectedId` and checks it after every `await`. This fixed auto-advance
  misfires when navigating between sweep runs.
- Sweep nav chips do NOT clear on same-sweep navigation — `run`/`sweepRuns`/`sweep`
  state is only cleared when `run.sweep_id` goes falsy.

**SQLite datetimes are naive UTC — always append `'Z'` before `new Date(ts)` in
JavaScript** to avoid local-timezone misinterpretation.

**Do NOT seed `warmupStartedAt` from `run.started_at` in `loadRun`.** `started_at`
is Job creation time (JVM init), not the moment warmup traffic begins.

**RunCharts does not show latency charts.** Per-second rolling-window P99 cannot be
reconciled with the cumulative HDR P99 in FinalizedCharts. Latency is owned entirely
by FinalizedCharts post-completion.

**Backlog chart is clamped to ≥ 0** in both `normalizeTimeseries` and inline in
`RunCharts` when building `chartPoints` from live WebSocket data.

**Library drawer (`components/LibraryDrawer.jsx`) — all buttons inside must carry
`type="button"`.** The drawer renders inside a `<form>` element; untyped buttons
default to `type="submit"`.

## Driver and Workload form internals

Both forms use a key/value row model (`{_id, key, value}` rows). Do not convert
back to fixed named inputs.

**DriverForm** common config is **always regenerated from the selected target**
(passed in as the `target` prop by NewRunPage), never from stored YAML, and is
rebuilt whenever the selection changes. Collapsed behind a twisty by default.
DriverForm does not read `SettingsContext`.

**`producerConfig`, `consumerConfig`, `topicConfig`** must remain Java Properties
strings. `_apply_params` in `routers/sweeps.py` special-cases these: dot-notation
keys like `producerConfig.acks` are written as `key=value` lines within the string,
not as nested YAML keys. Changing to YAML nesting causes `MismatchedInputException`.

Utility modules:
- `lib/driverFormUtils.js` — `DRIVER_OPTIONS`, `KNOWN_PROP_OPTIONS`, `parseDriverYaml`,
  `buildDriverYaml`, `deriveProtocol`, `buildCommonConfigFromCluster`
- `lib/workloadFormUtils.js` — `DEFAULT_*_ROWS`, `parseWorkloadYamlToRows`,
  `buildWorkloadYaml`, `parseWorkloadYaml`
- `lib/targetUtils.js` — `pickDefaultTargetId`, `readLastTargetId`,
  `rememberTargetId`, `parseZones`, `formatZones`

## Running tests

- Backend: `pytest` in `control-plane/`, with `requirements.txt` plus `pytest`
  and `pytest-asyncio` installed. `tests/conftest.py` points the app at a temp
  SQLite file and provides `db`, `client` and `make_target` fixtures; Kafka and
  Kubernetes are faked. CI does not run these.
- Frontend: `npm test` in `control-plane/frontend/` (vitest).

`parseWorkloadYaml` is re-exported from `workloadFormUtils.js` for use by
`RunDetailPage` — do not remove this re-export.

**Adding a smart dropdown to the driver form:** add one entry to `KNOWN_PROP_OPTIONS`
in `driverFormUtils.js` and a matching test in `driverFormUtils.test.js`. The
`PropertySection` component picks it up automatically.

## Future work specs

- `claude/hdr-live-latency.md` — live HDR P99 charts during a run
- `claude/ws-phase-events.md` — server-push phase events via WebSocket
