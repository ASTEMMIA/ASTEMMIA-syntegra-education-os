# ADR-059: Curriculum catalogue from early childhood to university and military institutions

**Status:** Accepted 2026-12-14. Extends ADR-029 (subjects and curricula), ADR-037 (schemes of
work) and ADR-049 (Army education). Built:
* `academic/data/catalogue/`: a **source register** (26 official documents with authority,
  address, checksum, date and licence) and **nine frameworks** covering every year the platform
  knows, from Creche to doctorate, including the **military education institutions**.
* `syntegra.academic.catalogue`: reading and checking the catalogue, coverage by year, topic
  templates (CSV), **permission-gated topic loads** into a curriculum version, a record of every
  load, and adding a university programme's courses to an institution.
* Web API: `GET /v1/curriculum-catalogue`, `…/coverage`, `…/sources`, `…/{framework}`,
  `…/{framework}/programmes`, `…/{framework}/programmes/{code}`, `…/{framework}/template`;
  `GET /v1/curriculum-loads`; `POST /v1/curricula/{version}/topic-loads` (multipart, 2 MB);
  `POST /v1/institutions/{id}/catalogue-programmes`.
* Command line: `curriculum-catalogue`, `curriculum-template`, `curriculum-import`,
  `curriculum-clear`.
* Migration 0048 (expand-only): table `acad.curriculum_source_load`.

## Context
The owner asked to "download and integrate all the curriculum from the Federal Ministry of
Education across all subjects from kindergarten to university … extend the curriculum to include
all military education institutions; no subject area should be left behind". The owner then
said: "I don't have NERDC permission at the moment but you start creating the catalogue template
either way; once the permission is available it will be loaded."

What is public and what is not (checked 14 December 2026):
* **NERDC** publishes the *Basic and Senior Secondary Education Curriculum Offerings* (8
  September 2025): the subjects for Primary 1–3, Primary 4–6, JSS 1–3 and SSS (core, Science,
  Humanities, Business, six trade subjects). The curriculum content (topics, outcomes, teacher
  guides) is on the NERDC LMIS portal behind registration and needs NERDC's permission. The
  National Early Childhood Curriculum is NERDC's too.
* **NUC** publishes the 17 *Core Curriculum and Minimum Academic Standards* (CCMAS) documents:
  programmes and their course structures (code, title, units, status, level).
* **NBTE** (technical colleges, ND and HND), **NCCE** (NCE) and **NMEC** (adult and non-formal
  education) do not publish their curricula on their sites. NUC's postgraduate benchmark was not
  obtained.
* **Military** schools teach the national curriculum for their level and add military training,
  whose syllabi are restricted.

## Decision
**The catalogue is data in the code, with its provenance.** Each source has a licence:
`public` (address and SHA-256 required), `permission_required`, `restricted` or `not_obtained`.
The catalogue is checked when read (unknown years, sources, kinds or frameworks are errors, and a
test keeps it so), and a test fails if any year from Creche to doctorate has no framework.

**Frameworks** (nine):
| Framework | Years | State |
|---|---|---|
| NERDC National Early Childhood Curriculum | CR, N1, N2, KG | placeholder; content awaits permission |
| NERDC Basic and Senior Secondary (2025 offerings) | P1–SSS3 | **46 subjects** as the notice lists them; content awaits permission |
| NMEC adult and non-formal education | BL, PL, CE | placeholder; source not obtained |
| NBTE technical colleges | TV1–TV3 | placeholder; source not obtained |
| NCCE Nigeria Certificate in Education | NCE1–NCE3 | placeholder; source not obtained |
| NBTE polytechnic ND and HND | ND1–HND2 | placeholder; source not obtained |
| NUC CCMAS | 100L–600L | **219 programmes, 9,636 course lines** in 17 disciplines; structure only |
| NUC postgraduate | PGD, MAS, PHD | placeholder; source not obtained |
| Military education institutions | Creche to doctorate | **12 institutions**, the frameworks each teaches and its restricted military component |

The military list: the Army Command Children and Command Secondary Schools (already loaded as
NG-ARMY-CS), the Nigerian Military School Zaria, Navy Secondary Schools, the Air Force Military
School Jos, Air Force Primary and Comprehensive Schools, the Nigerian Defence Academy, the Air
Force Institute of Technology, the Nigerian Army University Biu, the Nigerian Army College of
Environmental Science and Technology, the Armed Forces Command and Staff College, the National
Defence College, and the corps and service training schools. Each is marked for the Service or
Directorate to confirm.

**Nothing is invented and nothing licensed is copied.** NERDC subjects are those of the public
notice; no NERDC topics, outcomes or schemes are in the repository. From the CCMAS documents only
the programme names and course structures were extracted (a parser over the PDFs' text; course
contents and outcomes are not copied). Where a course title wrapped across lines in the PDF the
line is marked `title_check` (1,256 lines) for confirmation against the source.

**Templates.** `topic_template` writes a CSV with one row per subject (or course) and year:
`year, subject_code, subject, term, week, title, outcomes`. Cells a spreadsheet would run as a
formula are quoted. A university template needs the programme.

**Loading topics** (`import_topics`), by someone with `scheme:manage` where the curriculum is
owned (as for writing a topic by hand):
* the source must be in the register; a source that is not public needs the **permission
  reference** its owner gave (3 to 200 characters), and **restricted** (military) content also
  needs the tenant **cleared** for that source (`curriculum.restricted_sources` at the tenant
  root, set with `curriculum-clear` by the platform operator; locked below);
* the file is UTF-8 CSV of at most 2 MB and 20,000 rows; every row is checked (term 1–3, week
  1–16, title 3–200 characters, outcomes at most 1,000, no formula cells, the subject in that
  year of that curriculum version) and **nothing is kept if any row fails** (the first 50
  problems are listed with row numbers);
* a topic already in the same term and week is skipped, so a corrected file can be loaded again;
* a retired version takes no topics;
* every load is recorded in `acad.curriculum_source_load`: version, source, licence, permission
  reference, file name (without any path), SHA-256, topics added and skipped, who and when.
  It is audited like every table and never edited.

**Coverage.** `GET /v1/curriculum-catalogue/coverage` (and `curriculum-catalogue`, which exits
non-zero on a gap) shows each year, its frameworks and their content state, and the sources by
licence. `GET /v1/curriculum-loads` shows, for each curriculum version in the tenant, how many
subjects in each year have topics, and every load with its provenance.

**Universities.** `POST /v1/institutions/{id}/catalogue-programmes` (by someone with
`class:manage`) adds a CCMAS programme's courses to the institution as its own courses (code,
title, units, level, discipline), skipping codes already used. Each university adds its own 30%.

**Reading** the catalogue needs one of the curriculum roles (`scheme:manage`,
`lesson_plan:write`, `lesson_plan:approve`, `curriculum:oversee`) or `class:manage`.

## When permission arrives
1. NERDC grants permission and gives its reference.
2. The curriculum authority downloads a template (`curriculum-template nerdc-basic-senior-2025`
   or the screen's download), fills it from the NERDC content, and loads it with
   `--source nerdc-curriculum-content --permission-ref <reference>`.
3. For a source not yet obtained (NBTE, NCCE, NMEC, NUC postgraduate), the source is registered
   with its address, checksum and licence, its framework's subjects or programmes are added, and
   the same template and load follow.
4. Military syllabi load only inside a military tenant cleared for `military-training`.

## Consequences
* Every year has a home, and the platform says plainly which content is waiting for whom.
* Licensed content never sits in the repository; it is loaded into the tenant that holds the
  permission, and the reference is kept with it.
* The CCMAS extraction is mechanical: the marked lines and the programmes with no course lines
  extracted (10, where the PDF lays the table out differently) need checking before a university
  relies on them.
* Open: NERDC permission; NBTE, NCCE, NMEC and NUC postgraduate documents; the Services'
  confirmation of the military list and their training syllabi.
