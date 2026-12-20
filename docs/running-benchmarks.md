# Running Benchmarks with omb-k8s

A practical guide for Solutions Engineers running customer engagements.

## Prerequisites

- omb-k8s deployed to a k8s cluster (EKS, GKE, or AKS) — see the deployment guide for your cloud
- VPC peering active between the omb-k8s cluster and the target Redpanda/Kafka cluster
- LoadBalancer address for the control plane UI (output from `helm install`)
- Seed broker address(es) and SASL credentials for the target cluster

---

## UI overview

The control plane is a React SPA. A sticky left sidebar handles all navigation:

```
┌─────────────────────┐
│  omb-k8s            │
├─────────────────────┤
│ Benchmark Runs      │
│   New Run           │
│   Sweeps            │
│   Workload Library  │
│   Timeline          │
├─────────────────────┤
│ Infrastructure      │
│   Targets           │
│   OMB Cluster       │
│   Settings          │
├─────────────────────┤
│                     │
│ Workers: ● 3/3      │
│ [3] [Scale]         │
└─────────────────────┘
```

The **worker scaling control** at the bottom of the sidebar shows current worker
count and readiness. You adjust worker count here without redeploying.

---

## Section 1: Adding a target

A **target** is a cluster you benchmark: a name, how to connect to it, and
optionally how to scrape its metrics. A new install has no targets, and a run
cannot start until you add one. Add one target per cluster; you can keep as many
as you like and choose between them on each run.

Go to **Targets** (sidebar, Infrastructure group) → **Add target**.

- **Name** is shown on every run and is the value of the `omb_target` label on
  that cluster's metrics in Grafana.
- **Zones** is optional free text (for example `us-east-1a, us-east-1b`). It is
  for your reference only; nothing acts on it yet.

On the **Cluster Connectivity** tab, type each broker address and press Enter to
add it as a chip, or paste a comma-separated list. Enable TLS and SASL as
required by your cluster. Redpanda Cloud always requires both; self-managed
clusters vary.

```
┌──────────────────────────────────────────────────┐
│ Name: [byoc-us-east-1      ] Zones: [us-east-1a] │
│                                                  │
│ Cluster Connectivity | Prometheus                │
│                                                  │
│ Seed Brokers                                     │
│ [seed-1234.abc.fmc.ppd.cloud.redpanda.com:9092] │
│                                                  │
│ [✓] Enable TLS                                   │
│ [✓] Enable SASL   Mechanism: SCRAM-SHA-256       │
│ Username: [your-sasl-username                  ] │
│ Password: [••••••••••••••••••••••••••••••••••••] │
└──────────────────────────────────────────────────┘
```

When SASL is enabled, choose the mechanism that matches your broker config
(SCRAM-SHA-256, SCRAM-SHA-512, or PLAIN).

**Test connection**, next to Save, checks that the control plane can reach the
brokers with what is in the form right now, before anything is saved. Click
**Save** when it passes. The same button on the list re-tests a saved target.

The **Broker metrics** column on the list shows what the in-cluster Prometheus
reports for each target: **✓ Scraping** once metrics are arriving, **✗ Not
scraping** with Prometheus' error (a wrong password shows up here), **Waiting
for Prometheus to pick up the change…** for a minute or two after a scrape
config is added or changed, or **Not set up**. While waiting, Prometheus is
still reporting on the old config, so its last result is deliberately hidden.
**Test connection** on the list checks both: the Kafka brokers, and the
target's metrics endpoint, which the control plane fetches directly with the
address and credentials from the scrape config. That answers at once, without
waiting for Prometheus. The Test button inside the form checks the brokers
only.

**Editing and deleting.** Editing a target changes what future runs use. Past
runs keep the target name they were created with, even after a rename or a
delete. A target cannot be deleted while a pending or running run, or a running
sweep, is using it.

**Choosing a target for a run.** The New Run page has a **Target** picker at the
top. It starts on the last target you used. The Driver form's connection settings
(the collapsed *Common Config* section) are always built from the selected target
and are rebuilt when you change the selection.

> The generated driver YAML is what the benchmark actually connects with. If you
> edit the connection settings in the Driver YAML box by hand, the run will go
> where the YAML says, while topic cleanup and the Grafana label still follow the
> selected target. Change the target instead of editing the brokers.

**Benchmarking two clusters at once.** Create a second worker pool on the OMB
Cluster page, then launch one run per target, each on its own pool. Each run
cleans up only its own topics, on its own target.

### Linking to the cluster manager

If your clusters are made by the Redpanda cluster manager, link the two tools so
OMB's backend can read from it. The link is set up once per install, on the
**Settings** page. You carry three things between the two screens by hand, and
each screen shows what the other one needs, with a copy button.

1. In OMB, open **Settings**. The section **This install's network** shows this
   install's cloud, region, VPC ID and its ranges, one per line.
2. In the cluster manager, open **Settings, API callers** and add each of those
   ranges as a caller. A caller there gets the cluster manager's whole API, which
   has no login and can bring clusters up and down, so add only these ranges and
   nothing wider.
3. A minute or two after the first caller is added, the cluster manager shows
   its private address in the same place (for example `http://10.3.0.9`).
4. Back in OMB, paste it into **Cluster manager address**, click **Test**, then
   **Save**. `http://` is added and a trailing slash dropped for you.

**Test** tests what is typed, before it is saved. On success it shows the cluster
manager's cloud, region and VPC ID beside this install's. It says "same network"
only when the cloud and VPC ID match exactly. If they differ it shows both and
says so, which is not an error: a peered network is legitimate, and the two tools
may write the same VPC's ID differently.

When Test fails it says what failed (the address's name is not found yet, the
connection was refused, it timed out, or something answered that is not a cluster
manager) and then what to do, in order.

On AWS the private address is a load balancer name, and for the first few minutes
after the cluster manager shows it, that name is not found. Test says so: wait
two or three minutes and test again. If it is still not found after ten minutes,
check that the whole address was copied. Nothing about ranges or networks needs
changing for this. What to do, in order:

1. Check the address is the private one shown in the cluster manager, Settings,
   API callers.
2. Add this install's ranges there as callers.
3. If a caller was just added, wait a minute or two and test again.
4. On GCP, confirm the cluster manager and this install are in the same region:
   its private address only answers callers in its own region.

The address only works if OMB's network can route to it: the same VPC, or a
peered one.

If **This install's network** shows "unknown", the values were not passed in at
deploy time. Run `terraform apply` (it only adds outputs) and then
`make deploy CLOUD=<cloud>`. OMB only ever reads from the cluster manager; it
never changes anything there.

### Importing a cluster from the cluster manager

Once the link works, you no longer copy a cluster's brokers and scrape targets
across by hand.

<p align="center"><img src="images/cluster-manager.svg" alt="OMB and the cluster manager: spinning up, linking the two Settings pages, the refresh every run does, and spinning down." width="100%"></p>

1. On the **Targets** page, click **Import from cluster manager**. If no
   Cluster manager address is set, it sends you to Settings instead.
2. The cluster manager's clusters are listed with their zones (one, or three
   for a cluster spread over three zones). Only running ones can be chosen;
   the rest are shown with their state. A cluster that is already a target says
   which one.
3. Choosing one opens the target form filled in, **not saved**: the name from
   the cluster, all of its zones, its seed brokers and scrape targets, TLS and SASL off
   (its clusters use neither). Review it, click **Test connection** if you like,
   then **Save**.

An imported target shows where it came from and when it was last refreshed.

**Refresh.** A cluster manager cluster's broker pods get new addresses each time
it is brought up. **Refresh** (on the target's row, or **Refresh from cluster
manager** in its form) fetches the cluster again and replaces only the seed
brokers, the scrape targets and the zones, then says what changed. The name, TLS,
SASL and anything else you edited are kept. Refresh changes nothing, and says
why, when the cluster is gone, is not running, or has no brokers yet. It also
keeps the stored scrape targets if the cluster reports none, keeps your zones if
the cluster reports none (it has none while it holds no machines), and leaves BYOC scrape YAML alone. Refresh from the form
saves straight away and reloads the form, so other unsaved changes there are
lost.

**Runs refresh by themselves.** When a run or a sweep starts against an
imported target, OMB refreshes the target first, so a cluster that was brought
down and up again since the last run just works. The run's driver YAML gets the
new brokers in `bootstrap.servers` when that line still holds the target's old
brokers; if you typed different brokers into the YAML, they are kept and the run
says so. A sweep refreshes once, when it starts, for all of its runs. This is
best effort: if the cluster manager cannot be reached, or the cluster is not
running, the run starts anyway with the stored addresses and its page shows
**Target not refreshed at launch** with the reason. A refresh is never the
reason a run fails.

---

## Section 2: Scaling workers

Workers are the pods that actually generate and consume messages. More workers =
more aggregate throughput capacity.

Use the **worker scaling control** at the bottom of the sidebar:

```
Workers: ● 3/3   [3]  [Scale]
```

- The readiness badge shows `ready / desired` — wait until both numbers match
  before running a benchmark
- Type the desired replica count and click **Scale** — pods are added or removed
  non-destructively (no restart of existing pods)
- Each worker pod runs on its own node (m5.4xlarge on AWS, n2-standard-16 on GCP)
  with dedicated network interfaces — the Cluster Autoscaler provisions new nodes
  automatically when you scale up

**Rule of thumb:** start with the number of workers that gives you 2–4x your
target producer rate in available headroom. If worker CPU is saturated during a
run, add more workers rather than changing instance types.

Check worker pod health at any time on the **OMB Cluster** page (Infrastructure
group). Each pod row shows a health dot and a restart button.

---

## Section 3: Using the Workload and Driver Library

The **Workload Library** page (**Benchmark Runs → Workload Library**) has two tabs:
**Workloads** and **Drivers**. Both contain bundled entries (read-only) and any
custom entries you have saved.

```
┌─────────────────────────────────────────────────────────────────┐
│ [Workloads]  [Drivers]                                          │
├────────────────────────────────────┬────────────┬───────────────┤
│ Name                               │ Tags       │ Actions       │
├────────────────────────────────────┼────────────┼───────────────┤
│ throughput-1k-messages             │ 1KB 16part │ [Use] [Clone] │
│ latency-small-payload              │ 64B 1K/s   │ [Use] [Clone] │
├────────────────────────────────────┼────────────┼───────────────┤
│ kafka-acks-1-throughput            │ Kafka acks=1 lz4 512KB │ [Use] [Clone] │
│ redpanda-acks-all-strict           │ Redpanda acks=all min.isr=3 │ [Use] [Clone] │
└────────────────────────────────────┴────────────┴───────────────┘
```

- **Use** — navigates to New Run with the workload or driver pre-filled
- **Clone** — copies the entry to a new custom entry you can rename and modify
- **Create** — build a workload or driver from scratch and save it for reuse

### In-page library drawer

You don't need to leave the New Run page to browse or apply a library entry. Each
form panel has a **Browse library** button in its header. Clicking it opens a
right-side drawer:

```
┌──────────────────────────────────┐
│ Driver Library              [✕]  │
├──────────────────────────────────┤
│ BUNDLED                          │
│ ┌────────────────────────────┐   │
│ │ Kafka Acks 1 Throughput ▶  │   │
│ │ Kafka  acks=1  lz4  512KB  │   │
│ └────────────────────────────┘   │
│ ┌────────────────────────────┐   │
│ │ ▼ Kafka Acks All Durable   │   │
│ │ name: Kafka                │   │
│ │ driverClass: io.openmessag │   │
│ │ ...                        │   │
│ │         [Use this config]  │   │
│ └────────────────────────────┘   │
│ CUSTOM                           │
│ No custom drivers yet.           │
│ Open Library to create one.      │
└──────────────────────────────────┘
```

Click an entry to expand a YAML preview, then click **Use this config**. If the
form already has content, a confirmation prompt fires before overwriting. The
drawer closes and the form re-loads with the selected config — no navigation, no
lost state.

---

## Section 4: Running a single benchmark

Go to **Benchmark Runs → New Run**.

### New Run page layout

```
┌─────────────────────────────────────────────────────────┐
│  Run name: [customer-baseline-acks-all         ]        │
│  Projected load: 100 MB/s                   [Launch]    │
├──────────────────────────┬──────────────────────────────┤
│  Driver          (blue)  │  Workload         (green)    │
│  Bootstrap servers       │  messageSize: 1024           │
│  [10.0.1.10:9092]        │  producerRate: 100000        │
│  TLS [ ]  SASL [ ]       │  producers: 4                │
│  topicConfig:            │  consumers: 4                │
│  [                     ] │  subscriptions: 1            │
│  Topics: 1               │  sampleRateMillis: 1000      │
│  Partitions: 16          │  warmupDuration: 60          │
│                          │  testDuration: 300           │
├──────────────────────────┼──────────────────────────────┤
│  Driver YAML             │  Workload YAML               │
│  (read-only preview)     │  (read-only preview)         │
└──────────────────────────┴──────────────────────────────┘
```

### Driver form fields

| Field | Description |
|-------|-------------|
| Bootstrap servers | From the selected target |
| TLS | From the selected target |
| SASL / credentials | From the selected target |
| topicConfig | Java Properties format: `key=value` one per line. Example: `retention.ms=600000`. Leave blank unless you need to override topic defaults. |
| Topics | Number of topics to create for the benchmark |
| Partitions | Partition count per topic |

> **topicConfig format note:** Use `key=value` (Java Properties), not `key: value`
> (YAML). Using YAML syntax here will cause the run to fail at startup.

### Workload form fields

| Field | Description |
|-------|-------------|
| messageSize | Payload size in bytes |
| producerRate | Target messages per second (aggregate across all producers) |
| producers | Number of producer threads |
| consumers | Number of consumer threads |
| subscriptions | Number of consumer subscriptions |
| sampleRateMillis | How often OMB logs a stats line (default: 1000 ms = 1/second). Increase for very long runs if log volume is a concern. |
| warmupDurationSeconds | Pre-benchmark warmup period — stats are not recorded during warmup |
| testDurationSeconds | How long the actual benchmark runs |

### Launching and monitoring

Click **Launch**. The page navigates immediately to the **Run Detail** page.

```
┌──────────────────────────────────────────────────────────┐
│ customer-baseline-acks-all          Status: ● warmup     │
├──────────────────────────────────────────────────────────┤
│ Live log                                                  │
│ > 2026-05-28T10:01:04Z Starting warm-up traffic...       │
│ > 2026-05-28T10:02:04Z Pub rate: 98234 msg/s...          │
│ ...                                                       │
├──────────────────────────────────────────────────────────┤
│  Throughput (MB/s)    │  Latency (ms)                    │
│  [chart]              │  [chart: p50/p99/p999]           │
├──────────────────────────────────────────────────────────┤
│  Worker CPU (%)       │  Worker Memory (GiB)             │
│  [chart: per-pod]     │  [chart: per-pod]                │
└──────────────────────────────────────────────────────────┘
```

**Status badge phases:**

| Badge | Meaning |
|-------|---------|
| `initializing` (purple) | JVM and worker setup in progress |
| `warmup` (blue) | Warmup traffic running; stats not recorded yet |
| `running` (green) | Benchmark traffic running; stats being recorded |
| `completed` | Run finished; final metrics available |
| `failed` | Run failed; check the live log for the error |

The live log panel streams OMB output in real time. Final aggregated metrics
(p50/p99/p999 latency, throughput, total messages) appear below the charts when
the run completes.

### Where the workers and the cluster were

Every run records two lists when it starts using its workers: the zones of its
worker pods, and its target's zones (after the refresh at launch). The run page
shows both, with one line summing them up:

| Line | Meaning |
|------|---------|
| Workers and cluster in the same zone | One-zone cluster, all workers in that zone |
| Workers in one of the cluster's 3 zones | Three-zone cluster, all workers in one of its zones |
| Workers in a zone the cluster is not in | Every byte crosses zones |
| Workers spread over N zones | Some workers' traffic crosses zones |
| Zones unknown | Nodes could not be read, the target has no zones, or the run is from before this was recorded |

The runs list, the sweep page and the timeline show a short form of the same
line (hover for the full one). It is a label only: nothing about the run
changes, and no metric is broken down by zone. Before you launch, New Run shows
one informational line when the selected pool's workers are spread over several
zones or are in a zone the cluster is not in; it does not stop the run.

To benchmark a three-zone cluster from workers in a single zone, set
`worker_zone` at install time to one of the cluster's zones.

---

## Section 5: Running a parameter sweep

A parameter sweep runs the same benchmark multiple times, varying one or more
parameters across a defined set of values. Use sweeps to answer questions like:
"How does p99 latency change as producer rate increases from 100k to 1M msg/s?"

### Setting up a sweep

On the **New Run** page, enable the **Parameter Sweep** toggle at the top of the
page. The sweep section expands:

```
┌──────────────────────────────────────────────────────────────┐
│ [✓] Parameter Sweep                                          │
│ Cooldown between runs: [30] seconds                          │
├────────────────────────────────┬─────────────────────────────┤
│ Driver Axes                    │ Workload Axes               │
│ Field: [-- select --  ▼] [Add] │ Field: [producerRate ▼][Add]│
│                                │ Values:                     │
│                                │ [100000] [500000] [1000000] │
└────────────────────────────────┴─────────────────────────────┘
```

- **Cooldown:** seconds to wait between runs (allows brokers and workers to settle)
- **Driver Axes:** vary driver-side parameters (e.g., `acks`, `producerConfig.linger.ms`)
- **Workload Axes:** vary workload parameters (e.g., `producerRate`, `messageSize`)

Add values to an axis by typing a value and pressing Enter. Multiple axes produce
the Cartesian product of all value combinations.

### Monitoring sweep execution

After clicking Launch, you land on the first run's detail page. A sweep nav bar
appears above the page header:

```
┌─────────────────────────────────────────────────────────┐
│ ● run-1 (100k)  ○ run-2 (500k)  ○ run-3 (1M)           │
│ ↑ current                                               │
└─────────────────────────────────────────────────────────┘
```

- Pills are colored by status (running = green, pending = gray, completed = blue, failed = red)
- When the current run completes, the page auto-advances to the next run
- A cooldown countdown badge appears between runs

### Reviewing sweep results

The **Sweeps** list (**Benchmark Runs → Sweeps**) shows each sweep's best publish
P99 and best end-to-end P99 across all its runs — a quick indicator of whether a
sweep is worth investigating further without opening it.

Click a sweep to open the **Sweep Detail** page. It shows a sortable comparison
table with a sticky two-row header — the top row groups the sweep parameter columns
under a "Sweep Parameters" superheading:

```
┌────┬────────┬────────────────────────┬──────────┬────────┬────────┐
│    │        │    Sweep Parameters    │          │        │        │
│    │ Run    │ producerRate │  acks   │  MB/s    │ p99    │ p999   │
├────┼────────┼──────────────┼─────────┼──────────┼────────┼────────┤
│ ☐  │ run-1  │ 100,000      │ 1       │  97.4    │  4.8   │  12.3  │
│ ☐  │ run-2  │ 500,000      │ 1       │ 489.2    │  9.1   │  28.7  │
│ ☐  │ run-3  │ 1,000,000    │ 1       │ 891.6    │  42.0  │ 145.2  │
└────┴────────┴──────────────┴─────────┴──────────┴────────┴────────┘
```

Click any row to open that run's detail page with full charts and logs.

### Sweep visualizations

Use the checkboxes to select runs for visual comparison (up to 10 at a time).
Two chart types appear above the table:

**Percentile curves** — one line per selected run, x-axis is percentile (nines
scale), y-axis is latency in ms. Shows how tail latency diverges across parameter
values.

**Heatmap** — each column is a run, each row is a percentile bucket (p50 through
p999); color intensity maps to latency value. Good for spotting which runs have
high tail latency at a glance.

The **Select all** checkbox at the top selects the 10 best-performing runs (by
publish P99). A warning fires if you try to select more than 10 — rendering
hundreds of chart series degrades browser performance.

---

## Section 6: Running concurrent workloads

Concurrent workloads let you run multiple benchmarks simultaneously against the
same target cluster. Common use cases:

- **Mixed-workload characterization:** one high-throughput producer workload running
  alongside a latency-sensitive workload to measure interference
- **Background load + sweep:** a sustained baseline workload running continuously
  while you sweep a second workload's parameters
- **Multi-tenant simulation:** reproducing a production environment where multiple
  applications share the same cluster

### Step 1: Create an additional worker pool

The default `omb-worker` pool is always available and covers single-run usage.
To run workloads concurrently, you need a second (or third) pool — one per
simultaneous run.

Go to **OMB Cluster** (sidebar, Infrastructure group) and use the
**Create Worker Pool** form:

```
┌─────────────────────────────────────────────────────┐
│ Create Worker Pool                                   │
│                                                      │
│ Pool name:  [latency-pool                         ]  │
│ Replicas:   [3]                                      │
│                                              [Create] │
└─────────────────────────────────────────────────────┘
```

After clicking **Create**, the new pool appears in the Worker Pools table with
status `provisioning`. The Cluster Autoscaler adds a new node for each replica
(one worker per node, due to `hostNetwork: true`). On AWS this takes ~5–10 minutes
for a cold node start. Wait until the status transitions to `ready` before
launching a run against the pool.

```
┌──────────────────────────────────────────────────────────────────────────┐
│ Worker Pools                                                              │
├───────────────┬────────────────┬──────────┬────────────┬─────────────────┤
│ Pool          │ StatefulSet    │ Replicas │ Status     │ Claimed By      │
├───────────────┼────────────────┼──────────┼────────────┼─────────────────┤
│ default       │ omb-worker     │ 3/3      │ ready      │ —               │
│ latency-pool  │ omb-worker-... │ 3/3      │ ready      │ —               │
└───────────────┴────────────────┴──────────┴────────────┴─────────────────┘
```

### Step 2: Select the pool when launching a run

On the **New Run** page, a **Worker Pool** dropdown lets you choose which pool
to use:

```
┌─────────────────────────────────────────────────────┐
│  Worker Pool: [latency-pool  ▼]                      │
│  Run name:    [latency-characterization           ]   │
│  ...                                    [Launch]      │
└─────────────────────────────────────────────────────┘
```

- The dropdown auto-selects the pool if only one `ready` pool exists
- If no `ready` pool exists, the launch button is blocked with:
  "No worker pools are available. Create one on the Cluster page before launching a run."

Launch as normal. The HTTP response returns immediately with `status="pending"`.
Once the pool is claimed, the run transitions to `running` automatically.

### Step 3: Monitor concurrent runs on the Timeline

The **Timeline** page (**Benchmark Runs → Timeline**) shows all runs as a Gantt
chart. Each bar spans from run start to completion; in-progress bars extend to the
current time with a pulsing animation. Bars are colored by phase: gray
(initializing), blue (warmup), green (benchmark).

Use the timeline to verify that concurrent runs overlapped as intended and to
compare their relative durations at a glance.

**Navigation:** scroll wheel zooms (centered on cursor); click and drag pans.
Preset buttons (1h, 3h, 6h, All) jump to common time windows. Clicking a bar
navigates to that run's detail page.

### Pool lifecycle

```
provisioning → ready → in_use → ready
                                  │
                                  └── (SE deletes from Cluster page)
```

- A pool enters `in_use` when a run claims it and returns to `ready` when the run
  completes or is cancelled
- Non-default pools can be deleted from the Cluster page when they are `ready`
- The **default** pool (`omb-worker`) is permanent and is never deleted

### Managing pools on the Cluster page

From **OMB Cluster → Worker Pools**:

- **Scale** — change replica count while the pool is `ready` (not while `in_use`)
- **Delete** — tears down the StatefulSet and Service; enabled only on non-default
  pools in `ready` state

### Cancelling a concurrent run

Cancelling a run from the Run Detail page cleans up its k8s Job and ConfigMap.
The worker pool returns to `ready` immediately — you can then either launch another
run against it or delete it from the Cluster page if it is no longer needed.

---

## Section 7: Prometheus metrics

Prometheus is deployed with omb-k8s and needs no setup for worker metrics. It
collects worker CPU, memory and network metrics every 15 seconds during runs;
these power the per-pod charts on the Run Detail page, one line per pod (e.g.,
`worker-0`, `worker-1`, `worker-2`). This is useful for spotting uneven load
distribution across workers.

If Prometheus is unreachable, the collector silently no-ops — runs complete
normally but the per-pod charts will not have data.

### Broker metrics, per target

Broker metrics are optional and are set on each target: **Targets → Edit →
Prometheus** tab.

- **Scrape Targets** (self-hosted): the brokers' metrics addresses, comma-separated
  (`broker-1:9644,broker-2:9644`). They are scraped on `/public_metrics`.
- **Scrape Config YAML** (Redpanda Cloud / BYOC): paste the scrape job from the
  Redpanda Cloud console, including its `basic_auth`. One job or a list of jobs.
  Each `job_name` must be unique across all targets; a save that reuses another
  target's job name is rejected.

Every series scraped for a target carries the label `omb_target="<target name>"`.
Renaming a target changes the label on new samples; samples already stored keep
the old name.

### Grafana

The bundled **Redpanda Ops Dashboard** has a **Target** dropdown at the top. Pick
one target to see only that cluster, or several to compare. *All* shows
everything, including any series without the label.

The **Grafana ↗** link on a run or sweep page opens the dashboard on that run's
time range with its target already selected.

---

## Section 8: Interpreting results

### Key metrics

| Metric | What it means |
|--------|---------------|
| **Throughput (MB/s)** | Actual data throughput: `msgs/s × messageSize ÷ 1,048,576` |
| **Publish rate (msg/s)** | Actual producer throughput; compare to your target rate |
| **p50 latency** | Median end-to-end latency. Most messages experience this. |
| **p99 latency** | 99th percentile latency. Key for SLA conversations. |
| **p999 latency** | 99.9th percentile. Worst-case tail; identifies outlier events. |

### What good looks like

- **p99 < 10 ms** for most Redpanda workloads under normal load
- **Publish rate within 5% of target** — if actual rate is much lower, something
  is constraining throughput (brokers, network, or worker capacity)
- **Worker CPU well below 100%** — if workers are CPU-saturated, add more workers
  (use the scaling control in the sidebar) rather than changing instance types

### Common failure patterns

**Run fails immediately (status goes straight to `failed`)**

Check the live log for the error. Most common causes:
- **Stuck worker pod:** Go to **OMB Cluster**, find the pod with a red health dot,
  and click the restart button. After the pod recovers, retry the run.
- **Bad seed broker address:** Run **Test connection** on the Targets page and verify
  the target's address is reachable from the omb-k8s cluster (check VPC peering is active).
- **TLS/SASL misconfiguration:** A wrong mechanism or wrong credentials causes an
  immediate authentication failure in the OMB log.

**Throughput much lower than expected**

1. Confirm seed brokers and TLS/SASL settings are correct
2. Verify VPC peering routes are active (run a `kubectl exec` into a worker pod and
   `curl` or `nc` the broker address on port 9092)
3. Check the broker side — the cluster may be under-provisioned for the target load

**High p999 latency (tail latency spikes)**

- **GC pressure:** check the Worker Memory chart — if memory climbs to the heap
  limit and drops sharply, GC pauses are likely. Add more workers to reduce per-pod
  load.
- **Broker-side pressure:** high partition count, under-replicated partitions, or
  I/O saturation on the broker nodes. Check Redpanda/Kafka metrics on the broker side.
- **Network saturation:** worker CPU normal but throughput is capped — you may be
  hitting node NIC bandwidth limits. Add more workers to spread load across more nodes.

**Publish rate saturates below target**

Add more workers. Each OMB worker pod handles a share of the producer and consumer
threads. If the current workers are CPU- or network-bound, the aggregate rate
plateaus regardless of the target rate setting. Scale up, wait for the readiness
badge to show all workers ready, then rerun.

---

## Section 9: Tips for common engagement scenarios

### Establishing a throughput ceiling

1. Start with 3 workers and a moderate `producerRate` (e.g., 200k msg/s)
2. Run a sweep on `producerRate` with values stepping up until throughput stops
   tracking the target rate (e.g., 200k, 400k, 800k, 1.2M)
3. The point where actual throughput diverges from target rate is the cluster ceiling
   at that message size and configuration

### Latency characterization

1. Set `producerRate` to a steady, sustainable load (well below ceiling)
2. Vary `messageSize` in a sweep (e.g., 100, 1024, 4096, 65536 bytes)
3. Compare p99 and p999 across message sizes — useful for showing latency impact
   of large payloads vs. small payloads

### Testing acks sensitivity

Set up a sweep on the driver parameter `acks` with values `0`, `1`, `all`.
This is a driver-side parameter — add it as a Driver Axis. The sweep shows the
throughput and latency tradeoff across acks settings.

> **Note:** `acks` is set in `producerConfig` in the driver YAML as Java Properties
> format: `acks=all`. When adding it as a sweep axis, use the field name
> `producerConfig.acks` in the Driver Axes panel.

### Warmup and test duration guidelines

| Run type | warmupDurationSeconds | testDurationSeconds |
|----------|-----------------------|---------------------|
| Quick sanity check | 30 | 60 |
| Standard benchmark | 60 | 300 |
| Sustained load test | 120 | 1800 |
| Long-running stability | 120 | 7200+ |

Increase `sampleRateMillis` (e.g., to 5000 or 10000) on runs longer than 30
minutes to keep log volume manageable. This does not affect the accuracy of final
aggregated metrics (p50/p99/etc.) — only the resolution of the live chart.

---

## Troubleshooting reference

| Symptom | Where to look | What to do |
|---------|---------------|------------|
| Worker health dot red | OMB Cluster page | Click restart; wait for pod to recover |
| Run fails with "worker returned 500" | Run Detail log | Restart the offending worker pod |
| PVC stuck in Pending | `kubectl -n omb get pvc` | Check StorageClass exists; EBS CSI addon required on EKS |
| Settings not persisting across pod restarts | PV mount | Verify PersistentVolume is bound: `kubectl -n omb get pv` |
| Settings shows "unknown" under This install's network | Values not passed at deploy | `terraform apply`, then `make deploy CLOUD=<cloud>` |
| Cluster manager Test fails | Caller ranges, address, or routing | Follow the numbered steps the Test shows; see "Linking to the cluster manager" |
| Run page says "Target not refreshed at launch" | The cluster manager was unreachable, or the cluster was not running, when the run started | The run used the target's stored addresses. Bring the cluster up, click **Refresh** on the target, and run again |
| Charts show no Prometheus data | Run Detail | Check the Prometheus pod is running: `kubectl -n omb get pods` |
| "Add a target first" on New Run | Targets page | Add the cluster you want to benchmark |
| Grafana panels are empty for a target | Targets → Prometheus tab | Add the brokers' metrics endpoints; check the Target dropdown in Grafana |
| Run shows `Target: —` | Run Detail | The run was created before targets existed |
| Sweep auto-advance not happening | Run Detail sweep nav | Check that all workers are healthy before launching |
