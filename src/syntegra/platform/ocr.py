"""Optical character recognition of scans (ADR-053).

* ``TextractOcr`` is production: Amazon Textract. A single image (JPEG, PNG, one-page TIFF) is
  read synchronously from its bytes (``DetectDocumentText``). A multi-page PDF or TIFF is read
  asynchronously from S3 (``StartDocumentTextDetection``, then ``GetDocumentTextDetection``
  until it finishes). Textract reads the object with the caller's own permissions, so the task
  role needs ``kms:Decrypt`` on the repository key as well as the Textract actions.
* ``DevOcr`` (dev/test) reads the text layer of a PDF and finds nothing in an image. It can be
  told to answer asynchronously, or to fail, so the queue's retries can be exercised.

A transient failure (throttling, the service unreachable) raises :class:`OcrUnavailable` and the
job is retried later; a document Textract cannot read raises :class:`OcrFailed`.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from pypdf import PdfReader

from syntegra.platform.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client
    from mypy_boto3_textract import TextractClient

PDF = "application/pdf"
TIFF = "image/tiff"
SYNC_MAX_BYTES = 10 * 1024 * 1024  # Textract's limit for a document sent in the request


class OcrUnavailable(Exception):
    """Try again later."""


class OcrFailed(Exception):
    """The document cannot be read; trying again will not help."""


@dataclass(frozen=True, slots=True)
class OcrResult:
    text: str
    confidence: float | None  # mean word confidence, 0-100
    pages: int


@dataclass(frozen=True, slots=True)
class OcrPending:
    job_id: str


class OcrEngine(Protocol):
    name: str

    async def start(
        self, *, key: str, data: bytes, mime: str, pages: int | None
    ) -> OcrResult | OcrPending: ...

    async def poll(self, job_id: str) -> OcrResult | None:
        """The result, or None while the job is still running."""
        ...


def needs_async(mime: str, pages: int | None, size: int) -> bool:
    return mime == PDF or (mime == TIFF and (pages or 1) > 1) or size > SYNC_MAX_BYTES


def assemble(blocks: list[dict[str, Any]]) -> OcrResult:
    """Lines in reading order, a blank line between pages, and the mean word confidence."""
    pages: dict[int, list[str]] = {}
    confidences: list[float] = []
    for b in blocks:
        if b.get("BlockType") == "LINE":
            pages.setdefault(int(b.get("Page", 1)), []).append(str(b.get("Text", "")))
        elif b.get("BlockType") == "WORD" and "Confidence" in b:
            confidences.append(float(b["Confidence"]))
    text = "\n\n".join("\n".join(pages[p]) for p in sorted(pages))
    mean = sum(confidences) / len(confidences) if confidences else None
    n = max([int(b.get("Page", 1)) for b in blocks if b.get("BlockType") == "PAGE"] or [1])
    return OcrResult(text, mean, n)


class TextractOcr:
    name = "textract"

    def __init__(
        self,
        client: TextractClient,
        bucket: str,
        *,
        s3: S3Client | None = None,
        kms_key_id: str | None = None,
    ) -> None:
        # With ``s3`` the scan is first copied into ``bucket`` (a staging bucket in Textract's
        # region); without it ``bucket`` is the document bucket and the key is already there.
        self._tx, self._bucket, self._s3, self._kms = client, bucket, s3, kms_key_id

    def _transient(self, exc: Exception) -> bool:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", "")
        return (
            code
            in {
                "ThrottlingException",
                "ProvisionedThroughputExceededException",
                "InternalServerError",
                "LimitExceededException",
                "ServiceUnavailable",
            }
            or not code
        )

    def _fail(self, exc: Exception) -> Exception:
        if self._transient(exc):
            return OcrUnavailable(f"textract: {exc!r}")
        return OcrFailed(f"textract: {exc!r}")

    async def start(
        self, *, key: str, data: bytes, mime: str, pages: int | None
    ) -> OcrResult | OcrPending:
        def _run() -> OcrResult | OcrPending:
            try:
                if not needs_async(mime, pages, len(data)):
                    r = self._tx.detect_document_text(Document={"Bytes": data})
                    return assemble(list(r.get("Blocks", [])))  # type: ignore[arg-type]
                name = key
                if self._s3 is not None:
                    name = f"ocr/{key}"
                    extra: dict[str, Any] = {"ServerSideEncryption": "aws:kms"}
                    if self._kms:
                        extra["SSEKMSKeyId"] = self._kms
                    self._s3.put_object(Bucket=self._bucket, Key=name, Body=data, **extra)
                job = self._tx.start_document_text_detection(
                    DocumentLocation={"S3Object": {"Bucket": self._bucket, "Name": name}},
                    ClientRequestToken=hashlib.sha256(key.encode()).hexdigest()[:64],
                )
                return OcrPending(job["JobId"])
            except Exception as exc:
                raise self._fail(exc) from exc

        return await asyncio.to_thread(_run)

    async def poll(self, job_id: str) -> OcrResult | None:
        def _run() -> OcrResult | None:
            blocks: list[dict[str, Any]] = []
            token: str | None = None
            try:
                while True:
                    kw: dict[str, Any] = {"JobId": job_id, "MaxResults": 1000}
                    if token:
                        kw["NextToken"] = token
                    r = self._tx.get_document_text_detection(**kw)
                    status = r["JobStatus"]
                    if status == "IN_PROGRESS":
                        return None
                    if status == "FAILED":
                        raise OcrFailed(f"textract: {r.get('StatusMessage', 'job failed')}")
                    blocks += r.get("Blocks", [])  # type: ignore[arg-type]
                    token = r.get("NextToken")
                    if not token:
                        return assemble(blocks)
            except OcrFailed:
                raise
            except Exception as exc:
                raise self._fail(exc) from exc

        return await asyncio.to_thread(_run)


def pdf_text(data: bytes) -> list[str]:
    try:
        return [(p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages]
    except Exception as exc:
        raise OcrFailed("the PDF cannot be read") from exc


@dataclass
class DevOcr:
    """Dev/test stand-in: the text layer of a PDF, nothing from an image. Deterministic."""

    name: str = "dev"
    asynchronous: bool = False  # answer multi-page scans with a job, like Textract
    down: bool = False  # tests: the service is unreachable
    broken: bool = False  # tests: the document cannot be read
    jobs: dict[str, OcrResult] = field(default_factory=dict)

    def _read(self, data: bytes, mime: str) -> OcrResult:
        if self.broken:
            raise OcrFailed("dev: unreadable")
        if mime != PDF:
            return OcrResult("", None, 1)
        texts = pdf_text(data)
        text = "\n\n".join(t.strip() for t in texts if t.strip())
        return OcrResult(text, 99.0 if text else None, len(texts))

    async def start(
        self, *, key: str, data: bytes, mime: str, pages: int | None
    ) -> OcrResult | OcrPending:
        if self.down:
            raise OcrUnavailable("dev: down")
        result = self._read(data, mime)
        if self.asynchronous and needs_async(mime, pages, len(data)):
            job = f"dev-{hashlib.sha256(key.encode()).hexdigest()[:16]}"
            self.jobs[job] = result
            return OcrPending(job)
        return result

    async def poll(self, job_id: str) -> OcrResult | None:
        if self.down:
            raise OcrUnavailable("dev: down")
        return self.jobs.pop(job_id, None)


def build_ocr(settings: Settings) -> OcrEngine | None:
    """The configured engine, or None when OCR is switched off ("none")."""
    if settings.ocr_engine == "none":
        return None
    if settings.ocr_engine == "textract":
        bucket = settings.ocr_input_bucket or settings.document_bucket
        if not bucket:
            raise RuntimeError(
                "Textract needs SYNTEGRA_DOCUMENT_BUCKET or SYNTEGRA_OCR_INPUT_BUCKET"
            )
        import boto3

        region = settings.ocr_region or settings.residency_region
        client = boto3.client("textract", region_name=region)
        if settings.ocr_input_bucket:
            # A staging bucket in Textract's region: KMS keys are regional, so the staging
            # bucket's own default key encrypts the copy (it expires after a day).
            s3 = boto3.client("s3", region_name=region)
            return TextractOcr(client, bucket, s3=s3)
        return TextractOcr(client, bucket)
    if settings.env not in ("dev", "test"):
        raise RuntimeError("the dev OCR engine is for dev/test (SYNTEGRA_OCR_ENGINE=textract)")
    return DevOcr()


def ocr_inline(settings: Settings, engine: OcrEngine | None) -> bool:
    if settings.ocr_inline is not None:
        return settings.ocr_inline
    return engine is not None and engine.name == "dev"
