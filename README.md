# OMB on Kubernetes

A cloud-native benchmarking platform for Redpanda and Kafka-compatible clusters
using the [OpenMessaging Benchmark](https://github.com/redpanda-data/openmessaging-benchmark)
framework. Runs OMB workers as scalable Kubernetes pods, orchestrated through a
control-plane UI. Replaces the previous Terraform + Ansible approach.

The cluster being benchmarked (Redpanda or Kafka) is always external: OMB
benchmarks existing clusters and never provisions them. Clusters made by the
companion [Redpanda cluster manager](https://github.com/supahcraig/redpanda-cluster-manager)
can be imported straight from it, and OMB keeps their changing broker addresses
up to date by itself. See [Using OMB with the Redpanda cluster manager](#using-omb-with-the-redpanda-cluster-manager).

Multiple benchmark runs can execute concurrently against the same target cluster.
Each concurrent run uses a dedicated worker pool created by the SE from the
OMB Cluster page. A Gantt timeline page shows overlapping runs side by side.

## Overview

<p align="center"><img src="docs/images/architecture.svg" alt="An OMB install: the laptop runs make infra and make deploy once. OMB's cluster has a control-plane node pool (control plane, Prometheus and Grafana, a driver Job per run, the Cluster Autoscaler) and an autoscaling worker pool with one worker per node, plus more pools for concurrent runs. Workers send Kafka traffic to a cluster in a peered VPC, or to a cluster made by the Redpanda cluster manager in OMB's own VPC, whose API OMB only reads." width="100%"></p>

<p align="center"><img src="docs/images/run-lifecycle.svg" alt="Starting a run in six steps: choose a target, refresh it from the cluster manager if it was imported, claim a worker pool, start the driver Job, warm up and measure, then finish: results parsed, pool released, topics deleted. If the refresh fails the run starts with the stored addresses and says so." width="100%"></p>

<p align="center"><img src="docs/images/connections.svg" alt="During a run: workers reach the target's seed brokers over Kafka; OMB's Prometheus scrapes the brokers' metrics port; the driver Job drives the workers over HTTP port 9080; you reach the UI and Grafana through load balancers for allowed addresses only; the control plane uses the Kafka admin API and reads from the cluster manager with GET only." width="100%"></p>

**Which version is running** is at the foot of the UI's left-hand menu, and in
`GET /api/meta` under `build`. Hover over it for the full commit and when the
image was built. It reads:

- `v0.1.0 · 689fbf7`: the release 0.1.0 (the `VERSION` file), built from commit `689fbf7`.
- `v0.1.0+689fbf7`: commit `689fbf7`, built after 0.1.0 was released, or on a branch.
- `v0.1.0+689fbf7.local` (`.dirty` with uncommitted changes): an image you built yourself with `make image`.
- `dev build`: anything else, such as a plain `docker build`.

A release is: change `VERSION` and merge to `main`. The publish workflow then also
tags the image `:<version>`, once; a version already published is never replaced.

## Prerequisites

- Terraform >= 1.5
- kubectl >= 1.27
- Helm >= 3.12
- AWS CLI / gcloud / az (depending on cloud)
- Docker (for local worker image builds only)

Cloud credentials configured for your target cloud.

## Deployment

### Quick start (any cloud)

After creating `terraform/<cloud>/terraform.tfvars` from the example file, one
command provisions the cluster, fetches credentials, installs the chart and
prints the UI and Grafana addresses:

```bash
make up CLOUD=gcp        # or aws, azure
```

| Command | What it does |
|---------|--------------|
| `make up` | `infra` + `kubeconfig` + `deploy` + `urls` |
| `make infra` | `terraform init` + `apply`. Run it once after pulling a change that adds Terraform outputs (for example `caller_cidrs`); it only adds outputs |
| `make deploy` | Install or upgrade the chart. Safe to re-run: keeps the worker count, the scrape config and the addresses allowed to reach the UI, and passes in this install's network (cloud, region, VPC ID, caller ranges) from Terraform |
| `make refresh` | Restart the control plane so it pulls the newest image. Enough when only the code changed; when the chart changed, use `make deploy` |
| `make allow-me` | Allow your current public IP to reach the UI (after changing networks) |
| `make urls` / `make status` | Print the UI and Grafana addresses / show nodes, pods and services |
| `make env` | Print the `export KUBECONFIG=...` line for your own shell |
| `make image` | Build a control plane image of your own (not pushed). Its UI shows `<version>+<commit>.local` |
| `make down` | Uninstall the chart, wait for load balancers to be released, then `terraform destroy` (asks for the cluster name first) |

Every target takes `CLOUD=aws|azure|gcp` (default `gcp`) and uses the kubeconfig
at `terraform/<cloud>/kubeconfig`, so it never touches the cluster your
`~/.kube/config` points at. Pass `TFVARS=<file>` to use a tfvars file kept
elsewhere. The targets wrap the manual steps below, which still work.

### AWS (EKS)

```bash
cd terraform/aws
cp terraform.tfvars.example terraform.tfvars
# Edit: region, vpc_cidr, availability_zones, target_vpc_id, target_cidr
# cluster_name is optional — omit to auto-generate (e.g. omb-relaxed-lemur)
export KUBECONFIG=$(pwd)/kubeconfig
terraform init && terraform apply
$(terraform output -raw kubeconfig_command)
cd ../..

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts && helm repo update
helm dependency build charts/omb
# helm_install_command pre-fills all AWS-specific values (region, cluster name, CA role ARN, your IP)
terraform -chdir=terraform/aws output -raw helm_install_command | bash

# AWS returns a hostname (not an IP); DNS propagation takes ~1 min
kubectl get svc omb-control-plane -n omb -o jsonpath='{.status.loadBalancer.ingress[0].hostname}'
kubectl get svc omb-grafana -n omb -o jsonpath='{.status.loadBalancer.ingress[0].hostname}'
# Grafana default login: admin / admin
```

### GCP (GKE)

```bash
cd terraform/gcp
cp terraform.tfvars.example terraform.tfvars
# Edit: project_id, region, zone, target_network, target_cidr
# cluster_name is optional — omit to auto-generate (e.g. omb-relaxed-lemur)
export KUBECONFIG=$(pwd)/kubeconfig
terraform init && terraform apply
$(terraform output -raw kubeconfig_command)
cd ../..

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts && helm repo update
helm dependency build charts/omb
helm install omb charts/omb -n omb --create-namespace \
  -f charts/omb/values-gcp.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/gcp output -raw terraform_operator_ip)/32"

# GCP returns an IP address
kubectl get svc omb-control-plane -n omb -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
kubectl get svc omb-grafana -n omb -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
# Grafana default login: admin / admin
```

### Azure (AKS)

```bash
cd terraform/azure
cp terraform.tfvars.example terraform.tfvars
# Edit: resource_group_name, location, target_vnet_id
# cluster_name is optional — omit to auto-generate (e.g. omb-relaxed-lemur)
export KUBECONFIG=$(pwd)/kubeconfig
terraform init && terraform apply
$(terraform output -raw kubeconfig_command)
cd ../..

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts && helm repo update
helm dependency build charts/omb
helm install omb charts/omb -n omb --create-namespace \
  -f charts/omb/values-aks.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/azure output -raw terraform_operator_ip)/32"

# Azure returns an IP address
kubectl get svc omb-control-plane -n omb -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
kubectl get svc omb-grafana -n omb -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
# Grafana default login: admin / admin
```

### Upgrading

Prefer `make deploy CLOUD=<cloud>`. The manual commands below do not pass in
this install's network, so the Settings page would show it as "unknown" and
the cluster manager link would have no caller ranges to offer. To add them by
hand, also pass `--set-string controlPlane.network.cloud=<cloud>`,
`controlPlane.network.region`, `controlPlane.network.vpcId` and one
`controlPlane.network.callerCidrs[i]` per range from `terraform output
caller_cidrs`.

Always supply both `-f` flags explicitly — do not use `--reuse-values`. When a
cloud values file has an explicit entry (e.g. `clusterAutoscaler.region`), it
silently overwrites reused values from the previous install.

```bash
# AWS
helm upgrade omb charts/omb -n omb \
  -f charts/omb/values-aws.yaml \
  --set clusterAutoscaler.clusterName=$(terraform -chdir=terraform/aws output -raw cluster_name) \
  --set clusterAutoscaler.region=$(terraform -chdir=terraform/aws output -raw region) \
  --set clusterAutoscaler.roleArn=$(terraform -chdir=terraform/aws output -raw cluster_autoscaler_iam_role_arn) \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/aws output -raw terraform_operator_ip)/32"

# GCP
helm upgrade omb charts/omb -n omb \
  -f charts/omb/values-gcp.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/gcp output -raw terraform_operator_ip)/32"

# Azure
helm upgrade omb charts/omb -n omb \
  -f charts/omb/values-aks.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/azure output -raw terraform_operator_ip)/32"
```

### Adding a cluster to benchmark (a target)

A **target** is a named cluster that runs can be pointed at. An install starts
with none, and a run cannot start until one exists.

Open **Targets → Add target** after deployment. Give it a name, enter one or
more broker addresses, then enable TLS and SASL as required by the cluster.
Redpanda Cloud always requires both. Optionally add broker metrics endpoints on
the Prometheus tab. Click **Test connection**, then **Save**.

Add one target per cluster. Every run and sweep records the target it used, and
with separate worker pools two runs can execute at the same time, one against
each target. See [docs/running-benchmarks.md](docs/running-benchmarks.md).

For a cluster made by the Redpanda cluster manager, use **Targets → Import
from cluster manager** instead of typing its addresses (see below).

## Using OMB with the Redpanda cluster manager

The [Redpanda cluster manager](https://github.com/supahcraig/redpanda-cluster-manager)
is a separate app that brings Redpanda clusters up and down. OMB benchmarks
them. The two are separate installs that work together like this:

<p align="center"><img src="docs/images/cluster-manager.svg" alt="OMB and the cluster manager. Spinning up: bring up OMB, install the cluster manager into OMB's VPC, link them on both Settings pages, bring up a cluster, import it. Linking: OMB's caller ranges go into the cluster manager's API callers, and its private address comes back into OMB's Cluster manager address. Every run refreshes an imported target with GET calls. Spinning down: delete the clusters, delete the callers, uninstall the cluster manager, then tear down OMB." width="100%"></p>

- **They share a network.** The cluster manager is installed *into OMB's VPC*,
  so OMB's workers reach its clusters directly. That decides the order: **OMB
  goes up first and comes down last.**
- **OMB reads from the cluster manager; it never changes anything there.** OMB's
  backend only ever sends GET requests to the cluster manager's API, which has
  no login and can bring clusters up and down.
- **You link them once, by hand,** on each app's Settings page. Each screen
  shows what the other one needs, with copy buttons.
- **Broker addresses change at every bring-up** (they are pod IPs). OMB
  refreshes an imported target from the cluster manager when each run or
  sweep starts, so you never re-enter them.

### Spinning up

1. **Bring up OMB** (this repo):

   ```bash
   make up CLOUD=aws        # or gcp
   ```

2. **Install the cluster manager into OMB's VPC** (in the cluster manager repo).
   On AWS:

   ```bash
   make install CLOUD=aws VPC=$(terraform -chdir=../omb-k8s/terraform/aws output -raw vpc_id)
   ```

   On GCP, set `vpc_id` to OMB's network in its `terraform/install/terraform.tfvars`,
   with OMB's node and pod ranges in `reserved_cidrs` and `default_client_cidrs`,
   then `make install`. Its README has the details.

3. **Link them** (once per pair of installs):
   1. In OMB, open **Settings**. **This install's network** lists OMB's cloud,
      region, VPC ID and caller ranges (on AWS, the private subnets; on GCP, the
      node subnet and the pod range).
   2. In the cluster manager, open **Settings, API callers** and add each of
      those ranges as a caller. A caller gets the cluster manager's whole API,
      so add only these ranges, nothing wider.
   3. A minute or two later the cluster manager shows its private address
      there. Paste it into OMB's **Cluster manager address**, click **Test**,
      then **Save**. If Test fails, it lists what to check, in order.

4. **Bring up a cluster** in the cluster manager.

5. **Import it** in OMB: **Targets → Import from cluster manager**, choose the
   running cluster, review the filled-in form, **Save**. Then run benchmarks
   against it as usual.

### Day to day

- **Bringing a cluster down and up again needs nothing in OMB.** The next run
  or sweep refreshes the target's seed brokers, scrape targets and zone before
  it starts, and rewrites `bootstrap.servers` in that run's driver YAML. A plain
  **Re-run** of an older run works.
- **If the cluster is down, or the cluster manager cannot be reached,** the run
  still starts with the stored addresses (and usually fails to connect), and
  its page shows **Target not refreshed at launch** with the reason. A refresh
  is never itself the reason a run fails.
- **Refresh** on a target's row (or in its form) does the same on demand and
  shows what changed. Only the brokers, scrape targets and zone are replaced;
  a target's name, TLS, SASL and other edits are kept.
- **Brokers typed into a run's driver YAML by hand are kept.** The run says so
  in its warning.

### Spinning down

**Cluster manager first, then OMB.** OMB cannot delete its VPC while the cluster
manager's subnets and NAT are still in it.

1. In the cluster manager, **delete every cluster** and wait for each to finish.
2. In its **Settings, API callers**, **delete the callers** and wait until it
   shows no address (this removes its private load balancer).
3. **Uninstall the cluster manager:** `make uninstall CLOUD=aws` (or
   `make uninstall` on GCP) in its repo.
4. **Tear down OMB:** `make down CLOUD=aws` here.

`make down` deletes OMB's database with the cluster: run history, targets and
the cluster manager address all go. When you bring both back up, OMB has a new
VPC, so the cluster manager is installed into it afresh and the link (step 3
above) is made again.

## Scaling Workers

Workers are a StatefulSet. Scale them non-destructively through the UI or with
Helm:

```bash
# AWS
helm upgrade omb charts/omb -n omb \
  -f charts/omb/values-aws.yaml \
  --set clusterAutoscaler.clusterName=$(terraform -chdir=terraform/aws output -raw cluster_name) \
  --set clusterAutoscaler.region=$(terraform -chdir=terraform/aws output -raw region) \
  --set clusterAutoscaler.roleArn=$(terraform -chdir=terraform/aws output -raw cluster_autoscaler_iam_role_arn) \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/aws output -raw terraform_operator_ip)/32" \
  --set worker.replicas=8

# GCP
helm upgrade omb charts/omb -n omb \
  -f charts/omb/values-gcp.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/gcp output -raw terraform_operator_ip)/32" \
  --set worker.replicas=8

# Azure
helm upgrade omb charts/omb -n omb \
  -f charts/omb/values-aks.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/azure output -raw terraform_operator_ip)/32" \
  --set worker.replicas=8
```

Each benchmark-worker node (m5.4xlarge / n2-standard-16 / Standard_D16s_v3)
runs exactly 1 worker pod (due to `hostNetwork: true` — workers bind port 9080 on
the host, so two workers on the same node would conflict). The Cluster Autoscaler
adds a new node for each additional worker pod.

Do not change worker instance types or JVM settings to increase throughput.
The correct response to needing more throughput is more worker pods.

## Tearing Down

If the Redpanda cluster manager is installed in OMB's VPC, uninstall it first;
see [Spinning down](#spinning-down).

`make down CLOUD=<cloud>` runs the sequence below in the right order. It also
deletes the control plane's database (run history and targets). By hand:

```bash
# Uninstall the Helm release first and wait ~2 minutes for AWS/GCP/Azure
# to fully deprovision the LoadBalancer(s) before running terraform destroy.
# Skipping this causes terraform destroy to fail with dependency errors on
# the VPC/subnets while ELB ENIs are still attached.
helm uninstall omb -n omb

# Then destroy the Kubernetes cluster and VPC
cd terraform/<cloud>
terraform destroy
```

**Important:** Terraform state is local. Do not delete your local state
directory until after `terraform destroy` completes successfully.

## Documentation

| Guide | Description |
|-------|-------------|
| [Deployment: AWS (EKS)](docs/deployment-aws.md) | Step-by-step EKS provisioning and Helm install |
| [Deployment: GCP (GKE)](docs/deployment-gcp.md) | Step-by-step GKE provisioning and Helm install |
| [Deployment: Azure (AKS)](docs/deployment-azure.md) | Step-by-step AKS provisioning and Helm install |
| [Running Benchmarks](docs/running-benchmarks.md) | Targets, linking to and importing from the cluster manager, workloads, single runs, sweeps, concurrent workloads |
| [Concurrent Workloads](docs/concurrent-workloads.md) | Complete reference for single runs, sweeps, and concurrent workloads with worker pools |
| [Scaling Workers](docs/scaling-workers.md) | How to scale worker pods mid-engagement |
| [Architecture](docs/architecture.md) | Component diagram, worker discovery, run lifecycle |
| [Teardown](docs/teardown.md) | Safe cleanup — Helm uninstall and terraform destroy |

## Worker Image

See [worker/README.md](worker/README.md) for local build and test instructions.
