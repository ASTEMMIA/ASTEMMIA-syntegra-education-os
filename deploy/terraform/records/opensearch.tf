# Ranked search (ADR-053): an OpenSearch domain inside the VPC, one index per tenant, encrypted
# at rest under the repository key and in transit (TLS 1.2+), reached only by the app's tasks
# with SigV4-signed requests. It holds metadata and OCR text: as sensitive as the repository.
resource "aws_security_group" "opensearch" {
  name        = "${local.name}-opensearch"
  description = "OpenSearch for records search: HTTPS from the app tasks only"
  vpc_id      = var.vpc_id
  tags        = local.tags
}

resource "aws_vpc_security_group_ingress_rule" "opensearch_https" {
  security_group_id            = aws_security_group.opensearch.id
  referenced_security_group_id = var.app_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
}

resource "aws_opensearch_domain" "records" {
  domain_name    = "rec-${var.environment}"
  engine_version = "OpenSearch_2.19"

  cluster_config {
    instance_type          = var.opensearch_instance_type
    instance_count         = var.opensearch_instance_count
    zone_awareness_enabled = true
    zone_awareness_config {
      availability_zone_count = length(var.private_subnet_ids)
    }
  }

  ebs_options {
    ebs_enabled = true
    volume_type = "gp3"
    volume_size = 100
  }

  vpc_options {
    subnet_ids         = var.private_subnet_ids
    security_group_ids = [aws_security_group.opensearch.id]
  }

  encrypt_at_rest {
    enabled    = true
    kms_key_id = aws_kms_key.repository.arn
  }

  node_to_node_encryption {
    enabled = true
  }

  domain_endpoint_options {
    enforce_https       = true
    tls_security_policy = "Policy-Min-TLS-1-2-PFS-2023-10"
  }

  access_policies = data.aws_iam_policy_document.opensearch_access.json
  tags            = local.tags
}

data "aws_iam_role" "app" {
  name = var.app_task_role_name
}

data "aws_iam_policy_document" "opensearch_access" {
  statement {
    actions = ["es:ESHttp*"]
    principals {
      type        = "AWS"
      identifiers = [data.aws_iam_role.app.arn]
    }
    resources = ["arn:aws:es:${var.region}:${data.aws_caller_identity.me.account_id}:domain/rec-${var.environment}/*"]
  }
}
