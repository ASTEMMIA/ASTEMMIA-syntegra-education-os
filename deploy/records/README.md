# Records repository: deployment (ADR-027, ADR-053)

## Infrastructure

`deploy/terraform/records` (Terraform, as ADR-006 sets) creates, per environment:

| Resource | What it gives |
|----------|---------------|
| S3 bucket | versioning, **Object Lock in compliance mode** (default retention `evidential_lock_days`, 100 years: digital records are permanent), SSE-KMS under the repository key with bucket keys, TLS 1.2+ only, no public access |
| KMS keys | the repository key, a **separate safeguarding key** (ADR-041), a key in the DR region |
| Replication | every object to a locked, versioned replica bucket in the DR region (15-minute replication time control) |
| AWS Backup | daily backup of the bucket into a locked vault, with a copy to the DR region |
| OpenSearch | a three-AZ domain in the VPC, encrypted at rest and in transit, reachable only from the app's tasks (SigV4) |
| IAM | the app task role may write and read documents, use the repository key, call Textract and query the domain |
| OCR staging | only when `ocr_region` differs from the residency region: a bucket there whose copies expire after a day |

```bash
cp deploy/terraform/records/example.tfvars deploy/terraform/records/prod.tfvars   # fill it in
terraform -chdir=deploy/terraform/records init
terraform -chdir=deploy/terraform/records apply -var-file=prod.tfvars
terraform -chdir=deploy/terraform/records output settings   # the SYNTEGRA_* settings below
```

## Settings

| Setting | Value |
|---------|-------|
| `SYNTEGRA_DOCUMENT_STORE=s3`, `SYNTEGRA_DOCUMENT_BUCKET`, `SYNTEGRA_DOCUMENT_KMS_KEY_ID` | from the output |
| `SYNTEGRA_OCR_ENGINE=textract` (or `none`), `SYNTEGRA_OCR_REGION`, `SYNTEGRA_OCR_INPUT_BUCKET` | from the output; `SYNTEGRA_OCR_MAX_ATTEMPTS` (default 5) |
| `SYNTEGRA_SEARCH_BACKEND=opensearch`, `SYNTEGRA_OPENSEARCH_ENDPOINT` | from the output; `sql` keeps search in MySQL (FULLTEXT ranking) |
| `SYNTEGRA_SEPARATOR_DETECTOR` | `auto` (QR from the page image outside dev/test) |
| `SYNTEGRA_PUBLIC_BASE_URL` | the address on printed QR codes and share links |

Staging and production refuse to start with the dev OCR engine or the dev separator detector.

## The records worker

Run beside the API; one copy is enough, more do no harm (runs are claimed with `SKIP LOCKED`):

```bash
python -m syntegra.cli records-worker            # OCR queue, search indexing, hourly integrity sweep
python -m syntegra.cli records-reindex --tenant-code NG-AB   # once after OpenSearch is first set up
```

## Restore test (ADR-027 §5)

Each quarter: restore one day's backup of the bucket to a scratch bucket with AWS Backup, pick
twenty versions at random from `rec.document_version`, and compare each object's SHA-256 with the
stored one. Record the date, the recovery point and the result in the operations log.
