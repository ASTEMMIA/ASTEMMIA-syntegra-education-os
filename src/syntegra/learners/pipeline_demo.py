"""Demonstration admissions for a school (ADR-062, ADR-031): marketing sources, a year of
enquiries, open days and tours, applications at every stage, interviews, waiting-list criteria
and letter templates. Everything made up is marked as demonstration data (``source_system``),
shown with a badge on every screen, and never loaded in production. Phone numbers are
business numbers (0700…) and there are no email addresses, so nothing reaches a real family.
"""

from __future__ import annotations

import contextlib
import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.academic import api as academic
from syntegra.academic.domain import YEARS
from syntegra.core.clock import today, utcnow
from syntegra.core.errors import Conflict
from syntegra.learners import api as lrn
from syntegra.learners import pipeline as pl
from syntegra.learners.models import (
    AdmissionApplication,
    AdmissionEnquiry,
    AdmissionSource,
    AdmissionVisit,
)
from syntegra.mdm.api import DEMO_SOURCE
from syntegra.pilot.names import BOYS, FAMILY, GIRLS, PHONE_PREFIX
from syntegra.platform import photos
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.crypto import FieldCrypto
from syntegra.platform.scanning import DevScanner

SOURCES = (
    ("DEMO Radio advert, Flo FM", "advert", 15_000_000),
    ("DEMO Church bulletin", "advert", 2_000_000),
    ("DEMO Parent referral", "referral", 0),
    ("DEMO School website", "website", 500_000),
    ("DEMO Facebook page", "social", 3_000_000),
)
TEMPLATES = (
    (
        "acknowledgement",
        "Thank you for your enquiry",
        "{{school_name}}: thank you for your enquiry",
        "Dear {{guardian_name}},\n\nThank you for asking about a place for {{child_first_name}} in "
        "{{year_name}}. Your reference is {{reference}}. We will call you within two working "
        "days.\n\n{{school_name}}",
    ),
    (
        "invitation",
        "Open day invitation",
        "See {{school_name}} on {{event_date}}",
        "Dear {{guardian_name}},\n\nWe look forward to welcoming you and {{child_first_name}} to "
        "{{event_title}} on {{event_date}} at {{event_time}}, {{event_location}}.\n\n"
        "{{school_name}}",
    ),
    (
        "interview",
        "Interview invitation",
        "{{child_first_name}}'s interview at {{school_name}}",
        "Dear {{guardian_name}},\n\n{{child_first_name}} is invited to an interview on "
        "{{interview_date}} at {{interview_time}} ({{interview_location}}).\n\n{{school_name}}",
    ),
    (
        "offer",
        "Offer of a place",
        "A place for {{child_first_name}} at {{school_name}}",
        "Dear {{guardian_name}},\n\nWe are delighted to offer {{child_name}} a place in "
        "{{year_name}}. Please reply by {{offer_expires_on}}.\n\nReference {{reference}}\n"
        "{{school_name}}",
    ),
    (
        "regret",
        "Regret",
        "Your application to {{school_name}}",
        "Dear {{guardian_name}},\n\nWe are sorry that we cannot offer {{child_first_name}} a "
        "place this year.\n\n{{school_name}}",
    ),
)
CRITERIA = (
    ("sibling", "A brother or sister at the school", 30),
    ("catchment", "Lives within 3 km of the school", 20),
    ("staff_child", "A child of a member of staff", 15),
)


@dataclass(frozen=True, slots=True)
class DemoAdmissions:
    institution: str
    enquiries: int
    applications: int
    events: int


async def load_demo(
    session: AsyncSession,
    institution_id: uuid.UUID,
    session_id: uuid.UUID,
    *,
    crypto: FieldCrypto | None = None,
    blobs: BlobStore | None = None,
    enquiries: int = 60,
    seed: int = 2026,
) -> DemoAdmissions:
    """Fill one school's admissions with demonstration activity. Run once per school; a school
    that already has demonstration sources is left as it is."""
    inst = await academic.institution(session, institution_id)
    done = await session.scalar(
        select(AdmissionSource.id).where(
            AdmissionSource.institution_id == inst.id,
            AdmissionSource.source_system == DEMO_SOURCE,
        )
    )
    if done:
        return DemoAdmissions(inst.name, 0, 0, 0)
    rnd = random.Random(f"{seed}:{inst.name}")  # noqa: S311 (made-up data, not security)
    levels = await academic.institution_levels(session, inst.id)
    years = [y.code for y in YEARS.values() if y.level in levels][:6] or ["P1"]
    srcs = [await pl.add_source(session, inst.id, n, k, cost, demo=True) for n, k, cost in SOURCES]
    for kind, name, subject, body in TEMPLATES:
        await pl.save_template(
            session, inst.id, kind=kind, name=f"DEMO {name}", subject=subject, body=body
        )
    crit = [await pl.set_criterion(session, inst.id, c, label, pts) for c, label, pts in CRITERIA]
    for y in years:
        await pl.set_places(session, inst.id, session_id, y, rnd.choice((25, 30, 35, 40)))
    # Two past open days and two to come, and a taster day.
    now = utcnow().replace(minute=0, second=0, microsecond=0)
    plan = (
        ("open_day", "DEMO Autumn open day", -70, 120),
        ("open_day", "DEMO Spring open morning", -20, 80),
        ("taster_day", "DEMO Taster day for Primary 1", 9, 30),
        ("open_day", "DEMO New-session open day", 24, 150),
    )
    evs = []
    for kind, title, days, cap in plan:
        start = (now + timedelta(days=days)).replace(hour=9)  # 10:00 in Lagos
        evs.append(
            await pl.create_event(
                session,
                inst.id,
                pl.EventIn(kind, title, start, start + timedelta(hours=3), "School hall", cap),
                demo=True,
            )
        )
    past = [e for e in evs if e.starts_at < now]
    future = [e for e in evs if e.starts_at >= now]
    n_apps = 0
    channels = ("phone", "walk_in", "website", "email", "event", "referral")
    for _ in range(enquiries):
        girl = rnd.random() < 0.5
        given = rnd.choice(GIRLS if girl else BOYS)
        family = rnd.choice(FAMILY)
        parent = f"{rnd.choice(GIRLS if rnd.random() < 0.6 else BOYS)} {family}"
        days_ago = int(rnd.triangular(0, 330, 40))
        src = rnd.choice([*srcs, None])
        e = await pl.record_enquiry(
            session,
            inst.id,
            pl.EnquiryIn(
                year_code=rnd.choice(years),
                child_given_name=given,
                child_family_name=family,
                guardian_name=parent,
                guardian_phone=f"{PHONE_PREFIX}{rnd.randrange(10**6, 10**7)}",
                channel=rnd.choice(channels),
                source_id=src.id if src else None,
                child_sex="F" if girl else "M",
                prospectus_requested=rnd.random() < 0.5,
            ),
            demo=True,
        )
        row = await session.get(AdmissionEnquiry, e.id)
        assert row is not None
        created = datetime.combine(today() - timedelta(days=days_ago), time(9)) + timedelta(
            minutes=rnd.randrange(0, 480)
        )
        row.created_at = created
        row.follow_up_on = lrn.add_working_days(created.date(), 2)
        if row.prospectus_requested and rnd.random() < 0.8:
            row.prospectus_sent_on = created.date() + timedelta(days=1)
            row.prospectus_method = rnd.choice(("post", "in_person"))
        roll = rnd.random()
        if roll < 0.12 and days_ago > 14:
            row.status, row.closed_reason, row.follow_up_on = (
                "closed",
                rnd.choice(("Chose another school", "Moved away", "Fees too high")),
                None,
            )
            continue
        if roll < 0.25:
            continue  # still new
        row.status = "contacted"
        # Most are followed up on a date to come; one in five is due today or overdue.
        row.follow_up_on = today() + timedelta(days=rnd.choice((-2, -1, 0, 2, 3, 4, 5, 7, 9, 12)))
        # A visit: an open day already held, or one still to come.
        if rnd.random() < 0.7:
            ev = rnd.choice(past if days_ago > 25 and past else future or past)
            if ev.starts_at < now:
                await _past_visit(session, row, ev.id, ev.starts_at, rnd)
            else:
                with contextlib.suppress(Conflict):  # the event is full
                    await pl.book_visit(
                        session, pl.VisitIn(row.id, ev.id, "event", party_size=rnd.randint(1, 3))
                    )

        if days_ago < 10 or rnd.random() < 0.35:
            continue
        app = await pl.convert_to_application(
            session,
            row.id,
            pl.ConvertIn(
                session_id,
                _born(row.year_code, rnd),
                row.child_sex or "F",
                rnd.choice(("mother", "father", "guardian")),
            ),
        )
        n_apps += 1
        a = await session.get(AdmissionApplication, app.id)
        assert a is not None
        a.source_system = DEMO_SOURCE
        a.created_at = created + timedelta(days=rnd.randint(3, 10))
        stage = rnd.random()
        if stage < 0.15 or blobs is None:
            continue  # without a store for the photo, applications stay submitted (ADR-064)
        await photos.store(
            session,
            blobs,
            DevScanner(),
            subject_type="application",
            subject_id=a.id,
            scope_node_id=inst.scope_node_id,
            data=photos.demo_jpeg(),
        )
        await lrn.move_application(session, a.id, "review")
        if stage < 0.3:
            continue
        await lrn.move_application(
            session, a.id, "assess", score=rnd.randint(45, 95), note="Demonstration assessment"
        )
        if rnd.random() < 0.3:
            await pl.meet_criterion(session, a.id, rnd.choice(crit).id, "Seen at the interview")
        if stage < 0.45:
            continue
        if stage < 0.6:
            await lrn.move_application(session, a.id, "waitlist")
            continue
        if stage < 0.66:
            await lrn.move_application(session, a.id, "reject", note="No place in this year")
            continue
        try:
            await lrn.move_application(session, a.id, "offer", offer_days=14)
        except Conflict:  # every place is committed
            await lrn.move_application(session, a.id, "waitlist")
            continue
        if stage < 0.8:
            continue
        await lrn.move_application(session, a.id, "accept", note="Demonstration acceptance")
        if crypto is not None and stage > 0.88:
            # Enrolled: a demonstration learner, never matched with a real person (ADR-031).
            await lrn.enrol_applicant(
                session,
                crypto,
                a.id,
                lrn.AdmitIn(
                    admission_number=f"DEMO/ADM/{n_apps:04d}",
                    age_override="Demonstration data",
                ),
            )
    await session.flush()
    return DemoAdmissions(inst.name, enquiries, n_apps, len(evs))


async def _past_visit(
    session: AsyncSession,
    e: AdmissionEnquiry,
    event_id: uuid.UUID,
    when: datetime,
    rnd: random.Random,
) -> None:
    came = rnd.random() < 0.8
    session.add(
        AdmissionVisit(
            tenant_id=e.tenant_id,
            scope_node_id=e.scope_node_id,
            institution_id=e.institution_id,
            enquiry_id=e.id,
            event_id=event_id,
            kind="event",
            scheduled_at=when,
            party_size=rnd.randint(1, 3),
            status="attended" if came else "no_show",
            source_system=DEMO_SOURCE,
        )
    )
    if came:
        e.status = "visited"


def _born(year_code: str, rnd: random.Random) -> date:
    age = YEARS[year_code].typical_age or 6
    return today() - timedelta(days=365 * age + rnd.randrange(0, 360))
