# OMB on Kubernetes

A cloud-native benchmarking platform for Redpanda and Kafka-compatible clusters
using the [OpenMessaging Benchmark](https://github.com/redpanda-data/openmessaging-benchmark)
framework. Runs OMB workers as scalable Kubernetes pods, orchestrated through a
control-plane UI. Replaces the previous Terraform + Ansible approach.

The target cluster (Redpanda or Kafka) is always external — this tool benchmarks
existing clusters and never provisions them.

Multiple benchmark runs can execute concurrently against the same target cluster.
Each concurrent run uses a dedicated worker pool created by the SE from the
OMB Cluster page. A Gantt timeline page shows overlapping runs side by side.

## Overview

![Architecture](docs/architecture.svg)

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
| `make deploy` | Install or upgrade the chart. Safe to re-run: keeps the worker count, the scrape config and the addresses allowed to reach the UI |
| `make refresh` | Restart the control plane so it pulls the newest image |
| `make allow-me` | Allow your current public IP to reach the UI (after changing networks) |
| `make urls` / `make status` | Print the UI and Grafana addresses / show nodes, pods and services |
| `make env` | Print the `export KUBECONFIG=...` line for your own shell |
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
the Prometheus tab. Click **Save**, then **Test connection**.

Add one target per cluster. Every run and sweep records the target it used, and
with separate worker pools two runs can execute at the same time, one against
each target. See [docs/running-benchmarks.md](docs/running-benchmarks.md).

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

`make down CLOUD=<cloud>` runs the sequence below in the right order. By hand:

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
| [Running Benchmarks](docs/running-benchmarks.md) | Configuring connectivity, workloads, single runs, sweeps, concurrent workloads |
| [Concurrent Workloads](docs/concurrent-workloads.md) | Complete reference for single runs, sweeps, and concurrent workloads with worker pools |
| [Scaling Workers](docs/scaling-workers.md) | How to scale worker pods mid-engagement |
| [Architecture](docs/architecture.md) | Component diagram, worker discovery, run lifecycle |
| [Teardown](docs/teardown.md) | Safe cleanup — Helm uninstall and terraform destroy |

## Worker Image

See [worker/README.md](worker/README.md) for local build and test instructions.
