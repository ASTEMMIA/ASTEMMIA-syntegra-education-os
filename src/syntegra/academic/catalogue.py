"""The curriculum catalogue (ADR-059): every curriculum framework from early childhood to
university, and the military institutions, with where each comes from and whether its content
may be loaded.

The catalogue is data shipped with the code (``academic/data/catalogue``):

* a **source register**: each official document, its authority, address, checksum and licence
  (``public``, ``permission_required``, ``restricted`` or ``not_obtained``);
* **frameworks**: the years they cover and their subjects (schools) or programmes and course
  structures (universities), as the public sources list them. Frameworks whose source has not
  been obtained are placeholders, so every year from Creche to doctorate has a home;
* **military institutions**: the national frameworks each teaches and its restricted military
  training component.

Topics (the content of a scheme of work) are not in the catalogue. They load into a curriculum
version from a CSV file built from :func:`topic_template`, with :func:`import_topics`. Content
from a source that is not public needs the owner's permission reference, and restricted
(military) content also needs the tenant to be cleared for that source. Every load is recorded
with its source, permission, checksum and loader (:class:`CurriculumSourceLoad`).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import uuid
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as acad
from syntegra.academic.domain import OFFER_KINDS, YEARS
from syntegra.academic.models import (
    Curriculum,
    CurriculumEntry,
    CurriculumSourceLoad,
    CurriculumVersion,
    SchemeTopic,
    Subject,
)
from syntegra.academic.scheme import MAX_TERM, MAX_WEEK
from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from syntegra.platform.session import PLATFORM_BYPASS

DATA = Path(__file__).parent / "data" / "catalogue"
BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
LICENCES = ("public", "permission_required", "restricted", "not_obtained")
CONTENT_STATES = (
    "awaiting_permission",
    "source_not_obtained",
    "structure_only",
    "restricted",
)
CLEARED_SETTING = "curriculum.restricted_sources"  # ["military-training"]
TEMPLATE_COLUMNS = ("year", "subject_code", "subject", "term", "week", "title", "outcomes")
MAX_FILE = 2 * 1024 * 1024
MAX_ROWS = 20_000
MAX_ERRORS = 50
FORMULA = ("=", "+", "@", "\t", "\r")


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    title: str
    authority: str
    url: str | None
    sha256: str | None
    published: str | None
    retrieved: str | None
    licence: str
    note: str


@dataclass(frozen=True, slots=True)
class Framework:
    id: str
    name: str
    band: str
    authority: str
    years: tuple[str, ...]
    status: str  # listed | placeholder
    sources: tuple[str, ...]
    content_source: str | None
    content_status: str
    note: str
    groups: tuple[dict[str, Any], ...] = ()
    programmes: tuple[dict[str, Any], ...] = ()
    institutions: tuple[dict[str, Any], ...] = ()

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "band": self.band,
            "authority": self.authority,
            "years": list(self.years),
            "status": self.status,
            "sources": list(self.sources),
            "content_status": self.content_status,
            "note": self.note,
            "subjects": len({s["code"] for g in self.groups for s in g["subjects"]}),
            "programmes": len(self.programmes),
            "courses": sum(len(p["courses"]) for p in self.programmes),
            "institutions": len(self.institutions),
        }


@dataclass(frozen=True, slots=True)
class Catalogue:
    sources: dict[str, Source]
    frameworks: dict[str, Framework] = field(default_factory=dict)


def _fail(where: str, why: str) -> ValueError:
    return ValueError(f"curriculum catalogue {where}: {why}")


def _years(where: str, years: list[str]) -> tuple[str, ...]:
    for y in years:
        if y not in YEARS:
            raise _fail(where, f"unknown year {y}")
    return tuple(years)


def _framework(doc: dict[str, Any], sources: dict[str, Source]) -> Framework:
    fid = doc["id"]
    for s in doc["sources"]:
        if s not in sources:
            raise _fail(fid, f"unknown source {s}")
    content = doc["content"]
    if content["source"] is not None and content["source"] not in sources:
        raise _fail(fid, f"unknown content source {content['source']}")
    if content["status"] not in CONTENT_STATES:
        raise _fail(fid, f"bad content status {content['status']}")
    if doc["status"] not in ("listed", "placeholder"):
        raise _fail(fid, f"bad status {doc['status']}")
    years = _years(fid, doc["years"])
    groups = tuple(doc.get("groups", ()))
    for g in groups:
        _years(fid, g["years"])
        for s in g["subjects"]:
            if s["kind"] not in OFFER_KINDS:
                raise _fail(fid, f"bad kind {s['kind']} for {s['code']}")
    programmes = tuple(doc.get("programmes", ()))
    seen: set[str] = set()
    for p in programmes:
        if p["code"] in seen:
            raise _fail(fid, f"programme {p['code']} repeats")
        seen.add(p["code"])
        if p["source"] not in sources:
            raise _fail(fid, f"unknown source {p['source']} for {p['code']}")
        for c in p["courses"]:
            _years(fid, [c[4]])
    institutions = tuple(doc.get("institutions", ()))
    for i in institutions:
        _years(fid, i["years"])
    if doc["status"] == "listed" and not (groups or programmes or institutions):
        raise _fail(fid, "a listed framework needs subjects, programmes or institutions")
    return Framework(
        fid,
        doc["name"],
        doc["band"],
        doc["authority"],
        years,
        doc["status"],
        tuple(doc["sources"]),
        content["source"],
        content["status"],
        doc["note"],
        groups,
        programmes,
        institutions,
    )


def load(folder: Path = DATA) -> Catalogue:
    """Read and check the catalogue files (raises ValueError on a bad file)."""
    reg = json.loads((folder / "sources.json").read_text(encoding="utf-8"))
    sources: dict[str, Source] = {}
    for s in reg["sources"]:
        if s["licence"] not in LICENCES:
            raise _fail(s["id"], f"bad licence {s['licence']}")
        if s["id"] in sources:
            raise _fail(s["id"], "source repeats")
        if s["licence"] == "public" and not (s["url"] and s["sha256"]):
            raise _fail(s["id"], "a public source needs its address and checksum")
        sources[s["id"]] = Source(**s)
    cat = Catalogue(sources)
    for path in sorted(folder.glob("*.json")):
        if path.name == "sources.json":
            continue
        f = _framework(json.loads(path.read_text(encoding="utf-8")), sources)
        if f.id in cat.frameworks or f.id != path.stem:
            raise _fail(path.name, "the file name must be the framework id, once")
        cat.frameworks[f.id] = f
    for f in cat.frameworks.values():
        for i in f.institutions:
            for ref in i["frameworks"]:
                if ref not in cat.frameworks:
                    raise _fail(f.id, f"{i['code']} names unknown framework {ref}")
    return cat


@cache
def catalogue() -> Catalogue:
    return load()


def framework(framework_id: str) -> Framework:
    f = catalogue().frameworks.get(framework_id)
    if f is None:
        raise NotFound("no such curriculum framework")
    return f


def programme(framework_id: str, code: str) -> dict[str, Any]:
    p = next((p for p in framework(framework_id).programmes if p["code"] == code), None)
    if p is None:
        raise NotFound("no such programme in that framework")
    return p


def find_programmes(framework_id: str, text: str = "") -> list[dict[str, Any]]:
    """Programmes whose name or discipline contains the text, without their courses."""
    t = text.strip().lower()
    return [
        {
            "code": p["code"],
            "name": p["name"],
            "discipline": p["discipline"],
            "source": p["source"],
            "years": p["years"],
            "courses": len(p["courses"]),
            "to_check": sum(1 for c in p["courses"] if len(c) > 5 and c[5]),
        }
        for p in framework(framework_id).programmes
        if not t or t in p["name"].lower() or t in p["discipline"].lower()
    ]


def coverage() -> dict[str, Any]:
    """Every year from Creche to doctorate, the frameworks that cover it and whether their
    content can be loaded; plus the sources by licence. A year with no framework is a gap."""
    cat = catalogue()
    years = []
    for code, y in YEARS.items():
        fws = [f for f in cat.frameworks.values() if code in f.years]
        years.append(
            {
                "year": code,
                "name": y.name,
                "level": y.level,
                "frameworks": [
                    {"id": f.id, "status": f.status, "content_status": f.content_status}
                    for f in fws
                ],
            }
        )
    licences: dict[str, int] = {k: 0 for k in LICENCES}
    for s in cat.sources.values():
        licences[s.licence] += 1
    return {
        "years": years,
        "gaps": [y["year"] for y in years if not y["frameworks"]],
        "frameworks": [f.summary() for f in cat.frameworks.values()],
        "sources_by_licence": licences,
    }


# --------------------------------------------------------------------------- topic template


def _safe(text: str) -> str:
    """A cell a spreadsheet will not run as a formula."""
    return "'" + text if text.startswith(FORMULA) or text.startswith("-") else text


def topic_template(
    framework_id: str, *, years: list[str] | None = None, programme_code: str | None = None
) -> str:
    """A CSV to fill in with topics: one row per subject (or course) and year, term, week, title
    and outcomes left blank. Add a row per topic."""
    f = framework(framework_id)
    want = set(years) if years else None
    rows: list[tuple[str, str, str]] = []
    if f.programmes:
        if programme_code is None:
            raise ValidationFailed("name the programme for a university template")
        for c in programme(framework_id, programme_code)["courses"]:
            if want is None or c[4] in want:
                rows.append((c[4], c[0], c[1]))
    else:
        for g in f.groups:
            for y in g["years"]:
                if want is None or y in want:
                    rows += [(y, s["code"], s["name"]) for s in g["subjects"]]
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(TEMPLATE_COLUMNS)
    for y, code, name in rows:
        w.writerow([y, code, _safe(name), "", "", "", ""])
    return out.getvalue()


# --------------------------------------------------------------------------- loading topics


@dataclass(frozen=True, slots=True)
class LoadView:
    id: uuid.UUID
    version_id: uuid.UUID
    source_id: str
    licence: str
    permission_ref: str | None
    file_name: str
    file_sha256: str
    topics_added: int
    topics_skipped: int
    loaded_by: uuid.UUID | None
    loaded_at: str


def _lview(r: CurriculumSourceLoad) -> LoadView:
    return LoadView(
        r.id,
        r.version_id,
        r.source_id,
        r.licence,
        r.permission_ref,
        r.file_name,
        r.file_sha256,
        r.topics_added,
        r.topics_skipped,
        r.loaded_by,
        r.loaded_at.isoformat(),
    )


async def cleared_sources(session: AsyncSession) -> set[str]:
    """The restricted sources the caller's tenant is cleared to hold (a platform setting at the
    tenant root)."""
    ctx = current_context()
    root = await governance.tenant_root_scope(session, ctx.tenant_id)
    value = await governance.resolve_config(session, root, CLEARED_SETTING)
    return {str(v) for v in value} if isinstance(value, list) else set()


async def _may_load(session: AsyncSession, source: Source, permission_ref: str | None) -> None:
    ref = (permission_ref or "").strip()
    if source.licence == "public":
        return
    if not 3 <= len(ref) <= 200:
        raise Forbidden(
            f"{source.title} is not public: give the reference of the permission "
            f"{source.authority} granted (3 to 200 characters)"
        )
    if source.licence == "restricted" and source.id not in await cleared_sources(session):
        raise Forbidden("this tenant is not cleared to hold that restricted content")


def _cell(row: dict[str, str], key: str) -> str:
    return (row.get(key) or "").strip()


def _parse(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in TEMPLATE_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        raise ValidationFailed(f"the file has no column {', '.join(missing)}")
    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    for n, row in enumerate(reader, start=2):
        if n - 1 > MAX_ROWS:
            raise ValidationFailed(f"at most {MAX_ROWS:,} topics in one file")
        title, outcomes = _cell(row, "title"), _cell(row, "outcomes")
        if not title and not _cell(row, "term") and not _cell(row, "week"):
            continue  # a template row nobody filled in
        problems = []
        try:
            term, week = int(_cell(row, "term")), int(_cell(row, "week"))
        except ValueError:
            term = week = 0
        if not 1 <= term <= MAX_TERM:
            problems.append(f"term is 1 to {MAX_TERM}")
        if not 1 <= week <= MAX_WEEK:
            problems.append(f"week is 1 to {MAX_WEEK}")
        if not 3 <= len(title) <= 200:
            problems.append("title is 3 to 200 characters")
        if len(outcomes) > 1000:
            problems.append("outcomes are at most 1,000 characters")
        if title.startswith(FORMULA) or outcomes.startswith(FORMULA):
            problems.append("a cell may not start with =, + or @")
        if problems:
            errors.append(f"row {n}: " + "; ".join(problems))
        else:
            rows.append(
                {
                    "n": n,
                    "year": _cell(row, "year").upper(),
                    "code": " ".join(_cell(row, "subject_code").upper().split()),
                    "term": term,
                    "week": week,
                    "title": " ".join(title.split()),
                    "outcomes": outcomes or None,
                }
            )
        if len(errors) >= MAX_ERRORS:
            break
    return rows, errors


async def import_topics(
    session: AsyncSession,
    version_id: uuid.UUID,
    *,
    source_id: str,
    data: bytes,
    file_name: str,
    permission_ref: str | None = None,
) -> LoadView:
    """Load topics from a filled-in template into a curriculum version's schemes of work, all or
    nothing. A topic already in the same term and week is skipped, so a file can be loaded again.
    Records the load with its source, permission and checksum."""
    ctx = current_context()
    source = catalogue().sources.get(source_id)
    if source is None:
        raise NotFound("no such catalogue source")
    await _may_load(session, source, permission_ref)
    v = await acad._version(session, version_id)
    if v.status == "retired":
        raise ValidationFailed("that curriculum version is retired")
    if len(data) > MAX_FILE:
        raise ValidationFailed("the file is larger than 2 MB")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationFailed("save the file as CSV in UTF-8") from exc
    name = Path(file_name or "topics.csv").name[:200]
    rows, errors = _parse(text)
    entries = {
        (e.year_code, s.code): e
        for e, s in (
            await session.execute(
                select(CurriculumEntry, Subject)
                .join(Subject, Subject.id == CurriculumEntry.subject_id)
                .where(CurriculumEntry.version_id == v.id)
                .execution_options(**BYPASS)
            )
        ).all()
    }
    for r in rows:
        if (r["year"], r["code"]) not in entries and len(errors) < MAX_ERRORS:
            errors.append(f"row {r['n']}: {r['code']} is not in {r['year']} in this curriculum")
    if errors:
        raise ValidationFailed("the file was not loaded: " + " | ".join(errors))
    if not rows:
        raise ValidationFailed("the file has no topics")
    have: dict[tuple[uuid.UUID, int, int], list[str]] = {}
    for t in (
        await session.execute(
            select(SchemeTopic)
            .where(SchemeTopic.entry_id.in_([e.id for e in entries.values()]))
            .execution_options(**BYPASS)
        )
    ).scalars():
        have.setdefault((t.entry_id, t.term_no, t.week_no), []).append(t.title.lower())
    added = skipped = 0
    for r in rows:
        e = entries[(r["year"], r["code"])]
        slot = have.setdefault((e.id, r["term"], r["week"]), [])
        if r["title"].lower() in slot:
            skipped += 1
            continue
        session.add(
            SchemeTopic(
                tenant_id=e.tenant_id,
                scope_node_id=e.scope_node_id,
                entry_id=e.id,
                term_no=r["term"],
                week_no=r["week"],
                position=len(slot) + 1,
                title=r["title"],
                outcomes=r["outcomes"],
            )
        )
        slot.append(r["title"].lower())
        added += 1
    load_row = CurriculumSourceLoad(
        tenant_id=v.tenant_id,
        scope_node_id=v.scope_node_id,
        version_id=v.id,
        source_id=source.id,
        licence=source.licence,
        permission_ref=(permission_ref or "").strip() or None,
        file_name=name,
        file_sha256=hashlib.sha256(data).hexdigest(),
        topics_added=added,
        topics_skipped=skipped,
        loaded_by=ctx.user_id,
        loaded_at=utcnow(),
    )
    session.add(load_row)
    await session.flush()
    return _lview(load_row)


async def loads(session: AsyncSession) -> list[LoadView]:
    """Every content load in the caller's tenant, newest first."""
    rows = (
        await session.execute(
            select(CurriculumSourceLoad)
            .where(CurriculumSourceLoad.tenant_id == current_context().tenant_id)
            .order_by(CurriculumSourceLoad.loaded_at.desc())
            .execution_options(**BYPASS)
        )
    ).scalars()
    return [_lview(r) for r in rows]


async def loaded(session: AsyncSession) -> list[dict[str, Any]]:
    """For each curriculum version in the caller's tenant: subjects per year and how many of
    them have topics (what has been loaded so far)."""
    ctx = current_context()
    counts = (
        select(SchemeTopic.entry_id, func.count().label("n"))
        .where(SchemeTopic.tenant_id == ctx.tenant_id)
        .group_by(SchemeTopic.entry_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(
                Curriculum.code,
                CurriculumVersion.id,
                CurriculumVersion.version,
                CurriculumVersion.status,
                CurriculumEntry.year_code,
                counts.c.n,
            )
            .join(CurriculumVersion, CurriculumVersion.curriculum_id == Curriculum.id)
            .join(CurriculumEntry, CurriculumEntry.version_id == CurriculumVersion.id)
            .outerjoin(counts, counts.c.entry_id == CurriculumEntry.id)
            .where(Curriculum.tenant_id == ctx.tenant_id)
            .execution_options(**BYPASS)
        )
    ).all()
    out: dict[uuid.UUID, dict[str, Any]] = {}
    for code, vid, ver, status, year_code, n in rows:
        v = out.setdefault(
            vid,
            {"version_id": str(vid), "code": code, "version": ver, "status": status, "years": {}},
        )
        y = v["years"].setdefault(year_code, {"subjects": 0, "with_topics": 0, "topics": 0})
        y["subjects"] += 1
        y["with_topics"] += 1 if n else 0
        y["topics"] += n or 0
    order = list(YEARS)
    for v in out.values():
        v["years"] = [{"year": k, **v["years"][k]} for k in sorted(v["years"], key=order.index)]
    return sorted(out.values(), key=lambda v: (v["code"], v["version"]))


async def add_programme(
    session: AsyncSession, institution_id: uuid.UUID, framework_id: str, code: str
) -> dict[str, int]:
    """Add a catalogue programme's courses to a university as its own courses. Courses whose
    code the institution already uses are skipped. Titles marked for checking are added as
    printed; confirm them against the source."""
    p = programme(framework_id, code)
    await acad.institution(session, institution_id)
    used = {s.code for s in await acad.subjects(session, institution_id=institution_id)}
    added = skipped = 0
    for c in p["courses"]:
        if c[0] in used:
            skipped += 1
            continue
        await acad.add_subject(
            session,
            institution_id,
            acad.CourseIn(
                code=c[0], name=c[1], units=c[2], year_code=c[4], department=p["discipline"]
            ),
        )
        used.add(c[0])
        added += 1
    return {"added": added, "skipped": skipped}
