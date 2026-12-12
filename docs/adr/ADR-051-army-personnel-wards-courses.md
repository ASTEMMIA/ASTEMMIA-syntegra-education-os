# ADR-051: Army education for the Army's own people: wards, concessions, postings, NAEC courses and NACOE

**Status:** Accepted 2026-12-11. Built (the "Army C" list in ADR-049):
* `syntegra.defence.rules` (framework-free, in the import-linter domain contract): service
  statuses, Army number and code checks, ranks from the reference file, which concession rules a
  ward qualifies for, the schools near a new posting, course results and matriculation numbers.
* `syntegra.defence.personnel`: service personnel, wards and their verification, concession rules
  and ward concessions, posting orders and the transfers they start, the counts for the Army.
* `syntegra.defence.courses`: the NAEC course catalogue, sittings, enrolment, results and each
  member's course record; NACOE programmes, intakes and students.
* Tables (migration 0040, new tables only): `org.service_person`, `org.posting_order`,
  `org.naec_course`, `org.naec_sitting`, `org.naec_enrolment`, `org.nacoe_programme`,
  `org.nacoe_intake`, `org.army_event`; `acad.army_ward`, `acad.posting_transfer`,
  `acad.nacoe_student`; `fin.army_concession_rule`, `fin.army_concession`.
* Reference data `defence/data/army-reference.json` (ranks, NAEC courses, NACOE programmes),
  each marked confirmed or to confirm.
* `/v1/defence/personnel`, `/wards`, `/concession-rules`, `/concessions`, `/postings`,
  `/schools/{id}/posting-transfers`, `/army/welfare`, `/army/reference`, `/naec/...`, `/nacoe/...`.
* Permissions `army_ward:view|record|verify`, `army_concession:set|approve`,
  `army_posting:manage`, `naec_course:view|manage`, `nacoe:manage`, and the role **AEO** (Army
  Education Corps officer).
* Screens: **Wards of personnel** (with the counts, the Directorate's concessions and the wards
  coming to the school after a posting), a ward's page (verify, propose and approve a concession,
  the trail), **Postings** and a posting order's page (start the wards' transfers), **NAEC
  courses** and a sitting's page (enrol, results, close), **NACOE** (programmes, students, admit),
  and **Army sponsor** for parents.
* Demonstration data `defence/data/army-people-demo.json`, loaded by `syntegra seed-army
  --operations` and the browser walk-through `web/e2e/army-people.e2e.mjs`.

**Open (to confirm with the Army before go-live):**
* Rank names and abbreviations, and the format of officers' and soldiers' Army numbers (only the
  characters are checked).
* The NAEC course catalogue: codes, titles, lengths and pass marks are illustrative.
* NACOE programme names and codes; the degree affiliation is as recorded on the estate.
* The Directorate's concession rates: the demonstration rules (100% for children of personnel
  killed in service, 50% deceased, 25% and 15% of tuition for serving and retired) are marked to
  confirm.
* Importing the nominal roll (personnel and posting orders) from the Army's own systems; until
  then they are recorded on the screens.

## Context
ADR-049 put the Army's schools on the platform as ordinary institutions with a military profile.
What makes them the Army's, beyond their estate, is who they serve: the children of serving and
retired personnel, whose fees the Directorate of Command Schools Services reduces, and who move
school when a parent is posted. The Education Corps also trains the Army's own people on its
courses, and the Army College of Education runs NCE and degree programmes.

## Decision
1. **Service personnel are a register of their own.** A member is kept by Army number (unique in
   the service), rank (with its group, officers or soldiers), unit, formation and service status:
   serving, retired, deceased or discharged, and whether killed in service (always deceased).
   A member may be linked to the parent or guardian's person record, but need not be.
2. **A ward links a learner to a member.** It is recorded by the school's registrar or head, or by
   the Army, and verified (or rejected with a reason) by an Education Corps officer who did not
   record it. The ward's record follows the learner to a new school after a transfer.
3. **Who sees a ward:** the registrar and head of the learner's school and the Army authorities
   above it (`army_ward:view`); a parent sees only their own children's (parental responsibility,
   no court order), as everywhere else; teachers and bursars do not.
4. **Concessions use the fees module's own rules.** The Directorate proposes a rule for a basis
   (a service status, or killed in service) worth a percentage of the charges it covers or a
   fixed amount a period; a second officer approves it. A verified ward's concession is proposed,
   then approved by a second officer, when it becomes the learner's funding award (source
   `employer`, the Nigerian Army), so billing runs price it with funding order, caps and periods
   exactly as any other award. Ending a concession (or the ward) ends the award. One live
   concession a ward. Every step is in `org.army_event` (who, when, why) besides the audit chain.
5. **A posting order starts transfers.** Recording a serving member's posting order moves their
   unit and formation; for each verified, enrolled ward, the schools offered are those of the new
   formation that run the ward's level, then those in the new posting's state. Starting the
   transfers calls the learners module's own transfer request, with the posting in the reason and
   the handover note; the receiving school accepts or declines it there, and sees the posting
   order and its reason on the Wards screen. A posting with no transfer started can be cancelled.
6. **NAEC courses** are a catalogue (from the reference file, extendable on the screen). A sitting
   runs a course at an Army school or college with a capacity; serving members of the course's
   rank group are enrolled; results are passed or failed against the pass mark, or withdrawn; a
   sitting closes when every result is in, and its results are then final. A member's course
   record is every sitting they were on.
7. **NACOE programmes use the existing tertiary levels.** A programme is at `nce` (entry NCE 1) or
   `degree` (entry 100 Level, in affiliation with a named university), only where the College's
   levels include it. An intake opens a programme for a session of two semesters with a quota. A
   student is admitted through the learners module (a learner enrolled at the College at the entry
   year), with a matriculation number `NACOE/<year>/<programme>/<serial>`; a serving member who
   studies there is linked to their service record. Withdrawing or graduating ends the enrolment.
8. **Tenancy.** Every new table is tenant-scoped; every foreign key column has an index that
   begins with `tenant_id`, as elsewhere on the platform.

## Consequences
* The Army dashboard can count wards, concessions and posting transfers without names.
* Other services (the Navy, the Air Force) reuse the register, concessions and postings with
  their own reference file.
* Concessions cost nothing extra to reconcile: they are funding in the ledger like any other.
