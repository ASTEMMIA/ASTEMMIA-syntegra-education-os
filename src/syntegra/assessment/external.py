"""External examinations (ADR-036): exam series, candidate entries and results.

Examinations set by bodies outside the school: WAEC, NECO, NABTEB, NBAIS and JAMB in Nigeria,
Cambridge, Pearson, the IB, the College Board, IELTS and many more abroad. Each body's
examinations, grading and subjects come from the catalogue files (``body_rules``, ADR-019).

* A **series** is one sitting of one examination at an institution ("WASSCE for School
  Candidates, May/June 2027"). For an examination the school enters candidates for, the school
  must be the body's exam centre for it (a current exam-centre link, ADR-019): the centre number
  is copied to the series. For one candidates register for themselves (JAMB UTME, SAT, IELTS),
  any institution offering the level may hold a series to record its learners' numbers and
  results.
* **Entries** are made while the series is open: a learner enrolled at the institution (in one
  of the examination's class years, when it names them), with subjects that satisfy the
  examination (how many, which are compulsory, which exist). Centre examinations number the
  candidates from the centre number; individual ones record the candidate's own number.
* **Closing** the entries freezes them; the entry list goes to the body as a file in the
  layout it asks for (``entries_csv``).
* **Results** come back as the body's results file, or from the body's exchange where one is
  connected (``platform.exam_exchange``). Every result is checked against the examination's
  grading; a file with any error changes nothing. Each import is kept, never edited. Parents
  are told when their child's results are in.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.assessment.models import (
    ExamEntry,
    ExamEntrySubject,
    ExamResultImport,
    ExamSeries,
)
from syntegra.core.clock import today, utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.institutions.bodies import CURRENT, body_spec
from syntegra.institutions.body_rules import (
    GRADINGS,
    Examination,
    LinkType,
    check_entry,
    subject_code,
    summarise,
)
from syntegra.institutions.models import (
    EducationBody,
    Institution,
    InstitutionBodyLink,
    InstitutionLevel,
)
from syntegra.learners.models import Enrolment, Learner
from syntegra.mdm import api as mdm
from syntegra.mdm.models import Person
from syntegra.notifications import api as ntf
from syntegra.platform.exam_exchange import ResultLine, ResultsExchange, SeriesRef
from syntegra.platform.session import PLATFORM_BYPASS

BYPASS: dict[str, Any] = {PLATFORM_BYPASS: True}
RESULT_COLUMNS = ("candidate_number", "subject", "grade", "score", "status")
MAX_RESULT_ROWS = 50_000
CANDIDATE_NUMBER = re.compile(r"^[A-Z0-9][A-Z0-9/-]{3,39}$")


# --------------------------------------------------------------------------- examinations


@dataclass(frozen=True, slots=True)
class ExamOption:
    """An examination this institution can hold a series for."""

    body_code: str
    body_name: str
    exam_code: str
    exam_name: str
    category: str | None
    entry: str
    grading: str | None
    grading_label: str | None
    scored: bool
    grades: list[str]
    centre_number: str | None
    years: list[str]
    subjects: list[dict[str, str]]
    min_subjects: int
    max_subjects: int
    required_subjects: list[str]


def _grading(exam: Examination) -> tuple[str | None, bool, list[str]]:
    g = GRADINGS.get(exam.grading or "")
    if g is None:
        return None, False, []
    return g.label, g.scored, list(g.grades)


def _option(b: EducationBody, exam: Examination, centre: str | None) -> ExamOption:
    label, scored, grades = _grading(exam)
    return ExamOption(
        b.code,
        b.name,
        exam.code,
        exam.name,
        exam.category,
        exam.entry,
        exam.grading,
        label,
        scored,
        grades,
        centre,
        list(exam.years),
        [{"code": s.code, "name": s.name} for s in exam.subjects],
        exam.min_subjects,
        exam.max_subjects,
        list(exam.required_subjects),
    )


async def _institution(session: AsyncSession, institution_id: uuid.UUID) -> Institution:
    inst = (
        await session.execute(select(Institution).where(Institution.id == institution_id))
    ).scalar_one_or_none()
    if inst is None:
        raise NotFound("institution not found in your scope")
    return inst


async def _levels(session: AsyncSession, institution_id: uuid.UUID) -> set[str]:
    rows = await session.execute(
        select(InstitutionLevel.level).where(InstitutionLevel.institution_id == institution_id)
    )
    return {lv for (lv,) in rows.all()}


async def _centres(
    session: AsyncSession, institution_id: uuid.UUID
) -> dict[tuple[uuid.UUID, str], InstitutionBodyLink]:
    """The institution's current exam-centre links, by (body, examination)."""
    rows = (
        (
            await session.execute(
                select(InstitutionBodyLink).where(
                    InstitutionBodyLink.institution_id == institution_id,
                    InstitutionBodyLink.link_type == LinkType.EXAM_CENTRE.value,
                    InstitutionBodyLink.status.in_(CURRENT),
                )
            )
        )
        .scalars()
        .all()
    )
    now = today()
    return {
        (lk.body_id, lk.exam_code or ""): lk
        for lk in rows
        if lk.valid_to is None or lk.valid_to >= now
    }


async def _bodies(session: AsyncSession) -> list[EducationBody]:
    return list(
        (
            await session.execute(
                select(EducationBody)
                .where(EducationBody.active.is_(True))
                .order_by(EducationBody.code)
            )
        )
        .scalars()
        .all()
    )


async def options(session: AsyncSession, institution_id: uuid.UUID) -> list[ExamOption]:
    """Examinations the institution can hold a series for: those it is the centre for, and
    those candidates enter individually at a level it offers."""
    await _institution(session, institution_id)
    levels = await _levels(session, institution_id)
    centres = await _centres(session, institution_id)
    out: list[ExamOption] = []
    for b in await _bodies(session):
        for exam in body_spec(b).examinations:
            if exam.entry == "centre":
                link = centres.get((b.id, exam.code))
                if link is not None:
                    out.append(_option(b, exam, link.reference))
            elif levels & {lv.value for lv in exam.levels}:
                out.append(_option(b, exam, None))
    return out


async def _exam_of(session: AsyncSession, s: ExamSeries) -> tuple[EducationBody, Examination]:
    b = (
        await session.execute(select(EducationBody).where(EducationBody.id == s.body_id))
    ).scalar_one()
    exam = next((e for e in body_spec(b).examinations if e.code == s.exam_code), None)
    if exam is None:  # pragma: no cover - a catalogue never drops an examination in use
        raise Conflict(f"{b.code} no longer lists the examination {s.exam_code}")
    return b, exam


# --------------------------------------------------------------------------- series


@dataclass(frozen=True, slots=True)
class SeriesIn:
    institution_id: uuid.UUID
    body_code: str
    exam_code: str
    year: int
    sitting: str
    entries_close: date | None = None
    note: str | None = None


@dataclass(frozen=True, slots=True)
class SeriesView:
    id: uuid.UUID
    institution_id: uuid.UUID
    institution_name: str
    body_code: str
    body_name: str
    exam_code: str
    exam_name: str
    category: str | None
    year: int
    sitting: str
    entry: str
    centre_number: str | None
    entries_close: date | None
    status: str
    grading: str | None
    grading_label: str | None
    scored: bool
    grades: list[str]
    subjects: list[dict[str, str]]
    min_subjects: int
    max_subjects: int
    required_subjects: list[str]
    years: list[str]
    entered: int
    withdrawn: int
    released: int
    withheld: int
    closed_at: datetime | None
    note: str | None


async def _series(session: AsyncSession, series_id: uuid.UUID) -> ExamSeries:
    s = (
        await session.execute(select(ExamSeries).where(ExamSeries.id == series_id))
    ).scalar_one_or_none()
    if s is None:
        raise NotFound("examination series not found in your scope")
    return s


async def _series_view(session: AsyncSession, s: ExamSeries) -> SeriesView:
    b, exam = await _exam_of(session, s)
    inst = await _institution(session, s.institution_id)
    counts: dict[tuple[str, str], int] = {
        (st, rs): n
        for st, rs, n in (
            await session.execute(
                select(ExamEntry.status, ExamEntry.result_status, func.count())
                .where(ExamEntry.series_id == s.id)
                .group_by(ExamEntry.status, ExamEntry.result_status)
            )
        ).all()
    }
    entered = sum(n for (st, _), n in counts.items() if st == "entered")
    label, scored, grades = _grading(exam)
    return SeriesView(
        s.id,
        s.institution_id,
        inst.name,
        b.code,
        b.name,
        exam.code,
        exam.name,
        exam.category,
        s.year,
        s.sitting,
        s.entry,
        s.centre_number,
        s.entries_close,
        s.status,
        exam.grading,
        label,
        scored,
        grades,
        [{"code": x.code, "name": x.name} for x in exam.subjects],
        exam.min_subjects,
        exam.max_subjects,
        list(exam.required_subjects),
        list(exam.years),
        entered,
        sum(n for (st, _), n in counts.items() if st == "withdrawn"),
        counts.get(("entered", "released"), 0),
        counts.get(("entered", "withheld"), 0),
        s.closed_at,
        s.note,
    )


async def create_series(session: AsyncSession, data: SeriesIn) -> SeriesView:
    inst = await _institution(session, data.institution_id)
    this_year = today().year
    if not this_year - 1 <= data.year <= this_year + 2:
        raise ValidationFailed(f"the year must be between {this_year - 1} and {this_year + 2}")
    sitting = " ".join(data.sitting.split())
    if not 2 <= len(sitting) <= 40:
        raise ValidationFailed("name the sitting, e.g. May/June (2 to 40 characters)")
    if data.entries_close and data.entries_close < today():
        raise ValidationFailed("the closing date for entries has passed")
    code, exam_code = data.body_code.strip().upper(), data.exam_code.strip().upper()
    match = next(
        (
            o
            for o in await options(session, inst.id)
            if o.body_code == code and o.exam_code == exam_code
        ),
        None,
    )
    if match is None:
        raise ValidationFailed(
            f"{inst.name} cannot hold a {code} {exam_code} series",
            next_action=(
                "For an examination the school enters candidates for, record the school as the "
                "body's exam centre first (Education bodies); otherwise check the examination "
                "is for a level the institution offers."
            ),
        )
    body = (
        await session.execute(select(EducationBody).where(EducationBody.code == code))
    ).scalar_one()
    clash = (
        await session.execute(
            select(ExamSeries.id).where(
                ExamSeries.institution_id == inst.id,
                ExamSeries.body_id == body.id,
                ExamSeries.exam_code == exam_code,
                ExamSeries.year == data.year,
                ExamSeries.sitting == sitting,
            )
        )
    ).scalar_one_or_none()
    if clash is not None:
        raise Conflict(f"there is already a {code} {exam_code} {sitting} {data.year} series")
    link = None
    if match.entry == "centre":
        link = (await _centres(session, inst.id))[(body.id, exam_code)]
    s = ExamSeries(
        tenant_id=inst.tenant_id,
        scope_node_id=inst.scope_node_id,
        institution_id=inst.id,
        body_id=body.id,
        exam_code=exam_code,
        year=data.year,
        sitting=sitting,
        entry=match.entry,
        link_id=link.id if link else None,
        centre_number=link.reference if link else None,
        entries_close=data.entries_close,
        note=(data.note or "").strip() or None,
    )
    session.add(s)
    await session.flush()
    return await _series_view(session, s)


async def list_series(
    session: AsyncSession, *, institution_id: uuid.UUID | None = None, year: int | None = None
) -> list[SeriesView]:
    q = select(ExamSeries).order_by(
        ExamSeries.year.desc(), ExamSeries.exam_code, ExamSeries.sitting
    )
    if institution_id is not None:
        q = q.where(ExamSeries.institution_id == institution_id)
    if year is not None:
        q = q.where(ExamSeries.year == year)
    return [await _series_view(session, s) for s in (await session.execute(q)).scalars().all()]


async def close_entries(session: AsyncSession, series_id: uuid.UUID) -> SeriesView:
    s = await _series(session, series_id)
    if s.status != "open":
        raise Conflict("entries for this series are already closed")
    entered = (
        await session.execute(
            select(func.count()).where(ExamEntry.series_id == s.id, ExamEntry.status == "entered")
        )
    ).scalar_one()
    if not entered:
        raise Conflict("enter at least one candidate before closing the entries")
    s.status, s.closed_at, s.closed_by = "closed", utcnow(), current_context().user_id
    await session.flush()
    return await _series_view(session, s)


# --------------------------------------------------------------------------- entries


@dataclass(frozen=True, slots=True)
class SubjectIn:
    code: str | None = None
    name: str | None = None
    untaught_reason: str | None = None  # ADR-037: the head's reason for entering an untaught one


@dataclass(frozen=True, slots=True)
class SubjectResult:
    code: str
    name: str
    grade: str | None
    score: Decimal | None
    standing: str | None  # credit, pass, fail, scored; None until released
    taught: bool | None = None  # ADR-037: None when the school has no such subject
    untaught_reason: str | None = None


@dataclass(frozen=True, slots=True)
class EntryView:
    id: uuid.UUID
    series_id: uuid.UUID
    learner_id: uuid.UUID
    name: str
    learner_number: str
    year_code: str | None
    candidate_number: str
    status: str
    result_status: str
    subjects: list[SubjectResult]
    summary: str | None
    demo: bool


def _name(p: Person) -> str:
    return f"{p.family_name}, {p.given_name}" + (f" {p.other_names}" if p.other_names else "")


async def _active_enrolment(
    session: AsyncSession, learner_id: uuid.UUID, institution_id: uuid.UUID
) -> Enrolment | None:
    return (
        await session.execute(
            select(Enrolment).where(
                Enrolment.learner_id == learner_id,
                Enrolment.institution_id == institution_id,
                Enrolment.status == "active",
            )
        )
    ).scalar_one_or_none()


async def _entry_views(
    session: AsyncSession, s: ExamSeries, exam: Examination, entries: list[ExamEntry]
) -> list[EntryView]:
    if not entries:
        return []
    ids = [e.id for e in entries]
    subjects: dict[uuid.UUID, list[ExamEntrySubject]] = defaultdict(list)
    for x in (
        (
            await session.execute(
                select(ExamEntrySubject)
                .where(ExamEntrySubject.entry_id.in_(ids))
                .order_by(ExamEntrySubject.subject_code)
            )
        )
        .scalars()
        .all()
    ):
        subjects[x.entry_id].append(x)
    people = {
        ln.id: (ln, p)
        for ln, p in (
            await session.execute(
                select(Learner, Person)
                .join(Person, Person.id == Learner.person_id)
                .where(Learner.id.in_([e.learner_id for e in entries]))
                .execution_options(**BYPASS)
            )
        ).all()
    }
    years = {
        lid: y
        for lid, y in (
            await session.execute(
                select(Enrolment.learner_id, Enrolment.year_code)
                .where(
                    Enrolment.learner_id.in_([e.learner_id for e in entries]),
                    Enrolment.institution_id == s.institution_id,
                    Enrolment.status == "active",
                )
                .execution_options(**BYPASS)
            )
        ).all()
    }
    grading = GRADINGS.get(exam.grading or "")
    out = []
    for e in entries:
        ln, p = people[e.learner_id]
        released = e.result_status == "released"
        lines = [
            SubjectResult(
                x.subject_code,
                x.subject_name,
                x.grade if released else None,
                x.score if released else None,
                grading.standing(x.grade, x.score) if released and grading else None,
                True if x.offering_id else (False if x.untaught_reason else None),
                x.untaught_reason,
            )
            for x in subjects[e.id]
        ]
        summary = None
        if released:
            summary = summarise(exam, [(x.code, x.name, x.grade, x.score) for x in lines]).text
        out.append(
            EntryView(
                e.id,
                e.series_id,
                e.learner_id,
                _name(p),
                ln.learner_number,
                years.get(e.learner_id),
                e.candidate_number,
                e.status,
                e.result_status,
                lines,
                summary,
                mdm.is_demo(p.source_system),
            )
        )
    out.sort(key=lambda v: (v.status != "entered", v.name))
    return out


def _subjects(exam: Examination, wanted: list[SubjectIn]) -> list[tuple[str, str]]:
    """(code, name) for each subject asked for, from the examination's list when it has one."""
    listed = {x.code: x.name for x in exam.subjects}
    out: list[tuple[str, str]] = []
    for w in wanted:
        code = (w.code or "").strip().upper()
        name = " ".join((w.name or "").split())
        if listed:
            out.append((code, listed.get(code, code)))
        elif not name and not code:
            raise ValidationFailed("name each subject")
        else:
            out.append((code or subject_code(name), name or code))
    errors = check_entry(exam, [c for c, _ in out])
    if errors:
        raise ValidationFailed("; ".join(errors))
    for _, name in out:
        if len(name) > 120:
            raise ValidationFailed("a subject name is at most 120 characters")
    return out


def _candidate_number(value: str | None) -> str:
    n = re.sub(r"\s+", "", (value or "")).upper()
    if not CANDIDATE_NUMBER.match(n):
        raise ValidationFailed(
            "give the candidate's number from the body (4 to 40 letters, digits, / or -)"
        )
    return n


async def enter_candidate(
    session: AsyncSession,
    series_id: uuid.UUID,
    learner_id: uuid.UUID,
    subjects: list[SubjectIn],
    *,
    candidate_number: str | None = None,
    may_override: bool = False,
) -> EntryView:
    """Enter a learner, or change their subjects, while the series is open.

    Every subject the school itself teaches must have been taught to the learner here (ADR-037):
    in one of their classes, or as an elective they registered for. Otherwise only someone with
    curriculum oversight (``may_override``) may enter it, giving the reason."""
    s = await _series(session, series_id)
    if s.status != "open":
        raise Conflict("entries for this series are closed")
    if s.entries_close and today() > s.entries_close:
        raise Conflict(f"entries for this series closed on {s.entries_close:%d %B %Y}")
    _, exam = await _exam_of(session, s)
    enrolment = await _active_enrolment(session, learner_id, s.institution_id)
    if enrolment is None:
        raise ValidationFailed("the learner is not enrolled at this institution")
    if exam.years and enrolment.year_code not in exam.years:
        raise ValidationFailed(
            f"{exam.name} is for learners in {' or '.join(exam.years)}, not {enrolment.year_code}"
        )
    chosen = _subjects(exam, subjects)
    reasons = {
        c: (x.untaught_reason or "").strip()
        for (c, _n), x in zip(chosen, subjects, strict=True)
        if (x.untaught_reason or "").strip()
    }
    links = await _curriculum_links(session, s, enrolment, chosen, reasons, may_override)
    entry = (
        await session.execute(
            select(ExamEntry).where(ExamEntry.series_id == s.id, ExamEntry.learner_id == learner_id)
        )
    ).scalar_one_or_none()
    serial: int | None = None
    if s.entry == "individual":
        number = _candidate_number(candidate_number)
    elif entry is not None:
        number = entry.candidate_number  # a centre's numbers never change once given
    else:
        last = (
            await session.execute(
                select(func.max(ExamEntry.serial)).where(ExamEntry.series_id == s.id)
            )
        ).scalar_one_or_none()
        serial = (last or 0) + 1
        if serial > 999:
            raise Conflict("a centre numbers at most 999 candidates in a series")
        centre = s.centre_number or ""
        number = f"{centre}{serial:03d}" if centre.isdigit() else f"{centre}/{serial:03d}"
    taken = (
        await session.execute(
            select(ExamEntry.learner_id).where(
                ExamEntry.series_id == s.id, ExamEntry.candidate_number == number
            )
        )
    ).scalar_one_or_none()
    if taken is not None and taken != learner_id:
        raise Conflict(f"candidate number {number} is already used in this series")
    if entry is None:
        entry = ExamEntry(
            tenant_id=s.tenant_id,
            scope_node_id=s.scope_node_id,
            series_id=s.id,
            learner_id=learner_id,
            candidate_number=number,
            serial=serial,
        )
        session.add(entry)
        await session.flush()
    else:
        entry.status, entry.candidate_number = "entered", number
    have = {
        x.subject_code: x
        for x in (
            await session.execute(
                select(ExamEntrySubject).where(ExamEntrySubject.entry_id == entry.id)
            )
        )
        .scalars()
        .all()
    }
    for code, row in have.items():
        if code not in {c for c, _ in chosen}:
            await session.delete(row)
    by = current_context().user_id
    for code, name in chosen:
        found = have.get(code)
        if found is None:
            row = ExamEntrySubject(
                tenant_id=s.tenant_id,
                scope_node_id=s.scope_node_id,
                entry_id=entry.id,
                subject_code=code,
                subject_name=name,
            )
            session.add(row)
        else:
            row = found
        offering_id, reason = links[code]
        if reason != row.untaught_reason:
            row.untaught_by = by if reason else None
        row.offering_id, row.untaught_reason = offering_id, reason
    await session.flush()
    return (await _entry_views(session, s, exam, [entry]))[0]


FILLER = frozenset({"general", "and", "the", "of", "language", "studies"})


def _words(name: str) -> frozenset[str]:
    text = re.sub(r"[^a-z0-9 ]+", " ", name.lower().replace("&", " and "))
    return frozenset(w for w in text.split() if w not in FILLER)


def same_subject(code: str, name: str, other_code: str, other_name: str) -> bool:
    """Whether an examination's subject is the school's subject: the same code, or the same
    name once words such as "General" and "Language" are set aside ("General Mathematics" is
    "Mathematics"; "Further Mathematics" is not)."""
    if code.strip().upper() == other_code.strip().upper():
        return True
    words = _words(name)
    return bool(words) and words == _words(other_name)


async def _curriculum_links(
    session: AsyncSession,
    s: ExamSeries,
    enrolment: Enrolment,
    chosen: list[tuple[str, str]],
    reasons: dict[str, str],
    may_override: bool,
) -> dict[str, tuple[uuid.UUID | None, str | None]]:
    """For each subject: (the offering that taught it, or the head's reason it was not taught).

    Subjects the school does not have at all (aptitude papers, a General Paper) are not checked.
    """
    from syntegra.academic.models import Offering, Subject
    from syntegra.learners.models import ClassMembership, SubjectRegistration

    classes = select(ClassMembership.class_group_id).where(
        ClassMembership.enrolment_id == enrolment.id
    )
    core = (
        select(Offering.id, Subject.code, Subject.name)
        .join(Subject, Subject.id == Offering.subject_id)
        .where(
            Offering.class_group_id.in_(classes),
            Offering.kind == "core",
            Offering.active.is_(True),
        )
    )
    registered = (
        select(Offering.id, Subject.code, Subject.name)
        .join(Subject, Subject.id == Offering.subject_id)
        .join(SubjectRegistration, SubjectRegistration.offering_id == Offering.id)
        .where(
            SubjectRegistration.enrolment_id == enrolment.id,
            SubjectRegistration.status == "registered",
        )
    )
    taught = [
        *(await session.execute(core.execution_options(**BYPASS))).all(),
        *(await session.execute(registered.execution_options(**BYPASS))).all(),
    ]
    school = (
        await session.execute(
            select(Subject.code, Subject.name)
            .where(
                Subject.tenant_id == s.tenant_id,
                Subject.institution_key.in_((str(s.institution_id), "state")),
            )
            .execution_options(**BYPASS)
        )
    ).all()
    out: dict[str, tuple[uuid.UUID | None, str | None]] = {}
    missing: list[str] = []
    for code, name in chosen:
        hit = next((o for o, c, n in taught if same_subject(code, name, c, n)), None)
        if hit is not None or not any(same_subject(code, name, c, n) for c, n in school):
            out[code] = (hit, None)
            continue
        reason = reasons.get(code)
        if reason is None:
            missing.append(name)
            continue
        if not may_override:
            raise Forbidden(
                "only the head can enter a subject the learner was not taught here",
                next_action="Ask the head to enter it, with the reason.",
            )
        if len(reason) < 5:
            raise ValidationFailed(f"say why {name} was not taught here (at least 5 characters)")
        out[code] = (None, reason[:200])
    if missing:
        raise ValidationFailed(
            f"the learner was not taught {', '.join(missing)} here",
            next_action="Enter the subjects they took, or the head adds these with a reason.",
        )
    return out


async def withdraw_entry(session: AsyncSession, entry_id: uuid.UUID) -> EntryView:
    entry = (
        await session.execute(select(ExamEntry).where(ExamEntry.id == entry_id))
    ).scalar_one_or_none()
    if entry is None:
        raise NotFound("entry not found in your scope")
    s = await _series(session, entry.series_id)
    if s.status != "open":
        raise Conflict("entries are closed: ask the body to withdraw the candidate")
    entry.status = "withdrawn"
    await session.flush()
    _, exam = await _exam_of(session, s)
    return (await _entry_views(session, s, exam, [entry]))[0]


@dataclass(frozen=True, slots=True)
class ImportView:
    id: uuid.UUID
    source: str
    rows: int
    released: int
    withheld: int
    changed: int
    at: datetime


@dataclass(frozen=True, slots=True)
class SeriesDetail:
    series: SeriesView
    entries: list[EntryView]
    imports: list[ImportView] = field(default_factory=list)


async def get_series(session: AsyncSession, series_id: uuid.UUID) -> SeriesDetail:
    s = await _series(session, series_id)
    _, exam = await _exam_of(session, s)
    entries = list(
        (await session.execute(select(ExamEntry).where(ExamEntry.series_id == s.id)))
        .scalars()
        .all()
    )
    imports = (
        (
            await session.execute(
                select(ExamResultImport)
                .where(
                    ExamResultImport.tenant_id == s.tenant_id,
                    ExamResultImport.series_id == s.id,
                )
                .order_by(ExamResultImport.at.desc())
            )
        )
        .scalars()
        .all()
    )
    return SeriesDetail(
        await _series_view(session, s),
        await _entry_views(session, s, exam, entries),
        [
            ImportView(i.id, i.source, i.rows, i.released, i.withheld, i.changed, i.at)
            for i in imports
        ],
    )


async def entries_csv(session: AsyncSession, series_id: uuid.UUID) -> str:
    """The entry list for the body: one row per candidate, subjects by code and name."""
    detail = await get_series(session, series_id)
    people = {
        ln.id: p
        for ln, p in (
            await session.execute(
                select(Learner, Person)
                .join(Person, Person.id == Learner.person_id)
                .where(Learner.id.in_([e.learner_id for e in detail.entries]))
                .execution_options(**BYPASS)
            )
        ).all()
    }
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(
        [
            "centre_number",
            "candidate_number",
            "surname",
            "other_names",
            "sex",
            "date_of_birth",
            "subject_codes",
            "subjects",
        ]
    )
    for e in sorted(detail.entries, key=lambda v: v.candidate_number):
        if e.status != "entered":
            continue
        p = people[e.learner_id]
        w.writerow(
            [
                detail.series.centre_number or "",
                e.candidate_number,
                p.family_name,
                " ".join(x for x in (p.given_name, p.other_names) if x),
                p.sex_at_registration,
                p.date_of_birth.isoformat() if p.date_of_birth else "",
                ";".join(x.code for x in e.subjects),
                ";".join(x.name for x in e.subjects),
            ]
        )
    return out.getvalue()


# --------------------------------------------------------------------------- results


def results_template() -> str:
    return ",".join(RESULT_COLUMNS) + "\n"


def _parse_results(csv_text: str) -> list[tuple[int, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("﻿")))
    if reader.fieldnames is None:
        raise ValidationFailed("the results file is empty")
    columns = {c.strip().lower() for c in reader.fieldnames if c}
    missing = {"candidate_number", "subject"} - columns
    if missing:
        raise ValidationFailed(
            f"the results file needs the columns {', '.join(RESULT_COLUMNS)} "
            f"(missing {', '.join(sorted(missing))})"
        )
    rows = []
    for i, raw in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        rows.append((i, row))
        if len(rows) > MAX_RESULT_ROWS:
            raise ValidationFailed(f"at most {MAX_RESULT_ROWS} rows in one file")
    if not rows:
        raise ValidationFailed("the results file has no rows")
    return rows


async def _apply(
    session: AsyncSession,
    s: ExamSeries,
    lines: list[tuple[int, ResultLine]],
    *,
    source: str,
    digest: str,
) -> ImportView:
    """Check every line, then apply them all, or none."""
    if s.status == "open":
        raise Conflict("close the entries before bringing in results")
    _, exam = await _exam_of(session, s)
    grading = GRADINGS.get(exam.grading or "")
    entries = {
        e.candidate_number: e
        for e in (
            await session.execute(
                select(ExamEntry).where(ExamEntry.series_id == s.id, ExamEntry.status == "entered")
            )
        )
        .scalars()
        .all()
    }
    subjects: dict[uuid.UUID, dict[str, ExamEntrySubject]] = defaultdict(dict)
    for x in (
        (
            await session.execute(
                select(ExamEntrySubject).where(
                    ExamEntrySubject.entry_id.in_([e.id for e in entries.values()])
                )
            )
        )
        .scalars()
        .all()
    ):
        subjects[x.entry_id][x.subject_code] = x
    errors: list[str] = []
    planned: list[tuple[ExamEntry, ExamEntrySubject | None, ResultLine]] = []
    for row_no, line in lines:
        e = entries.get(line.candidate_number)
        if e is None:
            errors.append(f"row {row_no}: no candidate {line.candidate_number} in this series")
            continue
        if line.status == "withheld":
            planned.append((e, None, line))
            continue
        by_name = {x.subject_name.lower(): x for x in subjects[e.id].values()}
        hit = subjects[e.id].get(line.subject_code.upper()) or by_name.get(
            line.subject_code.lower()
        )
        if hit is None:
            errors.append(
                f"row {row_no}: {line.candidate_number} is not entered for {line.subject_code}"
            )
            continue
        if grading is not None:
            why = grading.check(line.grade, line.score)
            if why:
                errors.append(f"row {row_no}: {why}")
                continue
        elif not line.grade and line.score is None:
            errors.append(f"row {row_no}: a grade or a score is needed")
            continue
        planned.append((e, hit, line))
    if errors:
        more = f" (and {len(errors) - 20} more)" if len(errors) > 20 else ""
        raise ValidationFailed("nothing was imported: " + "; ".join(errors[:20]) + more)
    now = utcnow()
    changed = 0
    newly: set[uuid.UUID] = set()
    released: set[uuid.UUID] = set()
    withheld: set[uuid.UUID] = set()
    for e, target, line in planned:
        if target is None:
            withheld.add(e.id)
            continue
        released.add(e.id)
        if target.grade is not None or target.score is not None:
            changed += (target.grade, target.score) != (line.grade, line.score)
        target.grade, target.score = line.grade, line.score
    by_id = {e.id: e for e in entries.values()}
    for eid in released - withheld:
        e = by_id[eid]
        if e.result_status != "released":
            newly.add(e.learner_id)
        e.result_status, e.results_at = "released", now
    for eid in withheld:
        by_id[eid].result_status, by_id[eid].results_at = "withheld", now
    s.status = "results"
    ctx = current_context()
    imp = ExamResultImport(
        tenant_id=s.tenant_id,
        series_id=s.id,
        source=source,
        sha256=digest,
        rows=len(lines),
        released=len(released - withheld),
        withheld=len(withheld),
        changed=changed,
        by_user=ctx.user_id,
        at=now,
    )
    session.add(imp)
    await session.flush()
    if newly:
        guardians = await ntf.guardian_users(session, newly)
        users = {u for lid in newly for u in guardians.get(lid, set())}
        if users:
            await ntf.notify(
                session,
                users,
                category="results",
                title=f"{exam.name} {s.year} results",
                body=f"Your child's {exam.name} results are in.",
                link="/children",
                source=("exam_series", s.id),
            )
    return ImportView(imp.id, imp.source, imp.rows, imp.released, imp.withheld, imp.changed, now)


def _score(value: str, row_no: int, errors: list[str]) -> Decimal | None:
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        errors.append(f"row {row_no}: '{value}' is not a score")
        return None


async def import_results(session: AsyncSession, series_id: uuid.UUID, csv_text: str) -> ImportView:
    """The body's results file: candidate_number, subject (code or name), grade, score and,
    optionally, status ('withheld' for a candidate whose results the body is holding)."""
    s = await _series(session, series_id)
    rows = _parse_results(csv_text)
    errors: list[str] = []
    lines: list[tuple[int, ResultLine]] = []
    for row_no, row in rows:
        status = (row.get("status") or "released").lower()
        if status not in ("released", "withheld"):
            errors.append(f"row {row_no}: status is released or withheld")
            continue
        score = _score(row.get("score", ""), row_no, errors)
        number = re.sub(r"\s+", "", row.get("candidate_number", "")).upper()
        lines.append(
            (
                row_no,
                ResultLine(number, row.get("subject", ""), row.get("grade") or None, score, status),
            )
        )
    if errors:
        raise ValidationFailed("nothing was imported: " + "; ".join(errors[:20]))
    digest = hashlib.sha256(csv_text.encode()).hexdigest()
    return await _apply(session, s, lines, source="file", digest=digest)


async def fetch_results(
    session: AsyncSession, exchange: ResultsExchange, series_id: uuid.UUID
) -> ImportView:
    """Results from the body's exchange, where one is connected."""
    s = await _series(session, series_id)
    b, exam = await _exam_of(session, s)
    if not exchange.supports(b.code):
        raise Conflict(
            f"{b.code} is not connected for results",
            next_action=f"Download the results file from {b.code}'s portal and import it.",
        )
    if s.status == "open":
        raise Conflict("close the entries before bringing in results")
    detail = await get_series(session, s.id)
    g = GRADINGS.get(exam.grading or "")
    ref = SeriesRef(
        b.code,
        exam.code,
        s.year,
        s.sitting,
        s.centre_number,
        g.grades if g else (),
        g.low if g else None,
        g.high if g else None,
        g.step if g else None,
    )
    candidates = [
        (e.candidate_number, [x.code for x in e.subjects])
        for e in detail.entries
        if e.status == "entered"
    ]
    got = await exchange.fetch_results(ref, candidates)
    digest = hashlib.sha256(repr(got).encode()).hexdigest()
    return await _apply(
        session,
        s,
        [(i, line) for i, line in enumerate(got, start=1)],
        source=f"exchange:{exchange.name}",
        digest=digest,
    )


# --------------------------------------------------------------------------- a learner's


@dataclass(frozen=True, slots=True)
class LearnerExam:
    series_id: uuid.UUID
    body_code: str
    body_name: str
    exam_name: str
    year: int
    sitting: str
    institution_name: str
    candidate_number: str
    result_status: str
    subjects: list[SubjectResult]
    summary: str | None


async def learner_results(session: AsyncSession, learner_id: uuid.UUID) -> list[LearnerExam]:
    """A learner's external examinations, newest first: what they are entered for and, once
    released, their results."""
    entries = list(
        (
            await session.execute(
                select(ExamEntry).where(
                    ExamEntry.learner_id == learner_id, ExamEntry.status == "entered"
                )
            )
        )
        .scalars()
        .all()
    )
    out = []
    for e in entries:
        s = await _series(session, e.series_id)
        b, exam = await _exam_of(session, s)
        inst = await _institution(session, s.institution_id)
        v = (await _entry_views(session, s, exam, [e]))[0]
        out.append(
            LearnerExam(
                s.id,
                b.code,
                b.name,
                exam.name,
                s.year,
                s.sitting,
                inst.name,
                e.candidate_number,
                e.result_status,
                v.subjects,
                v.summary,
            )
        )
    out.sort(key=lambda x: (-x.year, x.exam_name))
    return out
