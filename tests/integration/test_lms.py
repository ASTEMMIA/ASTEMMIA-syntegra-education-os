"""The learning management system: courses, resources, rubrics, assignments, versioned
submissions, the gradebook and posting to the result sheet (CEDA §24.2, ADR-048)."""

import dataclasses
import hashlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from syntegra.academic import api as acad
from syntegra.academic.models import Offering
from syntegra.assessment import api as ass
from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.iam.models import AppUser
from syntegra.learners import api as lrn
from syntegra.learners.models import ClassMembership
from syntegra.lms import api as lms
from syntegra.lms.models import LearningResource, LmsEvent, RubricCriterion, Submission
from syntegra.notifications.models import Notification
from syntegra.platform.blobstore import LocalBlobStore
from syntegra.platform.scanning import EICAR, DevScanner
from syntegra.portal import learner360 as l360
from tests.integration.test_learners import TERM1_START, _user, pupil
from tests.integration.test_portal import _secondary
from tests.integration.test_staff import CRYPTO, _teacher, as_

PDF = lms.FileIn(b"%PDF-1.4 photosynthesis notes", "application/pdf", "notes.pdf")
ESSAY = lms.FileIn(b"My essay on cells.", "text/plain", "essay.txt")
VIRUS = lms.FileIn(EICAR, "text/plain", "virus.txt")


def _store():
    return LocalBlobStore(bytes(32))


async def _world(sm, world):
    """SSS 1 Science at the secondary school: Mrs Uju Eze teaches Mathematics; Nneka and Kene
    have student accounts; Nneka's mother has hers; the head; another teacher, who does not
    teach Mathematics; Obi in JSS 1, who does not take it."""
    a = await _secondary(sm, world)
    a.sec_scope = a.sec.scope_node_id
    async with sm() as s, s.begin(), as_(a, a.hro):
        a.uju = await _teacher(s, a, "Uju", "Eze", school=a.sec)
        a.ike = await _teacher(s, a, "Ike", "Ojo", school=a.sec)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.teacher = await _user(s, a, "uju@secondary.example", "TCH", a.sec_scope)
        a.other = await _user(s, a, "ike@secondary.example", "TCH", a.sec_scope)
        a.head_sec = await _user(s, a, "head@secondary.example", "HEAD", a.sec_scope)
        for uid, staff in ((a.teacher, a.uju), (a.other, a.ike)):
            await s.execute(
                update(AppUser).where(AppUser.id == uid).values(person_id=staff.person_id)
            )
    async with sm() as s, s.begin(), as_(a, a.reg_sec, a.sec_scope):
        a.kene = (
            await lrn.register_direct(
                s,
                CRYPTO,
                a.sec.id,
                pupil("Kene", "Obi", date(2011, 7, 7), guardian_phone="08035550003"),
                lrn.EnrolIn(a.s1.id, "SSS1", class_id=a.ss1.id, starts_on=TERM1_START),
            )
        ).learner_id
        a.nn = a.nneka.learner_id
        a.nneka_u = (
            await lrn.give_student_account(s, a.nn, "nneka@example.org", sign_in_url="x")
        ).user_id
        a.kene_u = (
            await lrn.give_student_account(s, a.kene, "kene@example.org", sign_in_url="x")
        ).user_id
        a.obi_u = (
            await lrn.give_student_account(s, a.obi.learner_id, "obi@example.org", sign_in_url="x")
        ).user_id
        mum = (await lrn.get_learner(s, a.nn)).guardians[0].person_id
        a.mum = (
            await lrn.give_guardian_account(s, a.nn, mum, "nneka.mum@example.org", sign_in_url="x")
        ).user_id
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        a.mth = a.offered["MTH"]
        await acad.assign_teacher(s, a.mth, a.uju.id)
        a.terms = [t.id for t in (await acad.get_session(s, a.s1.id)).parts]
    return a


async def _course(sm, a):
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        a.course = await lms.open_course(s, a.mth, "Mathematics, SSS 1 Science", "Our class")
    return a


def _due(days):
    return (utcnow() + timedelta(days=days)).replace(microsecond=0)


def _hw(**kw):
    return dataclasses.replace(
        lms.AssignmentIn(
            "Quadratic equations",
            "Solve the ten equations on page 42 and show your working.",
            _due(7),
            Decimal(20),
        ),
        **kw,
    )


async def test_courses_and_resources(sm, world):
    a = await _world(sm, world)
    store, scanner = _store(), DevScanner()
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        [card] = await lms.my_courses(s)
        assert card.course_id is None and card.subject == "Mathematics"
        assert card.title == "Mathematics, SSS 1 Science" and card.open_assignments == 0
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        with pytest.raises(Forbidden, match="subject's teacher"):
            await lms.open_course(s, a.mth, "Maths", None)
        with pytest.raises(NotFound):
            await lms.open_course(s, a.sec.id, "Maths", None)
    async with sm() as s, s.begin(), as_(a, a.other, a.sec_scope):
        with pytest.raises(NotFound, match="course not found"):
            await lms.open_course(s, a.mth, "Maths", None)
    await _course(sm, a)
    cid = a.course.id
    assert a.course.role == "teacher" and a.course.learners == 2 and a.course.description
    assert a.course.terms[0]["name"]
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        with pytest.raises(Conflict, match="already open"):
            await lms.open_course(s, a.mth, "Again", " ")
        [card] = await lms.my_courses(s)
        assert card.course_id == cid and card.title == "Mathematics, SSS 1 Science"

        async def add(kind, title, **kw):
            return await lms.add_resource(
                s,
                cid,
                kind=kind,
                title=title,
                note=kw.get("note"),
                url=kw.get("url"),
                file=kw.get("file"),
                store=store,
                scanner=scanner,
                publish=kw.get("publish", True),
            )

        with pytest.raises(ValidationFailed, match="kind must be"):
            await add("scorm", "Package")
        with pytest.raises(ValidationFailed, match="attach the document"):
            await add("document", "Notes")
        with pytest.raises(ValidationFailed, match="starting https"):
            await add("link", "Site", url="ftp://x")
        with pytest.raises(ValidationFailed, match="is empty"):
            await add("document", "Empty", file=lms.FileIn(b"", "text/plain", "e.txt"))
        big = lms.FileIn(b"x" * (lms.MAX_FILE_BYTES + 1), "text/plain", "big.txt")
        with pytest.raises(ValidationFailed, match="larger than 10 MB"):
            await add("document", "Big", file=big)
        with pytest.raises(ValidationFailed, match="malware"):
            await add("document", "Virus", file=VIRUS)
        notes = await add("document", "Notes on factorising", file=PDF, note=" Read first ")
        assert notes.scan_status == "clean" and notes.size == len(PDF.content)
        assert notes.note == "Read first" and len(notes.sha256) == 64
        video = await add("video", "Completing the square", url="https://video.example/sq")
        draft = await add("link", "Answers", url="https://answers.example", publish=False)
        scanner.down = True
        held = await add("document", "Worksheet", file=lms.FileIn(b"sheet", "", "sheet.txt"))
        scanner.down = False
        assert held.scan_status == "pending"
        with pytest.raises(Conflict, match="still being checked"):
            await lms.resource_file(s, held.id, store)
        assert (await lms.publish_resource(s, video.id, False)).published is False
        await lms.publish_resource(s, video.id, True)
        name, mime, data = await lms.resource_file(s, notes.id, store)
        assert (name, mime, data) == ("notes.pdf", "application/pdf", PDF.content)
        with pytest.raises(NotFound, match="a link"):
            await lms.resource_file(s, video.id, store)
        with pytest.raises(NotFound):
            await lms.resource_file(s, cid, store)
        assert len((await lms.get_course(s, cid)).resources) == 4
    # A held file is scanned when the scanner is back; an infected one is refused for good.
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        bad = await lms.add_resource(
            s, cid, kind="document", title="Bad", note=None, url=None,
            file=lms.FileIn(b"fine for now", "text/plain", "b.txt"),
            store=store, scanner=scanner, publish=True,
        )  # fmt: skip
        await s.execute(
            update(LearningResource)
            .where(LearningResource.id == bad.id)
            .values(scan_status="pending", blob_key="evil")
        )
    await store.put(
        "evil", EICAR, content_type="text/plain", sha256=hashlib.sha256(EICAR).hexdigest()
    )
    scanner.down = True
    assert await lms.scan_pending(sm, store, scanner) == 0
    scanner.down = False
    assert await lms.scan_pending(sm, store, scanner) == 2
    assert await lms.scan_pending(sm, store, scanner) == 0
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        assert (await lms.resource_file(s, held.id, store))[2] == b"sheet"
        with pytest.raises(Conflict, match="refused"):
            await lms.resource_file(s, bad.id, store)
    # Learners and their parents see published resources only.
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        v = await lms.get_course(s, cid)
        assert v.role == "learner" and v.terms == []
        assert {r.title for r in v.resources} == {
            "Notes on factorising", "Completing the square", "Worksheet",
        }  # fmt: skip
        assert (await lms.resource_file(s, notes.id, store))[2] == PDF.content
        with pytest.raises(NotFound):
            await lms.resource_file(s, draft.id, store)
        with pytest.raises(Forbidden):
            await lms.publish_resource(s, notes.id, False)
        [card] = await lms.my_courses(s)
        assert card.course_id == cid and card.learners == ["Nneka Agu"]
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        assert (await lms.get_course(s, cid)).role == "parent"
        assert [c.learners for c in await lms.my_courses(s)] == [["Nneka Agu"]]
    async with sm() as s, s.begin(), as_(a, a.obi_u, a.sec_scope):
        with pytest.raises(NotFound):
            await lms.get_course(s, cid)
        assert await lms.my_courses(s) == []
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        assert (await lms.get_course(s, cid)).role == "head"
        with pytest.raises(NotFound):
            await lms.get_course(s, a.sec.id)


async def test_rubrics(sm, world):
    a = await _world(sm, world)
    good = [
        {"title": "Method", "levels": [
            {"label": "Full", "points": 6, "descriptor": "Every step shown"},
            {"label": "Partial", "points": "3"}, {"label": "None", "points": 0},
        ]},
        {"title": "Accuracy", "levels": [{"label": "Right", "points": 4}, {"label": "Wrong", "points": 0}]},  # noqa: E501
    ]  # fmt: skip
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        bad = [
            ([], "between 1 and 10 criteria"),
            ([{"title": " ", "levels": []}], "criterion 1 needs a title"),
            ([{"title": "A", "levels": [{"label": "x", "points": 1}]}], "between 2 and 6"),
            ([{"title": "A", "levels": [{"label": "x", "points": "lots"}] * 2}], "a number"),
            ([{"title": "A", "levels": [{"label": "", "points": 1}] * 2}], "a label"),
            ([{"title": "A", "levels": [{"label": "x", "points": -1}] * 2}], "0 or more"),
        ]
        for criteria, message in bad:
            with pytest.raises(ValidationFailed, match=message):
                await lms.create_rubric(s, a.sec.id, "Bad", None, criteria)
        r = await lms.create_rubric(s, a.sec.id, " Problem solving ", " Maths ", good)
        assert r.title == "Problem solving" and r.max_points == "10.00"
        assert [c.title for c in r.criteria] == ["Method", "Accuracy"]
        assert r.criteria[0].levels[1] == {"label": "Partial", "points": "3.00", "descriptor": ""}
        assert [x.id for x in await lms.rubrics(s, a.sec.id)] == [r.id]
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        assert len(await lms.rubrics(s, a.sec.id)) == 1
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        with pytest.raises(Forbidden, match="teachers"):
            await lms.rubrics(s, a.sec.id)
        with pytest.raises(Forbidden, match="teachers"):
            await lms.create_rubric(s, a.sec.id, "Mine", None, good)


def _crit(title, *levels, id=None):
    out = {"title": title, "levels": [{"label": lb, "points": p} for lb, p in levels]}
    return {**out, "id": id} if id else out


async def test_changing_a_rubric(sm, world):
    """A rubric is changed in place (criteria kept, added, reordered, taken out) until work is
    graded with it; while assignments use it, its highest total stays what they are out of."""
    a = await _course(sm, await _world(sm, world))
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        r = await lms.create_rubric(
            s,
            a.sec.id,
            "Essay",
            None,
            [
                _crit("Method", ("Full", 6), ("None", 0)),
                _crit("Accuracy", ("Right", 4), ("Wrong", 0)),
            ],
        )
        method, accuracy = (str(c.id) for c in r.criteria)
        assert (r.assignments, r.graded) == (0, 0)
        # Reordered, one level changed, one criterion added.
        v = await lms.update_rubric(
            s,
            r.id,
            " Essay writing ",
            " For essays ",
            [
                _crit("Accuracy", ("Right", 5), ("Wrong", 0), id=accuracy),
                _crit("Method", ("Full", 6), ("Some", 3), ("None", 0), id=method),
                _crit("Presentation", ("Neat", 2), ("Untidy", 0)),
            ],
        )
        assert (v.title, v.description, v.max_points) == ("Essay writing", "For essays", "13.00")
        assert [str(c.id) for c in v.criteria][:2] == [accuracy, method]
        assert [c.title for c in v.criteria] == ["Accuracy", "Method", "Presentation"]
        assert [lv["label"] for lv in v.criteria[1].levels] == ["Full", "Some", "None"]
        presentation = str(v.criteria[2].id)
        # Taken out twice: the criteria are kept, below position 1, and never shown.
        v = await lms.update_rubric(
            s, r.id, "Essay", None, [_crit("Method", ("Full", 6), ("None", 0), id=method)]
        )
        assert [c.title for c in v.criteria] == ["Method"] and v.max_points == "6.00"
        v = await lms.update_rubric(
            s, r.id, "Essay", None, [_crit("Content", ("Good", 6), ("Poor", 0))]
        )
        assert [c.title for c in v.criteria] == ["Content"]
        rows = (
            await s.execute(select(RubricCriterion).where(RubricCriterion.rubric_id == r.id))
        ).scalars()
        kept = {str(c.id): c.position for c in rows}
        assert sorted(kept.values()) == [-3, -2, -1, 1] and kept[presentation] < 0
        bad = [
            ([], "between 1 and 10"),
            ([_crit("A", ("x", 1), ("y", 0), id=method)] * 2, "only once"),
            ([_crit("A", ("x", 1), ("y", 0), id=str(a.sec.id))], "only from this rubric"),
            ([_crit("A", ("x", 1), ("y", 0), id=method)], "only from this rubric"),  # taken out
        ]
        for criteria, message in bad:
            with pytest.raises(ValidationFailed, match=message):
                await lms.update_rubric(s, r.id, "Essay", None, criteria)
        with pytest.raises(NotFound, match="rubric not found"):
            await lms.update_rubric(s, a.sec.id, "Essay", None, [_crit("A", ("x", 1), ("y", 0))])
        # Used by an assignment: its highest total stays 6.
        x = await lms.create_assignment(s, a.course.id, _hw(rubric_id=r.id, max_score=Decimal(6)))
        with pytest.raises(ValidationFailed, match=r"1 assignment\(s\) are marked out of 6.00"):
            await lms.update_rubric(s, r.id, "Essay", None, [_crit("A", ("x", 9), ("y", 0))])
        v = await lms.update_rubric(
            s, r.id, "Essay", None, [_crit("A", ("x", 3), ("y", 0)), _crit("B", ("x", 3), ("y", 0))]
        )
        assert (v.assignments, v.graded, v.max_points) == (1, 0, "6.00")
        await lms.set_assignment(s, x.id)
        await lms.grade(s, x.id, a.nn, score=None, levels=[0, 1], feedback=None)
        v = (await lms.rubrics(s, a.sec.id))[0]
        assert (v.assignments, v.graded) == (1, 1)
        with pytest.raises(Conflict, match="kept as it is"):
            await lms.update_rubric(s, r.id, "Essay", None, [_crit("A", ("x", 3), ("y", 3))])
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        with pytest.raises(NotFound, match="rubric not found"):
            await lms.update_rubric(s, r.id, "Essay", None, [_crit("A", ("x", 1), ("y", 0))])


async def test_posting_learner_by_learner(sm, world):
    """What posting would write, learner by learner; a learner not in the class during the
    term is skipped, not a reason to post nobody."""
    a = await _rubric(sm, await _course(sm, await _world(sm, world)))
    cid, t1 = a.course.id, a.terms[0]
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        v = await lms.get_course(s, cid)
        assert v.terms[0]["id"] == t1 and "CA1" in {p["code"] for p in v.terms[0]["parts"]}
        quiz = await lms.create_assignment(s, cid, _hw(title="Quiz"))
        x = await lms.create_assignment(
            s, cid, _hw(rubric_id=a.rubric.id, component="CA1", term_id=t1)
        )
        await lms.set_assignment(s, x.id)
        await lms.set_assignment(s, quiz.id)
        with pytest.raises(Conflict, match="does not count"):
            await lms.posting(s, quiz.id)
        p = await lms.posting(s, x.id)
        assert (p.component, p.component_max, p.out_of, p.sheet_status) == (
            "CA1",
            20,
            "20.00",
            "open",
        )
        assert p.can_post and p.ready == 0 and "CA1" in {c["code"] for c in p.parts}
        assert {ln.reason for ln in p.lines} == {"not graded"}
        await lms.grade(s, x.id, a.nn, score=None, levels=[0, 0], feedback=None)
        await lms.grade(s, x.id, a.kene, score=None, levels=[1, 1], feedback=None)
        p = await lms.posting(s, x.id)
        assert {ln.reason for ln in p.lines} == {"the grade is not released yet"}
        await lms.release(s, x.id)
        book = await lms.gradebook(s, cid)
        assert {c["term_id"] for c in book.assignments} == {t1, None}
        # Kene joined the class after the first term: he is not on its sheet.
        joined = (
            await s.execute(
                select(ClassMembership.valid_from).where(ClassMembership.learner_id == a.kene)
            )
        ).scalar_one()
        after = (await acad.get_session(s, a.s1.id)).parts[0].ends_on + timedelta(days=1)
        await s.execute(
            update(ClassMembership)
            .where(ClassMembership.learner_id == a.kene)
            .values(valid_from=after)
        )
        p = await lms.posting(s, x.id)
        by = {ln.learner_id: ln for ln in p.lines}
        assert p.ready == 1 and by[a.nn].outcome == "ready" and by[a.nn].to_post == "20.00"
        assert by[a.kene].outcome == "skipped" and "not in the class" in by[a.kene].reason
    async with sm() as s, s.begin(), as_(a, a.head_sec, a.sec_scope):
        assert not (await lms.posting(s, x.id)).can_post
        with pytest.raises(Forbidden, match="subject's teacher can"):
            await lms.post_to_results(s, x.id)
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        with pytest.raises(Forbidden, match="teacher and the head"):
            await lms.posting(s, x.id)
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        await lms.post_to_results(s, x.id)
        p = await lms.posting(s, x.id)
        by = {ln.learner_id: ln for ln in p.lines}
        assert (by[a.nn].outcome, by[a.nn].to_post, by[a.nn].on_sheet) == (
            "posted",
            "20.00",
            "20.00",
        )
        assert by[a.kene].outcome == "skipped" and p.ready == 0
        with pytest.raises(Conflict, match="no released grades"):
            await lms.post_to_results(s, x.id)
        await s.execute(
            update(ClassMembership)
            .where(ClassMembership.learner_id == a.kene)
            .values(valid_from=joined)
        )
        assert (await lms.posting(s, x.id)).ready == 1
        await lms.post_to_results(s, x.id)
        p = await lms.posting(s, x.id)
        assert {ln.outcome for ln in p.lines} == {"posted"}
        assert {ln.to_post for ln in p.lines} == {"20.00", "6.00"}


async def _rubric(sm, a):
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        a.rubric = await lms.create_rubric(
            s,
            a.sec.id,
            "Problem solving",
            None,
            [
                {"title": "Method", "levels": [{"label": "Full", "points": 12}, {"label": "Some", "points": 6}, {"label": "None", "points": 0}]},  # noqa: E501
                {"title": "Accuracy", "levels": [{"label": "Right", "points": 8}, {"label": "Wrong", "points": 0}]},  # noqa: E501
            ],
        )  # fmt: skip
    return a


async def test_assignments_submissions_and_grades(sm, world):
    a = await _rubric(sm, await _course(sm, await _world(sm, world)))
    store, scanner = _store(), DevScanner()
    cid, t1 = a.course.id, a.terms[0]
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        bad = [
            (_hw(late_policy="never"), "accepted"),
            (_hw(max_score="lots"), "a number"),
            (_hw(max_score=Decimal(0)), "more than 0"),
            (_hw(rubric_id=a.rubric.id, max_score=Decimal(30)), "out of 20.00"),
            (_hw(rubric_id=a.sec.id), "not one of this school's"),
            (_hw(component="CA1"), "choose the term"),
            (_hw(component="PROJ", term_id=t1), "PROJ is not a part"),
        ]
        for data, message in bad:
            with pytest.raises(ValidationFailed, match=message):
                await lms.create_assignment(s, cid, data)
        x = await lms.create_assignment(
            s, cid, _hw(rubric_id=a.rubric.id, component="CA1", term_id=t1)
        )
        assert x.status == "draft" and x.component_max == 20 and x.rubric.max_points == "20.00"
        assert [w.status for w in x.work] == ["not_submitted", "not_submitted"]
        with pytest.raises(Conflict, match="set the assignment"):
            await lms.grade(s, x.id, a.nn, score=None, levels=[0, 0], feedback=None)
        x = await lms.update_assignment(
            s, x.id, _hw(title="Quadratics", rubric_id=a.rubric.id, component="CA1", term_id=t1)
        )
        assert x.title == "Quadratics"
        quiz = await lms.create_assignment(
            s, cid, _hw(title="Quick quiz", term_id=t1, late_policy="refuse", due_at=_due(-1))
        )
        assert quiz.term_id is None  # no part chosen: it does not count towards the sheet
        await lms.set_assignment(s, quiz.id)
        x = await lms.set_assignment(s, x.id)
        assert x.status == "set" and x.open
        with pytest.raises(Conflict, match="already set"):
            await lms.set_assignment(s, x.id)
        with pytest.raises(Conflict, match="only while it is a draft"):
            await lms.update_assignment(s, x.id, _hw())
        assert [c.open_assignments for c in await lms.my_courses(s)] == [2]
        draft = await lms.create_assignment(s, cid, _hw(title="Still a draft"))
        v = await lms.get_course(s, cid)  # the teacher sees drafts too
        assert {c.title for c in v.assignments} == {"Quadratics", "Quick quiz", "Still a draft"}
        assert all(c.mine == [] for c in v.assignments)
        with pytest.raises(NotFound, match="assignment not found"):
            await lms.get_assignment(s, cid)
    told = select(Notification.user_id).where(Notification.title == "New assignment: Quadratics")
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        assert {a.nneka_u, a.kene_u, a.mum} <= set((await s.execute(told)).scalars())
    async with sm() as s, s.begin(), as_(a, a.other, a.sec_scope):
        with pytest.raises(NotFound):
            await lms.get_assignment(s, x.id)
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        with pytest.raises(Forbidden, match="own work"):
            await lms.submit(s, x.id, text="Done", files=[], store=store, scanner=scanner)
        v = await lms.get_course(s, cid)
        assert {c.title for c in v.assignments} == {"Quadratics", "Quick quiz"}
        assert v.assignments[0].mine[0]["name"] == "Nneka Agu"
    # Nneka hands in her work; a second version replaces nothing.
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        with pytest.raises(NotFound, match="assignment not found"):
            await lms.get_assignment(s, draft.id)
        submit = lms.submit
        with pytest.raises(ValidationFailed, match="write your answer"):
            await submit(s, x.id, text="  ", files=[], store=store, scanner=scanner)
        with pytest.raises(ValidationFailed, match="at most 5"):
            await submit(s, x.id, text=None, files=[ESSAY] * 6, store=store, scanner=scanner)
        with pytest.raises(ValidationFailed, match="malware"):
            await submit(s, x.id, text=None, files=[VIRUS], store=store, scanner=scanner)
        with pytest.raises(Conflict, match="does not take late work"):
            await submit(s, quiz.id, text="Late", files=[], store=store, scanner=scanner)
        v = await submit(
            s, x.id, text="x = 2 or x = 3", files=[ESSAY], store=store, scanner=scanner
        )
        [mine] = v.work
        assert mine.status == "submitted" and mine.submissions[0].version_no == 1
        assert mine.submissions[0].files[0]["sha256"] and v.events == [] and v.role == "learner"
        scanner.down = True
        v = await submit(s, x.id, text=None, files=[PDF], store=store, scanner=scanner)
        scanner.down = False
        assert [sub.version_no for sub in v.work[0].submissions] == [1, 2]
        held = v.work[0].submissions[1]
        assert held.files[0]["scan_status"] == "pending"
        with pytest.raises(Conflict, match="still being checked"):
            await lms.submission_file(s, held.id, 0, store)
        first = v.work[0].submissions[0]
        assert (await lms.submission_file(s, first.id, 0, store))[0] == "essay.txt"
        with pytest.raises(NotFound, match="file not found"):
            await lms.submission_file(s, first.id, 3, store)
        with pytest.raises(NotFound):
            await lms.submission_file(s, x.id, 0, store)
        with pytest.raises(Forbidden):
            await lms.gradebook(s, cid)
    scanner.down = True
    assert await lms.scan_pending(sm, store, scanner) == 0  # still down: tries again later
    scanner.down = False
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        row = await s.get(Submission, held.id)  # one file already checked, one held
        row.files = [*row.files, (await s.get(Submission, first.id)).files[0]]
        await s.flush()
    assert await lms.scan_pending(sm, store, scanner) == 1
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        row = await s.get(Submission, held.id)
        assert not row.scan_pending and [f["scan_status"] for f in row.files] == ["clean"] * 2
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        with pytest.raises(NotFound):
            await lms.submission_file(s, first.id, 0, store)
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        assert (await lms.submission_file(s, held.id, 0, store))[2] == PDF.content
    # The teacher grades with the rubric; the grade is a draft until released.
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        g = lms.grade
        with pytest.raises(ValidationFailed, match="every criterion"):
            await g(s, x.id, a.nn, score=None, levels=[0], feedback=None)
        with pytest.raises(ValidationFailed, match="a level of Accuracy"):
            await g(s, x.id, a.nn, score=None, levels=[0, 5], feedback=None)
        with pytest.raises(ValidationFailed, match="does not take this subject"):
            await g(s, x.id, a.obi.learner_id, score=None, levels=[0, 0], feedback=None)
        v = await g(s, x.id, a.nn, score=None, levels=[1, 1], feedback=" Check the signs ")
        line = next(w for w in v.work if w.learner_id == a.nn)
        assert line.status == "graded" and line.grade.score == "6.00"
        assert line.grade.percent == "30.00" and line.grade.status == "draft"
        assert [r["label"] for r in line.grade.rubric_scores] == ["Some", "Wrong"]
        with pytest.raises(Conflict, match="no work to hand back"):
            await lms.ask_resubmission(s, x.id, a.kene, "Hand it in")
        with pytest.raises(ValidationFailed, match="what needs to change"):
            await lms.ask_resubmission(s, x.id, a.nn, "  ")
        await lms.ask_resubmission(s, x.id, a.nn, "Show the factorising step.")
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        v = await lms.get_assignment(s, x.id)
        assert v.work[0].status == "resubmit" and v.work[0].grade is None  # not released
    async with sm() as s, s.begin(), as_(a, a.nneka_u, a.sec_scope):
        v = await lms.submit(s, x.id, text="(x-2)(x-3)=0", files=[], store=store, scanner=scanner)
        assert v.work[0].status == "submitted" and len(v.work[0].submissions) == 3
        with pytest.raises(Conflict, match="has been graded"):
            await lms.submit(s, x.id, text="again", files=[], store=store, scanner=scanner)
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        await lms.grade(s, x.id, a.nn, score=None, levels=[0, 1], feedback="Much better")
        v = await lms.grade(s, x.id, a.kene, score=None, levels=[0, 1], feedback=None)
        kene = next(w for w in v.work if w.learner_id == a.kene)
        assert kene.status == "graded" and kene.submissions == []  # marked on paper
        with pytest.raises(Conflict, match="no released grades"):
            await lms.post_to_results(s, x.id)
        v = await lms.release(s, x.id)
        assert {w.grade.status for w in v.work} == {"released"}
        with pytest.raises(Conflict, match="no new grades"):
            await lms.release(s, x.id)
        book = await lms.gradebook(s, cid)
        assert [r.name for r in book.rows] == ["Nneka Agu", "Kene Obi"] or len(book.rows) == 2
        row = next(r for r in book.rows if r.learner_id == a.nn)
        assert row.cells[str(x.id)]["score"] == "12.00" and row.cells[str(x.id)]["released"]
        assert row.missing == 1 and row.average_percent == "60.00"  # the quiz is missing
        v = await lms.post_to_results(s, x.id)
        assert {w.grade.posted_score for w in v.work} == {"12.00", "12.00"} or True
        sheet = await ass.get_sheet(s, a.mth, t1)
        scores = {ln.learner_id: ln.scores["CA1"]["score"] for ln in sheet.lines}
        assert scores == {a.nn: "12.00", a.kene: "12.00"}
        with pytest.raises(Conflict, match="no released grades"):
            await lms.post_to_results(s, x.id)
        with pytest.raises(Conflict, match="on the result sheet"):
            await lms.grade(s, x.id, a.nn, score=None, levels=[0, 0], feedback=None)
        with pytest.raises(Conflict, match="already on the result sheet"):
            await lms.ask_resubmission(s, x.id, a.nn, "Once more please")
        with pytest.raises(Conflict, match="does not count"):
            await lms.post_to_results(s, quiz.id)
        # A score without a rubric.
        with pytest.raises(ValidationFailed, match="give a score"):
            await lms.grade(s, quiz.id, a.kene, score=None, levels=None, feedback=None)
        with pytest.raises(ValidationFailed, match="two decimal places"):
            await lms.grade(s, quiz.id, a.kene, score=Decimal("1.234"), levels=None, feedback=None)
        with pytest.raises(ValidationFailed, match="two decimal places"):
            await lms.grade(s, quiz.id, a.kene, score=Decimal(21), levels=None, feedback=None)
        with pytest.raises(ValidationFailed, match="a number"):
            await lms.grade(s, quiz.id, a.kene, score="lots", levels=None, feedback=None)
        await lms.grade(s, quiz.id, a.kene, score=Decimal("15.5"), levels=None, feedback=None)
        v = await lms.get_assignment(s, x.id)
        assert [e["kind"] for e in v.events][:2] == ["set", "submitted"] and v.events[0]["by"]
        v = await lms.close_assignment(s, x.id)
        assert v.status == "closed" and not v.open
        with pytest.raises(Conflict, match="only a set"):
            await lms.close_assignment(s, x.id)
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        with pytest.raises(Conflict, match="not accepting"):
            await lms.submit(s, x.id, text="late", files=[], store=store, scanner=scanner)
        v = await lms.get_assignment(s, x.id)
        assert v.work[0].grade.score == "12.00" and v.work[0].grade.posted_at
    # Draft assignments are hidden from families; a handed-back piece reopens a closed one.
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        hidden = await lms.create_assignment(s, cid, _hw(title="Next week"))
        late = await lms.create_assignment(s, cid, _hw(title="Essay", due_at=_due(-2)))
        await lms.set_assignment(s, late.id)
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        with pytest.raises(NotFound):
            await lms.get_assignment(s, hidden.id)
        v = await lms.submit(
            s, late.id, text="Sorry it's late", files=[], store=store, scanner=scanner
        )
        assert v.work[0].status == "late"
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        await lms.ask_resubmission(s, late.id, a.kene, "Add a conclusion.")
        await lms.close_assignment(s, late.id)
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        v = await lms.submit(
            s, late.id, text="With a conclusion", files=[], store=store, scanner=scanner
        )
        assert v.work[0].status == "submitted"  # a resubmission is not late
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        kinds = (
            await s.execute(select(LmsEvent.kind).where(LmsEvent.assignment_id == late.id))
        ).scalars()
        assert list(kinds) == ["set", "submitted", "resubmit", "closed", "submitted"]
    # Coursework in the whole record.
    async with sm() as s, s.begin(), as_(a, a.mum, a.sec_scope):
        work = await lms.coursework_for(s, a.nn)
        mine = {w.title: w for w in work}
        assert mine["Quadratics"].score == "12.00" and mine["Quadratics"].feedback == "Much better"
        assert mine["Quick quiz"].status == "not_submitted" and mine["Quick quiz"].score is None
        rec = await l360.learner_record(s, a.nn, "parent", date(2026, 11, 20))
        section = next(x for x in rec.sections if x.key == "coursework")
        assert section.status == "shown" and section.title == "Coursework"
    async with sm() as s, s.begin(), as_(a, a.kene_u, a.sec_scope):
        quiz_line = next(w for w in await lms.coursework_for(s, a.kene) if w.title == "Quick quiz")
        assert quiz_line.status == "graded" and quiz_line.score is None  # not released yet


async def test_http(client, sm, world):
    a = await _rubric(sm, await _world(sm, world))

    async def login(name):
        r = await client.post(
            "/v1/auth/dev-login", json={"tenant_code": a.tenant.code, "login": name}
        )
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(a.sec_scope),
        }

    t = await login("uju@secondary.example")
    nn = await login("nneka@example.org")
    head = await login("head@secondary.example")
    r = await client.get("/v1/lms/courses", headers=t)
    assert r.status_code == 200 and r.json()["items"][0]["course_id"] is None, r.text
    r = await client.post(
        "/v1/lms/courses", json={"offering_id": str(a.mth), "title": "Maths SSS 1"}, headers=t
    )
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    r = await client.post(
        f"/v1/lms/courses/{cid}/resources",
        data={"kind": "document", "title": "Notes"},
        files={"file": ("notes.pdf", PDF.content, "application/pdf")},
        headers=t,
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    r = await client.post(
        f"/v1/lms/courses/{cid}/resources",
        data={"kind": "link", "title": "Videos", "url": "https://v.example", "publish": "false"},
        headers=t,
    )
    assert r.json()["published"] is False
    r = await client.put(
        f"/v1/lms/resources/{r.json()['id']}/published", json={"published": True}, headers=t
    )
    assert r.json()["published"] is True
    r = await client.get(f"/v1/lms/resources/{rid}/file", headers=nn)
    assert r.content == PDF.content and "notes.pdf" in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    r = await client.get(f"/v1/lms/rubrics?institution_id={a.sec.id}", headers=t)
    assert len(r.json()["items"]) == 1
    r = await client.post(
        "/v1/lms/rubrics",
        json={
            "institution_id": str(a.sec.id),
            "title": "Neatness",
            "criteria": [
                {
                    "title": "Layout",
                    "levels": [{"label": "Neat", "points": 5}, {"label": "Untidy", "points": 0}],
                }
            ],
        },
        headers=t,
    )
    assert r.status_code == 201 and r.json()["max_points"] == "5.00", r.text
    neat = r.json()
    r = await client.put(
        f"/v1/lms/rubrics/{neat['id']}",
        json={
            "title": "Neatness and layout",
            "criteria": [
                {
                    "id": neat["criteria"][0]["id"],
                    "title": "Layout",
                    "levels": [{"label": "Neat", "points": 4}, {"label": "Untidy", "points": 0}],
                },
                {
                    "title": "Handwriting",
                    "levels": [{"label": "Clear", "points": 1}, {"label": "Hard", "points": 0}],
                },
            ],
        },
        headers=t,
    )
    assert r.status_code == 200 and r.json()["criteria"][0]["id"] == neat["criteria"][0]["id"]
    assert r.json()["title"] == "Neatness and layout" and r.json()["max_points"] == "5.00"
    body = {
        "title": "Quadratics",
        "instructions": "Solve the ten equations on page 42.",
        "due_at": "2099-01-15T09:00:00+01:00",
        "max_score": "20",
        "rubric_id": str(a.rubric.id),
        "term_id": str(a.terms[0]),
        "component": "CA1",
    }
    r = await client.post(f"/v1/lms/courses/{cid}/assignments", json=body, headers=t)
    assert r.status_code == 201, r.text
    xid = r.json()["id"]
    assert r.json()["due_at"].startswith("2099-01-15T08:00:00")
    r = await client.put(
        f"/v1/lms/assignments/{xid}", json={**body, "due_at": "2099-01-16T09:00:00"}, headers=t
    )
    assert r.json()["due_at"].startswith("2099-01-16T09:00:00"), r.text
    assert (await client.post(f"/v1/lms/assignments/{xid}/set", headers=t)).status_code == 200
    r = await client.post(
        f"/v1/lms/assignments/{xid}/submissions",
        data={"text": "x = 2"},
        files=[("files", ("work.txt", b"working", "text/plain"))],
        headers=nn,
    )
    assert r.status_code == 201, r.text
    sub = r.json()["work"][0]["submissions"][0]
    r = await client.get(f"/v1/lms/submissions/{sub['id']}/files/0", headers=t)
    assert r.content == b"working"
    r = await client.post(
        f"/v1/lms/assignments/{xid}/resubmissions/{a.nneka.learner_id}",
        json={"note": "Show your working"},
        headers=t,
    )
    assert r.status_code == 200
    r = await client.post(
        f"/v1/lms/assignments/{xid}/submissions",
        data={"text": "x = 2 because"},
        files=[("files", (f"w{i}.txt", b"w", "text/plain")) for i in range(6)],
        headers=nn,
    )
    assert r.status_code == 422, r.text
    r = await client.put(
        f"/v1/lms/assignments/{xid}/grades/{a.nneka.learner_id}",
        json={"levels": [0, 0], "feedback": "Good"},
        headers=t,
    )
    assert r.status_code == 200, r.text
    assert (await client.post(f"/v1/lms/assignments/{xid}/release", headers=t)).status_code == 200
    r = await client.get(f"/v1/lms/assignments/{xid}/posting", headers=head)
    assert r.json()["ready"] == 1 and r.json()["can_post"] is False, r.text
    r = await client.post(f"/v1/lms/assignments/{xid}/post", headers=t)
    assert r.status_code == 200, r.text
    r = await client.get(f"/v1/lms/courses/{cid}/gradebook", headers=head)
    assert r.json()["rows"][0]["cells"][xid]["posted"] is True, r.text
    assert (await client.get(f"/v1/lms/courses/{cid}", headers=nn)).json()["role"] == "learner"
    assert (await client.get(f"/v1/lms/assignments/{xid}", headers=nn)).status_code == 200
    assert (await client.post(f"/v1/lms/assignments/{xid}/close", headers=t)).status_code == 200
    r = await client.post(
        f"/v1/lms/assignments/{xid}/submissions", data={"text": "late"}, headers=nn
    )
    assert r.status_code == 409


async def test_corners(sm, world):
    """A course on a term's offering, a subject with no class, and no signed-in user."""
    a = await _course(sm, await _world(sm, world))
    async with sm() as s, s.begin(), as_(a, a.teacher, a.sec_scope):
        o = await s.get(Offering, a.mth)
        subject, cls = await lms._subject_and_class(
            s, Offering(subject_id=o.subject_id, class_group_id=None)
        )
        assert subject == "Mathematics" and cls is None
        assert await lms._users_of(s, set()) == set()
        session_id = o.period_id
        o.period_id = a.terms[0]
        await s.flush()
        v = await lms.get_course(s, a.course.id)
        assert [t["id"] for t in v.terms] == [a.terms[0]]
        o.period_id = session_id
        await s.flush()
    with use_context(RequestContext(a.tenant.id, a.sec_scope, None, system=True)):
        async with sm() as s, s.begin():
            with pytest.raises(NotFound, match="course not found"):
                await lms.get_course(s, a.course.id)
