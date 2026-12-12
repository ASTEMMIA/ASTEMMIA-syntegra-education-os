# Two keys (ADR-027 §5): the repository key, and a separate key for safeguarding (ADR-041).
data "aws_caller_identity" "me" {}

resource "aws_kms_key" "repository" {
  description             = "${local.name}: documents (SSE-KMS, AES-256)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  tags                    = local.tags
}

resource "aws_kms_alias" "repository" {
  name          = "alias/${local.name}"
  target_key_id = aws_kms_key.repository.key_id
}

resource "aws_kms_key" "safeguarding" {
  description             = "${local.name}: safeguarding documents, kept apart (ADR-041)"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  tags                    = local.tags
}

resource "aws_kms_alias" "safeguarding" {
  name          = "alias/${local.name}-safeguarding"
  target_key_id = aws_kms_key.safeguarding.key_id
}

resource "aws_kms_key" "dr" {
  provider                = aws.dr
  description             = "${local.name}: replica and backup copies"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  tags                    = local.tags
}
