# The VM stops itself every night at 23:00 Türkiye time, to save credit.
# Azure's own auto-shutdown is not offered in denmarkeast.

# The VM's identity may do exactly one thing: deallocate a VM.
resource "azurerm_role_definition" "self_deallocate" {
  name        = "${var.prefix}-vm-deallocate"
  scope       = azurerm_resource_group.main.id
  description = "Deallocate a virtual machine, nothing else."

  permissions {
    actions = ["Microsoft.Compute/virtualMachines/deallocate/action"]
  }

  assignable_scopes = [azurerm_resource_group.main.id]
}

# Scope: only this VM.
resource "azurerm_role_assignment" "self_deallocate" {
  scope              = azurerm_linux_virtual_machine.main.id
  role_definition_id = azurerm_role_definition.self_deallocate.role_definition_resource_id
  principal_id       = azurerm_linux_virtual_machine.main.identity[0].principal_id
  principal_type     = "ServicePrincipal"
}

# Installs the systemd timer. Changing the script re-runs it without
# rebuilding the VM.
resource "azurerm_virtual_machine_run_command" "nightly_stop" {
  name               = "install-nightly-stop"
  location           = azurerm_resource_group.main.location
  virtual_machine_id = azurerm_linux_virtual_machine.main.id
  tags               = local.tags

  source {
    # Windows checkouts may use CRLF, which breaks bash.
    script = replace(file("${path.module}/nightly-stop.sh"), "\r\n", "\n")
  }

  depends_on = [azurerm_role_assignment.self_deallocate]
}
