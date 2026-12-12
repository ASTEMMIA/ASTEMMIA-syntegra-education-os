# Copy to prod.tfvars (git ignores *.tfvars except this example) and fill in.
environment           = "prod"
region                = "af-south-1"
dr_region             = "eu-west-1"
ocr_region            = "" # see ADR-053: confirm Textract is offered in af-south-1
app_task_role_name    = "syntegra-prod-app"
vpc_id                = "vpc-xxxxxxxx"
private_subnet_ids    = ["subnet-a", "subnet-b", "subnet-c"]
app_security_group_id = "sg-xxxxxxxx"
