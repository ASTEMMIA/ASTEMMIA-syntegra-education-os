"""Operational CLI: create schema (dev), bootstrap the global tenant, run the relay, verify audit.

uv run python -m syntegra.cli init-db
uv run python -m syntegra.cli bootstrap --admin admin@example.org
uv run python -m syntegra.cli relay --once
uv run python -m syntegra.cli verify-audit --day 2026-11-21
uv run python -m syntegra.cli configure-sso NG-AB providers.json
uv run python -m syntegra.cli reset-mfa --tenant-code INS-NG-000101 --login head@gcu.test \
    --reason 'phone lost'
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import syntegra.academic.models
import syntegra.assessment.models
import syntegra.attendance.models
import syntegra.billing.models
import syntegra.governance.models
import syntegra.hr.models
import syntegra.iam.models
import syntegra.institutions.models
import syntegra.learners.models
import syntegra.mdm.models
import syntegra.messaging.models
import syntegra.notifications.models
import syntegra.records.models  # noqa: F401
from syntegra.core.audit import ChainBreak
from syntegra.core.context import RequestContext, use_context
from syntegra.governance import api as governance
from syntegra.governance.domain import GovernanceLevel
from syntegra.iam import api as iam
from syntegra.platform.audit_store import chains_for_day, verify_day
from syntegra.platform.db import Base, make_engine, make_sessionmaker
from syntegra.platform.outbox import InMemoryPublisher, relay_once
from syntegra.platform.settings import get_settings


async def init_db() -> None:
    settings = get_settings()
    if settings.is_mysql:
        raise SystemExit("use 'alembic upgrade head' against MySQL")
    engine = make_engine(settings.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    print("schema created")


async def bootstrap(admin_login: str, code: str, name: str, region: str) -> dict[str, str]:
    """Create the global programme tenant, seed built-in roles and the first administrator."""
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        await iam.seed_builtin_roles(session)
        from syntegra.mdm.gazetteer import seed_address_types

        await seed_address_types(session)
        tenant = await governance.create_root_tenant(
            session,
            code=code,
            name=name,
            level=GovernanceLevel.GLOBAL,
            residency_region=region,
        )
        with use_context(
            RequestContext(
                tenant.id, tenant.root_scope_node_id, None, system=True, purpose="bootstrap"
            )
        ):
            user = await iam.create_user(
                session,
                tenant_id=tenant.id,
                login=admin_login,
                display_name="Platform administrator",
            )
            await iam.grant_role(
                session, user_id=user.id, role_code="PADM", scope_node_id=tenant.root_scope_node_id
            )
    await engine.dispose()
    return {
        "tenant_id": str(tenant.id),
        "root_scope_node_id": str(tenant.root_scope_node_id),
        "admin_user_id": str(user.id),
    }


async def seed_structure(
    structure_ref: str, platform_code: str, admin_login: str | None
) -> dict[str, object]:
    """Build a jurisdiction from a structure file (P4: every state or country differs; the
    differences are data). Safe to run again: nothing is duplicated."""
    from syntegra.governance.structure import load_structure

    structure = load_structure(structure_ref)
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        platform = await governance.tenant_by_code(session, platform_code)
        if platform is None:
            raise SystemExit(f"platform tenant {platform_code} not found: run 'bootstrap' first")
        tenant, bodies, created = await governance.apply_structure(
            session,
            structure,
            platform_scope_id=platform.root_scope_node_id,
            residency_region=platform.residency_region,
        )
        if admin_login and await iam.user_by_login(session, tenant.id, admin_login) is None:
            with use_context(
                RequestContext(
                    tenant.id,
                    tenant.root_scope_node_id,
                    None,
                    system=True,
                    purpose="apply-structure",
                )
            ):
                user = await iam.create_user(
                    session,
                    tenant_id=tenant.id,
                    login=admin_login,
                    display_name=f"{tenant.name} administrator",
                )
                await iam.grant_role(
                    session,
                    user_id=user.id,
                    role_code="STA",
                    scope_node_id=tenant.root_scope_node_id,
                )
            created.append(f"user {admin_login} (STA)")
        if structure.education_bodies:
            from syntegra.institutions.bodies import seed_catalogue
            from syntegra.institutions.body_rules import load_catalogue

            for name in structure.education_bodies:
                seeded = await seed_catalogue(session, load_catalogue(name))
                created += [f"education body {c}" for c in seeded["created"]]
    await engine.dispose()
    return {
        "tenant": tenant.code,
        "tenant_id": str(tenant.id),
        "bodies": {code: str(sid) for code, sid in bodies.items()},
        "created": created,
    }


def _crypto(settings: Any) -> Any:
    from syntegra.platform.crypto import build_field_crypto

    return build_field_crypto(
        env=settings.env,
        kek_b64=settings.field_kek_b64.get_secret_value() if settings.field_kek_b64 else None,
        previous_keks_b64=settings.field_previous_keks_b64,
        blind_index_key_b64=(
            settings.blind_index_key_b64.get_secret_value()
            if settings.blind_index_key_b64
            else None
        ),
    )


async def seed_army(
    platform_code: str, admin_login: str | None, operations: bool = False
) -> dict[str, object]:
    """The Nigerian Army as a service tenant (ADR-049): its education bodies and formations,
    then its schools and institutions from the estate file, with their classes; with
    ``operations``, the Depot school's demonstration staff, learners and activity. Safe to run
    again."""
    import uuid

    from syntegra.defence import api as defence
    from syntegra.defence import operations as ops
    from syntegra.defence import people_demo

    settings = get_settings()
    if operations and settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    out = await seed_structure("ng-army", platform_code, admin_login)
    bodies = {k: uuid.UUID(str(v)) for k, v in dict(out["bodies"]).items()}  # type: ignore[call-overload]
    tenant_id = uuid.UUID(str(out["tenant_id"]))
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        out["estate"] = await defence.load_estate(session, tenant_id, bodies)
        if operations:
            run = await ops.load_operations(session, _crypto(settings), tenant_id, bodies)
            out["operations"] = dataclasses.asdict(run)
            demo = await ops.load_demo_schools(session, _crypto(settings), tenant_id, bodies)
            out["demo_schools"] = [dataclasses.asdict(d) for d in demo]
            people = await people_demo.load_people(session, _crypto(settings), tenant_id, bodies)
            out["people"] = dataclasses.asdict(people)
    await engine.dispose()
    return out


async def import_schools(
    text: str, source_name: str, tenant_code: str, board_code: str, commit: bool
) -> int:
    """Preview (and with --commit, register) a CSV list of institutions for one body (ADR-012)."""
    from syntegra.institutions import api as institutions

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        board = (
            await governance.scope_node_by_code(session, state.id, board_code) if state else None
        )
        if state is None or board is None:
            raise SystemExit(f"{board_code} not found in {tenant_code}: run seed-structure first")
        with use_context(
            RequestContext(state.id, board.id, None, system=True, purpose="school-import")
        ):
            job_id = await institutions.preview_import(session, text, source_name=source_name)
            job, rows = await institutions.get_job(session, job_id)
            print(json.dumps(job.summary, indent=2))
            for r in [r for r in rows if r.status == "error"][:50]:
                print(f"row {r.row_no}: " + "; ".join(r.messages))
            if commit:
                summary = await institutions.commit_import(
                    session, job_id, managing_body=board.name[:64]
                )
                print(f"registered {summary['created']} institutions, skipped {summary['skipped']}")
            else:
                print("preview only: nothing registered.")
                print("Run again with --commit to register the valid rows.")
    await engine.dispose()
    return 0


async def pilot(
    text: str,
    tenant_code: str,
    demo_learners: int | None,
    activity_days: int | None = None,
    only_new: bool = False,
) -> int:
    """Register the pilot institutions from the confidential file, and with ``demo_learners``
    fill them with demonstration data (ADR-031)."""
    from syntegra.pilot import api as pilot_api

    settings = get_settings()
    if (demo_learners is not None or activity_days is not None) and settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    crypto = _crypto(settings)
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        if state is None:
            raise SystemExit(f"{tenant_code} not found: run seed-structure first")
        pilots = await pilot_api.load_institutions(session, state.id, text)
        for p in pilots:
            print(f"{'registered' if p.created else 'already registered'}: {p.name} ({p.lga})")
        if demo_learners is not None:
            out = await pilot_api.load_demo(
                session, crypto, state.id, pilots, learners_total=demo_learners, only_new=only_new
            )
            for school in out.schools:
                print(
                    f"demo: {school.name}: {school.learners} learners, {school.teachers} "
                    f"teachers, {school.classes} classes"
                )
            print(
                f"demonstration data: {out.learners} learners, {out.teachers} teachers, "
                f"{out.classes} classes"
            )
        if activity_days is not None:
            act = await pilot_api.load_activity(session, state.id, pilots, days=activity_days)
            print(
                f"demonstration activity: {act.registers} registers ({act.marks} marks) on "
                f"{len(act.days)} school days, {act.staff_days} staff days, "
                f"{act.scores} test scores"
            )
    await engine.dispose()
    return 0


async def photo_renewals() -> int:
    """Remind about passport photos due for renewal within 60 days or expired, in every State
    (ADR-065): parents for a learner; the member of staff and their HR office for staff. Each
    photo is reminded at most once every 30 days, so it is safe to run daily."""
    from sqlalchemy import select

    from syntegra.governance.models import Tenant
    from syntegra.platform import photo_care
    from syntegra.platform.session import PLATFORM_BYPASS

    settings = get_settings()
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        tenants = (
            await session.execute(
                select(Tenant.id, Tenant.root_scope_node_id).execution_options(
                    **{PLATFORM_BYPASS: True}
                )
            )
        ).all()
        total = 0
        for tenant_id, root in tenants:
            with use_context(RequestContext(tenant_id, root, None, system=True, purpose="photos")):
                out = await photo_care.renewal_sweep(session)
            total += out.reminded
        print(f"photo renewals: {total} reminded in {len(tenants)} tenants")
    await engine.dispose()
    return 0


async def attendance_followup() -> int:
    """Open follow-ups for unexplained absences of the last five school days, at every school
    with registers (ADR-063). Safe to run again."""
    from sqlalchemy import select

    from syntegra.attendance import smis
    from syntegra.attendance.models import Register
    from syntegra.institutions.models import Institution
    from syntegra.platform.session import PLATFORM_BYPASS

    settings = get_settings()
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        since = date.today() - timedelta(days=10)
        schools = (
            await session.execute(
                select(Institution.id, Institution.tenant_id, Institution.scope_node_id)
                .join(Register, Register.institution_id == Institution.id)
                .where(Register.on_date >= since)
                .distinct()
                .execution_options(**{PLATFORM_BYPASS: True})
            )
        ).all()
        opened = 0
        for school_id, tenant_id, scope_id in schools:
            with use_context(
                RequestContext(tenant_id, scope_id, None, system=True, purpose="followup")
            ):
                opened += await smis.chase(session, school_id)
        print(f"attendance follow-up: {opened} opened at {len(schools)} schools")
    await engine.dispose()
    return 0


async def demo_admissions(tenant_code: str, enquiries: int) -> int:
    """Demonstration admissions (ADR-062) for every school holding demonstration learners.
    Never in production."""
    from sqlalchemy import select

    from syntegra.academic import api as academic
    from syntegra.learners import pipeline_demo
    from syntegra.learners.models import Enrolment
    from syntegra.platform.blobstore import build_blob_store

    settings = get_settings()
    if settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        if state is None:
            raise SystemExit(f"{tenant_code} not found: run seed-structure first")
        with use_context(
            RequestContext(state.id, state.root_scope_node_id, None, system=True, purpose="demo")
        ):
            rows = (
                await session.execute(
                    select(Enrolment.institution_id, Enrolment.session_id)
                    .where(
                        Enrolment.tenant_id == state.id,
                        Enrolment.admission_number.like("DEMO/%"),
                        Enrolment.status == "active",
                    )
                    .distinct()
                )
            ).all()
            for institution_id, session_id in rows:
                school = await academic.institution(session, institution_id)
                with use_context(
                    RequestContext(
                        state.id, school.scope_node_id, None, system=True, purpose="demo"
                    )
                ):
                    out = await pipeline_demo.load_demo(
                        session,
                        institution_id,
                        session_id,
                        enquiries=enquiries,
                        crypto=_crypto(settings),
                        blobs=build_blob_store(settings),
                    )
                print(
                    f"demo admissions: {out.institution}: {out.enquiries} enquiries, "
                    f"{out.applications} applications, {out.events} events"
                )
    await engine.dispose()
    return 0


async def demo_providers(tenant_code: str, learners: int, days: int | None) -> int:
    """Demonstration private providers and their schools (ADR-054). Never in production."""
    from syntegra.pilot import providers_demo

    settings = get_settings()
    if settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        if state is None:
            raise SystemExit(f"{tenant_code} not found: run seed-structure first")
        out = await providers_demo.load_demo_providers(
            session,
            _crypto(settings),
            state.id,
            learners_per_school=learners,
            activity_days=days,
            public_base_url=settings.public_base_url,
        )
    await engine.dispose()
    print(json.dumps(dataclasses.asdict(out), indent=2))
    return 0


async def demo_attendance(days: int) -> int:
    """Top up the demonstration registers to today, in every tenant. Never in production."""
    from syntegra.pilot import api as pilot_api

    settings = get_settings()
    if settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        out = await pilot_api.top_up_attendance(session, days=days)
    await engine.dispose()
    print(json.dumps(dataclasses.asdict(out), indent=2))
    return 0


async def demo_logins(tenant_code: str, domain: str) -> int:
    """Demonstration sign-ins: works officer, inspector, a school head. Never in production."""
    from syntegra.pilot import api as pilot_api

    settings = get_settings()
    if settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        if state is None:
            raise SystemExit(f"{tenant_code} not found: run seed-structure first")
        added = await pilot_api.demo_logins(session, state.id, domain)
    await engine.dispose()
    print(json.dumps({"tenant": tenant_code, "added": added}, indent=2))
    return 0


async def demo_finance(
    tenant_code: str, institution: str | None, bursar: str, head: str, levies: bool
) -> int:
    """Demonstration finances for one school (ADR-061): the term billed, fees paid, spending
    recorded and approved, finished months reconciled. The school is the head's when not named.
    Safe to run again. Never in production."""
    from sqlalchemy import select

    from syntegra.academic.models import ClassGroup  # noqa: F401 (mapper)
    from syntegra.billing import demo as finance_demo
    from syntegra.institutions.models import Institution

    settings = get_settings()
    if settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code)
        if tenant is None:
            raise SystemExit(f"{tenant_code} not found")
        users = {}
        for login in (bursar, head):
            u = await iam.user_by_login(session, tenant.id, login)
            if u is None:
                raise SystemExit(f"{login} not found: run demo-logins first")
            users[login] = u
        root = tenant.root_scope_node_id
        with use_context(
            RequestContext(tenant.id, root, None, system=True, purpose="demo-finance")
        ):
            if institution:
                q = select(Institution).where(Institution.name == institution)
            else:
                grants = await iam.grants_for(session, users[head].id)
                scopes = [g.scope_node_id for g in grants if g.role_code == "HEAD"]
                q = select(Institution).where(Institution.scope_node_id.in_(scopes))
            inst = (await session.execute(q)).scalars().first()
        if inst is None:
            raise SystemExit("school not found")
        out = await finance_demo.load_school_finance(
            session,
            tenant_id=tenant.id,
            institution_id=inst.id,
            institution_scope=inst.scope_node_id,
            bursar=users[bursar].id,
            head=users[head].id,
            government_levies=levies,
        )
    await engine.dispose()
    print(json.dumps({"school": inst.name} | dataclasses.asdict(out), indent=2))
    return 0


async def demo_teaching(tenant_code: str, domain: str) -> int:
    """Demonstration teachers (ADR-061): a primary teacher, a secondary teacher and a university
    lecturer with sign-ins, their subjects, and assignments set, handed in, marked, released and
    posted to the term's results. Safe to run again. Never in production."""
    from syntegra.pilot import teaching_demo

    settings = get_settings()
    if settings.env == "prod":
        raise SystemExit("demonstration data is never loaded in production (SYNTEGRA_ENV=prod)")
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code)
        if tenant is None:
            raise SystemExit(f"{tenant_code} not found")
        out = await teaching_demo.load_teachers(session, tenant.id, domain)
    await engine.dispose()
    print(json.dumps(dataclasses.asdict(out), indent=2))
    return 0


async def reissue_settings(tenant_code: str, fee_naira: int, emails: list[str]) -> int:
    """Set an organisation's certificate reissue fee and the statutory bodies told of each
    reissue (ADR-058). A fee of 0 stops online reissue."""
    from syntegra.certificates import reissue

    settings = get_settings()
    engine = make_engine(settings.database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        if state is None:
            raise SystemExit(f"{tenant_code} not found: run seed-structure first")
        root = state.root_scope_node_id
        with use_context(
            RequestContext(state.id, root, None, system=True, purpose="reissue-settings")
        ):
            current = await reissue.fee(session, root)
            if current != (fee_naira * 100 or None):
                await governance.set_config(
                    session,
                    scope_node_id=root,
                    key=reissue.FEE_SETTING,
                    value={"amount_minor": fee_naira * 100},
                )
            listed = await governance.resolve_config(session, root, reissue.NOTICE_SETTING)
            if emails and listed != {"emails": emails}:  # unchanged: left alone (re-runnable)
                await governance.set_config(
                    session,
                    scope_node_id=root,
                    key=reissue.NOTICE_SETTING,
                    value={"emails": emails},
                )
    await engine.dispose()
    print(f"{tenant_code}: reissue fee ₦{fee_naira:,}; {len(emails)} statutory addresses")
    return 0


async def send_email(once: bool) -> None:
    """Deliver queued email (ADR-015). Dev: printed here and to the log."""
    from syntegra.platform.email import build_sender, dispatch_once

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    sender = build_sender(settings)
    while True:
        n = await dispatch_once(sm, sender, from_address=settings.email_from)
        print(f"sent {n}")
        for m in getattr(sender, "sent", [])[-n:] if n else []:
            print(f"--- to {m.to}: {m.subject}\n{m.body}")
        if once:
            break
        await asyncio.sleep(1 if n else 5)
    await engine.dispose()


async def notify(once: bool) -> None:
    """Broadcasts, notifications, texts and pending scans (ADR-034)."""
    from syntegra.notifications import worker

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    deps = worker.build(settings)
    while True:
        counts = await worker.run_once(sm, deps)
        print(json.dumps(counts))
        if once:
            break
        await asyncio.sleep(2 if any(counts.values()) else 15)
    await engine.dispose()


async def daybook(once: bool) -> None:
    """Issue repeating Daybook tasks when they fall due (ADR-038)."""
    from syntegra.daybook import api as daybook_api

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    while True:
        counts = await daybook_api.issue_due(sm)
        print(json.dumps(counts))
        if once:
            break
        await asyncio.sleep(300)
    await engine.dispose()


async def compliance_run(tenant_codes: list[str], on: str | None) -> list[dict[str, Any]]:
    """Measure every class of each tenant (all with classes by default) and keep the snapshot,
    for the nightly job (ADR-052)."""
    from datetime import date

    from syntegra.attendance import api as attendance
    from syntegra.compliance import api as compliance

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    day = date.fromisoformat(on) if on else attendance.local_now().date()
    out: list[dict[str, Any]] = []
    async with sm() as session, session.begin():
        if tenant_codes:
            ids = []
            for code in tenant_codes:
                tenant = await governance.tenant_by_code(session, code.upper())
                if tenant is None:
                    raise SystemExit(f"{code} not found")
                ids.append(tenant.id)
        else:
            ids = await compliance.tenants_with_classes(session)
        for tenant_id in ids:
            view = await compliance.scheduled(session, tenant_id, day)
            out.append(
                {
                    "tenant_id": str(tenant_id),
                    "run_id": str(view.id),
                    "on": view.on_date.isoformat(),
                    "institutions": view.institutions,
                    "classes": view.classes,
                    "score": view.score,
                }
            )
    await engine.dispose()
    return out


async def records_worker(once: bool, sweep_every: int = 3600) -> None:
    """Records (ADR-053): OCR the queued scans, send changed documents to the search index, and
    sweep stored files for integrity (every ``sweep_every`` seconds)."""
    from syntegra.platform.blobstore import build_blob_store
    from syntegra.platform.ocr import build_ocr
    from syntegra.platform.search_index import build_search_index
    from syntegra.records import capture, integrity
    from syntegra.records import search as records_search

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    store, ocr, index = (
        build_blob_store(settings),
        build_ocr(settings),
        build_search_index(settings),
    )
    last_sweep: float | None = None  # the first round sweeps
    loop = asyncio.get_running_loop()
    while True:
        counts: dict[str, object] = {}
        if ocr is not None:
            counts["ocr"] = await capture.process_due(
                sm, ocr, store, max_attempts=settings.ocr_max_attempts
            )
        if index is not None:
            counts["indexed"] = await records_search.push_due(sm, index)
        if sweep_every > 0 and (last_sweep is None or loop.time() - last_sweep >= sweep_every):
            counts["integrity"] = await integrity.sweep(sm, store)
            last_sweep = loop.time()
        print(json.dumps(counts))
        if once:
            break
        await asyncio.sleep(5 if any(counts.values()) else 20)
    await engine.dispose()


async def records_reindex(tenant_code: str) -> None:
    """Rebuild a tenant's OpenSearch index from the database (ADR-053)."""
    from syntegra.platform.search_index import build_search_index
    from syntegra.records import search as records_search

    settings = get_settings()
    index = build_search_index(settings)
    if index is None:
        raise SystemExit("search runs in the database (SYNTEGRA_SEARCH_BACKEND=sql): nothing to do")
    engine = make_engine(settings.database_url)
    n = await records_search.reindex(make_sessionmaker(engine), index, tenant_code)
    print(json.dumps({"indexed": n}))
    await engine.dispose()


async def email_test(to: str) -> None:
    """Send one message straight through the configured sender, to prove the SES set-up
    (verified identity, region, IAM permission, sandbox) before real email depends on it."""
    from syntegra.platform.email import Message, build_sender

    settings = get_settings()
    sender = build_sender(settings)
    message_id = await sender.send(
        Message(
            to,
            "Syntegra email test",
            "This is a test message from Syntegra Education. No action is needed.",
            settings.email_from,
            "email-test",
        )
    )
    print(f"sent through {settings.email_sender} from {settings.email_from}: {message_id or 'ok'}")


async def seed_bodies(catalogues: list[str]) -> dict[str, list[str]]:
    """Add or update external education bodies from catalogue files (ADR-019)."""
    from syntegra.institutions.bodies import seed_catalogue
    from syntegra.institutions.body_rules import load_catalogue

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    out: dict[str, list[str]] = {"created": [], "updated": []}
    async with sm() as session, session.begin():
        for name in catalogues:
            seeded = await seed_catalogue(session, load_catalogue(name))
            out["created"] += seeded["created"]
            out["updated"] += seeded["updated"]
    await engine.dispose()
    return out


async def seed_curriculum(tenant_code: str) -> str:
    """Load the national school curriculum into a state as a published version (ADR-029).
    Adopting it stays a decision for the state: POST /v1/curricula/{id}/adopt."""
    from syntegra.academic import api as academic

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code.upper())
        if tenant is None:
            raise SystemExit(f"{tenant_code} not found")
        ctx = RequestContext(
            tenant.id, tenant.root_scope_node_id, None, system=True, purpose="seed-curriculum"
        )
        with use_context(ctx):
            version = await academic.seed_national_curriculum(session)
    await engine.dispose()
    return str(version)


def curriculum_catalogue() -> int:
    """Print the curriculum catalogue's coverage: each framework and any year left without one
    (ADR-059)."""
    from syntegra.academic import catalogue

    out = catalogue.coverage()
    for f in out["frameworks"]:
        print(
            f"{f['id']:28} {f['status']:11} {f['content_status']:20} "
            f"{f['subjects'] or f['programmes'] or f['institutions']:>4}  {f['name']}"
        )
    print(json.dumps({"gaps": out["gaps"], "sources_by_licence": out["sources_by_licence"]}))
    return 1 if out["gaps"] else 0


def curriculum_template(
    framework_id: str, years: list[str], programme: str | None, out_path: str
) -> int:
    """Write a topic template (CSV) for a framework, one row per subject and year (ADR-059)."""
    from syntegra.academic import catalogue

    text = catalogue.topic_template(
        framework_id, years=[y.upper() for y in years] or None, programme_code=programme
    )
    Path(out_path).write_text(text, encoding="utf-8")
    print(f"{out_path}: {text.count(chr(10)) - 1} rows")
    return 0


async def curriculum_import(
    tenant_code: str,
    version_id: str,
    source_id: str,
    data: bytes,
    file_name: str,
    permission_ref: str | None,
) -> int:
    """Load topics from a filled-in template into a curriculum version (ADR-059). A source that
    is not public needs the permission reference its owner gave."""
    from syntegra.academic import catalogue

    engine = make_engine(get_settings().database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code.upper())
        if tenant is None:
            raise SystemExit(f"{tenant_code} not found")
        ctx = RequestContext(
            tenant.id, tenant.root_scope_node_id, None, system=True, purpose="curriculum-import"
        )
        with use_context(ctx):
            out = await catalogue.import_topics(
                session,
                uuid.UUID(version_id),
                source_id=source_id,
                data=data,
                file_name=file_name,
                permission_ref=permission_ref,
            )
    await engine.dispose()
    print(f"added {out.topics_added} topics, skipped {out.topics_skipped} already loaded")
    return 0


async def curriculum_clear(tenant_code: str, sources: list[str]) -> int:
    """Clear a tenant to hold restricted curriculum content, e.g. military training syllabi
    (ADR-059). With no sources, the clearance is withdrawn."""
    from syntegra.academic import catalogue

    known = catalogue.catalogue().sources
    for sid in sources:
        if sid not in known or known[sid].licence != "restricted":
            raise SystemExit(f"{sid} is not a restricted catalogue source")
    engine = make_engine(get_settings().database_url)
    async with make_sessionmaker(engine)() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code.upper())
        if tenant is None:
            raise SystemExit(f"{tenant_code} not found")
        root = tenant.root_scope_node_id
        ctx = RequestContext(tenant.id, root, None, system=True, purpose="curriculum-clear")
        with use_context(ctx):
            if await catalogue.cleared_sources(session) != set(sources):
                await governance.set_config(
                    session,
                    scope_node_id=root,
                    key=catalogue.CLEARED_SETTING,
                    value=sorted(set(sources)),
                    locked_below=True,
                )
    await engine.dispose()
    print(f"{tenant_code}: cleared for {', '.join(sources) or 'no restricted sources'}")
    return 0


async def import_body_links(text: str, tenant_code: str, board_code: str, commit: bool) -> int:
    """Check (and with --commit, record) a CSV of institution links: exam centre numbers, JAMB
    codes, accreditations (ADR-019), for the institutions under one body."""
    from syntegra.institutions.bodies import import_links

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        state = await governance.tenant_by_code(session, tenant_code)
        board = (
            await governance.scope_node_by_code(session, state.id, board_code) if state else None
        )
        if state is None or board is None:
            raise SystemExit(f"{board_code} not found in {tenant_code}: run seed-structure first")
        with use_context(
            RequestContext(state.id, board.id, None, system=True, purpose="body-link-import")
        ):
            summary, problems = await import_links(session, text, commit=commit)
    await engine.dispose()
    print(json.dumps(summary, indent=2))
    for n, message in problems[:100]:
        print(f"row {n}: {message}")
    if not commit:
        print("check only: nothing recorded. Run again with --commit to record the valid rows.")
    return 0


async def sync_roles() -> None:
    """Add built-in roles and permissions introduced since this database was set up (e.g. the
    HR officer role and staff and appraisal permissions, ADR-024, ADR-025)."""
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        created = await iam.seed_builtin_roles(session)
    await engine.dispose()
    print(f"built-in roles up to date ({created} new)")


async def backfill_addresses(tenant_code: str) -> int:
    """Give institutions registered before the gazetteer (ADR-022) their PREMISES address."""
    from sqlalchemy import select

    from syntegra.institutions.models import Institution
    from syntegra.mdm.gazetteer import addresses_of, link_institution_premises

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    done = 0
    async with sm() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code)
        if tenant is None:
            raise SystemExit(f"{tenant_code} not found")
        with use_context(
            RequestContext(
                tenant.id, tenant.root_scope_node_id, None, system=True, purpose="backfill"
            )
        ):
            for inst in (await session.execute(select(Institution))).scalars().all():
                if not await addresses_of(session, institution_id=inst.id):
                    await link_institution_premises(session, inst)
                    done += 1
    await engine.dispose()
    print(f"linked premises addresses for {done} institutions")
    return 0


async def email_events(once: bool) -> None:
    """Apply SES bounce, complaint and delivery events from the SQS queue (ADR-018)."""
    import boto3

    from syntegra.platform.email_feedback import poll_once

    settings = get_settings()
    if not settings.ses_events_queue_url:
        raise SystemExit("set SYNTEGRA_SES_EVENTS_QUEUE_URL to the SES events queue")
    sqs = boto3.client("sqs", region_name=settings.ses_region or settings.residency_region)
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    while True:
        handled, failed = await poll_once(
            sm, sqs, settings.ses_events_queue_url, wait_seconds=1 if once else 20
        )
        if handled or failed or once:
            print(f"applied {handled}, failed {failed}")
        if once:
            break
    await engine.dispose()


async def email_unsuppress(address: str) -> None:
    from syntegra.platform.email_feedback import unsuppress

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        found = await unsuppress(session, address)
    await engine.dispose()
    print("address allowed again" if found else "address was not suppressed")


async def relay(once: bool) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    publisher = InMemoryPublisher()  # MSK publisher is wired in integration/ (Phase 0 open item)
    while True:
        n = await relay_once(sm, publisher)
        print(f"published {n}")
        if once:
            break
        await asyncio.sleep(0.5 if n else 2)
    await engine.dispose()


async def verify_audit(day: date) -> int:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    failures: dict[str, list[ChainBreak]] = {}
    async with sm() as session:
        for tenant_id in await chains_for_day(session, day):
            count, breaks = await verify_day(session, tenant_id, day)
            print(f"{tenant_id} {day}: {count} events, {'INTACT' if not breaks else 'BROKEN'}")
            if breaks:
                failures[str(tenant_id)] = breaks
    await engine.dispose()
    return 1 if failures else 0


async def configure_sso(tenant_code: str, providers_json: str) -> list[str]:
    """Set an organisation's identity providers from a JSON list (ADR-016)."""
    from syntegra.iam import sso

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        found = await sso.set_identity_providers(session, tenant_code, json.loads(providers_json))
    await engine.dispose()
    missing = [
        p.client_secret_ref
        for p in found
        if p.client_secret_ref and p.client_secret_ref not in settings.oidc_client_secrets
    ]
    if missing:
        print("note: add these to SYNTEGRA_OIDC_CLIENT_SECRETS: " + ", ".join(missing))
    print(f"register this redirect URI with each provider: {settings.redirect_uri}")
    return [p.key for p in found]


async def reset_mfa(tenant_code: str, login: str, reason: str) -> None:
    """Lost phone: remove the user's authenticator app and recovery codes (audited)."""
    from syntegra.iam import sso

    settings = get_settings()
    engine = make_engine(settings.database_url)
    sm = make_sessionmaker(engine)
    async with sm() as session, session.begin():
        tenant = await governance.tenant_by_code(session, tenant_code)
        user = await iam.user_by_login(session, tenant.id, login) if tenant else None
        if user is None:
            raise SystemExit(f"{login} not found in {tenant_code}")
        await sso.reset_mfa(session, user_id=user.id, reason=reason)
    await engine.dispose()
    print(f"MFA reset for {login}: they will set up a new authenticator at their next sign-in")


def main() -> None:
    p = argparse.ArgumentParser(prog="syntegra")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    b = sub.add_parser("bootstrap")
    b.add_argument("--admin", required=True)
    b.add_argument("--code", default="SYNTEGRA")
    b.add_argument("--name", default="Syntegra programme")
    b.add_argument("--region", default=get_settings().residency_region)
    st = sub.add_parser("seed-structure", help="build a state or country from its structure file")
    st.add_argument("structure", help="a structure file, or a bundled name such as ng-abia")
    st.add_argument("--platform-code", default="SYNTEGRA")
    st.add_argument("--admin", help="login for a jurisdiction administrator (state officer role)")
    a = sub.add_parser(
        "seed-abia", aliases=["seed-asubeb"], help="shortcut for: seed-structure ng-abia"
    )
    a.add_argument("--platform-code", default="SYNTEGRA")
    a.add_argument("--admin", help="login for an Abia State administrator (state officer role)")
    ar = sub.add_parser(
        "seed-army", help="the Nigerian Army: education bodies, formations, schools and classes"
    )
    ar.add_argument("--platform-code", default="SYNTEGRA")
    ar.add_argument("--admin", help="login for an Army education administrator (STA role)")
    ar.add_argument(
        "--operations",
        action="store_true",
        help="also staff and enrol the Depot school with demonstration data (not in prod)",
    )
    imp = sub.add_parser(
        "import-institutions",
        aliases=["import-schools"],
        help="preview or register a CSV list of institutions for one body",
    )
    imp.add_argument("csv_path")
    imp.add_argument("--tenant-code", default="NG-AB")
    imp.add_argument("--board-code", default="ASUBEB")
    imp.add_argument(
        "--commit", action="store_true", help="register the valid rows (default: preview only)"
    )
    pl = sub.add_parser("pilot-load", help="register the pilot institutions (confidential file)")
    pl.add_argument("csv_path")
    pl.add_argument("--tenant-code", default="NG-AB")
    pd = sub.add_parser(
        "pilot-demo", help="register the pilot institutions and add demonstration data"
    )
    pd.add_argument("csv_path")
    pd.add_argument("--tenant-code", default="NG-AB")
    pd.add_argument("--learners", type=int, default=2500)
    pd.add_argument(
        "--only-new",
        action="store_true",
        help="fill only institutions that have no learners yet (added to the file since)",
    )
    pa = sub.add_parser(
        "pilot-activity",
        help="demonstration registers, staff sign-ins and test scores for recent school days",
    )
    pa.add_argument("csv_path")
    pa.add_argument("--tenant-code", default="NG-AB")
    pa.add_argument("--days", type=int, default=10)
    dp = sub.add_parser(
        "demo-providers",
        help="demonstration private providers and schools, labelled DEMO (ADR-054)",
    )
    dp.add_argument("--tenant-code", default="NG-AB")
    dp.add_argument("--learners", type=int, default=30, help="per school")
    dp.add_argument("--days", type=int, default=None, help="days of registers and tests")
    dad = sub.add_parser(
        "demo-admissions",
        help="demonstration enquiries, events and applications for the demonstration schools",
    )
    dad.add_argument("--tenant-code", default="NG-AB")
    dad.add_argument("--enquiries", type=int, default=60, help="per school")
    sub.add_parser(
        "photo-renewals",
        help="remind about passport photos due for renewal or expired (run daily)",
    )
    sub.add_parser(
        "attendance-followup",
        help="open follow-ups for absences with no reason, at every school (run daily)",
    )
    da = sub.add_parser(
        "demo-attendance",
        help="add the missing demonstration registers for recent school days, in every tenant",
    )
    da.add_argument("--days", type=int, default=30)
    dl = sub.add_parser(
        "demo-logins",
        help="demonstration sign-ins: works, inspector, school head, education administrator",
    )
    dl.add_argument("--tenant-code", default="NG-AB")
    dl.add_argument("--domain", default="abia.example")
    dtc = sub.add_parser(
        "demo-teaching",
        help="demonstration primary and secondary teachers and a lecturer, with assignments",
    )
    dtc.add_argument("--tenant-code", default="NG-AB")
    dtc.add_argument("--domain", default="abia.example")
    df = sub.add_parser(
        "demo-finance",
        help="demonstration finances for a school: fees billed and paid, spending, reconciliation",
    )
    df.add_argument("--tenant-code", default="NG-AB")
    df.add_argument("--institution", help="the school's name (default: the head's school)")
    df.add_argument("--bursar", default="bursar@abia.example")
    df.add_argument("--head", default="head@abia.example")
    df.add_argument(
        "--government-levies",
        action="store_true",
        help="set PTA, development and examination levies where the State charges no tuition",
    )
    rs = sub.add_parser(
        "reissue-settings", help="certificate reissue fee and statutory notice emails (ADR-058)"
    )
    rs.add_argument("--tenant-code", required=True)
    rs.add_argument("--fee-naira", type=int, required=True)
    rs.add_argument("--notify", action="append", default=[], help="a statutory body's email")
    em = sub.add_parser("send-email", help="deliver queued email (dev: printed)")
    em.add_argument("--once", action="store_true")
    nt = sub.add_parser("notify", help="send broadcasts, notifications and texts; scan uploads")
    nt.add_argument("--once", action="store_true")
    db = sub.add_parser("daybook", help="issue repeating Daybook tasks when they fall due")
    db.add_argument("--once", action="store_true")
    cr = sub.add_parser(
        "compliance", help="measure every class against its curriculum and keep the snapshot"
    )
    cr.add_argument("--tenant", action="append", default=[], help="e.g. NG-AB (default: all)")
    cr.add_argument("--on", help="the day to measure, YYYY-MM-DD (default: today)")
    rw = sub.add_parser("records-worker", help="OCR, search indexing and integrity sweeps")
    rw.add_argument("--once", action="store_true")
    rw.add_argument(
        "--sweep-every", type=int, default=3600, help="seconds between integrity sweeps (0: none)"
    )
    ri = sub.add_parser("records-reindex", help="rebuild a tenant's search index")
    ri.add_argument("--tenant-code", required=True)
    et = sub.add_parser("email-test", help="send one test message through the configured sender")
    et.add_argument("--to", required=True)
    sub.add_parser("curriculum-catalogue", help="the curriculum catalogue's coverage (ADR-059)")
    ct = sub.add_parser("curriculum-template", help="a topic template (CSV) for a framework")
    ct.add_argument("framework")
    ct.add_argument("--year", action="append", default=[], help="only this year (repeatable)")
    ct.add_argument("--programme", help="a university programme code")
    ct.add_argument("--out", required=True)
    ci = sub.add_parser("curriculum-import", help="load topics from a filled-in template")
    ci.add_argument("--tenant-code", required=True)
    ci.add_argument("--version-id", required=True)
    ci.add_argument("--source", required=True, help="the catalogue source id")
    ci.add_argument("--file", required=True)
    ci.add_argument("--permission-ref", help="required unless the source is public")
    cl = sub.add_parser("curriculum-clear", help="clear a tenant for restricted content")
    cl.add_argument("--tenant-code", required=True)
    cl.add_argument("--source", action="append", default=[], help="a restricted source id")
    sc = sub.add_parser("seed-curriculum", help="load the national school curriculum")
    sc.add_argument("--tenant", required=True, help="e.g. NG-AB")
    sb = sub.add_parser("seed-bodies", help="add or update external education bodies")
    sb.add_argument("catalogues", nargs="*", default=["ng", "international", "africa"])
    il = sub.add_parser(
        "import-body-links", help="exam centre numbers, JAMB codes, accreditations from a CSV"
    )
    il.add_argument("csv_path")
    il.add_argument("--tenant-code", default="NG-AB")
    il.add_argument("--board-code", default="ASUBEB")
    il.add_argument("--commit", action="store_true")
    sub.add_parser("sync-roles", help="add new built-in roles and permissions")
    bf = sub.add_parser("backfill-addresses", help="premises addresses for existing institutions")
    bf.add_argument("--tenant-code", default="NG-AB")
    ev = sub.add_parser("email-events", help="apply SES bounce/complaint/delivery events")
    ev.add_argument("--once", action="store_true")
    us = sub.add_parser("email-unsuppress", help="allow a suppressed email address again")
    us.add_argument("--address", required=True)
    r = sub.add_parser("relay")
    r.add_argument("--once", action="store_true")
    sso_p = sub.add_parser("configure-sso", help="set an organisation's identity providers")
    sso_p.add_argument("tenant_code", help="e.g. NG-AB (schools beneath it inherit)")
    sso_p.add_argument("providers_json", help="path to a JSON list of identity providers")
    rm = sub.add_parser("reset-mfa", help="lost phone: user sets up a new authenticator")
    rm.add_argument("--tenant-code", required=True)
    rm.add_argument("--login", required=True)
    rm.add_argument("--reason", required=True)
    v = sub.add_parser("verify-audit")
    v.add_argument("--day", type=date.fromisoformat, default=date.today())
    args = p.parse_args()
    if args.cmd == "init-db":
        asyncio.run(init_db())
    elif args.cmd == "bootstrap":
        print(
            json.dumps(
                asyncio.run(bootstrap(args.admin, args.code, args.name, args.region)), indent=2
            )
        )
    elif args.cmd == "seed-structure":
        out = asyncio.run(seed_structure(args.structure, args.platform_code, args.admin))
        print(json.dumps(out, indent=2))
    elif args.cmd in ("seed-abia", "seed-asubeb"):
        out = asyncio.run(seed_structure("ng-abia", args.platform_code, args.admin))
        print(json.dumps(out, indent=2))
    elif args.cmd == "seed-army":
        print(
            json.dumps(
                asyncio.run(seed_army(args.platform_code, args.admin, args.operations)), indent=2
            )
        )
    elif args.cmd in ("import-institutions", "import-schools"):
        csv_file = Path(args.csv_path)
        text = csv_file.read_text(encoding="utf-8-sig")
        raise SystemExit(
            asyncio.run(
                import_schools(text, csv_file.name, args.tenant_code, args.board_code, args.commit)
            )
        )
    elif args.cmd in ("pilot-load", "pilot-demo", "pilot-activity"):
        from syntegra.core.errors import DomainError

        learners = args.learners if args.cmd == "pilot-demo" else None
        days = args.days if args.cmd == "pilot-activity" else None
        pilot_text = Path(args.csv_path).read_text(encoding="utf-8-sig")
        try:
            only_new = args.cmd == "pilot-demo" and args.only_new
            raise SystemExit(
                asyncio.run(pilot(pilot_text, args.tenant_code, learners, days, only_new))
            )
        except DomainError as exc:
            raise SystemExit(
                f"{exc}\n" + "\n".join((getattr(exc, "next_action", "") or "").split(" | "))
            ) from None
    elif args.cmd == "demo-providers":
        raise SystemExit(asyncio.run(demo_providers(args.tenant_code, args.learners, args.days)))
    elif args.cmd == "demo-admissions":
        raise SystemExit(asyncio.run(demo_admissions(args.tenant_code, args.enquiries)))
    elif args.cmd == "photo-renewals":
        raise SystemExit(asyncio.run(photo_renewals()))
    elif args.cmd == "attendance-followup":
        raise SystemExit(asyncio.run(attendance_followup()))
    elif args.cmd == "demo-attendance":
        raise SystemExit(asyncio.run(demo_attendance(args.days)))
    elif args.cmd == "demo-teaching":
        raise SystemExit(asyncio.run(demo_teaching(args.tenant_code, args.domain)))
    elif args.cmd == "demo-finance":
        raise SystemExit(
            asyncio.run(
                demo_finance(
                    args.tenant_code,
                    args.institution,
                    args.bursar,
                    args.head,
                    args.government_levies,
                )
            )
        )
    elif args.cmd == "demo-logins":
        raise SystemExit(asyncio.run(demo_logins(args.tenant_code, args.domain)))
    elif args.cmd == "reissue-settings":
        raise SystemExit(
            asyncio.run(reissue_settings(args.tenant_code, args.fee_naira, args.notify))
        )
    elif args.cmd == "send-email":
        asyncio.run(send_email(args.once))
    elif args.cmd == "notify":
        asyncio.run(notify(args.once))
    elif args.cmd == "daybook":
        asyncio.run(daybook(args.once))
    elif args.cmd == "compliance":
        print(json.dumps(asyncio.run(compliance_run(args.tenant, args.on)), indent=2))
    elif args.cmd == "records-worker":
        asyncio.run(records_worker(args.once, args.sweep_every))
    elif args.cmd == "records-reindex":
        asyncio.run(records_reindex(args.tenant_code))
    elif args.cmd == "email-test":
        asyncio.run(email_test(args.to))
    elif args.cmd == "curriculum-catalogue":
        raise SystemExit(curriculum_catalogue())
    elif args.cmd == "curriculum-template":
        raise SystemExit(curriculum_template(args.framework, args.year, args.programme, args.out))
    elif args.cmd == "curriculum-import":
        raise SystemExit(
            asyncio.run(
                curriculum_import(
                    args.tenant_code,
                    args.version_id,
                    args.source,
                    Path(args.file).read_bytes(),
                    Path(args.file).name,
                    args.permission_ref,
                )
            )
        )
    elif args.cmd == "curriculum-clear":
        raise SystemExit(asyncio.run(curriculum_clear(args.tenant_code, args.source)))
    elif args.cmd == "seed-curriculum":
        print(json.dumps({"curriculum_version_id": asyncio.run(seed_curriculum(args.tenant))}))
    elif args.cmd == "seed-bodies":
        print(json.dumps(asyncio.run(seed_bodies(args.catalogues)), indent=2))
    elif args.cmd == "import-body-links":
        links_text = Path(args.csv_path).read_text(encoding="utf-8-sig")
        raise SystemExit(
            asyncio.run(
                import_body_links(links_text, args.tenant_code, args.board_code, args.commit)
            )
        )
    elif args.cmd == "sync-roles":
        asyncio.run(sync_roles())
    elif args.cmd == "backfill-addresses":
        raise SystemExit(asyncio.run(backfill_addresses(args.tenant_code)))
    elif args.cmd == "email-events":
        asyncio.run(email_events(args.once))
    elif args.cmd == "email-unsuppress":
        asyncio.run(email_unsuppress(args.address))
    elif args.cmd == "relay":
        asyncio.run(relay(args.once))
    elif args.cmd == "configure-sso":
        keys = asyncio.run(
            configure_sso(args.tenant_code, Path(args.providers_json).read_text(encoding="utf-8"))
        )
        print("identity providers: " + ", ".join(keys))
    elif args.cmd == "reset-mfa":
        asyncio.run(reset_mfa(args.tenant_code, args.login, args.reason))
    elif args.cmd == "verify-audit":
        raise SystemExit(asyncio.run(verify_audit(args.day)))


if __name__ == "__main__":
    main()
