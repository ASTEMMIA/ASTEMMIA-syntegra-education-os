"""The transfer record (ADR-039): what follows a learner to the receiving school.

When the receiving school accepts a transfer, the sending school's record of the learner is
compiled and sealed with a SHA-256 hash of its content: enrolments, attendance by term, published
report cards, subjects, external examinations and the sending school's handover note. It is never
edited. Safeguarding and special-needs files are not in it; they pass between the designated
leads, outside this record.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import asdict, dataclass, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic.domain import year
from syntegra.academic.models import AcademicPeriod
from syntegra.core.context import current_context
from syntegra.core.errors import NotFound
from syntegra.institutions.models import Institution
from syntegra.learners.models import (
    Enrolment,
    Learner,
    LearnerGuardian,
    LearnerTransfer,
    LearnerTransferRecord,
    SubjectRegistration,
)
from syntegra.mdm.models import Person
from syntegra.platform.session import PLATFORM_BYPASS

FORMAT = 1
BYPASS = {PLATFORM_BYPASS: True}


def _plain(v: Any) -> Any:
    """JSON-safe: dates as ISO text, decimals and ids as text, dataclasses as dicts."""
    if is_dataclass(v) and not isinstance(v, type):
        return _plain(asdict(v))
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_plain(x) for x in v]
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Decimal | uuid.UUID):
        return str(v)
    return v


def digest(content: dict[str, Any]) -> str:
    text = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def _name(p: Person) -> str:
    return " ".join(x for x in (p.given_name, p.other_names, p.family_name) if x)


async def _one[T](session: AsyncSession, model: type[T], row_id: uuid.UUID) -> T:
    return (
        await session.execute(
            select(model).where(model.id == row_id).execution_options(**BYPASS)  # type: ignore[attr-defined]
        )
    ).scalar_one()


async def _enrolments(
    session: AsyncSession, learner_id: uuid.UUID, institution_id: uuid.UUID
) -> list[Enrolment]:
    return list(
        (
            await session.execute(
                select(Enrolment)
                .where(
                    Enrolment.learner_id == learner_id, Enrolment.institution_id == institution_id
                )
                .order_by(Enrolment.valid_from, Enrolment.created_at)
                .execution_options(**BYPASS)
            )
        ).scalars()
    )


async def _attendance(
    session: AsyncSession, learner_id: uuid.UUID, sessions: list[uuid.UUID]
) -> list[dict[str, Any]]:
    from syntegra.attendance import api as att

    out: list[dict[str, Any]] = []
    for sid in dict.fromkeys(sessions):
        parent = await _one(session, AcademicPeriod, sid)
        terms = (
            await session.execute(
                select(AcademicPeriod)
                .where(AcademicPeriod.parent_id == sid)
                .order_by(AcademicPeriod.seq)
                .execution_options(**BYPASS)
            )
        ).scalars()
        for t in terms:
            s = await att.learner_summary(session, learner_id, t.id)
            if s.opened:
                out.append({"session": parent.name, "term": t.name} | s.as_dict())
    return out


async def compile_record(session: AsyncSession, t: LearnerTransfer) -> dict[str, Any]:
    """The learner's record at the sending school, as it stands (read before the move)."""
    from syntegra.academic import api as academic
    from syntegra.assessment import api as assessment
    from syntegra.assessment import external

    learner = await _one(session, Learner, t.learner_id)
    person = await _one(session, Person, learner.person_id)
    sender = await _one(session, Institution, t.from_institution_id)
    receiver = await _one(session, Institution, t.to_institution_id)
    enrolments = await _enrolments(session, learner.id, sender.id)
    history = []
    for e in enrolments:
        sess = await _one(session, AcademicPeriod, e.session_id)
        history.append(
            {
                "session": sess.name,
                "year": year(e.year_code).name,
                "admission_number": e.admission_number,
                "from": e.valid_from,
                "to": e.valid_to,
                "status": e.status,
                "source": e.source,
            }
        )
    guardians = []
    for g in (
        await session.execute(
            select(LearnerGuardian)
            .where(LearnerGuardian.learner_id == learner.id, LearnerGuardian.valid_to.is_(None))
            .order_by(LearnerGuardian.contact_priority)
            .execution_options(**BYPASS)
        )
    ).scalars():
        gp = await _one(session, Person, g.guardian_person_id)
        guardians.append(
            {
                "name": _name(gp),
                "relationship": g.relationship,
                "parental_responsibility": g.parental_responsibility,
                "court_order": g.court_order_flag,
            }
        )
    subjects = []
    for oid in (
        await session.execute(
            select(SubjectRegistration.offering_id)
            .where(
                SubjectRegistration.enrolment_id == t.from_enrolment_id,
                SubjectRegistration.status == "registered",
            )
            .execution_options(**BYPASS)
        )
    ).scalars():
        o = await academic.get_offering(session, oid)
        subjects.append({"code": o.subject.code, "name": o.subject.name, "kind": o.kind})
    terms = {
        p.id: p
        for p in (
            await session.execute(
                select(AcademicPeriod)
                .where(AcademicPeriod.parent_id.in_([e.session_id for e in enrolments]))
                .execution_options(**BYPASS)
            )
        ).scalars()
    }
    cards = [
        {
            "term": c.content.get("term", {}).get("name"),
            "session": c.content.get("session"),
            "version": c.version,
            "published_at": c.published_at,
            "content_sha256": c.content_sha256,
            "content": c.content,
        }
        for c in await assessment.report_cards(session, learner.id)
        if c.term_id in terms
    ]
    exams = await external.learner_results(session, learner.id)
    content: dict[str, Any] = _plain(
        {
            "format": FORMAT,
            "learner": {
                "learner_number": learner.learner_number,
                "name": _name(person),
                "sex": person.sex_at_registration,
                "date_of_birth": person.date_of_birth,
                "first_enrolled_on": learner.first_enrolled_on,
            },
            "from_school": {"name": sender.name, "code": sender.institution_code},
            "to_school": {"name": receiver.name, "code": receiver.institution_code},
            "transfer": {
                "year": year(t.year_code).name,
                "effective_on": t.effective_on,
                "reason": t.reason,
                "handover_note": t.handover_note,
            },
            "guardians": guardians,
            "enrolments": history,
            "attendance": await _attendance(
                session, learner.id, [e.session_id for e in enrolments]
            ),
            "report_cards": cards,
            "subjects": subjects,
            "external_exams": exams,
        }
    )
    return content


async def seal(session: AsyncSession, t: LearnerTransfer) -> LearnerTransferRecord:
    content = await compile_record(session, t)
    r = LearnerTransferRecord(
        tenant_id=t.tenant_id,
        transfer_id=t.id,
        learner_id=t.learner_id,
        from_institution_id=t.from_institution_id,
        to_institution_id=t.to_institution_id,
        content=content,
        content_sha256=digest(content),
        compiled_by=current_context().user_id,
    )
    session.add(r)
    await session.flush()
    return r


@dataclass(frozen=True, slots=True)
class RecordView:
    id: uuid.UUID
    transfer_id: uuid.UUID
    learner_id: uuid.UUID
    from_institution_id: uuid.UUID
    to_institution_id: uuid.UUID
    compiled_at: datetime
    content_sha256: str
    intact: bool  # the content still matches the hash taken when it was sealed
    content: dict[str, Any]


def _view(r: LearnerTransferRecord) -> RecordView:
    return RecordView(
        r.id,
        r.transfer_id,
        r.learner_id,
        r.from_institution_id,
        r.to_institution_id,
        r.compiled_at,
        r.content_sha256,
        digest(r.content) == r.content_sha256,
        r.content,
    )


async def records_for(session: AsyncSession, learner_id: uuid.UUID) -> list[RecordView]:
    """Every transfer record of a learner, newest first (the caller has checked access)."""
    rows = (
        await session.execute(
            select(LearnerTransferRecord)
            .where(
                LearnerTransferRecord.learner_id == learner_id,
                LearnerTransferRecord.tenant_id == current_context().tenant_id,
            )
            .order_by(LearnerTransferRecord.compiled_at.desc())
        )
    ).scalars()
    return [_view(r) for r in rows]


async def record_of_transfer(session: AsyncSession, transfer_id: uuid.UUID) -> RecordView:
    r = (
        await session.execute(
            select(LearnerTransferRecord).where(
                LearnerTransferRecord.transfer_id == transfer_id,
                LearnerTransferRecord.tenant_id == current_context().tenant_id,
            )
        )
    ).scalar_one_or_none()
    if r is None:
        raise NotFound("this transfer has no record (it was not accepted)")
    return _view(r)
