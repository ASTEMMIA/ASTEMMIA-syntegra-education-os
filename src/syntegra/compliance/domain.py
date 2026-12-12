"""The rules of curriculum compliance (CEDA §24.3, ADR-052), free of any framework.

A class's delivery is measured against the curriculum it follows (the version resolved for its
year): the subjects the curriculum requires against those the class is offered, the topics of the
schemes of work due by this week against those taught at lesson registers, the subjects assessed,
and the lessons and periods given against the periods the curriculum asks for. Each shortfall is a
**gap** with a severity (high, medium, low) and a reason in plain words, e.g. "3 due topics not
taught (first: Fractions); 4 weeks left in the term".

A class's **score** (0 to 100) weighs topic coverage (40), subjects offered (20), subjects
assessed (20) and lessons delivered (20); a part with nothing to measure yet is left out and the
rest are scaled up. The **status** is on track, at risk or off track. Scores roll up to the
school, the authorities above it and the State (or the Army) from sums, never averages of
averages, except the score itself, which is the mean of the classes' scores.

The **learner learning profile** turns a learner's results, coursework, attendance and the
topics they missed into decision-support flags: declining performance, repeated failure,
missing coursework, low attendance and learning gaps. A flag explains itself; it decides nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

SEVERITIES = ("high", "medium", "low")
STATUSES = ("on_track", "at_risk", "off_track")
STATUS_LABELS = {"on_track": "On track", "at_risk": "At risk", "off_track": "Off track"}
ON_TRACK = 80  # a score at or above this, with no high gap, is on track
AT_RISK = 60  # below this a class is off track
BEHIND_HIGH = 4  # due topics not taught before falling behind is serious
WEEKS_LEFT_HIGH = 2  # behind with this few weeks left is serious
LESSONS_FLOOR = 0.5  # lessons registered below this share of the periods due is a gap
ASSESS_FROM = 0.5  # by this share of the term, every subject should have an assessment
WEIGHTS = {"coverage": 40, "subjects": 20, "assessment": 20, "delivery": 20}

GAP_LABELS = {
    "missing_subject": "required subject not offered",
    "not_in_curriculum": "subject not in the class's curriculum",
    "no_teacher": "no teacher assigned",
    "no_scheme": "no scheme of work for the term",
    "behind": "behind the scheme of work",
    "skipped": "topics skipped",
    "unplanned": "lessons taught without an approved plan",
    "no_topic": "lessons with no topic recorded",
    "quiet": "no lesson register for a fortnight",
    "periods_short": "fewer periods than the curriculum requires",
    "lessons_short": "fewer lessons than the periods due",
    "no_assessment": "no assessment recorded",
    "no_curriculum": "no curriculum resolved for the class",
}

# Learner learning profile (decision support only)
DECLINE_POINTS = Decimal(10)  # a fall of this many points between two terms is a decline
MISSING_WORK = 2  # coursework missed before it is flagged
ATTENDANCE_FLOOR = 0.9
MISSED_TOPICS = 2  # topics taught while the learner was away, in one subject
FLAG_LABELS = {
    "declining": "declining performance",
    "repeated_failure": "repeated failure",
    "missing_coursework": "missing coursework",
    "low_attendance": "low attendance",
    "learning_gap": "learning gap",
}


@dataclass(frozen=True, slots=True)
class Gap:
    kind: str
    severity: str
    subject: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class SubjectFacts:
    """What is known about one subject a class is offered, in one term."""

    subject: str
    in_curriculum: bool
    required: bool  # a core subject of the class's curriculum
    teachers: int
    topics: int  # in the scheme for the term
    due: int  # of those, due by this week
    taught_due: int  # of the due topics, those taught at a lesson register
    untaught_due: tuple[str, ...]  # titles of due topics not taught (the first few)
    flags: tuple[str, ...]  # the head's oversight findings (ADR-037)
    registers: int
    no_topic: int
    unplanned: int
    periods_required: int | None  # by the curriculum, per week
    periods_offered: int | None  # timetabled for the class, per week
    assessed: bool  # scores recorded or coursework set this term


@dataclass(frozen=True, slots=True)
class ClassFacts:
    week_now: int | None  # None before the term starts
    weeks: int
    has_curriculum: bool
    missing_required: tuple[str, ...]  # required subjects the class is not offered
    subjects: tuple[SubjectFacts, ...]


@dataclass(frozen=True, slots=True)
class Measure:
    score: int | None
    status: str
    required: int
    offered_required: int
    due: int
    taught_due: int
    assessed: int
    to_assess: int
    lessons: int
    lessons_due: int
    gaps: tuple[Gap, ...]

    @property
    def coverage(self) -> float | None:
        return ratio(self.taught_due, self.due)

    def count(self, severity: str) -> int:
        return sum(1 for g in self.gaps if g.severity == severity)


def ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def weeks_left(facts: ClassFacts) -> int | None:
    return None if facts.week_now is None else max(facts.weeks - facts.week_now, 0)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _behind(s: SubjectFacts, left: int | None) -> Gap:
    missing = s.due - s.taught_due
    first = f" (first: {s.untaught_due[0]})" if s.untaught_due else ""
    tail = "" if left is None else f"; {_plural(left, 'week')} left in the term"
    high = missing >= BEHIND_HIGH or (left is not None and left <= WEEKS_LEFT_HIGH)
    return Gap(
        "behind",
        "high" if high else "medium",
        s.subject,
        f"{_plural(missing, 'due topic')} not taught{first}{tail}",
    )


def subject_gaps(s: SubjectFacts, facts: ClassFacts) -> list[Gap]:
    """The gaps of one subject, from the oversight findings and the curriculum's demands."""
    out: list[Gap] = []
    left = weeks_left(facts)
    if not s.in_curriculum:
        out.append(
            Gap("not_in_curriculum", "low", s.subject, "the class's curriculum does not list it")
        )
    elif "no_scheme" in s.flags:
        out.append(Gap("no_scheme", "medium", s.subject, "no topics in the scheme for this term"))
    if "no_teacher" in s.flags:
        out.append(Gap("no_teacher", "high", s.subject, "nobody is assigned to teach it"))
    if "behind" in s.flags:
        out.append(_behind(s, left))
    if "skipped" in s.flags:
        out.append(Gap("skipped", "medium", s.subject, "a due topic was passed over"))
    if s.unplanned:
        out.append(
            Gap(
                "unplanned",
                "low",
                s.subject,
                f"{_plural(s.unplanned, 'lesson')} on a topic with no approved plan",
            )
        )
    if s.no_topic:
        out.append(
            Gap("no_topic", "low", s.subject, f"{_plural(s.no_topic, 'lesson')} name no topic")
        )
    if "quiet" in s.flags:
        out.append(Gap("quiet", "medium", s.subject, "no lesson register for 14 days"))
    if (
        s.periods_required is not None
        and s.periods_offered is not None
        and s.periods_offered < s.periods_required
    ):
        out.append(
            Gap(
                "periods_short",
                "medium",
                s.subject,
                f"{s.periods_offered} of {s.periods_required} periods a week timetabled",
            )
        )
    due = lessons_due(s, facts)
    started = facts.week_now is not None and facts.week_now >= 3
    if due and started and s.registers < due * LESSONS_FLOOR:
        out.append(
            Gap(
                "lessons_short",
                "medium",
                s.subject,
                f"{s.registers} of {due} lessons registered so far",
            )
        )
    if must_assess(facts) and not s.assessed:
        late = left is not None and left <= WEEKS_LEFT_HIGH
        out.append(
            Gap(
                "no_assessment",
                "high" if late else "medium",
                s.subject,
                "no scores or coursework this term"
                + ("" if left is None else f"; {_plural(left, 'week')} left"),
            )
        )
    return out


def lessons_due(s: SubjectFacts, facts: ClassFacts) -> int:
    """Lessons that should have been given by this week: the periods a week times the weeks."""
    per_week = s.periods_required if s.periods_required is not None else s.periods_offered
    if not per_week or facts.week_now is None:
        return 0
    return per_week * facts.week_now


def must_assess(facts: ClassFacts) -> bool:
    return facts.week_now is not None and facts.week_now >= facts.weeks * ASSESS_FROM


def measure(facts: ClassFacts) -> Measure:
    """A class's gaps, figures and score for one term."""
    gaps: list[Gap] = []
    if not facts.has_curriculum:
        gaps.append(
            Gap(
                "no_curriculum",
                "high",
                None,
                "no curriculum version is adopted for this year above the school",
            )
        )
    for name in facts.missing_required:
        gaps.append(
            Gap("missing_subject", "high", name, "a core subject of the curriculum is not offered")
        )
    due = taught = lessons = lessons_owed = assessed = 0
    for s in facts.subjects:
        gaps += subject_gaps(s, facts)
        due += s.due
        taught += s.taught_due
        owed = lessons_due(s, facts)
        lessons_owed += owed
        lessons += min(s.registers, owed)
        assessed += int(s.assessed)
    required = len(facts.missing_required) + sum(1 for s in facts.subjects if s.required)
    offered = required - len(facts.missing_required)
    to_assess = len(facts.subjects) if must_assess(facts) else 0
    parts = {
        "coverage": ratio(taught, due),
        "subjects": ratio(offered, required),
        "assessment": ratio(min(assessed, to_assess), to_assess),
        "delivery": ratio(lessons, lessons_owed),
    }
    score = weighted(parts)
    return Measure(
        score=score,
        status=status_of(score, any(g.severity == "high" for g in gaps)),
        required=required,
        offered_required=offered,
        due=due,
        taught_due=taught,
        assessed=min(assessed, to_assess),
        to_assess=to_assess,
        lessons=lessons,
        lessons_due=lessons_owed,
        gaps=tuple(sorted(gaps, key=lambda g: (SEVERITIES.index(g.severity), g.subject or ""))),
    )


def weighted(parts: dict[str, float | None]) -> int | None:
    """The score from the parts that can be measured, scaled to 100."""
    have = {k: v for k, v in parts.items() if v is not None}
    total = sum(WEIGHTS[k] for k in have)
    if not total:
        return None
    return round(sum(WEIGHTS[k] * v for k, v in have.items()) * 100 / total)


def status_of(score: int | None, high_gap: bool) -> str:
    if score is None:
        return "off_track" if high_gap else "on_track"
    if score < AT_RISK:
        return "off_track"
    if score < ON_TRACK or high_gap:
        return "at_risk"
    return "on_track"


# --------------------------------------------------------------------------- roll-up


@dataclass(slots=True)
class Tally:
    """Sums behind a roll-up: a school, an authority, the State."""

    classes: int = 0
    demo_classes: int = 0
    scored: int = 0
    score_sum: int = 0
    due: int = 0
    taught_due: int = 0
    required: int = 0
    offered_required: int = 0
    to_assess: int = 0
    assessed: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0
    off_track: int = 0
    institutions: set[str] = field(default_factory=set)

    def add(self, institution: str, m: Measure, *, demo: bool = False) -> None:
        self.classes += 1
        self.demo_classes += int(demo)
        self.institutions.add(institution)
        if m.score is not None:
            self.scored += 1
            self.score_sum += m.score
        self.due += m.due
        self.taught_due += m.taught_due
        self.required += m.required
        self.offered_required += m.offered_required
        self.to_assess += m.to_assess
        self.assessed += m.assessed
        self.high += m.count("high")
        self.medium += m.count("medium")
        self.low += m.count("low")
        self.off_track += int(m.status == "off_track")

    @property
    def score(self) -> int | None:
        return round(self.score_sum / self.scored) if self.scored else None

    @property
    def coverage(self) -> float | None:
        return ratio(self.taught_due, self.due)

    @property
    def status(self) -> str:
        return status_of(self.score, self.high > 0)


# --------------------------------------------------------------------------- learner profile


@dataclass(frozen=True, slots=True)
class TermResult:
    term: str
    total: Decimal
    grade: str | None
    passed: bool | None  # None: the pass mark is not known


@dataclass(frozen=True, slots=True)
class LearnerFlag:
    kind: str
    subject: str | None
    reason: str


def result_flags(subject: str, results: list[TermResult]) -> list[LearnerFlag]:
    """``results`` oldest first: a decline between the last two terms, and repeated failure."""
    out: list[LearnerFlag] = []
    if len(results) >= 2:
        before, last = results[-2], results[-1]
        if before.total - last.total >= DECLINE_POINTS:
            out.append(
                LearnerFlag(
                    "declining",
                    subject,
                    f"down from {before.total} ({before.term}) to {last.total} ({last.term})",
                )
            )
        if before.passed is False and last.passed is False:
            out.append(
                LearnerFlag(
                    "repeated_failure",
                    subject,
                    f"below the pass mark in {before.term} and {last.term}",
                )
            )
    return out


def coursework_flag(subject: str | None, missing: int) -> LearnerFlag | None:
    if missing < MISSING_WORK:
        return None
    return LearnerFlag(
        "missing_coursework", subject, f"{_plural(missing, 'assignment')} past due not handed in"
    )


def attendance_flag(rate: float | None) -> LearnerFlag | None:
    if rate is None or rate >= ATTENDANCE_FLOOR:
        return None
    return LearnerFlag(
        "low_attendance", None, f"attendance this term is {rate:.0%}, below {ATTENDANCE_FLOOR:.0%}"
    )


def gap_flag(subject: str, missed: list[str], untaught: int) -> LearnerFlag | None:
    """Topics taught while the learner was away, or due topics the class was not taught."""
    if len(missed) >= MISSED_TOPICS:
        return LearnerFlag(
            "learning_gap",
            subject,
            f"missed {_plural(len(missed), 'topic')} taught while away (first: {missed[0]})",
        )
    if untaught >= MISSED_TOPICS:
        return LearnerFlag(
            "learning_gap", subject, f"the class has {_plural(untaught, 'due topic')} not taught"
        )
    return None
