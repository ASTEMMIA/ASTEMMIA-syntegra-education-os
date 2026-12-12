# Copy to backend.hcl (git ignores it), put in your bucket's name, then:
#   terraform init -backend-config=backend.hcl
bucket  = "syntegra-test-tfstate-<account id>"
key     = "aws-free-tier/terraform.tfstate"
region  = "eu-north-1"
encrypt = true
