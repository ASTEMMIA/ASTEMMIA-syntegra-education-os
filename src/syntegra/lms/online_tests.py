"""Online tests: computer-based tests for a class, marked automatically, whose grades reach the
result sheet (SMIS-ASM-012, ADR-067).

An online test is an assignment with a time limit and multiple-choice questions:

* **The teacher** writes the questions while the assignment is a draft (two to six options, one
  right, marks each). Setting it needs at least one question and the questions' marks adding up
  to the assignment's maximum. After that the questions are fixed.
* **The learner** starts the test once, before it is due. The server keeps the deadline: the
  time limit from starting, or the due time if sooner. Questions and options are shuffled per
  learner from a seed. Answers are kept by the option's own index, so the order seen does not
  matter. Answers after the deadline are refused, and a test left open is submitted at the
  deadline.
* **Marking:** each right answer earns the question's marks. The grade is released at once, and
  the submission says how many questions were right. The teacher posts it to the result sheet
  part the assignment counts towards (SMIS-ASM-009), like any graded assignment.
* The right answers are never sent to a learner, and nothing is shown to them before they start.
"""

from __future__ import annotations

import random
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from syntegra.core.clock import utcnow
from syntegra.core.context import current_context
from syntegra.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from syntegra.lms import api as lms
from syntegra.lms.models import Assignment, Grade, Submission, TestAttempt, TestQuestion

MAX_QUESTIONS = 100
CENT = Decimal("0.01")


@dataclass(frozen=True, slots=True)
class QuestionView:  # the teacher's view, with the answer
    id: uuid.UUID
    position: int
    stem: str
    options: list[str]
    answer: int
    marks: str


@dataclass(frozen=True, slots=True)
class PaperQuestion:  # the learner's view: shuffled, no answer
    id: uuid.UUID
    number: int
    stem: str
    options: list[str]
    marks: str
    chosen: int | None  # the shown index of the option chosen so far


@dataclass(frozen=True, slots=True)
class Paper:
    assignment_id: uuid.UUID
    title: str
    deadline: datetime
    submitted: bool
    score: str | None
    out_of: str
    questions: list[PaperQuestion]


@dataclass(frozen=True, slots=True)
class ResultLine:
    learner_id: uuid.UUID
    name: str
    state: str  # not_started, in_progress, submitted
    score: str | None
    right: int | None


def _qv(q: TestQuestion) -> QuestionView:
    return QuestionView(
        q.id, q.position, q.stem, list(q.options), q.answer, str(q.marks.quantize(CENT))
    )


async def _questions(session: AsyncSession, assignment_id: uuid.UUID) -> list[TestQuestion]:
    return list(
        (
            await session.execute(
                select(TestQuestion)
                .where(TestQuestion.assignment_id == assignment_id)
                .order_by(TestQuestion.position)
                .execution_options(**lms.BYPASS)
            )
        ).scalars()
    )


async def _test(session: AsyncSession, assignment_id: uuid.UUID) -> tuple[Assignment, lms.Access]:
    x, _c, _o, a = await lms._assignment(session, assignment_id)
    if x.time_limit_minutes is None:
        raise Conflict("this assignment is not an online test")
    return x, a


# --------------------------------------------------------------------------- the teacher


async def questions(session: AsyncSession, assignment_id: uuid.UUID) -> list[QuestionView]:
    x, a = await _test(session, assignment_id)
    lms._teacher(a)
    return [_qv(q) for q in await _questions(session, x.id)]


async def add_question(
    session: AsyncSession,
    assignment_id: uuid.UUID,
    *,
    stem: str,
    options: list[str],
    answer: int,
    marks: Decimal | str | int,
) -> list[QuestionView]:
    x, a = await _test(session, assignment_id)
    lms._teacher(a)
    if x.status != "draft":
        raise Conflict("questions are added while the test is a draft")
    stem = " ".join((stem or "").split())
    opts = [" ".join(str(o).split())[:300] for o in options]
    if len(stem) < 3:
        raise ValidationFailed("write the question")
    if not 2 <= len(opts) <= 6 or any(not o for o in opts):
        raise ValidationFailed("give two to six options, none empty")
    if len({o.casefold() for o in opts}) != len(opts):
        raise ValidationFailed("the options must differ")
    if not 0 <= answer < len(opts):
        raise ValidationFailed("choose which option is right")
    try:
        m = Decimal(str(marks)).quantize(CENT)
    except InvalidOperation:
        raise ValidationFailed("marks are a number") from None
    if not Decimal(0) < m <= Decimal(100):
        raise ValidationFailed("a question is worth more than 0 and at most 100 marks")
    existing = await _questions(session, x.id)
    if len(existing) >= MAX_QUESTIONS:
        raise Conflict(f"a test has at most {MAX_QUESTIONS} questions")
    session.add(
        TestQuestion(
            tenant_id=x.tenant_id,
            scope_node_id=x.scope_node_id,
            assignment_id=x.id,
            position=(existing[-1].position + 1) if existing else 1,
            stem=stem[:2000],
            options=opts,
            answer=answer,
            marks=m,
        )
    )
    await session.flush()
    return await questions(session, x.id)


async def remove_question(
    session: AsyncSession, assignment_id: uuid.UUID, question_id: uuid.UUID
) -> list[QuestionView]:
    x, a = await _test(session, assignment_id)
    lms._teacher(a)
    if x.status != "draft":
        raise Conflict("questions are fixed once the test is set")
    q = next((q for q in await _questions(session, x.id) if q.id == question_id), None)
    if q is None:
        raise NotFound("question not found")
    await session.delete(q)
    await session.flush()
    return await questions(session, x.id)


async def check_ready(session: AsyncSession, x: Assignment) -> None:
    """Before an online test is set: questions, adding up to the maximum."""
    qs = await _questions(session, x.id)
    if not qs:
        raise ValidationFailed("add the test's questions before setting it")
    total = sum((q.marks for q in qs), Decimal(0))
    if total != x.max_score:
        raise ValidationFailed(
            f"the questions are worth {total.quantize(CENT)} marks in all; the test is out of "
            f"{x.max_score.quantize(CENT)}",
            next_action="Change the marks, or the test's maximum, so that they agree.",
        )


# --------------------------------------------------------------------------- the learner


def _order(seed: str, qs: list[TestQuestion]) -> list[tuple[TestQuestion, list[int]]]:
    """The questions in this learner's order, each with its options' order (own indexes)."""
    r = random.Random(seed)  # noqa: S311 - shuffling for fairness, not a secret
    shown = qs[:]
    r.shuffle(shown)
    out = []
    for q in shown:
        idx = list(range(len(q.options)))
        random.Random(f"{seed}:{q.id}").shuffle(idx)  # noqa: S311
        out.append((q, idx))
    return out


async def _attempt(
    session: AsyncSession, x: Assignment, learner_id: uuid.UUID
) -> TestAttempt | None:
    return (
        await session.execute(
            select(TestAttempt)
            .where(TestAttempt.assignment_id == x.id, TestAttempt.learner_id == learner_id)
            .execution_options(**lms.BYPASS)
        )
    ).scalar_one_or_none()


def _learner(a: lms.Access) -> uuid.UUID:
    if a.role != "learner":
        raise Forbidden("only the learner sits their own test")
    return next(iter(a.learners))


async def _paper(session: AsyncSession, x: Assignment, t: TestAttempt) -> Paper:
    qs = await _questions(session, x.id)
    lines = []
    for n, (q, idx) in enumerate(_order(t.seed, qs), start=1):
        own = t.answers.get(str(q.id))
        lines.append(
            PaperQuestion(
                q.id,
                n,
                q.stem,
                [q.options[i] for i in idx],
                str(q.marks.quantize(CENT)),
                idx.index(own) if own is not None else None,
            )
        )
    return Paper(
        x.id,
        x.title,
        t.deadline,
        t.submitted_at is not None,
        str(t.score.quantize(CENT)) if t.score is not None else None,
        str(x.max_score.quantize(CENT)),
        lines,
    )


async def start(session: AsyncSession, assignment_id: uuid.UUID) -> Paper:
    """Start (or carry on with) the test. One sitting per learner; the clock starts now."""
    x, a = await _test(session, assignment_id)
    learner_id = _learner(a)
    t = await _attempt(session, x, learner_id)
    if t is None:
        now = utcnow()
        if x.status != "set":
            raise Conflict("this test is not open")
        if now >= x.due_at:
            raise Conflict("the time for this test has passed")
        assert x.time_limit_minutes is not None
        t = TestAttempt(
            tenant_id=x.tenant_id,
            scope_node_id=x.scope_node_id,
            assignment_id=x.id,
            learner_id=learner_id,
            seed=secrets.token_hex(8),
            started_at=now,
            deadline=min(now + timedelta(minutes=x.time_limit_minutes), x.due_at),
            answers={},
        )
        session.add(t)
        await session.flush()
    elif t.submitted_at is None and utcnow() >= t.deadline:
        await _finish(session, x, t)
    return await _paper(session, x, t)


async def answer(
    session: AsyncSession, assignment_id: uuid.UUID, question_id: uuid.UUID, shown: int
) -> Paper:
    """Choose an option (by its position as shown); it can be changed until the deadline."""
    x, a = await _test(session, assignment_id)
    learner_id = _learner(a)
    t = await _attempt(session, x, learner_id)
    if t is None:
        raise Conflict("start the test first")
    if t.submitted_at is not None:
        raise Conflict("this test is handed in")
    if utcnow() >= t.deadline:
        await _finish(session, x, t)
        raise Conflict("the time is up; the test has been handed in")
    qs = {q.id: q for q in await _questions(session, x.id)}
    if question_id not in qs:
        raise NotFound("question not found")
    idx = dict((q.id, order) for q, order in _order(t.seed, list(qs.values())))[question_id]
    if not 0 <= shown < len(idx):
        raise ValidationFailed("choose one of the options")
    t.answers = {**t.answers, str(question_id): idx[shown]}
    await session.flush()
    return await _paper(session, x, t)


async def hand_in(session: AsyncSession, assignment_id: uuid.UUID) -> Paper:
    x, a = await _test(session, assignment_id)
    learner_id = _learner(a)
    t = await _attempt(session, x, learner_id)
    if t is None:
        raise Conflict("start the test first")
    if t.submitted_at is None:
        await _finish(session, x, t)
    return await _paper(session, x, t)


async def _finish(session: AsyncSession, x: Assignment, t: TestAttempt) -> None:
    """Mark the sitting and release the grade (the submission records what was handed in)."""
    qs = await _questions(session, x.id)
    right = [q for q in qs if t.answers.get(str(q.id)) == q.answer]
    score = sum((q.marks for q in right), Decimal(0)).quantize(CENT)
    now = utcnow()
    t.submitted_at, t.score = min(now, t.deadline), score
    versions = int(
        await session.scalar(
            select(func.count())
            .select_from(Submission)
            .where(Submission.assignment_id == x.id, Submission.learner_id == t.learner_id)
            .execution_options(**lms.BYPASS)
        )
        or 0
    )
    sub = Submission(
        tenant_id=x.tenant_id,
        scope_node_id=x.scope_node_id,
        assignment_id=x.id,
        learner_id=t.learner_id,
        version_no=versions + 1,
        submitted_at=t.submitted_at,
        submitted_by=current_context().user_id,
        text=f"Online test: {len(right)} of {len(qs)} questions right.",
        files=[],
        scan_pending=False,
        status="graded",
    )
    session.add(sub)
    await session.flush()
    # One sitting per learner and no hand grading of a test, so there is no grade yet.
    session.add(
        Grade(
            tenant_id=x.tenant_id,
            scope_node_id=x.scope_node_id,
            assignment_id=x.id,
            learner_id=t.learner_id,
            submission_id=sub.id,
            score=score,
            rubric_scores=[],
            feedback=f"Marked automatically: {len(right)} of {len(qs)} right.",
            status="released",
            graded_by=None,
            graded_at=now,
            released_at=now,
        )
    )
    await lms._event(
        session, x, "graded", t.learner_id, f"online test marked: {score} of {x.max_score}"
    )
    await session.flush()


async def close_expired(session: AsyncSession, x: Assignment) -> int:
    """Hand in every sitting whose time is up (run before the teacher reads the results)."""
    open_ = (
        await session.execute(
            select(TestAttempt)
            .where(
                TestAttempt.assignment_id == x.id,
                TestAttempt.submitted_at.is_(None),
                TestAttempt.deadline <= utcnow(),
            )
            .execution_options(**lms.BYPASS)
        )
    ).scalars()
    n = 0
    for t in list(open_):
        await _finish(session, x, t)
        n += 1
    return n


async def results(session: AsyncSession, assignment_id: uuid.UUID) -> list[ResultLine]:
    """The teacher's view of who has sat the test and their marks."""
    x, a = await _test(session, assignment_id)
    lms._teacher(a)
    await close_expired(session, x)
    _c, o, _a = await lms._course(session, x.course_id)
    attempts = {
        t.learner_id: t
        for t in (
            await session.execute(
                select(TestAttempt)
                .where(TestAttempt.assignment_id == x.id)
                .execution_options(**lms.BYPASS)
            )
        ).scalars()
    }
    qs = await _questions(session, x.id)
    out = []
    for lid, person in await lms._members(session, o):
        t = attempts.get(lid)
        if t is None:
            out.append(ResultLine(lid, lms._name(person), "not_started", None, None))
            continue
        right = sum(1 for q in qs if t.answers.get(str(q.id)) == q.answer)
        done = t.submitted_at is not None
        out.append(
            ResultLine(
                lid,
                lms._name(person),
                "submitted" if done else "in_progress",
                str(t.score.quantize(CENT)) if done and t.score is not None else None,
                right if done else None,
            )
        )
    return out
