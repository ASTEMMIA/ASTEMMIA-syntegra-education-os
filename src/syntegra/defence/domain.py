"""Army education (ADR-049): the school types the Nigerian Army runs, the states they are in and
the classes a new school opens with. Framework-free.

The Nigerian Army Education Corps (NAEC) runs the Army's education: its tertiary institutions
(the Nigerian Army College of Education, Sobi, Ilorin, and others) and, through the Directorate
of Command Schools Services (DCSS), the Command Schools in every Division. The Ministry of
Defence's Education Services Department monitors the tri-service schools against the National
Policy on Education and oversees the defence academies. A school's kind, provider, barracks,
state and boarding arrangements are its **military school profile**.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from syntegra.institutions.domain import InstitutionType, Level


@dataclass(frozen=True, slots=True)
class SchoolType:
    code: str
    name: str
    institution_type: InstitutionType
    levels: frozenset[Level]  # levels a school of this kind may offer
    body: str  # the body that registers it: DCSS, NAEC, TRADOC or MOD-ESD


_BASIC = frozenset({Level.ECCDE, Level.PRIMARY})
_SECONDARY = frozenset({Level.JSS, Level.SSS})
_MILITARY = frozenset({Level.TVET, Level.ND, Level.HND})
SCHOOL_TYPES: dict[str, SchoolType] = {
    t.code: t
    for t in (
        SchoolType(
            "CCS",
            "Command Children School",
            InstitutionType.SCHOOL,
            _BASIC | {Level.JSS},  # a few run a junior secondary section
            "DCSS",
        ),
        SchoolType(
            "NAPS",
            "Nigerian Army Nursery and Primary School",
            InstitutionType.SCHOOL,
            _BASIC,
            "DCSS",
        ),
        SchoolType("ACS", "Army Children School", InstitutionType.SCHOOL, _BASIC, "DCSS"),
        SchoolType(
            "NAOWA",
            "NAOWA school (creche to college)",
            InstitutionType.SCHOOL,
            _BASIC | _SECONDARY,
            "DCSS",
        ),
        SchoolType("CSS", "Command Secondary School", InstitutionType.SCHOOL, _SECONDARY, "DCSS"),
        SchoolType(
            "CSSS", "Command Science Secondary School", InstitutionType.SCHOOL, _SECONDARY, "DCSS"
        ),
        SchoolType(
            "CSTS",
            "Command Science Technical Secondary School",
            InstitutionType.SCHOOL,
            _SECONDARY,
            "DCSS",
        ),
        SchoolType(
            "CDSS", "Command Day Secondary School", InstitutionType.SCHOOL, _SECONDARY, "DCSS"
        ),
        SchoolType(
            "VOC",
            "Army or NAOWA vocational centre",
            InstitutionType.TECHNICAL_COLLEGE,
            frozenset({Level.TVET}),
            "DCSS",
        ),
        SchoolType("NMS", "Nigerian Military School", InstitutionType.SCHOOL, _SECONDARY, "DCSS"),
        SchoolType(
            "AEC",
            "Army Education Centre (soldiers' literacy and continuing education)",
            InstitutionType.ADULT_LEARNING_CENTRE,
            frozenset({Level.ADULT}),
            "NAEC",
        ),
        SchoolType(
            "NACOE",
            "Army college of education",
            InstitutionType.COLLEGE_OF_EDUCATION,
            frozenset({Level.NCE, Level.DEGREE}),
            "NAEC",
        ),
        SchoolType(
            "NATI",
            "Army polytechnic or college of technology",
            InstitutionType.POLYTECHNIC,
            frozenset({Level.TVET, Level.ND, Level.HND}),
            "NAEC",
        ),
        SchoolType(
            "NAU",
            "Army university",
            InstitutionType.UNIVERSITY,
            frozenset({Level.DEGREE, Level.POSTGRADUATE}),
            "NAEC",
        ),
        SchoolType(
            "ACAD",
            "Defence academy or staff college",
            InstitutionType.OTHER_TERTIARY,
            frozenset({Level.DEGREE, Level.POSTGRADUATE}),
            "MOD-ESD",
        ),
        SchoolType(
            "TRG",
            "Army training school, corps school or depot",
            InstitutionType.OTHER_TERTIARY,
            _MILITARY,
            "TRADOC",
        ),
        SchoolType(
            "MED",
            "Army medical, nursing or health school",
            InstitutionType.COLLEGE_OF_HEALTH,
            frozenset({Level.TVET, Level.ND, Level.HND, Level.DEGREE}),
            "TRADOC",
        ),
    )
}
PROVIDERS = ("army", "naowa", "defence")  # the Army; the Officers' Wives Association; tri-service
BOARDING = ("day", "boarding", "day_and_boarding")
GENDERS = ("mixed", "boys", "girls")
EMPHASES = ("general", "science", "technical", "military")
# Whether a record has been confirmed against an official source, or is still to confirm (found
# only in secondary sources, or with an inferred detail) before go-live.
VERIFICATION = ("confirmed", "to_confirm")
STATES = (
    "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno",
    "Cross River", "Delta", "Ebonyi", "Edo", "Ekiti", "Enugu", "Federal Capital Territory",
    "Gombe", "Imo", "Jigawa", "Kaduna", "Kano", "Katsina", "Kebbi", "Kogi", "Kwara", "Lagos",
    "Nasarawa", "Niger", "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto", "Taraba",
    "Yobe", "Zamfara",
)  # fmt: skip


def state_name(raw: str) -> str | None:
    """'Osun State', 'osun', 'FCT' -> the canonical state, or None."""
    key = re.sub(r"[^a-z]", "", raw.casefold()).removesuffix("state")
    if key in ("fct", "abuja"):
        return "Federal Capital Territory"
    return next((s for s in STATES if re.sub(r"[^a-z]", "", s.casefold()) == key), None)


@dataclass(frozen=True, slots=True)
class ClassLine:
    year_code: str
    arms: tuple[str, ...]
    capacity: int


# A nursery and primary school as the Directorate sets one up: one class each from Creche to
# Kindergarten 1, then three arms (A, B, C) of each primary year, Primary 1 to Primary 5.
NURSERY_AND_PRIMARY: tuple[ClassLine, ...] = (
    ClassLine("CR", ("A",), 15),
    ClassLine("N1", ("A",), 25),
    ClassLine("N2", ("A",), 25),
    ClassLine("KG", ("A",), 30),
    *(ClassLine(f"P{i}", ("A", "B", "C"), 40) for i in range(1, 6)),
)
# A command secondary school: two arms (A, B) of each year, JSS 1 to SSS 3.
SECONDARY: tuple[ClassLine, ...] = tuple(
    ClassLine(y, ("A", "B"), 40) for y in ("JSS1", "JSS2", "JSS3", "SSS1", "SSS2", "SSS3")
)
PLANS = {"nursery_and_primary": NURSERY_AND_PRIMARY, "secondary": SECONDARY}
