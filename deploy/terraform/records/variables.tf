variable "environment" {
  description = "staging or prod"
  type        = string
}

variable "region" {
  description = "Residency region for the repository"
  type        = string
  default     = "af-south-1"
}

variable "dr_region" {
  description = "Region for cross-region replication and AWS Backup copies"
  type        = string
  default     = "eu-west-1"
}

variable "ocr_region" {
  description = "Region Amazon Textract runs in. Empty: the residency region. If Textract is not offered there, the State must approve processing in another region; scans are then staged in a bucket there for one day."
  type        = string
  default     = ""
}

variable "app_task_role_name" {
  description = "IAM role of the API and records-worker ECS tasks"
  type        = string
}

variable "evidential_lock_days" {
  description = "Default Object Lock retention (compliance mode) on every stored version. Digital records are permanent (ADR-027); the lock is the floor no one, including the root user, can shorten."
  type        = number
  default     = 36500
}

variable "opensearch_instance_type" {
  type    = string
  default = "r7g.large.search"
}

variable "opensearch_instance_count" {
  type    = number
  default = 3 # one per Availability Zone
}

variable "vpc_id" {
  type = string
}

variable "private_subnet_ids" {
  description = "One private subnet per Availability Zone for the OpenSearch domain"
  type        = list(string)
}

variable "app_security_group_id" {
  description = "Security group of the API and worker tasks, allowed to reach OpenSearch on 443"
  type        = string
}

variable "backup_vault_lock_days" {
  type    = number
  default = 3650
}

locals {
  name       = "syntegra-records-${var.environment}"
  ocr_region = var.ocr_region == "" ? var.region : var.ocr_region
  ocr_staged = local.ocr_region != var.region
  tags = {
    system      = "syntegra-education"
    component   = "records"
    environment = var.environment
    adr         = "ADR-027,ADR-053"
  }
}
