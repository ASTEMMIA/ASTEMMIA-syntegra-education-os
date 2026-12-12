# ADR-053: Records, complete: OCR, ranked search, separator sheets, disclosure, billing, the State Archives

**Status:** Accepted 2026-12-12. Completes ADR-027 (document and records management). Built:
* Ports with production adapters and dev/test stand-ins (staging and production refuse the
  stand-ins): `syntegra.platform.ocr` (Amazon Textract), `syntegra.platform.search_index`
  (OpenSearch), `syntegra.records.separators` (QR codes read from the page image).
* `syntegra.records`: `capture` (OCR queue, multi-document scans, sheets), `search` (ranked
  search through the index), `disclosure` (watermarked downloads and prints, share links),
  `billing`, `integrity`, `transfer` (paper to the State Archives), `sheets` and `pages` (PDF
  and image work), and pure rules in `domain`.
* Tables in `rec` (migration 0042): `ocr_run`, `capture_scan`, `digitisation_contract`,
  `billing_statement`, `share_link`, `record_disclosure`, `integrity_incident`,
  `integrity_sweep`, `archive_transfer`, `archive_transfer_item`; new columns
  `document.search_revision` and `indexed_revision`, `digitisation_batch.contract_id`; a FULLTEXT
  index on `document.search_text`; the movement kind `to_archives`.
* Permissions: `document:share` (REC, HEAD, IADM, ARCH) and `archives:receive` (ARCH).
* `syntegra records-worker` and `syntegra records-reindex`; infrastructure in
  `deploy/terraform/records` (see `deploy/records/README.md`).
* Screens: ranked search with passages, filters and pages; a whole box in one scan with its split
  to check; separator sheets and file covers to print; reading scans (the OCR queue) and stored
  file checks; print and share on a record; scanning billing; to the State Archives.

## Context
ADR-027 left open production OCR, ranked search, separator and cover sheets, digitisation billing
for contracted batches, and the bucket, keys, Object Lock and replication in the infrastructure
code. Watermarking, share links, QR codes on printed copies and the periodic integrity sweep
(ADR-027 §3, §5) had not been built either.

On 11 December 2026 the State decided that **paper originals go to the Abia State Archives once
digitised**. Schools no longer apply paper retention periods or destroy paper.

## Decision
### 1. OCR: proposed, then confirmed by a person
* A version captured without OCR text from the capture station is queued (`ocr_run`). Textract
  reads a single image synchronously (`DetectDocumentText`) and a multi-page PDF or TIFF (or a
  file over 10 MB) asynchronously from S3 (`StartDocumentTextDetection`, polled with
  `GetDocumentTextDetection`). Text and mean word confidence are kept per version and run;
  re-reading adds a run.
* A transient failure (throttling, the service unreachable) is retried with waits of 2, 4, 8 …
  minutes up to `SYNTEGRA_OCR_MAX_ATTEMPTS`; a document Textract cannot read fails at once. The
  records officer sees the queue (**Reading scans**), retries a failed run, and asks for any
  document to be read again; a rescan is read again automatically.
* From the text the platform **proposes** the type, title, document date (a date of birth is
  never taken for it), names and numbers. They sit in `document.proposed` beside anything the
  station proposed (the station wins). **Nothing is applied until an indexer accepts or corrects
  it** (CEDA §12), and a second person then verifies.
* In dev the request that captured the scan reads it at once (`SYNTEGRA_OCR_INLINE`); in
  production the worker does.

### 2. Ranked search, trimmed before it returns
* **OpenSearch**: one index per tenant holding metadata and OCR text; BM25 with field boosts
  (document number 8, title 4, keywords 3, type 2, text 1), all words required, a highlighted
  passage, filters for school, type, series, file, batch, status, person (link), date range and
  classification, and pages. The caller's trimming is **in the query**: the classifications they
  may read and their scope (each document is indexed with every scope above it). Totals count
  only what they may open. The documents named are then read back through the database, whose own
  tenant, scope and classification rules apply again, so a stale index never shows more.
* **The database** (`SYNTEGRA_SEARCH_BACKEND=sql`, dev, test and small deployments): the same
  filters and trimming in SQL, ranked by the same field boosts plus MySQL's FULLTEXT
  natural-language relevance; the passage is cut from the OCR text. If OpenSearch cannot be
  reached, search falls back to the database.
* Every change search shows (capture, OCR, indexing, verification, reclassification, a new
  version) raises `search_revision`; the worker sends changed documents to the index.
  `records-reindex` rebuilds a tenant's index.

### 3. Separator and cover sheets
* Printable separator sheets for a batch (by document type, and optionally for a paper file) and
  a paper file's cover sheet (the ADR-027 §6 cover fields and filing rules), each with a QR code:
  `SYN1|SEP|<batch>|<type>|<file id>|<file reference>` and `SYN1|FILE|<file id>|<reference>`.
* The operator sends a whole box as **one scan**. It is kept with its SHA-256; the sheets are
  found on the pages (ZXing reads the QR code from each rendered page; the dev detector reads the
  printed code from a PDF's text layer); it is cut into documents there; a cover sets the paper
  file for the documents behind it, a separator starts a document with its type (and file). A sheet
  printed for another batch or naming a file that is not this school's is flagged.
* The operator **checks and corrects the split** (pages, title, type, file) before filing it.
  Filing captures each part as a document in its paper file at the next folio, and queues OCR. A
  batch cannot be finished while a scan waits.

### 4. Copies that leave the repository
* Downloads and prints are logged. Those of Confidential, Restricted and Special records are
  **watermarked** across every page with the record's number, who took it and when (and the
  purpose given). A print is a PDF and carries a **QR code with the record's address in the app**,
  which opens only for those permitted.
* **Share links** for an outside party: a recipient, a reason and an expiry (at most 30 days);
  only the hash of the token is kept; the recipient's copy is watermarked with whom it was shared
  with and until when; creating, opening and revoking are written to the **disclosure log**
  (CEDA §8.4) and the access log. Special (safeguarding) records are never shared by link; the DSL
  discloses them (ADR-041).

### 5. Digitisation billing (CEDA §6.3)
A contract with a scanning firm sets rates per page and per document (kobo). Contracts are let by
ASUBEB or the State and seen by the schools beneath. A batch opened under a contract is billed
when it passes its quality check: a statement of its documents and pages at the contract's rates.
The records officer approves or rejects it (never whoever scanned the batch); the contract shows
what is approved and what awaits approval, for payment through the State's finance process.

### 6. Integrity
The stored SHA-256 is checked on every read and by a sweep (`records-worker`, hourly by default)
that works through each tenant's versions a batch at a time and wraps round. A missing or changed
file opens an **integrity incident** (once while open) with an event; the records officer restores
it from the replica or backup and resolves it with a note.

### 7. Paper originals go to the Abia State Archives (State decision, 11 December 2026)
* Every series of the three model file plans now reads "to the State Archives after
  digitisation"; the platform sets no paper retention years. A local series may only have that
  rule. A series that used to keep paper at the school keeps it only until digitised.
* The records officer lists digitised files still at the school and prepares a **consignment**
  (files, the box each is packed in, documents, pages and batches digitised from each). A second
  person approves it; it is handed over with a transfer reference and date; a **State Archives
  officer receives it on the platform**. Each file's custody then moves to the State Archives with
  a custody event (`to_archives`) and the file is marked transferred. The consignment list is
  downloadable as CSV and as a PDF to sign at hand-over.
* A legal hold keeps a file at the school until released; a file booked out must be back first.
* **Schools no longer destroy paper.** Earlier disposition records stay readable. Only the State
  Archives may record a later decision about paper they hold (keep it, or destroy it with a
  certificate), decided by a second Archives officer.

### 8. Infrastructure (ADR-027 §5)
Terraform in `deploy/terraform/records`: the bucket (versioning, Object Lock in compliance mode
for 100 years by default, SSE-KMS, TLS 1.2+, no public access), the repository key and a separate
safeguarding key, cross-region replication to a locked replica, AWS Backup with a locked vault and
a DR copy, the OpenSearch domain in the VPC, and the app role's permissions (objects, key,
Textract, search). `terraform validate` passes; it has not been applied.

## Consequences
* **Expand-first**: migration 0042 only adds. The first FULLTEXT index rebuilds `rec.document`
  (InnoDB adds `FTS_DOC_ID`), so apply it in a quiet hour on a large repository.
* Every new foreign key carries the tenant: `(x_id, tenant_id) -> (id, tenant_id)`, with unique
  keys `(id, tenant_id)` added to the referenced tables.
* New dependencies: `pypdf`, `pypdfium2`, `zxing-cpp`, `Pillow` (all with wheels for Python 3.14
  and 3.15).
* OpenSearch is eventually consistent (seconds, through the worker); the database fallback is
  immediate. Documents captured before this migration reach the index with `records-reindex`.

## Open
* **Textract in af-south-1.** Confirm it is offered in the residency region. If not, processing
  scans in another region needs the State's approval; the code and Terraform support it
  (`ocr_region`, a staging bucket whose copies expire after a day).
* **Needed to finish the deployment** (no AWS account was used here): an AWS account per
  environment with the VPC, private subnets and the app task role; `terraform apply`; OpenSearch
  sizing against the real corpus; the State's DR region; the first `records-reindex`; a recorded
  restore test.
* **Scanning hardware** and capture station software (they must print and read the QR sheets at
  300 dpi), out of scope here.
* The State Archives' own retention schedule for the paper they hold is theirs to set and is not
  in the platform.
