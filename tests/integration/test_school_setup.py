"""School set-up and integrations (ADR-068): custom fields and values (SMIS-PLT-006), the
school's terminology, saved lists, the user's language (SMIS-PLT-007), and read-only API keys
with the integration API (SMIS-PLT-004, PLT-009)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import update

from syntegra.assessment import api as ass
from syntegra.attendance import api as att
from syntegra.core.clock import utcnow
from syntegra.core.context import RequestContext, use_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailed
from syntegra.integrations import api as integ
from syntegra.integrations.models import ApiKey
from syntegra.learners import api as lrn
from syntegra.schoolsetup import api as setup
from tests.integration.test_attendance_exams import TERM_START, _class, _score_all, friday, marks  # noqa: F401
from tests.integration.test_learners import _user, pupil
from tests.integration.test_lessons_absence import _maths
from tests.integration.test_staff import CRYPTO, as_

FRI = date(2026, 11, 20)


async def _login(client, name, scope):
    r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
    return {"Authorization": f"Bearer {r.json()['access_token']}", "X-Scope-Node-Id": str(scope)}


async def test_custom_fields_and_values(sm, world, monkeypatch):
    a = await _class(sm, world)
    k = a.kids
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        assert await setup.fields(s, a.aba.id, "learner") == []
        house = await setup.add_field(
            s, a.aba.id, setup.FieldIn("learner", "  House ", "choice", ["Red", "Blue", " "])
        )
        assert (house.code, house.label, house.choices) == ("house", "House", ["Red", "Blue"])
        bus = await setup.add_field(s, a.aba.id, setup.FieldIn("learner", "Bus route", "text"))
        fee = await setup.add_field(
            s, a.aba.id, setup.FieldIn("learner", "Locker deposit", "number", required=True)
        )
        joined = await setup.add_field(s, a.aba.id, setup.FieldIn("learner", "Joined club", "date"))
        meds = await setup.add_field(
            s, a.aba.id, setup.FieldIn("learner", "Takes medication", "yesno", sensitive=True)
        )
        # The same name twice gets its own code; staff fields are separate.
        await setup.add_field(s, a.aba.id, setup.FieldIn("staff", "House", "text"))
        for bad, match in (
            (setup.FieldIn("learner", "X", "text"), "2 to 80"),
            (setup.FieldIn("learner", "Shoe", "colour"), "text, a number"),
            (setup.FieldIn("pupil", "Shoe", "text"), "learner or staff"),
            (setup.FieldIn("learner", "Shoe", "choice", ["one"]), "2 to 30"),
            (setup.FieldIn("learner", "Shoe", "choice", ["a", "A"]), "listed twice"),
            (setup.FieldIn("learner", "Shoe", "choice", ["a", "b" * 61]), "at most 60"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await setup.add_field(s, a.aba.id, bad)
        with pytest.raises(Conflict, match="already a field called"):
            await setup.add_field(s, a.aba.id, setup.FieldIn("learner", "house", "text"))
        monkeypatch.setattr(setup, "MAX_FIELDS", 5)
        with pytest.raises(Conflict, match="at most 5 fields"):
            await setup.add_field(s, a.aba.id, setup.FieldIn("learner", "Sixth", "text"))
        await setup.change_field(s, bus.id, setup.FieldChange(active=False))
        extra = await setup.add_field(s, a.aba.id, setup.FieldIn("learner", "Sixth", "text"))
        with pytest.raises(Conflict, match="at most 5 fields"):
            await setup.change_field(s, bus.id, setup.FieldChange(active=True))
        await setup.change_field(s, extra.id, setup.FieldChange(active=False))
        monkeypatch.setattr(setup, "MAX_FIELDS", 40)
        await setup.change_field(s, bus.id, setup.FieldChange(active=True, position=9))
        # Codes are unique even when a name comes back after a rename.
        renamed = await setup.change_field(s, extra.id, setup.FieldChange(label="Sixth form"))
        assert renamed.label == "Sixth form" and renamed.code == "sixth"
        with pytest.raises(Conflict, match="already a field called"):
            await setup.change_field(s, extra.id, setup.FieldChange(label="Bus route"))
        with pytest.raises(ValidationFailed, match="only a list of choices"):
            await setup.change_field(s, bus.id, setup.FieldChange(choices=["a", "b"]))
        again = await setup.add_field(s, a.aba.id, setup.FieldIn("learner", "Sixth", "text"))
        assert again.code == "sixth_2"
        # Values: each kind in its fixed form; refused as a whole if one is wrong.
        got = await setup.set_values(
            s, a.aba.id, "learner", k[0],
            {house.id: "red", bus.id: "Aba  Road", fee.id: "1,500.50", joined.id: "2026-09-14",
             meds.id: "Y"},
            see_sensitive=True,
        )  # fmt: skip
        by = {v.code: v.value for v in got}
        assert by == {"house": "Red", "bus_route": "Aba Road", "locker_deposit": "1500.5",
                      "joined_club": "2026-09-14", "takes_medication": "yes",
                      "sixth_2": None}  # fmt: skip
        for raw, fid, match in (
            ("green", house.id, "choose one of Red, Blue"),
            ("lots", fee.id, "write a number"),
            ("Infinity", fee.id, "write a number"),
            ("10000000000000", fee.id, "write a number"),
            ("14/09/2026", joined.id, "YYYY-MM-DD"),
            ("maybe", meds.id, "yes or no"),
            ("x" * 501, bus.id, "at most 500"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await setup.set_values(s, a.aba.id, "learner", k[0], {fid: raw}, see_sensitive=True)
        with pytest.raises(ValidationFailed, match="Locker deposit is required"):
            await setup.set_values(s, a.aba.id, "learner", k[0], {fee.id: " "}, see_sensitive=True)
        with pytest.raises(Forbidden, match="kept by the office"):
            await setup.set_values(
                s, a.aba.id, "learner", k[0], {meds.id: "no"}, see_sensitive=False
            )
        with pytest.raises(NotFound, match="field not found"):
            await setup.set_values(
                s, a.aba.id, "learner", k[0], {extra.id: "x"}, see_sensitive=True
            )  # switched off
        cleared = await setup.set_values(
            s, a.aba.id, "learner", k[0], {bus.id: None, meds.id: "no", joined.id: ""},
            see_sensitive=True,
        )  # fmt: skip
        assert {v.code: v.value for v in cleared}["bus_route"] is None
        assert {v.code: v.value for v in cleared}["takes_medication"] == "no"
        # Clearing what was never recorded is no change.
        await setup.set_values(s, a.aba.id, "learner", k[1], {bus.id: None}, see_sensitive=True)
        teacher_view = await setup.values(s, a.aba.id, "learner", k[0], see_sensitive=False)
        assert "takes_medication" not in {v.code for v in teacher_view}
        # A choice still recorded cannot be taken away; an unused one can.
        with pytest.raises(Conflict, match="Red is still recorded"):
            await setup.change_field(s, house.id, setup.FieldChange(choices=["Blue", "Green"]))
        changed = await setup.change_field(
            s, house.id, setup.FieldChange(choices=["Red", "Green"], required=False)
        )
        assert changed.choices == ["Red", "Green"] and changed.used == 1
        listed = await setup.fields(s, a.aba.id, "learner")
        assert [f.label for f in listed][-2:] == ["Bus route", "Sixth"]  # moved to position 9
        assert [f.label for f in await setup.fields(s, a.aba.id, "staff")] == ["House"]
        assert len(await setup.fields(s, a.aba.id, "learner", active_only=True)) == 6
        with pytest.raises(NotFound, match="field not found"):
            await setup.field_school(s, a.p4a.id)
    # Another school never sees these fields.
    async with sm() as s, s.begin(), as_(a, scope=a.umu.scope_node_id):
        with pytest.raises(NotFound):
            await setup.fields(s, a.aba.id, "learner")


async def test_http_fields_terminology_and_language(client, sm, world):
    a = await _class(sm, world, n=2)
    head = await _login(client, "head@central.example", a.school)
    ada = await _login(client, "ada@central.example", a.school)
    reg = await _login(client, "registrar@central.example", a.school)
    other = await _login(client, "registrar@township.example", a.umu.scope_node_id)
    url = f"/v1/institutions/{a.aba.id}/custom-fields"
    body = {"entity": "learner", "label": "Allergies", "kind": "text", "sensitive": True}
    r = await client.post(url, json=body, headers=ada | {"Idempotency-Key": "f0"})
    assert r.status_code == 403, r.text
    r = await client.post(url, json=body, headers=head | {"Idempotency-Key": "f1"})
    assert r.status_code == 201, r.text
    allergies = r.json()["id"]
    r = await client.post(url, json=body, headers=head | {"Idempotency-Key": "f1"})
    assert r.status_code == 201 and r.json()["id"] == allergies  # replayed, not added twice
    r = await client.post(
        url,
        json={"entity": "learner", "label": "House", "kind": "choice", "choices": ["Red", "Blue"]},
        headers=head | {"Idempotency-Key": "f2"},
    )  # fmt: skip
    house = r.json()["id"]
    assert (await client.get(url, headers=other)).status_code == 404
    assert len((await client.get(url, headers=ada)).json()["items"]) == 2
    r = await client.patch(
        f"/v1/custom-fields/{house}", json={"label": "Sports house"}, headers=ada
    )
    assert r.status_code == 403
    r = await client.patch(
        f"/v1/custom-fields/{house}", json={"label": "Sports house"}, headers=head
    )
    assert r.status_code == 200 and r.json()["label"] == "Sports house"
    kid = a.kids[0]
    vurl = f"/v1/learners/{kid}/custom-values"
    r = await client.put(vurl, json={"values": {house: "blue", allergies: "Peanuts"}}, headers=reg)
    assert r.status_code == 200, r.text
    # Ada (a teacher) sees the house but not the sensitive allergies, and cannot change values.
    r = await client.get(vurl, headers=ada)
    assert r.status_code == 200 and not r.json()["can_edit"]
    assert [(v["label"], v["value"]) for v in r.json()["items"]] == [("Sports house", "Blue")]
    assert (await client.put(vurl, json={"values": {house: "red"}}, headers=ada)).status_code == 403
    assert (await client.get(vurl, headers=other)).status_code == 404
    r = await client.get(vurl, headers=reg)
    assert {v["label"]: v["value"] for v in r.json()["items"]}["Allergies"] == "Peanuts"
    # Staff records: Ada's own staff record, through the people who manage staff.
    surl = f"/v1/staff/{a.t1.id}/custom-values"
    r = await client.post(
        url, json={"entity": "staff", "label": "Locker", "kind": "number"},
        headers=head | {"Idempotency-Key": "f3"},
    )  # fmt: skip
    locker = r.json()["id"]
    r = await client.put(surl, json={"values": {locker: "12"}}, headers=head)
    assert r.status_code == 200 and r.json()["items"][0]["value"] == "12", r.text
    assert (await client.get(surl, headers=head)).json()["items"][0]["value"] == "12"
    assert (await client.get(surl, headers=other)).status_code == 404
    # A learner who has left has no school fields.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        e = (await lrn.get_learner(s, a.kids[1])).current
        await lrn.end_enrolment(s, e.id, status="withdrawn", reason="Moved away")
    r = await client.get(f"/v1/learners/{a.kids[1]}/custom-values", headers=reg)
    assert r.status_code == 409 and "not at a school" in r.text
    # Terminology: the head renames; everyone at the school sees it in /v1/me.
    turl = f"/v1/institutions/{a.aba.id}/terminology"
    r = await client.put(turl, json={"terms": {"class": "Form"}}, headers=ada)
    assert r.status_code == 403
    r = await client.put(
        turl, json={"terms": {"class": "Form", "head": "Principal", "term": "Term"}}, headers=head
    )
    assert r.status_code == 200, r.text
    terms = {t["term"]: t for t in r.json()["items"]}
    assert terms["class"]["label"] == "Form" and terms["class"]["changed"]
    assert not terms["term"]["changed"]  # the platform's own word stays the default
    me = (await client.get("/v1/me", headers=ada)).json()
    assert me["terms"] == {"class": "Form", "head": "Principal"} and me["locale"] == "en"
    assert len((await client.get(turl, headers=ada)).json()["items"]) == 12
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(ValidationFailed, match="no term 'pupil'"):
            await setup.set_terminology(s, a.aba.id, {"pupil": "Scholar"})
        with pytest.raises(ValidationFailed, match="at most 40"):
            await setup.set_terminology(s, a.aba.id, {"house": "x" * 41})
        back = await setup.set_terminology(s, a.aba.id, {"class": "", "head": "Proprietor"})
        assert {t.term: t.label for t in back}["class"] == "Class"
        assert {t.term: t.label for t in back}["head"] == "Proprietor"
    # Language: each user chooses; English is the default.
    r = await client.put("/v1/me/locale", json={"locale": "ha"}, headers=ada)
    assert r.status_code == 200
    assert (await client.get("/v1/me", headers=ada)).json()["locale"] == "ha"
    assert (
        await client.put("/v1/me/locale", json={"locale": "de"}, headers=ada)
    ).status_code == 422
    await client.put("/v1/me/locale", json={"locale": "en"}, headers=ada)
    assert (await client.get("/v1/me", headers=ada)).json()["locale"] == "en"
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        from syntegra.iam import api as iam

        with pytest.raises(ValidationFailed, match="one of en"):
            await iam.set_locale(s, a.ada, "xx")


async def test_saved_lists(client, sm, world, monkeypatch):
    a = await _class(sm, world, n=4)
    k = a.kids
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        house = await setup.add_field(
            s, a.aba.id, setup.FieldIn("learner", "House", "choice", ["Red", "Blue"])
        )
        secret = await setup.add_field(
            s, a.aba.id, setup.FieldIn("learner", "Medical", "text", sensitive=True)
        )
        staff_f = await setup.add_field(s, a.aba.id, setup.FieldIn("staff", "Locker", "text"))
        for kid, h in zip(k, ("Red", "Blue", "Red", "Blue")):
            await setup.set_values(s, a.aba.id, "learner", kid, {house.id: h}, see_sensitive=True)
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        mine = await setup.create_list(
            s, a.aba.id, setup.ListIn("Choir", "static", learner_ids=[k[0], k[2]])
        )
        assert (mine.size, mine.mine, mine.shared) == (2, True, False)
        reds = await setup.create_list(
            s, a.aba.id,
            setup.ListIn("Red house girls", "filter",
                         {"year_codes": ["P4", " "], "class_ids": [str(a.p4a.id)],
                          "field_id": str(house.id), "field_value": "red"}, shared=True),
        )  # fmt: skip
        assert reds.criteria["field_value"] == "Red" and reds.size == 2
        sexes = {r.learner_id: r.sex for r in await lrn.school_roll(s, a.aba.id)}
        by_sex = await setup.create_list(s, a.aba.id, setup.ListIn("Boys", "filter", {"sex": "M"}))
        assert by_sex.size == sum(1 for v in sexes.values() if v == "M")
        for data, match in (
            (setup.ListIn("x", "static"), "2 to 80"),
            (setup.ListIn("Bad", "group"), "picked by hand"),
            (setup.ListIn("Bad", "filter", {}), "at least one thing"),
            (setup.ListIn("Bad", "filter", {"colour": "red"}), "a filter has"),
            (setup.ListIn("Bad", "filter", {"sex": "X"}), "M or F"),
            (setup.ListIn("Bad", "filter", {"class_ids": ["nope"]}), "not one of the school's"),
            (setup.ListIn("Bad", "filter", {"field_id": "nope"}), "not one of the school's"),
            (setup.ListIn("Bad", "filter", {"field_id": str(secret.id), "field_value": "x"}),
             "sensitive"),
            (setup.ListIn("Bad", "filter", {"field_id": str(staff_f.id), "field_value": "x"}),
             "learner fields"),
            (setup.ListIn("Bad", "static", learner_ids=[a.t1.id]), "not on the school's roll"),
        ):  # fmt: skip
            with pytest.raises(ValidationFailed, match=match):
                await setup.create_list(s, a.aba.id, data)
        monkeypatch.setattr(setup, "MAX_STATIC", 1)
        with pytest.raises(ValidationFailed, match="at most 1 learners"):
            await setup.create_list(s, a.aba.id, setup.ListIn("Big", "static", learner_ids=k[:2]))
        with pytest.raises(ValidationFailed, match="at most 1 learners"):
            await setup.change_list(s, mine.id, setup.ListChange(add=[k[1]]))
        monkeypatch.setattr(setup, "MAX_STATIC", 2000)
        monkeypatch.setattr(setup, "MAX_LISTS", 3)
        with pytest.raises(Conflict, match="at most 3 lists"):
            await setup.create_list(s, a.aba.id, setup.ListIn("Fourth", "static"))
        monkeypatch.setattr(setup, "MAX_LISTS", 100)
        grown = await setup.change_list(
            s, mine.id, setup.ListChange(name="Choir (all)", add=[k[1], k[0]], remove=[k[2]])
        )
        assert (grown.name, grown.size) == ("Choir (all)", 2)
        with pytest.raises(ValidationFailed, match="follows the roll"):
            await setup.change_list(s, reds.id, setup.ListChange(add=[k[1]]))
        with pytest.raises(ValidationFailed, match="has learners, not a filter"):
            await setup.change_list(s, mine.id, setup.ListChange(criteria={"sex": "F"}))
        blues = await setup.change_list(
            s, reds.id,
            setup.ListChange(criteria={"field_id": str(house.id), "field_value": "Blue"}),
        )  # fmt: skip
        assert blues.size == 2
        await setup.change_list(s, mine.id, setup.ListChange(add=[k[2]]))
        await setup.change_list(s, mine.id, setup.ListChange(remove=[k[2]]))
        opened = await setup.open_list(s, mine.id)
        assert {x.learner_id for x in opened.learners} == {k[0], k[1]}
        assert len(await setup.lists(s, a.aba.id)) == 3
        await setup.change_list(s, by_sex.id, setup.ListChange(shared=True))
    # The head sees Ada's shared lists, not her private one, and cannot change them.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        seen = {x.name: x for x in await setup.lists(s, a.aba.id)}
        assert set(seen) == {"Red house girls", "Boys"} and not seen["Boys"].mine
        with pytest.raises(NotFound):
            await setup.open_list(s, mine.id)
        with pytest.raises(Forbidden, match="only the list's owner"):
            await setup.change_list(s, reds.id, setup.ListChange(name="Mine now"))
        with pytest.raises(Forbidden, match="only the list's owner"):
            await setup.delete_list(s, reds.id)
    async with sm() as s, s.begin():
        with use_context(RequestContext(a.tenant.id, a.school, None)), pytest.raises(Forbidden):
            await setup.lists(s, a.aba.id)
    # A pupil in no class yet: on the roll for the office, not for Ada (her own classes only).
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        new = (
            await lrn.register_direct(
                s, CRYPTO, a.aba.id, pupil("Ngozi", "Ibe", guardian_phone="08031110009"),
                lrn.EnrolIn(a.s1.id, "P4", starts_on=TERM_START),
            )
        ).learner_id  # fmt: skip
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await setup.set_values(s, a.aba.id, "learner", new, {house.id: "Blue"}, see_sensitive=True)
    ada = await _login(client, "ada@central.example", a.school)
    reg = await _login(client, "registrar@central.example", a.school)
    r = await client.get(f"/v1/institutions/{a.aba.id}/roll", headers=reg)
    assert len(r.json()["items"]) == 5
    r = await client.get(f"/v1/institutions/{a.aba.id}/roll", headers=ada)
    assert len(r.json()["items"]) == 4 and str(new) not in r.text
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        await _user(s, a, "senco@central.example", "SENCO", a.school)
    senco = await _login(client, "senco@central.example", a.school)
    r = await client.get(f"/v1/institutions/{a.aba.id}/roll", headers=senco)
    assert len(r.json()["items"]) == 5  # sees every learner, without registering them
    assert (await client.get(f"/v1/learners/{new}/custom-values", headers=ada)).status_code == 404
    assert (await client.get(f"/v1/learners/{k[0]}/custom-values", headers=ada)).status_code == 200
    r = await client.get(f"/v1/lists/{blues.id}", headers=ada)
    assert str(new) not in r.text and len(r.json()["learners"]) == 2
    r = await client.get(f"/v1/lists/{blues.id}", headers=reg)
    assert len(r.json()["learners"]) == 3  # shared; the office sees the whole roll
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/lists",
        json={"name": "Stray", "kind": "static", "learner_ids": [str(new)]},
        headers=ada | {"Idempotency-Key": "l0"},
    )
    assert r.status_code == 422 and "not on the school's roll" in r.text
    # Over HTTP, with CSV for spreadsheets; another school cannot reach the list.
    other = await _login(client, "registrar@township.example", a.umu.scope_node_id)
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/lists",
        json={"name": "P4 =trouble", "kind": "filter", "criteria": {"year_codes": ["P4"]}},
        headers=ada | {"Idempotency-Key": "l1"},
    )
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    again = await client.post(
        f"/v1/institutions/{a.aba.id}/lists",
        json={"name": "P4 =trouble", "kind": "filter", "criteria": {"year_codes": ["P4"]}},
        headers=ada | {"Idempotency-Key": "l1"},
    )
    assert again.json()["id"] == lid  # replayed, not saved twice
    r = await client.post(
        f"/v1/institutions/{a.aba.id}/lists",
        json={"name": "Picked", "kind": "static", "learner_ids": [str(k[3])], "shared": True},
        headers=ada | {"Idempotency-Key": "l2"},
    )
    picked = r.json()["id"]
    r = await client.get(f"/v1/lists/{lid}", headers=ada)
    assert r.status_code == 200 and len(r.json()["learners"]) == 4
    r = await client.get(f"/v1/institutions/{a.aba.id}/roll", headers=ada)
    assert r.status_code == 200 and len(r.json()["items"]) == 4
    assert (await client.get(f"/v1/institutions/{a.aba.id}/roll", headers=other)).status_code == 404
    r = await client.get(f"/v1/lists/{picked}?format=csv", headers=ada)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.splitlines()[0].startswith("learner_number,") and len(r.text.splitlines()) == 2
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        v = (await lrn.get_learner(s, k[3])).current
        await lrn.end_enrolment(s, v.id, status="withdrawn", reason="Moved")
    r = await client.get(f"/v1/lists/{picked}?format=csv", headers=ada)
    assert r.text == ""  # left the roll: the list follows it
    r = await client.get(f"/v1/institutions/{a.aba.id}/lists", headers=ada)
    assert r.status_code == 200 and len(r.json()["items"]) == 5
    r = await client.patch(f"/v1/lists/{picked}", json={"add": [str(k[0])]}, headers=ada)
    assert r.status_code == 200 and r.json()["size"] == 1
    assert (await client.get(f"/v1/lists/{lid}", headers=other)).status_code == 404
    assert (
        await client.get(f"/v1/institutions/{a.aba.id}/lists", headers=other)
    ).status_code == 404
    r = await client.patch(f"/v1/lists/{lid}", json={"shared": True, "name": "P4"}, headers=ada)
    assert r.status_code == 200 and r.json()["shared"]
    r = await client.patch(f"/v1/lists/{lid}", json={"criteria": {"sex": "F"}}, headers=ada)
    assert r.status_code == 200 and r.json()["criteria"] == {"sex": "F"}
    assert (await client.delete(f"/v1/lists/{lid}", headers=ada)).status_code == 204
    assert (await client.get(f"/v1/lists/{lid}", headers=ada)).status_code == 404


async def test_api_keys_and_the_integration_api(client, sm, world, friday, monkeypatch):  # noqa: F811
    a = await _class(sm, world, n=3)
    k = a.kids
    subjects = await _maths(sm, a)
    mth = subjects["MTH"]
    async with sm() as s, s.begin(), as_(a, a.ada, a.school):
        await att.take_register(s, a.p4a.id, FRI, "am", marks(k, "present", "late", "absent"))
        await _score_all(s, a, [mth], [70, 60, 50])
        await ass.submit(s, mth, a.term1.id)
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await ass.approve(s, mth, a.term1.id)
    head = await _login(client, "head@central.example", a.school)
    ada = await _login(client, "ada@central.example", a.school)
    other = await _login(client, "registrar@township.example", a.umu.scope_node_id)
    url = f"/v1/institutions/{a.aba.id}/api-keys"
    body = {"name": "School website", "scopes": ["learners:read", "attendance:read"]}
    assert (await client.post(url, json=body, headers=ada)).status_code == 403
    assert (await client.post(url, json=body, headers=other)).status_code == 404
    r = await client.post(url, json=body, headers=head)
    assert r.status_code == 201, r.text
    secret = r.json()["secret"]
    kid = r.json()["key"]["id"]
    assert secret.startswith("sk_") and r.json()["key"]["live"]
    listed = (await client.get(url, headers=head)).json()["items"]
    assert len(listed) == 1 and "secret" not in listed[0] and "secret_hash" not in listed[0]
    full = await client.post(
        url, json={"name": "Power BI", "scopes": ["staff:read", "results:read"], "days": 30},
        headers=head,
    )  # fmt: skip
    bi = full.json()["secret"]
    key = {"X-Api-Key": secret}
    r = await client.get("/v1/integration/learners", headers=key)
    assert r.status_code == 200 and r.json()["count"] == 3, r.text
    row = r.json()["items"][0]
    assert set(row) == {"learner_number", "admission_number", "surname", "first_name", "sex",
                        "date_of_birth", "year", "class", "demo"}  # fmt: skip
    r = await client.get(f"/v1/integration/attendance?on={FRI.isoformat()}", headers=key)
    assert sorted(m["status"] for m in r.json()["items"]) == ["absent", "late", "present"]
    r = await client.get("/v1/integration/learners?format=csv", headers=key)
    assert r.headers["content-type"].startswith("text/csv") and len(r.text.splitlines()) == 4
    # Each key reads only what it names.
    r = await client.get("/v1/integration/staff", headers=key)
    assert r.status_code == 403 and "cannot read staff" in r.text
    r = await client.get("/v1/integration/staff", headers={"X-Api-Key": bi})
    assert r.status_code == 200 and r.json()["count"] >= 1
    r = await client.get(f"/v1/integration/results?term_id={a.term1.id}", headers={"X-Api-Key": bi})
    assert r.status_code == 200 and r.json()["count"] == 3, r.text
    assert {x["subject"] for x in r.json()["items"]} == {"Mathematics"}  # only approved sheets
    # Wrong, malformed and missing keys are refused alike.
    for bad in (None, "nope", "sk_only", secret[:-2] + "xx", "sk_ffffffffffff_secret"):
        h = {"X-Api-Key": bad} if bad else {}
        r = await client.get("/v1/integration/learners", headers=h)
        assert r.status_code == 401 and "missing, wrong, expired or revoked" in r.text
    # Use is counted; revoking stops the key at once.
    listed = {x["name"]: x for x in (await client.get(url, headers=head)).json()["items"]}
    assert listed["School website"]["uses"] == 3 and listed["School website"]["last_used_at"]
    assert (await client.post(f"/v1/api-keys/{kid}/revoke", headers=ada)).status_code == 403
    r = await client.post(f"/v1/api-keys/{kid}/revoke", headers=head)
    assert r.status_code == 200 and not r.json()["live"]
    assert (await client.post(f"/v1/api-keys/{kid}/revoke", headers=head)).status_code == 200
    assert (await client.get("/v1/integration/learners", headers=key)).status_code == 401
    # An expired key is refused.
    async with sm() as s, s.begin():
        await s.execute(
            update(ApiKey)
            .where(ApiKey.name == "Power BI")
            .values(expires_at=utcnow() - timedelta(minutes=1))
            .execution_options(syntegra_platform_bypass=True)
        )
    assert (await client.get("/v1/integration/staff", headers={"X-Api-Key": bi})).status_code == 401
    # Rules on issuing.
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        for data, match in (
            (integ.KeyIn("x", ["learners:read"]), "3 to 80"),
            (integ.KeyIn("Website", []), "one or more of"),
            (integ.KeyIn("Website", ["write:all"]), "one or more of"),
            (integ.KeyIn("Website", ["learners:read"], days=400), "1 to 366 days"),
        ):
            with pytest.raises(ValidationFailed, match=match):
                await integ.issue(s, a.aba.id, data)
        monkeypatch.setattr(integ, "MAX_KEYS", 0)
        with pytest.raises(Conflict, match="at most 0 live keys"):
            await integ.issue(s, a.aba.id, integ.KeyIn("Website", ["learners:read"]))
        with pytest.raises(NotFound, match="key not found"):
            await integ.key_school(s, a.p4a.id)
        with pytest.raises(Unauthenticated):
            await integ.authenticate(s, None)
    # A key never reaches beyond its school, whatever is asked.
    async with sm() as s, s.begin(), as_(a, scope=a.umu.scope_node_id):
        with pytest.raises(NotFound):
            await integ.keys(s, a.aba.id)


def test_csv_cells_are_not_formulas():
    from syntegra.web.routers.school_setup import _cell

    assert [_cell(v) for v in ("=SUM(A1)", "+1", "-2", "@x", "Ada", 3, None)] == [
        "'=SUM(A1)",
        "'+1",
        "'-2",
        "'@x",
        "Ada",
        3,
        None,
    ]
