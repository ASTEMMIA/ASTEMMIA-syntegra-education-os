"""The curriculum catalogue (ADR-059): frameworks from Creche to doctorate and the military
institutions, their sources and licences, topic templates, and permission-gated topic loads."""

import csv
import io
import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import select, update

from syntegra import cli
from syntegra.academic import catalogue as cat
from syntegra.academic.domain import YEARS
from syntegra.academic.models import CurriculumVersion, SchemeTopic
from syntegra.core.errors import Forbidden, NotFound, ValidationFailed
from syntegra.governance import api as governance
from tests.integration.test_learners import _setup, _user
from tests.integration.test_staff import as_

PUBLIC, LICENSED, RESTRICTED = (
    "nerdc-offerings-2025",
    "nerdc-curriculum-content",
    "military-training",
)


def _csv(*rows, header=cat.TEMPLATE_COLUMNS):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return out.getvalue().encode()


# --------------------------------------------------------------------------- the data


def test_every_year_has_a_framework_and_every_source_is_registered():
    c = cat.catalogue()
    out = cat.coverage()
    assert out["gaps"] == [] and len(out["years"]) == len(YEARS)
    assert {f["id"] for f in out["frameworks"]} == set(c.frameworks)
    assert out["sources_by_licence"]["public"] == 18 and out["sources_by_licence"]["restricted"]
    nerdc = c.frameworks["nerdc-basic-senior-2025"]
    assert nerdc.status == "listed" and nerdc.content_status == "awaiting_permission"
    sss = next(g for g in nerdc.groups if g["years"][0] == "SSS1")
    assert {s["code"] for s in sss["subjects"] if s["group"] == "Core"} == {
        "ENGL",
        "MTH",
        "CHS",
        "DGT",
    }
    assert sum(1 for s in sss["subjects"] if s["code"].startswith("TR_")) == 6
    nuc = c.frameworks["nuc-ccmas-2023"]
    assert len(nuc.programmes) == 219 and len(nuc.sources) == 17
    assert all(c.sources[s].licence == "public" and c.sources[s].sha256 for s in nuc.sources)
    mil = c.frameworks["military-education"]
    assert mil.content_status == "restricted" and len(mil.institutions) == 12
    assert c.sources[RESTRICTED].licence == "restricted" and c.sources[LICENSED].url
    assert cat.framework("nuc-postgraduate").summary()["programmes"] == 0
    with pytest.raises(NotFound):
        cat.framework("nope")
    with pytest.raises(NotFound):
        cat.programme("nuc-ccmas-2023", "nope")
    found = cat.find_programmes("nuc-ccmas-2023", "computer science")
    assert found[0]["code"] == "b-sc-computer-science" and "courses" in found[0]
    assert len(cat.find_programmes("nuc-ccmas-2023")) == 219
    assert cat.find_programmes("nuc-ccmas-2023", "LAW")  # by discipline too


def _copy(tmp_path):
    folder = tmp_path / "catalogue"
    shutil.copytree(cat.DATA, folder)
    return folder


def _edit(folder, name, change):
    p = folder / name
    doc = json.loads(p.read_text())
    change(doc)
    p.write_text(json.dumps(doc))


def _src(i):
    return lambda d: d["sources"][i]


BAD = [
    ("sources.json", lambda d: d["sources"][0].update(licence="free"), "bad licence"),
    ("sources.json", lambda d: d["sources"].append(d["sources"][0]), "source repeats"),
    ("sources.json", lambda d: d["sources"][0].update(sha256=None), "address and checksum"),
    ("nmec-non-formal.json", lambda d: d.update(sources=["x"]), "unknown source x"),
    ("nmec-non-formal.json", lambda d: d["content"].update(source="x"), "content source"),
    ("nmec-non-formal.json", lambda d: d["content"].update(status="x"), "content status"),
    ("nmec-non-formal.json", lambda d: d.update(status="x"), "bad status"),
    ("nmec-non-formal.json", lambda d: d.update(years=["P9"]), "unknown year P9"),
    ("nmec-non-formal.json", lambda d: d.update(status="listed"), "needs subjects"),
    ("nmec-non-formal.json", lambda d: d.update(id="other"), "file name"),
    (
        "nerdc-basic-senior-2025.json",
        lambda d: d["groups"][0]["subjects"][0].update(kind="x"),
        "bad kind",
    ),
    (
        "nuc-ccmas-2023.json",
        lambda d: d["programmes"].append(d["programmes"][0]),
        "repeats",
    ),
    ("nuc-ccmas-2023.json", lambda d: d["programmes"][0].update(source="x"), "unknown source"),
    (
        "military-education.json",
        lambda d: d["institutions"][0].update(frameworks=["x"]),
        "unknown framework x",
    ),
]


@pytest.mark.parametrize(("name", "change", "match"), BAD)
def test_a_bad_catalogue_file_is_refused(tmp_path, name, change, match):
    folder = _copy(tmp_path)
    assert len(cat.load(folder).frameworks) == 9
    _edit(folder, name, change)
    with pytest.raises(ValueError, match=match):
        cat.load(folder)


def test_templates(tmp_path, capsys):
    rows = list(csv.reader(io.StringIO(cat.topic_template("nerdc-basic-senior-2025"))))
    assert rows[0] == list(cat.TEMPLATE_COLUMNS) and len(rows) == 244
    jss = cat.topic_template("nerdc-basic-senior-2025", years=["JSS1"]).splitlines()
    assert jss[1].startswith("JSS1,ENG,English Studies") and len(jss) == 21
    with pytest.raises(ValidationFailed, match="name the programme"):
        cat.topic_template("nuc-ccmas-2023")
    cs = cat.topic_template("nuc-ccmas-2023", programme_code="b-sc-computer-science")
    assert "100L,GST 111,Communication in English" in cs and "400L" in cs
    first = cat.topic_template(
        "nuc-ccmas-2023", programme_code="b-sc-computer-science", years=["100L"]
    )
    assert "200L" not in first
    assert cat._safe("=cmd()") == "'=cmd()" and cat._safe("-1") == "'-1" and cat._safe("ok") == "ok"
    # The command line prints the coverage and writes a template.
    assert cli.curriculum_catalogue() == 0
    assert "nuc-ccmas-2023" in capsys.readouterr().out
    out = tmp_path / "p1.csv"
    assert cli.curriculum_template("nerdc-basic-senior-2025", ["p1"], None, str(out)) == 0
    assert out.read_text().splitlines()[1].startswith("P1,ENG")


def test_the_command_line_reports_a_gap(monkeypatch, capsys):
    monkeypatch.setattr(
        cat, "coverage", lambda: {"frameworks": [], "gaps": ["P1"], "sources_by_licence": {}}
    )
    assert cli.curriculum_catalogue() == 1


# --------------------------------------------------------------------------- loading topics


async def _authority(sm, world):
    a = await _setup(sm, world)
    root = a.tenant.root_scope_node_id
    async with sm() as s, s.begin(), as_(a, scope=root):
        a.cura = await _user(s, a, "curriculum@state.example", "CURA", root)
    return a


async def _load(sm, a, data, source=PUBLIC, ref=None, name="p4.csv"):
    async with sm() as s, s.begin(), as_(a, a.cura, a.tenant.root_scope_node_id):
        return await cat.import_topics(
            s, a.version, source_id=source, data=data, file_name=name, permission_ref=ref
        )


GOOD = _csv(
    ["P4", "MTH", "", "1", "2", "Whole numbers to 10,000", "Read and write numbers"],
    ["p4", " mth ", "", "1", "2", "Place value", ""],
    ["P4", "ENG", "", "2", "1", "Phonics: blends", ""],
    ["P4", "BST", "Basic Science and Technology", "", "", "", ""],  # left blank: ignored
)


async def test_topics_load_all_or_nothing_and_again_without_repeats(sm, world, monkeypatch):
    a = await _authority(sm, world)
    out = await _load(sm, a, GOOD, name="../../etc/p4.csv")
    assert (out.topics_added, out.topics_skipped, out.licence, out.permission_ref) == (
        3,
        0,
        "public",
        None,
    )
    assert out.file_name == "p4.csv" and len(out.file_sha256) == 64 and out.loaded_by == a.cura
    again = await _load(sm, a, GOOD)
    assert (again.topics_added, again.topics_skipped) == (0, 3)
    async with sm() as s, as_(a, scope=a.tenant.root_scope_node_id):
        rows = (
            (await s.execute(select(SchemeTopic).where(SchemeTopic.title == "Place value")))
            .scalars()
            .all()
        )
        assert [(t.term_no, t.week_no, t.position) for t in rows] == [(1, 2, 2)]
    async with sm() as s, as_(a, a.cura, a.tenant.root_scope_node_id):
        assert len(await cat.loads(s)) == 2
        [v] = [v for v in await cat.loaded(s) if v["version_id"] == str(a.version)]
        p4 = next(y for y in v["years"] if y["year"] == "P4")
        assert (p4["with_topics"], p4["topics"]) == (2, 3) and p4["subjects"] > 2
        assert [y["year"] for y in v["years"]][:2] == ["N1", "N2"]  # in year order
    bad = _csv(
        ["P4", "MTH", "", "4", "17", "Ab", "x" * 1001],
        ["P4", "MTH", "", "one", "2", "=HYPERLINK(1)", ""],
        ["P4", "XYZ", "", "1", "1", "Unknown subject", ""],
        ["P1", "MTH", "", "1", "1", "A good topic", ""],
    )
    with pytest.raises(ValidationFailed) as exc:
        await _load(sm, a, bad)
    text = str(exc.value.detail)
    for want in (
        "row 2: term is 1 to 3; week is 1 to 16; title is 3 to 200",
        "outcomes are at most 1,000",
        "row 3: term is 1 to 3",
        "may not start with",
        "row 4: XYZ is not in P4",
    ):
        assert want in text
    assert "row 5" not in text  # P1 Mathematics is in the curriculum
    async with (
        sm() as s,
        as_(a, scope=a.tenant.root_scope_node_id),
    ):  # nothing from the bad file was kept
        assert not (
            await s.execute(select(SchemeTopic).where(SchemeTopic.title == "A good topic"))
        ).first()
    for data, match in (
        (_csv(header=("year", "title")), "no column subject_code, subject, term, week, outcomes"),
        (_csv(["P4", "MTH", "", "", "", "", ""]), "no topics"),
        ("year\n".encode("utf-16"), "UTF-8"),
        (b"x" * (cat.MAX_FILE + 1), "larger than 2 MB"),
    ):
        with pytest.raises(ValidationFailed, match=match):
            await _load(sm, a, data)
    monkeypatch.setattr(cat, "MAX_ROWS", 1)
    with pytest.raises(ValidationFailed, match="at most 1 topics"):
        await _load(sm, a, GOOD)
    monkeypatch.setattr(cat, "MAX_ROWS", 20_000)
    monkeypatch.setattr(cat, "MAX_ERRORS", 1)
    with pytest.raises(ValidationFailed) as exc:
        await _load(sm, a, bad)
    assert "row 3" not in str(exc.value.detail)
    with pytest.raises(NotFound):
        await _load(sm, a, GOOD, source="nope")
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        await s.execute(
            update(CurriculumVersion)
            .where(CurriculumVersion.id == a.version)
            .values(status="retired")
        )
    with pytest.raises(ValidationFailed, match="retired"):
        await _load(sm, a, GOOD)


async def test_content_that_is_not_public_needs_permission(sm, world):
    a = await _authority(sm, world)
    root = a.tenant.root_scope_node_id
    with pytest.raises(Forbidden, match=r"permission .*NERDC"):
        await _load(sm, a, GOOD, source=LICENSED)
    with pytest.raises(Forbidden, match="3 to 200"):
        await _load(sm, a, GOOD, source=LICENSED, ref="  x ")
    out = await _load(sm, a, GOOD, source=LICENSED, ref=" NERDC/LIC/2027/014 ")
    assert (out.licence, out.permission_ref, out.topics_added) == (
        "permission_required",
        "NERDC/LIC/2027/014",
        3,
    )
    # Restricted (military) content: a permission reference and a cleared tenant.
    with pytest.raises(Forbidden, match="not cleared"):
        await _load(sm, a, GOOD, source=RESTRICTED, ref="TRADOC/2027/1")
    async with sm() as s, s.begin(), as_(a, scope=root):
        assert await cat.cleared_sources(s) == set()
        await governance.set_config(
            s, scope_node_id=root, key=cat.CLEARED_SETTING, value=[RESTRICTED]
        )
    out = await _load(sm, a, GOOD, source=RESTRICTED, ref="TRADOC/2027/1")
    assert out.licence == "restricted" and out.topics_skipped == 3


async def test_a_programme_becomes_a_universitys_courses(sm, world):
    a = await _setup(sm, world)
    async with sm() as s, s.begin(), as_(a, scope=a.tenant.root_scope_node_id):
        out = await cat.add_programme(s, a.poly.id, "nuc-ccmas-2023", "b-sc-computer-science")
        again = await cat.add_programme(s, a.poly.id, "nuc-ccmas-2023", "b-sc-computer-science")
    assert out == {"added": 34, "skipped": 0} and again == {"added": 0, "skipped": 34}


# --------------------------------------------------------------------------- over HTTP


async def test_http(client, sm, world):
    a = await _authority(sm, world)
    root = a.tenant.root_scope_node_id
    n = iter(range(100))

    async def login(name, scope):
        r = await client.post("/v1/auth/dev-login", json={"tenant_code": "NG-AB", "login": name})
        return {
            "Authorization": f"Bearer {r.json()['access_token']}",
            "X-Scope-Node-Id": str(scope),
        }

    def k(h):
        return h | {"Idempotency-Key": f"c{next(n)}"}

    cura = await login("curriculum@state.example", root)
    head = await login("head@central.example", a.school)
    r = await client.get("/v1/curriculum-catalogue", headers=head)
    assert r.status_code == 200 and len(r.json()["items"]) == 9
    r = await client.get("/v1/curriculum-catalogue/coverage", headers=cura)
    assert r.json()["gaps"] == []
    r = await client.get("/v1/curriculum-catalogue/sources", headers=cura)
    assert any(s["licence"] == "restricted" for s in r.json()["items"])
    r = await client.get("/v1/curriculum-catalogue/military-education", headers=cura)
    assert len(r.json()["institutions"]) == 12 and r.json()["groups"] == []
    r = await client.get("/v1/curriculum-catalogue/nope", headers=cura)
    assert r.status_code == 404
    r = await client.get(
        "/v1/curriculum-catalogue/nuc-ccmas-2023/programmes", params={"q": "law"}, headers=cura
    )
    assert {p["discipline"] for p in r.json()["items"]} >= {"Law"}
    r = await client.get(
        "/v1/curriculum-catalogue/nuc-ccmas-2023/programmes/b-sc-computer-science", headers=cura
    )
    assert len(r.json()["courses"]) == 34
    r = await client.get(
        "/v1/curriculum-catalogue/nerdc-basic-senior-2025/template",
        params={"years": "p4, p5"},
        headers=cura,
    )
    assert r.headers["content-type"].startswith("text/csv")
    assert 'filename="nerdc-basic-senior-2025-topics.csv"' in r.headers["content-disposition"]
    assert {line[:2] for line in r.text.splitlines()[1:]} == {"P4", "P5"}
    r = await client.get(
        "/v1/curriculum-catalogue/nuc-ccmas-2023/template",
        params={"programme": "b-sc-computer-science"},
        headers=cura,
    )
    assert "b-sc-computer-science-topics.csv" in r.headers["content-disposition"]
    files = {"file": ("p4.csv", GOOD, "text/csv")}
    url = f"/v1/curricula/{a.version}/topic-loads"
    r = await client.post(url, files=files, data={"source_id": PUBLIC}, headers=head)
    assert r.status_code == 403  # the State's schemes are written at the State
    r = await client.post(url, files=files, data={"source_id": LICENSED}, headers=cura)
    assert r.status_code == 403 and "permission" in r.text
    r = await client.post(
        url, files=files, data={"source_id": LICENSED, "permission_ref": "NERDC/1"}, headers=cura
    )
    assert r.status_code == 201 and r.json()["topics_added"] == 3
    r = await client.get("/v1/curriculum-loads", headers=head)
    assert r.json()["loads"][0]["permission_ref"] == "NERDC/1" and r.json()["versions"]
    body = {"framework": "nuc-ccmas-2023", "programme": "b-sc-cybersecurity"}
    r = await client.post(
        f"/v1/institutions/{a.poly.id}/catalogue-programmes", json=body, headers=k(cura)
    )
    assert r.status_code == 403
    async with sm() as s, s.begin(), as_(a, scope=root):
        await _user(s, a, "rector@poly.example", "HEAD", a.poly.scope_node_id)
    h = k(await login("rector@poly.example", a.poly.scope_node_id))
    r = await client.post(
        f"/v1/institutions/{a.poly.id}/catalogue-programmes", json=body, headers=h
    )
    assert r.status_code == 201, r.text
    assert r.json()["added"] > 0
    again = await client.post(
        f"/v1/institutions/{a.poly.id}/catalogue-programmes", json=body, headers=h
    )
    assert again.json() == r.json()  # replayed, not run twice


def test_the_catalogue_files_are_small_enough_to_ship():
    total = sum(p.stat().st_size for p in Path(cat.DATA).glob("*.json"))
    assert total < 1_000_000
