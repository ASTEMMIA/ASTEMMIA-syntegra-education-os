"""Certificate 360: eligibility, award lists, issue, verification, reissue and revocation
(CEDA §9.3, ADR-047)."""

import base64
import copy
import dataclasses
import hashlib
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from syntegra.academic import api as acad
from syntegra.assessment.models import ReportCard
from syntegra.certificates import api as cert
from syntegra.certificates import credential, pdf
from syntegra.certificates.models import CertificateVerification
from syntegra.core.errors import Conflict, Forbidden, NotFound, TooManyRequests, ValidationFailed
from syntegra.learners import api as lrn
from syntegra.notifications.models import Notification
from syntegra.portal import learner360 as l360
from syntegra.wellbeing.models import Sanction
from tests.integration.test_learners import _setup, _user, pupil
from tests.integration.test_lessons_absence import _mother_account
from tests.integration.test_staff import CRYPTO, as_

P6 = cert.QualificationIn(
    "PSLC",
    "Primary School Leaving Certificate",
    "certificate",
    "P6",
    "Awarded at the end of Primary 6 to pupils who meet the State's rules.",
)
BADGE = cert.QualificationIn(
    "READ-CHAMP",
    "Reading champion",
    "micro_credential",
    None,
    "Awarded to pupils who read to younger classes every week for a term.",
)
SUBJECTS = ("ENG", "MTH", "BST", "NVE", "CCA", "PVS")


def _card(totals, average, opened=60, present=58):
    return {
        "subjects": [
            {"subject": code, "code": code, "total": str(t), "grade": "C"}
            for code, t in zip(SUBJECTS, totals, strict=False)
        ],
        "summary": {"subjects": len(totals), "average": str(average), "position": 1},
        "attendance": {"opened": opened, "present": present, "late": 0, "absent": 0},
        "session": "2026/2027",
        "term": {"name": "A term"},
    }


async def _world(sm, world):
    """Primary 6A at Central School Aba: Ada (eligible), Bayo (poor attendance), Chika
    (suspension still to serve) and Dayo (no report card for the third term). Two officers
    of the State's certificate authority."""
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.cert1 = await _user(s, a, "cert1@state.example", "CERT", root)
        a.cert2 = await _user(s, a, "cert2@state.example", "CERT", root)
        a.teacher = await _user(s, a, "teacher@central.example", "TCH", a.school)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        a.p6a = await acad.create_class(s, a.aba.id, acad.ClassIn(a.s1.id, "P6", "A"))
        a.terms = [t.id for t in (await acad.get_session(s, a.s1.id)).parts]
        a.p6 = {}
        for i, name in enumerate(("Ada", "Bayo", "Chika", "Dayo")):
            e = await lrn.register_direct(
                s,
                CRYPTO,
                a.aba.id,
                pupil(name, "Okafor", date(2015, 1, 1 + i), guardian_phone=f"0803555010{i}"),
                lrn.EnrolIn(a.s1.id, "P6", class_id=a.p6a.id),
            )
            a.p6[name] = e.learner_id
    async with sm() as s, s.begin(), as_(a, scope=a.school):
        good = _card([72, 65, 58, 61, 55, 49], 60)
        for name, lid in a.p6.items():
            for n, term in enumerate(a.terms):
                if name == "Dayo" and n == 2:
                    continue
                content = (
                    _card([72, 65, 58, 61, 55, 49], 60, present=30) if name == "Bayo" else good
                )
                s.add(
                    ReportCard(
                        learner_id=lid,
                        institution_id=a.aba.id,
                        class_group_id=a.p6a.id,
                        term_id=term,
                        content=content,
                        content_sha256="0" * 64,
                        scope_node_id=a.school,
                    )
                )
        s.add(
            Sanction(
                institution_id=a.aba.id,
                learner_id=a.p6["Chika"],
                kind="suspension",
                reason="Fighting",
                on_date=date(2026, 11, 2),
                days=3,
                decided_at=datetime(2026, 11, 2),
                scope_node_id=a.school,
            )
        )
        await s.flush()
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu.scope_node_id):
        a.efe = (
            await lrn.register_direct(
                s,
                CRYPTO,
                a.umu.id,
                pupil("Efe", "Obi", date(2016, 6, 1), guardian_phone="08035550199"),
                lrn.EnrolIn(a.s1.id, "P5"),
            )
        ).learner_id
    a.mother = await _mother_account(sm, a, a.p6["Ada"], "ada.mum@example.org")
    return a


async def test_qualifications(sm, world):
    a = await _world(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Forbidden, match="certificate authority"):
            await cert.create_qualification(s, P6)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        q = await cert.create_qualification(s, P6)
        assert q.rules == {**cert.DEFAULT_RULES, "required_subjects": ["ENG", "MTH"]}
        assert q.year_name and q.can_manage
        badge = await cert.create_qualification(s, BADGE)
        assert badge.rules == {} and badge.year_code is None
        bad = [
            ({"kind": "diploma"}, "kind is"),
            ({"year_code": "P4"}, "closes Primary 6"),
            ({"year_code": "P5"}, "closes Primary 6"),  # national primary ends at Primary 6
            ({"rules": {"colour": 1}}, "unknown rules"),
            ({"rules": {"min_average": 101}}, "min_average"),
            ({"rules": {"min_subjects": 30}}, "min_subjects"),
            ({"rules": {"required_subjects": "ENG"}}, "required_subjects"),
            ({"rules": {"all_terms": "yes"}}, "all_terms"),
            ({"code": "X"}, "code is"),
        ]
        for change, message in bad:
            data = dataclasses.replace(P6, **{"code": "OTHER", **change})
            with pytest.raises(ValidationFailed, match=message):
                await cert.create_qualification(s, data)
        with pytest.raises(ValidationFailed, match="on nomination"):
            await cert.create_qualification(
                s, dataclasses.replace(BADGE, code="B2", rules={"x": 1})
            )
        with pytest.raises(Conflict, match="already exists"):
            await cert.create_qualification(s, P6)
        changed = await cert.update_qualification(
            s,
            q.id,
            rules={"min_attendance": 80, "required_subjects": [" eng ", "mth", "ENG"]},
            description="Awarded at the end of Primary 6 by the State.",
        )
        assert changed.rules["min_attendance"] == 80
        assert changed.rules["required_subjects"] == ["ENG", "MTH"]
        with pytest.raises(ValidationFailed, match="active or retired"):
            await cert.update_qualification(s, q.id, status="gone")
        await cert.update_qualification(s, badge.id, status="retired")
        assert [x.code for x in await cert.qualifications(s)] == ["PSLC", "READ-CHAMP"]
    async with sm() as s, s.begin(), as_(a, scope=root):
        assert not (await cert.qualifications(s))[0].can_manage  # no one signed in
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        with pytest.raises(NotFound):
            await cert.update_qualification(s, a.aba.id, status="active")
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Conflict, match="retired"):
            await cert.open_round(s, badge.id, a.aba.id, a.s1.id)
        assert not (await cert.qualifications(s))[0].can_manage


async def test_eligibility_rules(sm, world):
    a = await _world(sm, world)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        rules = dict(cert.DEFAULT_RULES)
        ada = await cert.eligibility(s, a.p6["Ada"], a.s1.id, a.aba.id, rules)
        assert all(c.ok for c in ada) and [c.rule for c in ada] == [
            "all_terms", "min_average", "min_subjects", "required_subjects",
            "min_attendance", "no_conduct_hold",
        ]  # fmt: skip
        bayo = {
            c.rule: c for c in await cert.eligibility(s, a.p6["Bayo"], a.s1.id, a.aba.id, rules)
        }
        assert not bayo["min_attendance"].ok and bayo["min_attendance"].found == "50%"
        chika = {
            c.rule: c for c in await cert.eligibility(s, a.p6["Chika"], a.s1.id, a.aba.id, rules)
        }
        assert not chika["no_conduct_hold"].ok and chika["no_conduct_hold"].found == "1 open"
        dayo = {
            c.rule: c for c in await cert.eligibility(s, a.p6["Dayo"], a.s1.id, a.aba.id, rules)
        }
        assert dayo["all_terms"].found == "2 of 3" and not dayo["all_terms"].ok
        strict = {**rules, "required_subjects": ["ENG", "FRE"], "min_subjects": 7}
        ada = {c.rule: c for c in await cert.eligibility(s, a.p6["Ada"], a.s1.id, a.aba.id, strict)}
        assert ada["required_subjects"].found == "not passed: FRE"
        assert ada["min_subjects"].found == "6 passed" and not ada["min_subjects"].ok
        loose = {**rules, "all_terms": False, "required_subjects": [], "no_conduct_hold": False}
        none = await cert.eligibility(s, a.aba.id, a.s1.id, a.aba.id, loose)
        assert [(c.rule, c.found) for c in none] == [
            ("min_average", "no results"),
            ("min_subjects", "0 passed"),
            ("min_attendance", "no registers"),
        ]


async def _lists(sm, a):
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        a.q = await cert.create_qualification(s, P6)
        a.badge = await cert.create_qualification(s, BADGE)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        a.round = await cert.open_round(s, a.q.id, a.aba.id, a.s1.id)
    return a


async def test_award_list_and_issue(sm, world):
    a = await _lists(sm, await _world(sm, world))
    root = a.tenant.root_scope_node_id
    r = a.round
    by = {c.name.split()[0]: c for c in r.candidates}
    assert {n: c.eligible for n, c in by.items()} == {
        "Ada": True, "Bayo": False, "Chika": False, "Dayo": False,
    }  # fmt: skip
    assert (r.awarded, r.withheld, r.exceptions) == (1, 3, 0) and r.can_prepare
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Conflict, match="already has an award list"):
            await cert.open_round(s, a.q.id, a.aba.id, a.s1.id)
        with pytest.raises(ValidationFailed, match="say why"):
            await cert.decide(s, r.id, a.p6["Bayo"], "award")
        with pytest.raises(ValidationFailed, match="award or withhold"):
            await cert.decide(s, r.id, a.p6["Bayo"], "maybe")
        with pytest.raises(NotFound, match="not on the list"):
            await cert.decide(s, r.id, a.aba.id, "award")
        v = await cert.decide(
            s, r.id, a.p6["Bayo"], "award", "Absent for six weeks in hospital; doctor's letter."
        )
        assert v.exceptions == 1
        v = await cert.decide(s, r.id, a.p6["Dayo"], "withhold", "Agrees with the check.")
        assert {c.name.split()[0]: c.reason for c in v.candidates}["Dayo"]
        v = await cert.decide(s, r.id, a.p6["Dayo"], "withhold")
        assert {c.name.split()[0]: c.reason for c in v.candidates}["Dayo"] is None
        with pytest.raises(Conflict, match="eligibility check"):
            await cert.nominate(s, r.id, a.p6["Ada"], "Read to Primary 1 every week.")
        again = await cert.check_round(s, r.id)
        assert {c.name.split()[0]: c.decision for c in again.candidates}["Bayo"] == "award"
        v = await cert.submit(s, r.id)
        assert v.status == "submitted" and not v.can_prepare
        with pytest.raises(Conflict, match="submitted"):
            await cert.decide(s, r.id, a.p6["Ada"], "withhold", "Changed our mind about it.")
        with pytest.raises(Forbidden, match="certificate authority"):
            await cert.approve(s, r.id)
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu.scope_node_id):
        with pytest.raises(NotFound):
            await cert.round_view(s, r.id)
        assert await cert.rounds(s) == []
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        assert (await cert.round_view(s, r.id)).can_decide
        [listed] = await cert.rounds(s, a.aba.id)
        assert listed.candidates == [] and listed.awarded == 2
        v = await cert.return_round(s, r.id, "Bayo's letter is not attached.")
        assert v.status == "returned" and v.decided_by
        with pytest.raises(Conflict, match="returned"):
            await cert.approve(s, r.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        notes = await s.execute(select(Notification.title).where(Notification.user_id == a.reg))
        assert "Award list returned" in set(notes.scalars())
        v = await cert.submit(s, r.id)
        assert v.returned_reason is None
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        v = await cert.approve(s, r.id)
        assert v.status == "issued"
        issued = {c.name.split()[0]: c.certificate_no for c in v.candidates if c.certificate_no}
        assert set(issued) == {"Ada", "Bayo"}
        number = issued["Ada"]
        assert number.startswith(f"{a.tenant.code}-{date.today().year}-")
        assert cert._number_ok(number)
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        [mine] = await cert.my_certificates(s)
        assert mine.certificate_no == number and mine.events == []
        full = await cert.get_certificate(s, mine.id)
        assert full.events == [] and not full.can_request
        name, data = await cert.certificate_pdf(s, mine.id)
        assert name == f"{number}.pdf" and data.startswith(b"%PDF-1.7")
        vc = await cert.certificate_credential(s, mine.id)
        assert credential.verify(vc) and vc["issuer"]["id"] == cert.authority().did
        record = await l360.learner_record(s, a.p6["Ada"], "parent", date(2026, 12, 4))
        [section] = [x for x in record.sections if x.key == "certificates"]
        assert section.status == "shown" and section.data[0].certificate_no == number
        notes = await s.execute(select(Notification.title).where(Notification.user_id == a.mother))
        assert "Primary School Leaving Certificate issued" in set(notes.scalars())
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        staff = await cert.get_certificate(s, mine.id)
        assert [e.kind for e in staff.events] == ["issued"] and staff.can_request
        assert len(await cert.school_certificates(s, a.aba.id)) == 2
        assert [c.certificate_no for c in await cert.certificates_for(s, a.p6["Ada"])] == [number]
    async with sm() as s, s.begin(), as_(a, a.teacher, a.school):
        with pytest.raises(Forbidden):  # a teacher
            await cert.school_certificates(s, a.aba.id)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        assert await cert.my_certificates(s) == []
        with pytest.raises(NotFound):
            await cert.round_view(s, a.aba.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        bayo = (await cert.certificates_for(s, a.p6["Bayo"]))[0]
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        with pytest.raises(NotFound):  # not her child
            await cert.get_certificate(s, bayo.id)
    async with sm() as s, s.begin(), as_(a, a.reg_umu, a.umu.scope_node_id):
        with pytest.raises(NotFound):
            await cert.get_certificate(s, mine.id)
        with pytest.raises(NotFound):
            await cert.school_certificates(s, a.aba.id)
        with pytest.raises(NotFound):
            await cert.get_certificate(s, a.aba.id)


async def test_four_eyes_and_micro_credentials(sm, world):
    a = await _lists(sm, await _world(sm, world))
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        await _user_role(s, a, a.cert1, "REG", a.school)
        a.state_reg = await _user(s, a, "registrar@state.example", "REG", root)
    async with sm() as s, s.begin(), as_(a, a.cert1, a.school):
        await cert.submit(s, a.round.id)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        assert not (await cert.round_view(s, a.round.id)).can_decide
        with pytest.raises(Forbidden, match="submitted an award list"):
            await cert.approve(s, a.round.id)
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        m = await cert.open_round(s, a.badge.id, a.aba.id, a.s1.id)
        assert m.candidates == [] and m.checked_at is None
        with pytest.raises(Conflict, match="no rules"):
            await cert.check_round(s, m.id)
        with pytest.raises(Conflict, match="nobody"):
            await cert.submit(s, m.id)
        with pytest.raises(NotFound):  # a learner the school cannot see
            await cert.nominate(s, m.id, a.efe, "Reads every single week.")
    async with sm() as s, s.begin(), as_(a, a.state_reg, root):
        # A registrar for the whole State sees every learner, but only the school's own may
        # be nominated.
        with pytest.raises(ValidationFailed, match="never enrolled"):
            await cert.nominate(s, m.id, a.efe, "Reads every single week.")
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        v = await cert.nominate(s, m.id, a.p6["Chika"], "Read to Primary 1 every week.")
        assert v.candidates[0].eligible is None and v.candidates[0].reason
        with pytest.raises(Conflict, match="already on the list"):
            await cert.nominate(s, m.id, a.p6["Chika"], "Read to Primary 1 every week.")
        with pytest.raises(ValidationFailed, match="say why"):
            await cert.decide(s, m.id, a.p6["Chika"], "award")
        await cert.decide(s, m.id, a.p6["Chika"], "award", "Read to Primary 1 every week.")
        await cert.submit(s, m.id)
    async with sm() as s, s.begin(), as_(a, a.cert2, root):
        v = await cert.approve(s, m.id)
        [badge] = await cert.certificates_for(s, a.p6["Chika"])
        assert badge.kind == "micro_credential" and v.awarded == 1
        vc = await cert.certificate_credential(s, badge.id)
        assert vc["credentialSubject"]["achievement"]["achievementType"] == "Badge"
        await cert.approve(s, a.round.id)  # the other officer approves cert1's list
        ada = next(c for c in await cert.certificates_for(s, a.p6["Ada"]))
    # Revocation: four eyes.
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        req = await cert.request_change(
            s, ada.id, "revoke", "Awarded in error.", "The register was found to be forged."
        )
        assert req.status == "pending" and not req.can_decide
        with pytest.raises(Conflict, match="already waiting"):
            await cert.request_change(s, ada.id, "reissue", "Name wrong.", "Birth certificate.")
        with pytest.raises(Forbidden, match="whoever asked"):
            await cert.decide_request(s, req.id, True, "Agreed.")
        with pytest.raises(ValidationFailed, match="reissue or revoke"):
            await cert.request_change(
                s, badge.id, "delete", "Awarded in error.", "No evidence here."
            )
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        with pytest.raises(Forbidden, match="certificate authority"):
            await cert.decide_request(s, req.id, True, "Agreed.")
        with pytest.raises(Forbidden, match="certificate authority"):
            await cert.requests(s)
    async with sm() as s, s.begin(), as_(a, a.mother, a.school):
        with pytest.raises(NotFound):
            await cert.request_change(s, ada.id, "revoke", "Awarded in error.", "No evidence.")
    async with sm() as s, s.begin(), as_(a, a.cert2, root):
        [pending] = await cert.requests(s)
        assert pending.can_decide and pending.holder.startswith("Ada")
        done = await cert.decide_request(s, req.id, True, "Agreed: the register was forged.")
        assert done.status == "approved"
        with pytest.raises(Conflict, match="approved"):
            await cert.decide_request(s, req.id, True, "Again.")
        with pytest.raises(NotFound):
            await cert.decide_request(s, a.aba.id, True, "Nothing.")
        revoked = await cert.get_certificate(s, ada.id)
        assert revoked.status == "revoked" and [e.kind for e in revoked.events] == [
            "issued",
            "revoked",
        ]
        with pytest.raises(Conflict, match="revoked"):
            await cert.request_change(s, ada.id, "reissue", "Name wrong.", "Birth certificate.")
        _, data = await cert.certificate_pdf(s, ada.id)
        assert b"has been revoked" in data
        # Reissue: rejected, then approved.
        bayo = (await cert.certificates_for(s, a.p6["Chika"]))[0]
        r1 = await cert.request_change(
            s, bayo.id, "reissue", "Surname misspelt.", "Birth certificate shows Okafor."
        )
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        no = await cert.decide_request(s, r1.id, False, "Spelling is right.")
        assert no.status == "rejected" and no.new_certificate_no is None
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        r2 = await cert.request_change(
            s, bayo.id, "reissue", "Certificate lost in a flood.", "Police report 2026/114."
        )
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        yes = await cert.decide_request(s, r2.id, True, "Reissue.")
        assert yes.new_certificate_no and yes.new_certificate_no != bayo.certificate_no
        old = await cert.get_certificate(s, bayo.id)
        assert old.status == "superseded" and old.superseded_by_no == yes.new_certificate_no
        new = next(c for c in await cert.certificates_for(s, a.p6["Chika"]) if c.status == "valid")
        assert new.supersedes_no == bayo.certificate_no
        assert len(await cert.requests(s, None)) == 3


async def _user_role(s, a, user, role, scope):
    from syntegra.iam import api as iam

    await iam.grant_role(s, user_id=user, role_code=role, scope_node_id=scope)


async def test_verification(sm, world):
    a = await _lists(sm, await _world(sm, world))
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        await cert.submit(s, a.round.id)
    async with sm() as s, s.begin(), as_(a, a.cert1, root):
        await cert.approve(s, a.round.id)
        ada = (await cert.certificates_for(s, a.p6["Ada"]))[0]
        vc = await cert.certificate_credential(s, ada.id)
        code = ada.verify_url.split("c=")[1]
        assert len(code) == 10
    async with sm() as s, s.begin():
        ctx = await cert.public_context(s, ada.certificate_no.lower())
        assert ctx is not None and ctx.user_id is None
        assert await cert.public_context(s, "nonsense") is None
        assert await cert.public_context(s, "XX-2026-000011") is None
    async with sm() as s, s.begin(), as_(a, scope=root):
        ok = await cert.verify(s, ada.certificate_no, code.lower(), client="10.0.0.1")
        assert ok == cert.VerifyResult(
            "valid", ada.certificate_no, "A. O.", P6.name, ada.issued_on, a.tenant.name
        )
        assert (
            await cert.verify(s, ada.certificate_no, "WRONGCODE1", client="10.0.0.1")
        ).outcome == "not_found"
        typo = ada.certificate_no[:-1] + str((int(ada.certificate_no[-1]) + 1) % 10)
        assert (await cert.verify(s, typo, code, client="10.0.0.1")).outcome == "not_found"
        for bad in ("NG-AB-26-000011", "NG-AB-2026-00001X", "-2026-000011"):
            assert (await cert.verify(s, bad, code, client="10.0.0.1")).outcome == "not_found"
        good = await cert.verify_credential(s, vc, client="10.0.0.2")
        assert good.outcome == "valid"
        forged = copy.deepcopy(vc)
        forged["credentialSubject"]["achievement"]["name"] = "Doctorate"
        assert (await cert.verify_credential(s, forged, client="10.0.0.2")).outcome == "invalid"
        resigned = credential.Authority(hashlib.sha256(b"someone else").digest()).sign(
            {k: v for k, v in forged.items() if k != "proof"}, "2026-12-06T00:00:00Z"
        )
        assert (await cert.verify_credential(s, resigned, client="10.0.0.2")).outcome == "invalid"
        with pytest.raises(ValidationFailed, match="not a certificate"):
            cert.number_of_credential({"id": "urn:other:1"})
        for _ in range(cert.LIMIT - 6):
            await cert.verify(s, ada.certificate_no, code, client="10.0.0.1")
        limited = await cert.verify(s, ada.certificate_no, code, client="10.0.0.1")
        assert isinstance(limited, TooManyRequests)
        for _ in range(cert.LIMIT - 3):
            await cert.verify(s, ada.certificate_no, code, client="10.0.0.2")
        assert isinstance(await cert.verify_credential(s, vc, client="10.0.0.2"), TooManyRequests)
        outcomes = (
            await s.execute(
                select(CertificateVerification.outcome, CertificateVerification.via).where(
                    CertificateVerification.outcome == "limited"
                )
            )
        ).all()
        assert sorted(outcomes) == [("limited", "credential"), ("limited", "page")]
    async with sm() as s, s.begin(), as_(a, a.reg, a.school):
        seen = await cert.get_certificate(s, ada.id)
        assert seen.verifications >= cert.LIMIT and seen.last_verified_at


def test_numbers_codes_and_the_key(monkeypatch):
    assert cert.initials("ada  ngozi okafor") == "A. N. O."
    check = cert.check_digit("202600017")
    assert cert._number_ok(f"NG-AB-MOE-2026-00017{check}")
    assert not cert._number_ok(f"NG-AB-MOE-2026-00017{(check + 1) % 10}")
    seed = bytes(range(32))
    key = base64.urlsafe_b64encode(seed).decode().rstrip("=")
    monkeypatch.setattr(
        cert,
        "get_settings",
        lambda: SimpleNamespace(credential_signing_key=SecretStr(key), env="prod"),
    )
    assert cert.authority().seed == seed
    monkeypatch.setattr(
        cert, "get_settings", lambda: SimpleNamespace(credential_signing_key=None, env="prod")
    )
    with pytest.raises(Conflict, match="signing key"):
        cert.authority()


def test_credential_edge_cases():
    with pytest.raises(ValueError, match="base58"):
        credential.b58decode("0OIl")
    assert credential.b58decode(credential.b58encode(b"\0\0ab")) == b"\0\0ab"
    with pytest.raises(ValueError, match="not a did:key"):
        credential.public_of_did("did:web:example.org")
    with pytest.raises(ValueError, match="not an Ed25519"):
        credential.public_of_did("did:key:z" + credential.b58encode(b"\x12\x00" + b"x" * 32))
    signer = credential.Authority(bytes(32))
    vc = signer.sign({"@context": credential.CONTEXTS, "id": "urn:x"}, "2026-12-06T00:00:00Z")
    assert credential.verify(vc)
    other_suite = {**vc, "proof": {**vc["proof"], "cryptosuite": "ecdsa-rdfc-2019"}}
    assert not credential.verify(other_suite)
    no_z = {**vc, "proof": {**vc["proof"], "proofValue": vc["proof"]["proofValue"][1:]}}
    assert not credential.verify(no_z)
    assert not credential.verify({"id": "urn:x"})


def test_pdf_demo_and_status():
    sheet = pdf.Sheet(
        authority="Abia State Ministry of Education",
        title="Primary School Leaving Certificate",
        holder="Ọlá Ụmụ",
        school="Central School (Aba)",
        session="2026/2027",
        awarded="6 December 2026",
        number="NG-AB-2026-000017",
        verify_url="https://example.org/app/verify?n=NG-AB-2026-000017&c=ABCDEFGHJK",
        signed_by="did:key:z6Mk",
        content_hash="0" * 64,
        status="superseded",
        demo=True,
    )
    data = pdf.render(sheet)
    assert b"Demonstration data" in data and b"has been superseded" in data
    assert b"(Ola Umu)" in data and b"Central School \\(Aba\\)" in data
    assert pdf.plain("名") == "?"


def test_issuer():
    i = cert.issuer()
    assert i["id"].startswith("did:key:z6Mk") and i["cryptosuite"] == "eddsa-jcs-2022"
    assert credential.public_of_did(i["id"]) == cert.authority().public


async def test_http(client, sm, world):
    a = await _lists(sm, await _world(sm, world))

    async def login(name, scope):
        r = await client.post(
            "/v1/auth/dev-login", json={"tenant_code": a.tenant.code, "login": name}
        )
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    root = a.tenant.root_scope_node_id
    reg = await login("registrar@central.example", a.school)
    c1 = await login("cert1@state.example", root)
    c2 = await login("cert2@state.example", root)
    mum = await login("ada.mum@example.org", a.school)
    r = await client.get("/v1/certificates/qualifications", headers=c1)
    assert r.status_code == 200 and len(r.json()["items"]) == 2, r.text
    r = await client.post(
        "/v1/certificates/qualifications",
        json={**dataclasses.asdict(BADGE), "code": "SCI-FAIR", "name": "Science fair winner"},
        headers=c1,
    )
    assert r.status_code == 201, r.text
    r = await client.patch(
        f"/v1/certificates/qualifications/{r.json()['id']}",
        json={"status": "retired"},
        headers=c1,
    )
    assert r.json()["status"] == "retired"
    rid = a.round.id
    base = f"/v1/certificates/lists/{rid}"
    assert (await client.get("/v1/certificates/lists", headers=reg)).json()["items"]
    assert (await client.post(f"{base}/check", headers=reg)).status_code == 200
    r = await client.put(
        f"{base}/candidates/{a.p6['Chika']}",
        json={"decision": "award", "reason": "Suspension served after the list was checked."},
        headers=reg,
    )
    assert r.json()["exceptions"] == 1, r.text
    assert (await client.post(f"{base}/submit", headers=reg)).json()["status"] == "submitted"
    r = await client.post(
        f"{base}/return", json={"reason": "Attach the letter please."}, headers=c1
    )
    assert r.json()["status"] == "returned"
    await client.post(f"{base}/submit", headers=reg)
    assert (await client.get(base, headers=c1)).json()["can_decide"]
    assert (await client.post(f"{base}/approve", headers=c1)).json()["status"] == "issued"
    r = await client.post(
        "/v1/certificates/lists",
        json={"qualification_id": str(a.badge.id), "institution_id": str(a.aba.id),
              "session_id": str(a.s1.id)},
        headers=reg,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/v1/certificates/lists/{r.json()['id']}/nominate",
        json={"learner_id": str(a.p6["Dayo"]), "reason": "Read to Primary 1 every week."},
        headers=reg,
    )
    assert len(r.json()["candidates"]) == 1
    [ada] = (await client.get("/v1/certificates/mine", headers=mum)).json()["items"]
    one = f"/v1/certificates/{ada['id']}"
    assert (await client.get(one, headers=mum)).json()["certificate_no"] == ada["certificate_no"]
    r = await client.get(f"{one}/pdf", headers=mum)
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    r = await client.get(f"{one}/credential", headers=mum)
    assert r.headers["content-type"].startswith("application/vc+ld+json")
    vc = r.json()
    school = (await client.get(f"/v1/certificates/school/{a.aba.id}", headers=reg)).json()
    assert len(school["items"]) == 2  # Ada, and Chika by exception
    r = await client.post(
        f"{one}/requests",
        json={"kind": "reissue", "reason": "Certificate lost.", "evidence": "Police report 7."},
        headers=reg,
    )
    assert r.status_code == 201, r.text
    [req] = (await client.get("/v1/certificates/requests", headers=c2)).json()["items"]
    r = await client.post(
        f"/v1/certificates/requests/{req['id']}/decide",
        json={"approve": True, "note": "Reissue."},
        headers=c2,
    )
    assert r.json()["status"] == "approved"
    assert (await client.get("/v1/certificates/requests?status=", headers=c2)).json()["items"]
    # Public verification.
    code = ada["verify_url"].split("c=")[1]
    r = await client.post("/v1/verify", json={"number": ada["certificate_no"], "code": code})
    assert r.json()["outcome"] == "superseded" and r.headers["cache-control"] == "no-store"
    assert "holder" not in r.json() and r.json()["initials"] == "A. O."
    r = await client.post("/v1/verify", json={"number": "ZZ-2026-000011", "code": code})
    assert r.json()["outcome"] == "not_found"
    r = await client.post("/v1/verify/credential", json=vc)
    assert r.json()["outcome"] == "superseded"
    r = await client.post(
        "/v1/verify/credential", json={**vc, "id": "urn:syntegra:certificate:ZZ-1-1"}
    )
    assert r.json()["outcome"] == "not_found"
    assert (await client.post("/v1/verify/credential", json={"id": "x"})).status_code == 422

    assert (await client.get("/v1/verify/issuer")).json()["cryptosuite"] == "eddsa-jcs-2022"
    for _ in range(cert.LIMIT):
        r = await client.post("/v1/verify", json={"number": ada["certificate_no"], "code": code})
    assert r.status_code == 429 and r.json()["type"].endswith("too-many-requests")
