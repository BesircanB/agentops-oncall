variable "subscription_id" {
  description = "Azure subscription id (az account show --query id -o tsv)."
  type        = string
}

variable "prefix" {
  description = "Name prefix for every resource."
  type        = string
  default     = "agentops"
}

variable "location" {
  description = "Azure region. The student policy allows only a few regions; B2ms is available in denmarkeast."
  type        = string
  default     = "denmarkeast"
}

variable "vm_size" {
  description = "2 vCPU, 8 GB RAM, burstable (D22)."
  type        = string
  default     = "Standard_B2ms"
}

variable "os_disk_gb" {
  description = "OS disk size. Holds container images, Postgres and Loki data."
  type        = number
  default     = 64
}

variable "admin_username" {
  type    = string
  default = "azureuser"
}

variable "ssh_public_key_path" {
  description = "Public half of your SSH key. The private key never leaves your laptop."
  type        = string
  default     = "~/.ssh/agentops_ed25519.pub"
}

variable "admin_cidrs" {
  description = "IPs allowed to reach SSH (22) and the Kubernetes API (6443), e.g. [\"1.2.3.4/32\"]."
  type        = list(string)

  validation {
    condition     = length(var.admin_cidrs) > 0 && !contains(var.admin_cidrs, "0.0.0.0/0")
    error_message = "Give at least one admin IP, and never 0.0.0.0/0."
  }
}

variable "k3s_version" {
  description = "Pinned k3s release (https://github.com/k3s-io/k3s/releases)."
  type        = string
  default     = "v1.37.4+k3s1"
}
