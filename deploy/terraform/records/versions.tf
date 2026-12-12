# Document repository infrastructure (ADR-027 §5, ADR-053). Terraform, as ADR-006 sets for the
# platform. Apply per environment: terraform -chdir=deploy/terraform/records apply -var-file=prod.tfvars
terraform {
  required_version = ">= 1.9.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.region # the residency region: af-south-1 (Cape Town)
}

provider "aws" {
  alias  = "dr"
  region = var.dr_region # disaster recovery copies (§15)
}

provider "aws" {
  alias  = "ocr"
  region = local.ocr_region
}
