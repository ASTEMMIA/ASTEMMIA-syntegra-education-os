# A test server for Syntegra Education on the AWS free plan (deploy/aws-free-tier/README.md).
# One EC2 instance runs the whole stack with Docker Compose. Demonstration data only: the server
# runs in dev mode with the public development keys, so real learner records must never go here.
terraform {
  required_version = ">= 1.9.0"
  # State lives in an S3 bucket of the project, so it outlives the machine that applied it
  # (it holds the site password). The bucket is named in backend.hcl: README, "State".
  backend "s3" {}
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
