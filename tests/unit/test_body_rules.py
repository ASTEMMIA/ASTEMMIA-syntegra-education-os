from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from syntegra.core.errors import ValidationFailed
from syntegra.governance.structure import load_structure
from syntegra.institutions.body_rules import (
    GRADINGS,
    BodySpec,
    Catalogue,
    Examination,
    check_entry,
    check_link,
    load_catalogue,
    subject_code,
    summarise,
)
from syntegra.mdm.domain import IdentifierScheme, normalize_identifier


def test_bundled_catalogues_are_valid_and_abia_uses_them():
    ng, intl = load_catalogue("ng"), load_catalogue("international")
    codes = {b.code for b in ng.bodies} | {b.code for b in intl.bodies}
    assert {"WAEC", "NECO", "NABTEB", "JAMB", "NUC", "NBTE", "NCCE", "CAMBRIDGE"} <= codes
    assert load_structure("ng-abia").education_bodies == ["ng", "international", "africa"]
    africa = load_catalogue("africa")
    assert {"KNEC", "UNEB", "NECTA", "ZIMSEC", "ZA-DBE"} <= {b.code for b in africa.bodies}
    every = [*ng.bodies, *intl.bodies, *africa.bodies]
    assert len({b.code for b in every}) == len(every)  # unique across the catalogues
    for b in every:
        for e in b.examinations:
            assert e.grading in GRADINGS, f"{b.code} {e.code} names no grading"
            assert e.subject_set is None  # resolved on loading
    waec = {b.code: b for b in ng.bodies}["WAEC"].examinations[0]
    assert len(waec.subjects) > 25 and waec.required_subjects == ["ENGL", "MTH"]


@pytest.mark.parametrize(
    "bad",
    [
        {"code": "x", "name": "Lower", "scope": "national", "roles": ["funding"]},
        {"code": "EXAMS", "name": "No exams", "scope": "national", "roles": ["examination"]},
        {
            "code": "EB",
            "name": "Bad country",
            "scope": "national",
            "roles": ["funding"],
            "countries": ["Nigeria"],
        },
        {"code": "EB", "name": "Bad role", "scope": "national", "roles": ["inspector"]},
        {
            "code": "EB",
            "name": "Dup exams",
            "scope": "national",
            "roles": ["examination"],
            "examinations": [
                {"code": "A", "name": "A", "levels": ["sss"]},
                {"code": "A", "name": "A2", "levels": ["sss"]},
            ],
        },
    ],
)
def test_bad_body_entries_are_refused(bad):
    with pytest.raises(ValidationError):
        BodySpec.model_validate(bad)


def test_duplicate_codes_in_a_catalogue_are_refused():
    b = {"code": "EB", "name": "Body", "scope": "national", "roles": ["funding"]}
    with pytest.raises(ValidationError, match="unique"):
        Catalogue.model_validate({"version": 1, "name": "t", "bodies": [b, b]})


def _check(body, **kw):
    args = dict(
        link_type="exam_centre",
        institution_type="school",
        institution_levels={"sss"},
        exam_code="WASSCE-SC",
        reference="123",
        status="active",
        valid_from=None,
        valid_to=None,
    )
    return check_link(body, **(args | kw))


def test_rules():
    ng = {b.code: b for b in load_catalogue("ng").bodies}
    assert _check(ng["WAEC"]) == []
    assert _check(ng["WAEC"], link_type="nonsense")[0].startswith(
        "'nonsense' is not a kind of link"
    )
    assert "status must be one of" in _check(ng["WAEC"], status="maybe")[0]
    assert (
        _check(
            ng["NUC"],
            link_type="accreditation",
            exam_code=None,
            reference=None,
            institution_type="university",
            institution_levels={"degree"},
        )
        == []
    )
    assert "only an exam centre names an examination" in _check(
        ng["NUC"],
        link_type="accreditation",
        exam_code="X",
        institution_type="university",
        institution_levels={"degree"},
    )
    nabteb = _check(
        ng["NABTEB"],
        exam_code="NBC-NTC",
        institution_type="technical_college",
        institution_levels={"tvet"},
    )
    assert nabteb == []
    assert (
        _check(
            ng["UBEC"],
            link_type="beneficiary",
            exam_code=None,
            reference=None,
            institution_levels={"primary"},
            valid_from=date(2026, 1, 1),
            valid_to=date(2026, 12, 31),
        )
        == []
    )


def test_new_candidate_number_schemes():
    assert normalize_identifier(IdentifierScheme.NECO, "1012 3456ab") == "10123456AB"
    assert normalize_identifier(IdentifierScheme.NABTEB, "nab-2026-0001") == "NAB20260001"
    with pytest.raises(ValidationFailed):
        normalize_identifier(IdentifierScheme.NECO, "12")


def test_adult_and_non_formal_education():
    from syntegra.institutions.domain import InstitutionType, Level, parse_levels, parse_type

    levels, err = parse_levels("Adult literacy; post-literacy")
    assert levels == [Level.ADULT] and err is None
    assert parse_type("", levels) == (InstitutionType.ADULT_LEARNING_CENTRE, None)
    assert parse_type("Mass Literacy Centre", levels)[0] is InstitutionType.ADULT_LEARNING_CENTRE
    assert "Adult level only" in parse_type("Literacy centre", [Level.ADULT, Level.PRIMARY])[1]
    assert "for adult learning centres" in parse_type("School", [Level.PRIMARY, Level.ADULT])[1]
    ng = {b.code: b for b in load_catalogue("ng").bodies}
    assert (
        _check(
            ng["NMEC"],
            link_type="accreditation",
            exam_code=None,
            reference=None,
            institution_type="adult_learning_centre",
            institution_levels={"adult"},
        )
        == []
    )
    assert (
        "does not cover"
        in _check(
            ng["NMEC"],
            link_type="accreditation",
            exam_code=None,
            reference=None,
            institution_levels={"primary"},
        )[0]
    )


# --------------------------------------------------------------------------- ADR-036


@pytest.mark.parametrize(
    "bad",
    [
        {"code": "EX", "name": "Bad grading", "levels": ["sss"], "grading": "stars"},
        {
            "code": "EX",
            "name": "Min above max",
            "levels": ["sss"],
            "min_subjects": 5,
            "max_subjects": 2,
        },
        {
            "code": "EX",
            "name": "Dup subjects",
            "levels": ["sss"],
            "subjects": [{"code": "MTH", "name": "Maths"}, {"code": "MTH", "name": "Maths 2"}],
        },
        {
            "code": "EX",
            "name": "Unknown required",
            "levels": ["sss"],
            "subjects": [{"code": "MTH", "name": "Maths"}],
            "required_subjects": ["ENG"],
        },
        {
            "code": "EX",
            "name": "Too many required",
            "levels": ["sss"],
            "max_subjects": 1,
            "required_subjects": ["ENG", "MTH"],
        },
    ],
)
def test_bad_examinations_are_refused(bad):
    with pytest.raises(ValidationError):
        Examination.model_validate(bad)


def test_a_subject_set_must_exist():
    body = {
        "code": "EB",
        "name": "Body",
        "scope": "national",
        "roles": ["examination"],
        "examinations": [{"code": "EX", "name": "Exam", "levels": ["sss"], "subject_set": "x"}],
    }
    with pytest.raises(ValidationError, match="no subject set 'x'"):
        Catalogue.model_validate({"version": 1, "name": "t", "bodies": [body]})


def test_gradings():
    nine = GRADINGS["nine_point"]
    assert nine.check("C6", None) is None
    assert "a grade is needed" in nine.check(None, None)
    assert [nine.standing(g, None) for g in ("A1", "C6", "D7", "F9")] == [
        "credit",
        "credit",
        "pass",
        "fail",
    ]
    band = GRADINGS["band_9"]
    assert band.scored and band.check(None, Decimal("6.5")) is None
    assert "a score is needed" in band.check(None, None)
    assert "outside" in band.check(None, Decimal("9.5"))
    assert "steps of 0.5" in band.check(None, Decimal("6.3"))
    assert band.standing(None, Decimal("6.5")) == "scored"
    fr = GRADINGS["fr_20"]
    assert [fr.standing(None, Decimal(v)) for v in ("14", "11", "8")] == ["credit", "pass", "fail"]
    assert GRADINGS["percent_50"].standing(None, Decimal("55")) == "pass"
    assert GRADINGS["score_100"].check(None, Decimal("55.5")) is None  # no step


def test_entries_and_summaries():
    ng = {b.code: b for b in load_catalogue("ng").bodies}
    wassce = ng["WAEC"].examinations[0]
    eight = ["ENGL", "MTH", "BIO", "CHE", "PHY", "ECO", "CIV", "CMP"]
    assert check_entry(wassce, eight) == []
    assert check_entry(wassce, [*eight, "ACC", "COM"]) == ["WASSCE-SC allows at most 9 subjects"]
    utme = ng["JAMB"].examinations[0]
    assert (
        summarise(
            utme,
            [
                ("ENGL", "Use of English", None, Decimal(60)),
                ("MTH", "Mathematics", None, Decimal(70)),
            ],
        ).text
        == "Total 130 in 2 subjects"
    )
    loose = Examination.model_validate({"code": "EX", "name": "Exam", "levels": ["sss"]})
    assert summarise(loose, [("X", "X", "A", None)]).text == "1 subject"
    one = summarise(wassce, [("ENGL", "English Language", "A1", None)])
    assert one.text == "1 credit and 1 pass in 1 subject; no credit in General Mathematics"
    ican = ng["ICAN"].examinations[0]
    assert summarise(ican, [("FA", "Financial Accounting", None, Decimal(62))]).text == (
        "Total 62 in 1 subject; 1 passed"
    )
    assert subject_code("Business Studies") == "BUSINESS_STUDIES"
    assert subject_code("Ç") == "SX" and len(subject_code("x" * 40)) == 16


async def test_the_exchange():
    from syntegra.platform.exam_exchange import (
        DevExchange,
        NoExchange,
        SeriesRef,
        build_exchange,
    )
    from syntegra.platform.settings import Settings

    graded = SeriesRef("WAEC", "WASSCE-SC", 2027, "May/June", "4123456", ("A1", "B2", "F9"))
    got = await DevExchange().fetch_results(
        graded, [("1", ["ENGL"]), ("2", ["ENGL"]), ("3", ["ENGL", "MTH"])]
    )
    assert [line.status for line in got] == ["released", "released", "withheld", "withheld"]
    assert (
        got[0].grade in ("A1", "B2")
        and got[0] == (await DevExchange().fetch_results(graded, [("1", ["ENGL"])]))[0]
    )
    no = NoExchange()
    assert not no.supports("WAEC")
    with pytest.raises(RuntimeError):
        await no.fetch_results(graded, [])
    assert isinstance(build_exchange(Settings(env="dev")), DevExchange)
    assert isinstance(build_exchange(Settings(env="prod", exam_exchange="auto")), NoExchange)
    with pytest.raises(RuntimeError, match="dev/test only"):
        build_exchange(Settings(env="prod", exam_exchange="dev"))
