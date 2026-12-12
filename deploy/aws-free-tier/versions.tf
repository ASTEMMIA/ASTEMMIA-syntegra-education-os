# A test server for Syntegra Education on the AWS free plan (deploy/aws-free-tier/README.md).
# One EC2 instance runs the whole stack with Docker Compose. Demonstration data only: the server
# runs in dev mode with the public development keys, so real learner records must never go here.
terraform {
  required_version = ">= 1.9.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = {
      Project     = "syntegra-education"
      Environment = "free-tier-test"
      ManagedBy   = "terraform"
    }
  }
}
