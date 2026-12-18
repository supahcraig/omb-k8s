output "cluster_endpoint" {
  description = "GKE cluster master endpoint"
  value       = "https://${google_container_cluster.main.endpoint}"
}

output "cluster_name" {
  description = "GKE cluster name (auto-generated if not specified in tfvars)"
  value       = google_container_cluster.main.name
}

output "vpc_id" {
  description = "VPC network self_link"
  value       = google_compute_network.main.self_link
}

output "vpc_cidr" {
  description = "VPC subnet CIDR"
  value       = google_compute_subnetwork.main.ip_cidr_range
}

output "region" {
  description = "GCP region"
  value       = var.region
}

output "caller_cidrs" {
  description = "Ranges the OMB control-plane pods call from: the node subnet range and the cluster's pod range (a pod's traffic to a private address keeps the pod's own address). `make deploy` shows these on the Settings page, to be entered in the Redpanda cluster manager under Settings, API callers."
  # The pod range is read from the cluster, not from var.pod_cidr: the cluster
  # is not told to use that variable, so GKE may have picked a different range.
  value = [
    google_compute_subnetwork.main.ip_cidr_range,
    google_container_cluster.main.cluster_ipv4_cidr,
  ]
}

output "kubeconfig_command" {
  description = "Run this command to configure kubectl after apply"
  value       = "gcloud container clusters get-credentials ${local.cluster_name} --zone ${var.zone} --project ${var.project_id}"
}

output "terraform_operator_ip" {
  description = "Public IP detected at plan time — use as controlPlane.allowedCIDRs[0] in helm install"
  value       = chomp(data.http.my_ip.response_body)
}
