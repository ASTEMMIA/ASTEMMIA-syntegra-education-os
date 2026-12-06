"""Education bodies outside the state's own structure (ADR-019). Framework-free.

Examination boards (WAEC, NECO, NABTEB…), admissions (JAMB), regulators (NUC, NBTE, NCCE…),
funders (UBEC, TETFund) and others come from a **catalogue file** per country, as data, like the
jurisdiction structure files (ADR-011). An institution is linked to a body by what the body does:

| Body role                  | Link an institution may have                     |
|----------------------------|--------------------------------------------------|
| examination                | exam_centre (a centre number for one examination) |
| admissions                 | admissions_code (e.g. its JAMB institution code)  |
| regulator                  | accreditation, approval                           |
| funding                    | beneficiary                                       |
| curriculum, professional_… | none: they relate to curricula and staff          |

A link must also fit the body: the institution's type or one of its levels must be among those
the body covers, and an exam centre's examination must be one the body runs for a level the
institution offers.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from syntegra.institutions.domain import InstitutionType, Level

CATALOGUE_DIR = Path(__file__).resolve().parent.parent / "structures" / "bodies"
CODE = r"^[A-Z0-9][A-Z0-9-]{1,23}$"
SUBJECT_CODE = r"^[A-Z0-9][A-Z0-9_-]{1,15}$"


class Role(StrEnum):
    EXAMINATION = "examination"
    ADMISSIONS = "admissions"
    REGULATOR = "regulator"
    FUNDING = "funding"
    CURRICULUM = "curriculum"
    PROFESSIONAL_REGISTRATION = "professional_registration"


class LinkType(StrEnum):
    EXAM_CENTRE = "exam_centre"
    ADMISSIONS_CODE = "admissions_code"
    ACCREDITATION = "accreditation"
    APPROVAL = "approval"
    BENEFICIARY = "beneficiary"


LINKS_BY_ROLE: dict[Role, frozenset[LinkType]] = {
    Role.EXAMINATION: frozenset({LinkType.EXAM_CENTRE}),
    Role.ADMISSIONS: frozenset({LinkType.ADMISSIONS_CODE}),
    Role.REGULATOR: frozenset({LinkType.ACCREDITATION, LinkType.APPROVAL}),
    Role.FUNDING: frozenset({LinkType.BENEFICIARY}),
    Role.CURRICULUM: frozenset(),
    Role.PROFESSIONAL_REGISTRATION: frozenset(),
}
# Links that are meaningless without the body's own number for the institution.
NEEDS_REFERENCE = frozenset({LinkType.EXAM_CENTRE, LinkType.ADMISSIONS_CODE})
STATUSES = ("active", "provisional", "suspended", "withdrawn")

LINK_LABEL = {
    LinkType.EXAM_CENTRE: "exam centre",
    LinkType.ADMISSIONS_CODE: "admissions code",
    LinkType.ACCREDITATION: "accreditation",
    LinkType.APPROVAL: "approval",
    LinkType.BENEFICIARY: "beneficiary",
}


# --------------------------------------------------------------------------- grading (ADR-036)


@dataclass(frozen=True, slots=True)
class Grading:
    """How an examination reports a subject: a grade from a fixed list (best first), or a score
    in a range. ``credit`` and ``passing`` (grades, or the lowest score) drive result summaries:
    a credit is the standard that admissions ask for (C6 or better in WASSCE)."""

    label: str
    grades: tuple[str, ...] = ()
    credit: frozenset[str] = frozenset()
    passing: frozenset[str] = frozenset()  # credits included
    low: Decimal | None = None
    high: Decimal | None = None
    step: Decimal | None = None
    pass_score: Decimal | None = None
    credit_score: Decimal | None = None

    @property
    def scored(self) -> bool:
        return not self.grades

    def check(self, grade: str | None, score: Decimal | None) -> str | None:
        """Why this result is not one the scheme can give; None when it is."""
        if self.grades:
            if not grade:
                return f"a grade is needed ({', '.join(self.grades)})"
            if grade not in self.grades:
                return f"'{grade}' is not a {self.label} grade ({', '.join(self.grades)})"
            return None
        if score is None:
            return f"a score is needed ({self.low} to {self.high})"
        assert self.low is not None and self.high is not None
        if not self.low <= score <= self.high:
            return f"{score} is outside {self.label} ({self.low} to {self.high})"
        if self.step is not None and (score - self.low) % self.step:
            return f"{self.label} scores go in steps of {self.step}"
        return None

    def standing(self, grade: str | None, score: Decimal | None) -> str:
        """credit, pass, fail, or 'scored' for a score with no pass mark."""
        if self.grades:
            if grade in self.credit:
                return "credit"
            return "pass" if grade in self.passing else "fail"
        if score is None or self.pass_score is None:
            return "scored"
        if self.credit_score is not None and score >= self.credit_score:
            return "credit"
        return "pass" if score >= self.pass_score else "fail"


def _letters(label: str, grades: str, credit: int, passing: int) -> Grading:
    """Grades best first; the first ``credit`` are credits and the first ``passing`` pass."""
    g = tuple(grades.split())
    return Grading(label, g, frozenset(g[:credit]), frozenset(g[:passing]))


def _scores(
    label: str,
    low: str,
    high: str,
    step: str | None = None,
    *,
    minimum: str | None = None,
    credit: str | None = None,
) -> Grading:
    return Grading(
        label,
        low=Decimal(low),
        high=Decimal(high),
        step=Decimal(step) if step else None,
        pass_score=Decimal(minimum) if minimum else None,
        credit_score=Decimal(credit) if credit else None,
    )


GRADINGS: dict[str, Grading] = {
    # West Africa: WAEC, NECO, NABTEB, NBAIS. C6 or better is a credit; D7 and E8 pass.
    "nine_point": _letters("nine-point", "A1 B2 B3 C4 C5 C6 D7 E8 F9", 6, 8),
    "uneb_nine": _letters("UNEB nine-point", "D1 D2 C3 C4 C5 C6 P7 P8 F9", 6, 8),
    "dcpf": _letters("distinction, credit, pass", "A C P F", 2, 3),  # NECO BECE
    "letter_astar_g": _letters("A* to G", "A* A B C D E F G U", 4, 8),  # IGCSE, O Level
    "letter_astar_e": _letters("A* to E", "A* A B C D E U", 4, 6),  # AS and A Level, IAL
    "nine_to_one": _letters("9 to 1", "9 8 7 6 5 4 3 2 1 U", 6, 9),  # International GCSE
    "letter_a_e": _letters("A to E", "A B C D E U", 3, 5),  # ZIMSEC O Level
    "letter_a_f": _letters("A to F", "A B C D E F", 3, 5),  # JUPEB, IJMB, UACE
    "necta": _letters("NECTA", "A B C D F", 3, 4),
    "kcse": _letters("KCSE", "A A- B+ B B- C+ C C- D+ D D- E", 6, 11),
    "csec": _letters("CXC", "I II III IV V VI", 3, 3),
    "points_9": _letters("points 1 to 9", "1 2 3 4 5 6 7 8 9", 6, 8),  # MSCE, ECZ
    "nsc_7": _letters("NSC achievement levels", "7 6 5 4 3 2 1", 4, 6),
    "ib_7": _letters("IB 7 to 1", "7 6 5 4 3 2 1", 4, 5),
    "ap_5": _letters("AP 5 to 1", "5 4 3 2 1", 3, 3),
    "btec": _letters("BTEC", "D* D M P U", 3, 4),
    "dmp": _letters("distinction, merit, pass", "Distinction Merit Pass Fail", 2, 3),
    "pass_fail": _letters("pass or fail", "Pass Fail", 1, 1),
    "score_100": _scores("score out of 100", "0", "100"),  # UTME, NCEE: no pass mark per paper
    "percent_50": _scores("percentage, pass at 50", "0", "100", minimum="50"),
    "sat_section": _scores("SAT section score", "200", "800", "10"),
    "act": _scores("ACT score", "1", "36", "1"),
    "band_9": _scores("IELTS band", "0", "9", "0.5"),
    "band_6": _scores("TOEFL band", "1", "6", "0.5"),
    "det": _scores("Duolingo English Test score", "10", "160", "5"),
    "gmat_focus": _scores("GMAT Focus score", "205", "805", "10"),
    "cambridge_english": _scores("Cambridge English Scale", "80", "230", "1"),
    "pte": _scores("PTE score", "10", "90", "1"),
    "checkpoint": _scores("Checkpoint score", "0", "6", "0.1"),
    "fr_20": _scores("mark out of 20", "0", "20", minimum="10", credit="12"),
    "certiport": _scores("score out of 1000", "0", "1000", minimum="700"),
}


Category = Literal[
    "primary",  # end of primary, entrance to secondary (NCEE)
    "junior",  # end of junior secondary (BECE, Checkpoint)
    "school_certificate",  # senior school leaving (WASSCE, SSCE, IGCSE, KCSE)
    "pre_university",  # A level, IB Diploma, JUPEB, IJMB
    "admissions",  # admission tests (UTME, SAT, ACT, GMAT)
    "vocational",  # technical and trade (NABTEB, City & Guilds, BTEC)
    "language",  # English and other language tests (IELTS, TOEFL)
    "professional",  # professional bodies' examinations (ICAN, ACCA, TRCN)
    "digital",  # digital skills certification (ICDL, Microsoft Office Specialist)
    "music",  # graded music examinations
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExamSubject(_Model):
    code: str = Field(pattern=SUBJECT_CODE)  # the national subject code where there is one
    name: str = Field(min_length=2, max_length=120)


class Examination(_Model):
    code: str = Field(pattern=CODE)
    name: str
    levels: list[Level] = Field(min_length=1)
    category: Category | None = None
    # centre: the institution enters its own learners through its centre number (ADR-036);
    # individual: candidates register themselves and the institution records their numbers.
    entry: Literal["centre", "individual"] = "centre"
    grading: str | None = None  # a key of GRADINGS; None: grades as the body reports them
    years: list[str] = []  # class years whose learners are entered, e.g. ["SSS3"]; empty: any
    subjects: list[ExamSubject] = []  # empty: any subject the body offers, named on entry
    subject_set: str | None = None  # a catalogue's shared list, resolved when it is loaded
    min_subjects: int = Field(default=1, ge=1, le=20)
    max_subjects: int = Field(default=12, ge=1, le=20)
    required_subjects: list[str] = []  # codes every candidate must take
    key_subjects: list[str] = []  # codes a result summary names, e.g. English and Mathematics

    @field_validator("grading")
    @classmethod
    def _grading(cls, v: str | None) -> str | None:
        if v is not None and v not in GRADINGS:
            raise ValueError(f"no grading scheme '{v}' ({', '.join(sorted(GRADINGS))})")
        return v

    @model_validator(mode="after")
    def _subjects(self) -> Examination:
        if self.min_subjects > self.max_subjects:
            raise ValueError(f"{self.code}: min_subjects is above max_subjects")
        codes = [s.code for s in self.subjects]
        if len(codes) != len(set(codes)):
            raise ValueError(f"{self.code}: subject codes must be unique")
        if self.subjects:
            unknown = set(self.required_subjects + self.key_subjects) - set(codes)
            if unknown:
                raise ValueError(
                    f"{self.code}: {', '.join(sorted(unknown))} not among its subjects"
                )
        if len(self.required_subjects) > self.max_subjects:
            raise ValueError(f"{self.code}: more required subjects than max_subjects")
        return self


class Covers(_Model):
    levels: list[Level] = []
    types: list[InstitutionType] = []
    # Empty: any ownership. ["public"]: government-owned only, e.g. TETFund, UBEC (ADR-021).
    ownership: list[Literal["public", "private"]] = []


class BodySpec(_Model):
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=3, max_length=200)
    scope: Literal["international", "regional", "national", "state"]
    countries: list[str] = []  # ISO 3166-1 alpha-2; empty means any country
    roles: list[Role] = Field(min_length=1)
    covers: Covers = Covers()
    examinations: list[Examination] = []
    note: str | None = None

    @field_validator("countries")
    @classmethod
    def _iso(cls, v: list[str]) -> list[str]:
        for c in v:
            if len(c) != 2 or not c.isalpha() or not c.isupper():
                raise ValueError(f"{c!r} is not an ISO 3166-1 alpha-2 country code")
        return v

    @model_validator(mode="after")
    def _exams(self) -> BodySpec:
        codes = [e.code for e in self.examinations]
        if len(codes) != len(set(codes)):
            raise ValueError(f"{self.code}: examination codes must be unique")
        if Role.EXAMINATION in self.roles and not self.examinations:
            raise ValueError(f"{self.code}: an examination body must list its examinations")
        return self

    @property
    def link_types(self) -> frozenset[LinkType]:
        out: frozenset[LinkType] = frozenset()
        for r in self.roles:
            out |= LINKS_BY_ROLE[r]
        return out


class Catalogue(_Model):
    version: int
    name: str
    description: str | None = None
    # Subject lists several examinations share (e.g. WAEC's and NECO's senior school subjects).
    subject_sets: dict[str, list[ExamSubject]] = {}
    bodies: list[BodySpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> Catalogue:
        codes = [b.code for b in self.bodies]
        if len(codes) != len(set(codes)):
            raise ValueError("body codes must be unique within a catalogue")
        return self

    @model_validator(mode="after")
    def _resolve_subject_sets(self) -> Catalogue:
        bodies = []
        for b in self.bodies:
            exams = []
            for e in b.examinations:
                if e.subject_set is not None:
                    if e.subject_set not in self.subject_sets:
                        raise ValueError(f"{b.code} {e.code}: no subject set '{e.subject_set}'")
                    e = Examination.model_validate(
                        e.model_dump()
                        | {
                            "subjects": [s.model_dump() for s in self.subject_sets[e.subject_set]],
                            "subject_set": None,
                        }
                    )
                exams.append(e)
            bodies.append(b.model_copy(update={"examinations": exams}))
        object.__setattr__(self, "bodies", bodies)
        return self


def load_catalogue(name_or_path: str) -> Catalogue:
    """A bundled catalogue by name (``ng``, ``international``) or a path to a JSON file."""
    path = Path(name_or_path)
    if not path.suffix:
        path = CATALOGUE_DIR / f"{name_or_path}.json"
    return Catalogue.model_validate(json.loads(path.read_text(encoding="utf-8")))


def check_link(
    body: BodySpec,
    *,
    link_type: str,
    institution_type: str,
    institution_levels: set[str],
    institution_ownership: str = "public",
    exam_code: str | None,
    reference: str | None,
    status: str,
    valid_from: date | None,
    valid_to: date | None,
) -> list[str]:
    """Every reason this link cannot be recorded; empty when it can."""
    errors: list[str] = []
    try:
        kind = LinkType(link_type)
    except ValueError:
        return [f"'{link_type}' is not a kind of link ({', '.join(t.value for t in LinkType)})"]
    if kind not in body.link_types:
        allowed = ", ".join(sorted(LINK_LABEL[t] for t in body.link_types)) or "none"
        errors.append(
            f"{body.code} does not record {LINK_LABEL[kind]} links for institutions "
            f"(it records: {allowed})"
        )
        return errors
    covered_types = {t.value for t in body.covers.types}
    covered_levels = {lv.value for lv in body.covers.levels}
    if institution_type not in covered_types and not (institution_levels & covered_levels):
        errors.append(f"{body.code} does not cover this kind of institution")
    if body.covers.ownership and institution_ownership not in body.covers.ownership:
        which = "government-owned" if body.covers.ownership == ["public"] else "private"
        errors.append(f"{body.code} covers {which} institutions only")
    if kind in NEEDS_REFERENCE and not (reference or "").strip():
        errors.append(f"a {LINK_LABEL[kind]} needs {body.code}'s number for the institution")
    if kind is LinkType.EXAM_CENTRE:
        exams = {e.code: e for e in body.examinations}
        if not exam_code:
            errors.append(f"say which {body.code} examination ({', '.join(exams)})")
        elif exam_code not in exams:
            errors.append(f"{body.code} has no examination '{exam_code}' ({', '.join(exams)})")
        else:
            exam_levels = {lv.value for lv in exams[exam_code].levels}
            if not (institution_levels & exam_levels):
                errors.append(
                    f"{exam_code} is for {', '.join(sorted(exam_levels)).upper()}, "
                    "which this institution does not offer"
                )
    elif exam_code:
        errors.append("only an exam centre names an examination")
    if status not in STATUSES:
        errors.append(f"status must be one of {', '.join(STATUSES)}")
    if valid_from and valid_to and valid_to < valid_from:
        errors.append("valid_to is before valid_from")
    return errors


# --------------------------------------------------------------------------- entries and results


def subject_code(name: str) -> str:
    """A code for a subject the catalogue does not list, from its name: 'Business Studies' →
    BUSINESS_STUDIES (at most 16 characters)."""
    code = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_")[:16].rstrip("_")
    return code if len(code) >= 2 else f"S{code}X"[:16]


def check_entry(exam: Examination, codes: list[str]) -> list[str]:
    """Every reason a candidate cannot be entered for these subjects; empty when they can."""
    errors: list[str] = []
    if len(codes) != len(set(codes)):
        errors.append("a subject is listed twice")
    n = len(set(codes))
    if n < exam.min_subjects:
        errors.append(f"{exam.code} needs at least {exam.min_subjects} subjects")
    if n > exam.max_subjects:
        errors.append(f"{exam.code} allows at most {exam.max_subjects} subjects")
    if exam.subjects:
        names = {s.code: s.name for s in exam.subjects}
        unknown = sorted(set(codes) - set(names))
        if unknown:
            errors.append(f"{exam.code} has no subject {', '.join(unknown)}")
        missing = [names[c] for c in exam.required_subjects if c not in codes]
        if missing:
            errors.append(f"every {exam.code} candidate takes {', '.join(missing)}")
    return errors


@dataclass(frozen=True, slots=True)
class ResultSummary:
    subjects: int  # with a result
    credits: int
    passes: int  # credits included
    total: Decimal | None  # scored examinations
    key_missing: list[str]  # key subjects without a credit (a pass, for scored ones)
    text: str


def summarise(
    exam: Examination, results: list[tuple[str, str, str | None, Decimal | None]]
) -> ResultSummary:
    """A candidate's results, (code, name, grade, score) per subject, in a line: "5 credits
    and 7 passes in 8 subjects; credits in English Language and Mathematics"."""
    grading = GRADINGS.get(exam.grading or "")
    n = len(results)
    if grading is None:
        return ResultSummary(n, 0, 0, None, [], f"{n} subject{'s' if n != 1 else ''}")
    standing = {code: grading.standing(g, sc) for code, _, g, sc in results}
    credits = sum(1 for v in standing.values() if v == "credit")
    passes = credits + sum(1 for v in standing.values() if v == "pass")
    names = {s.code: s.name for s in exam.subjects} | {code: nm for code, nm, _, _ in results}
    good = {"credit"} if not grading.scored else {"credit", "pass", "scored"}
    key_missing = [names.get(k, k) for k in exam.key_subjects if standing.get(k) not in good]
    if grading.scored:
        total = sum((sc for _, _, _, sc in results if sc is not None), Decimal(0))
        text = f"Total {total.normalize():f} in {n} subject{'s' if n != 1 else ''}"
        if grading.pass_score is not None:
            text += f"; {passes} passed"
        return ResultSummary(n, credits, passes, total, key_missing, text)
    text = f"{credits} credit{'s' if credits != 1 else ''} and {passes} pass"
    text += f"{'es' if passes != 1 else ''} in {n} subject{'s' if n != 1 else ''}"
    keys = [names.get(k, k) for k in exam.key_subjects]
    if keys and not key_missing:
        text += f"; credits in {' and '.join(keys)}"
    elif key_missing:
        text += f"; no credit in {' or '.join(key_missing)}"
    return ResultSummary(n, credits, passes, None, key_missing, text)
