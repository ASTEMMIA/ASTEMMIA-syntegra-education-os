# ADR-056: Video evidence across the platform; building repairs at government schools

**Status:** Accepted 2026-12-14. Extends ADR-040 (infrastructure and inspection) and ADR-034
(scanning uploads). Built:
* `syntegra.platform.media`: the platform's one video rule and its store: types, size, the
  **name, time and description** every video carries, scanning, holding, fingerprint checks.
* Inspection video evidence (`syntegra.inspection.api.add_video`, `video_file`).
* Building repair reports (`syntegra.infrastructure.repairs`) and a new role **WRK** (works and
  maintenance officer) with the new permission `infrastructure:repair`, also given to State
  officers (STA).
* Web API: `POST /v1/inspections/{id}/videos`, `GET /v1/inspections/{id}/videos/{video}`;
  `GET /v1/infrastructure/repairs`, `POST /v1/infrastructure/sites/{institution}/repairs`,
  `GET /v1/infrastructure/repairs/{id}`, `POST …/videos`, `GET …/videos/{video}`,
  `POST …/schedule`, `…/start`, `…/complete`, `…/decline`, `…/confirm`.
* Screens: "Video evidence" on an inspection; "Building repairs" (list, report form, one report
  with its videos, the works department's panel, the school's confirmation).
* Migration 0045 (expand-only): tables `ops.video_evidence` and `infra.repair_report`.
* Test server: `sync-roles` on every update; `demo-logins` adds a works officer, an inspector and
  a school head in NG-AB and NG-ARMY; `demo-attendance` keeps the demonstration registers current.

## Context
The owner asked that on inspection "all video … be uploaded with name and time and description of
the event being reported", applicable across the platform; and then that inspection video "must be
applicable to infrastructure as well", so that "any government school building that needs repairs
be attended to once the video evidence is sent to the appropriate department".

Until now, inspection evidence was text (hashed when captured, ADR-040), infrastructure knew only
network and power outages, and no part of the platform stored video files (learning resources
link to videos; ADR-048).

## Decision
**One rule, one store.** Every video goes through `media.check_report` and `media.check_video`:
* the **name** of the event (3 to 200 characters), **when it happened** (not in the future, and
  not before a limit the caller sets: a year for inspections, 90 days for a repair report, never
  before the problem was first seen for later videos) and a **description** (10 to 2,000
  characters) are all required, by the API (422 when one is missing) and by the form;
* MP4, MOV, 3GP or WebM, recognised by their first bytes (not the name or the declared type), at
  most **50 MB**; refused with 413 before the body is read when larger;
* scanned for malware; malware is refused and nothing is kept; when the scanner is down the video
  is held ("pending"), never served, and scanned by the worker later;
* kept under a server-made key with its SHA-256, which is checked again whenever it is downloaded;
  the file name is made from the event's name and time; the uploader and the upload time come from
  the session, never from the form;
* downloaded as an attachment only (`nosniff`, a sandboxing CSP, `no-store`), by people with the
  right over the record it belongs to.

`ops.video_evidence` holds every video with what it belongs to (`inspection` or `repair`) and its
stage (`evidence`, `reported`, `completed`). Only the scan status ever changes.

**Everywhere else video is refused.** The upload paths built for documents (provider documents,
proofs of deposits, records capture) already accept only PDF and pictures by their first bytes.
Learning resources and assignment submissions (which had no type check) and message attachments
(which accepted text by declared type) now refuse a video, saying it is to be sent with its name,
time and description on an inspection or repair report, or shared as a video link. A test reads
the OpenAPI description and checks that every multipart route asking for a file with a title, time
and description has the video size limit, and that there are exactly four.

**Inspections.** The lead inspector adds video evidence for an area of the framework while the
inspection is in progress, as with written evidence. Schools never see the evidence, written or
video, only the published report (ADR-040).

**Building repairs.** For **government schools** only (a private school's buildings are its
proprietor's):
1. The school's head or administrator (`infrastructure:record`), or a State officer, reports a
   building in need of repair: what (roof, walls, floor, doors and windows, toilets, water,
   electrical, furniture, fence, other), where (building and room), how urgent (routine, urgent,
   emergency), with a video carrying its name, time and description. The report gets a reference
   (`RP-2026-000001`).
2. **Routing to the appropriate department:** everyone holding `infrastructure:repair` at the
   school's scope **or above it** (its LGEA, its board, the State) is told at once, in the app and
   by email; an **emergency** reaches them by every channel, SMS included, and cannot be turned
   off. The platform's scope filter shows each officer only the reports beneath their own scope.
3. The works department schedules the work (team or contractor, a target date within two years),
   starts it, and **completes it with a video of the finished repair**. It may decline a report,
   with a reason. Reports past their target date are marked overdue; emergencies are listed first.
4. The school confirms the repair, or sends it back with a reason, which reopens the work. The
   officer who completed a repair cannot confirm it (a State officer holds both rights).
5. More video can be added by either side while the report is open. Every step is kept in the
   report's history and the audit chain.

## Security, with tests (`tests/integration/test_video_evidence.py`)
* **The rule:** each of the name, time and description missing is refused; a future time, a time
  before the limit, a non-video file, an empty or oversized file are refused; the client checks
  the same before sending.
* **Rights and scope:** only the lead inspector adds inspection video; schools and other
  inspectors cannot, and a school cannot download inspection evidence. Another school's head can
  neither report for, see, nor download a school's repair; an inspector cannot report; a school
  cannot schedule, start or complete; a works officer cannot confirm; nobody confirms their own
  completion.
* **Files:** malware is refused and nothing stored; a video held while the scanner is down is not
  served until a scan finds it clean; one found infected later is never served; a file changed in
  storage is refused by its fingerprint; downloads are attachments, `nosniff`, `no-store`.
* **Retries:** a repair report sent twice with the same idempotency key is recorded once.
* **Private schools:** refused for repairs.

## Consequences
* ClamAV's `StreamMaxLength` must be at least 50 MB, or every video is held as "pending".
* Videos are held in memory while they are checked (one at most 50 MB per request); the test
  server's two workers can take two at a time.
* Video storage grows quickly; the store's lifecycle (keep for the inspection's or repair's
  retention period, then archive) is to be set with the records schedule (ADR-027).

## Open
* Where each State's works department sits (the board, the LGEAs, the Ministry of Works) is set by
  granting WRK at that scope; nothing is assumed.
* Contractors outside the platform; costs, budgets and procurement for repairs.
* Video lessons uploaded to the learning platform with the same rule (today shared as links).
* Compressing or transcoding videos on the server; streaming instead of downloading.
