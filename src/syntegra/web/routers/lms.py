"""The learning management system (CEDA §24.2, ADR-048): courses, resources, rubrics,
assignments, submissions, the gradebook, and lectures from the classroom to online (ADR-050).
Who may do what is decided in ``syntegra.lms`` from the course's subject: its teacher, the
school's head, the learners who take it and their parents."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from syntegra.core.errors import Forbidden, ValidationFailed
from syntegra.lms import api as lms
from syntegra.lms import lectures, online_tests
from syntegra.platform.blobstore import BlobStore
from syntegra.platform.scanning import Scanner
from syntegra.web.deps import UowDep
from syntegra.web.routers.common import dump
from syntegra.web.schemas import Model

router = APIRouter(prefix="/v1/lms", tags=["Learning (LMS)"])
NO_STORE = {"Cache-Control": "no-store"}


def _ok(v: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(dump(v), status_code=status)


def _store(request: Request) -> BlobStore:
    store: BlobStore = request.app.state.document_store
    return store


def _scanner(request: Request) -> Scanner:
    scanner: Scanner = request.app.state.scanner
    return scanner


def _utc(d: datetime) -> datetime:
    """Stored as naive UTC; a time without a zone is taken as UTC."""
    return d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d


async def _files(files: list[UploadFile]) -> list[lms.FileIn]:
    if len(files) > lms.MAX_FILES:
        raise ValidationFailed(f"attach at most {lms.MAX_FILES} files")
    out = []
    for f in files:
        data = await f.read(lms.MAX_FILE_BYTES + 1)
        out.append(
            lms.FileIn(data, (f.content_type or "").split(";")[0].strip(), f.filename or "file")
        )
    return out


def _file(name: str, mime: str, data: bytes) -> Response:
    return Response(
        data,
        media_type=mime,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "X-Content-Type-Options": "nosniff",
            **NO_STORE,
        },
    )


class CourseBody(Model):
    offering_id: uuid.UUID
    title: str = Field(min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=1000)


class PublishBody(Model):
    published: bool


class LevelBody(Model):
    label: str = Field(min_length=1, max_length=60)
    points: Decimal = Field(ge=0, le=1000)
    descriptor: str = Field(default="", max_length=300)


class CriterionBody(Model):
    id: uuid.UUID | None = None  # changing a rubric: the criterion this one keeps
    title: str = Field(min_length=1, max_length=160)
    levels: list[LevelBody] = Field(min_length=2, max_length=6)


class RubricChange(Model):
    title: str = Field(min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=1000)
    criteria: list[CriterionBody] = Field(min_length=1, max_length=10)


class RubricBody(RubricChange):
    institution_id: uuid.UUID


class AssignmentBody(Model):
    title: str = Field(min_length=3, max_length=200)
    instructions: str = Field(min_length=10, max_length=4000)
    due_at: datetime
    max_score: Decimal = Field(gt=0, le=1000)
    late_policy: str = Field(default="accept", max_length=8)
    rubric_id: uuid.UUID | None = None
    term_id: uuid.UUID | None = None
    component: str | None = Field(default=None, max_length=8)
    time_limit_minutes: int | None = Field(default=None, ge=5, le=240)  # an online test

    def data(self) -> lms.AssignmentIn:
        return lms.AssignmentIn(
            self.title,
            self.instructions,
            _utc(self.due_at),
            self.max_score,
            self.late_policy,
            self.rubric_id,
            self.term_id,
            self.component or None,
            self.time_limit_minutes,
        )


class GradeBody(Model):
    score: Decimal | None = Field(default=None, ge=0, le=1000)
    levels: list[int] | None = Field(default=None, max_length=10)
    feedback: str | None = Field(default=None, max_length=2000)


class NoteBody(Model):
    note: str = Field(min_length=3, max_length=500)


class LectureBody(Model):
    title: str = Field(min_length=3, max_length=200)
    starts_at: datetime
    ends_at: datetime
    delivery: Literal["classroom", "online", "hybrid"] = "classroom"
    room: str | None = Field(default=None, max_length=120)
    provider: Literal["platform", "zoom", "teams", "meet", "other"] | None = None
    join_url: str | None = Field(default=None, max_length=500)
    note: str | None = Field(default=None, max_length=1000)

    def data(self) -> lectures.LectureIn:
        return lectures.LectureIn(
            self.title,
            _utc(self.starts_at),
            _utc(self.ends_at),
            self.delivery,
            self.room,
            self.provider,
            self.join_url,
            self.note,
        )


class RegisterBody(Model):
    learner_ids: list[uuid.UUID] = Field(max_length=500)


class RecordingBody(Model):
    url: str = Field(min_length=10, max_length=500)


class EndBody(Model):
    recording_url: str | None = Field(default=None, max_length=500)


# --------------------------------------------------------------------------- courses


@router.get("/courses", summary="My courses: a teacher's subjects, a learner's or a child's")
async def my_courses(uow: UowDep) -> JSONResponse:
    return _ok({"items": await lms.my_courses(uow.session)})


@router.post("/courses", summary="Open a subject's course (its teacher)")
async def open_course(body: CourseBody, uow: UowDep) -> JSONResponse:
    v = await lms.open_course(uow.session, body.offering_id, body.title, body.description)
    return _ok(v, 201)


@router.get("/courses/{course_id}", summary="A course: its resources and assignments")
async def get_course(course_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.get_course(uow.session, course_id))


@router.get("/courses/{course_id}/gradebook", summary="The gradebook (teacher and head)")
async def gradebook(course_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.gradebook(uow.session, course_id))


@router.post(
    "/courses/{course_id}/resources",
    summary="Add a resource: a document (multipart), a link or a video link",
    status_code=201,
)
async def add_resource(
    course_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    kind: str = Form(max_length=8),
    title: str = Form(min_length=3, max_length=200),
    note: str | None = Form(default=None, max_length=1000),
    url: str | None = Form(default=None, max_length=1000),
    publish: bool = Form(default=True),
    file: UploadFile | None = File(default=None),  # noqa: B008
) -> JSONResponse:
    fin = (await _files([file]))[0] if file is not None else None
    v = await lms.add_resource(
        uow.session,
        course_id,
        kind=kind,
        title=title,
        note=note,
        url=url,
        file=fin,
        store=_store(request),
        scanner=_scanner(request),
        publish=publish,
    )
    return _ok(v, 201)


@router.put("/resources/{resource_id}/published", summary="Publish or withdraw a resource")
async def publish_resource(resource_id: uuid.UUID, body: PublishBody, uow: UowDep) -> JSONResponse:
    return _ok(await lms.publish_resource(uow.session, resource_id, body.published))


@router.get("/resources/{resource_id}/file", summary="Download a document resource")
async def resource_file(resource_id: uuid.UUID, request: Request, uow: UowDep) -> Response:
    return _file(*await lms.resource_file(uow.session, resource_id, _store(request)))


# --------------------------------------------------------------------------- rubrics


@router.get("/rubrics", summary="A school's rubrics")
async def rubrics(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await lms.rubrics(uow.session, institution_id)})


@router.post("/rubrics", summary="Make a rubric for the school")
async def create_rubric(body: RubricBody, uow: UowDep) -> JSONResponse:
    v = await lms.create_rubric(
        uow.session,
        body.institution_id,
        body.title,
        body.description,
        [c.model_dump(mode="json") for c in body.criteria],
    )
    return _ok(v, 201)


@router.put("/rubrics/{rubric_id}", summary="Change a rubric no work has been graded with yet")
async def update_rubric(rubric_id: uuid.UUID, body: RubricChange, uow: UowDep) -> JSONResponse:
    v = await lms.update_rubric(
        uow.session,
        rubric_id,
        body.title,
        body.description,
        [c.model_dump(mode="json") for c in body.criteria],
    )
    return _ok(v)


# --------------------------------------------------------------------------- assignments


@router.post("/courses/{course_id}/assignments", summary="Draft an assignment")
async def create_assignment(
    course_id: uuid.UUID, body: AssignmentBody, uow: UowDep
) -> JSONResponse:
    return _ok(await lms.create_assignment(uow.session, course_id, body.data()), 201)


@router.get("/assignments/{assignment_id}", summary="An assignment, with the work you may see")
async def get_assignment(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.get_assignment(uow.session, assignment_id))


@router.put("/assignments/{assignment_id}", summary="Change a draft assignment")
async def update_assignment(
    assignment_id: uuid.UUID, body: AssignmentBody, uow: UowDep
) -> JSONResponse:
    return _ok(await lms.update_assignment(uow.session, assignment_id, body.data()))


@router.post("/assignments/{assignment_id}/set", summary="Set it: learners and families are told")
async def set_assignment(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.set_assignment(uow.session, assignment_id))


@router.post("/assignments/{assignment_id}/close", summary="Stop taking work")
async def close_assignment(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.close_assignment(uow.session, assignment_id))


@router.post(
    "/assignments/{assignment_id}/submissions",
    summary="Hand in work (multipart): a new version every time",
    status_code=201,
)
async def submit(
    assignment_id: uuid.UUID,
    request: Request,
    uow: UowDep,
    text: str = Form(default="", max_length=20000),
    files: list[UploadFile] = File(default=[]),  # noqa: B008
) -> JSONResponse:
    v = await lms.submit(
        uow.session,
        assignment_id,
        text=text,
        files=await _files(files),
        store=_store(request),
        scanner=_scanner(request),
    )
    return _ok(v, 201)


@router.get("/submissions/{submission_id}/files/{index}", summary="Download a file of a submission")
async def submission_file(
    submission_id: uuid.UUID, index: int, request: Request, uow: UowDep
) -> Response:
    return _file(*await lms.submission_file(uow.session, submission_id, index, _store(request)))


@router.put("/assignments/{assignment_id}/grades/{learner_id}", summary="Grade a learner's work")
async def grade(
    assignment_id: uuid.UUID, learner_id: uuid.UUID, body: GradeBody, uow: UowDep
) -> JSONResponse:
    v = await lms.grade(
        uow.session,
        assignment_id,
        learner_id,
        score=body.score,
        levels=body.levels,
        feedback=body.feedback,
    )
    return _ok(v)


@router.post(
    "/assignments/{assignment_id}/resubmissions/{learner_id}",
    summary="Hand the work back for a new version",
)
async def ask_resubmission(
    assignment_id: uuid.UUID, learner_id: uuid.UUID, body: NoteBody, uow: UowDep
) -> JSONResponse:
    return _ok(await lms.ask_resubmission(uow.session, assignment_id, learner_id, body.note))


@router.post("/assignments/{assignment_id}/release", summary="Release the grades to families")
async def release(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.release(uow.session, assignment_id))


@router.get(
    "/assignments/{assignment_id}/posting",
    summary="What posting would write to the term's result sheet, learner by learner",
)
async def posting(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.posting(uow.session, assignment_id))


@router.post(
    "/assignments/{assignment_id}/post", summary="Post released grades to the term's result sheet"
)
async def post_to_results(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lms.post_to_results(uow.session, assignment_id))


# --------------------------------------------------------------------------- online tests


class QuestionBody(Model):
    stem: str = Field(min_length=3, max_length=2000)
    options: list[str] = Field(min_length=2, max_length=6)
    answer: int = Field(ge=0, le=5)
    marks: Decimal = Field(gt=0, le=100)


class AnswerBody(Model):
    question_id: uuid.UUID
    option: int = Field(ge=0, le=5)  # its position as shown to the learner


@router.get(
    "/assignments/{assignment_id}/questions", summary="An online test's questions (its teacher)"
)
async def test_questions(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await online_tests.questions(uow.session, assignment_id)})


@router.post(
    "/assignments/{assignment_id}/questions",
    status_code=201,
    summary="Add a multiple-choice question to a draft online test",
)
async def add_question(assignment_id: uuid.UUID, body: QuestionBody, uow: UowDep) -> JSONResponse:
    items = await online_tests.add_question(
        uow.session,
        assignment_id,
        stem=body.stem,
        options=body.options,
        answer=body.answer,
        marks=body.marks,
    )
    return _ok({"items": items}, 201)


@router.delete(
    "/assignments/{assignment_id}/questions/{question_id}",
    summary="Remove a question while the test is a draft",
)
async def remove_question(
    assignment_id: uuid.UUID, question_id: uuid.UUID, uow: UowDep
) -> JSONResponse:
    items = await online_tests.remove_question(uow.session, assignment_id, question_id)
    return _ok({"items": items})


@router.post(
    "/assignments/{assignment_id}/test", summary="Start (or carry on with) the online test"
)
async def start_test(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await online_tests.start(uow.session, assignment_id))


@router.put("/assignments/{assignment_id}/test/answer", summary="Choose an option")
async def answer_test(assignment_id: uuid.UUID, body: AnswerBody, uow: UowDep) -> JSONResponse:
    return _ok(await online_tests.answer(uow.session, assignment_id, body.question_id, body.option))


@router.post(
    "/assignments/{assignment_id}/test/hand-in", summary="Hand the test in: it is marked at once"
)
async def hand_in_test(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await online_tests.hand_in(uow.session, assignment_id))


@router.get(
    "/assignments/{assignment_id}/test/results",
    summary="Who has sat the test, and their marks (its teacher)",
)
async def test_results(assignment_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await online_tests.results(uow.session, assignment_id)})


# --------------------------------------------------------------------------- lectures


@router.get("/lectures", summary="My lectures: live now and the next days, across my courses")
async def my_lectures(uow: UowDep) -> JSONResponse:
    return _ok({"items": await lectures.my_lectures(uow.session)})


@router.get("/courses/{course_id}/lectures", summary="A course's lectures")
async def course_lectures(course_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok({"items": await lectures.lectures(uow.session, course_id)})


@router.post(
    "/courses/{course_id}/lectures",
    summary="Schedule a lecture in the classroom, online or both (its teacher)",
    status_code=201,
)
async def schedule_lecture(course_id: uuid.UUID, body: LectureBody, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.schedule_lecture(uow.session, course_id, body.data()), 201)


@router.get("/lectures/{lecture_id}", summary="A lecture, with its register for staff")
async def get_lecture(lecture_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.get_lecture(uow.session, lecture_id))


@router.post("/lectures/{lecture_id}/start", summary="Go live: learners and families are told")
async def start_lecture(lecture_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.start_lecture(uow.session, lecture_id))


@router.post("/lectures/{lecture_id}/register", summary="Mark who is in the classroom")
async def mark_in_room(lecture_id: uuid.UUID, body: RegisterBody, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.mark_in_room(uow.session, lecture_id, body.learner_ids))


@router.post("/lectures/{lecture_id}/end", summary="End the lecture, with its recording if any")
async def end_lecture(lecture_id: uuid.UUID, body: EndBody, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.end_lecture(uow.session, lecture_id, body.recording_url))


@router.put("/lectures/{lecture_id}/recording", summary="Add the recording of an ended lecture")
async def add_recording(lecture_id: uuid.UUID, body: RecordingBody, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.add_recording(uow.session, lecture_id, body.url))


@router.post("/lectures/{lecture_id}/cancel", summary="Cancel a scheduled lecture")
async def cancel_lecture(lecture_id: uuid.UUID, body: NoteBody, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.cancel_lecture(uow.session, lecture_id, body.note))


@router.post("/lectures/{lecture_id}/join", summary="Join online: attendance is recorded")
async def join_lecture(lecture_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.join_lecture(uow.session, lecture_id))


@router.post("/lectures/{lecture_id}/leave", summary="Leave the online lecture")
async def leave_lecture(lecture_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    return _ok(await lectures.leave_lecture(uow.session, lecture_id))


@router.get(
    "/institutions/{institution_id}/teaching-summary",
    summary="Assignments at a school: set, handed in, marked, released, posted to results",
)
async def teaching_summary(institution_id: uuid.UUID, uow: UowDep) -> JSONResponse:
    from syntegra.academic import api as academic

    scope = (await academic.institution(uow.session, institution_id)).scope_node_id
    for perm in ("monitoring:view", lms.APPROVE):
        try:
            await uow.require(perm, scope)
            break
        except Forbidden:
            continue
    else:
        raise Forbidden(
            "the school's teaching summary is for its head and those who oversee it",
            next_action="Ask your administrator for a role at this school.",
        )
    return JSONResponse(dump(await lms.teaching_summary(uow.session, institution_id)))
