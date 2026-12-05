# Architecture Decision Records

Every significant decision ships as an ADR plus a CEDA minor version (EdTech-003 §0).

| ADR | Title | Status |
|-----|-------|--------|
| [000](ADR-000-phase0-build-start.md) | Phase 0 build start ahead of artefact approval | Proposed |
| [001](ADR-001-web-stack.md) | Web stack: FastAPI + SQLAlchemy 2 + Pydantic v2 | Proposed (spike pending) |
| [002](ADR-002-mysql-engine.md) | Transactional store: MySQL 9.7 LTS on RDS Multi-AZ | Proposed (CI on 9.7 + load/failover pending) |
| [003](ADR-003-audit-chain.md) | Audit chain mechanics | Proposed |
| [004](ADR-004-phase0-catalogue-extensions.md) | Phase 0 additions to the event and permission catalogues | Proposed |
| [005](ADR-005-open-items.md) | Phase 0 open items | Open |
| [006](ADR-006-enterprise-platform-baseline.md) | Enterprise baseline: RHEL 10 UBI, Red Hat Python 3.14, MySQL edition | Accepted (RDS for MySQL 9.7 Community) |
| [007](ADR-007-sign-in-and-tokens.md) | Sign-in and tokens: dev login, ES256 access tokens, rotating refresh tokens | Accepted (OIDC + MFA open) |
| [008](ADR-008-person-master-record.md) | Person master record: matching, merge, encryption, data quality | Accepted (cross-tenant identity open) |
| [009](ADR-009-asubeb-state-tenancy.md) | Government schools under ASUBEB; duplicate reviews routed to the LGEA or state | Accepted (tenancy superseded by 010) |
| [010](ADR-010-abia-state-kindergarten-to-university.md) | One Abia State tenant, kindergarten to university: ASUBEB and the Ministry of Tertiary Education as scopes | Accepted |
| [011](ADR-011-jurisdiction-structure-files.md) | Jurisdiction structure files: every state or country is data, not code | Accepted |
| [012](ADR-012-tertiary-register.md) | One institution register, kindergarten to university: tertiary institutions under the Ministry | Accepted |
| [013](ADR-013-institution-address.md) | Full postal address and postcode for every institution, formats from the structure file | Accepted |
| [014](ADR-014-private-school-registration.md) | Private school registration: public application, regulator review, own tenant on approval | Accepted (ASUBEB confirmed as regulator) |
| [015](ADR-015-registration-safeguards.md) | CAPTCHA and email verification on public forms; transactional email outbox | Accepted (SES sender: ADR-017) |
| [016](ADR-016-single-sign-on-and-mfa.md) | Single sign-on through OpenID Connect; MFA with authenticator apps and recovery codes | Accepted (passkeys open) |
| [017](ADR-017-amazon-ses-email.md) | Email delivery through Amazon SES: failure handling, backoff, set-up | Accepted (bounce processing: ADR-018) |
| [018](ADR-018-ses-bounce-and-complaint-processing.md) | SES bounces, complaints and deliveries: event queue, suppression list, delivery status on applications | Accepted |
| [019](ADR-019-education-bodies.md) | Education bodies in Nigeria, the rest of Africa and internationally (61: examination boards, admissions, regulators and accreditors, funders, professional bodies; 78 examinations with entry, grading and subject rules) and institutions' exam centres, codes and accreditations | Accepted, scope expanded 2026-12-05 (series, entries and results in ADR-036; live exchanges open) |
| [020](ADR-020-adult-and-non-formal-education.md) | Adult and non-formal education in the register (Adult level, adult learning centres); NMEC and MDCN | Accepted (Abia-SAME registers centres) |
| [021](ADR-021-institution-ownership.md) | Ownership in the register: private tertiary institutions and centres listed by their body; private schools still apply online | Accepted |
| [022](ADR-022-gazetteer-addresses.md) | Gazetteer: one address register for people and institutions (address, address type, party address with history; Person_Address view) | Accepted |
| [023](ADR-023-hrms-and-crm-programme.md) | Full HRMS and CRM: scope and phases (Staff 360 and postings first; full payroll for all; CRM for staff, parents, partners and candidates) | Accepted (programme) |
| [024](ADR-024-staff-360-and-postings.md) | Staff 360 and postings: staff record, posts and grades, four-eyes postings, qualifications, TRCN, retirement, nominal roll | Accepted |
| [025](ADR-025-teacher-appraisal.md) | Teacher and staff appraisal: cycles, weighted criteria, appraiser and countersigning officer, lesson observation | Accepted |
| [026](ADR-026-performance-management-and-cpd.md) | Performance management and CPD: objectives, self-assessment, probation reviews, appeals, CPD programmes and points, development plans, training needs | Accepted (points and appeal period to confirm) |
| [027](ADR-027-document-and-records-management.md) | Document and records management for schools: per-school registration, classification-based access, scanning and indexing, search, versioning, encryption and backup, paper file plans, file covers, file lists, circulation tracking, retention and disposal | Accepted (built: permanent digital records, State and Archives oversight, model file plans, in-house or contracted capture; paper retention to agree) |
| [028](ADR-028-web-front-end.md) | The web front end, records first: React and TypeScript app at /app on the same origin, strict CSP, token handling, SSO callback and MFA in the browser, permission-led screens; a loose scan takes its first file's classification | Accepted |
| [029](ADR-029-learner-registration-and-classes.md) | Learner registration (application, direct entry, class-list import, transfer), classes for schools (session, terms, arms) and tertiary (semesters, courses), the curriculum the State adopts, and teaching staff assignment | Accepted (model curriculum to confirm) |
| [030](ADR-030-secure-messaging.md) | Secure messaging between education authorities, schools and parents: encrypted conversations and documents, contact rules from the structure, class and staff groups, moderation and logged review, parent sign-in by email code | Accepted (SMS and malware scanning decided in ADR-034) |
| [031](ADR-031-pilot-demonstration-and-monitoring.md) | Pilot institutions from a confidential file (all or nothing, LGAs checked; "Aba Central" resolved to Aba North), 2,500 demonstration learners marked at the source and never matched with real people, and the Government Monitoring Dashboard | Accepted (LGA confirmations, coat of arms, hosting open) |
| [032](ADR-032-attendance-and-examinations.md) | Attendance (class registers twice a day, school days and closures, corrections with reasons, staff sign-in), and continuous assessment and examinations (rules by level, result sheets with four-eyes approval, examination timetable with clash checks, versioned report cards, GPA/CGPA, transcripts) | Accepted (grading defaults to confirm; lesson registers and absence alerts in ADR-035) |
| [033](ADR-033-fees-billing-and-payments.md) | Fees, billing and payments: versioned fee rules with priority and nearest-level precedence, discounts and funding awards, billing runs with four-eyes approval, receipts only on confirmed money (Paystack signed webhook), credit notes, instalments and refunds, a double-entry ledger, and the Student Digital Access Fee reconciled and remitted; arrears never block education | Accepted (fee amounts, access fee tiers and merchant account to confirm) |
| [034](ADR-034-notifications-and-broadcasts.md) | Notifications by app, push (Web Push, encrypted), email and SMS (Termii) with channels per category, quiet hours, daily digest and "read first wins"; parent sign-in by text; broadcasts with four-eyes approval, scheduling and emergencies; year-group and department conversations; malware scanning of every attachment and upload (clamd) | Accepted (SMS sender ID, VAPID keys, clamd hosting, defaults to confirm) |
| [035](ADR-035-lesson-registers-and-absence.md) | Lesson-by-lesson registers with missed-lesson reports to the class teacher, parents' absence requests approved by the school (approved days recorded as excused), and absence alerts to parents once a day, by text to the main contact when no guardian has an account | Accepted (lateness alerts, alert wording, timetable open) |
| [036](ADR-036-external-examinations.md) | External examinations for 61 Nigerian, African and international bodies (78 examinations, 31 grading schemes): series per sitting, candidate entries with subject rules and centre numbering, entry lists, results files imported all-or-nothing, a results-exchange port, and results for parents | Accepted (live exchanges need data-sharing agreements; official subject codes open) |
