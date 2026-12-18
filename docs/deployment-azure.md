# Deploying omb-k8s on Azure (AKS)

This guide walks through deploying the omb-k8s benchmarking platform on Azure Kubernetes Service for a single customer engagement. You will provision an AKS cluster with Terraform, install the Helm chart, configure connectivity to your target Redpanda or Kafka cluster, and run your first benchmark.

---

## 1. Prerequisites

The following tools must be installed and configured on your local machine before you begin.

- **Terraform** ≥ 1.5 — [install](https://developer.hashicorp.com/terraform/install)
- **Azure CLI** (`az`) — [install](https://learn.microsoft.com/en-us/cli/azure/install-azure-cli)
- **kubectl** — [install](https://kubernetes.io/docs/tasks/tools/)
- **Helm** ≥ 3.12 — [install](https://helm.sh/docs/intro/install/)
- **git**

Authenticate with Azure before proceeding:

```bash
az login
```

Verify you are targeting the correct subscription:

```bash
az account show --query "{name:name, id:id}" -o table
```

To switch subscriptions:

```bash
az account set --subscription "<subscription-id>"
```

---

## 2. Clone the repo

```bash
git clone https://github.com/supahcraig/omb-k8s.git
cd omb-k8s
```

All commands in this guide assume your working directory is the repo root unless otherwise noted.

---

## 3. Create your engagement tfvars file

```bash
cd terraform/azure
cp terraform.tfvars.example terraform.tfvars
```

Open `terraform/azure/terraform.tfvars` in an editor and fill in your values:

```hcl
# Azure resource group for all engagement resources.
resource_group_name = "omb-acme-20240101-rg"

# Azure region. Use: az account list-locations --output table
location = "eastus"

# cluster_name is optional — leave commented out to auto-generate (e.g. omb-relaxed-lemur).
# cluster_name = "omb-acme-20240101"

# Address space for the new VNet. Must not overlap with the target cluster VNet.
vnet_address_space    = ["10.2.0.0/16"]
subnet_address_prefix = "10.2.0.0/20"

# Resource ID of the Redpanda/Kafka VNet to peer with.
# For Redpanda Cloud: obtain this from the console (Networking tab).
# Format: /subscriptions/<sub-id>/resourceGroups/<rg>/providers/Microsoft.Network/virtualNetworks/<vnet>
# Leave empty ("") to skip VNet peering.
target_vnet_id = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/redpanda-rg/providers/Microsoft.Network/virtualNetworks/redpanda-vnet"

tags = {
  project    = "omb-benchmarking"
  customer   = "acme"
  managed_by = "terraform"
}
```

**VNet address space:** Choose a CIDR that does not overlap with the target cluster's VNet. Non-overlapping CIDRs are required for VNet peering to succeed.

**`target_vnet_id`:** Full Azure resource ID of the target cluster's VNet. For Redpanda Cloud, find this in the console under Networking. Leave as `""` to skip peering.

> **Keep this file out of git.** `terraform.tfvars` is gitignored by default. Never commit a filled-in tfvars file.

---

## 4. Run Terraform

> **Shortcut:** from the repo root, `make up CLOUD=azure` runs steps 4–7 in one
> command (Terraform apply, credentials, Helm install, print addresses). The
> manual steps below do the same thing. See the README for the other targets.

```bash
# Still inside terraform/azure/
terraform init
terraform apply
```

Type `yes` when prompted. Provisioning an AKS cluster typically takes 8–12 minutes.

After apply completes, note the outputs:

```bash
terraform output cluster_name
terraform output kubeconfig_command
```

> **Terraform state is local.** There is no remote state backend. Do not delete the `terraform/azure/terraform.tfstate` file until after you have run `terraform destroy` at the end of the engagement. If you lose state, the cluster will need to be destroyed manually via the Azure portal.

> **AKS node pool renaming:** The `default_node_pool` in this module is named `controlplane`. If a previous engagement used a different name, renaming it forces destruction and recreation of the entire AKS cluster. Do not attempt an in-place upgrade — re-deploy fresh.

Return to the repo root when done:

```bash
cd ../..
```

---

## 5. Configure kubectl credentials

Set `KUBECONFIG` to an engagement-specific file **before** running `get-credentials`. This isolates the new cluster from any existing entries in `~/.kube/config`.

```bash
export KUBECONFIG=$(pwd)/kubeconfig
```

Use the pre-formatted command from Terraform output:

```bash
az aks get-credentials \
  --resource-group omb-acme-20240101-rg \
  --name omb-acme-20240101 \
  --file $(pwd)/kubeconfig
```

Verify the connection:

```bash
kubectl get nodes
```

You should see nodes for both the `controlplane` and `workers` node pools.

> **Remember to re-export `KUBECONFIG` in every new shell session** for this engagement:
> ```bash
> export KUBECONFIG=/path/to/omb-k8s/kubeconfig
> ```

---

## 6. Install the Helm chart

Add the Prometheus community Helm repository (one-time per machine):

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
```

Download chart dependencies into `charts/omb/charts/`:

```bash
helm dependency build charts/omb
```

Install the chart into the `omb` namespace:

```bash
helm install omb charts/omb -n omb --create-namespace \
  -f charts/omb/values-aks.yaml \
  --set "controlPlane.allowedCIDRs[0]=$(terraform -chdir=terraform/azure output -raw terraform_operator_ip)/32" \
  --set-string controlPlane.network.cloud=azure \
  --set-string controlPlane.network.region=$(terraform -chdir=terraform/azure output -raw region) \
  --set-string controlPlane.network.vpcId=$(terraform -chdir=terraform/azure output -raw vpc_id) \
  --set-json "controlPlane.network.callerCidrs=$(terraform -chdir=terraform/azure output -json caller_cidrs)"
```

The `controlPlane.network.*` values tell the control plane its own cloud, region,
VPC and the ranges its pods call from; the Settings page shows them under
**This install's network**. They are optional: without them that section shows
"unknown". `make deploy CLOUD=azure` passes them for you.

Grafana default login: **admin / admin**. Override at install time if desired:
`--set kube-prometheus-stack.grafana.adminPassword=<password>`

The AKS values file sets:

| Value | Setting |
|-------|---------|
| `storage.storageClassName` | `managed-premium` |
| `worker.resources.cpu` | `15` |
| `worker.resources.memory` | `58Gi` |

Wait for all pods to reach Running status:

```bash
kubectl get pods -n omb --watch
```

Press `Ctrl-C` when all pods show `Running` or `Completed`.

---

## 7. Get the UI and Grafana addresses

Azure LoadBalancer services expose an IP address (not a hostname). There are two external services after install.

Retrieve both:

```bash
# Control plane UI
kubectl get svc omb-control-plane -n omb \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}'

# Grafana
kubectl get svc omb-grafana -n omb \
  -o jsonpath='{.status.loadBalancer.ingress[0].ip}'
```

It may take 2–3 minutes for Azure to assign external IPs after the Services are created. If a command returns empty output, wait a moment and retry.

- Control plane UI: `http://<control-plane-ip>/`
- Grafana: `http://<grafana-ip>/` — login with `admin` / `admin` (default)

The Redpanda dashboard is pre-loaded under **Dashboards → Redpanda** in Grafana.

---

## 8. Add the cluster to benchmark (a target)

A **target** is a named cluster that runs are pointed at. A new install has none,
and a run cannot start until one exists. Open the UI, click **Targets** in the
left sidebar, then **Add target**. Give it a name, then fill in the
**Cluster Connectivity** tab:

| Field | Value |
|-------|-------|
| Seed brokers | One or more broker addresses. Type each one and press Enter. Redpanda Cloud: single bootstrap server (e.g. `seed-abc123.us-east-1.aws.redpanda.cloud:9092`). Self-managed: one address per broker. |
| TLS | Enable if the cluster requires it. Redpanda Cloud always requires TLS. |
| SASL | Enable if the cluster requires authentication. Redpanda Cloud always requires SASL. |
| SASL mechanism | SCRAM-SHA-256 for Redpanda Cloud. SCRAM-SHA-256, SCRAM-SHA-512, or PLAIN for self-managed. |
| Username / Password | Your broker credentials. |

Click **Test connection** to confirm the brokers are reachable (it tests what is in the form, before anything is saved), then **Save**.

**Clusters made by the Redpanda cluster manager.** Open **Settings**. The section
**This install's network** lists this install's ranges, each with a copy button;
enter them in the cluster manager under **Settings, API callers**, then paste the
private address it shows into **Cluster manager address** and click **Test**.
The cluster manager does not run on Azure, so on this cloud the section is for information only. The range shown is the AKS node subnet (Terraform output `caller_cidrs`); with Azure CNI, pods take their addresses from it. See "Linking to the cluster manager" in
[running-benchmarks.md](running-benchmarks.md).

**Import from cluster manager** on the Targets page needs a reachable cluster
manager, so on Azure add targets by hand.

> **VNet peering:** Worker pods communicate with brokers over the internal VNet peering connection established by Terraform. Use private IPs or internal DNS names, not public endpoints. If peering was skipped (`target_vnet_id = ""`), brokers must be reachable over the public internet.

---

## 9. Configure broker metrics (optional)

Worker CPU, memory and network charts on the run detail page need no setup.

To populate the Grafana Redpanda dashboard with broker-side metrics (produce/fetch
latency, throughput, partition health), edit the target and open its
**Prometheus** tab:

- **Self-hosted:** enter the brokers' metrics addresses in **Scrape Targets**
  (for example `broker-1:9644,broker-2:9644`).
- **Redpanda Cloud (BYOC):** paste the Prometheus scrape YAML from the console
  (under **Monitoring**) into **Scrape Config YAML**.

Click **Save**. The control plane syncs it to the in-cluster Prometheus — no kubectl
required — and labels the metrics with the target's name, which the dashboard's
**Target** dropdown filters on.

---

## 10. Verify workers are ready

Check that all worker pods are Running and healthy before launching a benchmark:

```bash
kubectl get pods -n omb
```

Expected output (with default replica count of 2):

```
NAME                             READY   STATUS    RESTARTS   AGE
omb-control-plane-...            1/1     Running   0          5m
omb-worker-0                     1/1     Running   0          5m
omb-worker-1                     1/1     Running   0          5m
prometheus-...                   2/2     Running   0          5m
grafana-...                      1/1     Running   0          5m
```

You can also check worker health in the UI by navigating to **OMB Cluster**. Each worker row shows a green health dot when the pod is reachable. If a worker shows red, use the restart button (↺) on that row to cycle the pod.

To scale workers up before your first run, use the **Worker scaling control** at the bottom of the left sidebar. Enter the desired replica count and click **Scale**.

---

## 11. Run your first benchmark

1. Navigate to **New Run** in the sidebar.
2. The form prefills from the most recent run. On first use it will be empty.
3. Fill in the **Driver** panel:
   - Select driver type (`kafka` or `redpanda`)
   - The seed brokers and auth fields come from the **Target** selected at the top of the page
4. Fill in the **Workload** panel:
   - Set topic count, partitions, producers, consumers, and message size as appropriate for your benchmark
   - `sampleRateMillis` defaults to `1000` (one stat line per second) — leave this unless you expect a very long run
5. Give the run a name in the header field.
6. Click **Launch**.

The UI navigates to the run detail page and begins streaming live logs. Worker CPU and memory charts populate as Prometheus samples are collected. When the run completes, summary metrics (p50/p99 latency, throughput) appear below the charts.

### Tearing down after the engagement

When the engagement is complete, uninstall the Helm chart and destroy the cluster:

```bash
helm uninstall omb -n omb
```

```bash
cd terraform/azure
terraform destroy
```

Type `yes` when prompted. This removes the AKS cluster, VNet, resource group, and all associated Azure resources.

> Retain your `terraform/engagements/<customer>.tfvars` file and the `terraform.tfstate` file until `terraform destroy` has completed successfully. Once destroy is confirmed, both files can be deleted.
