output "public_ip" {
  value = azurerm_public_ip.main.ip_address
}

output "ssh_command" {
  value = "ssh -i ~/.ssh/agentops_ed25519 ${var.admin_username}@${azurerm_public_ip.main.ip_address}"
}
