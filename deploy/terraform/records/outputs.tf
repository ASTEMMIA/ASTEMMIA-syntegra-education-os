# Settings for the API and the records worker (see deploy/records/README.md).
output "settings" {
  value = {
    SYNTEGRA_DOCUMENT_STORE      = "s3"
    SYNTEGRA_DOCUMENT_BUCKET     = aws_s3_bucket.documents.bucket
    SYNTEGRA_DOCUMENT_KMS_KEY_ID = aws_kms_key.repository.arn
    SYNTEGRA_OCR_ENGINE          = "textract"
    SYNTEGRA_OCR_REGION          = local.ocr_region
    SYNTEGRA_OCR_INPUT_BUCKET    = local.ocr_staged ? aws_s3_bucket.ocr_staging[0].bucket : ""
    SYNTEGRA_SEARCH_BACKEND      = "opensearch"
    SYNTEGRA_OPENSEARCH_ENDPOINT = "https://${aws_opensearch_domain.records.endpoint}"
  }
}

output "safeguarding_key_arn" {
  value = aws_kms_key.safeguarding.arn
}
