"""Army education (ADR-049): the Nigerian Army as a service tenant, its schools' military
profiles, the Command Schools curriculum and a nursery and primary school's classes."""

import dataclasses
import json
from datetime import date
from types import SimpleNamespace

import pytest

from syntegra.academic import api as acad
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import NotFound, ValidationFailed
from syntegra.defence import api as defence
from syntegra.defence.domain import NURSERY_AND_PRIMARY, SCHOOL_TYPES, SECONDARY, state_name
from syntegra.governance import api as governance
from syntegra.governance.structure import load_structure
from syntegra.iam import api as iam
from syntegra.institutions import api as inst

DEPOT = "Depot Nigerian Army Nursery and Primary School"


async def _army(sm, world):
    a = SimpleNamespace()
    async with sm() as s, s.begin():
        a.tenant, a.bodies, _ = await governance.apply_structure(
            s,
            load_structure("ng-army"),
            platform_scope_id=world.global_root,
            residency_region="af-south-1",
        )
        a.estate = await defence.load_estate(s, a.tenant.id, a.bodies)
    a.root = a.tenant.root_scope_node_id
    return a


def _as(a, scope):
    return use_context(RequestContext(a.tenant.id, scope, None, system=True))


async def test_the_army_estate_is_registered_with_its_classes(sm, world):
    a = await _army(sm, world)
    assert a.tenant.name == "Nigerian Army" and set(a.bodies) == {
        "NAEC",
        "DCSS",
        "TRADOC",
        "MOD-ESD",
    }
    assert "curriculum adopted" in a.estate and DEPOT in a.estate
    assert f"{DEPOT}: 19 classes opened" in a.estate
    async with sm() as s, s.begin():
        again = await defence.load_estate(s, a.tenant.id, a.bodies)
        assert again == []  # nothing is duplicated
        with _as(a, a.root):
            rules = await inst.address_rules(s)
            assert rules.state is None and rules.country == "Nigeria"  # a service, not a place
            o = await defence.overview(s)
    assert o.service == "Nigerian Army" and o.classes == 19 * 3 + 12 * 2 and o.learners == 0
    assert len(o.schools) == 143 and len(a.estate) == 143 + 6  # with the curriculum and classes
    assert o.by_type == {
        "NAPS": 2, "NACOE": 1, "NAU": 1, "ACAD": 5, "CSS": 13, "CSSS": 18, "CSTS": 1,
        "CDSS": 27, "CCS": 20, "ACS": 7, "NAOWA": 17, "VOC": 1, "NMS": 1, "NATI": 1,
        "MED": 2, "TRG": 26,
    }  # fmt: skip
    # every command secondary school on the Directorate's roll: 31 boarding and 24 day
    assert sum(o.by_type[k] for k in ("CSS", "CSSS", "CSTS", "NMS", "CDSS")) == 60
    assert o.by_verification == {"confirmed": 89, "to_confirm": 54}
    assert o.by_state["Kaduna"] == 18 and o.by_state["Osun"] == 3 and len(o.by_state) == 32
    bodies = {b.code: b for b in o.bodies}
    assert {c: b.schools for c, b in bodies.items()} == {
        "NAEC": 3,
        "DCSS": 107,
        "TRADOC": 28,
        "MOD-ESD": 5,
    }
    assert len(bodies["DCSS"].formations) == 10 and bodies["TRADOC"].formations == []
    second = next(f for f in bodies["DCSS"].formations if f.name == "2 Division")
    assert second.schools == 1 and second.by_type == {"NAPS": 1}
    nursing = next(x for x in o.schools if x.name == "Nigerian Army College of Nursing, Yaba")
    assert nursing.body == "TRADOC" and nursing.verification == "confirmed"
    assert nursing.formation == "Training and Doctrine Command" and nursing.sources
    medical = next(x for x in o.schools if x.name == "Nigerian Army School of Medical Sciences")
    assert medical.verification == "to_confirm" and "to confirm" in medical.verification_note
    assert medical.school_type_name == "Army medical, nursing or health school"
    depot = next(x for x in o.schools if x.name == DEPOT)
    assert depot.verification == "confirmed" and depot.sources == []
    assert depot.formation == "2 Division" and depot.barracks == "Depot Nigerian Army, Osogbo"
    assert depot.address == "Oke Baale Street, Osogbo, Osun State 230211, Nigeria"
    assert depot.levels == ["ECCDE", "Primary"] and depot.classes == 19
    assert depot.school_type_name == "Nigerian Army Nursery and Primary School"
    nacoe = next(x for x in o.schools if x.school_type == "NACOE")
    assert nacoe.formation == "Nigerian Army Education Corps" and nacoe.body == "NAEC"
    ndc = next(x for x in o.schools if x.name == "National Defence College")
    assert ndc.address.endswith("Abuja Municipal LGA, Federal Capital Territory, Nigeria")
    async with sm() as s, s.begin():
        with _as(a, a.bodies["DCSS"]):
            sessions = await acad.sessions(s)
            classes = await acad.classes(s, depot.institution_id, session_id=sessions[0].id)
    names = [c.name for c in classes]
    assert names[:4] == ["Creche A", "Nursery 1A", "Nursery 2A", "Kindergarten 1A"]
    assert names[4:] == [f"Primary {i}{arm}" for i in range(1, 6) for arm in "ABC"]
    assert {c.curriculum_version_id for c in classes} != {None}  # the Army curriculum


async def test_registering_a_school_checks_what_it_is_and_where(sm, world):
    a = await _army(sm, world)
    good = defence.SchoolIn(
        name="Command Children School Ede",
        school_type="CCS",
        formation="2 Division",
        lga="Ede North",
        state="osun state",
        address_line1="Ede Barracks",
        town="Ede",
    )
    async with sm() as s, s.begin():
        with _as(a, a.bodies["DCSS"]):
            bad = [
                (dataclasses.replace(good, school_type="XYZ"), "school type must be one of"),
                (dataclasses.replace(good, school_type="NACOE"), "registered by NAEC"),
                (dataclasses.replace(good, state="Lagosia"), "not a state of Nigeria"),
                (dataclasses.replace(good, provider="navy"), "provider must be one of"),
                (dataclasses.replace(good, verification="maybe"), "verification must be one of"),
                (dataclasses.replace(good, levels=["sss"]), "does not offer SSS"),
                (dataclasses.replace(good, levels=["sixth_form"]), "unknown level"),
                (dataclasses.replace(good, formation="99 Division"), "not a formation of DCSS"),
                (dataclasses.replace(good, name="  "), "name"),
            ]
            for data, message in bad:
                with pytest.raises(ValidationFailed, match=message):
                    await defence.register_school(s, data)
            v = await defence.register_school(
                s,
                dataclasses.replace(
                    good,
                    levels=["eccde", "primary"],
                    verification="to_confirm",
                    verification_note="  Seen on the barracks notice board.  ",
                    sources=["https://example.org/ede", " "],
                ),
            )
            assert v.state == "Osun" and v.lga == "Ede North" and v.classes == 0
            assert v.levels == ["ECCDE", "Primary"]
            assert v.verification == "to_confirm" and v.sources == ["https://example.org/ede"]
            assert v.verification_note == "Seen on the barracks notice board."
            with pytest.raises(NotFound, match="Army school not found"):
                await defence.school(s, a.bodies["DCSS"])
            with pytest.raises(ValidationFailed, match="plan must be one of"):
                await defence.open_classes(s, v.institution_id, v.institution_id, "boarding_house")
            with pytest.raises(NotFound, match="unit not found"):
                await inst.register_under(s, {}, parent_scope_id=a.bodies["NAEC"])
            with pytest.raises(NotFound, match="unit not found"):
                school = await inst.get_institution(s, v.institution_id)
                await inst.register_under(s, {}, parent_scope_id=school.scope_node_id)

    async with sm() as s, s.begin():
        with _as(a, a.bodies["NAEC"]):
            centre = await defence.register_school(
                s,
                defence.SchoolIn(
                    name="Army Education Centre Sobi",
                    school_type="AEC",
                    formation=None,
                    lga="Ilorin East",
                    state="FCT",
                    address_line1="Sobi Barracks",
                    town="Ilorin",
                    barracks="  ",
                ),
            )
            assert centre.state == "Federal Capital Territory" and centre.barracks is None
            assert centre.levels == ["Adult and non-formal"]


def test_school_types_states_and_the_class_plan():
    assert state_name("Abuja") == "Federal Capital Territory"
    assert state_name("Akwa-Ibom State") == "Akwa Ibom" and state_name("Wakanda") is None
    assert SCHOOL_TYPES["CDSS"].body == "DCSS" and SCHOOL_TYPES["ACAD"].body == "MOD-ESD"
    assert SCHOOL_TYPES["TRG"].body == SCHOOL_TYPES["MED"].body == "TRADOC"
    assert [line.year_code for line in SECONDARY] == [
        "JSS1",
        "JSS2",
        "JSS3",
        "SSS1",
        "SSS2",
        "SSS3",
    ]
    arms = {line.year_code: line.arms for line in NURSERY_AND_PRIMARY}
    assert arms["CR"] == ("A",) and arms["P5"] == ("A", "B", "C") and "P6" not in arms
    doc = json.loads(defence.ESTATE.read_text(encoding="utf-8"))
    depot = next(x for x in doc["schools"] if x["name"] == DEPOT)
    assert depot["postcode"] == "230211" and depot["address_line1"] == "Oke Baale Street"
    names = [x["name"] for x in doc["schools"]]
    assert len(names) == len(set(names))  # renamed schools are not registered twice
    assert all(x["verification"] in ("confirmed", "to_confirm") for x in doc["schools"])
    assert all(x["sources"] for x in doc["schools"] if x["name"] != DEPOT)


async def test_http(client, sm, world):
    a = await _army(sm, world)
    async with sm() as s, s.begin():
        with _as(a, a.root):
            u = await iam.create_user(
                s, tenant_id=a.tenant.id, login="dcss@army.example", display_name="DCSS"
            )
            await iam.grant_role(s, user_id=u.id, role_code="STA", scope_node_id=a.root)
            await iam.grant_role(s, user_id=u.id, role_code="HEAD", scope_node_id=a.bodies["DCSS"])

    r = await client.post(
        "/v1/auth/dev-login", json={"tenant_code": a.tenant.code, "login": "dcss@army.example"}
    )
    h = {"Authorization": f"Bearer {r.json()['access_token']}", "X-Scope-Node-Id": str(a.root)}
    r = await client.get("/v1/defence/reference", headers=h)
    assert r.status_code == 200, r.text
    assert len(r.json()["school_types"]) == len(SCHOOL_TYPES)
    assert len(r.json()["plans"]["nursery_and_primary"]) == 9
    r = await client.get("/v1/defence/overview", headers=h)
    assert r.json()["classes"] == 81, r.text
    depot = next(x for x in r.json()["schools"] if x["name"] == DEPOT)
    r = await client.get(f"/v1/defence/schools/{depot['institution_id']}", headers=h)
    assert r.json()["state"] == "Osun"
    dcss = {**h, "X-Scope-Node-Id": str(a.bodies["DCSS"])}
    r = await client.post(
        "/v1/defence/schools",
        json={
            "name": "Command Day Secondary School Ede",
            "school_type": "CDSS",
            "formation": "2 Division",
            "lga": "Ede North",
            "state": "Osun",
            "address_line1": "Ede Barracks",
            "town": "Ede",
        },
        headers=dcss,
    )
    assert r.status_code == 201 and r.json()["levels"] == ["JSS", "SSS"], r.text
    async with sm() as s, s.begin():
        with _as(a, a.bodies["DCSS"]):
            sess = (await acad.sessions(s))[0]

    r = await client.post(
        f"/v1/defence/schools/{depot['institution_id']}/classes",
        json={"session_id": str(sess.id)},
        headers=dcss,
    )
    assert r.status_code == 200 and r.json()["opened"] == [], r.text
    assert len(r.json()["already_open"]) == 19


async def test_primary_five_ends_primary_and_pupils_go_on_to_jss1(sm, world):
    """In Army and Command Schools there is no Primary 6: Primary 5 pupils go on to JSS 1, in the
    same school where it has a junior secondary section, otherwise at a secondary school."""
    from syntegra.learners import api as lrn
    from tests.integration.test_learners import S2, pupil
    from tests.integration.test_staff import CRYPTO

    a = await _army(sm, world)
    async with sm() as s, s.begin():
        with _as(a, a.root):
            assert (await acad.last_primary_year(s, a.root, None)).code == "P5"
            assert (await acad.last_primary_year(s, a.root, "2026/2027")).code == "P5"
            # Before the Command Schools curriculum is adopted, primary ends at Primary 6.
            assert (await acad.last_primary_year(s, a.root, "2025/2026")).code == "P6"
            assert (await acad.promotion_year(s, a.root, "P4", "2026/2027")).code == "P5"
            assert (await acad.promotion_year(s, a.root, "P5", "2026/2027")).code == "JSS1"
            assert await acad.promotion_year(s, a.root, "JSS3", "2026/2027") is None
            s1 = (await acad.sessions(s))[0]
            s2 = await acad.create_session(s, acad.SessionIn("2027/2028", list(S2)))
        with _as(a, a.bodies["DCSS"]):
            ccs = await defence.register_school(
                s,
                defence.SchoolIn(
                    name="Command Children School Ede",
                    school_type="CCS",  # nursery, primary and a junior secondary section
                    formation="2 Division",
                    lga="Ede North",
                    state="Osun",
                    address_line1="Ede Barracks",
                    town="Ede",
                ),
            )
            depot = next(x for x in await defence.schools(s) if x.name == DEPOT)
            scopes = {
                i: (await inst.get_institution(s, i)).scope_node_id
                for i in (ccs.institution_id, depot.institution_id)
            }
        for school, scope in scopes.items():
            with _as(a, scope):
                p5 = await acad.create_class(s, school, acad.ClassIn(s1.id, "P5", "D"))
                await lrn.register_direct(
                    s,
                    CRYPTO,
                    school,
                    pupil(born=date(2016, 3, 1)),
                    lrn.EnrolIn(s1.id, "P5", class_id=p5.id),
                )
                p4 = await acad.create_class(s, school, acad.ClassIn(s2.id, "P4", "D"))
                if school == depot.institution_id:  # nursery and primary only
                    with pytest.raises(ValidationFailed, match="ends primary education here"):
                        await lrn.promote(s, p5.id, p4.id)
                    continue
                with pytest.raises(ValidationFailed, match="into a JSS 1 class"):
                    await lrn.promote(s, p5.id, p4.id)
                jss1 = await acad.create_class(s, school, acad.ClassIn(s2.id, "JSS1", "A"))
                r = await lrn.promote(s, p5.id, jss1.id)
                assert (r.promoted, r.to_class) == (1, "JSS 1A")


async def test_the_depot_school_is_staffed_enrolled_and_running(sm, world, client):
    """Every school module needs people: staff with their roles, class and subject teachers,
    learners with guardians, parents, fee rules, a file plan and the fortnight's activity."""
    from syntegra.billing import api as billing
    from syntegra.defence import operations as ops
    from tests.integration.test_staff import CRYPTO

    a = await _army(sm, world)
    doc = json.loads(ops.OPERATIONS.read_text(encoding="utf-8"))
    doc["learners_per_class"] = {"CR": 1, "N1": 1, "N2": 1, "KG": 1, "P": 2}
    async with sm() as s, s.begin():
        with _as(a, a.root):  # a tight weekly limit, so a second specialist is needed
            await governance.set_config(
                s, scope_node_id=a.root, key="academic.max_periods_per_week", value=24
            )
        out = await ops.load_operations(s, CRYPTO, a.tenant.id, a.bodies, doc=doc, activity_days=2)
    assert out.school == DEPOT and not out.skipped
    assert len(out.officers) == 11 and "certificates@army.example" in out.officers
    assert out.qualifications == ["CS-PSLC", "CS-JSC", "DRILL", "GREEN"]
    assert len(out.accounts) == 9 and "head.depot@army.example" in out.accounts
    assert out.learners == 4 + 15 * 2 and len(out.parents) == 3
    assert out.fee_rules == 5 and out.file_series > 0 and out.registers > 0
    # 8 leaders, 19 class teachers, and at least one specialist for each of nine subjects.
    assert out.staff >= 8 + 19 + 9
    async with sm() as s, s.begin():
        again = await ops.load_operations(s, CRYPTO, a.tenant.id, a.bodies, doc=doc)
        assert again.skipped  # a school with learners is left as it is
        assert again.officers == [] and again.qualifications == []  # officers kept
        # Without a certificate authority, there are no qualifications to set.
        bare = ops.OperationsSummary(DEPOT)
        await ops.load_authorities(
            s, a.tenant.id, a.bodies, {"authorities": doc["authorities"][:1]}, bare
        )
        assert bare.officers == [] and bare.qualifications == []
        with _as(a, a.bodies["DCSS"]):
            rules = [r for r in await billing.rules(s) if r.status == "published"]
            assert {r.charge_code for r in rules} == {
                "TUITION",
                "PTA",
                "DEVELOPMENT_LEVY",
                "BOOKS",
            }
            depot = next(x for x in await defence.schools(s) if x.name == DEPOT)
            sess = (await acad.sessions(s))[0]
            classes = await acad.classes(s, depot.institution_id, session_id=sess.id)
            assert all(c.class_teacher_name for c in classes)
            for c in classes:
                for o in await acad.class_offerings(s, c.id):
                    assert o.teachers, f"{c.name} {o.subject.code} has no teacher"
        assert depot.learners == out.learners

    # The head teacher signs in at the school and sees its classes.
    r = await client.post(
        "/v1/auth/dev-login",
        json={"tenant_code": a.tenant.code, "login": "head.depot@army.example"},
    )
    me = r.json()
    h = {"Authorization": f"Bearer {me['access_token']}"}
    r = await client.get("/v1/me", headers=h)
    assert [g["role"] for g in r.json()["grants"]] == ["HEAD"]
    r = await client.get(f"/v1/institutions/{depot.institution_id}/classes", headers=h)
    assert len(r.json()["items"]) == 19

    # A second Command School under the Directorate: the fee rules are already there, its
    # only leader is its head, and there is no activity yet.
    async with sm() as s, s.begin():
        with _as(a, a.bodies["DCSS"]):
            ede = await defence.register_school(
                s,
                defence.SchoolIn(
                    name="Command Children School Ede",
                    school_type="CCS",
                    formation="2 Division",
                    lga="Ede North",
                    state="Osun",
                    address_line1="Ede Barracks",
                    town="Ede",
                ),
            )
            ede_scope = (await inst.get_institution(s, ede.institution_id)).scope_node_id
        with _as(a, ede_scope):
            await defence.open_classes(s, ede.institution_id, sess.id, "nursery_and_primary")
        second = await ops.load_operations(
            s,
            CRYPTO,
            a.tenant.id,
            a.bodies,
            doc={
                **doc,
                "school": "Command Children School Ede",
                "admission_prefix": "CCSE",
                "leadership": [{**doc["leadership"][0], "login": "head.ede@army.example"}],
                "class_teacher_login": {},
                "parents": 0,
            },
            activity_days=0,
        )
    assert second.fee_rules == 0 and second.registers == 0 and second.learners == 34

    # Primary education ends at Primary 5 here (ADR-049): the leaving certificate closes it.
    from syntegra.certificates import api as certificates

    async with sm() as s, s.begin():
        officer = await iam.user_by_login(s, a.tenant.id, "certificates@army.example")
        with use_context(RequestContext(a.tenant.id, a.root, officer.id)):
            q = next(x for x in await certificates.qualifications(s) if x.code == "CS-PSLC")
            assert q.year_code == "P5"
            with pytest.raises(ValidationFailed, match="closes Primary 5, JSS 3 or SSS 3"):
                await certificates.create_qualification(
                    s,
                    certificates.QualificationIn(
                        "CS-P6", "Primary 6 certificate", "certificate", "P6", "Not here."
                    ),
                )
    assert second.accounts == ["head.ede@army.example"]

    with pytest.raises(NotFound, match="not registered"):
        async with sm() as s, s.begin():
            await ops.load_operations(
                s, CRYPTO, a.tenant.id, a.bodies, doc={**doc, "school": "Nowhere School"}
            )
