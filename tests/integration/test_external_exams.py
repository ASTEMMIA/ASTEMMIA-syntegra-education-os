"""External examinations: series, candidate entries and results (ADR-036)."""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.assessment import external as ext
from syntegra.assessment.models import ExamResultImport
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.institutions import bodies as eb
from syntegra.institutions.body_rules import load_catalogue
from syntegra.learners import api as lrn
from syntegra.learners.models import SubjectRegistration
from syntegra.notifications.models import Notification
from syntegra.platform.exam_exchange import DevExchange, NoExchange
from tests.integration.test_learners import _setup, _user, pupil
from tests.integration.test_staff import CRYPTO, as_

WASSCE = [
    "ENGL",
    "MTH",
    "BIO",
    "CHE",
    "PHY",
    "ECO",
    "CIV",
    "CMP",
]
CLOSE = date(2027, 2, 26)


def subj(*codes):
    return [ext.SubjectIn(c) for c in codes]


async def _secondary(sm, world, *, kids=3):
    """The comprehensive secondary school with an SSS3 class and an SSS2 class, its head, and
    WAEC's exam-centre number for it."""
    a = await _setup(sm, world)
    a.sec_scope = a.sec.scope_node_id
    async with sm() as s, s.begin():
        await eb.seed_catalogue(s, load_catalogue("international"))
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        a.sec_head = await _user(s, a, "head@comprehensive.example", "HEAD", a.sec_scope)
    async with sm() as s, s.begin(), as_(a):
        await eb.link_institution(
            s,
            a.sec.id,
            body_code="WAEC",
            link_type="exam_centre",
            exam_code="WASSCE-SC",
            reference="4123456",
        )
    async with sm() as s, s.begin(), as_(a, a.sec_head, a.sec_scope):
        a.ss3 = await acad.create_class(s, a.sec.id, acad.ClassIn(a.s1.id, "SSS3", "A"))
        a.ss2 = await acad.create_class(s, a.sec.id, acad.ClassIn(a.s1.id, "SSS2", "A"))
        a.kids, enrolments = [], []
        names = [("Amaka", "Obi"), ("Bayo", "Adeyemi"), ("Chinedu", "Okafor"), ("Dami", "Bello")]
        for i, (given, family) in enumerate(names[:kids]):
            e = await lrn.register_direct(
                s,
                CRYPTO,
                a.sec.id,
                pupil(
                    given,
                    family,
                    born=date(2009, 3, 1 + i),
                    guardian_name=f"Parent {family}",
                    guardian_phone=f"0803777000{i}",
                ),
                lrn.EnrolIn(a.s1.id, "SSS3", class_id=a.ss3.id, starts_on=date(2026, 9, 14)),
            )
            a.kids.append(e.learner_id)
            enrolments.append(e.id)
        await teach_all(s, a, a.ss3.id, enrolments)
        e = await lrn.register_direct(
            s,
            CRYPTO,
            a.sec.id,
            pupil("Ebuka", "Nwosu", born=date(2010, 6, 1)),
            lrn.EnrolIn(a.s1.id, "SSS2", class_id=a.ss2.id, starts_on=date(2026, 9, 14)),
        )
        a.younger = e.learner_id
        # Amaka's mother has an account, to be told when the results are in.
        parent = (await lrn.get_learner(s, a.kids[0])).guardians[0].person_id
        account = await lrn.give_guardian_account(
            s, a.kids[0], parent, "mum.obi@example.com", sign_in_url="x"
        )
        a.mum = account.user_id
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        e = await lrn.register_direct(
            s,
            CRYPTO,
            a.aba.id,
            pupil("Femi", "Ojo"),
            lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4a.id, starts_on=date(2026, 9, 14)),
        )
        a.elsewhere = e.learner_id  # at the primary school
    return a


async def teach_all(s, a, class_id, enrolment_ids):
    """Every school subject is taught to the class, and its learners take every elective
    (ADR-037: exam entries are checked against what was taught)."""
    have = {o.subject.id for o in await acad.class_offerings(s, class_id)}
    for x in await acad.subjects(s, a.sec.id):
        if x.id not in have:
            await acad.add_class_subject(s, class_id, x.id, kind="elective")
    for o in await acad.class_offerings(s, class_id):
        if o.kind != "core":
            for eid in enrolment_ids:
                s.add(
                    SubjectRegistration(
                        tenant_id=a.tenant.id,
                        scope_node_id=a.sec_scope,
                        enrolment_id=eid,
                        offering_id=o.id,
                    )
                )
    await s.flush()


def at_sec(a):
    return as_(a, a.sec_head, a.sec_scope)


async def test_what_an_institution_can_hold(sm, world):
    a = await _secondary(sm, world)
    async with sm() as s, at_sec(a):
        opts = {(o.body_code, o.exam_code): o for o in await ext.options(s, a.sec.id)}
        # The centre examination it is linked for, with its centre number...
        wassce = opts[("WAEC", "WASSCE-SC")]
        assert (wassce.centre_number, wassce.entry, wassce.grading) == (
            "4123456",
            "centre",
            "nine_point",
        )
        assert wassce.required_subjects == ["ENGL", "MTH"] and wassce.years == ["SSS3"]
        assert "F9" in wassce.grades and not wassce.scored
        # ...not NECO's, for which it is not a centre...
        assert ("NECO", "SSCE-INT") not in opts
        # ...and examinations candidates enter themselves, at its levels, from every catalogue.
        assert {("JAMB", "UTME"), ("IELTS", "IELTS-AC"), ("COLLEGE-BOARD", "SAT")} <= set(opts)
        assert opts[("JAMB", "UTME")].scored and opts[("JAMB", "UTME")].centre_number is None
        assert ("NECO", "NCEE") not in opts  # a primary examination
    async with sm() as s, as_(a, a.head, a.school):
        primary = {(o.body_code, o.exam_code) for o in await ext.options(s, a.aba.id)}
        assert ("WAEC", "WASSCE-SC") not in primary and ("JAMB", "UTME") not in primary
        with pytest.raises(ValidationFailed, match="cannot hold a WAEC WASSCE-SC series"):
            await ext.create_series(
                s, ext.SeriesIn(a.aba.id, "WAEC", "WASSCE-SC", 2027, "May/June")
            )


async def test_series_and_entries(sm, world):
    a = await _secondary(sm, world)
    async with sm() as s, s.begin(), at_sec(a):
        for bad, match in (
            (ext.SeriesIn(a.sec.id, "WAEC", "WASSCE-SC", 2031, "May/June"), "between"),
            (ext.SeriesIn(a.sec.id, "WAEC", "WASSCE-SC", 2027, "x"), "name the sitting"),
            (
                ext.SeriesIn(a.sec.id, "WAEC", "WASSCE-SC", 2027, "May/June", date(2026, 1, 1)),
                "has passed",
            ),
            (ext.SeriesIn(a.sec.id, "NECO", "SSCE-INT", 2027, "June/July"), "exam centre"),
        ):
            with pytest.raises(ValidationFailed) as err:
                await ext.create_series(s, bad)
            assert match in str(err.value) + str(getattr(err.value, "next_action", ""))
        sv = await ext.create_series(
            s, ext.SeriesIn(a.sec.id, "waec", "wassce-sc", 2027, " May/June ", CLOSE, "Main")
        )
        assert (sv.centre_number, sv.sitting, sv.status, sv.exam_name) == (
            "4123456",
            "May/June",
            "open",
            "WASSCE for School Candidates",
        )
        with pytest.raises(Conflict, match="already a WAEC WASSCE-SC May/June 2027"):
            await ext.create_series(
                s, ext.SeriesIn(a.sec.id, "WAEC", "WASSCE-SC", 2027, "May/June")
            )
        with pytest.raises(Conflict, match="at least one candidate"):
            await ext.close_entries(s, sv.id)
        # Entries are checked against the examination.
        for subjects, match in (
            (subj("BIO", "CHE", "PHY", "ECO", "CIV", "CMP", "GEO"), "takes English Language"),
            (subj("ENGL", "MTH", "BIO", "CHE", "PHY", "ECO"), "at least 7"),
            (subj(*WASSCE, "XYZ"), "has no subject XYZ"),
            (subj(*WASSCE, "ENGL"), "listed twice"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await ext.enter_candidate(s, sv.id, a.kids[0], subjects)
        with pytest.raises(ValidationFailed, match="for learners in SSS3, not SSS2"):
            await ext.enter_candidate(s, sv.id, a.younger, subj(*WASSCE))
        with pytest.raises(ValidationFailed, match="not enrolled at this institution"):
            await ext.enter_candidate(s, sv.id, a.elsewhere, subj(*WASSCE))
        entries = [await ext.enter_candidate(s, sv.id, k, subj(*WASSCE)) for k in a.kids]
        assert [e.candidate_number for e in entries] == ["4123456001", "4123456002", "4123456003"]
        assert entries[0].subjects[0].name in {x["name"] for x in sv.subjects}
        assert entries[0].year_code == "SSS3" and entries[0].result_status == "pending"
        # Changing subjects keeps the candidate number.
        again = await ext.enter_candidate(s, sv.id, a.kids[0], subj(*WASSCE[:7], "GEO"))
        assert again.candidate_number == "4123456001"
        assert {x.code for x in again.subjects} == {*WASSCE[:7], "GEO"}
        out = await ext.withdraw_entry(s, entries[2].id)
        assert out.status == "withdrawn"
        detail = await ext.get_series(s, sv.id)
        assert (detail.series.entered, detail.series.withdrawn) == (2, 1)
        assert [e.status for e in detail.entries] == ["entered", "entered", "withdrawn"]
        csv_text = await ext.entries_csv(s, sv.id)
        lines = csv_text.splitlines()
        assert lines[0].startswith("centre_number,candidate_number,surname")
        assert lines[1].startswith("4123456,4123456001,Obi,Amaka,") and "GEO" in lines[1]
        assert len(lines) == 3  # the withdrawn candidate is not sent
        # Re-entering a withdrawn candidate brings them back with their number.
        back = await ext.enter_candidate(s, sv.id, a.kids[2], subj(*WASSCE))
        assert (back.status, back.candidate_number) == ("entered", "4123456003")
        closed = await ext.close_entries(s, sv.id)
        assert closed.status == "closed" and closed.closed_at is not None
        with pytest.raises(Conflict, match="already closed"):
            await ext.close_entries(s, sv.id)
        with pytest.raises(Conflict, match="entries for this series are closed"):
            await ext.enter_candidate(s, sv.id, a.kids[0], subj(*WASSCE))
        with pytest.raises(Conflict, match="ask the body to withdraw"):
            await ext.withdraw_entry(s, entries[0].id)
        with pytest.raises(NotFound):
            await ext.withdraw_entry(s, a.younger)
        listed = await ext.list_series(s, institution_id=a.sec.id, year=2027)
        assert [x.id for x in listed] == [sv.id] and await ext.list_series(s, year=2026) == []


async def _closed_wassce(sm, a):
    async with sm() as s, s.begin(), at_sec(a):
        sv = await ext.create_series(
            s, ext.SeriesIn(a.sec.id, "WAEC", "WASSCE-SC", 2027, "May/June")
        )
        for k in a.kids:
            await ext.enter_candidate(s, sv.id, k, subj(*WASSCE))
        with pytest.raises(Conflict, match="close the entries"):
            await ext.import_results(s, sv.id, "candidate_number,subject,grade\nx,y,z\n")
        await ext.close_entries(s, sv.id)
    return sv


GOOD = """candidate_number,subject,grade,score,status
4123456001,ENGL,B3,,
4123456001,General Mathematics,C4,,
4123456001,BIO,A1,,
4123456001,CHE,C6,,
4123456001,PHY,D7,,
4123456001,ECO,B2,,
4123456001,CIV,A1,,
4123456001,CMP,F9,,
4123456002,ENGL,C5,,
4123456002,MTH,E8,,
4123456002,BIO,C6,,
4123456003,ENGL,,,withheld
"""


async def test_results_file(sm, world):
    a = await _secondary(sm, world)
    sv = await _closed_wassce(sm, a)
    async with sm() as s, s.begin(), at_sec(a):
        bad = (
            "candidate_number,subject,grade,score,status\n"
            "4123456001,ENGL,C7,,\n"  # not a WASSCE grade
            "9999999999,ENGL,A1,,\n"  # no such candidate
            "4123456001,GEO,A1,,\n"  # not entered for it
            "4123456002,MTH,A1,abc,\n"  # not a score
            "4123456002,MTH,A1,,maybe\n"  # no such status
        )
        with pytest.raises(ValidationFailed, match="nothing was imported") as err:
            await ext.import_results(s, sv.id, bad)
        assert "not a score" in str(err.value) and "status is released" in str(err.value)
        bad = bad.replace(",abc,", ",,").replace(",maybe", ",")
        with pytest.raises(ValidationFailed) as err:
            await ext.import_results(s, sv.id, bad)
        text = str(err.value)
        assert "'C7' is not a nine-point grade" in text
        assert "no candidate 9999999999" in text and "not entered for GEO" in text
        for broken, match in (
            ("", "empty"),
            ("candidate_number,grade\n1,A1\n", "missing subject"),
            ("candidate_number,subject,grade\n\n", "no rows"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await ext.import_results(s, sv.id, broken)
        imp = await ext.import_results(s, sv.id, "﻿" + GOOD)
        assert (imp.source, imp.rows, imp.released, imp.withheld, imp.changed) == (
            "file",
            12,
            2,
            1,
            0,
        )
    async with sm() as s, s.begin(), at_sec(a):
        detail = await ext.get_series(s, sv.id)
        assert detail.series.status == "results"
        assert (detail.series.released, detail.series.withheld) == (2, 1)
        by = {e.candidate_number: e for e in detail.entries}
        amaka = by["4123456001"]
        assert amaka.result_status == "released"
        assert amaka.summary == (
            "6 credits and 7 passes in 8 subjects; credits in English Language and "
            "General Mathematics"
        )
        assert {x.code: x.standing for x in amaka.subjects}["PHY"] == "pass"
        bayo = by["4123456002"]
        assert bayo.summary.endswith("no credit in General Mathematics")
        assert [x.grade for x in bayo.subjects if x.code == "CHE"] == [None]  # not yet in
        assert by["4123456003"].result_status == "withheld"
        assert all(x.grade is None for x in by["4123456003"].subjects)
        assert [i.released for i in detail.imports] == [2]
        # A corrected file: one grade changed, the withheld candidate released.
        fixed = GOOD.replace("4123456002,MTH,E8", "4123456002,MTH,C6").replace(
            "4123456003,ENGL,,,withheld", "4123456003,ENGL,A1,,"
        )
        imp = await ext.import_results(s, sv.id, fixed)
        assert (imp.released, imp.withheld, imp.changed) == (3, 0, 1)
    async with sm() as s, s.begin(), at_sec(a):
        rows = (await s.execute(select(ExamResultImport))).scalars().all()
        assert len(rows) == 2 and all(r.sha256 and r.by_user == a.sec_head for r in rows)
        titles = (
            (await s.execute(select(Notification.title).where(Notification.user_id == a.mum)))
            .scalars()
            .all()
        )
        assert titles == ["WASSCE for School Candidates 2027 results"]  # told once
        mine = await ext.learner_results(s, a.kids[0])
        assert [(m.body_code, m.year, m.result_status) for m in mine] == [
            ("WAEC", 2027, "released")
        ]
        assert mine[0].summary.startswith("6 credits") and mine[0].institution_name


async def test_individual_examinations_and_the_exchange(sm, world):
    a = await _secondary(sm, world, kids=2)
    async with sm() as s, s.begin(), at_sec(a):
        utme = await ext.create_series(s, ext.SeriesIn(a.sec.id, "JAMB", "UTME", 2027, "Main"))
        assert (utme.entry, utme.centre_number, utme.scored) == ("individual", None, True)
        with pytest.raises(ValidationFailed, match="candidate's number"):
            await ext.enter_candidate(s, utme.id, a.kids[0], subj("ENGL", "MTH", "PHY", "CHE"))
        with pytest.raises(ValidationFailed, match="needs at least 4"):
            await ext.enter_candidate(
                s, utme.id, a.kids[0], subj("ENGL", "MTH"), candidate_number="2027 1234 AB"
            )
        one = await ext.enter_candidate(
            s,
            utme.id,
            a.kids[0],
            subj("ENGL", "MTH", "PHY", "CHE"),
            candidate_number="2027 1234 ab",
        )
        assert one.candidate_number == "20271234AB"
        with pytest.raises(Conflict, match="already used"):
            await ext.enter_candidate(
                s,
                utme.id,
                a.kids[1],
                subj("ENGL", "BIO", "PHY", "CHE"),
                candidate_number="20271234AB",
            )
        await ext.enter_candidate(
            s, utme.id, a.kids[1], subj("ENGL", "BIO", "PHY", "CHE"), candidate_number="20275678CD"
        )
        with pytest.raises(Conflict, match="close the entries"):
            await ext.fetch_results(s, DevExchange(), utme.id)
        await ext.close_entries(s, utme.id)
        with pytest.raises(Conflict, match="not connected") as err:
            await ext.fetch_results(s, NoExchange(), utme.id)
        assert "results file" in err.value.next_action
        imp = await ext.fetch_results(s, DevExchange(), utme.id)
        assert (imp.source, imp.rows, imp.released, imp.withheld) == ("exchange:dev", 8, 2, 0)
        detail = await ext.get_series(s, utme.id)
        for e in detail.entries:
            assert all(Decimal(50) <= x.score <= Decimal(100) for x in e.subjects)
            assert e.summary.startswith("Total ") and e.summary.endswith(" in 4 subjects")
            assert all(x.standing == "scored" for x in e.subjects)
        # The same results again change nothing.
        assert (await ext.fetch_results(s, DevExchange(), utme.id)).changed == 0
        # An examination without a subject list takes subjects by name.
        ielts = await ext.create_series(
            s, ext.SeriesIn(a.sec.id, "IELTS", "IELTS-GT", 2027, "March")
        )
        e = await ext.enter_candidate(
            s,
            ielts.id,
            a.kids[0],
            [ext.SubjectIn(name="Overall band")],
            candidate_number="NG123456",
        )
        assert [(x.code, x.name) for x in e.subjects] == [("OVERALL_BAND", "Overall band")]
        with pytest.raises(ValidationFailed, match="name each subject"):
            await ext.enter_candidate(
                s, ielts.id, a.kids[0], [ext.SubjectIn()], candidate_number="NG123456"
            )
        await ext.close_entries(s, ielts.id)
        with pytest.raises(ValidationFailed, match=r"steps of 0\.5"):
            await ext.import_results(
                s, ielts.id, "candidate_number,subject,score\nNG123456,Overall band,6.3\n"
            )
        imp = await ext.import_results(
            s, ielts.id, "candidate_number,subject,score\nNG123456,overall band,7.5\n"
        )
        assert imp.released == 1
        mine = await ext.learner_results(s, a.kids[0])
        assert [m.exam_name for m in mine] == [
            "IELTS General Training",
            "Unified Tertiary Matriculation Examination",
        ]
        assert mine[0].summary == "Total 7.5 in 1 subject"


async def test_a_centre_number_that_is_not_all_digits(sm, world):
    a = await _secondary(sm, world, kids=1)
    async with sm() as s, s.begin(), as_(a):
        await eb.link_institution(
            s,
            a.sec.id,
            body_code="CAMBRIDGE",
            link_type="exam_centre",
            exam_code="IGCSE",
            reference="NG456",
        )
    async with sm() as s, s.begin(), at_sec(a):
        sv = await ext.create_series(s, ext.SeriesIn(a.sec.id, "CAMBRIDGE", "IGCSE", 2027, "June"))
        e = await ext.enter_candidate(
            s,
            sv.id,
            a.kids[0],
            [ext.SubjectIn(name="Mathematics"), ext.SubjectIn("BIO", "Biology")],
        )
        assert e.candidate_number == "NG456/001"
        await ext.close_entries(s, sv.id)
        imp = await ext.import_results(
            s, sv.id, "candidate_number,subject,grade\nNG456/001,MATHEMATICS,A*\nNG456/001,BIO,C\n"
        )
        assert imp.released == 1
        [entry] = (await ext.get_series(s, sv.id)).entries
        assert entry.summary == "2 credits and 2 passes in 2 subjects"


def test_subject_names_match():
    assert ext.same_subject("MTH", "General Mathematics", "MTH", "Maths")
    assert ext.same_subject("MATH", "General Mathematics", "MTH", "Mathematics")
    assert ext.same_subject("ENGL", "English Language", "ENG", "English")
    assert ext.same_subject("CRS", "Christian Religious Studies", "CRK", "Christian Religious")
    assert not ext.same_subject("FMTH", "Further Mathematics", "MTH", "Mathematics")
    assert not ext.same_subject("GP", "General", "GS", "General Studies")


async def test_entries_follow_what_was_taught(sm, world):
    """A subject the school teaches is entered only if the learner was taught it here, unless
    the head gives the reason (ADR-037); the head sees those entries on the oversight."""
    from syntegra.academic.models import Offering, Subject
    from syntegra.curriculum import api as cur
    from syntegra.learners.models import Enrolment

    a = await _secondary(sm, world, kids=2)
    async with sm() as s, s.begin(), at_sec(a):
        enrol = (
            await s.execute(select(Enrolment.id).where(Enrolment.learner_id == a.kids[1]))
        ).scalar_one()
        bio = (
            await s.execute(
                select(Offering.id)
                .join(Subject, Subject.id == Offering.subject_id)
                .where(Offering.class_group_id == a.ss3.id, Subject.name == "Biology")
            )
        ).scalar_one()
        await s.execute(
            update(SubjectRegistration)
            .where(
                SubjectRegistration.enrolment_id == enrol,
                SubjectRegistration.offering_id == bio,
            )
            .values(status="dropped")
        )
    reason = "Took Biology at his previous school to SS2"
    async with sm() as s, s.begin(), at_sec(a):
        sv = await ext.create_series(
            s, ext.SeriesIn(a.sec.id, "WAEC", "WASSCE-SC", 2027, "May/June", CLOSE)
        )
        first = await ext.enter_candidate(s, sv.id, a.kids[0], subj(*WASSCE))
        assert {x.code: x.taught for x in first.subjects}["BIO"] is True
        with pytest.raises(ValidationFailed, match="was not taught Biology here"):
            await ext.enter_candidate(s, sv.id, a.kids[1], subj(*WASSCE))
        with_reason = [ext.SubjectIn(c, None, reason if c == "BIO" else None) for c in WASSCE]
        with pytest.raises(Forbidden, match="only the head"):
            await ext.enter_candidate(s, sv.id, a.kids[1], with_reason)
        short = [ext.SubjectIn(c, None, "SS2" if c == "BIO" else None) for c in WASSCE]
        with pytest.raises(ValidationFailed, match="at least 5"):
            await ext.enter_candidate(s, sv.id, a.kids[1], short, may_override=True)
        second = await ext.enter_candidate(s, sv.id, a.kids[1], with_reason, may_override=True)
        line = {x.code: x for x in second.subjects}["BIO"]
        assert (line.taught, line.untaught_reason) == (False, reason)
        # Entering it again keeps the reason, and who gave it.
        await ext.enter_candidate(s, sv.id, a.kids[1], with_reason, may_override=True)
        term = (await acad.get_session(s, a.s1.id)).parts[0]
        view = await cur.oversight(s, a.sec.id, term.id, date(2026, 11, 20))
        [u] = view.untaught_exams
        assert (u.subject, u.reason, u.by, u.exam) == (
            "Biology",
            reason,
            "head@comprehensive.example",
            "WASSCE-SC May/June 2027",
        )
        assert u.learner_name.startswith("Adeyemi")


async def test_http(client, sm, world):
    a = await _secondary(sm, world, kids=1)

    async def login(name):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.sec_scope),
        }

    head, mum = await login("head@comprehensive.example"), await login("mum.obi@example.com")
    r = await client.get(f"/v1/institutions/{a.sec.id}/exam-options", headers=head)
    assert r.status_code == 200 and any(o["exam_code"] == "WASSCE-SC" for o in r.json())
    assert (
        await client.get(f"/v1/institutions/{a.sec.id}/exam-options", headers=mum)
    ).status_code == 403
    body = {
        "institution_id": str(a.sec.id),
        "body_code": "WAEC",
        "exam_code": "WASSCE-SC",
        "year": 2027,
        "sitting": "May/June",
    }
    r = await client.post("/v1/exam-series", json=body, headers=head)
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert (await client.post("/v1/exam-series", json=body, headers=mum)).status_code == 403
    r = await client.get("/v1/exam-series", params={"institution_id": str(a.sec.id)}, headers=head)
    assert [x["id"] for x in r.json()] == [sid]
    entry = {"learner_id": str(a.kids[0]), "subjects": [{"code": c} for c in WASSCE]}
    # A reason for an untaught subject needs curriculum oversight; this one was taught anyway.
    entry["subjects"][2]["untaught_reason"] = "Taught elsewhere"
    r = await client.put(f"/v1/exam-series/{sid}/entries", json=entry, headers=head)
    assert r.status_code == 200 and r.json()["candidate_number"] == "4123456001"
    eid = r.json()["id"]
    r = await client.get(f"/v1/exam-series/{sid}/entries.csv", headers=head)
    assert r.headers["content-type"].startswith("text/csv") and "4123456001" in r.text
    assert (await client.post(f"/v1/exam-series/{sid}/close", headers=head)).status_code == 200
    r = await client.post(f"/v1/exam-entries/{eid}/withdraw", headers=head)
    assert r.status_code == 409
    r = await client.get("/v1/exam-results/template")
    assert r.text.startswith("candidate_number,subject,grade,score,status")
    r = await client.post(f"/v1/exam-series/{sid}/fetch-results", headers=head)
    assert r.status_code == 200 and r.json()["source"] == "exchange:dev"
    r = await client.post(
        f"/v1/exam-series/{sid}/results",
        json={"csv": "candidate_number,subject,grade\n4123456001,ENGL,A1\n"},
        headers=head,
    )
    assert r.status_code == 200 and r.json()["released"] == 1
    r = await client.get(f"/v1/exam-series/{sid}", headers=head)
    assert r.json()["entries"][0]["result_status"] == "released"
    r = await client.get(f"/v1/learners/{a.kids[0]}/external-exams", headers=mum)
    assert r.status_code == 200 and r.json()[0]["body_code"] == "WAEC"
    r = await client.get(f"/v1/learners/{a.younger}/external-exams", headers=mum)
    assert r.status_code == 404
    r = await client.post(f"/v1/exam-entries/{eid}/withdraw", headers=mum)
    assert r.status_code == 403
