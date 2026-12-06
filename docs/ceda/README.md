# EdTech-003: the CEDA

The Canonical Enterprise Data Architecture is the authoritative blueprint this code is built from.

| File | What it is |
|------|------------|
| `EdTech-003-v1.26.docx` | Version 1.26 (5 Dec 2026), all changes accepted |
| `EdTech-003-v1.26-tracked-changes.docx` | The same, with every change from v1.0 shown as a tracked change for review |

Version 1.1 recorded the decisions taken while building Phases 0 and 1 (ADR-000 to ADR-016). Version
1.2 adds ADR-017 (email through Amazon SES), 1.3 adds ADR-018 (bounce and complaint processing), 1.4 adds ADR-019 (education bodies), 1.5 adds ADR-020 (adult and non-formal education), 1.6 adds Abia-SAME as the third Abia body, 1.7 adds ADR-021 (ownership) and ADR-022 (gazetteer addresses), 1.8 adds ADR-023 (the full HRMS and CRM programme), 1.9 adds ADR-024 (Staff 360 and postings) and ADR-025 (appraisal), 1.10 adds ADR-026 (performance management and CPD), 1.11 adds ADR-027 (document and records management design), and 1.12 records its build with the State's decisions: digital records kept permanently under State Government and State Archives control, model file plans for primary, secondary and tertiary institutions, and in-house or contracted scanning. 1.13 adds ADR-028 (the web front end, records first). 1.14 adds ADR-029 (learner registration, classes, curriculum and teaching staff). 1.15 adds ADR-030 (secure messaging between education authorities, schools and parents). 1.16 adds ADR-031 (pilot institutions, demonstration data and the Government Monitoring Dashboard). 1.17 adds ADR-032 (attendance, continuous assessment and examinations). 1.18 adds ADR-033 (fees, billing and payments). 1.19 adds ADR-034 (notifications, SMS, push, broadcasts, year-group and department conversations, and malware scanning). 1.20 adds ADR-035 (lesson registers, absence requests and absence alerts). 1.21 adds ADR-036 (external examinations: series, candidate entries and results for Nigerian, African and international bodies). 1.22 expands the scope of ADR-019 to every educational and certification body in Nigeria, the rest of Africa and internationally (61 bodies, 78 examinations). 1.23 adds ADR-037 (curriculum delivery: schemes of work, lesson plans approved by the head, lesson registers and exam entries linked to the curriculum, and the head's oversight). 1.24 adds ADR-038 (the Daybook: school task management for staff). 1.25 adds ADR-039 (transfer records sealed on acceptance, access that moves with the learner, student accounts, the learner portal and the installable app). 1.26 adds ADR-040 (the infrastructure register, signed hourly telemetry and outages, and inspections with hashed evidence and improvement actions).
Earlier versions are in the git history.
* **Amended in place:** §0, §2 (including the adult and non-formal sector row), §4 (gazetteer tables; Staff 360), §5 (attendance and assessment), §6.2, §6.3 (records), §14 (accessibility: the browser app), §16.4 (retention: paper originals only), §25 (fees, billing and payments), §8.3, §10.1, §11, §15 (with a new Email row in §15.1), §26 (secure messaging), §27 (HRMS and CRM) and §28.
* **New:** §34, which holds the change record, the decision register, and summaries of the Abia State
  structure, the institution register, Person 360, private-school registration, single sign-on and MFA,
  the platform baseline and the open items.

Each later change ships as an ADR plus a CEDA minor version (§0).
