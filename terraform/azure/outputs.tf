output "cluster_endpoint" {
  description = "AKS cluster API server URL"
  value       = azurerm_kubernetes_cluster.main.kube_config[0].host
}

output "cluster_name" {
  description = "AKS cluster name (auto-generated if not specified in tfvars)"
  value       = azurerm_kubernetes_cluster.main.name
}

output "vpc_id" {
  description = "VNet resource ID"
  value       = azurerm_virtual_network.main.id
}

output "vpc_cidr" {
  description = "VNet address space (first range)"
  value       = azurerm_virtual_network.main.address_space[0]
}

output "region" {
  description = "Azure region"
  value       = azurerm_resource_group.main.location
}

output "caller_cidrs" {
  description = "Ranges the OMB control-plane pods call from: the AKS node subnet (with Azure CNI, pods take their addresses from it). Shown on the Settings page for information; the Redpanda cluster manager does not run on Azure."
  value       = azurerm_subnet.aks.address_prefixes
}

output "kubeconfig" {
  description = "Raw kubeconfig content (sensitive)"
  value       = azurerm_kubernetes_cluster.main.kube_config_raw
  sensitive   = true
}

output "kubeconfig_command" {
  description = "Run this command to configure kubectl after apply"
  value       = "az aks get-credentials --resource-group ${var.resource_group_name} --name ${local.cluster_name}"
}

output "terraform_operator_ip" {
  description = "Public IP detected at plan time — use as controlPlane.allowedCIDRs[0] in helm install"
  value       = chomp(data.http.my_ip.response_body)
}
