# AWS Backup: the third copy (ADR-027 §5). Daily backups of the bucket, kept in a locked vault,
# with a copy to the DR region. Restore tests are run and recorded (deploy/records/README.md).
resource "aws_backup_vault" "records" {
  name        = local.name
  kms_key_arn = aws_kms_key.repository.arn
  tags        = local.tags
}

resource "aws_backup_vault_lock_configuration" "records" {
  backup_vault_name   = aws_backup_vault.records.name
  min_retention_days  = 35
  max_retention_days  = var.backup_vault_lock_days
  changeable_for_days = 3 # after three days the lock itself cannot be removed
}

resource "aws_backup_vault" "records_dr" {
  provider    = aws.dr
  name        = "${local.name}-dr"
  kms_key_arn = aws_kms_key.dr.arn
  tags        = local.tags
}

resource "aws_backup_plan" "records" {
  name = local.name
  rule {
    rule_name         = "daily"
    target_vault_name = aws_backup_vault.records.name
    schedule          = "cron(0 1 * * ? *)"
    lifecycle {
      cold_storage_after = 30
      delete_after       = var.backup_vault_lock_days
    }
    copy_action {
      destination_vault_arn = aws_backup_vault.records_dr.arn
      lifecycle {
        cold_storage_after = 30
        delete_after       = var.backup_vault_lock_days
      }
    }
  }
  tags = local.tags
}

data "aws_iam_policy_document" "backup_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["backup.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "backup" {
  name               = "${local.name}-backup"
  assume_role_policy = data.aws_iam_policy_document.backup_assume.json
  tags               = local.tags
}

resource "aws_iam_role_policy_attachment" "backup_s3" {
  role       = aws_iam_role.backup.name
  policy_arn = "arn:aws:iam::aws:policy/AWSBackupServiceRolePolicyForS3Backup"
}

resource "aws_iam_role_policy_attachment" "restore_s3" {
  role       = aws_iam_role.backup.name
  policy_arn = "arn:aws:iam::aws:policy/AWSBackupServiceRolePolicyForS3Restore"
}

resource "aws_backup_selection" "records" {
  name         = local.name
  plan_id      = aws_backup_plan.records.id
  iam_role_arn = aws_iam_role.backup.arn
  resources    = [aws_s3_bucket.documents.arn]
}
