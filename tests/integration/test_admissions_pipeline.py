"""The admissions pipeline (ADR-062): enquiry → visit → application → interview → offer →
acceptance → enrolment, places, the waiting list, letters, reports, the website form, and
isolation between schools."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from syntegra.core.clock import today, utcnow
from syntegra.core.errors import Conflict, NotFound, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.learners import pipeline as pl
from syntegra.platform.models import OutboundEmail
from tests.audit_helpers import verify_all_days
from tests.integration.test_learners import CRYPTO, _setup
from tests.integration.test_staff import as_
from tests.photo_helpers import BLOBS, add_photo, jpeg


def _enquiry(given="Amara", family="Okafor", **kw):
    return pl.EnquiryIn(
        year_code=kw.pop("year_code", "P4"),
        child_given_name=given,
        child_family_name=family,
        guardian_name=kw.pop("guardian_name", "Obinna Okafor"),
        guardian_phone=kw.pop("guardian_phone", "0803 765 4321"),
        **kw,
    )


async def _apply(s, a, given, family, score=None):
    app = await lrn.submit_application(
        s,
        a.aba.id,
        lrn.ApplicationIn(
            session_id=a.s1.id,
            year_code="P4",
            given_name=given,
            family_name=family,
            date_of_birth=date(2017, 5, 5),
            sex="F",
            guardian_name="Uju Obi",
            guardian_phone="08039990000",
            guardian_relationship="mother",
        ),
    )
    await add_photo(s, app.id, a.aba.scope_node_id)
    await lrn.move_application(s, app.id, "review")
    if score is not None:
        await lrn.move_application(s, app.id, "assess", score=score)
    return app


def test_templates_are_checked_and_rendered_as_plain_text():
    pl.check_template("Welcome {{child_first_name}}", "Dear {{guardian_name}},\n{{school_name}}")
    with pytest.raises(ValidationFailed, match="unknown merge field password"):
        pl.check_template("Hi", "{{password}}")
    with pytest.raises(ValidationFailed, match="check the braces"):
        pl.check_template("Hi {{child_name}", "x")
    # Values are substituted as text: nothing in them is evaluated or re-expanded.
    out = pl.render(
        "Dear {{guardian_name}}, {{school_name}}", {"guardian_name": "{{school_name}} <b>"}
    )
    assert out == "Dear {{school_name}} <b>, "


async def test_enquiry_to_enrolment(sm, world):
    a = await _setup(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        radio = await pl.add_source(s, a.aba.id, "Radio advert", "advert", cost_minor=5_000_000)
        site = await pl.add_source(s, a.aba.id, "School website", "website")
        with pytest.raises(Conflict, match="already a source"):
            await pl.add_source(s, a.aba.id, "Radio advert", "advert")
        await pl.save_template(
            s,
            a.aba.id,
            kind="invitation",
            name="Open day invitation",
            subject="{{school_name}}: see you at {{event_title}}",
            body="Dear {{guardian_name}},\n{{child_first_name}} is invited on {{event_date}} at "
            "{{event_time}} ({{event_location}}). Reference {{reference}}.",
        )
        await pl.save_template(
            s,
            a.aba.id,
            kind="offer",
            name="Offer of a place",
            subject="A place for {{child_first_name}}",
            body="We offer {{child_name}} a place in {{year_name}}. Reply by {{offer_expires_on}}.",
        )
        with pytest.raises(Conflict, match="already a template"):
            await pl.save_template(
                s, a.aba.id, kind="custom", name="Offer of a place", subject="x", body="y"
            )
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        e = await pl.record_enquiry(
            s,
            a.aba.id,
            _enquiry(
                channel="phone",
                source_id=radio.id,
                guardian_email="obinna@example.com",
                prospectus_requested=True,
            ),
        )
        assert e.reference.startswith(f"ENQ-{today().year}-") and e.status == "new"
        assert e.guardian_phone == "+2348037654321" and e.source_name == "Radio advert"
        assert e.follow_up_on == lrn.add_working_days(today(), 2) and not e.follow_up_due
        with pytest.raises(ValidationFailed, match="does not admit into JSS 1"):
            await pl.record_enquiry(s, a.aba.id, _enquiry(year_code="JSS1"))
        with pytest.raises(ValidationFailed, match="surname"):
            await pl.record_enquiry(s, a.aba.id, _enquiry(guardian_name="Obinna"))
        cold = await pl.record_enquiry(
            s, a.aba.id, _enquiry("Ike", "Nnadi", channel="walk_in", source_id=site.id)
        )
        await pl.update_enquiry(s, e.id, action="contacted", note="Called back")
        await pl.record_prospectus(s, e.id, "email")
        with pytest.raises(ValidationFailed, match="no email address"):
            await pl.record_prospectus(s, cold.id, "email")
        with pytest.raises(ValidationFailed, match="give the reason"):
            await pl.update_enquiry(s, cold.id, action="close")
        closed = await pl.update_enquiry(s, cold.id, action="close", note="Chose another school")
        assert closed.status == "closed" and closed.follow_up_on is None
        # An open day, nearly full, and a booking.
        start = utcnow() + timedelta(hours=2)
        ev = await pl.create_event(
            s,
            a.aba.id,
            pl.EventIn("open_day", "Spring open day", start, start + timedelta(hours=3), "Hall", 3),
        )
        with pytest.raises(ValidationFailed, match="ends after it starts"):
            await pl.create_event(s, a.aba.id, pl.EventIn("tour", "Tour", start, start, "Gate", 5))
        v = await pl.book_visit(s, pl.VisitIn(e.id, ev.id, "event", party_size=2))
        assert (await pl.get_enquiry(s, e.id)).status == "visit_booked"
        with pytest.raises(Conflict, match="already booked"):
            await pl.book_visit(s, pl.VisitIn(e.id, ev.id, "event"))
        with pytest.raises(Conflict, match="this enquiry is closed"):
            await pl.book_visit(s, pl.VisitIn(cold.id, ev.id, "event"))
        other = await pl.record_enquiry(s, a.aba.id, _enquiry("Chinedu", "Ani"))
        with pytest.raises(Conflict, match=r"the event is full \(2 of 3 booked\)"):
            await pl.book_visit(s, pl.VisitIn(other.id, ev.id, "event", party_size=2))
        assert (await pl.events(s, a.aba.id))[0].booked == 2
        # The invitation letter carries the event's date and time in West Africa Time.
        [invite] = [t for t in await pl.templates(s, a.aba.id) if t.kind == "invitation"]
        letter = await pl.send_letter(s, invite.id, channel="email", enquiry_id=e.id)
        local = start + timedelta(hours=1)
        assert letter.subject == "TEST Central School Aba: see you at Spring open day"
        assert f"at {local:%H:%M} (Hall)" in letter.body and e.reference in letter.body
        queued = (
            await s.execute(select(OutboundEmail).where(OutboundEmail.ref == str(letter.id)))
        ).scalar_one()
        assert (queued.to_address, queued.purpose) == ("obinna@example.com", "admission-letter")
        attended = await pl.mark_visit(s, v.id, "attended", "Loved the library")
        assert attended.status == "attended"
        assert (await pl.get_enquiry(s, e.id)).status == "visited"
        # The family applies: the enquiry's details carry over.
        app = await pl.convert_to_application(
            s,
            e.id,
            pl.ConvertIn(a.s1.id, date(2017, 6, 2), "F", "father", previous_school="Home"),
        )
        assert (app.applicant_name, app.guardian_phone, app.status) == (
            "Amara Okafor",
            "+2348037654321",
            "submitted",
        )
        with pytest.raises(Conflict, match="this enquiry is applied"):
            await pl.convert_to_application(
                s, e.id, pl.ConvertIn(a.s1.id, date(2017, 6, 2), "F", "father")
            )
        # No interview without the passport photo (ADR-064).
        with pytest.raises(Conflict, match="passport photograph"):
            await pl.schedule_interview(
                s, app.id, kind="interview", scheduled_at=utcnow() + timedelta(hours=1),
                location="Head's office", interviewer_user_id=a.head,
            )  # fmt: skip
        await add_photo(s, app.id, a.aba.scope_node_id)
        # An interview, then its outcome becomes the assessment score.
        when = utcnow() + timedelta(minutes=30)
        i = await pl.schedule_interview(
            s,
            app.id,
            kind="interview",
            scheduled_at=when,
            location="Head's office",
            interviewer_user_id=a.head,
        )
        assert (await lrn.get_application(s, app.id)).status == "assessment"
        with pytest.raises(ValidationFailed, match="give the score"):
            await pl.record_interview(s, i.id, status="completed")
        done = await pl.record_interview(s, i.id, status="completed", score=81, outcome="Bright")
        assert done.score == Decimal("81.00")
        assert (await lrn.get_application(s, app.id)).assessment_score == Decimal("81.00")
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await pl.set_places(s, a.aba.id, a.s1.id, "P4", 1)
        offered = await lrn.move_application(s, app.id, "offer", offer_days=7)
        [offer_t] = [t for t in await pl.templates(s, a.aba.id) if t.kind == "offer"]
        printed = await pl.send_letter(s, offer_t.id, channel="print", application_id=app.id)
        assert "We offer Amara Okafor a place in Primary 4." in printed.body
        assert offered.offer_expires_on.strftime("%d %B %Y").lstrip("0") in printed.body
        assert not printed.queued and printed.to_address is None
        # Every place is committed: the next offer is refused.
        b = await _apply(s, a, "Ada", "Obi", score=60)
        with pytest.raises(Conflict, match="every place in Primary 4 is offered or taken"):
            await lrn.move_application(s, b.id, "offer")
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await lrn.move_application(s, app.id, "accept", note="Father called")
        en = await lrn.enrol_applicant(s, CRYPTO, app.id, lrn.AdmitIn(class_id=a.p4a.id))
        assert en.class_name == "Primary 4A"
        [line] = await pl.planning(s, a.aba.id, a.s1.id)
        assert (line.year_name, line.places, line.enrolled, line.free, line.applications) == (
            "Primary 4",
            1,
            1,
            0,
            1,
        )
        f = await pl.funnel(s, a.aba.id)
        assert f.counts == {
            "enquiries": 3,
            "visited": 1,
            "applied": 1,
            "offered": 1,
            "accepted": 1,
            "enrolled": 1,
        }
        assert f.ratios["visited"] == 0.333 and f.conversion == 0.333
        lines = {x.name: x for x in await pl.marketing(s, a.aba.id)}
        assert lines["Radio advert"].enrolled == 1
        assert lines["Radio advert"].cost_per_enrolment_minor == 5_000_000
        assert lines["School website"].enquiries == 1 and lines["Not recorded"].enquiries == 1
        d = await pl.dashboard(s, a.aba.id, session_id=a.s1.id)
        assert (d.open_enquiries, d.undecided_applications, d.prospectus_to_send) == (1, 1, 0)
        assert d.trend[-1].enquiries == 3 and d.trend[-1].enrolments == 1
        assert [x.title for x in d.upcoming_events] == ["Spring open day"] and not d.demo
        letters = await pl.letters(s, enquiry_id=e.id)
        assert [x.template_name for x in letters] == ["Open day invitation", "Offer of a place"]
        assert await verify_all_days(s, a.tenant.id)


async def test_waiting_list_points_and_offer_next(sm, world):
    a = await _setup(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        sib = await pl.set_criterion(s, a.aba.id, "sibling", "A brother or sister here", 30)
        near = await pl.set_criterion(s, a.aba.id, "catchment", "Lives within 2 km", 20)
        with pytest.raises(ValidationFailed, match="lower-case"):
            await pl.set_criterion(s, a.aba.id, "Bad Code", "x", 5)
        await pl.set_places(s, a.aba.id, a.s1.id, "P4", 0)
        first = await _apply(s, a, "Early", "Bird", score=90)  # 9 points
        sibling = await _apply(s, a, "Little", "Sister", score=40)  # 30 + 4
        both = await _apply(s, a, "Next", "Door", score=10)  # 30 + 20 + 1
        for x in (first, sibling, both):
            await lrn.move_application(s, x.id, "waitlist")
        with pytest.raises(ValidationFailed, match="evidence"):
            await pl.meet_criterion(s, sibling.id, sib.id, "")
        await pl.meet_criterion(s, sibling.id, sib.id, "Brother in Primary 6")
        await pl.meet_criterion(s, both.id, sib.id, "Sister in Primary 2")
        await pl.meet_criterion(s, both.id, near.id, "Utility bill, Asa Road")
        ranked = await pl.waiting_list(s, a.aba.id, a.s1.id, "P4")
        assert [(x.rank, x.applicant_name, x.points) for x in ranked] == [
            (1, "Next Door", Decimal("51.00")),
            (2, "Little Sister", Decimal("34.00")),
            (3, "Early Bird", Decimal("9.00")),
        ]
        with pytest.raises(Conflict, match="every place"):
            await pl.offer_next(s, a.aba.id, a.s1.id, "P4")
        await pl.set_places(s, a.aba.id, a.s1.id, "P4", 1)
        got = await pl.offer_next(s, a.aba.id, a.s1.id, "P4", offer_days=5)
        assert (got.applicant_name, got.status) == ("Next Door", "offered")
        assert "rank 1, 51.00 points" in got.history[-1]["note"]
        assert [x.applicant_name for x in await pl.waiting_list(s, a.aba.id, a.s1.id)] == [
            "Little Sister",
            "Early Bird",
        ]
        # Retiring a criterion takes its points away.
        await pl.retire_criterion(s, sib.id)
        assert [x.points for x in await pl.waiting_list(s, a.aba.id, a.s1.id)] == [
            Decimal("9.00"),
            Decimal("4.00"),
        ]


async def test_one_school_cannot_reach_another(sm, world):
    a = await _setup(sm, world)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        e = await pl.record_enquiry(s, a.aba.id, _enquiry())
        start = utcnow() + timedelta(days=3)
        ev = await pl.create_event(
            s, a.aba.id, pl.EventIn("tour", "Tour", start, start + timedelta(hours=1), "Gate", 9)
        )
        t = await pl.save_template(
            s, a.aba.id, kind="custom", name="Note", subject="Hello", body="{{child_name}}"
        )
    umu = a.umu.scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg_umu, umu):
        for call in (
            pl.get_enquiry(s, e.id),
            pl.update_enquiry(s, e.id, action="note", note="peek"),
            pl.visits(s, event_id=ev.id),
            pl.send_letter(s, t.id, channel="print", enquiry_id=e.id),
            pl.enquiries(s, a.aba.id),
            pl.dashboard(s, a.aba.id),
        ):
            with pytest.raises(NotFound):
                await call
        mine = await pl.record_enquiry(s, a.umu.id, _enquiry("Obi", "Uche"))
        # Booking another school's event for one's own family is refused too.
        with pytest.raises((NotFound, ValidationFailed)):
            await pl.book_visit(s, pl.VisitIn(mine.id, ev.id, "event"))


async def test_api(client, sm, world):
    from syntegra.platform.captcha import DEV_TOKEN

    a = await _setup(sm, world)

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    head = await login("head@central.example", a.school)
    reg = await login("registrar@central.example", a.school)
    other = await login("registrar@township.example", a.umu.scope_node_id)
    n = iter(range(1000))

    def k(h):
        return h | {"Idempotency-Key": f"k{next(n)}"}

    base = f"/v1/institutions/{a.aba.id}"
    r = await client.post(
        f"{base}/admission-sources",
        json={"name": "Church bulletin", "kind": "advert"},
        headers=k(reg),
    )
    assert r.status_code == 403  # registrars record enquiries; heads set sources
    r = await client.post(
        f"{base}/admission-sources",
        json={"name": "Church bulletin", "kind": "advert", "cost_minor": 1500000},
        headers=k(head),
    )
    assert r.status_code == 201, r.text
    # The website form: the school's name, years and sources, and nothing about families.
    form = (await client.get(f"/v1/public/NG-AB/institutions/{a.aba.id}/enquiry-form")).json()
    assert form["school_name"] == "TEST Central School Aba" and form["sources"] == [
        "Church bulletin"
    ]
    assert {"code": "P4", "name": "Primary 4"} in form["years"]
    assert (
        await client.get(f"/v1/public/NG-XX/institutions/{a.aba.id}/enquiry-form")
    ).status_code == 404
    body = {
        "year_code": "P1",
        "child_given_name": '=HYPERLINK("http://x")',
        "child_family_name": "Obi",
        "guardian_name": "Uju Obi",
        "guardian_phone": "08039990000",
        "heard_about_us": "Church bulletin",
        "prospectus_requested": True,
    }
    url = f"/v1/public/NG-AB/institutions/{a.aba.id}/enquiries"
    r = await client.post(url, json=body)
    assert r.status_code == 422 and "CAPTCHA" in r.text
    r = await client.post(url, json=body | {"captcha_token": DEV_TOKEN})
    assert r.status_code == 201 and r.json()["reference"].startswith("ENQ-"), r.text
    statuses = [
        (await client.post(url, json=body | {"captcha_token": DEV_TOKEN})).status_code
        for _ in range(6)
    ]
    # Six tries a minute from one address, the refused CAPTCHA included: four more get in.
    assert statuses == [201, 201, 201, 201, 429, 429]
    [enq, *_] = (await client.get(f"{base}/enquiries", headers=reg)).json()["items"]
    assert (enq["channel"], enq["source_name"], enq["prospectus_requested"]) == (
        "website",
        "Church bulletin",
        True,
    )
    # Another school's registrar cannot read it by id (no IDOR), nor list this school's.
    assert (await client.get(f"/v1/enquiries/{enq['id']}", headers=other)).status_code == 404
    assert (await client.get(f"{base}/enquiries", headers=other)).status_code in (403, 404)
    r = await client.post(
        f"/v1/enquiries/{enq['id']}/contacted",
        json={"note": "Rang back", "follow_up_on": (today() + timedelta(days=3)).isoformat()},
        headers=k(reg),
    )
    assert r.status_code == 200 and r.json()["status"] == "contacted"
    r = await client.post(f"/v1/enquiries/{enq['id']}/contacted", json={"note": "x"}, headers=reg)
    assert r.status_code == 428  # every POST carries an Idempotency-Key
    start = (utcnow() + timedelta(days=2)).replace(microsecond=0)
    r = await client.post(
        f"{base}/admission-events",
        json={
            "kind": "open_day",
            "title": "Open morning",
            "starts_at": start.isoformat() + "Z",
            "ends_at": (start + timedelta(hours=2)).isoformat() + "Z",
            "location": "Assembly hall",
            "capacity": 40,
        },
        headers=k(reg),
    )
    assert r.status_code == 201, r.text
    ev = r.json()
    r = await client.post(
        "/v1/admission-visits",
        json={"enquiry_id": enq["id"], "event_id": ev["id"], "party_size": 3},
        headers=k(reg),
    )
    assert r.status_code == 201 and r.json()["event_title"] == "Open morning"
    assert (
        await client.get(f"/v1/admission-events/{ev['id']}/visits", headers=other)
    ).status_code == 404
    detail = (await client.get(f"/v1/enquiries/{enq['id']}", headers=reg)).json()
    assert detail["status"] == "visit_booked" and len(detail["visits"]) == 1
    r = await client.post(
        f"{base}/admission-templates",
        json={"kind": "custom", "name": "Bad", "subject": "Hello", "body": "{{nin}}"},
        headers=k(head),
    )
    assert r.status_code == 422 and "unknown merge field nin" in r.text
    fields = (await client.get("/v1/admission-merge-fields", headers=reg)).json()["items"]
    assert {"name": "child_first_name", "means": "The child's first name"} in fields
    # The marketing report as CSV: a cell that looks like a formula is neutralised.
    dash = (await client.get(f"{base}/admission-dashboard", headers=head)).json()
    assert dash["funnel"]["counts"]["enquiries"] == 5 and dash["follow_ups_due"] == 0
    r = await client.post(
        f"{base}/admission-sources",
        json={"name": "=SUM(A1:A9)", "kind": "other"},
        headers=k(head),
    )
    assert r.status_code == 201, r.text
    csv_text = (
        await client.get(f"{base}/admission-marketing", params={"format": "csv"}, headers=head)
    ).text
    assert csv_text.splitlines()[0].startswith("source_id,name,kind,enquiries")
    assert "Church bulletin,advert,5" in csv_text
    assert "'=SUM(A1:A9),other,0" in csv_text and ",=SUM" not in csv_text
    r = await client.put(
        f"{base}/admission-places",
        json={"session_id": str(a.s1.id), "year_code": "P1", "places": 30},
        headers=reg,
    )
    assert r.status_code == 403
    r = await client.put(
        f"{base}/admission-places",
        json={"session_id": str(a.s1.id), "year_code": "P1", "places": 30},
        headers=head,
    )
    assert r.status_code == 200 and r.json()["items"][0]["free"] == 30
    # An application's interview and criteria (not taken for an application move).
    r = await client.post(
        f"/v1/enquiries/{enq['id']}/application",
        json={
            "session_id": str(a.s1.id),
            "date_of_birth": "2020-07-07",
            "sex": "F",
            "guardian_relationship": "mother",
        },
        headers=k(reg),
    )
    assert r.status_code == 201, r.text
    app_id = r.json()["id"]
    # The passport photo first (ADR-064): the registrar adds it; the head, not the registrar,
    # approves it; the file is served only through a signed, short-lived link.
    r = await client.post(
        f"/v1/applications/{app_id}/photo",
        files={"file": ("p.jpg", jpeg(), "image/jpeg")},
        headers=reg,
    )
    assert r.status_code == 201, r.text
    photo_id = r.json()["id"]
    r = await client.post(f"/v1/photos/{photo_id}/decision", json={"approve": True}, headers=k(reg))
    assert r.status_code == 403, r.text
    r = await client.post(
        f"/v1/photos/{photo_id}/decision", json={"approve": True}, headers=k(head)
    )
    assert r.json()["status"] == "approved", r.text
    url = (await client.get(f"/v1/photos/{photo_id}/url", headers=reg)).json()["url"]
    got = await client.get(url)
    assert got.status_code == 200 and got.content[:3] == b"\xff\xd8\xff"
    assert got.headers["cache-control"] == "private, no-store"
    bad = await client.get(url.replace("sig=", "sig=0"))
    assert bad.status_code == 422
    r = await client.post(
        f"/v1/applications/{app_id}/interviews",
        json={"scheduled_at": (start - timedelta(days=1)).isoformat() + "Z", "location": "Office"},
        headers=k(reg),
    )
    assert r.status_code == 201 and r.json()["status"] == "scheduled", r.text
    r = await client.post(
        f"/v1/interviews/{r.json()['id']}/outcome",
        json={"status": "completed", "score": 66},
        headers=k(reg),
    )
    assert r.status_code == 200 and r.json()["score"] == "66.00", r.text
    r = await client.post(
        f"{base}/admission-criteria",
        json={"code": "sibling", "label": "A sibling here", "points": 30},
        headers=k(head),
    )
    assert r.status_code == 200, r.text
    r = await client.post(
        f"/v1/applications/{app_id}/criteria",
        json={"criterion_id": r.json()["id"], "evidence": "Sister in P3"},
        headers=k(reg),
    )
    assert r.status_code == 200 and r.json() == {"met": True}, r.text
    r = await client.post(
        f"/v1/applications/{app_id}/interviews",
        json={"scheduled_at": (start + timedelta(days=1)).isoformat() + "Z", "location": "Office"},
        headers=k(other),
    )
    assert r.status_code == 404  # another school's registrar cannot reach this applicant


async def test_demonstration_admissions_are_marked(sm, world):
    from syntegra.learners import pipeline_demo

    a = await _setup(sm, world)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        out = await pipeline_demo.load_demo(
            s, a.aba.id, a.s1.id, enquiries=40, crypto=CRYPTO, blobs=BLOBS
        )
        assert out.enquiries == 40 and out.applications > 5 and out.events == 4
        again = await pipeline_demo.load_demo(s, a.aba.id, a.s1.id)
        assert again.enquiries == 0  # loaded once per school
        rows = await pl.enquiries(s, a.aba.id, status=None)
        assert len(rows) == 40 and all(r.demo for r in rows)
        assert all(
            r.guardian_phone.startswith("+234700") and r.guardian_email is None for r in rows
        )
        d = await pl.dashboard(s, a.aba.id, session_id=a.s1.id)
        assert d.demo and d.funnel.counts["applied"] == out.applications
        assert sum(m.enquiries for m in d.trend) == 40
        assert all(x.demo for x in await pl.sources(s, a.aba.id))
        assert any(e.demo and e.starts_at > utcnow() for e in await pl.events(s, a.aba.id))
        enrolled = [r for r in rows if r.application_id]
        statuses = [(await lrn.get_application(s, r.application_id)).status for r in enrolled]
        assert "enrolled" in statuses
        assert all(m.demo for m in await lrn.class_list(s, a.p4a.id))  # demo learners only
        for r in enrolled:
            app = await lrn.get_application(s, r.application_id)
            if app.enrolment_id:
                learner = await lrn.get_learner(
                    s, (await lrn.get_enrolment(s, app.enrolment_id)).learner_id
                )
                assert learner.demo
        emails = (await s.execute(select(OutboundEmail))).scalars().all()
        assert emails == []  # nothing is sent to a made-up family
