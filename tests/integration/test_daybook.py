"""The Daybook: school tasks, allocation, acceptance, the audit trail and templates (ADR-038)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.attendance import absence
from syntegra.attendance import api as att
from syntegra.core.clock import today
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.daybook import api as db
from syntegra.daybook.models import DaybookEvent, DaybookTemplate
from syntegra.iam.models import AppUser
from syntegra.learners import api as lrn
from syntegra.notifications.models import Notification
from tests.integration.test_attendance_exams import TERM_START, _class, friday, marks  # noqa: F401
from tests.integration.test_learners import pupil
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import CRYPTO, as_

FRI = date(2026, 11, 20)


async def _titles(sm, user):
    async with sm() as s:
        rows = await s.execute(select(Notification.title).where(Notification.user_id == user))
        return sorted(rows.scalars())


async def _world(sm, world):
    a = await _class(sm, world)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(s, a.p4a.id, FRI, "am", marks(a.kids, "absent", "late", "present"))
    return a


async def test_directory_and_history(sm, world, friday):  # noqa: F811
    a = await _world(sm, world)
    k = a.kids
    mum = await _mother_account(sm, a, k[0], "mum@example.com")  # a parent is not staff
    async with sm() as s, s.begin(), as_(a, mum, a.school):
        for start, end, why, note in (
            (date(2026, 11, 19), date(2026, 11, 19), "illness", "Fever"),
            (date(2026, 11, 23), date(2026, 11, 24), "family", None),
        ):
            await absence.request_absence(s, k[0], start, end, why, note, children={k[0]})
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        people = {m.name: m.roles for m in await db.directory(s, a.school)}
        assert people == {
            "ada@central.example": ["TCH"],
            "head@central.example": ["HEAD"],
            "registrar@central.example": ["REG"],
        }
        assert [(g.code, g.members) for g in await db.groups(s, a.school)] == [
            ("all_staff", 3),
            ("teachers", 1),
            ("leadership", 1),
        ]
        history = await db.learner_history(s, a.kids[0])
        texts = [h.text for h in history]
        assert texts[:3] == [
            "Absence request (family) for 2026-11-23 to 2026-11-24, requested",
            "Absent on 2026-11-20",
            "Absence request (illness) for 2026-11-19, requested: Fever",
        ]
        assert texts[-1].startswith("Enrolled at TEST Central School Aba, Primary 4A (2026/2027)")
        late = [h.text for h in await db.learner_history(s, a.kids[1])]
        assert "Late on 2026-11-20" in late


async def test_tasks_are_allocated_accepted_and_completed(sm, world, friday):  # noqa: F811
    a = await _world(sm, world)
    d = today()
    kid = a.kids[0]
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        # Personal: for oneself only, with a reminder.
        mine = await db.create_task(
            s,
            a.school,
            db.TaskIn("personal", "Mark the Primary 4 tests", priority="high",
                      due_on=d + timedelta(days=3), remind_on=d),
        )  # fmt: skip
        assert [x.user_id for x in mine.assignees] == [a.ada] and mine.status == "open"
        for data, err, match in (
            (db.TaskIn("personal", "Tests", assignee_ids=(a.reg,)), ValidationFailed, "yourself"),
            (db.TaskIn("notification", "Hello"), ValidationFailed, "the type is"),
            (db.TaskIn("personal", "Tests", priority="whenever"), ValidationFailed, "priority"),
            (db.TaskIn("personal", "No"), ValidationFailed, "3 to 200"),
            (db.TaskIn("personal", "Late", due_on=d - timedelta(days=1)), ValidationFailed,
             "has passed"),
            (db.TaskIn("personal", "Late", due_on=d, remind_on=d + timedelta(days=1)),
             ValidationFailed, "after the due date"),
            (db.TaskIn("learner", "About whom?"), ValidationFailed, "which learner"),
            (db.TaskIn("personal", "Tests", learner_id=kid), ValidationFailed, "only a learner"),
            (db.TaskIn("announcement", "Staff meeting", group="all_staff"), Forbidden,
             "head or an administrator"),
            (db.TaskIn("learner", "Call home", learner_id=kid), ValidationFailed, "allocate"),
            (db.TaskIn("learner", "Call home", learner_id=kid, assignee_ids=(a.reg_umu,)),
             ValidationFailed, "only to staff here"),
            (db.TaskIn("learner", "Call home", learner_id=kid, group="caretakers"),
             ValidationFailed, "unknown group"),
            (db.TaskIn("learner", "Call home", learner_id=kid, assignee_ids=(a.head,),
                       history_keys=("mark:nonsense",)), ValidationFailed, "not on the learner"),
        ):  # fmt: skip
            with pytest.raises(err, match=match):
                await db.create_task(s, a.school, data)
        # Learner: the absence copied from the record by the server, sent to the head.
        absent = (await db.learner_history(s, kid))[0]
        about = await db.create_task(
            s,
            a.school,
            db.TaskIn("learner", "Chidi absent again", "Please call his mother.", "urgent",
                      learner_id=kid, assignee_ids=(a.head,), history_keys=(absent.key,)),
        )  # fmt: skip
        assert about.learner_name == "Chidi Eze"
        assert about.history is not None and about.history.splitlines() == [
            f"Copied from the learner's record on {d.isoformat()} by ada@central.example:",
            "- Absent on 2026-11-20",
        ]
        [r] = await db.reminders(s)
        assert (r.task_id, r.why) == (mine.id, "reminder")
    assert await _titles(sm, a.head) == ["New task from ada@central.example: Chidi absent again"]

    # The head sends a visit that has to be accepted, to Ada and the registrar.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        mine_head = await db.my_tasks(s)
        assert [t.subject for t in mine_head] == ["Chidi absent again"]
        assert mine_head[0].my_status == "new" and mine_head[0].priority == "urgent"
        visit = await db.create_task(
            s,
            a.school,
            db.TaskIn("learner", "Home visit: Chidi Eze", priority="high", due_on=d,
                      needs_acceptance=True, learner_id=kid, assignee_ids=(a.ada, a.reg)),
        )  # fmt: skip
        with pytest.raises(ValidationFailed, match="read, not accepted"):
            await db.create_task(
                s,
                a.school,
                db.TaskIn("announcement", "Staff meeting", group="all_staff",
                          needs_acceptance=True),
                may_announce=True,
            )  # fmt: skip
        notice = await db.create_task(
            s,
            a.school,
            db.TaskIn("announcement", "Staff meeting at 2pm", group="all_staff"),
            may_announce=True,
        )
        assert notice.group_label == "All staff" and len(notice.assignees) == 3
        assert [t.subject for t in await db.sent(s)][:1] == ["Home visit: Chidi Eze"]
        # Accepting one's own task tells nobody; a note on a notice tells nobody either.
        own = await db.create_task(
            s,
            a.school,
            db.TaskIn("learner", "Check Chidi's file", needs_acceptance=True, learner_id=kid,
                      assignee_ids=(a.head,)),
        )  # fmt: skip
        assert (await db.accept(s, own.id)).my_status == "accepted"
        assert (await db.complete(s, own.id, None)).status == "done"
        await db.add_note(s, notice.id, "Bring your markbooks", may_supervise=False)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        with pytest.raises(Conflict, match="accept the task first"):
            await db.complete(s, visit.id, None)
        with pytest.raises(Conflict, match="does not need accepting"):
            await db.accept(s, notice.id)
        with pytest.raises(Conflict, match="announcement task is not declined"):
            await db.decline(s, notice.id, "Not coming")
        accepted = await db.accept(s, visit.id)
        assert accepted.my_status == "accepted"
        with pytest.raises(Conflict, match="already accepted"):
            await db.accept(s, visit.id)
        noted = await db.add_note(s, visit.id, "Going on Monday", may_supervise=False)
        assert noted.events[-1].action == "note"
        done = await db.complete(s, visit.id, "Mother says he had malaria; back next week.")
        assert done.my_status == "done" and done.status == "open"  # the registrar has not finished
        with pytest.raises(Conflict, match="already done"):
            await db.complete(s, visit.id, None)
        with pytest.raises(Conflict, match="already done"):
            await db.decline(s, visit.id, "Changed my mind")
        read = await db.complete(s, notice.id, None)
        assert read.events[-1].action == "read"
        with pytest.raises(Forbidden, match="changes who has it"):
            await db.allocate(s, visit.id, (a.head,), None, may_supervise=False)
        with pytest.raises(Forbidden, match="changes who has it"):
            await db.cancel(s, visit.id, "No longer needed", may_supervise=False)
        with pytest.raises(Forbidden, match="not allocated to you"):
            await db.accept(s, about.id)
        assert (await db.get_task(s, about.id, may_supervise=False)).id == about.id  # creator
        with pytest.raises(Conflict, match="stays with its owner"):
            await db.allocate(s, mine.id, (a.head,), None, may_supervise=False)
        with pytest.raises(ValidationFailed, match="at most 500"):
            await db.complete(s, mine.id, "x" * 501)
        await db.complete(s, mine.id, None)
        with pytest.raises(Conflict, match="this task is done"):
            await db.complete(s, mine.id, None)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(NotFound):
            await db.get_task(s, about.id, may_supervise=False)
        with pytest.raises(NotFound):
            await db.task_row(s, a.kids[0])
        with pytest.raises(ValidationFailed, match="5 to 500"):
            await db.decline(s, visit.id, "No")
        closed = await db.decline(s, visit.id, "I am at the exam board on Monday.")
        assert closed.status == "done" and closed.events[-1].action == "closed"
        with pytest.raises(Conflict, match="this task is done"):
            await db.decline(s, visit.id, "I am at the exam board on Monday.")
    # The head was told at each step, and has two Daybook notifications to tick off.
    titles = await _titles(sm, a.head)
    assert "Accepted by ada@central.example: Home visit: Chidi Eze" in titles
    assert "Completed by ada@central.example: Home visit: Chidi Eze" in titles
    assert "Declined by registrar@central.example: Home visit: Chidi Eze" in titles
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        notes = [t for t in await db.my_tasks(s) if t.kind == "notification"]
        assert sorted(t.subject for t in notes) == [
            "Completed by ada@central.example: Home visit: Chidi Eze",
            "Declined by registrar@central.example: Home visit: Chidi Eze",
        ]
        n = notes[0]
        assert n.about_task_id == visit.id and n.created_by is None
        with pytest.raises(Conflict, match="no notes"):
            await db.add_note(s, n.id, "Thanks", may_supervise=False)
        with pytest.raises(Conflict, match="ticked off"):
            await db.cancel(s, n.id, "Not needed", may_supervise=True)
        seen = await db.complete(s, n.id, None)
        assert seen.events[-1].action == "closed" and seen.events[-2].action == "seen"
        # The audit trail of the visit, in order, with who did what.
        trail = await db.get_task(s, visit.id, may_supervise=True)
        assert [(e.action, e.by) for e in trail.events] == [
            ("created", "head@central.example"),
            ("allocated", "head@central.example"),
            ("accepted", "ada@central.example"),
            ("note", "ada@central.example"),
            ("completed", "ada@central.example"),
            ("declined", "registrar@central.example"),
            ("closed", "registrar@central.example"),
        ]
        assert trail.events[1].note == "to ada@central.example, registrar@central.example"
        # Supervisors see the school's open tasks; allocate more people; cancel with a reason.
        assert {t.subject for t in await db.school(s, a.school)} == {
            "Chidi absent again",
            "Staff meeting at 2pm",
        }
        with pytest.raises(ValidationFailed, match="already have"):
            await db.allocate(s, about.id, (a.head,), None, may_supervise=True)
        more = await db.allocate(s, about.id, (), "teachers", may_supervise=True)
        assert more.events[-1].note == "to Teachers"
        assert len(more.assignees) == 2
        with pytest.raises(ValidationFailed, match="5 to 500"):
            await db.cancel(s, about.id, "No", may_supervise=True)
        gone = await db.cancel(s, about.id, "Chidi is back at school", may_supervise=True)
        assert gone.status == "cancelled" and gone.closed_at is not None
        with pytest.raises(Conflict, match="this task is cancelled"):
            await db.cancel(s, about.id, "Chidi is back at school", may_supervise=True)
    assert "Task cancelled: Chidi absent again" in await _titles(sm, a.ada)
    async with sm() as s:
        n = (await s.execute(select(DaybookEvent))).scalars().all()
        assert len(n) > 15  # evidential: kept, never edited


async def test_reminders_and_order(sm, world, friday, monkeypatch):  # noqa: F811
    a = await _world(sm, world)
    d = today()
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        for subject, priority, due, remind in (
            ("Low later", "low", d + timedelta(days=9), None),
            ("Urgent later", "urgent", d + timedelta(days=9), None),
            ("Due today", "normal", d, None),
            ("Due soon", "normal", d + timedelta(days=2), d + timedelta(days=1)),
            ("Overdue soon", "normal", d + timedelta(days=1), None),
        ):
            await db.create_task(
                s, a.school, db.TaskIn("personal", subject, priority=priority, due_on=due,
                                       remind_on=remind),
            )  # fmt: skip
    monkeypatch.setattr(db, "today", lambda: d + timedelta(days=2))
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        order = [t.subject for t in await db.my_tasks(s)]
        assert order == ["Due today", "Overdue soon", "Urgent later", "Due soon", "Low later"]
        box = {r.subject: r.why for r in await db.reminders(s)}
        assert box == {"Overdue soon": "overdue", "Due today": "overdue", "Due soon": "due today"}
        assert {r.subject: r.why for r in await db.reminders(s, d)} == {
            "Due today": "due today",
        }


async def test_templates_and_repeats(sm, world, friday):  # noqa: F811
    a = await _world(sm, world)
    d = today()
    kid = a.kids[1]
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        for data, match in (
            (db.TemplateIn("Re", "learner", "Consent"), "3 to 120"),
            (db.TemplateIn("Repeat", "personal", "Check", repeat_days=0, start_on=d), "1 to 366"),
            (db.TemplateIn("Due", "personal", "Check", due_in_days=400), "0 to 366"),
            (db.TemplateIn("Repeat", "personal", "Check", repeat_days=7), "first repeat is"),
            (db.TemplateIn("Repeat", "personal", "Check", repeat_days=7,
                           start_on=d - timedelta(days=1)), "cannot be in the past"),
            (db.TemplateIn("Consent", "learner", "Consent", learner_id=kid), "allocate"),
        ):  # fmt: skip
            with pytest.raises(ValidationFailed, match=match):
                await db.save_template(s, a.school, data, may_announce=True)
        consent = await db.save_template(
            s,
            a.school,
            db.TemplateIn("Medication consent", "learner", "Re-authorise Amaka's inhaler",
                          "Ask the parent to sign the consent again.", "high",
                          needs_acceptance=True, assignee_ids=(a.ada,), learner_id=kid,
                          due_in_days=7, repeat_days=30, start_on=d),
            may_announce=True,
        )  # fmt: skip
        assert consent.next_on == d and consent.assignees == ["ada@central.example"]
        assert consent.learner_name == "Amaka Obi"
        stock = await db.save_template(
            s,
            a.school,
            db.TemplateIn(
                "Chalk", "announcement", "Collect chalk from the store", group="teachers"
            ),
            may_announce=True,
        )
        used = await db.use_template(s, stock.id, may_supervise=True, may_announce=True)
        assert used.template_id == stock.id and used.due_on is None
        assert [t.name for t in await db.templates(s, a.school, may_supervise=True)] == [
            "Chalk",
            "Medication consent",
        ]
        stopped = await db.stop_template(s, stock.id, may_supervise=True)
        assert not stopped.active and stopped.next_on is None
        with pytest.raises(Conflict, match="already been stopped"):
            await db.stop_template(s, stock.id, may_supervise=True)
        with pytest.raises(Conflict, match="has been stopped"):
            await db.use_template(s, stock.id, may_supervise=True, may_announce=True)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        assert await db.templates(s, a.school, may_supervise=False) == []
        with pytest.raises(NotFound):
            await db.use_template(s, consent.id, may_supervise=False, may_announce=False)
        with pytest.raises(NotFound):
            await db._template_row(s, kid)
    # The worker issues the repeat as its author, and moves it on 30 days.
    assert await db.issue_due(sm, d) == {"issued": 1, "stopped": 0}
    assert await db.issue_due(sm, d) == {"issued": 0, "stopped": 0}
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        [task] = [t for t in await db.my_tasks(s) if t.template_id == consent.id]
        assert task.due_on == d + timedelta(days=7) and task.created_by == a.head
        assert task.needs_acceptance and task.priority == "high"
    async with sm() as s:
        row = (
            await s.execute(select(DaybookTemplate).where(DaybookTemplate.id == consent.id))
        ).scalar_one()
        assert row.next_on == d + timedelta(days=30)
    # Weeks late (the worker was down): one task, and the next repeat is in the future.
    later = d + timedelta(days=75)
    assert await db.issue_due(sm, later) == {"issued": 1, "stopped": 0}
    async with sm() as s:
        row = (
            await s.execute(select(DaybookTemplate).where(DaybookTemplate.id == consent.id))
        ).scalar_one()
        assert row.next_on == d + timedelta(days=90)
    # Ada leaves: the next repeat cannot be issued, so the template stops and the head is told.
    async with sm() as s, s.begin():
        await s.execute(update(AppUser).where(AppUser.id == a.ada).values(status="disabled"))
    assert await db.issue_due(sm, d + timedelta(days=90)) == {"issued": 0, "stopped": 1}
    assert "Repeating task stopped: Medication consent" in await _titles(sm, a.head)


async def test_repeating_announcement_needs_the_right(sm, world, friday):  # noqa: F811
    a = await _world(sm, world)
    d = today()
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        weekly = await db.save_template(
            s,
            a.school,
            db.TemplateIn("Assembly", "announcement", "Assembly on Monday", group="all_staff",
                          repeat_days=7, start_on=d),
            may_announce=True,
        )  # fmt: skip
        personal = await db.save_template(
            s,
            a.school,
            db.TemplateIn("Fees", "personal", "Check the fee report", repeat_days=7, start_on=d),
            may_announce=False,
        )  # fmt: skip
    assert await db.issue_due(sm, d) == {"issued": 2, "stopped": 0}
    # The head loses the right to announce: the next notice is not sent, and the head is told.
    async with sm() as s, s.begin():
        await s.execute(
            update(DaybookTemplate).where(DaybookTemplate.id == weekly.id).values(created_by=a.reg)
        )
    assert await db.issue_due(sm, d + timedelta(days=7)) == {"issued": 1, "stopped": 1}
    async with sm() as s:
        rows = {r.id: r for r in (await s.execute(select(DaybookTemplate))).scalars()}
        assert not rows[weekly.id].active and rows[personal.id].active


async def test_http(client, sm, world, friday):  # noqa: F811
    a = await _world(sm, world)
    n = iter(range(100))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"d{next(n)}"}

    head = await login("head@central.example", a.school)
    ada = await login("ada@central.example", a.school)
    r = await client.get("/v1/daybook/staff", headers=ada)
    assert r.status_code == 200 and len(r.json()["items"]) == 3
    assert [g["code"] for g in r.json()["groups"]] == ["all_staff", "teachers", "leadership"]
    r = await client.get(f"/v1/learners/{a.kids[0]}/daybook-history", headers=ada)
    assert r.status_code == 200, r.text
    key = r.json()["items"][0]["key"]
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        other = await lrn.register_direct(
            s,
            CRYPTO,
            a.aba.id,
            pupil("Ifeoma", "Okafor", guardian_phone="08031110009"),
            lrn.EnrolIn(a.s1.id, "P4", class_id=a.p4b.id, starts_on=TERM_START),
        )
    r = await client.get(f"/v1/learners/{other.learner_id}/daybook-history", headers=ada)
    assert r.status_code == 404  # a teacher copies only from their own classes' learners
    r = await client.get(f"/v1/learners/{other.learner_id}/daybook-history", headers=head)
    assert r.status_code == 200
    # Finding a learner to write about: a teacher finds only her own class.
    r = await client.get("/v1/daybook/learners", params={"q": "o"}, headers=ada)
    assert r.status_code == 422
    r = await client.get("/v1/daybook/learners", params={"q": "  ok "}, headers=ada)
    assert [x["name"] for x in r.json()["items"]] == []
    r = await client.get("/v1/daybook/learners", params={"q": "obi"}, headers=ada)
    assert [x["name"] for x in r.json()["items"]] == ["Amaka Obi"]
    r = await client.get("/v1/daybook/learners", params={"q": "okafor"}, headers=head)
    assert [x["name"] for x in r.json()["items"]] == ["Ifeoma Okafor (Primary 4B)"]
    body = {
        "kind": "learner",
        "subject": "Chidi absent again",
        "priority": "urgent",
        "learner_id": str(a.kids[0]),
        "assignee_ids": [str(a.head)],
        "history_keys": [key],
    }
    r = await client.post("/v1/daybook/tasks", json=body, headers=k(ada))
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    r = await client.post(
        "/v1/daybook/tasks",
        json={"kind": "announcement", "subject": "Staff meeting", "group": "all_staff"},
        headers=k(ada),
    )
    assert r.status_code == 403
    r = await client.get("/v1/daybook", params={"view": "school"}, headers=ada)
    assert r.status_code == 403
    r = await client.get("/v1/daybook", headers=head)
    j = r.json()
    assert [t["subject"] for t in j["items"]] == ["Chidi absent again"]
    assert j["may_announce"] and j["may_supervise"] and j["reminders"] == []
    r = await client.post(f"/v1/daybook/tasks/{tid}/notes", json={"note": "Calling now"},
                          headers=k(head))  # fmt: skip
    assert r.status_code == 200
    r = await client.post(f"/v1/daybook/tasks/{tid}/complete", json={"note": "Spoke to mum"},
                          headers=k(head))  # fmt: skip
    assert r.json()["status"] == "done"
    r = await client.get("/v1/daybook", params={"view": "mine"}, headers=ada)
    [note] = r.json()["items"]
    assert note["kind"] == "notification" and note["body"] == "Spoke to mum"
    r = await client.get(f"/v1/daybook/tasks/{tid}", headers=ada)
    assert [e["action"] for e in r.json()["events"]] == [
        "created", "allocated", "note", "completed", "closed",
    ]  # fmt: skip
    # A visit: allocated, accepted, declined; cancelled by its sender.
    visit = {
        "kind": "personal",
        "subject": "Collect the register books",
        "needs_acceptance": False,
    }
    r = await client.post("/v1/daybook/tasks", json=visit, headers=k(head))
    own = r.json()["id"]
    visit = {"kind": "learner", "subject": "Home visit", "learner_id": str(a.kids[1]),
             "needs_acceptance": True, "assignee_ids": [str(a.ada)]}  # fmt: skip
    r = await client.post("/v1/daybook/tasks", json=visit, headers=k(head))
    vid = r.json()["id"]
    r = await client.post(f"/v1/daybook/tasks/{vid}/accept", headers=k(ada))
    assert r.json()["my_status"] == "accepted"
    r = await client.post(f"/v1/daybook/tasks/{vid}/allocate", json={"group": "leadership"},
                          headers=k(head))  # fmt: skip
    assert len(r.json()["assignees"]) == 2
    r = await client.post(f"/v1/daybook/tasks/{vid}/decline", json={"reason": "Exam board"},
                          headers=k(ada))  # fmt: skip
    assert r.json()["assignees"][0]["status"] in ("declined", "new")
    r = await client.post(f"/v1/daybook/tasks/{vid}/cancel", json={"reason": "Not needed now"},
                          headers=k(head))  # fmt: skip
    assert r.json()["status"] == "cancelled"
    r = await client.get("/v1/daybook", params={"view": "sent"}, headers=head)
    assert {t["id"] for t in r.json()["items"]} >= {own, vid}
    r = await client.get("/v1/daybook", params={"view": "school"}, headers=head)
    assert r.status_code == 200
    # Templates.
    tpl = {"name": "Chalk", "kind": "announcement", "subject": "Collect chalk", "group": "teachers"}
    r = await client.post("/v1/daybook/templates", json=tpl, headers=k(head))
    assert r.status_code == 201, r.text
    t2 = r.json()["id"]
    tpl = {"name": "Consent", "kind": "learner", "subject": "Consent form",
           "learner_id": str(a.kids[2]), "assignee_ids": [str(a.ada)]}  # fmt: skip
    r = await client.post("/v1/daybook/templates", json=tpl, headers=k(head))
    assert r.status_code == 201, r.text
    r = await client.get("/v1/daybook/templates", headers=head)
    assert [x["name"] for x in r.json()["items"]] == ["Chalk", "Consent"]
    r = await client.post(f"/v1/daybook/templates/{t2}/use", headers=k(head))
    assert r.status_code == 201 and r.json()["kind"] == "announcement"
    r = await client.post(f"/v1/daybook/templates/{t2}/stop", headers=k(head))
    assert r.json()["active"] is False
    # Another school's registrar sees none of it.
    r = await client.get("/v1/daybook", headers=await login("registrar@township.example",
                                                            a.umu.scope_node_id))  # fmt: skip
    assert r.status_code == 200 and r.json()["items"] == []
