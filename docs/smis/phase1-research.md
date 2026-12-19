# SMIS phase one: research findings

Scope: phase-one modules (functional document, pp. 1–30) for Abia State government and private schools (State tenancy) and Nigerian Army schools. Research date: 18 Dec 2026. "Unconfirmed" means I could not read a primary source; secondary sources are flagged as such.

## 1. Comparable products: features the phase-one list misses

Sources: iSAMS module list (https://www.isams.com/platform/mis/modules/), iSAMS Medical Centre (https://www.isams.com/platform/modules/medical-centre/), Arbor packaging (https://assets.applytosupply.digitalmarketplace.service.gov.uk/g-cloud-14/documents/92647/909733380395847-pricing-document-2025-12-09-0956.pdf, https://arbor-education.com/school-mis/), Bromcom G-Cloud (https://www.applytosupply.digitalmarketplace.service.gov.uk/g-cloud-14/services/111954216580091), SIMS Lesson Monitor (https://schoolsweb.buckinghamshire.gov.uk/media/5662/lesson-monitor.pdf, https://www.education-ni.gov.uk/sites/default/files/2026-08/Summary%20of%20Attendance%20Codes%20for%20schools%20and%20settings%20using%20SIMS%20in%202026%2027%20academic%20year.pdf), PowerSchool (https://go.powerschool.com/rs/861-RMI-846/images/PowerSchool_SIS_Feature_Flyer.pdf), SAFSIMS (https://www.capterra.com/p/149735/SAF-School-Management-Software/, https://apps.apple.com/ng/app/safsims/id6451407477). Vendor pages are marketing material. I could not find a primary EduTech feature list, so it is unconfirmed.

**Platform**
- Consent register per parent and per purpose, captured at the start of admissions (iSAMS Data Protection).
- Census manager that produces the government returns (iSAMS Census Manager). For Nigeria this means the NEMIS Annual School Census.
- Calendar manager with categorised calendars, a daily bulletin and news (iSAMS).
- Power BI or BI-tool connector for custom dashboards (Bromcom).
- Multi-school/trust view (Arbor MAT, iSAMS group schools). This is needed for the State tenancy and the Army Directorate of Command Schools.

**SIS/records**
- Former-student (alumni/leaver) records kept separately from current ones (iSAMS Student Manager).
- Feeder or "other schools" register and reference requests (iSAMS Other Schools Manager).
- Medical centre: visit log, medication given, allergies and conditions (iSAMS Medical Centre).
- Wellbeing/concerns log that is separate from behaviour (iSAMS Wellbeing Manager).
- Self-service updates by parents of contact and medical data (PowerSchool Enrollment Express).

**Admissions**
- Branded, mobile-responsive admissions portal (iSAMS Admissions Cloud Portal).
- Agent and recruitment-source tracking (iSAMS Agent Manager).
- Fee payment and medical/contact collection inside online enrolment (PowerSchool Enrollment Express).
- Entrance-examination centres, dates and results (Command Secondary Schools run a national entrance exam: https://www.legit.ng/education/1698938-command-secondary-schools-open-online-application-2026-admission-mentions-key-dates).

**Attendance**
- Lesson-level register with automatic letters to parents (SIMS Lesson Monitor).
- A versioned code set, so codes can be retired and replaced each year (NI DE SIMS 2026/27 codes, e.g. I → I1).
- Custom codes for remote attendance (https://schoolbusinessservices.co.uk/wp-content/uploads/2021/01/Alternative-codes-in-Lesson-Monitor-for-remote-learning-Jan-21-1.pdf).
- Off-games register and cover for absent staff (iSAMS Off Games, Cover Manager).

**Assessment**
- Internal-exams cycle: seating, timetable, results (iSAMS Internal Exams Manager).
- External-exams manager for entries and results (iSAMS). Locally this means WAEC, NECO, BECE and NABTEB.
- Tracking against targets, and standards-based grading as well as traditional grading (iSAMS Tracking, PowerTeacher Pro).
- Grades show live in the parent app once posted (PowerSchool).
- Result computation: CA plus exam, then position in class (a core function of Nigerian products such as SAFSIMS; I could not confirm the details).

**Reporting/analytics**
- Report writer that exports to Excel, CSV, PDF, Word and XML (Arbor core).
- Live KPI dashboards plus custom dashboards embedded in the MIS (Bromcom).

**Comms/portals**
- SMS gateway module, and email only where permission exists (iSAMS SMS Gateway, Email Wizard).
- Parents' evening auto-allocation (Bromcom). Parents' evening booking sits in the app (Arbor Comms).
- Clubs and trips sign-up with payment through the parent app (Bromcom MyChildAtSchool).
- Student portal (iSAMS, Arbor).

**Curriculum**
- Teaching manager: who teaches what, to whom and where (iSAMS).
- Timetable views by student, class, teacher, room and subject (iSAMS).
- Courses and certifications linked to classes (iSAMS Curriculum Manager).

**Behaviour/Daybook**
- Detentions, exclusions and rewards as separate stores (iSAMS Discipline, Exclusions, Reward & Conduct).
- Instant classroom logging (Arbor).

## 2. Nigeria

### 2.1 NDPA 2023 and GAID 2025

Primary text: the NDPA 2023 PDF (https://www.dataguidance.com/sites/default/files/data_protection_act_2023.pdf), which I extracted and read. The NDPC site returned HTTP 403 to automated fetching.

- **Principles (s.24):** purpose limitation, minimisation, and retention "not longer than is necessary". The Act sets no fixed retention periods, so each school sets its own schedule.
- **Lawful bases (s.25):** consent; contract; legal obligation; vital interests; public interest or official authority; legitimate interests. Legitimate interests are limited by s.25(2). A public school can rely on public task for core records.
- **Consent (s.26):** the controller bears the burden of proof, and silence or inactivity is not consent. Withdrawal must be as easy as giving consent (s.35).
- **Children (s.31):**
  - Parent or legal guardian consent is required for a child to rely on consent.
  - The controller must "verify age and consent". A government-approved ID document is an appropriate mechanism (s.31(2)–(3)).
  - **Exemption s.31(4)(b):** parental consent is not required where processing is "for purposes of education, medical, or social care" by a professional under a duty of confidentiality. Marketing, photos and publicity, and optional services still need consent.
  - Under s.31(5) the NDPC will make regulations for children aged 13 and over who use online services. I could not confirm whether these have been issued.
  - Child means under 18 (Child's Rights Act, per https://www.dlapiperdataprotection.com/index.html?c=NG&t=law).
- **Sensitive data (s.30):** includes health, religion and ethnicity, which covers the medical record and CRS/IRS choice. Explicit conditions apply.
- **DPIA (s.28):** required before high-risk processing. Commentary says the GAID lists educational services and children as DPIA triggers and requires DPO vetting (https://ng.linkedin.com/in/nkechi-n-482a56a8). This comes from secondary commentary only. DLA Piper confirms the GAID has a DPIA schedule and template but did not list the triggers (https://privacymatters.dlapiper.com/2025/06/nigeria-ndpc-issues-gaid-key-compliance-insights/).
- **Breach (s.40):**
  - A processor must notify the controller.
  - The controller must notify the NDPC **within 72 hours** with categories and approximate numbers of subjects and records.
  - Where risk is high, data subjects must be told "immediately" in plain language.
  - Every notice must include a contact point, likely consequences and mitigation (s.40(2)–(4)).
- **Rights (ss.34–38):** access, rectification, erasure, restriction, withdrawal, objection, no solely-automated significant decisions (s.37), and portability (s.38). A DLA Piper summary gives no fixed response deadline; I did not confirm whether the GAID sets one.
- **DCPMI (s.44, GAID):**
  - Controllers and processors of major importance must register and designate a DPO (s.32).
  - Tiers, per DLA Piper's country page (secondary source):
    - OHL: more than 200 and up to 1,000 subjects in six months; ₦10k; annual renewal.
    - EHL: 1,000–5,000 subjects; ₦100k.
    - UHL: more than 5,000 subjects; ₦250k.
    - EHL and UHL file an annual compliance audit return (CAR) by 31 March.
  - The State tenancy and the Army schools will both be UHL. A large private school may be EHL.
  - The GAID took effect on 19 Sept 2025 and replaced the NDPR (DLA Piper).
- **Cross-border (ss.41–43):** allowed only with adequacy, an approved instrument (BCRs or SCCs, which need NDPC approval under the GAID) or a listed exception. This drives where the platform is hosted and which SMS, WhatsApp and payment processors are used.
- **Penalties:** for major importance, the higher of 2% of gross revenue or ₦10m (DLA Piper).

### 2.2 UBEC, NEMIS and the Annual School Census
- The FME EMIS portal runs the Annual School Census. The 2024 ASC counted 213,542 schools, of which 124,551 reported (https://emis.education.gov.ng/portal/).
- The NEMIS ASC v2 portal tabs are: Staff, Classrooms, Facilities, Subjects, Student/Teacher Book, Teachers, School Health and Well-being, Undertaking. The portal user guide was linked from nemis.education.gov.ng but returned 404 when fetched; the tab list comes from a search snippet.
- Published UBEC/NBS indicators (https://www.nigerianstat.gov.ng/pdfuploads/selected%20Education%20-%20UBEC%20Data.pdf, extracted):
  - schools by level (ECCDE, primary, JSS);
  - enrolment by state, class (year) and sex;
  - teachers by sex and qualification (NCE or other);
  - total classrooms;
  - pupil/teacher ratio.
- The UBEC 2022 digests list enrolment by **state, age and gender** (https://ubec.gov.ng/wp-content/uploads/2024/04/2022-Digest-of-Public-and-Private-Schools.pdf). This comes from a search snippet; the PDF fetch was blocked.
- **Unconfirmed:**
  - the field-level ASC questionnaire, including attendance, toilets, water and special needs;
  - whether NEMIS accepts machine uploads or only web entry.

### 2.3 NERDC curriculum (revised 2025)
Sources: Legit.ng (https://www.legit.ng/education/1673327-fg-publishes-approved-subjects-basic-senior-secondary-schools), TheCable (https://www.thecable.ng/its-official-nerdc-releases-approved-subject-list-for-revised-school-curriculum), FME (https://education.gov.ng/wp-content/uploads/2025/09/FG-OVERHAULS-CURRICULUM-1.pdf; returned 403, so I relied on press reports).

- **Phasing:** the revised curriculum takes effect from 2025/26 in the entry years of each 3-year cycle (P1, P4, JSS1, SS1). Old and new curricula will therefore run side by side until about 2028.
- **P1–3, 9–10 subjects:** English Studies; Mathematics; one Nigerian language; Basic Science; PHE; CRS or IS; Nigerian History; Social & Citizenship Studies; CCA; Arabic (optional).
- **P4–6, 11–13 subjects:** P1–3 subjects with Basic Science & Technology in place of Basic Science, plus Basic Digital Literacy, Pre-vocational Studies, and French and Arabic (optional).
- **JSS1–3, 12–14 subjects:** English; Maths; Nigerian language; Intermediate Science; PHE; Digital Technologies; CRS or IS; Nigerian History; Social & Citizenship; CCA; Business Studies; **one trade subject** (Solar PV; Fashion; Livestock; Beauty & Cosmetology; Computer Hardware/GSM; Horticulture); French and Arabic (optional).
- **SSS:**
  - Core: English, General Maths, one trade subject, Citizenship & Heritage Studies, Digital Technologies.
  - Science and Humanities elective pools.
  - I could not confirm the SSS subject cap.
- **Implication:** the SMIS needs curriculum versions, minimum and maximum subject rules per level, religion-based alternatives, and a single trade choice.

### 2.4 Examination bodies
- **WAEC WASSCE (school candidates):**
  - The school registers candidates in bulk.
  - Biodata: full name as on the birth certificate, sex, date of birth, subjects and passport photograph.
  - Biometric capture is mandatory.
  - Photo specifications conflict between secondary sources (e.g. JPEG 275×314 px; or ≤15 KB on a white background). Confirm with WAEC (https://www.uni2study.com/articles/waec-wassce-registration-nigeria, https://waecnigeria.org/faq?page=1).
- **NECO SSCE Internal (2027 cycle):**
  - The school claims its portal using an official email and phone number.
  - Registration runs through an offline application followed by upload.
  - Biodata includes **NIN**.
  - Special-needs categories: low vision, blindness, albinism, hearing impairment, autism.
  - Supervisors must be nominated, and only SS3 candidates are eligible.
  - Source: https://myschoolgist.com/wp-content/uploads/s/1/2027-ssce-internal-registration-guidelines.pdf (a copy of the NECO guideline hosted on a third-party site).
- **BECE (state/NECO) and NABTEB:** I found no primary data specification (unconfirmed). The SMIS should treat these as configurable exam bodies.

### 2.5 School calendar
- The session runs in three terms, starting in September.
- Abia's 2025/26 session resumed around 22 Sept 2025 (https://leadership.ng/schools-resume-tomorrow-in-abia).
- Third term: 27 Apr – 31 Jul 2026, with a mid-term break 18–21 Jun. The source is secondary and cites the Abia Ministry of Basic and Secondary Education (https://myschoolgist.com/news/abia-schools-resumption-186047/).
- I found no official 2026/27 calendar. Term dates must therefore be configurable per tenant and per school, with mid-term breaks.

### 2.6 Messaging
- **WhatsApp:**
  - Since 1 Jul 2025 pricing is per delivered template message, varying by category (marketing, utility, authentication) and by country.
  - Templates are needed outside the 24-hour service window.
  - From 1 Oct 2026, service messages beyond 1,000 a month per number are charged, and utility messages inside an open window are also charged.
  - Government and non-profit bodies are exempt until 31 Dec 2027.
  - Source: https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing.md
  - Nigerian rates are reported at about $0.0101 for utility and $0.062 for marketing (press, https://thenigerialawyer.com/?p=470823).
  - **Opt-in** is required before any message. It must name the business, may be collected on paper, by SMS or on the web, and opt-out must be honoured (https://developers.facebook.com/documentation/business-messaging/whatsapp/getting-opt-in.md).
  - Meta may pause or reject templates (https://whatsappbusiness.com/policy/).
- **SMS:**
  - Termii sender IDs need approval through the API and admin review, and there is a "dnd" channel (https://developers.termii.com/sender-id).
  - Sender-ID registration reportedly needs a CAC certificate and operator NOCs (third-party, https://help.bulkgate.com/docs/en/text-sender-registration-nigeria.html).
  - **DND:** STOP to 2442 blocks promotional traffic, and partial opt-in is possible (https://consumer.ncc.gov.ng/articles/111-do-not-disturb-dnd-service-in-nigeria). Transactional traffic reportedly bypasses DND. The 8pm–8am ban on promotional sends comes from a third-party source and is unconfirmed (https://www.sent.dm/resources/nigeria-sms-guide).
  - The NCC Data Protection (Communications Services) Regulations 2023, regs 25–26, cover unsolicited texts. I could not read their content.
  - Africa's Talking and Infobip offer USSD and two-way SMS in Nigeria (https://nigeria.africastalking.com, https://www.infobip.com/news/ussd-and-2-way-sms-coverage-in-nigeria). USSD codes are allocated by the NCC.
  - BulkSMSNigeria: not researched (unconfirmed).

### 2.7 Payments
- **Paystack:**
  - Split payments to subaccounts, with a configurable fee bearer (https://paystack.com/docs/v2/payments/split-payments).
  - Dedicated virtual accounts in NGN only, which can be split (https://paystack.com/docs/api/dedicated-virtual-account/).
  - Fee level: unconfirmed.
- **Flutterwave:**
  - Subaccount splits with a ratio (https://developer.flutterwave.com/docs/collecting-payments/split-payments).
  - Reported 2% local fee and a possible ₦2,000 cap (secondary sources disagree).
  - Channels include cards, transfer, USSD and NQR.
- **Use case:** the application fee and later school fees can be split between the school and the State or Army directorate.

## 3. Accessibility: WCAG 2.2 AA

Source: https://www.w3.org/WAI/standards-guidelines/wcag/new-in-22/ and the WCAG 2.2 Recommendation (https://www.w3.org/TR/WCAG22/).

**New in 2.2 (A and AA):**
- **2.4.11 Focus Not Obscured (AA):** sticky headers and footers or the mobile bottom nav must not hide the focused field.
- **2.5.7 Dragging Movements (AA):** timetable and seating drag-and-drop needs a non-drag alternative.
- **2.5.8 Target Size (AA):** targets of at least 24×24 CSS px. This matters for marksheet cells and quick-mark registers.
- **3.2.6 Consistent Help (A):** help and contact sit in the same place on every page.
- **3.3.7 Redundant Entry (A):** the admissions form must not ask again for data already given, such as sibling or guardian details.
- **3.3.8 Accessible Authentication (AA):** no cognitive tests. Allow paste and password managers, and offer OTP or magic link.
- 4.1.1 Parsing has been removed.

**Carried-over criteria most relevant to forms, tables, charts and mobile:**
- 1.3.1 Info and Relationships: table headers and form labels.
- 1.3.5 Identify Input Purpose: autocomplete.
- 1.4.1 Use of Color: charts and attendance codes.
- 1.4.3 and 1.4.11 contrast.
- 1.4.10 Reflow at 320 px.
- 1.4.13 Content on Hover.
- 2.1.1 Keyboard: grids.
- 2.4.7 Focus Visible.
- 3.3.1–3.3.3 error identification and suggestion.
- 4.1.2 Name, Role, Value.
- 4.1.3 Status Messages: save and sync toasts.
- Charts need a text or data-table alternative under 1.1.1.

## 4. Low bandwidth and offline
- **Data cost:**
  - The NCC approved a tariff increase of up to 50% in Jan 2025, taking 1 GB from ₦287.5 to about ₦431 (https://nairametrics.com/2025/02/11/mtn-increases-data-price-as-telcos-implement-approved-50-hike/).
  - BusinessDay reports an average of ₦475/GB (https://businessday.ng/technology/article/outcry-as-mtn-raises-cost-of-15gb-by-200).
  - Page weight is therefore a real cost to parents.
- **Device mix:** Android holds about 84–87% of mobile OS share in Nigeria (Sep–Oct 2026, https://gs.statcounter.com/os-market-share/mobile/nigeria). A PWA with push is therefore viable for most parents. iOS push requires the app to be installed to the home screen.
- **PWA patterns (https://web.dev/articles/pwa-checklist, https://developer.mozilla.org/en-US/docs/Web/Progressive_web_apps/Guides/Offline_and_background_operation):**
  - precached app shell and offline page;
  - IndexedDB outbox;
  - Background Sync to replay registers and marks;
  - push for alerts.
- **Fallbacks:**
  - SMS for absence alerts and OTP.
  - USSD (through Africa's Talking or Infobip) for fee balance, result PIN or attendance queries. This needs an NCC-allocated code.
  - WhatsApp utility templates.
- **Unconfirmed:** reliable figures for feature-phone share among parents in Abia.

## 5. Extra phase-one requirements

| ID | Requirement | Source | Priority |
|---|---|---|---|
| SMIS-SEC-R01 | Record a lawful basis per data category and purpose. Core education records use public task, contract or s.31(4)(b); optional uses use consent. | NDPA s.25, s.31(4) | must |
| SMIS-SEC-R02 | Store parent/guardian consent per purpose (photos, marketing, WhatsApp, SMS) with timestamp, capture channel and evidence, and allow one-click withdrawal. | NDPA s.26, s.31, s.35; WhatsApp opt-in | must |
| SMIS-SEC-R03 | Verify guardian identity and child age at admission using a government-approved ID (NIN or birth certificate). | NDPA s.31(2)–(3) | must |
| SMIS-SEC-R04 | Run a breach incident workflow with a 72-hour NDPC notice template (categories, counts, contact, consequences, mitigation) and plain-language notices to data subjects. | NDPA s.40 | must |
| SMIS-SEC-R05 | Handle data-subject requests (access, rectify, erase, restrict, object, portability export) with a tracked deadline. | NDPA ss.34–38 | must |
| SMIS-SEC-R06 | Configure a retention schedule per record type, with automated review, deletion or archiving, and a separate leaver/alumni archive. | NDPA s.24(1)(d); iSAMS Student Manager | must |
| SMIS-SEC-R07 | Hold a DPIA register and DPO contact per tenant, and record the DCPMI tier and CAR due date (31 Mar). | NDPA s.28, s.32, s.44; GAID | must |
| SMIS-SEC-R08 | Keep a data-residency and sub-processor register, with the transfer basis for each processor outside Nigeria (SMS, WhatsApp, payments, hosting). | NDPA ss.41–43 | must |
| SMIS-SEC-R09 | Classify medical and religion fields as sensitive, with field-level permissions and access audit. | NDPA s.30 | must |
| SMIS-PLT-R01 | Support a multi-level tenant hierarchy (State → LGA/zone → school; Army directorate → command school) with roll-up reporting. | Arbor MAT; DCSS structure | must |
| SMIS-PLT-R02 | Make the session/term calendar configurable (3 terms, mid-term breaks, public holidays) per tenant and per school. | Abia 2025/26 dates | must |
| SMIS-PLT-R03 | Provide a sub-processor-neutral messaging layer (Termii, Africa's Talking, Infobip, WhatsApp Cloud) with failover. | §2.6 | should |
| SMIS-PLT-R04 | Provide locale packs for en-NG, ha, yo, ig and fr, including subject names and attendance-code labels. | Brief; NERDC languages | should |
| SMIS-PLT-R05 | Set a page-weight budget (for example under 200 KB per register screen) and add a data-saver mode. | NCC tariff rise; §4 | should |
| SMIS-SIS-R01 | Capture the learner's NIN, state of origin, LGA, religion and special-needs category (NECO list). | NECO SSCE 2027 guideline | must |
| SMIS-SIS-R02 | Keep a medical-centre log (visits, medication given, allergies, conditions). | iSAMS Medical Centre | should |
| SMIS-SIS-R03 | Keep a wellbeing/concern log separate from behaviour. | iSAMS Wellbeing Manager | should |
| SMIS-SIS-R04 | Let parents update contact and medical data, with staff approval before changes apply. | PowerSchool Enrollment Express | should |
| SMIS-SIS-R05 | Keep a staff record with qualification (NCE, B.Ed etc.), TRCN number and sex, for census reporting. | UBEC/NBS teacher tables | must |
| SMIS-RPT-R01 | Export the NEMIS Annual School Census: enrolment by class, age and sex; teachers by sex and qualification; classrooms; facilities. | FME EMIS; UBEC digests | must |
| SMIS-RPT-R02 | Export reports to Excel, CSV and PDF. Every chart has a data-table alternative. | Arbor; WCAG 1.1.1 | must |
| SMIS-ADM-R01 | Collect the application fee through Paystack/Flutterwave, with split settlement and webhook reconciliation. | Paystack and Flutterwave split docs | must |
| SMIS-ADM-R02 | Manage the entrance exam: centres, dates, candidate numbers, scores and offer lists. | Command Secondary Schools admissions | must |
| SMIS-ADM-R03 | Validate passport photos (size, format, background) against configurable exam-body profiles. | WAEC/NECO photo rules | should |
| SMIS-ADM-R04 | Carry admissions data into the student record without re-entry, and prefill sibling and guardian details. | WCAG 3.3.7 | must |
| SMIS-ASM-R01 | Configure result computation (CA weights, exam, total, grade, class position, term and cumulative average). | Nigerian practice; SAFSIMS | must |
| SMIS-ASM-R02 | Hold an exam-body registry (WAEC, NECO, BECE, NABTEB) that exports entries and biodata, including NIN, special needs and subjects. | WAEC/NECO guidance | must |
| SMIS-ASM-R03 | Allow marksheets to be filled offline, with sync conflict resolution. | §4 PWA patterns | should |
| SMIS-CUR-R01 | Version the curriculum (old vs 2025 NERDC) per year group during the phase-in. | NERDC 2025 phasing | must |
| SMIS-CUR-R02 | Enforce subject rules: min/max per level, CRS/IS alternative, exactly one trade subject, SSS core plus electives. | NERDC 2025 subject list | must |
| SMIS-CUR-R03 | Store teaching assignments (teacher × class × subject × room) for timetable views. | iSAMS Teaching Manager | should |
| SMIS-ATT-R01 | Version attendance codes per academic year (retire and replace codes) and map them to statutory categories. | SIMS NI 2026/27 codes | must |
| SMIS-ATT-R02 | Take registers offline (IndexedDB outbox, Background Sync) and send automatic absence SMS. | MDN PWA; SIMS Lesson Monitor | must |
| SMIS-COM-R01 | Manage WhatsApp templates: category, approval status, per-message cost estimate, and a 24-hour window check. | Meta pricing docs | must |
| SMIS-COM-R02 | Track the NCC sender-ID approval state. Classify each message as transactional or promotional, and block promotional sends to DND numbers and at night. | NCC DND; Termii | must |
| SMIS-COM-R03 | Use USSD/SMS fallback for balance, result and attendance queries. | Africa's Talking; Infobip | should |
| SMIS-COM-R04 | Auto-allocate parents' evening slots and send reminders. | Bromcom | should |
| SMIS-BEH-R01 | Store detentions and exclusions separately from Daybook entries. | iSAMS Discipline and Exclusions | should |
| SMIS-A11Y-R01 | Meet WCAG 2.2 AA, including 2.4.11, 2.5.7, 2.5.8, 3.2.6, 3.3.7 and 3.3.8. | W3C WCAG 2.2 | must |
| SMIS-A11Y-R02 | Use OTP or magic-link sign-in, allow paste and password managers, and use no CAPTCHA puzzles. | WCAG 3.3.8 | must |

## Not confirmed
- GAID article text on children's data, the DPIA trigger list, and response deadlines for data-subject rights. The NDPC PDF returned 403.
- NEMIS ASC field-level questionnaire, and whether bulk upload is possible.
- BECE and NABTEB data specifications.
- SSS subject cap.
- Paystack fee level and Flutterwave fee cap.
- BulkSMSNigeria.
- NCC rules on sender IDs and night-time sending; only third-party sources were found.
- EduTech feature list.
