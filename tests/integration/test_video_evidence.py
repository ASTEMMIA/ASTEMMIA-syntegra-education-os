"""Video evidence across the platform, inspections and building repairs (ADR-056)."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from syntegra.core.clock import today, utcnow
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.infrastructure import repairs
from syntegra.infrastructure.models import RepairReport
from syntegra.institutions.models import Institution
from syntegra.lms import api as lms
from syntegra.messaging import api as msg
from syntegra.notifications.models import Notification
from syntegra.platform import media
from syntegra.platform.models import VideoEvidence
from syntegra.platform.scanning import EICAR
from syntegra.platform.session import PLATFORM_BYPASS
from syntegra.web.ratelimit import LIMITS, MAX_VIDEO_BODY, upload_limit
from tests.integration.test_inspection import _world
from tests.integration.test_learners import _user
from tests.integration.test_staff import as_

RAW = {PLATFORM_BYPASS: True}
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 200
MOV = b"\x00\x00\x00\x14ftypqt  " + b"\x00" * 50
GP3 = b"\x00\x00\x00\x14ftyp3gp6" + b"\x00" * 50
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 50


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _z(at: datetime) -> str:
    return at.replace(microsecond=0).isoformat() + "Z"


# --------------------------------------------------------------------------- the rule


def test_video_types_and_limits():
    assert media.sniff_video(MP4) == "video/mp4"
    assert media.sniff_video(MOV) == "video/quicktime"
    assert media.sniff_video(GP3) == "video/3gpp"
    assert media.sniff_video(b"\x00\x00\x00\x14ftyp3gp4" + b"\x00" * 8) == "video/3gpp"
    assert media.sniff_video(WEBM) == "video/webm"
    assert media.sniff_video(b"%PDF-1.7") is None and media.sniff_video(b"ftyp") is None
    assert [media.extension(m) for m in ("video/mp4", "video/quicktime", "video/webm")] == [
        "mp4",
        "mov",
        "webm",
    ]
    assert media.check_video(MP4) == "video/mp4"
    with pytest.raises(ValidationFailed, match="empty"):
        media.check_video(b"")
    with pytest.raises(ValidationFailed, match="larger than 50 MB"):
        media.check_video(MP4 + b"\x00" * media.MAX_VIDEO_BYTES)
    with pytest.raises(ValidationFailed, match="MP4, MOV, 3GP or WebM"):
        media.check_video(b"%PDF-1.7 not a video")


def test_every_video_carries_name_time_and_description():
    now = utcnow().replace(microsecond=0)
    r = media.check_report("  Roof   leak ", now.replace(tzinfo=UTC), " Water through Block B. ")
    assert (r.title, r.occurred_at, r.description) == ("Roof leak", now, "Water through Block B.")
    for title, at, text, why in (
        ("", now, "Water through the roof", "name the event"),
        (None, now, "Water through the roof", "name the event"),
        ("x" * 201, now, "Water through the roof", "name the event"),
        ("Roof leak", now, "short", "describe the event"),
        ("Roof leak", now, None, "describe the event"),
        ("Roof leak", None, "Water through the roof", "when the event happened"),
        ("Roof leak", now + timedelta(hours=1), "Water through the roof", "future"),
    ):
        with pytest.raises(ValidationFailed, match=why):
            media.check_report(title, at, text)
    with pytest.raises(ValidationFailed, match="too long before"):
        media.check_report(
            "Roof leak", now - timedelta(days=9), "Water in the room", not_before=now
        )


def test_paths_not_built_for_video_refuse_it():
    for data in (MP4, MOV, GP3, WEBM):
        with pytest.raises(ValidationFailed, match="name, time and description"):
            lms._check_file(lms.FileIn(data, "video/mp4", "lesson.mp4"))
        # Declared as text, a video is still a video.
        with pytest.raises(ValidationFailed, match="name, time and description"):
            msg._check_file(msg.FileIn(data, "text/plain", "clip.txt"))
    media.refuse_video(b"%PDF-1.7")  # documents pass
    from syntegra.billing import channels
    from syntegra.institutions import providers
    from syntegra.records.domain import check_content

    for data in (MP4, WEBM):  # the strict document checks already refuse video
        assert providers.sniff(data) is None and channels.sniff(data) is None
        assert check_content("application/pdf", data) is not None


def test_every_video_route_has_the_video_limit(app):
    """Every route that takes a video file has the video size limit, and asks for the name,
    time and description; no other route takes one (the checks above)."""
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    video_routes, uploads = set(), set()
    for path, ops in spec["paths"].items():
        for op in ops.values():
            body = op.get("requestBody", {}).get("content", {}).get("multipart/form-data")
            if not body:
                continue
            props = schemas[body["schema"]["$ref"].rsplit("/", 1)[1]]["properties"]
            uploads.add(path)
            if {"title", "occurred_at", "description", "file"} <= set(props):
                video_routes.add(path)
                assert {"title", "occurred_at", "description", "file"} <= set(
                    schemas[body["schema"]["$ref"].rsplit("/", 1)[1]]["required"]
                ), path
    assert video_routes == {
        "/v1/inspections/{inspection_id}/videos",
        "/v1/infrastructure/sites/{institution_id}/repairs",
        "/v1/infrastructure/repairs/{repair_id}/videos",
        "/v1/infrastructure/repairs/{repair_id}/complete",
    }
    x = str(uuid.uuid4())
    for path in video_routes:
        concrete = path.split("{")[0] + x + path.split("}")[1]
        assert upload_limit("POST", concrete) == MAX_VIDEO_BODY, path
    assert sum(1 for _p, _s, most in LIMITS if most == MAX_VIDEO_BODY) == 4


# --------------------------------------------------------------------------- inspections


async def test_inspection_videos(client, app, sm, world):
    a = await _world(sm, world)
    n = iter(range(100))
    root = a.tenant.root_scope_node_id

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"v{next(n)}"}

    state = await login("qa@abia.example", root)
    inspector = await login("inspector@abia.example", root)
    other = await login("inspector2@abia.example", root)
    head = await login("head@central.example", a.school)
    fw = {
        "code": "SQA",
        "name": "School quality framework",
        "authority": "Abia SUBEB",
        "areas": [{"code": "LEAD", "name": "Leadership"}, {"code": "TEACH", "name": "Teaching"}],
        "grades": [{"code": "GOOD", "name": "Good"}, {"code": "RI", "name": "Weak"}],
    }
    fid = (await client.post("/v1/inspection/frameworks", json=fw, headers=k(state))).json()["id"]
    await client.post(f"/v1/inspection/frameworks/{fid}/publish", headers=k(state))
    d = str(today())
    plan = {"institution_id": str(a.aba.id), "framework_id": fid, "kind": "full",
            "planned_start": d, "planned_end": d}  # fmt: skip
    iid = (await client.post("/v1/inspections", json=plan, headers=k(inspector))).json()["id"]
    base = f"/v1/inspections/{iid}"
    form = {
        "area_code": "TEACH",
        "title": "Primary 4 maths lesson",
        "occurred_at": _z(utcnow() - timedelta(minutes=20)),
        "description": "Pupils working in pairs on fractions; the teacher checks every table.",
    }
    clip = {"file": ("lesson.mp4", MP4, "video/mp4")}
    # Not before the inspection starts.
    r = await client.post(f"{base}/videos", data=form, files=clip, headers=k(inspector))
    assert r.status_code == 409, r.text
    await client.post(f"{base}/start", headers=k(inspector))
    # The name, time and description are all required.
    for missing in ("title", "occurred_at", "description"):
        r = await client.post(
            f"{base}/videos",
            data={x: v for x, v in form.items() if x != missing},
            files=clip,
            headers=k(inspector),
        )
        assert r.status_code == 422, missing
    r = await client.post(
        f"{base}/videos",
        data=form,
        files={"file": ("x.pdf", b"%PDF-1.7", "video/mp4")},
        headers=k(inspector),
    )
    assert r.status_code == 422 and "MP4" in r.text
    r = await client.post(
        f"{base}/videos", data=form | {"area_code": "NOPE"}, files=clip, headers=k(inspector)
    )
    assert r.status_code == 422
    # Only the lead inspector records evidence; a school never does.
    r = await client.post(f"{base}/videos", data=form, files=clip, headers=k(other))
    assert r.status_code == 403
    r = await client.post(f"{base}/videos", data=form, files=clip, headers=k(head))
    assert r.status_code == 403
    # Malware: refused, nothing kept.
    r = await client.post(
        f"{base}/videos",
        data=form,
        files={"file": ("bad.mp4", MP4 + EICAR, "video/mp4")},
        headers=k(inspector),
    )
    assert r.status_code == 422 and "malware" in r.text
    r = await client.post(f"{base}/videos", data=form, files=clip, headers=k(inspector))
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["video"]["title"] == "Primary 4 maths lesson" and v["video"]["scan_status"] == "clean"
    assert v["video"]["filename"].startswith("Primary_4_maths_lesson-")
    assert v["video"]["filename"].endswith(".mp4") and v["uploaded_by"]
    detail = (await client.get(base, headers=inspector)).json()
    assert [x["video"]["id"] for x in detail["videos"]] == [v["video"]["id"]]
    r = await client.get(f"{base}/videos/{v['video']['id']}", headers=inspector)
    assert r.status_code == 200 and r.content == MP4
    assert r.headers["content-disposition"].startswith("attachment;")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"
    # Schools never download inspection evidence; a wrong id is not found.
    assert (await client.get(f"{base}/videos/{v['video']['id']}", headers=head)).status_code == 403
    r = await client.get(f"{base}/videos/{uuid.uuid4()}", headers=inspector)
    assert r.status_code == 404
    r = await client.get(f"/v1/inspections/{uuid.uuid4()}/videos/{v['video']['id']}",
                         headers=inspector)  # fmt: skip
    assert r.status_code == 404

    # The scanner is down: held, not served, until a later scan finds it clean.
    app.state.scanner.down = True
    r = await client.post(f"{base}/videos", data=form, files=clip, headers=k(inspector))
    held = r.json()["video"]
    assert held["scan_status"] == "pending"
    r = await client.get(f"{base}/videos/{held['id']}", headers=inspector)
    assert r.status_code == 409
    store, scanner = app.state.document_store, app.state.scanner
    assert await media.scan_pending(sm, store, scanner) == 0  # still down
    scanner.down = False
    assert await media.scan_pending(sm, store, scanner) == 1
    r = await client.get(f"{base}/videos/{held['id']}", headers=inspector)
    assert r.status_code == 200
    # A later scan that finds malware: never served.
    bad = MP4 + EICAR
    await store.put("t/bad", bad, content_type="video/mp4", sha256=_sha(bad))
    async with sm() as s, s.begin():
        await s.execute(
            update(VideoEvidence)
            .where(VideoEvidence.id == uuid.UUID(held["id"]))
            .values(scan_status="pending", blob_key="t/bad")
            .execution_options(**RAW)
        )
    assert await media.scan_pending(sm, store, scanner) == 1
    r = await client.get(f"{base}/videos/{held['id']}", headers=inspector)
    assert r.status_code == 409
    # A file changed in the store is not served.
    other = MP4 + b"!"
    await store.put("t/other", other, content_type="video/mp4", sha256=_sha(other))
    async with sm() as s, s.begin():
        await s.execute(
            update(VideoEvidence)
            .where(VideoEvidence.id == uuid.UUID(v["video"]["id"]))
            .values(blob_key="t/other")
            .execution_options(**RAW)
        )
    r = await client.get(f"{base}/videos/{v['video']['id']}", headers=inspector)
    assert r.status_code == 409 and "fingerprint" in r.text

    # Published: the school reads the report, not the evidence.
    for area in ("LEAD", "TEACH"):
        await client.post(
            f"{base}/findings",
            json={"area_code": area, "judgement": "GOOD", "note": "Seen in three lessons."},
            headers=k(inspector),
        )
    await client.post(
        f"{base}/submit",
        json={"overall_grade": "GOOD", "summary": "A good school with clear direction."},
        headers=k(inspector),
    )
    await client.post(f"{base}/publish", headers=k(inspector))
    assert (await client.get(base, headers=head)).json()["videos"] == []
    r = await client.post(f"{base}/videos", data=form, files=clip, headers=k(inspector))
    assert r.status_code == 409  # evidence only while in progress


async def test_video_limit_per_record(sm, world, app):
    a = await _world(sm, world)
    monkey = media.MAX_PER_SUBJECT
    media.MAX_PER_SUBJECT = 1
    try:
        async with sm() as s, s.begin(), as_(a, a.head, a.school):
            rep = media.VideoReport("Leak", utcnow().replace(microsecond=0), "Water inside")
            subject = uuid.uuid4()
            args = dict(subject_type="repair", subject_id=subject, scope_node_id=a.school,
                        stage="reported", report=rep, data=MP4)  # fmt: skip
            store, scanner = app.state.document_store, app.state.scanner
            await media.store_video(s, store, scanner, **args)
            with pytest.raises(Conflict, match="at most 1 videos"):
                await media.store_video(s, store, scanner, **args)
            assert (await media.videos(s, "repair", [])) == {}
    finally:
        media.MAX_PER_SUBJECT = monkey


# --------------------------------------------------------------------------- repairs


async def _repair_world(sm, world):
    a = await _world(sm, world)
    root = a.tenant.root_scope_node_id
    a.lgea = a.aba.parent_scope_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.works = await _user(s, a, "works@asubeb.example", "WRK", a.lgea)
        a.head_umu = await _user(s, a, "head@township.example", "HEAD", a.umu.scope_node_id)
    return a


async def test_repair_lifecycle(client, app, sm, world):
    a = await _repair_world(sm, world)
    n = iter(range(200))
    root = a.tenant.root_scope_node_id

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"r{next(n)}"}

    head = await login("head@central.example", a.school)
    other_head = await login("head@township.example", a.umu.scope_node_id)
    works = await login("works@asubeb.example", a.lgea)
    state = await login("qa@abia.example", root)
    inspector = await login("inspector@abia.example", root)
    seen = utcnow() - timedelta(hours=3)
    form = {
        "category": "roof",
        "urgency": "urgent",
        "location": "Block B, Primary 4 classroom",
        "title": "Roof leaking over Primary 4",
        "occurred_at": _z(seen),
        "description": "Rain came through the roof sheets this morning; two desks are soaked.",
    }
    clip = {"file": ("roof.mp4", MP4, "video/mp4")}
    site = f"/v1/infrastructure/sites/{a.aba.id}/repairs"
    # A report needs its video, its name, time and description.
    r = await client.post(site, data=form, headers=k(head))
    assert r.status_code == 422
    r = await client.post(site, data=form | {"description": "wet"}, files=clip, headers=k(head))
    assert r.status_code == 422
    r = await client.post(
        site, data=form | {"occurred_at": _z(utcnow() - timedelta(days=200))}, files=clip,
        headers=k(head),
    )  # fmt: skip
    assert r.status_code == 422 and "too long before" in r.text
    r = await client.post(
        site, data=form, files={"file": ("a.pdf", b"%PDF-1.7", "video/mp4")}, headers=k(head)
    )
    assert r.status_code == 422
    # Neither the inspector (no right) nor another school (not theirs) can report here.
    assert (await client.post(site, data=form, files=clip, headers=k(inspector))).status_code == 403
    r = await client.post(site, data=form, files=clip, headers=k(other_head))
    assert r.status_code == 404
    h = k(head)
    r = await client.post(site, data=form, files=clip, headers=h)
    assert r.status_code == 201, r.text
    rep = r.json()
    rid = rep["row"]["id"]
    assert rep["row"]["status"] == "reported" and rep["row"]["reference"].startswith("RP-")
    assert [x["video"]["stage"] for x in rep["videos"]] == ["reported"]
    assert rep["videos"][0]["video"]["title"] == "Roof leaking over Primary 4"
    # A retry with the same key does not report twice.
    again = await client.post(site, data=form, files=clip, headers=h)
    assert again.json()["row"]["id"] == rid
    # Sent to the works department over the school.
    async with sm() as s:
        told = (
            await s.execute(
                select(Notification.user_id, Notification.title).execution_options(**RAW)
            )
        ).all()
    assert (a.works, "Repair needed (urgent): " + a.aba.name) in told
    assert all(u != a.head for u, t in told if t.startswith("Repair needed"))
    base = f"/v1/infrastructure/repairs/{rid}"
    r = await client.get("/v1/infrastructure/repairs", headers=works)
    assert [x["id"] for x in r.json()["items"]] == [rid]
    assert (await client.get("/v1/infrastructure/repairs", headers=other_head)).json() == {
        "items": []
    }
    assert (await client.get(base, headers=other_head)).status_code == 404
    vid = rep["videos"][0]["video"]["id"]
    r = await client.get(f"{base}/videos/{vid}", headers=works)
    assert r.status_code == 200 and r.content == MP4
    assert (await client.get(f"{base}/videos/{vid}", headers=other_head)).status_code == 404

    # The school cannot schedule its own repair; the department can.
    plan = {"assigned_to": "LGEA works team", "target_date": str(today() + timedelta(days=7))}
    assert (await client.post(f"{base}/schedule", json=plan, headers=k(head))).status_code == 403
    r = await client.post(
        f"{base}/schedule", json=plan | {"target_date": str(today() - timedelta(days=1))},
        headers=k(works),
    )  # fmt: skip
    assert r.status_code == 422
    r = await client.post(f"{base}/schedule", json=plan | {"note": "Sheets ordered"},
                          headers=k(works))  # fmt: skip
    assert r.status_code == 200 and r.json()["row"]["status"] == "scheduled", r.text
    assert r.json()["row"]["assigned_to"] == "LGEA works team"
    # More video from the school while it waits.
    more = {"title": "Leak again after rain", "occurred_at": _z(utcnow()),
            "description": "The ceiling board over the door has now fallen."}  # fmt: skip
    r = await client.post(f"{base}/videos", data=more, files=clip, headers=k(head))
    assert r.status_code == 201 and len(r.json()["videos"]) == 2
    r = await client.post(f"{base}/videos", data=more, files=clip, headers=k(inspector))
    assert r.status_code == 403
    early = more | {"occurred_at": _z(seen - timedelta(days=1))}
    r = await client.post(f"{base}/videos", data=early, files=clip, headers=k(head))
    assert r.status_code == 422  # before the problem was seen
    # Completing needs a video of the finished work.
    done = {"title": "Roof sheets replaced", "occurred_at": _z(utcnow()),
            "description": "Six new sheets fitted and the ceiling board replaced."}  # fmt: skip
    assert (await client.post(f"{base}/start", headers=k(works))).json()["row"]["status"] == (
        "in_progress"
    )
    assert (await client.post(f"{base}/start", headers=k(works))).status_code == 409
    r = await client.post(f"{base}/complete", data=done, headers=k(works))
    assert r.status_code == 422
    r = await client.post(f"{base}/complete", data=done, files=clip, headers=k(head))
    assert r.status_code == 403
    r = await client.post(f"{base}/complete", data=done, files=clip, headers=k(works))
    assert r.status_code == 200 and r.json()["row"]["status"] == "completed", r.text
    assert [x["video"]["stage"] for x in r.json()["videos"]] == ["reported", "reported",
                                                                 "completed"]  # fmt: skip
    # The school sends it back with a reason; the department finishes it; the school confirms.
    assert (await client.post(f"{base}/confirm", json={"accepted": False},
                              headers=k(head))).status_code == 422  # fmt: skip
    r = await client.post(f"{base}/confirm", json={"accepted": False, "note": "Still drips"},
                          headers=k(head))  # fmt: skip
    assert r.json()["row"]["status"] == "in_progress"
    assert (await client.post(f"{base}/confirm", json={"accepted": True},
                              headers=k(works))).status_code == 403  # fmt: skip
    await client.post(f"{base}/complete", data=done, files=clip, headers=k(works))
    r = await client.post(f"{base}/confirm", json={"accepted": True, "note": "Dry today"},
                          headers=k(head))  # fmt: skip
    assert r.status_code == 200 and r.json()["row"]["status"] == "verified"
    assert r.json()["closed_at"]
    events = [x["event"] for x in r.json()["history"]]
    assert events == ["reported", "scheduled", "video_added", "started", "completed",
                      "sent_back", "completed", "verified"]  # fmt: skip
    assert (await client.get("/v1/infrastructure/repairs", headers=works)).json()["items"] == []
    r = await client.get("/v1/infrastructure/repairs?status=all", headers=state)
    assert [x["id"] for x in r.json()["items"]] == [rid]
    r = await client.get(f"/v1/infrastructure/repairs?status=all&institution_id={a.umu.id}",
                         headers=state)  # fmt: skip
    assert r.json()["items"] == []
    r = await client.post(f"{base}/videos", data=more, files=clip, headers=k(head))
    assert r.status_code == 409  # closed

    # Decline, with a reason, and an emergency that reaches the department at once.
    r = await client.post(site, data=form | {"urgency": "emergency", "category": "walls",
                                             "title": "Crack in the wall"},
                          files=clip, headers=k(head))  # fmt: skip
    rid2 = r.json()["row"]["id"]
    async with sm() as s:
        emergency = (
            await s.execute(
                select(Notification.category)
                .where(Notification.user_id == a.works, Notification.source_id == uuid.UUID(rid2))
                .execution_options(**RAW)
            )
        ).scalar_one()
    assert emergency == "emergency"
    r = await client.post(f"/v1/infrastructure/repairs/{rid2}/decline", json={"reason": "no"},
                          headers=k(works))  # fmt: skip
    assert r.status_code == 422
    why = {"reason": "Reported twice; see RP-1"}
    r = await client.post(f"/v1/infrastructure/repairs/{rid2}/decline", json=why, headers=k(works))
    assert r.json()["row"]["status"] == "declined"


async def test_repair_rules(sm, world, app):
    a = await _repair_world(sm, world)
    store, scanner = app.state.document_store, app.state.scanner
    seen = utcnow() - timedelta(hours=1)
    args = dict(category="toilets", urgency="routine", location="Toilet block",
                title="Toilets blocked", observed_at=seen,
                description="All four toilets in the girls' block are blocked.",
                data=MP4)  # fmt: skip
    async with sm() as s, s.begin():
        await s.execute(
            update(Institution)
            .where(Institution.id == a.umu.id)
            .values(ownership="private")
            .execution_options(**RAW)
        )
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.state, root):
        with pytest.raises(ValidationFailed, match="government schools"):
            await repairs.report(s, store, scanner, a.umu.id, **args)
        with pytest.raises(NotFound):
            await repairs.report(s, store, scanner, uuid.uuid4(), **args)
        with pytest.raises(ValidationFailed, match="what needs repair"):
            await repairs.report(s, store, scanner, a.aba.id, **args | {"category": "x"})
        with pytest.raises(ValidationFailed, match="how urgent"):
            await repairs.report(s, store, scanner, a.aba.id, **args | {"urgency": "x"})
        with pytest.raises(ValidationFailed, match="say where"):
            await repairs.report(s, store, scanner, a.aba.id, **args | {"location": " "})
        with pytest.raises(ValidationFailed, match="MP4"):
            await repairs.report(s, store, scanner, a.aba.id, **args | {"data": b"%PDF"})
        assert (await s.execute(select(RepairReport))).scalars().all() == []
        # A State officer who reports and completes cannot confirm it too.
        v = await repairs.report(s, store, scanner, a.aba.id, **args)
        rid = v.row.id
        await repairs.schedule(s, rid, assigned_to="Plumber", target_date=today())
        with pytest.raises(Conflict, match="scheduled"):
            await repairs.confirm(s, rid, accepted=True, note=None)
        done = await repairs.complete(s, store, scanner, rid, title="Unblocked",
                                      occurred_at=utcnow(), description="All four flushing now.",
                                      data=MP4)  # fmt: skip
        assert done.row.status == "completed"
        with pytest.raises(Forbidden, match="not the officer who completed it"):
            await repairs.confirm(s, rid, accepted=True, note=None)
        with pytest.raises(Conflict):
            await repairs.decline(s, rid, "Too late to decline")
        with pytest.raises(NotFound):
            await repairs.get(s, uuid.uuid4())
        # Overdue while open past its target date.
        v2 = await repairs.report(s, store, scanner, a.aba.id, **args | {"urgency": "emergency"})
        await repairs.schedule(s, v2.row.id, assigned_to="Team A", target_date=today())
        await s.execute(
            update(RepairReport)
            .where(RepairReport.id == v2.row.id)
            .values(target_date=today() - timedelta(days=2))
        )
        rows = await repairs.repairs(s)
        # Emergencies first; the completed one stays open until the school confirms it.
        assert [(r.urgency, r.status, r.overdue) for r in rows] == [
            ("emergency", "scheduled", True),
            ("routine", "completed", False),
        ]
        everything = await repairs.repairs(s, open_only=False)
        assert {r.id for r in everything} == {rid, v2.row.id}
    async with sm() as s, s.begin(), as_(a, a.head, a.school):
        with pytest.raises(Conflict, match="closed"):
            await s.execute(
                update(Institution)
                .where(Institution.id == a.aba.id)
                .values(status="closed")
                .execution_options(**RAW)
            )
            await repairs.report(s, store, scanner, a.aba.id, **args)
