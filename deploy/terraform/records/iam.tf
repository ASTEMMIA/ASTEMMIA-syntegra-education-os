# What the API and records-worker tasks may do (least privilege): write-once objects, read them,
# use the repository key, call Textract, and query the search domain.
data "aws_iam_policy_document" "app" {
  statement {
    sid       = "Documents"
    actions   = ["s3:PutObject", "s3:GetObject", "s3:GetObjectVersion"]
    resources = ["${aws_s3_bucket.documents.arn}/*"]
  }
  statement {
    sid       = "RepositoryKey"
    actions   = ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey", "kms:DescribeKey"]
    resources = [aws_kms_key.repository.arn]
  }
  statement {
    sid = "Textract"
    actions = [
      "textract:DetectDocumentText",
      "textract:StartDocumentTextDetection",
      "textract:GetDocumentTextDetection",
    ]
    resources = ["*"] # Textract has no resource-level permissions
  }
  statement {
    sid       = "Search"
    actions   = ["es:ESHttpGet", "es:ESHttpHead", "es:ESHttpPost", "es:ESHttpPut", "es:ESHttpDelete"]
    resources = ["${aws_opensearch_domain.records.arn}/*"]
  }
  dynamic "statement" {
    for_each = local.ocr_staged ? [1] : []
    content {
      sid       = "OcrStaging"
      actions   = ["s3:PutObject", "s3:GetObject"]
      resources = ["${aws_s3_bucket.ocr_staging[0].arn}/*"]
    }
  }
  dynamic "statement" {
    for_each = local.ocr_staged ? [1] : []
    content {
      sid       = "OcrStagingKey"
      actions   = ["kms:Encrypt", "kms:Decrypt", "kms:GenerateDataKey"]
      resources = [aws_kms_key.ocr_staging[0].arn]
    }
  }
}

resource "aws_iam_role_policy" "app_records" {
  name   = "${local.name}-app"
  role   = var.app_task_role_name
  policy = data.aws_iam_policy_document.app.json
}
