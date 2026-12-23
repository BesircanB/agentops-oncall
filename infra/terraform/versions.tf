terraform {
  required_version = "~> 1.17"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
}

# Auth: uses your `az login` session (Azure CLI). No service principal needed.
provider "azurerm" {
  features {}
  subscription_id = var.subscription_id

  # A new subscription has these Azure services switched off. Registering is
  # free and only has to happen once.
  resource_providers_to_register = [
    "Microsoft.Network",
    "Microsoft.Compute",
  ]
}
