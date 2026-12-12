"""Records, complete (ADR-053): OCR queue and proposals, multi-document scans split at separator
and cover sheets, ranked search (database and index), watermarked downloads and prints, share
links and the disclosure log, digitisation billing, and the integrity sweep."""

import hashlib
import io
import uuid
from datetime import date, timedelta

import pytest
from PIL import Image
from sqlalchemy import select, update

from syntegra.core.clock import utcnow
from syntegra.core.context import use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.platform.blobstore import BlobMissing, LocalBlobStore
from syntegra.platform.ocr import DevOcr
from syntegra.platform.search_index import (
    POST,
    PRE,
    Hit,
    IndexDoc,
    IndexPage,
    IndexQuery,
    SearchUnavailable,
)
from syntegra.records import api as rec
from syntegra.records import billing, disclosure, integrity, pages, sheets
from syntegra.records import capture as cap
from syntegra.records import search as rsearch
from syntegra.records.models import (
    DocumentAccess,
    DocumentVersion,
    IntegrityIncident,
    OcrRun,
    ShareLink,
)
from syntegra.records.separators import DevDetector
from tests.integration.test_records import _setup
from tests.integration.test_staff import as_
from tests.unit.test_records_capture_units import FORM, image, join, text_pdf

MINUTES = "MINUTES OF THE PTA MEETING\nHeld on 6th March, 2025\nThe levy was agreed."


def scan(content: bytes, **kw) -> rec.ContentIn:
    return rec.ContentIn(content=content, mime="application/pdf", **kw)


class Tamper:
    """A store whose copy of some keys has changed or gone (what the sweep must catch)."""

    def __init__(self, inner: LocalBlobStore) -> None:
        self.inner, self.changed, self.gone = inner, set(), set()

    async def put(self, key, data, *, content_type, sha256):
        await self.inner.put(key, data, content_type=content_type, sha256=sha256)

    async def get(self, key):
        if key in self.gone:
            raise BlobMissing(key)
        data = await self.inner.get(key)
        return data + b"tampered" if key in self.changed else data


async def _batch(sm, a, operator=None, **kw):
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        if not hasattr(a, "lrn"):
            a.lrn = await rec.open_file(
                s,
                a.series["LRN/2"].id,
                rec.FileIn("Eze, Chidi", "Registry C1", person_id=a.pupil),
            )
            a.gov = await rec.open_file(
                s, a.series["GOV/2"].id, rec.FileIn("PTA minutes 2025", "Office", year=2025)
            )
        return await rec.open_batch(
            s,
            a.aba.id,
            rec.BatchIn(
                kw.pop("description", "Box 1"),
                kw.pop("operator_kind", "in_house"),
                operator or a.capt,
                **kw,
            ),
        )


# --------------------------------------------------------------------------- OCR


async def test_ocr_queue_proposes_and_never_applies(sm, world):
    a = await _setup(sm, world)
    b = await _batch(sm, a)
    eng = DevOcr()
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        d1 = await rec.capture(
            s, a.store, b.id, rec.CaptureIn("Scan 1", scan(text_pdf(FORM))), ocr_engine="dev"
        )
        # The station sent its own OCR text: nothing is queued, and its text is proposed from.
        d2 = await rec.capture(
            s,
            a.store,
            b.id,
            rec.CaptureIn(
                "Scan 2",
                scan(text_pdf(MINUTES), ocr_text=MINUTES),
                proposed={"title": "Station's title"},
            ),
            ocr_engine="dev",
        )
        assert d2.status == "captured"
        await cap.run_queued(s, eng, a.store, [d1.id, d2.id])
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        detail = await rec.get_document(s, d1.id)
        assert detail.document.title == "Scan 1" and detail.document.doc_type == "other"
        assert detail.proposed["title"] == "Admission form, Chidi Emmanuel Eze"
        assert detail.proposed["document_date"] == "2022-09-12"
        assert (await rec.get_document(s, d2.id)).proposed["title"] == "Station's title"
        [run] = await cap.document_ocr(s, d1.id)
        assert (run.status, run.confidence, run.pages, run.attempts) == ("done", 99.0, 1, 0)
        assert "ADMISSION" in await rec.version_text(s, d1.id, 1)
        assert await cap.document_ocr(s, d2.id) == []
        # Accepting is a person's act at indexing.
        idx = await rec.index(s, d1.id, rec.IndexIn(accept_proposed=True))
        assert (idx.document.title, idx.document.doc_type) == (
            "Admission form, Chidi Emmanuel Eze",
            "admission_form",
        )
        assert set(idx.document.keywords) == {"chidi emmanuel eze", "2016/0142"}
        queue = await cap.ocr_queue(s)
        assert [q.document_number for q in queue] == [d1.document_number]
        assert await cap.ocr_queue(s, status="failed") == []
        again = await cap.reocr(s, d1.id, "dev")
        assert again.status == "queued"
        with pytest.raises(Conflict, match="already waiting"):
            await cap.reocr(s, d1.id, "dev")
        with pytest.raises(Conflict, match="only a failed run"):
            await cap.retry_ocr(s, again.id)
        with pytest.raises(NotFound):
            await cap.retry_ocr(s, uuid.uuid4())
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        with pytest.raises(Forbidden):
            await cap.ocr_queue(s)
        with pytest.raises(NotFound):
            await cap.reocr(s, d1.id, "dev")
        with pytest.raises(NotFound):
            await cap.document_ocr(s, d1.id)
    # The worker: every run whose time has come, in every tenant.
    assert await cap.process_due(sm, eng, a.store) == {"done": 1}
    assert await cap.process_due(sm, eng, a.store) == {}


async def test_ocr_async_jobs_retries_and_failures(sm, world):
    a = await _setup(sm, world)
    b = await _batch(sm, a)
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        d = await rec.capture(
            s,
            a.store,
            b.id,
            rec.CaptureIn("Minutes", scan(text_pdf(MINUTES, "page two"), page_count=2)),
            ocr_engine="dev",
        )
        eng = DevOcr(asynchronous=True)
        [run] = (await s.execute(select(OcrRun))).scalars()
        assert await cap.process(s, run, eng, a.store) == "running" and run.job_id
        assert await cap.process(s, run, eng, a.store) == "done"
        assert run.pages == 2
        # A rescan: the new version is read again; the old run finishing late changes nothing.
        old = rec.enqueue_ocr(s, await rec._document(s, d.id), 1, "dev")
        await s.flush()
        await rec.add_version(
            s, a.store, d.id, scan(text_pdf(FORM)), note="rescanned", ocr_engine="dev"
        )
        doc = await rec._document(s, d.id)
        before = dict(doc.proposed)
        assert await cap.process(s, old, DevOcr(), a.store) == "done"
        assert doc.proposed == before
        # Unavailable: retried with growing waits, then failed at the limit.
        down = DevOcr(down=True)
        new = (
            await s.execute(select(OcrRun).where(OcrRun.version == 2, OcrRun.status == "queued"))
        ).scalar_one()
        assert await cap.process(s, new, down, a.store, max_attempts=2) == "queued"
        assert new.attempts == 1 and new.next_attempt_at > utcnow() and "down" in new.last_error
        assert await cap.process(s, new, down, a.store, max_attempts=2) == "failed"
        broken = rec.enqueue_ocr(s, doc, 2, "dev")
        await s.flush()
        assert await cap.process(s, broken, DevOcr(broken=True), a.store) == "failed"
        # A job that is still running is polled again later.
        slow = rec.enqueue_ocr(s, doc, 2, "dev")
        slow.status, slow.job_id = "running", "dev-missing"
        await s.flush()
        assert await cap.process(s, slow, DevOcr(), a.store) == "running"
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        with pytest.raises(Forbidden):  # the operator does not run the queue
            await cap.retry_ocr(s, new.id)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        failed = await cap.ocr_queue(s, status="failed")
        assert len(failed) == 2
        assert (await cap.retry_ocr(s, new.id)).status == "queued"


# --------------------------------------------------------------------------- scans and sheets


async def _scan_pdf(sm, a, b):
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        cover = await cap.cover_pdf(s, a.lrn.id)
        sep = await cap.separator_pdf(s, b.id, [cap.SheetIn("minutes", a.gov.id)])
        other = await cap.separator_pdf(s, b.id, [cap.SheetIn()])
    foreign = sheets.separator_sheets([sheets.Separator("X", "BAT-1999-000001", "letter")])
    return join(
        cover,
        text_pdf(FORM),
        sep,
        text_pdf(MINUTES, "Signed: chair"),
        foreign,
        text_pdf("Dear Sir, a letter"),
        other,
    )


async def test_multi_document_scan_split_review_and_file(sm, world):
    a = await _setup(sm, world)
    b = await _batch(sm, a)
    scan_bytes = await _scan_pdf(sm, a, b)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        sheets_pdf = await cap.separator_pdf(
            s, b.id, [cap.SheetIn("letter", copies=2), cap.SheetIn("minutes")]
        )
        assert pages.page_count(sheets_pdf, pages.PDF) == 3
        for bad in (cap.SheetIn("bogus"), cap.SheetIn(copies=0)):
            with pytest.raises(ValidationFailed):
                await cap.separator_pdf(s, b.id, [bad])
        with pytest.raises(ValidationFailed, match="at most 500"):
            await cap.separator_pdf(s, b.id, [cap.SheetIn(copies=200)] * 3)
        cover_text = pages.page_texts(await cap.cover_pdf(s, a.gov.id), pages.PDF)[0]
        assert (
            "PTA minutes 2025" in cover_text and "Abia State Archives once digitised" in cover_text
        )
        other = await rec.open_file(
            s,
            a.series["GOV/1"].id if "GOV/1" in a.series else a.series["GOV/2"].id,
            rec.FileIn("Another", "Office", year=2024),
        )
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        assert pages.page_count(await cap.separator_pdf(s, b.id, []), pages.PDF) == 1
        with pytest.raises(Forbidden):  # covers are for those who manage files
            await cap.cover_pdf(s, a.lrn.id)
        with pytest.raises(ValidationFailed, match="PDF or a TIFF"):
            await cap.submit_scan(
                s, a.store, DevDetector(), b.id, rec.ContentIn(image("JPEG"), "image/jpeg")
            )
        with pytest.raises(ValidationFailed, match="cannot be read"):
            await cap.submit_scan(s, a.store, DevDetector(), b.id, scan(b"%PDF-1.7 nonsense"))
        only = await cap.separator_pdf(s, b.id, [cap.SheetIn()])
        with pytest.raises(ValidationFailed, match="only separator"):
            await cap.submit_scan(s, a.store, DevDetector(), b.id, scan(only))
        sc = await cap.submit_scan(
            s, a.store, DevDetector(), b.id, scan(scan_bytes, original_name="box1.pdf")
        )
        assert (sc.pages, sc.status) == (8, "review")
        assert [(p.first, p.last, p.doc_type, p.file_id) for p in sc.parts] == [
            (2, 2, None, a.lrn.id),
            (4, 5, "minutes", a.gov.id),
            (7, 7, "letter", a.gov.id),
        ]
        assert sc.parts[1].file_reference.endswith("GOV/2/2025/1")
        assert "BAT-1999-000001" in sc.parts[2].note and sc.parts[0].title.startswith("Scanned")
        with pytest.raises(Conflict, match="already been sent"):
            await cap.submit_scan(s, a.store, DevDetector(), b.id, scan(scan_bytes))
        with pytest.raises(Conflict, match="waiting for their split"):
            await rec.finish_batch(s, b.id)
        with pytest.raises(ValidationFailed) as e:
            await cap.correct_scan(
                s,
                sc.id,
                [
                    cap.PartIn(1, 3, "A"),
                    cap.PartIn(3, 4, "  "),
                    cap.PartIn(5, 5, "C", None, uuid.uuid4()),
                ],
            )
        assert "already in another" in str(e.value) and "title" in str(e.value)
        assert "not this institution's" in str(e.value)
        fixed = await cap.correct_scan(
            s,
            sc.id,
            [
                cap.PartIn(7, 7, "Letter to the LGEA", "letter", a.gov.id),
                cap.PartIn(2, 2, "Admission form, Eze", "admission_form", a.lrn.id),
                cap.PartIn(4, 5, "PTA minutes, 6 March 2025", "minutes", a.gov.id),
            ],
        )
        assert [p.first for p in fixed.parts] == [2, 4, 7]
        assert len(await cap.batch_scans(s, b.id)) == 1
    async with sm() as s, s.begin(), as_(a, a.other_capt, a.school):
        with pytest.raises(Forbidden):
            await cap.file_scan(s, a.store, sc.id)
        with pytest.raises(Forbidden):
            await cap.batch_scans(s, b.id)
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        docs = await cap.file_scan(s, a.store, sc.id, ocr_engine="dev")
        assert [(d.title, d.file_id, d.folio, d.page_count) for d in docs] == [
            ("Admission form, Eze", a.lrn.id, 1, 1),
            ("PTA minutes, 6 March 2025", a.gov.id, 1, 2),
            ("Letter to the LGEA", a.gov.id, 2, 1),
        ]
        assert docs[0].classification == "confidential" and docs[1].classification == "internal"
        await cap.run_queued(s, DevOcr(), a.store, [d.id for d in docs])
        with pytest.raises(Conflict, match="has been filed"):
            await cap.file_scan(s, a.store, sc.id)
        with pytest.raises(Conflict, match="has been filed"):
            await cap.correct_scan(s, sc.id, [cap.PartIn(1, 1, "x")])
        # A TIFF from the station, and a sheet naming files the register does not know.
        tif = await cap.submit_scan(
            s, a.store, DevDetector(), b.id, rec.ContentIn(image("TIFF", 2), "image/tiff")
        )
        assert [(p.first, p.last) for p in tif.parts] == [(1, 2)]
        await cap.file_scan(s, a.store, tif.id)
        for raw, problem in (
            ("not-a-uuid", "not on the register"),
            (str(uuid.uuid4()), "another institution"),
        ):
            odd = sheets.separator_sheets([sheets.Separator("X", b.batch_number, None, None, raw)])
            got = await cap.submit_scan(
                s, a.store, DevDetector(), b.id, scan(join(odd, text_pdf(f"doc {raw}")))
            )
            assert problem in got.parts[0].note and got.parts[0].file_id is None
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        assert len(await cap.batch_scans(s, b.id)) == 4
    async with sm() as s, s.begin(), as_(a, a.arch, a.tenant.root_scope_node_id):
        plan = await rec.adopt_plan(s, a.umu.id)
        elsewhere = await rec.open_file(
            s, next(x.id for x in plan if x.code == "GOV/2"), rec.FileIn("Minutes", "Office")
        )
        with pytest.raises(ValidationFailed, match="another institution"):
            await cap.separator_pdf(s, b.id, [cap.SheetIn(file_id=elsewhere.id)])
        assert (await rec.get_document(s, docs[1].id)).proposed["doc_type"] == "minutes"
        assert other.file_number.endswith("2024/1")


async def test_scan_checksum_and_closed_batches(sm, world):
    a = await _setup(sm, world)
    b = await _batch(sm, a)
    store = Tamper(a.store)
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        sc = await cap.submit_scan(s, store, DevDetector(), b.id, scan(text_pdf("one", "two")))
        key = (await cap._scan(s, sc.id)).blob_key
        store.changed.add(key)
        with pytest.raises(Conflict, match="checksum"):
            await cap.file_scan(s, store, sc.id)
        store.changed.clear()
        await rec.capture(s, store, b.id, rec.CaptureIn("Loose", scan(text_pdf("x"))))
        await cap.file_scan(s, store, sc.id)
        await rec.finish_batch(s, b.id)
        with pytest.raises(Conflict, match="capture is finished"):
            await cap.submit_scan(s, store, DevDetector(), b.id, scan(text_pdf("late")))
    b2 = await _batch(sm, a, description="Box 2")
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        # A scan left in review when the batch was closed cannot be filed afterwards.
        late = await cap.submit_scan(s, store, DevDetector(), b2.id, scan(text_pdf("late two")))
        await rec.capture(s, store, b2.id, rec.CaptureIn("Loose", scan(text_pdf("y"))))
        row = await cap._scan(s, late.id)
        row.status = "filed"
        await rec.finish_batch(s, b2.id)
        row.status = "review"
        await s.flush()
        with pytest.raises(Conflict, match="capture is finished"):
            await cap.file_scan(s, store, late.id)
        with pytest.raises(NotFound):
            await cap.file_scan(s, store, uuid.uuid4())


# --------------------------------------------------------------------------- ranked search


async def _corpus(sm, a):
    """Four verified documents: the order a search should give is known."""
    b = await _batch(sm, a)
    texts = {
        "Admission form, Chidi Eze": (FORM, a.lrn.id, "admission_form"),
        "PTA minutes, 6 March 2025": (MINUTES + " Chidi Eze's mother spoke.", a.gov.id, "minutes"),
        "Levy receipt": ("Receipt for the PTA levy paid by Mrs Eze", a.gov.id, "receipt"),
        "Timetable": ("Primary 4 timetable", a.gov.id, "plan"),
    }
    ids = {}
    async with sm() as s, s.begin(), as_(a, a.capt, a.school):
        for title, (text, file_id, kind) in texts.items():
            d = await rec.capture(
                s,
                a.store,
                b.id,
                rec.CaptureIn(
                    title,
                    scan(text_pdf(text), ocr_text=text),
                    file_id=file_id,
                    doc_type=kind,
                    document_date=date(2025, 3, 6) if kind == "minutes" else None,
                ),
            )
            ids[title] = d.id
        await rec.finish_batch(s, b.id)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        await rec.check_batch(s, b.id, sampled=1, defects=0, accept=True)
        await rec.index(
            s, ids["Admission form, Chidi Eze"], rec.IndexIn(links=[("learner", a.pupil)])
        )
    return ids


async def test_ranked_search_in_the_database(sm, world):
    a = await _setup(sm, world)
    await _batch(sm, a)
    ids = await _corpus(sm, a)
    mysql = "mysql" in str(sm.kw["bind"].url)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        for fulltext in (False, True) if mysql else (False,):
            page = await rec.ranked_sql(s, rec.SearchIn(text="eze"), fulltext=fulltext)
            titles = [f.document.title for f in page.items]
            assert titles[0] == "Admission form, Chidi Eze"  # the title match ranks first
            assert set(titles) == {
                "Admission form, Chidi Eze",
                "PTA minutes, 6 March 2025",
                "Levy receipt",
            }
            assert page.total == 3 and page.ranked_by == "database"
            assert all(f.score and f.score > 0 for f in page.items)
        top = (await rec.ranked_sql(s, rec.SearchIn(text="eze"))).items[0]
        assert any(hit and t.lower() == "eze" for t, hit in top.snippet)
        second = await rec.ranked_sql(s, rec.SearchIn(text="eze", limit=1, offset=1))
        assert (second.total, len(second.items), second.offset) == (3, 1, 1)
        browse = await rec.ranked_sql(s, rec.SearchIn())
        assert browse.items[0].document.title == "PTA minutes, 6 March 2025"  # dated first
        assert browse.items[0].score is None and browse.items[0].snippet == []
        only = await rec.ranked_sql(s, rec.SearchIn(classification="confidential"))
        assert [f.document.title for f in only.items] == ["Admission form, Chidi Eze"]
        dated = await rec.ranked_sql(
            s, rec.SearchIn(date_from=date(2025, 1, 1), date_to=date(2025, 12, 31))
        )
        assert dated.total == 1
        person = await rec.ranked_sql(s, rec.SearchIn(link_kind="learner", link_target=a.pupil))
        assert [f.document.id for f in person.items] == [ids["Admission form, Chidi Eze"]]
    # Trimmed before it returns: a teacher reads Internal, and the total counts only that.
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        page = await rec.ranked_sql(s, rec.SearchIn(text="eze"))
        assert page.total == 2 and "Admission form, Chidi Eze" not in {
            f.document.title for f in page.items
        }
        assert (await rec.ranked_sql(s, rec.SearchIn(classification="confidential"))).total == 0


class MemoryIndex:
    """An in-memory stand-in for OpenSearch that honours the same query."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, IndexDoc]] = {}
        self.down = False
        self.queries: list[IndexQuery] = []
        self.highlight = True

    async def ensure(self, tenant):
        if self.down:
            raise SearchUnavailable("down")
        self.docs.setdefault(tenant, {})

    async def put(self, tenant, docs):
        for d in docs:
            self.docs[tenant][d.id] = d

    async def reset(self, tenant):
        self.docs[tenant] = {}

    async def query(self, tenant, q):
        if self.down:
            raise SearchUnavailable("down")
        self.queries.append(q)
        hits = []
        for d in self.docs.get(tenant, {}).values():
            if d.classification not in q.levels or q.scope not in d.scopes:
                continue
            if any(getattr(d, k) != v and v not in d.links for k, v in q.filters.items()):
                continue
            hay = f"{d.document_number} {d.title} {' '.join(d.keywords)} {d.text}".lower()
            terms = (q.text or "").split()
            if not all(t in hay for t in terms):
                continue
            score = sum(4 * (t in d.title.lower()) + 1 for t in terms) if terms else None
            hl = None
            if terms and self.highlight and terms[0] in d.text.lower():
                i = d.text.lower().index(terms[0])
                hl = (
                    d.text[:i]
                    + PRE
                    + d.text[i : i + len(terms[0])]
                    + POST
                    + d.text[i + len(terms[0]) :]
                )
            hits.append(Hit(d.id, score, hl))
        hits.sort(key=lambda h: -(h.score or 0))
        return IndexPage(len(hits), hits[q.offset : q.offset + q.size])


async def test_search_through_the_index(sm, world):
    a = await _setup(sm, world)
    await _batch(sm, a)
    ids = await _corpus(sm, a)
    index = MemoryIndex()
    assert await rsearch.push_due(sm, index) == 4
    assert await rsearch.push_due(sm, index) == 0  # nothing changed since
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        page = await rsearch.ranked(s, rec.SearchIn(text="eze"), index)
        assert page.ranked_by == "opensearch" and page.total == 3
        assert page.items[0].document.title == "Admission form, Chidi Eze"
        assert any(hit for _, hit in page.items[0].snippet)
        q = index.queries[-1]
        assert q.scope == str(a.school) and "confidential" in q.levels
        got = await rsearch.ranked(
            s,
            rec.SearchIn(link_kind="learner", link_target=a.pupil, doc_type="admission_form"),
            index,
        )
        assert [f.document.id for f in got.items] == [ids["Admission form, Chidi Eze"]]
        assert index.queries[-1].filters["links"] == f"learner:{a.pupil}"
        index.highlight = False
        plain = await rsearch.ranked(s, rec.SearchIn(text="levy", link_target=a.pupil), index)
        assert plain.total == 0 and index.queries[-1].filters["links"] == str(a.pupil)
        levy = await rsearch.ranked(s, rec.SearchIn(text="levy"), index)
        assert levy.items[0].snippet  # made from the database when the index gives none
        # The kind of link alone is not an index filter: the database answers.
        assert (await rsearch.ranked(s, rec.SearchIn(link_kind="staff"), index)).ranked_by == (
            "database"
        )
        assert (await rsearch.ranked(s, rec.SearchIn(), None)).ranked_by == "database"
        index.down = True
        assert (await rsearch.ranked(s, rec.SearchIn(text="eze"), index)).ranked_by == "database"
        index.down = False
    # A stale index never shows more than the database: raised to Restricted, the head's view
    # keeps it, the teacher's index hit for an Internal record now Confidential is dropped.
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        await rec.reclassify(s, ids["Levy receipt"], "confidential", reason="names a parent")
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        stale = await rsearch.ranked(s, rec.SearchIn(text="levy"), index)
        # The index still says internal; the database says no, so only the minutes remain.
        assert [f.document.title for f in stale.items] == ["PTA minutes, 6 March 2025"]
    assert await rsearch.push_due(sm, index) == 1  # the reclassification is sent
    index.down = True
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        await rec.reclassify(s, ids["Timetable"], "confidential", reason="draft")
    assert await rsearch.push_due(sm, index) == 0  # unreachable: tried again later
    index.down = False
    assert await rsearch.reindex(sm, index, "NG-AB") == 4
    with pytest.raises(ValueError, match="no active tenant"):
        await rsearch.reindex(sm, index, "XX-NONE")


# --------------------------------------------------------------------------- disclosure


async def _docs_for_disclosure(sm, a):
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        out = {}
        for name, kw in {
            "confidential": {"file": scan(text_pdf(FORM))},
            "internal": {
                "file": scan(text_pdf(MINUTES)),
                "classification": "internal",
                "series_id": a.series["GOV/2"].id,
            },
            "photo": {"file": rec.ContentIn(image("JPEG"), "image/jpeg")},
            "special": {"file": scan(text_pdf("Concern")), "classification": "special"},
        }.items():
            d = await rec.upload(
                s, a.store, a.aba.id, rec.CaptureIn(name.capitalize(), source="upload", **kw)
            )
            out[name] = d.id
    return out


async def test_watermarks_prints_and_share_links(sm, world):
    a = await _setup(sm, world)
    await _batch(sm, a)
    ids = await _docs_for_disclosure(sm, a)
    base = "https://records.example"
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        got, marked = await disclosure.rendition(s, a.store, ids["confidential"], base_url=base)
        assert marked and got.mime == "application/pdf"
        text = pages.page_texts(got.content, pages.PDF)[0]
        assert (
            "head@central.example" in text and got.sha256 != hashlib.sha256(got.content).hexdigest()
        )
        photo, marked = await disclosure.rendition(s, a.store, ids["photo"], base_url=base)
        assert marked and Image.open(io.BytesIO(photo.content)).format == "JPEG"
        printed, _ = await disclosure.rendition(
            s, a.store, ids["photo"], base_url=base, printing=True, purpose="transfer file"
        )
        assert printed.mime == "application/pdf" and printed.filename.endswith("-print.pdf")
        assert "Purpose: transfer file" in pages.page_texts(printed.content, pages.PDF)[0]
        log = (
            (
                await s.execute(
                    select(DocumentAccess.action).where(DocumentAccess.document_id == ids["photo"])
                )
            )
            .scalars()
            .all()
        )
        assert sorted(log) == ["download", "download", "print"]
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        plain, marked = await disclosure.rendition(s, a.store, ids["internal"], base_url=base)
        assert not marked and plain.content == text_pdf(MINUTES)
        printed, marked = await disclosure.rendition(
            s, a.store, ids["internal"], base_url=base, printing=True
        )
        assert not marked
        assert f"{base}/app/documents/{ids['internal']}" in [
            r.text
            for r in __import__("zxingcpp").read_barcodes(
                next(pages.page_images(printed.content, pages.PDF, 150))
            )
        ]
        with pytest.raises(NotFound):
            await disclosure.shares(s, ids["confidential"])
        with pytest.raises(Forbidden):  # teachers do not share records outside
            await disclosure.create_share(
                s, ids["internal"], recipient="WAEC", reason="x", days=7, base_url=base
            )
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        for kw, err in (
            ({"days": 0}, ValidationFailed),
            ({"days": 31}, ValidationFailed),
            ({"recipient": " "}, ValidationFailed),
            ({"document_id": uuid.uuid4()}, NotFound),
        ):
            args = {
                "document_id": ids["confidential"],
                "recipient": "WAEC Lagos",
                "reason": "verify a result",
                "days": 7,
            } | kw
            with pytest.raises(err):
                await disclosure.create_share(s, base_url=base, **args)
        with pytest.raises(ValidationFailed):
            await disclosure.create_share(
                s,
                ids["confidential"],
                recipient="X",
                reason="y",
                days=10,
                base_url=base,
                max_days=5,
            )
        made = await disclosure.create_share(
            s,
            ids["confidential"],
            recipient="WAEC Lagos",
            reason="verify a result",
            days=7,
            base_url=base,
        )
        assert made.url.startswith(f"{base}/v1/shared/") and made.share.status == "active"
        token = made.url.rsplit("/", 1)[1]
        second = await disclosure.create_share(
            s,
            ids["confidential"],
            recipient="High Court Aba",
            reason="subpoena 12/2026",
            days=1,
            base_url=base,
        )
    async with sm() as s, s.begin(), as_(a, a.arch, a.tenant.root_scope_node_id):
        with pytest.raises(Forbidden, match="safeguarding"):
            await disclosure.create_share(
                s, ids["special"], recipient="Court", reason="order", days=1, base_url=base
            )
    async with sm() as s, s.begin():
        with pytest.raises(NotFound):
            await disclosure.shared_context(s, "nope")
        ctx = await disclosure.shared_context(s, token)
        with use_context(ctx):
            got = await disclosure.open_shared(s, a.store, token)
            assert "shared with WAEC Lagos" in pages.page_texts(got.content, pages.PDF)[0]
            with pytest.raises(NotFound):
                await disclosure.open_shared(s, a.store, "nope")
            tampered = Tamper(a.store)
            key = (
                await s.execute(
                    select(DocumentVersion.blob_key).where(
                        DocumentVersion.document_id == ids["confidential"]
                    )
                )
            ).scalar_one()
            tampered.changed.add(key)
            with pytest.raises(Conflict, match="checksum"):
                await disclosure.open_shared(s, tampered, token)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        links, log = await disclosure.shares(s, ids["confidential"])
        assert [x.opened for x in links] == [1, 0]
        assert [x.action for x in log] == ["created", "created", "opened"]
        assert (await disclosure.revoke_share(s, second.share.id)).status == "revoked"
        with pytest.raises(Conflict, match="already revoked"):
            await disclosure.revoke_share(s, second.share.id)
        with pytest.raises(NotFound):
            await disclosure.revoke_share(s, uuid.uuid4())
        await s.execute(
            update(ShareLink)
            .where(ShareLink.id == made.share.id)
            .values(expires_at=utcnow() - timedelta(minutes=1))
        )
        links, _ = await disclosure.shares(s, ids["confidential"])
        assert [x.status for x in links] == ["expired", "revoked"]
    async with sm() as s, s.begin():
        for t, why in ((token, "expired"), (second.url.rsplit("/", 1)[1], "revoked")):
            ctx = await disclosure.shared_context(s, t)
            with use_context(ctx), pytest.raises(NotFound, match=why):
                await disclosure.open_shared(s, a.store, t)


# --------------------------------------------------------------------------- billing


async def test_digitisation_billing(sm, world):
    a = await _setup(sm, world)
    await _batch(sm, a)
    async with sm() as s, s.begin(), as_(a, a.arch, a.tenant.root_scope_node_id):
        state = await billing.create_contract(
            s,
            billing.ContractIn(
                "ABIA/DIG/2026/01",
                "Imaging Services Ltd",
                2_500,
                10_000,
                date(2026, 1, 1),
                date(2026, 12, 31),
                demo=True,
            ),
        )
        assert (state.statements, state.approved_amount, state.demo) == (0, 0, True)
        for data, err in (
            (billing.ContractIn("ABIA/DIG/2026/01", "Again", 1, 1, date(2026, 1, 1)), Conflict),
            (billing.ContractIn(" ", "X", 1, 1, date(2026, 1, 1)), ValidationFailed),
            (billing.ContractIn("R2", "X", -1, 1, date(2026, 1, 1)), ValidationFailed),
            (
                billing.ContractIn("R3", "X", 1, 1, date(2026, 2, 1), date(2026, 1, 1)),
                ValidationFailed,
            ),
        ):
            with pytest.raises(err):
                await billing.create_contract(s, data)
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        with pytest.raises(Forbidden):
            await billing.create_contract(s, billing.ContractIn("R9", "X", 1, 1, date(2026, 1, 1)))
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        assert [c.contract_reference for c in await billing.contracts(s)] == ["ABIA/DIG/2026/01"]
        with pytest.raises(ValidationFailed, match="only a contractor"):
            await rec.open_batch(
                s, a.aba.id, rec.BatchIn("Box", "in_house", a.capt, contract_id=state.id)
            )
        with pytest.raises(NotFound):
            await rec.open_batch(
                s, a.aba.id, rec.BatchIn("Box", "contractor", a.capt, contract_id=uuid.uuid4())
            )
        # The second records officer scans this batch (an in-house team under the contract).
        b = await rec.open_batch(
            s,
            a.aba.id,
            rec.BatchIn("Demonstration box", "contractor", a.rec2, contract_id=state.id),
        )
        assert (b.contractor_name, b.contract_reference) == (
            "Imaging Services Ltd",
            "ABIA/DIG/2026/01",
        )
        with pytest.raises(Forbidden, match="above your scope"):
            await billing.close_contract(s, state.id)
    async with sm() as s, s.begin(), as_(a, a.rec2, a.school):
        for n in (3, 1):
            await rec.capture(
                s,
                a.store,
                b.id,
                rec.CaptureIn(f"Doc {n}", scan(text_pdf(*["p"] * n), page_count=n)),
            )
        await rec.capture(s, a.store, b.id, rec.CaptureIn("No count", scan(text_pdf("q", "r"))))
        await rec.finish_batch(s, b.id)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        await rec.check_batch(s, b.id, sampled=1, defects=0, accept=True)
        [st] = await billing.statements(s, contract_id=state.id)
        # 3 + 1 + 1 (no page count: one) pages at 25.00 and 3 documents at 100.00
        assert (st.pages, st.documents, st.amount, st.status) == (5, 3, 42_500, "draft")
        assert st.statement_number.startswith("DBS-") and st.demo
        assert await billing.statements(s, status="approved") == []
        assert len(await billing.statements(s, batch_id=b.id)) == 1
    async with sm() as s, s.begin(), as_(a, a.rec2, a.school):
        with pytest.raises(Conflict, match="cannot approve"):
            await billing.decide(s, st.id, approve=True)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        with pytest.raises(ValidationFailed, match="why"):
            await billing.decide(s, st.id, approve=False)
        with pytest.raises(NotFound):
            await billing.decide(s, uuid.uuid4(), approve=True)
        done = await billing.decide(s, st.id, approve=True, note="Checked against the box list")
        assert (done.status, done.decided_by) == ("approved", a.rec)
        with pytest.raises(Conflict, match="already approved"):
            await billing.decide(s, st.id, approve=True)
        [c] = await billing.contracts(s)
        assert (c.statements, c.approved_amount, c.draft_amount) == (1, 42_500, 0)
    async with sm() as s, s.begin(), as_(a, a.arch, a.tenant.root_scope_node_id):
        assert (await billing.close_contract(s, state.id)).status == "closed"
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        with pytest.raises(Conflict, match="closed"):
            await rec.open_batch(
                s, a.aba.id, rec.BatchIn("Box", "contractor", a.capt, contract_id=state.id)
            )


# --------------------------------------------------------------------------- integrity


async def test_integrity_sweep_raises_incidents(sm, world):
    a = await _setup(sm, world)
    await _batch(sm, a)
    ids = await _docs_for_disclosure(sm, a)
    store = Tamper(a.store)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        keys = {
            d: (
                await s.execute(
                    select(rec.DocumentVersion.blob_key).where(rec.DocumentVersion.document_id == d)
                )
            ).scalar_one()
            for d in ids.values()
        }
    assert await integrity.sweep(sm, store, batch=3) == {"checked": 3, "incidents": 0}
    assert await integrity.sweep(sm, store, batch=3) == {"checked": 1, "incidents": 0}
    store.changed.add(keys[ids["confidential"]])
    store.gone.add(keys[ids["photo"]])
    assert await integrity.sweep(sm, store, batch=10) == {"checked": 4, "incidents": 2}
    assert await integrity.sweep(sm, store, batch=10) == {"checked": 4, "incidents": 0}
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        items, sweep = await integrity.incidents(s, status="open")
        assert sorted(i.kind for i in items) == ["mismatch", "missing"]
        assert (sweep.checked, sweep.failures, sweep.passes) == (12, 2, 3)
        mismatch = next(i for i in items if i.kind == "mismatch")
        assert mismatch.actual_sha256 and mismatch.actual_sha256 != mismatch.expected_sha256
        with pytest.raises(ValidationFailed):
            await integrity.resolve(s, mismatch.id, " ")
        done = await integrity.resolve(s, mismatch.id, "Restored from the replica")
        assert done.status == "resolved" and done.resolved_by == a.rec
        with pytest.raises(Conflict):
            await integrity.resolve(s, mismatch.id, "again")
        with pytest.raises(NotFound):
            await integrity.resolve(s, uuid.uuid4(), "x")
        assert len((await integrity.incidents(s))[0]) == 2
    async with sm() as s, s.begin(), as_(a, a.arch, a.tenant.root_scope_node_id):
        assert len((await integrity.incidents(s, status="open"))[0]) == 1
    async with sm() as s, s.begin(), as_(a, a.tch, a.school):
        with pytest.raises(Forbidden):
            await integrity.incidents(s)
    async with sm() as s, s.begin():
        rows = await s.execute(
            select(IntegrityIncident).execution_options(syntegra_platform_bypass=True)
        )
        assert len(rows.scalars().all()) == 2


# --------------------------------------------------------------------------- HTTP


async def test_http(client, app, sm, world):
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    n = iter(range(1000))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"k{next(n)}"}

    async def post(url, headers, **kw):
        """Every POST is sent twice with one key: the second is the stored reply (§10.4)."""
        first = await client.post(url, headers=headers, **kw)
        again = await client.post(url, headers=headers, **kw)
        if first.status_code < 300:
            assert again.headers.get("idempotent-replayed") == "true", url
        return first

    recs = await login("records@central.example", a.school)
    recs2 = await login("records2@central.example", a.school)
    capt = await login("scanner@contractor.example", a.school)
    head = await login("head@central.example", a.school)
    tch = await login("teacher@central.example", a.school)
    arch = await login("archives@abia.example", root)

    # A contract, and a contractor's batch billed under it.
    r = await post(
        "/v1/digitisation-contracts",
        headers=k(arch),
        json={
            "contract_reference": "ABIA/DIG/2026/02",
            "contractor_name": "Imaging Services Ltd",
            "rate_per_page": 2500,
            "rate_per_document": 10000,
            "starts_on": "2026-01-01",
        },
    )
    assert r.status_code == 201, r.text
    contract = r.json()["id"]
    assert len((await client.get("/v1/digitisation-contracts", headers=recs)).json()["items"]) == 1
    await _batch(sm, a)  # the files
    r = await post(
        f"/v1/institutions/{a.aba.id}/batches",
        headers=k(recs),
        json={
            "description": "Box 7",
            "operator_kind": "contractor",
            "operator_user_id": str(a.capt),
            "contract_id": contract,
        },
    )
    assert r.status_code == 201, r.text
    batch = r.json()
    # Sheets: separator sheets for the batch, and a file's cover.
    r = await client.get(
        f"/v1/batches/{batch['id']}/separator-sheets.pdf",
        params={"doc_type": ["minutes", "letter"], "file_id": str(a.gov.id), "copies": 2},
        headers=recs,
    )
    assert r.headers["content-type"] == "application/pdf"
    assert pages.page_count(r.content, pages.PDF) == 4
    r = await client.get(f"/v1/batches/{batch['id']}/separator-sheets.pdf", headers=capt)
    sep = r.content
    cover = (await client.get(f"/v1/files/{a.lrn.id}/cover-sheet.pdf", headers=recs)).content
    # The operator sends one scan of the box; it splits at the sheets and is filed.
    box = join(cover, text_pdf(FORM), sep, text_pdf(MINUTES))
    r = await post(
        f"/v1/batches/{batch['id']}/scans",
        headers=k(capt),
        files={"file": ("box7.pdf", box, "application/pdf")},
    )
    assert r.status_code == 201, r.text
    sc = r.json()
    assert [(p["first"], p["last"]) for p in sc["parts"]] == [(2, 2), (4, 4)]
    r = await client.get(f"/v1/batches/{batch['id']}/scans", headers=capt)
    assert len(r.json()["items"]) == 1
    r = await post(
        f"/v1/scans/{sc['id']}/parts",
        headers=k(capt),
        json={
            "parts": [
                {
                    "first": 2,
                    "last": 2,
                    "title": "Admission form",
                    "doc_type": "admission_form",
                    "file_id": str(a.lrn.id),
                },
                {
                    "first": 4,
                    "last": 4,
                    "title": "Minutes of the PTA",
                    "doc_type": "minutes",
                    "file_id": str(a.gov.id),
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    r = await post(f"/v1/scans/{sc['id']}/file", headers=k(capt))
    docs = r.json()["items"]
    assert [d["title"] for d in docs] == ["Admission form", "Minutes of the PTA"]
    # A single scan and a rescan are read at once in dev (the OCR worker in production).
    r = await post(
        f"/v1/batches/{batch['id']}/documents",
        headers=k(capt),
        files={
            "file": ("x.pdf", text_pdf("Receipt for the levy"), "application/pdf"),
            "metadata": (None, '{"title": "Receipt"}'),
        },
    )
    assert r.status_code == 201, r.text
    receipt = r.json()["id"]
    r = await post(
        f"/v1/documents/{receipt}/versions",
        headers=k(capt),
        files={
            "file": ("y.pdf", text_pdf("Receipt for the PTA levy, rescanned"), "application/pdf"),
            "metadata": (None, '{"note": "rescanned"}'),
        },
    )
    assert r.status_code == 201, r.text
    assert (await post(f"/v1/batches/{batch['id']}/finish", headers=k(capt))).status_code == 200
    r = await post(
        f"/v1/batches/{batch['id']}/check",
        headers=k(recs),
        json={"sampled": 1, "defects": 0, "accept": True},
    )
    assert r.json()["status"] == "accepted"
    # The OCR queue, a document's runs, a re-read and a retry.
    r = await client.get("/v1/ocr-runs", headers=recs)
    assert {x["status"] for x in r.json()["items"]} == {"done"}
    r = await client.get(f"/v1/documents/{docs[0]['id']}/ocr", headers=recs)
    assert r.json()["items"][0]["confidence"] == 99.0
    detail = (await client.get(f"/v1/documents/{docs[0]['id']}", headers=recs)).json()
    assert detail["proposed"]["title"] == "Admission form, Chidi Emmanuel Eze"
    r = await post(f"/v1/documents/{docs[0]['id']}/ocr", headers=k(recs))
    assert r.status_code == 201 and r.json()["status"] == "done"
    async with sm() as s, s.begin():
        await s.execute(
            update(OcrRun)
            .where(OcrRun.document_id == uuid.UUID(docs[0]["id"]))
            .values(status="failed")
            .execution_options(syntegra_platform_bypass=True)
        )
    run = (await client.get("/v1/ocr-runs", params={"status": "failed"}, headers=recs)).json()
    r = await post(f"/v1/ocr-runs/{run['items'][0]['id']}/retry", headers=k(recs))
    assert r.json()["status"] == "done"
    engine = app.state.ocr
    app.state.ocr = None
    r = await post(f"/v1/documents/{docs[0]['id']}/ocr", headers=k(recs))
    assert r.status_code == 409
    app.state.ocr = engine
    # Indexing accepts the proposal; search ranks and shows the passage.
    r = await post(
        f"/v1/documents/{docs[0]['id']}/index", headers=k(recs), json={"accept_proposed": True}
    )
    assert r.json()["document"]["doc_type"] == "admission_form"
    r = await client.get("/v1/documents", params={"q": "levy", "limit": 1}, headers=head)
    body = r.json()
    assert (body["total"], body["ranked_by"], len(body["items"])) == (2, "database", 1)
    assert any(s["hit"] for s in body["items"][0]["snippet"]), body["items"]
    r = await client.get("/v1/documents", params={"classification": "confidential"}, headers=tch)
    assert r.json()["total"] == 0
    # Downloads and prints: watermarked for Confidential, with the record's QR on prints.
    r = await client.get(f"/v1/documents/{docs[0]['id']}/content", headers=head)
    assert r.headers["x-watermarked"] == "true"
    r = await client.get(f"/v1/documents/{docs[1]['id']}/content", headers=tch)
    assert r.headers["x-watermarked"] == "false"
    r = await client.get(f"/v1/documents/{docs[0]['id']}/print", headers=head)
    assert r.headers["content-type"] == "application/pdf"
    # Share with an outside party; it opens without signing in, and is logged.
    r = await post(
        f"/v1/documents/{docs[0]['id']}/shares",
        headers=k(head),
        json={"recipient": "WAEC Lagos", "reason": "verify a record", "days": 7},
    )
    assert r.status_code == 201, r.text
    share = r.json()
    token = share["url"].rsplit("/", 1)[1]
    r = await client.get(f"/v1/shared/{token}")
    assert r.status_code == 200 and r.headers["referrer-policy"] == "no-referrer"
    assert (await client.get("/v1/shared/not-a-token")).status_code == 404
    r = await client.get(f"/v1/documents/{docs[0]['id']}/shares", headers=head)
    assert [x["action"] for x in r.json()["disclosures"]] == ["created", "opened"]
    r = await post(f"/v1/shares/{share['share']['id']}/revoke", headers=k(head))
    assert r.json()["status"] == "revoked"
    # Billing: the accepted batch's statement, approved by the records officer.
    r = await client.get("/v1/billing-statements", params={"batch_id": batch["id"]}, headers=recs)
    [st] = r.json()["items"]
    assert (st["documents"], st["status"]) == (3, "draft")
    r = await post(
        f"/v1/billing-statements/{st['id']}/decision", headers=k(recs), json={"approve": True}
    )
    assert r.json()["status"] == "approved"
    r = await post(f"/v1/digitisation-contracts/{contract}/close", headers=k(arch))
    assert r.json()["status"] == "closed"
    # Integrity: a sweep finds nothing wrong; incidents are listed with the sweep's position.
    await integrity.sweep(sm, app.state.document_store)
    r = await client.get("/v1/integrity-incidents", headers=recs)
    assert r.json()["items"] == [] and r.json()["sweep"]["passes"] == 1
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        v = (
            (
                await s.execute(
                    select(DocumentVersion).execution_options(syntegra_platform_bypass=True)
                )
            )
            .scalars()
            .first()
        )
        s.add(
            IntegrityIncident(
                tenant_id=v.tenant_id,
                scope_node_id=v.scope_node_id,
                version_id=v.id,
                document_id=v.document_id,
                kind="missing",
                expected_sha256=v.sha256,
                detected_at=utcnow(),
                status="open",
            )
        )
        await s.flush()
    [inc] = (
        await client.get("/v1/integrity-incidents", params={"status": "open"}, headers=recs)
    ).json()["items"]
    r = await post(
        f"/v1/integrity-incidents/{inc['id']}/resolve", headers=k(recs), json={"note": "restored"}
    )
    assert r.json()["status"] == "resolved"
    # The paper goes to the State Archives once digitised.
    async with sm() as s, s.begin(), as_(a, a.rec2, a.school):
        await rec.verify(s, uuid.UUID(docs[0]["id"]))
        await rec.mark_digitised(s, a.lrn.id)
    r = await client.get(f"/v1/institutions/{a.aba.id}/archive-transfers/due", headers=recs)
    assert [x["file"]["id"] for x in r.json()["items"]] == [str(a.lrn.id)]
    r = await post(
        f"/v1/institutions/{a.aba.id}/archive-transfers",
        headers=k(recs),
        json={"files": [{"file_id": str(a.lrn.id), "box": "B0"}]},
    )
    r = await post(f"/v1/archive-transfers/{r.json()['id']}/cancel", headers=k(recs))
    assert r.json()["status"] == "cancelled"
    r = await post(
        f"/v1/institutions/{a.aba.id}/archive-transfers",
        headers=k(recs),
        json={"files": [{"file_id": str(a.lrn.id), "box": "B1"}]},
    )
    assert r.status_code == 201, r.text
    t = r.json()["id"]
    assert (await post(f"/v1/archive-transfers/{t}/approve", headers=k(recs2))).json()[
        "status"
    ] == "approved"
    r = await post(
        f"/v1/archive-transfers/{t}/hand-over",
        headers=k(recs),
        json={"reference": "ABSA/TR/2026/09", "on": str(date.today())},
    )
    assert r.json()["status"] == "handed_over", r.text
    r = await post(f"/v1/archive-transfers/{t}/receive", headers=k(arch), json={})
    assert r.json()["status"] == "received"
    r = await client.get("/v1/archive-transfers", params={"status": "received"}, headers=arch)
    assert len(r.json()["items"]) == 1
    assert (await client.get(f"/v1/archive-transfers/{t}", headers=recs)).json()["files"] == 1
    r = await client.get(f"/v1/archive-transfers/{t}/list.csv", headers=recs)
    assert r.headers["content-type"].startswith("text/csv") and "B1" in r.text
    r = await client.get(f"/v1/archive-transfers/{t}/list.pdf", headers=arch)
    assert r.headers["content-type"] == "application/pdf"
    r = await post(
        f"/v1/institutions/{a.aba.id}/archive-transfers",
        headers=k(recs),
        json={"files": [{"file_id": str(a.gov.id), "box": "B2"}]},
    )
    assert r.status_code == 422 and "not digitised" in r.text
    r = await client.get(f"/v1/institutions/{a.aba.id}/disposition-due", headers=arch)
    assert [x["id"] for x in r.json()["items"]] == [str(a.lrn.id)]
    r = await post(
        f"/v1/files/{a.lrn.id}/disposition",
        headers=k(arch),
        json={"action": "retain", "reason": "Historic value"},
    )
    assert r.status_code == 201, r.text
    assert (
        await client.get(f"/v1/institutions/{a.aba.id}/disposition-due", headers=recs)
    ).status_code == 403


# --------------------------------------------------------------------------- CLI


async def test_cli(monkeypatch, sm, engine, world, capsys):
    from syntegra import cli
    from syntegra.platform import search_index
    from syntegra.platform.settings import Settings

    a = await _setup(sm, world)
    index = MemoryIndex()
    monkeypatch.setattr(cli, "make_engine", lambda url: engine)
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(env="test"))
    with pytest.raises(SystemExit, match="nothing to do"):
        await cli.records_reindex("NG-AB")
    await cli.records_worker(True)
    assert '"integrity"' in capsys.readouterr().out
    monkeypatch.setattr(search_index, "build_search_index", lambda settings: index)
    async with sm() as s, s.begin(), as_(a, a.rec, a.school):
        await rec.upload(s, a.store, a.aba.id, rec.CaptureIn("Policy", scan(text_pdf("x"))))
    await cli.records_reindex("NG-AB")
    assert capsys.readouterr().out.strip() == '{"indexed": 1}'
    monkeypatch.setattr(
        "syntegra.platform.ocr.build_ocr", lambda settings: None
    )  # OCR switched off: the worker only indexes and sweeps
    await cli.records_worker(True, sweep_every=10**9)
    assert '"indexed": 0' in capsys.readouterr().out
