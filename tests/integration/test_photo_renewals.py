"""Passport photos after registration (ADR-066): staff photos at appointment, renewal of
learners' and staff photos with approval by someone other than the uploader, the school's photo
status, the daily renewal reminders, and isolation between schools."""

import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from syntegra.core.clock import today
from syntegra.core.errors import Conflict, Forbidden
from syntegra.hr import api as hr
from syntegra.notifications.models import Notification
from syntegra.platform import photo_care, photos
from syntegra.platform.models import Photo
from syntegra.platform.scanning import DevScanner
from tests.integration.test_attendance_exams import _class
from tests.integration.test_learners import _user
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import _person, as_
from tests.photo_helpers import BLOBS, jpeg


def _upload() -> photos.Upload:
    return photos.Upload(BLOBS, DevScanner(), jpeg())


async def _age(sm, photo_id: uuid.UUID, valid_until) -> None:
    """Make a photo older than it is (the renewal dates come from the upload date)."""
    async with sm() as s, s.begin():
        await s.execute(
            update(Photo)
            .where(Photo.id == photo_id)
            .values(valid_until=valid_until)
            .execution_options(syntegra_platform_bypass=True)
        )


async def test_staff_photos_status_and_renewal_reminders(sm, world):
    a = await _class(sm, world, n=2)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        hr2 = await _user(s, a, "hr2@asubeb.example", "HRO", a.asubeb)
    # A teacher appointed with their photo; another (bulk-loaded) without one.
    async with sm() as s, s.begin(), as_(a, a.hro):
        pid = await _person(s, "Ngozi", "Ibe")
        ngozi = await hr.appoint(
            s,
            hr.AppointmentIn(
                person_id=pid, category="teaching", position="Classroom teacher",
                start_date=today() - timedelta(days=30), institution_id=a.aba.id,
                grade_level=8, step=2, salary_structure="CONPSS",
            ),
            _upload(),
        )  # fmt: skip
        pending = await photos.pending(s, "staff", ngozi.id)
        assert pending is not None and pending.valid_until == photos._plus_years(today(), 2)
        # Maker-checker: the HR officer who uploaded it cannot approve it.
        with pytest.raises(Forbidden, match="other than the uploader"):
            await photos.decide(s, pending.id, approve=True, reason=None)
    async with sm() as s, s.begin(), as_(a, hr2):
        with pytest.raises(Exception, match="give the reason"):
            await photos.decide(s, pending.id, approve=False, reason=" ")
        ok = await photos.decide(s, pending.id, approve=True, reason=None)
        assert ok.status == "approved"
    # The school's status: learners (photos carried from applications; these two have none)
    # and staff (Ada has none yet; Ngozi is current).
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        st = await photo_care.institution_status(s, a.aba.id)
        assert st.learners["missing"] == 2 and st.learners["current"] == 0
        assert st.staff["current"] == 1 and st.staff["missing"] >= 1
        assert st.rows[0].state == "missing"  # the ones to act on come first
        with pytest.raises(Conflict, match="approved passport photograph"):
            await photo_care.require_current(s, "learner", a.kids[0])
        await photo_care.require_current(s, "staff", ngozi.id)
    # The registrar renews a learner's photo; the head approves it.
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        lp = await photos.store(
            s, BLOBS, DevScanner(), subject_type="learner", subject_id=a.kids[0],
            scope_node_id=a.school, data=jpeg(),
        )  # fmt: skip
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        await photos.decide(s, lp.id, approve=True, reason=None)
    # Time passes: the learner's photo is due in 30 days; Ngozi's expired yesterday.
    await _age(sm, lp.id, today() + timedelta(days=30))
    await _age(sm, ok.id, today() - timedelta(days=1))
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        st = await photo_care.institution_status(s, a.aba.id)
        assert (st.learners["due"], st.staff["overdue"]) == (1, 1)
        with pytest.raises(Conflict, match="expired"):
            await photo_care.require_current(s, "staff", ngozi.id)
    # The daily reminders: the child's mother; Ngozi (once she has an account) and HR.
    mum = await _mother_account(sm, a, a.kids[0], "mum.eze@example.com")
    async with sm() as s, s.begin(), as_(a, scope=root):
        ngozi_u = await _user(s, a, "ngozi@central.example", "TCH", a.school)
        from syntegra.iam.models import AppUser

        await s.execute(update(AppUser).where(AppUser.id == ngozi_u).values(person_id=pid))
    async with sm() as s, s.begin(), as_(a, scope=root):
        out = await photo_care.renewal_sweep(s)
        assert (out.learners, out.staff) == (1, 1)
        again = await photo_care.renewal_sweep(s)
        assert again.reminded == 0  # at most once every 30 days
        later = await photo_care.renewal_sweep(s, on=today() + timedelta(days=31))
        assert later.reminded == 2
    async with sm() as s:
        told = {
            (n.user_id, n.title)
            for n in (
                await s.execute(select(Notification).where(Notification.category == "photos"))
            ).scalars()
        }
    assert (mum, "Your child's school photo needs renewing") in told
    assert (ngozi_u, "Your staff photo needs renewing") in told
    assert (a.hro, "A staff photo needs renewing") in told
    assert (hr2, "A staff photo needs renewing") in told
    assert not any(u == a.reg for u, _ in told)  # registrars do not manage staff


async def test_http_photos_and_isolation(client, sm, world):
    a = await _class(sm, world, n=1)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        await _user(s, a, "hr2@asubeb.example", "HRO", a.asubeb)
    async with sm() as s, s.begin(), as_(a, a.hro):
        pid = await _person(s, "Obiora", "Nnaji")

    async def login(name, scope=None):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        return h | ({"X-Scope-Node-Id": str(scope)} if scope else {})

    hro = await login("hr@asubeb.example", a.asubeb)
    hr2 = await login("hr2@asubeb.example", a.asubeb)
    reg = await login("registrar@central.example", a.school)
    head = await login("head@central.example", a.school)
    other = await login("registrar@township.example", a.umu.scope_node_id)
    n = iter(range(100))

    def k(h):
        return h | {"Idempotency-Key": f"p{next(n)}"}

    body = {
        "person_id": str(pid), "category": "teaching", "position": "Classroom teacher",
        "start_date": str(today()), "institution_id": str(a.aba.id), "grade_level": 7,
        "step": 1, "salary_structure": "conpss",
    }  # fmt: skip
    r = await client.post(
        "/v1/staff",
        data={"data": json.dumps(body)},
        files={"photo": ("p.jpg", jpeg(900, 600), "image/jpeg")},
        headers=k(hro),
    )
    assert r.status_code == 422 and "portrait" in r.text  # the photo rule applies
    r = await client.post(
        "/v1/staff",
        data={"data": json.dumps(body)},
        files={"photo": ("p.jpg", jpeg(), "image/jpeg")},
        headers=k(hro),
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    got = (await client.get(f"/v1/staff/{sid}/photos", headers=hro)).json()
    assert got["current"] is None and got["pending"]["status"] == "pending"
    # Registrars do not decide on staff photos; the uploader cannot; another HR officer can.
    pend = got["pending"]["id"]
    r = await client.post(f"/v1/photos/{pend}/decision", json={"approve": True}, headers=k(reg))
    assert r.status_code == 403
    r = await client.post(f"/v1/photos/{pend}/decision", json={"approve": True}, headers=k(hro))
    assert r.status_code == 403 and "uploader" in r.text
    r = await client.post(f"/v1/photos/{pend}/decision", json={"approve": True}, headers=k(hr2))
    assert r.json()["status"] == "approved", r.text
    # Another school sees neither the staff member's nor the learner's photos.
    assert (await client.get(f"/v1/staff/{sid}/photos", headers=other)).status_code in (403, 404)
    kid = a.kids[0]
    r = await client.post(
        f"/v1/learners/{kid}/photo", files={"file": ("k.png", jpeg(), "image/jpeg")}, headers=other
    )
    assert r.status_code == 404
    r = await client.post(
        f"/v1/learners/{kid}/photo", files={"file": ("k.jpg", jpeg(), "image/jpeg")}, headers=reg
    )
    assert r.status_code == 201, r.text
    lp = r.json()["id"]
    assert (await client.get(f"/v1/photos/{lp}/url", headers=other)).status_code == 404
    r = await client.post(f"/v1/photos/{lp}/decision", json={"approve": True}, headers=k(head))
    assert r.json()["status"] == "approved"
    # The school's photo status: the registrar sees learners, not staff.
    st = (await client.get(f"/v1/institutions/{a.aba.id}/photo-status", headers=reg)).json()
    assert st["learners"]["current"] == 1 and st["staff"] is None
    assert all(r["subject_type"] == "learner" for r in st["rows"])
    st = (await client.get(f"/v1/institutions/{a.aba.id}/photo-status", headers=hro)).json()
    assert st["staff"]["current"] >= 1
    assert (
        await client.get(f"/v1/institutions/{a.aba.id}/photo-status", headers=other)
    ).status_code == 404
