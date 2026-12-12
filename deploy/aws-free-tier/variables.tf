variable "region" {
  description = "The project's Region. A project in the new AWS experience can only create resources in its own Region."
  type        = string
  default     = "eu-north-1"
}

variable "name" {
  description = "Prefix for every resource name"
  type        = string
  default     = "syntegra-test"
}

variable "instance_type" {
  description = "A free-plan type: t3.small (2 GB, cheapest that runs the stack), c7i-flex.large (4 GB) or m7i-flex.large (8 GB). The 1 GB types are too small."
  type        = string
  default     = "t3.small"
  validation {
    condition     = contains(["t3.small", "c7i-flex.large", "m7i-flex.large"], var.instance_type)
    error_message = "Use t3.small, c7i-flex.large or m7i-flex.large."
  }
}

variable "disk_gb" {
  description = "Root disk size (gp3). The images, database and build cache need about 15 GB."
  type        = number
  default     = 30
}

variable "allowed_cidrs" {
  description = "Addresses that may open the site over HTTPS, e.g. [\"203.0.113.7/32\"]. Port 80 stays open to all so Let's Encrypt can issue the certificate; it only redirects to HTTPS."
  type        = list(string)
  validation {
    condition     = length(var.allowed_cidrs) > 0 && alltrue([for c in var.allowed_cidrs : can(cidrnetmask(c))])
    error_message = "Give at least one IPv4 CIDR, such as \"203.0.113.7/32\"."
  }
}

variable "site_hostname" {
  description = "The site's name, e.g. app.engageducation.com. Empty: <address>.sslip.io, which needs no DNS set-up."
  type        = string
  default     = ""
}

variable "dns_zone" {
  description = "Host this domain's DNS in Route 53 (e.g. engageducation.com) and create the site's record there. Then set the domain's nameservers at its registrar to the `dns_nameservers` output. Empty: DNS is managed elsewhere and you create the `dns_record` output by hand."
  type        = string
  default     = ""
}

variable "dns_records_kept" {
  description = "Other A records to recreate in the Route 53 zone so nothing breaks when the nameservers move, keyed by the name within the zone (\"\" for the bare domain), e.g. { \"\" = [\"134.209.246.54\"], \"www\" = [\"134.209.246.54\"] }."
  type        = map(list(string))
  default     = {}
}

variable "site_user" {
  description = "User name for the site's password prompt"
  type        = string
  default     = "syntegra"
}

variable "alert_email" {
  description = "Where the budget sends its warnings"
  type        = string
}

variable "monthly_budget_usd" {
  description = "Monthly budget for this test, before free-plan credits. t3.small running all month is about 21 USD with its disk and address."
  type        = number
  default     = 25
}

variable "demo_learners" {
  description = "Demonstration learners loaded at first start across the example schools"
  type        = number
  default     = 400
}
