"""ADR-053: proposals, sheets, page operations, separator detection, OCR and search adapters.
No AWS call is made: Textract and OpenSearch are replaced by stand-ins at their client."""

import io
import json
from datetime import date, datetime

import httpx
import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter

from syntegra.platform import ocr as ocr_mod
from syntegra.platform import search_index as si
from syntegra.platform.settings import Settings
from syntegra.records import pages, separators, sheets
from syntegra.records.domain import (
    Classification,
    Part,
    SheetCode,
    can_share,
    check_parts,
    find_dates,
    find_names,
    find_numbers,
    guess_type,
    marked_segments,
    parse_sheet,
    propose_metadata,
    sheet_payload,
    snippet,
    split_pages,
    statement_amount,
    watermark_text,
)

TODAY = date(2026, 12, 11)
FORM = """PUPIL ADMISSION FORM
Adm. No. 2016/0142
Surname of pupil: EZE
Other names: Chidi Emmanuel
Date of birth: 01 / 05 / 2016
Date of admission: 12/09/2022"""


def text_pdf(*page_texts: str) -> bytes:
    """A PDF whose pages carry text (what a capture station's OCR layer would give)."""
    return sheets.document(
        [
            sheets.Page(
                [sheets.text(50, 780 - 16 * i, ln, 11) for i, ln in enumerate(t.split("\n"))]
            )
            for t in page_texts
        ]
    )


def join(*pdfs: bytes) -> bytes:
    w = PdfWriter()
    for p in pdfs:
        for page in PdfReader(io.BytesIO(p)).pages:
            w.add_page(page)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def image(fmt: str, frames: int = 1, size=(200, 280)) -> bytes:
    imgs = [Image.new("RGB", size, (250, 250, 245)) for _ in range(frames)]
    buf = io.BytesIO()
    if frames > 1:
        imgs[0].save(buf, fmt, save_all=True, append_images=imgs[1:])
    else:
        imgs[0].save(buf, fmt)
    return buf.getvalue()


# --------------------------------------------------------------------------- proposals


def test_proposals_from_ocr_text():
    p = propose_metadata(FORM, 91.234, today_=TODAY)
    assert p == {
        "source": "ocr",
        "confidence": 91.2,
        "doc_type": "admission_form",
        "document_date": "2022-09-12",  # the date of birth is skipped
        "names": ["Chidi Emmanuel Eze"],
        "numbers": ["2016/0142"],
        "title": "Admission form, Chidi Emmanuel Eze",
        "keywords": ["Chidi Emmanuel Eze", "2016/0142"],
    }
    assert propose_metadata("   ", 50, today_=TODAY) == {}
    loose = propose_metadata("Notes from the garden\nnothing else", None, today_=TODAY)
    assert loose == {"source": "ocr", "title": "Notes from the garden"}
    assert propose_metadata("12", None, today_=TODAY) == {"source": "ocr"}
    letter = propose_metadata("Dear Sir,\nName: ada OBI\nYours faithfully", 80, today_=TODAY)
    assert letter["doc_type"] == "letter" and letter["title"] == "Letter, Ada Obi"


def test_dates_types_names_numbers():
    text = (
        "Meeting held on 6th March, 2025 and again March 7, 2025; 2024-02-30 is no date; "
        "31/12/2099 is in the future; born on 01/01/2010; 2025-03-06 repeats"
    )
    assert find_dates(text, not_after=TODAY) == [date(2025, 3, 6), date(2025, 3, 7)]
    assert find_dates("2025-03-06 and 06/03/2025", not_after=TODAY) == [date(2025, 3, 6)]
    assert guess_type("MINUTES OF THE PTA") == "minutes"
    assert guess_type("Payment voucher no 3") == "voucher"
    assert guess_type("a blank page") is None
    assert find_names("Name: ADA OBI\nFull name: Ada Obi") == ["Ada Obi"]
    nums = find_numbers("LRN-NG-AB-000123 and Staff No: STF/22/9 and Ref No. ABC and DOC-X")
    assert nums == ["LRN-NG-AB-000123", "STF/22/9"]


def test_snippets_mark_every_match():
    long = "word " * 60 + "the Eze family paid the levy; Eze again" + " tail" * 60
    s = snippet(long, ["eze", "levy"], width=80)
    assert s[0] == ("…", False) and s[-1] == ("…", False)
    assert [t for t, hit in s if hit] == ["Eze", "levy", "Eze"]
    assert snippet("Eze at the start", ["eze"]) == [("Eze", True), (" at the start", False)]
    assert snippet(None, ["x"]) == [] and snippet("abc", []) == []
    assert snippet("nothing here", ["eze"]) == []
    assert marked_segments("a Eze b c") == [
        ("a ", False),
        ("Eze", True),
        (" b ", False),
        ("c", True),
    ]
    assert marked_segments("x") == [("x", True)]


def test_sheet_codes_and_split():
    sep = SheetCode("separator", "BAT-1", "minutes", "f2", "ABA GOV/2/2025/1")
    cover = SheetCode("cover", file_id="f1", file_reference="ABA LRN/2/0001")
    assert parse_sheet(f"junk {sheet_payload(sep)}\nmore") == sep
    assert parse_sheet(sheet_payload(cover)) == cover
    assert parse_sheet("SYN1|SEP|B|nonsense|||") == SheetCode("separator", "B")
    assert parse_sheet("no code") is None
    assert parse_sheet("SYN1|FILE||") is None
    assert parse_sheet("SYN1|OTHER|x") is None
    codes = [None, cover, None, None, sep, None, SheetCode("separator", "BAT-9"), None, sep]
    assert split_pages(codes, "BAT-1") == [
        Part(1, 1),
        Part(3, 4, None, "f1"),
        Part(6, 6, "minutes", "f2"),
        Part(8, 8, None, "f2", "separator printed for batch BAT-9"),
    ]
    assert split_pages([sep, sep], "BAT-1") == []
    assert check_parts(5, [Part(1, 2), Part(3, 5, "letter")]) == []
    problems = check_parts(5, [Part(2, 1), Part(1, 3), Part(3, 4, "bogus")])
    assert len(problems) == 3 and "already in another" in problems[1]
    assert check_parts(5, []) == ["a scan must hold at least one document"]


def test_billing_and_disclosure_rules():
    assert statement_amount(120, 7, 2_500, 10_000) == 370_000
    with pytest.raises(ValueError):
        statement_amount(-1, 0, 0, 0)
    assert can_share(Classification.RESTRICTED) and not can_share(Classification.SPECIAL)
    lines = watermark_text("Ada", datetime(2026, 12, 11, 9, 5), "DOC-1", "transfer")
    assert lines == ["DOC-1 - Ada - 2026-12-11 09:05 UTC", "Purpose: transfer"]
    assert watermark_text("Ada", datetime(2026, 1, 1), "DOC-1") == [
        "DOC-1 - Ada - 2026-01-01 00:00 UTC"
    ]


# --------------------------------------------------------------------------- sheets and pages


def test_sheets_print_and_carry_their_code():
    sep = sheets.separator_sheets(
        [
            sheets.Separator(
                "Ọ́gbọ́ School " * 10,
                "BAT-2026-000001",
                "minutes",
                "Minutes",
                "f-1",
                "ABA GOV/2/2025/1",
                "PTA minutes",
                demo=True,
            ),
            sheets.Separator("School", "BAT-2026-000001"),
        ]
    )
    texts = pages.page_texts(sep, pages.PDF)
    assert len(texts) == 2 and "SYN1|SEP|BAT-2026-000001|minutes|f-1|ABA GOV/2/2025/1" in texts[0]
    assert "Demonstration data" in texts[0] and "As before" in texts[1]
    with pytest.raises(ValueError):
        sheets.separator_sheets([])
    cover = sheets.cover_sheet(
        sheets.Cover(
            "f-1",
            "ABA LRN/2/0001",
            "Eze, Chidi",
            "School",
            "LRN/2 Pupils",
            "confidential",
            "2022-09-01",
            "2026-07-20",
            "Registry",
            "L-1",
            "destroy on 2032-07-20",
            ["admission"],
            demo=True,
        )
    )
    t = pages.page_texts(cover, pages.PDF)[0]
    assert "SYN1|FILE|f-1|ABA LRN/2/0001" in t and "CONFIDENTIAL" in t and "Demonstration" in t
    assert sheets.fit("short", 10, 500) == "short"
    assert sheets.fit("a much longer title than fits", 10, 60).endswith("...")
    assert sheets.plain("Ọ́kọ́ (x)") == "Oko (x)" and sheets.plain("€") == "?"


def test_page_operations_pdf_tiff_and_images():
    pdf = join(text_pdf("one", "two"), text_pdf("three"))
    assert pages.page_count(pdf, pages.PDF) == 3
    a, b = pages.split(pdf, pages.PDF, [(1, 2), (3, 3)])
    assert pages.page_texts(a, pages.PDF)[1].strip() == "two"
    assert pages.page_texts(b, pages.PDF)[0].strip() == "three"
    imgs = list(pages.page_images(pdf, pages.PDF, dpi=40))
    assert len(imgs) == 3 and imgs[0].width > 0

    tif = image("TIFF", frames=3)
    assert pages.page_count(tif, pages.TIFF) == 3
    _, y = pages.split(tif, pages.TIFF, [(1, 1), (2, 3)])
    assert pages.page_count(y, pages.TIFF) == 2
    assert pages.page_texts(tif, pages.TIFF) == ["", "", ""]
    assert len(list(pages.page_images(tif, pages.TIFF))) == 3
    with pytest.raises(pages.BadScan):
        pages.split(image("PNG"), "image/png", [(1, 1)])
    with pytest.raises(pages.BadScan):
        pages.page_count(b"%PDF-broken", pages.PDF)
    with pytest.raises(pages.BadScan):
        pages.page_count(b"\xff\xd8\xffnot really", "image/jpeg")

    lines = ["DOC-1 - Ada - 2026-12-11 09:05 UTC", "Purpose: transfer"]
    for fmt, mime in (("JPEG", "image/jpeg"), ("PNG", "image/png")):
        out = pages.stamp_image(image(fmt), mime, lines)
        assert Image.open(io.BytesIO(out)).format == fmt
    stamped_tif = pages.stamp_image(tif, pages.TIFF, lines)
    assert pages.page_count(stamped_tif, pages.TIFF) == 3
    as_pdf = pages.to_pdf(tif, pages.TIFF)
    assert pages.page_count(as_pdf, pages.PDF) == 3 and pages.to_pdf(pdf, pages.PDF) is pdf
    over = pages.stamp_pdf(pdf, lambda size: sheets.overlay(size, lines, "https://x/app/d/1"))
    assert "Purpose: transfer" in pages.page_texts(over, pages.PDF)[0]
    plain = pages.stamp_pdf(pdf, lambda size: sheets.overlay(size, [], None))
    assert pages.page_count(plain, pages.PDF) == 3


def test_separator_detectors():
    sep = sheets.separator_sheets([sheets.Separator("School", "BAT-1", "letter", "Letter")])
    cover = sheets.cover_sheet(
        sheets.Cover(
            "f-1",
            "ABA LRN/2/0001",
            "Eze",
            "School",
            "LRN/2",
            "internal",
            "2022-09-01",
            None,
            "Registry",
            None,
            "Kept for good",
        )
    )
    scan = join(cover, text_pdf("page a"), sep, text_pdf("page b", "page c"))
    expect = [
        SheetCode("cover", file_id="f-1", file_reference="ABA LRN/2/0001"),
        None,
        SheetCode("separator", "BAT-1", "letter"),
        None,
        None,
    ]
    assert separators.DevDetector().detect(scan, pages.PDF) == expect
    assert separators.QrDetector(dpi=100).detect(scan, pages.PDF) == expect  # from the pixels
    assert separators.QrDetector().detect(image("TIFF", 2), pages.TIFF) == [None, None]

    dev, test, prod = Settings(env="dev"), Settings(env="test"), Settings(env="prod")
    assert separators.build_detector(dev).name == "dev"
    assert separators.build_detector(prod).name == "qr"
    assert separators.build_detector(Settings(env="test", separator_detector="qr")).name == "qr"
    assert separators.build_detector(test).name == "dev"
    with pytest.raises(RuntimeError, match="dev/test"):
        separators.build_detector(Settings(env="prod", separator_detector="dev"))


# --------------------------------------------------------------------------- OCR adapters


class ClientError(Exception):
    def __init__(self, code: str = "") -> None:
        super().__init__(code)
        self.response = {"Error": {"Code": code}} if code else {}


BLOCKS = [
    {"BlockType": "PAGE", "Page": 1},
    {"BlockType": "LINE", "Page": 1, "Text": "PUPIL ADMISSION FORM"},
    {"BlockType": "WORD", "Page": 1, "Text": "PUPIL", "Confidence": 90.0},
    {"BlockType": "WORD", "Page": 1, "Text": "FORM", "Confidence": 80.0},
    {"BlockType": "PAGE", "Page": 2},
    {"BlockType": "LINE", "Page": 2, "Text": "page two"},
]


class FakeTextract:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.fail: Exception | None = None
        self.pages: list[dict] = []

    def _call(self, name, kw):
        self.calls.append((name, kw))
        if self.fail:
            raise self.fail

    def detect_document_text(self, **kw):
        self._call("detect", kw)
        return {"Blocks": BLOCKS[:4]}

    def start_document_text_detection(self, **kw):
        self._call("start", kw)
        return {"JobId": "job-1"}

    def get_document_text_detection(self, **kw):
        self._call("get", kw)
        return self.pages.pop(0)


class FakeS3:
    def __init__(self) -> None:
        self.put: list[dict] = []

    def put_object(self, **kw):
        self.put.append(kw)


async def test_textract_sync_async_and_failures():
    assert ocr_mod.assemble([]) == ocr_mod.OcrResult("", None, 1)
    r = ocr_mod.assemble(BLOCKS)
    assert r == ocr_mod.OcrResult("PUPIL ADMISSION FORM\n\npage two", 85.0, 2)
    assert not ocr_mod.needs_async("image/jpeg", 1, 100)
    assert ocr_mod.needs_async("image/tiff", 3, 100) and ocr_mod.needs_async(
        "image/png", 1, 11 << 20
    )

    tx = FakeTextract()
    eng = ocr_mod.TextractOcr(tx, "docs")
    got = await eng.start(key="t/d/v1", data=b"jpg", mime="image/jpeg", pages=1)
    assert got.text == "PUPIL ADMISSION FORM" and tx.calls[0][1] == {"Document": {"Bytes": b"jpg"}}
    pending = await eng.start(key="t/d/v2", data=b"%PDF", mime="application/pdf", pages=4)
    assert pending == ocr_mod.OcrPending("job-1")
    loc = tx.calls[-1][1]["DocumentLocation"]["S3Object"]
    assert loc == {"Bucket": "docs", "Name": "t/d/v2"}

    tx.pages = [{"JobStatus": "IN_PROGRESS"}]
    assert await eng.poll("job-1") is None
    tx.pages = [
        {"JobStatus": "SUCCEEDED", "Blocks": BLOCKS[:4], "NextToken": "n"},
        {"JobStatus": "SUCCEEDED", "Blocks": BLOCKS[4:]},
    ]
    done = await eng.poll("job-1")
    assert done.pages == 2 and tx.calls[-1][1]["NextToken"] == "n"
    tx.pages = [{"JobStatus": "FAILED", "StatusMessage": "unsupported"}]
    with pytest.raises(ocr_mod.OcrFailed, match="unsupported"):
        await eng.poll("job-1")

    tx.fail = ClientError("ThrottlingException")
    with pytest.raises(ocr_mod.OcrUnavailable):
        await eng.start(key="k", data=b"x", mime="image/png", pages=1)
    with pytest.raises(ocr_mod.OcrUnavailable):
        await eng.poll("job-1")
    tx.fail = ClientError()  # no code: the network
    with pytest.raises(ocr_mod.OcrUnavailable):
        await eng.start(key="k", data=b"x", mime="image/png", pages=1)
    tx.fail = ClientError("UnsupportedDocumentException")
    with pytest.raises(ocr_mod.OcrFailed):
        await eng.start(key="k", data=b"x", mime="image/png", pages=1)

    # Textract in another region: the scan is staged in a bucket there first.
    tx2, s3 = FakeTextract(), FakeS3()
    staged = ocr_mod.TextractOcr(tx2, "stage", s3=s3, kms_key_id="kms-1")
    await staged.start(key="t/d/v1", data=b"%PDF", mime="application/pdf", pages=2)
    assert s3.put[0]["Key"] == "ocr/t/d/v1" and s3.put[0]["SSEKMSKeyId"] == "kms-1"
    await ocr_mod.TextractOcr(tx2, "stage", s3=s3).start(
        key="t/d/v3", data=b"%PDF", mime="application/pdf", pages=2
    )
    assert "SSEKMSKeyId" not in s3.put[1]


async def test_dev_ocr_and_builders():
    dev = ocr_mod.DevOcr()
    r = await dev.start(key="k", data=text_pdf("Hello", "World"), mime="application/pdf", pages=2)
    assert r == ocr_mod.OcrResult("Hello\n\nWorld", 99.0, 2)
    blank = await dev.start(key="k", data=image("PNG"), mime="image/png", pages=1)
    assert blank == ocr_mod.OcrResult("", None, 1)
    dev.asynchronous = True
    job = await dev.start(key="k2", data=text_pdf("A"), mime="application/pdf", pages=1)
    assert isinstance(job, ocr_mod.OcrPending)
    assert (await dev.poll(job.job_id)).text == "A" and await dev.poll(job.job_id) is None
    dev.down = True
    with pytest.raises(ocr_mod.OcrUnavailable):
        await dev.start(key="k", data=b"", mime="image/png", pages=1)
    with pytest.raises(ocr_mod.OcrUnavailable):
        await dev.poll("x")
    dev.down, dev.broken = False, True
    with pytest.raises(ocr_mod.OcrFailed):
        await dev.start(key="k", data=b"", mime="image/png", pages=1)
    with pytest.raises(ocr_mod.OcrFailed):
        ocr_mod.pdf_text(b"%PDF-nope")

    assert isinstance(ocr_mod.build_ocr(Settings(env="test")), ocr_mod.DevOcr)
    assert ocr_mod.build_ocr(Settings(env="prod", ocr_engine="none")) is None
    with pytest.raises(RuntimeError, match="dev/test"):
        ocr_mod.build_ocr(Settings(env="prod"))
    with pytest.raises(RuntimeError, match="BUCKET"):
        ocr_mod.build_ocr(Settings(env="prod", ocr_engine="textract"))
    same = ocr_mod.build_ocr(Settings(env="prod", ocr_engine="textract", document_bucket="b"))
    assert isinstance(same, ocr_mod.TextractOcr) and same._s3 is None
    other = ocr_mod.build_ocr(
        Settings(env="prod", ocr_engine="textract", ocr_input_bucket="s", ocr_region="eu-west-1")
    )
    assert other._s3 is not None and other._bucket == "s"
    assert ocr_mod.ocr_inline(Settings(env="test"), dev) is True
    assert ocr_mod.ocr_inline(Settings(env="test"), None) is False
    assert ocr_mod.ocr_inline(Settings(env="test", ocr_inline=False), dev) is False


# --------------------------------------------------------------------------- OpenSearch adapter


def test_query_body_trims_inside_the_query():
    q = si.IndexQuery(
        scope="s1",
        levels=["internal", "public"],
        text="eze admission",
        filters={"doc_type": "admission_form", "links": "learner:l1"},
        date_from=date(2020, 1, 1),
        offset=20,
        size=10,
    )
    body = si.query_body(q)
    flt = body["query"]["bool"]["filter"]
    assert flt[0] == {"terms": {"classification": ["internal", "public"]}}
    assert flt[1] == {"term": {"scopes": "s1"}}
    assert {"term": {"links": "learner:l1"}} in flt
    assert {"range": {"document_date": {"gte": "2020-01-01"}}} in flt
    mm = body["query"]["bool"]["must"][0]["multi_match"]
    assert mm["operator"] == "and" and "title^4" in mm["fields"]
    assert body["sort"][0] == "_score" and (body["from"], body["size"]) == (20, 10)
    browse = si.query_body(si.IndexQuery(scope="s", levels=["public"]))
    assert browse["query"]["bool"]["must"] == [{"match_all": {}}] and "_score" not in browse["sort"]


async def test_opensearch_adapter_requests():
    seen: list[httpx.Request] = []
    state = {"exists": False, "bulk_error": False, "fail": False}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if state["fail"]:
            return httpx.Response(503, text="busy")
        path = req.url.path
        if req.method == "GET" and path == "/records-t1":
            return httpx.Response(200 if state["exists"] else 404, json={"records-t1": {}})
        if req.method in ("PUT", "DELETE"):
            return httpx.Response(200 if req.method == "PUT" else 404, json={"acknowledged": True})
        if path == "/_bulk":
            items = [{"index": {"_id": "d1", "error": {"type": "mapper"}}}]
            return httpx.Response(200, json={"errors": state["bulk_error"], "items": items})
        hits = [
            {"_id": "d1", "_score": 3.2, "highlight": {"text": ["the eze file"]}},
            {"_id": "d2", "_score": 1.0},
        ]
        return httpx.Response(200, json={"hits": {"total": {"value": 7}, "hits": hits}})

    signed = []

    def signer(method, url, body, headers):
        signed.append((method, url))
        return headers | {"authorization": "AWS4-HMAC-SHA256 test"}

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    idx = si.OpenSearchIndex("https://os.example/", "Records", signer, client)
    assert idx.index_name("T1") == "records-t1"
    await idx.ensure("T1")
    assert [r.method for r in seen] == ["GET", "PUT"]
    assert json.loads(seen[1].content)["mappings"]["properties"]["scopes"] == {"type": "keyword"}
    state["exists"] = True
    await idx.ensure("T1")
    assert seen[-1].method == "GET"
    doc = si.IndexDoc(
        "d1",
        "DOC-1",
        "Admission",
        "admission_form",
        "confidential",
        "indexed",
        "i1",
        ["root", "school"],
        document_date=date(2022, 9, 12),
    )
    await idx.put("T1", [doc])
    lines = seen[-1].content.decode().splitlines()
    assert json.loads(lines[0]) == {"index": {"_index": "records-t1", "_id": "d1"}}
    assert json.loads(lines[1])["document_date"] == "2022-09-12"
    await idx.put("T1", [])
    state["bulk_error"] = True
    with pytest.raises(si.SearchUnavailable, match="mapper"):
        await idx.put("T1", [doc])
    page = await idx.query("T1", si.IndexQuery(scope="s", levels=["public"], text="eze"))
    assert page.total == 7 and page.hits[0] == si.Hit("d1", 3.2, "the eze file")
    assert page.hits[1].highlight is None
    await idx.reset("T1")
    assert [r.method for r in seen[-2:]] == ["DELETE", "PUT"]
    assert all(r.headers["authorization"].startswith("AWS4") for r in seen)
    state["fail"] = True
    with pytest.raises(si.SearchUnavailable, match="503"):
        await idx.query("T1", si.IndexQuery(scope="s", levels=["public"]))

    def boom(req):
        raise httpx.ConnectError("down")

    down = si.OpenSearchIndex(
        "https://os.example", "r", client=httpx.AsyncClient(transport=httpx.MockTransport(boom))
    )
    with pytest.raises(si.SearchUnavailable, match="down"):
        await down.ensure("t")
    assert doc.body()["scopes"] == ["root", "school"]
    assert si.IndexDoc("d", "n", "t", "x", "public", "s", "i", []).body()["document_date"] is None


def test_sigv4_and_builder(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIDEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("AWS_CONFIG_FILE", "/nonexistent")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/nonexistent")
    sign = si.sigv4_signer("af-south-1")
    headers = sign(
        "POST", "https://os.example/x/_search", b"{}", {"content-type": "application/json"}
    )
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/")
    assert "/af-south-1/es/aws4_request" in headers["Authorization"]
    import boto3

    monkeypatch.setattr(boto3.Session, "get_credentials", lambda self: None)
    with pytest.raises(si.SearchUnavailable, match="credentials"):
        si.sigv4_signer("af-south-1")("GET", "https://os.example/", b"", {})

    assert si.build_search_index(Settings(env="prod")) is None
    with pytest.raises(RuntimeError, match="ENDPOINT"):
        si.build_search_index(Settings(env="prod", search_backend="opensearch"))
    built = si.build_search_index(
        Settings(env="prod", search_backend="opensearch", opensearch_endpoint="https://os.example")
    )
    assert isinstance(built, si.OpenSearchIndex)
