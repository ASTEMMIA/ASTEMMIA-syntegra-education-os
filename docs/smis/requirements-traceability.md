# SMIS requirements traceability

Source: `docs/source/SMIS-functional-document.docx` (the owner's SMIS functional document, about
120,000 words; extracted with pandoc). From about line 6,900 of the extraction onward, the source
repeats its first half, apart from a case study and the timetable, parents' meetings, room booking
and clubs sections. Each capability below is counted once, with the source line range of its first
occurrence in the extraction.

The catalogue lists every functional capability the document describes, each with an identifier
`SMIS-<area>-NNN`. Each one is mapped to what the platform already has, by ADR and module, and
marked:

* **Covered**: built, tested and on screen.
* **Partial**: built in part; the gap is named.
* **Missing**: nothing yet.
* **Out of scope**: a third-party product or a UK statutory standard with no Nigerian equivalent,
  noted so that nothing is silently dropped. Where a Nigerian equivalent exists, it is mapped instead
  (JCQ and VAN to WAEC, NECO and NABTEB exchanges in ADR-036; HMRC MTD to FIRS; BACS AUDDIS to
  Paystack and NIBSS direct debit).

Benefit statements ("saves time", "IT support available", a customer success manager) are not
capabilities and are not listed.

The summary at the end counts each status per area and gives the phased build plan. Admissions and
attendance are built first, as the owner asked.

## Catalogue
### ADM — Admissions (source §School standard modules; "School Admissions Software" lines 2572-2746; Website Admissions lines 453-455; Analytics 265-267)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-ADM-001 | Record enquiries from every channel (phone, walk-in, email, website, event, referral) with the child, family contact and year of entry | Covered | ADR-063 enquiries, all channels |
| SMIS-ADM-002 | Track the marketing source of each enquiry (campaign, referral, advert, website, social, agent) | Covered | ADR-063 marketing sources with cost |
| SMIS-ADM-003 | Website admissions: a public enquiry form the school embeds in its own site, entered straight into the system, branded colours | Covered | ADR-063 website enquiry form `/app/enquire` (CAPTCHA, rate limit, school colour); linked, not framed (CSP) |
| SMIS-ADM-004 | Prospectus requests: record and fulfil (sent by email or post) with date sent | Covered | ADR-063 prospectus requested and sent (email, post, in person) |
| SMIS-ADM-005 | Plan open days, tours, taster days and meetings with capacity; book families on; record attendance | Covered | ADR-063 events with capacity, bookings and attendance |
| SMIS-ADM-006 | Individual visits and tours booked against an enquiry, with the member of staff and outcome | Covered | ADR-063 private tours and meetings against the enquiry |
| SMIS-ADM-007 | Convert an enquiry into an application without retyping | Covered | ADR-063 enquiry → application |
| SMIS-ADM-008 | Applications through a customisable workflow with stages, history and decision deadline | Covered | ADR-029 application states, 10-working-day SLA, history |
| SMIS-ADM-009 | Assessments and interviews scheduled with date, time, interviewer and outcome, alongside entrance tests | Covered | ADR-063 interviews and assessments with interviewer, score and outcome; ADR-045 entrance tests |
| SMIS-ADM-010 | Offers with an expiry; acceptance and decline recorded | Covered | ADR-029 offer, accept, decline, expiry |
| SMIS-ADM-011 | Automated, points-based waiting list ranked fairly (criteria such as sibling, catchment, staff child, assessment, date) | Covered | ADR-063 points from published criteria and the assessment; offer-next by the head |
| SMIS-ADM-012 | Places per year group (planned admission number) so offers respect capacity | Covered | ADR-063 places per year; offers stop when committed |
| SMIS-ADM-013 | Standardised letters and emails from templates with merge fields (acknowledgement, invitation, offer, regret), each send logged | Covered | ADR-063 templates with checked merge fields; emailed or printed, kept as sent |
| SMIS-ADM-014 | Enrol an accepted applicant into a learner record and class | Covered | ADR-029 `enrol_applicant` |
| SMIS-ADM-015 | Conversion ratios: enquiry → visit → application → offer → acceptance → enrolment, by source, year and period | Covered | ADR-063 funnel by period and year |
| SMIS-ADM-016 | Marketing reports: enquiries and enrolments by source, cost per enrolment where costs are known | Covered | ADR-063 marketing return per source, cost per enrolment, CSV |
| SMIS-ADM-017 | Admissions dashboard with visuals for leaders (funnel, trend, sources, upcoming events, overdue decisions) | Covered | ADR-063 admissions dashboard |
| SMIS-ADM-018 | Pupil planning lists: projected numbers per year group for the next session | Covered | ADR-063 planning list per year, CSV |
| SMIS-ADM-019 | Private registration of schools, providers and their admissions counted by the regulator | Partial | ADR-014/054; counting admissions across the regulatory link open in STATUS |
| SMIS-ADM-020 | Entrance examinations and placement offered through admissions | Covered | ADR-045 |
| SMIS-ADM-021 | Public admissions page listing a school's open intakes (years, dates, fee) | Covered | ADR-065 `/app/apply`, `GET /v1/public/{state}/institutions/{id}/intakes` |
| SMIS-ADM-022 | Applicant account by emailed code; drafts saved and resumed | Covered | ADR-065 hashed codes (10 min, 5 tries), token in a header, whitelisted drafts |
| SMIS-ADM-023 | Multi-step application form configurable per school and intake (child, parents, previous school, medical, SEND, questions, consent) | Covered | ADR-065 intake sections, documents and questions |
| SMIS-ADM-024 | Document uploads validated, scanned and stored privately | Covered | ADR-065 sniffed PDF/JPEG/PNG, 10 MB, scanned, private store |
| SMIS-ADM-025 | Application fee through billing: card, transfer, cash | Covered | ADR-065 school's Paystack account or the office's receipt (ADR-055 billing) |
| SMIS-ADM-026 | Reference number with email and text acknowledgement | Covered | ADR-065 on submission |
| SMIS-ADM-027 | Family tracks status from submitted to enrolled | Covered | ADR-065 status and history in plain words |
| SMIS-ADM-028 | Family books an interview or test slot | Covered | ADR-065 intake slots with capacity, become ADR-063 interviews |
| SMIS-ADM-029 | Family accepts or declines an offer online; enrolment without re-keying | Covered | ADR-065 respond; ADR-029 enrolment from the application |
| SMIS-ADM-030 | Staff inbox and review of online applications, feeding dashboard and reports | Covered | ADR-065 channel `online` in the ADR-029/062 inbox, online form and documents on the application |
| SMIS-ADM-031 | Mandatory passport photograph on every application, renewed every two years, approved maker-checker, carried to the learner at enrolment | Covered | ADR-065 `platform.photos` |
| SMIS-ADM-032 | Photo privacy: private storage, short-lived signed links, viewing logged, deletion on rejection or withdrawal | Covered | ADR-065 |

### ATT — Attendance (source "Teaching – Attendance" lines 595-615; "Classroom attendance tracking" lines 2902-3092; Staff app 873-895)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-ATT-001 | Take registers on any device, live | Covered | ADR-032 class registers; responsive web app and installable app (ADR-039) |
| SMIS-ATT-002 | Configurable school day: sessions and teaching periods with times, per school | Covered | ADR-064 the school day: sessions with register closing times, periods and breaks |
| SMIS-ATT-003 | School-defined attendance codes (types of presence and absence, authorised or not, statistical meaning) | Covered | ADR-064 school codes with meanings, counted as the four marks |
| SMIS-ATT-004 | Form, set and class registers; Quick Mark for form, house or group registers | Partial | Class and lesson registers with Mark everyone present (ADR-064); house and group registers wait for houses (SMIS-SIS-004) |
| SMIS-ATT-005 | Late arrivals with time and minutes late; late-after-close-of-register handling | Covered | ADR-064 arrival time, minutes late, late after closing as U |
| SMIS-ATT-006 | Early leavers and signing out during the day, with reason and who collected | Covered | ADR-064 early leavers signed out and back, with who collected |
| SMIS-ATT-007 | Parent absence reporting in advance or on the day, approved by the school | Covered | ADR-035 absence requests |
| SMIS-ATT-008 | Automated SMS and app notifications to parents on absence | Covered | ADR-035 absence alerts (lateness alerts open) |
| SMIS-ATT-009 | Automated follow-up: unexplained absences chased until a reason is recorded | Covered | ADR-064 follow-ups opened daily, contacts recorded, resolved with a code |
| SMIS-ATT-010 | Persistent-absence thresholds set by the school, with interventions (letters, meetings, plans) and review | Covered | ADR-064 school thresholds and interventions reviewed against the starting rate |
| SMIS-ATT-011 | Teachers who have not completed a register identified promptly | Covered | ADR-064 missing registers and reminders to class teachers |
| SMIS-ATT-012 | Fire-drill / emergency roll: who is on site now, printable | Covered | ADR-064 the fire roll, printable |
| SMIS-ATT-013 | Reports on individual and group attendance, with Excel and print export | Covered | ADR-064 analytics by class, weekday, week and code; CSV; print |
| SMIS-ATT-014 | Visualisations: attendance pie charts, trends, heat maps | Covered | ADR-064 pie and bar charts |
| SMIS-ATT-015 | Statutory-style returns: attendance summary per school and period for the State | Covered | ADR-064 the attendance return for every school beneath the office; CSV |
| SMIS-ATT-016 | Parent portal and app: their child's attendance with a chart | Covered | ADR-064 attendance overview in My children |
| SMIS-ATT-017 | Student portal: own attendance | Covered | ADR-064 attendance overview in My learning |
| SMIS-ATT-018 | Attendance on trips and sports events (off-site registers) | Covered | ADR-064 off-site registers for trips, fixtures and events |
| SMIS-ATT-019 | Staff attendance (sign-in and out) | Covered | ADR-032 |
| SMIS-ATT-020 | Lesson-by-lesson registers with missed-lesson reports | Covered | ADR-035 |
| SMIS-ATT-021 | Corrections with reasons, audited | Covered | ADR-032/035 evidential corrections |
| SMIS-ATT-022 | Attendance explanatory notes linked to behaviour and Daybook | Partial | Reasons on marks; no link to Daybook |

### PLT — Platform-wide (source lines 85-160, 229-263, 3683-3707)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-PLT-001 | One system and one database for leaders, staff, parents and students | Covered | Single platform, tenant-scoped (ADR-010) |
| SMIS-PLT-002 | Responsive on phones and tablets; installable app | Covered | ADR-028, ADR-039 installable app |
| SMIS-PLT-003 | Secure, cloud-hosted, role-based access | Covered | ADR-006, ADR-016, ADR-057 |
| SMIS-PLT-004 | RESTful API for integrations | Covered | FastAPI with OpenAPI (ADR-001) |
| SMIS-PLT-005 | Integration with Wonde and SEQTA | Out of scope | UK/AU products; the API serves the same purpose |
| SMIS-PLT-006 | Custom fields on records, and school terminology | Covered | ADR-068: text, number, date, yes/no and choice fields on learner and staff records (required, sensitive); the school's own words for twelve terms |
| SMIS-PLT-007 | Multi-lingual interface | Partial | ADR-068: each user picks English, Hausa, Yorùbá, Igbo or French; the navigation and page frame are translated (first drafts for native-speaker review); screens move into the packs page by page |
| SMIS-PLT-008 | Multi-site groups with group-wide reporting | Covered | Scopes and the monitoring dashboard (ADR-010, ADR-031); providers' several schools (ADR-054) |
| SMIS-PLT-009 | Export of group reporting to BI tools such as Power BI | Partial | ADR-068: read-only API keys give a school's roll, staff, attendance and approved results as JSON or CSV for BI tools; group-wide (State) keys open |
| SMIS-PLT-010 | Alerts module: configurable alerts to staff | Partial | Notifications (ADR-034); no school-defined alert rules |
| SMIS-PLT-011 | Standard surveys and consent forms | Missing | See SMIS-BEH-012 (forms) |

### SIS — Student profile and contacts (source lines 2054-2434)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-SIS-001 | Central pupil record built up over time (academic, attendance, behaviour) | Covered | Learner 360 (ADR-046) |
| SMIS-SIS-002 | Status categories: prospective, new intake, current, leavers, past | Partial | Enrolment statuses; "prospective" arrives with enquiries (SMIS-ADM-001) |
| SMIS-SIS-003 | Search pupils by year, form, house and user-defined parameters | Partial | Search by name, LRN, admission number; no houses or filters |
| SMIS-SIS-004 | Houses and user-defined custom groups (teams, trips) | Covered | ADR-068: a house is a choice field on learner records; teams and trips are saved lists, picked by hand or kept as a filter |
| SMIS-SIS-005 | Medical, dietary/catering, transport and care information | Missing | SEND holds needs (ADR-043); no medical record |
| SMIS-SIS-006 | Unlimited contacts per pupil with priority, relationship and communication preferences | Covered | Guardians with priority, parental responsibility, court order (ADR-029); preferences in ADR-034 |
| SMIS-SIS-007 | Organisation contacts (other schools, doctors, suppliers) | Missing | — |
| SMIS-SIS-008 | Central contact directory across pupils, staff, parents and external contacts | Partial | Person master (ADR-008); no directory screen |
| SMIS-SIS-009 | Message one, a group or many contacts in one action | Covered | Messaging and broadcasts (ADR-030, ADR-034) |
| SMIS-SIS-010 | Profile shared with parent, pupil and web portals | Covered | Portal (ADR-039, ADR-046) |
| SMIS-SIS-011 | Academic year rollover wizard | Partial | Class promotion per class (ADR-029); no whole-school wizard |

### DMS — Document management (source lines 359-379, 931-1102)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-DMS-001 | Structured repository with categories and permissions per category | Covered | ADR-027 classification-based access |
| SMIS-DMS-002 | Documents attached to pupil, parent and staff records | Covered | ADR-027, ADR-053 |
| SMIS-DMS-003 | Every outgoing email, letter and SMS saved to the contact's record | Partial | Outbox and notification logs; not filed to the record |
| SMIS-DMS-004 | Reports, invoices and receipts filed automatically | Partial | Report cards and receipts exist; not filed into records |
| SMIS-DMS-005 | Shared editing in one store | Partial | Versioning (ADR-027); no co-editing |
| SMIS-DMS-006 | Publish documents to parents in portal and app | Partial | Results, fees and notes published; no general document sharing |

### COM — Communication, parent portal and app (source lines 151-160, 398-527, 2440-2559, 3492-3669, 3771-3843, 6124-6219)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-COM-001 | Parent portal: attendance, reports, events, account charges | Partial | Portal shows learning, attendance, results, fees; no events calendar |
| SMIS-COM-002 | Parent app with push notifications | Covered | Installable app with Web Push (ADR-034, ADR-039) |
| SMIS-COM-003 | Staff portal in a browser | Covered | Web app (ADR-028) |
| SMIS-COM-004 | Quick, bulk and mail-merge SMS | Partial | SMS by Termii and broadcasts (ADR-034); no merge fields |
| SMIS-COM-005 | WhatsApp messaging | Missing | — |
| SMIS-COM-006 | Mail-merge templates for letters, labels and badges, by email or print | Missing | Templates are built for admissions first (SMIS-ADM-013) |
| SMIS-COM-007 | Library of email templates and types | Missing | As above |
| SMIS-COM-008 | Two-way messaging between teachers, students and parents | Covered | ADR-030 |
| SMIS-COM-009 | Announcements targeted at a pupil's teachers or named staff | Partial | Daybook announcements (ADR-038); no pupil-targeted audience |
| SMIS-COM-010 | Announcements with consent forms; track consent and remind | Missing | — |
| SMIS-COM-011 | Parents' evening booking: in-person, hybrid and video slots | Missing | Video rooms exist (ADR-050) |
| SMIS-COM-012 | Parents' evening dashboard: unbooked students, full teachers | Missing | — |
| SMIS-COM-013 | Invitations and reminders by email and SMS | Missing | — |
| SMIS-COM-014 | Integrations with Schoolcomms, Groupcall and Parent Hub | Out of scope | UK products |

### RPT — Reporting and analytics (source lines 265-267, 414-470)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-RPT-001 | Report creator: user-defined reports over the database | Missing | — |
| SMIS-RPT-002 | Analytics dashboard for leaders and marketing staff | Partial | Monitoring and Army dashboards (ADR-031); no school leader dashboard |
| SMIS-RPT-003 | Ready-made visuals: attendance pies, timetables, planning lists, marketing ratios | Missing | Built with admissions and attendance (SMIS-ADM-017, SMIS-ATT-014) |
| SMIS-RPT-004 | Excel and print export | Partial | Some CSV exports; no general export |

### ASM — Assessment and reports (source lines 565-593, 1869-2048)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-ASM-001 | Marksheets with grades and comments; yes/no, number, date and comment columns | Partial | Result sheets with CA and exam (ADR-032); fixed columns |
| SMIS-ASM-002 | Unlimited reporting periods | Partial | One per term |
| SMIS-ASM-003 | Reports generated and published to parents, as PDF | Covered | Versioned report cards (ADR-032) |
| SMIS-ASM-004 | Overall comments from tutor, head and pastoral staff | Partial | Class teacher and head comments; no pastoral comment |
| SMIS-ASM-005 | Previous terms' marksheets and reports | Covered | ADR-032 |
| SMIS-ASM-006 | Class and cohort grade reports | Partial | Class results; no cohort analysis |
| SMIS-ASM-007 | Excel export and import for off-line marking | Missing | — |
| SMIS-ASM-008 | Ad-hoc report classes (clubs, sport, music) | Missing | — |
| SMIS-ASM-009 | Linked modules: homework and assignment grades post into the result sheet | Covered | LMS posting to a result-sheet part, scaled to its maximum (lms `_posting`, `assessment.enter_scores`) |
| SMIS-ASM-010 | Linked modules: an examination paper on the timetable feeds its result-sheet part (marks against the paper; absent from the paper shows ABS) | Covered | ADR-067: the paper names its part; `PUT /v1/exam-papers/{id}/marks` writes to it; register absences become ABS |
| SMIS-ASM-011 | Linked modules: publishing report cards tells parents (in-app, push, email) | Covered | ADR-067: guardians and the learner are notified (category results) when cards are published or corrected |
| SMIS-ASM-012 | Linked modules: school computer-based tests score straight into the result sheet | Covered | ADR-067: online tests on assignments, marked on hand-in, posted to the sheet's part |

### PRF — Performance tracking (source lines 739-761, 1489-1675)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-PRF-001 | Longitudinal tracking of pupils, classes and years with graphs | Partial | Transcripts and GPA (ADR-032); learning profile (ADR-052); no graphs |
| SMIS-PRF-002 | Import external and historical assessment data | Partial | External results import (ADR-036); no historical internal import |
| SMIS-PRF-003 | Target grades set automatically from tracking points | Missing | — |
| SMIS-PRF-004 | Red/amber/green against target as an early alert | Missing | Decision-support flags (ADR-052) are not target-based |
| SMIS-PRF-005 | Benchmark against previous years and national standards | Missing | — |
| SMIS-PRF-006 | Export for colleagues and parents | Missing | — |

### CUR — Curriculum (source lines 617-647)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-CUR-001 | Subjects per year group, division or class | Covered | Offerings (ADR-029); catalogue (ADR-059) |
| SMIS-CUR-002 | Lesson periods per subject per timetable cycle | Missing | Needs the timetable (SMIS-TTB) |
| SMIS-CUR-003 | Student subject options with choice collection | Partial | Subject registration (ADR-029); no option blocks or choices |
| SMIS-CUR-004 | Several teachers per class with shared load and rooms | Partial | Teaching assignments (ADR-029); no rooms |
| SMIS-CUR-005 | Mixed-year classes and future-year assignment | Partial | Offerings for electives; no future-year placement |
| SMIS-CUR-006 | Schemes of work, lesson plans and oversight | Covered | ADR-037, ADR-052 |

### TTB — Timetable, cover and rooms (source lines 763-781, 1286-1483, 3715-3769, 3847-3931)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-TTB-001 | Build timetables automatically or by hand, with clash checks | Missing | — |
| SMIS-TTB-002 | One- and two-week cycles; structure per year group | Missing | — |
| SMIS-TTB-003 | Print timetables by year, staff, pupil and room; publish to portals | Missing | — |
| SMIS-TTB-004 | Import from external scheduling software | Missing | — |
| SMIS-TTB-005 | Cover for absent teachers | Missing | Lesson registers record a cover reason (ADR-037) |
| SMIS-TTB-006 | Break duty rota | Missing | — |
| SMIS-TTB-007 | Find free staff and free rooms; where a pupil is now | Missing | — |
| SMIS-TTB-008 | Option choices placed to maximise first choices | Missing | — |
| SMIS-TTB-009 | Room and resource booking with real-time availability, no double booking | Missing | — |
| SMIS-TTB-010 | Recurring bookings; booking limits; approval for given rooms; group permissions | Missing | — |
| SMIS-TTB-011 | Alternative rooms suggested; reminders; external lettings | Missing | — |
| SMIS-TTB-012 | Room register with capacity and type | Partial | Infrastructure register (ADR-040) holds sites, not rooms |

### BEH — Behaviour, Daybook, forms and seating (source lines 651-737, 5571-6112)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-BEH-001 | Daybook: central notes and tasks about students | Covered | ADR-038 |
| SMIS-BEH-002 | Positive and negative points in two clicks; school-defined types | Covered | ADR-042 |
| SMIS-BEH-003 | Link a student to an incident involving others | Partial | Incidents per learner; no multi-learner link |
| SMIS-BEH-004 | Daily incident ticker for authorised staff; search any day | Partial | Lists and dashboard counts; no ticker |
| SMIS-BEH-005 | Parents see incidents involving their child | Covered | ADR-042 parents told of sanctions |
| SMIS-BEH-006 | Detentions created from incidents, with location, time and escalation when missed | Partial | Detentions by staff (ADR-042); no automatic creation or escalation |
| SMIS-BEH-007 | Threshold rules (intelligence events) that trigger alerts or detentions | Partial | Three incidents in a week alert (ADR-042); thresholds not school-set |
| SMIS-BEH-008 | On-call button to summon help | Missing | — |
| SMIS-BEH-009 | On-report cards with lesson-by-lesson targets and teacher comments | Missing | — |
| SMIS-BEH-010 | Seating plans: room layout, drag and drop, data overlays, influences | Missing | Open in ADR-042 |
| SMIS-BEH-011 | Behaviour analytics with saved templates | Partial | Dashboard counts |
| SMIS-BEH-012 | Form builder: fields, permissions, multi-stage workflows, counter-signatures, uploads, body maps | Missing | — |
| SMIS-BEH-013 | Forms that carry costs linked to billing, and a pay-now step | Missing | — |
| SMIS-BEH-014 | Completed forms filed into Daybook and DMS | Missing | — |

### WEL — Wellbeing and learning plans (source lines 6341-6515)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-WEL-001 | Wellbeing concerns reported by staff, students and parents | Partial | Daily check-ins and staff records (ADR-042); no parent reporting |
| SMIS-WEL-002 | Wellbeing analytics and intervention impact | Covered | Interventions with baseline and outcome (ADR-042) |
| SMIS-WEL-003 | Individual learning plans from reusable templates with review reminders | Partial | SEND support plans (ADR-043); not for every learner |

### SAF — Safeguarding (source lines 673-679, 6526-6900)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-SAF-001 | Confidential concern recording, chronology, actions and secure sharing | Covered | ADR-041 |
| SMIS-SAF-002 | Records move with the student | Covered | ADR-041 handover |
| SMIS-SAF-003 | Staff allegations and low-level concerns, recorded apart with restricted access | Missing | — |
| SMIS-SAF-004 | Community reporting: anonymous forms on the website or by QR code | Missing | Open in ADR-041 |
| SMIS-SAF-005 | Safeguarding training courses with assessments and compliance evidence | Partial | CPD (ADR-026); no course content |
| SMIS-SAF-006 | KCSIE and Working Together compliance | Out of scope | UK statutory guidance; Nigerian Child Rights Act duties are in ADR-041 |

### SEN — Special educational needs (source lines 1104-1280)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-SEN-001 | SEN register | Covered | ADR-043 |
| SMIS-SEN-002 | Gifted and talented register | Missing | — |
| SMIS-SEN-003 | Learning plans and statutory plans (ILP/EHCP equivalents) | Covered | ADR-043, ADR-044 |
| SMIS-SEN-004 | Provisions and needs analysis over time | Covered | ADR-043 |
| SMIS-SEN-005 | Reviews and meetings scheduled with parents and specialists | Partial | Reviews recorded; no meeting scheduling |
| SMIS-SEN-006 | SEN reports for compliance | Covered | Dashboard counts with suppression (ADR-043) |

### LMS — Student portal, homework and remote learning (source lines 553-555, 789-813, 5950-6002)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-LMS-001 | Student portal: tasks, marks, grades and comments | Covered | ADR-039, ADR-048 |
| SMIS-LMS-002 | Students upload work; parents see it | Covered | Versioned submissions (ADR-048) |
| SMIS-LMS-003 | Homework diary and deadlines in the app | Partial | Assignments with due dates; no diary view |
| SMIS-LMS-004 | Real-time timetable in the student portal | Missing | Needs SMIS-TTB |
| SMIS-LMS-005 | Two portal styles for children and teenagers; personalised backgrounds | Missing | — |
| SMIS-LMS-006 | Remote and online lessons | Covered | ADR-050 |
| SMIS-LMS-007 | Homework submission reports | Partial | Gradebook (ADR-048) |

### EXM — Examinations (source lines 815-863, 3304-3486)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-EXM-001 | Candidate cohorts and lists from the student database | Covered | ADR-036 entries |
| SMIS-EXM-002 | Exam timetables with clash checks | Covered | ADR-032 |
| SMIS-EXM-003 | Rooms, invigilators and seat planning with desk labels | Partial | Invigilators (ADR-032); no rooms or seats |
| SMIS-EXM-004 | Dates and times sent to students, parents and invigilators | Partial | Notifications exist; no exam schedule sends |
| SMIS-EXM-005 | External candidates | Missing | — |
| SMIS-EXM-006 | Entry and amendment files for exam boards; results import | Covered | ADR-036 entry lists, results files |
| SMIS-EXM-007 | Exam fees charged to accounts | Missing | — |
| SMIS-EXM-008 | Results-day reports and Excel broadsheets | Partial | Results views; no broadsheet export |
| SMIS-EXM-009 | JCQ, UCI, UPN, ULN and VAN transmission | Out of scope | UK standards; Nigerian boards and LRN in ADR-036 and ADR-029 |

### ACT — Activities, clubs and events (source lines 865-871, 3939-3973)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-ACT-001 | Clubs, trips and events with eligibility by year or class | Missing | — |
| SMIS-ACT-002 | Custom booking questions; ranked preferences; fair allocation; waiting lists | Missing | — |
| SMIS-ACT-003 | Payment at booking or later; revenue per club | Missing | Fees and payments exist (ADR-033, ADR-055) |
| SMIS-ACT-004 | Attendance at every activity | Missing | — |

### FIN — Finance and fees (source lines 897-925, 2744-3298)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-FIN-001 | Sales ledger and configurable charges | Covered | ADR-033 |
| SMIS-FIN-002 | Deposits | Partial | Instalments; no deposit records |
| SMIS-FIN-003 | Online payments through Paystack: card and transfer | Covered | ADR-033, ADR-055 |
| SMIS-FIN-004 | Direct debit | Missing | — |
| SMIS-FIN-005 | Invoices emailed; account in the parent portal | Covered | ADR-033 |
| SMIS-FIN-006 | Automated payment reminders | Partial | Notifications; no reminder schedule |
| SMIS-FIN-007 | General, sales and purchase ledgers; budgets, requisitions, purchase orders | Partial | Double-entry ledger (ADR-033); no purchasing |
| SMIS-FIN-008 | Bank reconciliation | Covered | Daily reconciliation by channel (ADR-055) |
| SMIS-FIN-009 | Fixed assets, shop and stock | Missing | — |
| SMIS-FIN-010 | Stripe, AUDDIS, TrueLayer and MTD | Out of scope | UK products and rules |

### HR — Staff (source lines 1681-1863, 5514-5559)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-HR-001 | Central staff record, filtered and grouped | Covered | Staff 360 (ADR-024) |
| SMIS-HR-002 | Staff absence and leave | Partial | Staff attendance (ADR-032); no leave requests |
| SMIS-HR-003 | Single central record of checks | Partial | Qualifications and TRCN (ADR-024) |
| SMIS-HR-004 | Documents on staff records | Covered | ADR-027 |
| SMIS-HR-005 | CPD log | Covered | ADR-026 |
| SMIS-HR-006 | Recruitment and applicant tracking | Missing | — |
| SMIS-HR-007 | Anonymous staff wellbeing surveys | Missing | — |
| SMIS-HR-008 | Staff app: attendance, reports, medical notes, timetable, cover, notices | Partial | Installable app; no timetable or cover |
| SMIS-HR-009 | Passport photo required at every staff registration, approved by someone other than the uploader | Covered | ADR-066 `POST /v1/staff` (photo required), maker-checker by `staff:edit` |
| SMIS-HR-010 | Photos renewed every two years: daily reminders to the person (or parents) and HR, with due and expired counts and a profile flag | Covered | ADR-066 `syntegra photo-renewals`, Photos screen, learner page; ID cards and exam uses need a current photo |

### EST — Estates and assets (source lines 3995-5503)

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-EST-001 | Map of buildings, rooms and grounds with room-level queries | Missing | Site surveys (ADR-040) |
| SMIS-EST-002 | Asset register with lifecycle and audit trail | Partial | Infrastructure installations (ADR-040) |
| SMIS-EST-003 | Planned and predictive maintenance; risk scoring | Missing | — |
| SMIS-EST-004 | Work requests to contractors | Partial | Building repairs (ADR-056) |
| SMIS-EST-005 | Maintenance costs and budget | Missing | Repair costs open in ADR-056 |
| SMIS-EST-006 | Capital planning, 1-20 years | Missing | — |
| SMIS-EST-007 | Mapping archive of campus changes | Missing | — |
| SMIS-EST-008 | Fire safety equipment register, inspections and certificates | Missing | — |
| SMIS-EST-009 | Security equipment register and checks | Missing | — |
| SMIS-EST-010 | QR hotspot issue reporting by anyone on site | Missing | — |
| SMIS-EST-011 | Facilities incident reporting with routing and severity | Partial | Repairs with video (ADR-056) |
| SMIS-EST-012 | Safety documents and evacuation plans in one place | Partial | Records (ADR-027) |
| SMIS-EST-013 | Regulatory compliance documents with renewal reminders | Partial | Inspections (ADR-040); no renewals |
| SMIS-EST-014 | Contractor check-in | Missing | — |

### Research findings for phase one (source: `docs/smis/phase1-research.md`)

Requirements found by the phase-one research, each marked "research" and assessed against what is built now.

| ID | Capability | Status | Where today / gap |
|----|------------|--------|-------------------|
| SMIS-SEC-R01 | Lawful basis recorded per data category and purpose (research) | Missing | Phase one, with consent (SEC-R02) |
| SMIS-SEC-R02 | Guardian consent per purpose (photos, marketing, WhatsApp, SMS) with time, channel, evidence; one-click withdrawal (research) | Partial | Consent to the application recorded with its time (ADR-065); per-purpose consents open |
| SMIS-SEC-R03 | Guardian identity and child age checked at admission (NIN or birth certificate) (research) | Partial | Birth certificate required per intake (ADR-065); age checks (ADR-029); NIN check exists for reissue (ADR-058) |
| SMIS-SEC-R04 | Breach workflow with the 72-hour NDPC notice and notices to people affected (research) | Missing | Phase one |
| SMIS-SEC-R05 | Data-subject requests (access, rectify, erase, restrict, object, export) with a tracked deadline (research) | Missing | Phase one |
| SMIS-SEC-R06 | Retention schedule per record type with review, deletion or archive; leaver and alumni rules (research) | Partial | Records retention (ADR-027); application photo and document erasure (ADR-065) |
| SMIS-SEC-R07 | DPIA register, DPO contact, DCPMI tier and CAR due date per tenant (research) | Missing | Phase one |
| SMIS-SEC-R08 | Data-residency and sub-processor register with transfer basis (research) | Missing | Phase one |
| SMIS-SEC-R09 | Medical and religion fields classed as sensitive, with field-level permissions and access audit (research) | Partial | SEN and safeguarding ciphers and audit; medical and religion fields open |
| SMIS-PLT-R01 | Multi-level tenant hierarchy (State, LGA or zone, school; Army directorate, command school) with roll-up (research) | Covered | Governance scope tree and roll-ups (ADR-009, ADR-049) |
| SMIS-PLT-R02 | Configurable session and term calendar (three terms, mid-term breaks, public holidays) per tenant and school (research) | Partial | Sessions and terms; holidays and breaks per school open |
| SMIS-PLT-R03 | Provider-neutral messaging (Termii, Africa's Talking, Infobip, WhatsApp Cloud) with failover (research) | Partial | SMS sender abstraction; WhatsApp and failover open |
| SMIS-PLT-R04 | Locale packs for en-NG, Hausa, Yoruba, Igbo and French, including subject names and attendance codes (research) | Partial | ADR-068: the five packs exist for the navigation and page frame; subject names and attendance codes not yet in them |
| SMIS-PLT-R05 | Page-weight budget (under 200 KB per register screen) and a data-saver mode (research) | Missing | Phase one |
| SMIS-SIS-R01 | Learner NIN, state of origin, LGA, religion and NECO special-needs category (research) | Partial | NIN and origin in the person record; religion and NECO category open |
| SMIS-SIS-R02 | Medical-centre log: visits, medication given, allergies, conditions (research) | Partial | Health records (health router); visit log open |
| SMIS-SIS-R03 | Wellbeing and concern log separate from behaviour (research) | Covered | Wellbeing (ADR-042) and safeguarding concerns |
| SMIS-SIS-R04 | Parents update contact and medical details, applied after staff approval (research) | Missing | Phase one, parent portal |
| SMIS-SIS-R05 | Staff qualification, TRCN number and sex for the census (research) | Partial | TRCN registration on staff; qualification for census open |
| SMIS-RPT-R01 | NEMIS Annual School Census export (research) | Missing | Field specification not confirmed (research note) |
| SMIS-RPT-R02 | Reports to Excel, CSV and PDF; every chart with a data table (research) | Partial | CSV and print across admissions and attendance; Excel and PDF open |
| SMIS-ADM-R01 | Application fee through Paystack or Flutterwave with split settlement and webhook reconciliation (research) | Partial | Paystack per school with webhook (ADR-055, ADR-065); Flutterwave and split settlement open |
| SMIS-ADM-R02 | Entrance exam: centres, dates, candidate numbers, scores, offer lists (research) | Covered | ADR-045 |
| SMIS-ADM-R03 | Passport photos validated against configurable exam-body profiles (size, format, background) (research) | Partial | Size, format and proportions (ADR-065); exam-body profiles and background open |
| SMIS-ADM-R04 | Admissions data carried to the student record without re-entry; sibling and guardian prefill (research) | Partial | No re-entry (ADR-029, ADR-065); sibling prefill open |
| SMIS-ASM-R01 | Configurable result computation (CA weights, exam, total, grade, position, term and cumulative average) (research) | Covered | Result sheets and computation (ADR-032) |
| SMIS-ASM-R02 | Exam-body registry (WAEC, NECO, BECE, NABTEB) exporting entries and biodata (research) | Partial | External exams (ADR-036); NABTEB and biodata export open |
| SMIS-ASM-R03 | Marksheets filled offline with conflict resolution on sync (research) | Missing | Phase one |
| SMIS-CUR-R01 | Curriculum versions (old and 2025 NERDC) per year group during the phase-in (research) | Missing | Phase one, curriculum slice |
| SMIS-CUR-R02 | Subject rules: minimum and maximum per level, CRS or IS, one trade subject, SSS core and electives (research) | Missing | Phase one, curriculum slice |
| SMIS-CUR-R03 | Teaching assignments (teacher, class, subject, room) for timetable views (research) | Partial | Teacher per class subject; rooms open |
| SMIS-ATT-R01 | Attendance codes versioned per year and mapped to statutory categories (research) | Partial | School codes mapped to the four marks (ADR-064); versioning per year open |
| SMIS-ATT-R02 | Registers offline (IndexedDB outbox, background sync) and automatic absence SMS (research) | Partial | Absence alerts (ADR-035); offline registers open |
| SMIS-COM-R01 | WhatsApp templates: category, approval status, cost estimate, 24-hour window check (research) | Missing | Phase one, messaging |
| SMIS-COM-R02 | NCC sender-ID approval state; transactional versus promotional, promotional blocked at night (research) | Missing | Phase one, messaging |
| SMIS-COM-R03 | USSD and SMS fallback for balance, result and attendance queries (research) | Missing | Phase one, messaging |
| SMIS-COM-R04 | Parents' evening slots allocated automatically, with reminders (research) | Missing | Phase one, parents' evening |
| SMIS-BEH-R01 | Detentions and exclusions kept separately from Daybook entries (research) | Missing | Phase one, behaviour |
| SMIS-A11Y-R01 | WCAG 2.2 AA, including 2.4.11, 2.5.7, 2.5.8, 3.2.6, 3.3.7, 3.3.8 (research) | Partial | Labels, roles and keyboard use throughout; an audit against 2.2 is open |
| SMIS-A11Y-R02 | Code or link sign-in, paste and password managers allowed, no CAPTCHA puzzles (research) | Partial | Emailed codes for families (ADR-065, portal); the CAPTCHA provider must be a no-puzzle one |

## Summary

| Area | Covered | Partial | Missing | Out of scope | Total |
|------|---|---|---|---|---|
| ADM | 32 | 4 | 0 | 0 | 36 |
| ATT | 20 | 4 | 0 | 0 | 24 |
| PLT | 7 | 6 | 2 | 1 | 16 |
| SIS | 6 | 7 | 3 | 0 | 16 |
| DMS | 2 | 4 | 0 | 0 | 6 |
| COM | 3 | 3 | 11 | 1 | 18 |
| RPT | 0 | 3 | 3 | 0 | 6 |
| ASM | 7 | 5 | 3 | 0 | 15 |
| PRF | 0 | 2 | 4 | 0 | 6 |
| CUR | 2 | 4 | 3 | 0 | 9 |
| TTB | 0 | 1 | 11 | 0 | 12 |
| BEH | 3 | 5 | 7 | 0 | 15 |
| WEL | 1 | 2 | 0 | 0 | 3 |
| SAF | 2 | 1 | 2 | 1 | 6 |
| SEN | 4 | 1 | 1 | 0 | 6 |
| LMS | 3 | 2 | 2 | 0 | 7 |
| EXM | 3 | 3 | 2 | 1 | 9 |
| ACT | 0 | 0 | 4 | 0 | 4 |
| FIN | 4 | 3 | 2 | 1 | 10 |
| HR | 5 | 3 | 2 | 0 | 10 |
| EST | 0 | 5 | 9 | 0 | 14 |
| SEC | 0 | 4 | 5 | 0 | 9 |
| A11Y | 0 | 2 | 0 | 0 | 2 |
| **All** | **104** | **74** | **76** | **5** | **259** |

## Phased build plan

Each phase is a set of slices. Each slice ships complete before the next starts: models, an
expand-only Alembic migration, domain rules, permissions with tenant and school isolation, the API,
web screens, demonstration data marked as such, tests on MySQL, an ADR, a STATUS update, green CI,
and browser walk-throughs. A product snapshot volume follows the end of each phase.

| Phase | Slices | Closes |
|-------|--------|--------|
| S1 Admissions | Enquiries and sources; website enquiry form (CAPTCHA, rate limit); prospectus requests; events, tours and visits with bookings; interviews; places per year; points-based waiting list with automatic next offer; letter and email templates; conversion, marketing and planning reports; admissions dashboard | SMIS-ADM-001 to 018 |
| S2 Attendance | School day and periods with times; school-defined codes; quick mark and group registers; late minutes; early leavers; unexplained-absence follow-up; persistent-absence thresholds and interventions; missing registers; fire roll; analytics, charts and exports; State return; parent and student views; off-site registers | SMIS-ATT-002 to 006, 009 to 018, 022 |
| S3 Timetable and rooms | Rooms; timetable cycles and periods; timetable builder with clash checks; cover; duty rota; room booking; free rooms and staff; portals | SMIS-TTB, SMIS-CUR-002, SMIS-LMS-004, SMIS-HR-008 |
| S4 Communication | Mail merge and template library; consent forms; parents' evenings; events calendar; WhatsApp | SMIS-COM, SMIS-DMS-003/004/006 |
| S5 Pupil record | Houses and custom groups; medical, dietary and transport; custom fields; organisation contacts; rollover wizard; gifted and talented | SMIS-SIS, SMIS-PLT-006, SMIS-SEN-002 |
| S6 Behaviour and forms | Seating plans; detention rules and escalation; school-set thresholds; on-report cards; on-call; form builder with workflows and pay-now | SMIS-BEH |
| S7 Assessment and tracking | Flexible marksheet columns and periods; targets and red/amber/green; benchmarks; cohort analytics; exam rooms and seat plans; external candidates; exam fees | SMIS-ASM, SMIS-PRF, SMIS-EXM |
| S8 Activities | Clubs, trips and events with eligibility, preferences, allocation, payment and attendance | SMIS-ACT |
| S9 Reporting | Report creator; exports; BI feed | SMIS-RPT, SMIS-PLT-009 |
| S10 Safeguarding and staff | Staff allegations; community reporting; training records; leave; recruitment; staff surveys | SMIS-SAF-003/004/005, SMIS-HR |
| S11 Finance | Deposits; direct debit; reminders; purchasing; stock | SMIS-FIN |
| S12 Estates | Room and asset register; planned maintenance; fire and security equipment; QR issue reporting; costs; capital planning; archive | SMIS-EST |

## Test plan

Every slice carries:

* **Unit tests** for its rules: state machines, points, thresholds and calculations.
* **Integration tests on MySQL 9.7** through the API. They cover each permission, refusal across
  tenants and across schools (no IDOR), the CSRF and idempotency guards, rate limits and CAPTCHA on
  public forms, and that demonstration data is marked.
* **Web unit tests** for each new screen.
* **A Playwright walk-through** of the screens at desktop and phone widths.

The end-to-end suite in `web/e2e` grows a journey per phase. For S1 and S2 the journeys are:

* S1: enquiry → visit → application → interview → offer → acceptance → enrolment, then the
  admissions dashboard.
* S2: the school day is set → registers are taken → a late arrival and an early leaver are recorded
  → the parent is alerted → follow-up → a persistent-absence intervention → the State return.
