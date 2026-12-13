"""Demonstration private providers and schools (ADR-054), so the monitoring dashboard shows
government and private schools side by side.

Everything here is made up and labelled: provider and school names start with "DEMO", the
addresses are at ``example.org`` (a domain reserved for examples), every person is marked
``source_system = "demo"`` as for the pilot's demonstration learners (ADR-031), and each
application's history says it is demonstration data. The schools go through the real workflow
(application, review, inspection, approval), so each has its own tenant and working record, and
their learners, teachers and registers live there. Refused in production by the CLI.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict
from syntegra.governance import api as governance
from syntegra.institutions import providers, registration
from syntegra.institutions.models import Institution, PrivateProvider
from syntegra.pilot import api as pilot
from syntegra.platform.crypto import FieldCrypto
from syntegra.platform.sequence import next_value

NOTE = "Demonstration data (ADR-054): not a real school."
DEMO_PROVIDERS: tuple[dict[str, object], ...] = (
    {
        "kind": "organisation",
        "name": "DEMO Bright Future Schools Ltd",
        "cac_number": "RC 7000001",
        "contact_name": "DEMO Adaeze Nwosu",
        "email": "demo.brightfuture@example.org",
        "phone": "+2348035550101",
        "schools": (
            {
                "name": "DEMO Bright Future Academy, Aba",
                "lga": "Aba North",
                "town": "Aba",
                "address_line1": "1 Demonstration Road",
            },
            {
                "name": "DEMO Bright Future Academy, Umuahia",
                "lga": "Umuahia North",
                "town": "Umuahia",
                "address_line1": "2 Demonstration Road",
            },
        ),
    },
    {
        "kind": "individual",
        "name": "DEMO Chinedu Okafor",
        "cac_number": None,
        "contact_name": "DEMO Chinedu Okafor",
        "email": "demo.okafor@example.org",
        "phone": "+2348035550102",
        "schools": (
            {
                "name": "DEMO Morning Star Nursery and Primary School",
                "lga": "Aba South",
                "town": "Aba",
                "address_line1": "3 Demonstration Road",
            },
        ),
    },
)


@dataclass
class DemoProviders:
    providers: list[str] = field(default_factory=list)
    schools: list[str] = field(default_factory=list)
    learners: int = 0
    registers: int = 0


async def load_demo_providers(
    session: AsyncSession,
    crypto: FieldCrypto,
    state_tenant_id: uuid.UUID,
    *,
    learners_per_school: int = 30,
    activity_days: int | None = None,
    public_base_url: str = "https://example.org",
) -> DemoProviders:
    out = DemoProviders()
    state = await governance.get_tenant(session, state_tenant_id)
    root = state.root_scope_node_id
    with use_context(RequestContext(state.id, root, None, system=True, purpose="demo-providers")):
        known = (
            await session.execute(
                select(PrivateProvider.id).where(
                    PrivateProvider.email == str(DEMO_PROVIDERS[0]["email"])
                )
            )
        ).first()
        if known:
            raise Conflict("the demonstration providers are already loaded in this state")
    for spec in DEMO_PROVIDERS:
        with use_context(
            RequestContext(state.id, root, None, system=True, purpose="demo-providers")
        ):
            seq = await next_value(session, state.id, "private_provider")
            p = PrivateProvider(
                reference=f"PPR-DEMO-{seq:04d}",
                kind=str(spec["kind"]),
                name=str(spec["name"]),
                cac_number=spec["cac_number"] and str(spec["cac_number"]),
                contact_name=str(spec["contact_name"]),
                email=str(spec["email"]),
                phone=str(spec["phone"]),
                status="pending",
                source_system="demo",
            )
            session.add(p)
            await session.flush()
            await providers.activate(session, p)
            out.providers.append(p.name)
            for school in spec["schools"]:  # type: ignore[attr-defined]
                form = {
                    "levels": "Nursery; Primary",
                    "postcode": "450001",
                    **school,
                }
                ref = await registration.submit_application(
                    session, form, public_base_url=public_base_url, provider=p
                )
                for step in ("under_review", "site_inspection", "approved"):
                    view = await registration.advance(session, ref, step, NOTE)
                assert view.institution_id is not None
                inst = (
                    await session.execute(
                        select(Institution).where(Institution.id == view.institution_id)
                    )
                ).scalar_one()
                out.schools.append(inst.name)
                await registration.ensure_operational(session, inst)
    # Learners, teachers and classes in each school's own tenant, as in the pilot demo.
    if learners_per_school:
        with use_context(
            RequestContext(state.id, root, None, system=True, purpose="demo-providers")
        ):
            schools = (
                (
                    await session.execute(
                        select(Institution).where(
                            Institution.ownership == "private",
                            Institution.name.like("DEMO %"),
                            Institution.operational_institution_id.is_not(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
        for inst in schools:
            own = await governance.get_tenant(session, inst.own_tenant_id)  # type: ignore[arg-type]
            assert inst.operational_institution_id is not None
            demo_school = pilot.PilotInstitution(
                id=inst.operational_institution_id,
                name=inst.name,
                board="PRIVATE",
                board_scope_id=own.root_scope_node_id,
                scope_node_id=own.root_scope_node_id,
                lga=inst.location,
                created=True,
            )
            made = await pilot.load_demo(
                session, crypto, own.id, [demo_school], learners_total=learners_per_school
            )
            out.learners += made.learners
            if activity_days:
                act = await pilot.load_activity(session, own.id, [demo_school], days=activity_days)
                out.registers += act.registers
    return out
