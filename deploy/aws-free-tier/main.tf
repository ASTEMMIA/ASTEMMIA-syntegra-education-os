locals {
  hostname   = var.site_hostname != "" ? var.site_hostname : "${replace(aws_eip.site.public_ip, ".", "-")}.sslip.io"
  bundle_key = "source/syntegra.tar.gz"
  bundle     = "${path.module}/.build/syntegra.tar.gz" # made by bundle.sh
}

# Ubuntu Server 24.04 LTS, the current image Canonical publishes for this Region.
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

data "aws_vpc" "default" {
  default = true
}

data "aws_subnets" "default" {
  filter {
    name   = "vpc-id"
    values = [data.aws_vpc.default.id]
  }
  filter {
    name   = "default-for-az"
    values = ["true"]
  }
}

data "aws_caller_identity" "current" {}

# --- The source bundle: the repository at one commit, read by the server at start-up -----------

resource "random_id" "suffix" {
  byte_length = 4
}

resource "aws_s3_bucket" "source" {
  bucket        = "${var.name}-source-${random_id.suffix.hex}"
  force_destroy = true # only a copy of the repository; destroy removes it
}

resource "aws_s3_bucket_public_access_block" "source" {
  bucket                  = aws_s3_bucket.source.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "source" {
  bucket = aws_s3_bucket.source.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "source" {
  bucket = aws_s3_bucket.source.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_policy" "source" {
  bucket = aws_s3_bucket.source.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "TLSOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.source.arn, "${aws_s3_bucket.source.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.source]
}

resource "aws_s3_object" "bundle" {
  bucket = aws_s3_bucket.source.id
  key    = local.bundle_key
  source = local.bundle
  etag   = fileexists(local.bundle) ? filemd5(local.bundle) : null

  lifecycle {
    precondition {
      condition     = fileexists(local.bundle)
      error_message = "No source bundle: run ./bundle.sh first."
    }
  }
}

# --- The server's role: Session Manager access and reading the bundle, nothing else -----------

resource "aws_iam_role" "server" {
  name = "${var.name}-server"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = { StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id } }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ssm" {
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_role_policy" "read_bundle" {
  name = "read-source-bundle"
  role = aws_iam_role.server.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "s3:GetObject"
      Resource = "${aws_s3_bucket.source.arn}/${local.bundle_key}"
    }]
  })
}

resource "aws_iam_instance_profile" "server" {
  name = "${var.name}-server"
  role = aws_iam_role.server.name
}

# --- Network: HTTPS from the allowed addresses; port 80 for certificate issue and redirect ----

resource "aws_security_group" "server" {
  name        = "${var.name}-server"
  description = "Syntegra free-tier test server"
  vpc_id      = data.aws_vpc.default.id
}

resource "aws_vpc_security_group_ingress_rule" "https" {
  for_each          = toset(var.allowed_cidrs)
  security_group_id = aws_security_group.server.id
  description       = "HTTPS from an allowed address"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_ingress_rule" "http" {
  security_group_id = aws_security_group.server.id
  description       = "Lets Encrypt HTTP-01 and redirect to HTTPS" # AWS refuses apostrophes here
  ip_protocol       = "tcp"
  from_port         = 80
  to_port           = 80
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.server.id
  description       = "Packages, container images, the bundle, Session Manager"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

# A fixed address, so the site name and its certificate survive a stop and start.
resource "aws_eip" "site" {
  domain = "vpc"
  tags   = { Name = "${var.name}-site" }
}

# The site password. Only its bcrypt hash reaches the server; the password itself stays in the
# local Terraform state and the `site_password` output. After the password prompt at /gate the
# browser holds the gate cookie, so the app's own "Authorization: Bearer" header stays free.
resource "random_password" "site" {
  length  = 20
  special = false
}

resource "random_password" "gate" {
  length  = 48
  special = false
}

resource "aws_instance" "server" {
  ami                    = data.aws_ssm_parameter.ubuntu.value
  instance_type          = var.instance_type
  subnet_id              = sort(data.aws_subnets.default.ids)[0]
  vpc_security_group_ids = [aws_security_group.server.id]
  iam_instance_profile   = aws_iam_instance_profile.server.name

  # T3 instances default to "unlimited" CPU credits, billed when the day's average runs above
  # baseline. "standard" throttles instead, so a long build never adds a surprise charge.
  dynamic "credit_specification" {
    for_each = startswith(var.instance_type, "t3.") ? [1] : []
    content {
      cpu_credits = "standard"
    }
  }

  metadata_options {
    http_tokens                 = "required" # IMDSv2 only
    http_put_response_hop_limit = 1          # containers cannot reach the server's role
    http_endpoint               = "enabled"
  }

  root_block_device {
    volume_type           = "gp3"
    volume_size           = var.disk_gb
    encrypted             = true
    delete_on_termination = true
  }

  user_data = templatefile("${path.module}/user-data.sh.tftpl", {
    bucket        = aws_s3_bucket.source.id
    bundle_key    = local.bundle_key
    region        = var.region
    hostname      = local.hostname
    site_user     = var.site_user
    site_hash     = random_password.site.bcrypt_hash
    gate_token    = random_password.gate.result
    demo_learners = var.demo_learners
  })
  # A new bundle is picked up by `update` (README), not by replacing the server.
  user_data_replace_on_change = false

  tags = { Name = "${var.name}-server" }

  depends_on = [aws_s3_object.bundle, aws_iam_role_policy.read_bundle]

  lifecycle {
    ignore_changes = [ami, user_data] # a newer Ubuntu image must not replace a running test
  }
}

resource "aws_eip_association" "site" {
  instance_id   = aws_instance.server.id
  allocation_id = aws_eip.site.id
}

# --- DNS (optional): the domain's zone in Route 53, the site's record and any carried over ------

resource "aws_route53_zone" "domain" {
  count   = var.dns_zone != "" ? 1 : 0
  name    = var.dns_zone
  comment = "Moved from the previous DNS host; see deploy/aws-free-tier/README.md"

  lifecycle {
    precondition {
      condition     = var.site_hostname == "" || endswith(var.site_hostname, ".${var.dns_zone}") || var.site_hostname == var.dns_zone
      error_message = "site_hostname must be inside dns_zone."
    }
  }
}

resource "aws_route53_record" "site" {
  count   = var.dns_zone != "" && var.site_hostname != "" ? 1 : 0
  zone_id = aws_route53_zone.domain[0].zone_id
  name    = var.site_hostname
  type    = "A"
  ttl     = 300
  records = [aws_eip.site.public_ip]
}

resource "aws_route53_record" "kept" {
  for_each = var.dns_zone != "" ? var.dns_records_kept : {}
  zone_id  = aws_route53_zone.domain[0].zone_id
  name     = each.key == "" ? var.dns_zone : "${each.key}.${var.dns_zone}"
  type     = "A"
  ttl      = 300
  records  = each.value
}

# --- Cost guard ------------------------------------------------------------------------------

# Credits are excluded so the warnings track real usage while the free-plan credits pay for it.
resource "aws_budgets_budget" "test" {
  name         = "${var.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  cost_types {
    include_credit = false
    include_refund = false
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
