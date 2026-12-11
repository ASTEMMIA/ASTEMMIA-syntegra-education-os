# ADR-050: Lecture delivery from the classroom to online

**Status:** Accepted 2026-12-11. Built:
* `syntegra.lms.lectures`: lectures of a course held in the classroom, online or both
  (hybrid); scheduling, going live, the classroom register, online joining that records
  attendance, ending with a recording, cancelling with a reason; `delivery()` figures per school.
* Tables in `lms` (migration 0038): `lecture`, `lecture_attendance`.
* `/v1/lms/lectures`, `/v1/lms/courses/{id}/lectures`, `/v1/lms/lectures/{id}/...`.
* Screens: lectures now and in the next 7 days on **Courses and lectures**; a course's lectures
  (with each child's attendance for parents); a lecture page (go live, register, end with the
  recording, join and leave).
* The Army performance dashboard (ADR-049) shows each school's lectures in the last 30 days, how
  many were online or hybrid, how many recorded, and lecture attendance.
* Demonstration lectures for the Army's reporting schools (`syntegra.lms.demo`).

**Open:**
* The video service: "platform" rooms are on `ROOM_BASE` (Jitsi Meet); a self-hosted service and
  its recording storage are for the deployment to choose.
* Attendance from the video service itself (joins are recorded when the learner joins through
  the platform, not from the call's own log).

## Context
Army and State schools teach in classrooms, but some lessons, and most of the Army's training
schools' lectures, need to reach learners who are elsewhere: on posting, on exercise or at home.
Step 3 of the Army's order asked for lecture delivery "from the classroom to online", linked to
the performance dashboard.

## Decision
* **A lecture belongs to a course** and follows its access (ADR-048): the subject's teacher
  schedules and runs it; learners who take the subject join; parents see attendance; the head
  reads every lecture and register.
* **Delivery is explicit:** `classroom` (a room, no link), `online` or `hybrid` (a provider and an
  https link). "platform" makes an unguessable room for the lecture; Zoom, Teams and Meet links
  must be on their own service's host.
* **The link is given only on joining.** A learner can join from 15 minutes before the start
  until the end; joining records their online attendance, and only then is the link shown. A
  parent cannot join for their child.
* **The register** is the teacher's for the classroom and the platform's for online; the
  teacher can go live up to 30 minutes early; a lecture lasts at most 6 hours.
* **Families are told** when a lecture is scheduled, goes live or is cancelled.
* **The dashboard** reads `delivery()` for each school in scope, without bypassing the tenant's
  scope rules.

## Consequences
* One record of who attended, whether in the room or online, for schools and the Army.
* The platform does not carry video; it depends on the chosen service being reachable.
