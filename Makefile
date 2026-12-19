# omb-k8s — one-command deploy, the same on every cloud.
#
#   make up CLOUD=gcp        # terraform apply + credentials + chart install
#   make help                # every target
#
# Each target wraps the commands in docs/deployment-<cloud>.md; nothing here is
# required, the manual steps still work.

CLOUD     ?= gcp
NAMESPACE ?= omb
RELEASE   ?= omb
# Optional: a tfvars file outside terraform/<cloud>/ (e.g. terraform/engagements/acme.tfvars).
TFVARS    ?=
# Optional: extra comma-separated CIDRs allowed to reach the UI.
ALLOW     ?=
# Optional, for `make down` in scripts: the cluster name, to skip both confirmation prompts.
CONFIRM   ?=

ifeq ($(filter $(CLOUD),aws azure gcp),)
$(error CLOUD must be aws, azure or gcp (got "$(CLOUD)"))
endif

ROOT   := $(abspath $(dir $(lastword $(MAKEFILE_LIST))))
TF_DIR := $(ROOT)/terraform/$(CLOUD)
CHART  := $(ROOT)/charts/omb
TF     := terraform -chdir=$(TF_DIR)
TF_VAR_FILE := $(if $(TFVARS),-var-file=$(abspath $(TFVARS)),)

VALUES_aws   := values-aws.yaml
VALUES_azure := values-aks.yaml
VALUES_gcp   := values-gcp.yaml
VALUES       := $(CHART)/$(VALUES_$(CLOUD))

# One kubeconfig per cloud, next to its Terraform state, used by every target.
# This keeps kubectl and helm off whatever cluster ~/.kube/config points at.
export KUBECONFIG := $(TF_DIR)/kubeconfig

KUBECTL := kubectl -n $(NAMESPACE)
SHELL   := /bin/bash
# macOS ships GNU make 3.81, which has no .SHELLFLAGS; multi-line recipes set this themselves.
STRICT  := set -euo pipefail
.DEFAULT_GOAL := help

.PHONY: help up infra kubeconfig deploy refresh allow-me urls status env down image

# `make image`: a control plane image of your own, labelled so the UI says so.
VERSION       := $(shell tr -d '[:space:]' < $(ROOT)/VERSION 2>/dev/null)
IMAGE         ?= omb-control-plane:local
BUILD_COMMIT   = $(shell git -C $(ROOT) rev-parse HEAD 2>/dev/null)
BUILD_DIRTY    = $(if $(shell git -C $(ROOT) status --porcelain --untracked-files=no 2>/dev/null),.dirty)
BUILD_VERSION  = $(VERSION)+$(shell git -C $(ROOT) rev-parse --short=7 HEAD 2>/dev/null).local$(BUILD_DIRTY)

help: ## Show this help
	@echo "Usage: make <target> CLOUD=aws|azure|gcp   (current: CLOUD=$(CLOUD))"
	@echo
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-11s %s\n", $$1, $$2}'
	@echo
	@echo "Options: TFVARS=<file>  tfvars outside terraform/$(CLOUD)/"
	@echo "         ALLOW=<cidr,cidr>  extra addresses allowed to reach the UI"

up: infra kubeconfig deploy urls ## Create the cluster and install OMB (infra + kubeconfig + deploy + urls)

infra: ## terraform init + apply for CLOUD
	$(TF) init -input=false
	$(TF) apply $(TF_VAR_FILE)

kubeconfig: ## Fetch cluster credentials into terraform/CLOUD/kubeconfig
	@$(STRICT); cmd="$$($(TF) output -raw kubeconfig_command)"; \
	if [ "$(CLOUD)" = azure ]; then cmd="$$cmd --file $(KUBECONFIG) --overwrite-existing"; fi; \
	rm -f "$(KUBECONFIG)"; \
	echo "$$cmd"; eval "$$cmd"; \
	kubectl get nodes

# The network values (region, vpc_id, caller_cidrs) are shown on the Settings
# page. A state from before those outputs existed has none of them until the
# next terraform apply, so tfout falls back to empty instead of failing.
deploy: ## Install or upgrade the chart (safe to re-run; keeps worker count and allowed addresses)
	@kubectl get nodes >/dev/null 2>&1 || { echo "Cannot reach the cluster. Run: make kubeconfig CLOUD=$(CLOUD)"; exit 1; }
	@helm repo list 2>/dev/null | grep -q '^prometheus-community' \
	  || helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
	@ls $(CHART)/charts/*.tgz >/dev/null 2>&1 || helm dependency build $(CHART)
	@$(STRICT); cidrs="$$( { \
	    $(KUBECTL) get svc omb-control-plane -o jsonpath='{range .spec.loadBalancerSourceRanges[*]}{@}{"\n"}{end}' 2>/dev/null || true; \
	    echo "$$($(TF) output -raw terraform_operator_ip)/32"; \
	    ip="$$(curl -fsS -m 10 https://checkip.amazonaws.com || true)"; [ -z "$$ip" ] || echo "$$ip/32"; \
	    echo "$(ALLOW)" | tr ',' '\n'; \
	  } | tr -d ' ' | grep -v '^$$' | sort -u )"; \
	args=(); i=0; \
	for c in $$cidrs; do args+=(--set "controlPlane.allowedCIDRs[$$i]=$$c"); i=$$((i+1)); done; \
	if [ "$(CLOUD)" = aws ]; then \
	  args+=(--set "clusterAutoscaler.clusterName=$$($(TF) output -raw cluster_name)" \
	         --set "clusterAutoscaler.region=$$($(TF) output -raw region)" \
	         --set "clusterAutoscaler.roleArn=$$($(TF) output -raw cluster_autoscaler_iam_role_arn)"); \
	fi; \
	tfout() { $(TF) output "$$@" 2>/dev/null || true; }; \
	args+=(--set-string "controlPlane.network.cloud=$(CLOUD)" \
	       --set-string "controlPlane.network.region=$$(tfout -raw region)" \
	       --set-string "controlPlane.network.vpcId=$$(tfout -raw vpc_id)"); \
	i=0; \
	for c in $$(tfout -json caller_cidrs | tr -d '[]" \n' | tr ',' ' '); do \
	  args+=(--set-string "controlPlane.network.callerCidrs[$$i]=$$c"); i=$$((i+1)); \
	done; \
	echo "UI allowed from: $$(echo $$cidrs | tr '\n' ' ')"; \
	helm upgrade --install $(RELEASE) $(CHART) -n $(NAMESPACE) --create-namespace \
	  -f $(VALUES) "$${args[@]}"
	@$(KUBECTL) rollout status deployment/omb-control-plane --timeout=300s

refresh: ## Restart the control plane so it pulls the newest image
	$(KUBECTL) rollout restart deployment/omb-control-plane
	$(KUBECTL) rollout status deployment/omb-control-plane --timeout=300s

allow-me: ## Allow this machine's current public address to reach the UI
	@$(STRICT); ip="$$(curl -fsS -m 10 https://checkip.amazonaws.com)"; \
	have="$$($(KUBECTL) get svc omb-control-plane -o jsonpath='{range .spec.loadBalancerSourceRanges[*]}{@}{"\n"}{end}')"; \
	if echo "$$have" | grep -qx "$$ip/32"; then echo "$$ip/32 is already allowed"; exit 0; fi; \
	json="$$( { echo "$$have"; echo "$$ip/32"; } | grep -v '^$$' | sort -u | sed 's/.*/"&"/' | paste -sd, - )"; \
	$(KUBECTL) patch svc omb-control-plane --type merge -p "{\"spec\":{\"loadBalancerSourceRanges\":[$$json]}}"; \
	echo "Allowed $$ip/32 (takes up to a minute to apply)"

urls: ## Print the UI and Grafana addresses
	@for svc in omb-control-plane omb-grafana; do \
	  addr=""; \
	  for try in $$(seq 1 30); do \
	    addr="$$($(KUBECTL) get svc $$svc -o jsonpath='{.status.loadBalancer.ingress[0].ip}{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)"; \
	    [ -n "$$addr" ] && break; sleep 10; \
	  done; \
	  printf '%-18s %s\n' "$$svc" "$${addr:+http://$$addr/}"; \
	  [ -n "$$addr" ] || echo "  (no address yet; re-run make urls)"; \
	done

status: ## Show nodes, pods and services
	@kubectl get nodes
	@echo
	@$(KUBECTL) get pods,svc

env: ## Print the export line that points your own shell's kubectl at this cluster
	@echo 'export KUBECONFIG=$(KUBECONFIG)'

down: ## DESTROY everything: uninstall the chart, then terraform destroy
	@$(STRICT); name="$$($(TF) output -raw cluster_name 2>/dev/null || true)"; \
	  [[ "$$name" =~ ^[A-Za-z0-9._-]+$$ ]] || name=""; \
	  if [ -z "$$name" ]; then \
	    echo "The $(CLOUD) cluster is already gone. Terraform still tracks these leftovers:"; \
	    $(TF) state list | sed 's/^/  /'; \
	    name=destroy; \
	    prompt="Type 'destroy' to remove them: "; \
	  else \
	    echo "This destroys the $(CLOUD) cluster '$$name' and ALL run history on it."; \
	    prompt="Type the cluster name ($$name) to continue: "; \
	  fi; \
	  if [ "$(CONFIRM)" != "$$name" ]; then \
	    read -r -p "$$prompt" ans; \
	    [ "$$ans" = "$$name" ] || { echo "Aborted."; exit 1; }; \
	  fi
	@if kubectl get nodes >/dev/null 2>&1; then \
	  helm uninstall $(RELEASE) -n $(NAMESPACE) --wait --timeout 10m || true; \
	  $(KUBECTL) delete pvc --all --wait=true --timeout=300s || true; \
	  echo "Waiting for cloud load balancers to be released..."; \
	  for try in $$(seq 1 30); do \
	    n="$$(kubectl get svc -A -o jsonpath='{range .items[?(@.spec.type=="LoadBalancer")]}{.metadata.name}{"\n"}{end}' | grep -c . || true)"; \
	    [ "$$n" = 0 ] && break; sleep 10; \
	  done; \
	  sleep 60; \
	else \
	  echo "Cluster not reachable; skipping the chart uninstall."; \
	fi
	$(TF) destroy $(TF_VAR_FILE) $(if $(CONFIRM),-auto-approve,)
	@rm -f "$(KUBECONFIG)"

image: ## Build a control plane image of your own (not pushed); the UI shows <version>+<commit>.local
	docker build --platform linux/amd64 -t $(IMAGE) \
	  --build-arg OMB_BUILD_VERSION=$(BUILD_VERSION) \
	  --build-arg OMB_BUILD_COMMIT=$(BUILD_COMMIT) \
	  --build-arg OMB_BUILD_TIME=$(shell date -u +%Y-%m-%dT%H:%M:%SZ) \
	  $(ROOT)/control-plane
