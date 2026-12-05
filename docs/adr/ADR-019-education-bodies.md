# ADR-019: Education bodies and institutions' links to them

**Status:** Accepted 2026-11-22. **Scope expanded 2026-12-05 (CEDA v1.22):** from Nigerian bodies
and four international boards to every educational and certification body a learner, school or
member of staff in Nigeria deals with, in Nigeria, the rest of Africa and internationally: 61
bodies and 78 examinations, each examination with its own entry, grading and subject rules. Exam
series, entries, results and the exchange port are built in ADR-036; live adapters are open.

## Context
Institutions answer to bodies outside the state's own structure. The platform needs:
* **centre numbers** to plan examinations: WAEC, NECO, NABTEB, NBAIS, or international boards
  (Cambridge, Pearson Edexcel, IB, College Board);
* **JAMB institution codes** to follow admissions;
* **accreditation** from the regulators: NUC (universities), NBTE (polytechnics and technical
  colleges), NCCE (colleges of education), NMCN and CHPRBN (health training);
* **funders:** UBEC (basic education) and TETFund (tertiary).

The expansion (2026-12-05) adds what the pilot showed is also needed:
* **pre-university and admissions examinations:** JUPEB and IJMB for direct entry, and abroad SAT,
  ACT, AP, GRE and GMAT;
* **professional bodies** whose examinations and registration graduates and staff take: ICAN,
  ANAN, CITN, CIBN, CIPM, CPN, COREN, PCN, MLSCN and the NMCN licensing examination, and abroad
  ACCA and CIMA;
* **language, digital and music certificates** that schools and adult centres prepare candidates
  for: IELTS, TOEFL, PTE, Duolingo, Cambridge English, Trinity; ICDL, Certiport, CompTIA, Cisco;
  ABRSM and Trinity music grades; City & Guilds and BTEC vocational qualifications;
* **international curricula** offered by private schools: Cambridge (Checkpoint to A Level),
  Pearson Edexcel, OxfordAQA, the IB (PYP, MYP, DP, CP), the French brevet and baccalauréat, CXC;
  and the bodies that **accredit international schools** (CIS, COBIS, Cognia);
* **other African boards**, for learners who move between countries and for a platform that other
  states and countries will use: KNEC, UNEB, NECTA, ZIMSEC, ECZ, MANEB, South Africa's DBE and the
  IEB.

The CEDA plans for these as **awarding bodies** (§4 Qualification 360), **Institution 360
accreditation**, result-exchange **adapters** (§7.3) and **TRCN teacher registration** (§27). Like
the state structure (ADR-011), which bodies exist differs by country.

## Decision
**Two kinds of body, one listing:**
* **Internal bodies** are the jurisdiction's own: ASUBEB and the Ministry of Tertiary Education in
  Abia. They are the structure (ADR-010, ADR-011), and `GET /v1/education-bodies` lists them from it.
* **External bodies** come from **catalogue files**, as data:
  * `structures/bodies/ng.json` (27): WAEC, NECO, NABTEB, NBAIS, JAMB, JUPEB, IJMB; the regulators
    NUC, NBTE, NCCE, NMCN, CHPRBN, MDCN, NMEC (ADR-020); UBEC and TETFund; TRCN and NERDC; and the
    professional bodies ICAN, ANAN, CITN, CIBN, CIPM, CPN, COREN, PCN and MLSCN.
  * `structures/bodies/international.json` (26): Cambridge and Cambridge English, Pearson Edexcel
    and Pearson English, OxfordAQA, IB, College Board, ACT, ETS, IELTS, Duolingo, GMAC, the French
    Ministry of Education, City & Guilds, ABRSM, Trinity, ICDL, Certiport, CompTIA, Cisco, ACCA,
    CIMA, CXC; and the accreditors CIS, COBIS and Cognia.
  * `structures/bodies/africa.json` (8): KNEC, UNEB, NECTA, ZIMSEC, ECZ, MANEB, ZA-DBE, IEB.
  * A structure file names the catalogues that apply (Abia:
    `"education_bodies": ["ng", "international", "africa"]`) and `seed-structure` loads them.
    `seed-bodies` re-applies them after an edit (by default all three). Bodies are never deleted,
    only updated.
* **Each body records** its code, name, scope (international, regional, national or state),
  countries, roles (a body may have several: NMCN regulates and examines, ICAN registers and
  examines), what it covers (institution types and levels), and its examinations.
* **Each examination records** (since the expansion; ADR-036 uses them):
  * its **category**: primary, junior, school certificate, pre-university, admissions,
    vocational, language, professional, digital or music;
  * its **entry**: `centre` (the school enters candidates under its centre number, e.g. WASSCE
    for School Candidates) or `individual` (the candidate registers and brings their own number,
    e.g. UTME, IELTS, ICAN);
  * its **grading**, one of the named schemes in `body_rules.GRADINGS` (31: WAEC's A1–F9, IGCSE
    9–1, IB 1–7, AP 1–5, KCSE, NSC levels, IELTS bands, score ranges for SAT, ACT, GMAT and
    Duolingo, pass/fail…), each knowing which grades are a credit and which a pass;
  * the **levels and year groups** it is for, its **subjects** (or a shared **subject set**, such
    as the SSCE list shared by WAEC, NECO and NBAIS), the minimum and maximum number of subjects,
    and the required ones (English and Mathematics for the SSCE; English for the UTME).
* **A catalogue file is checked when loaded:** an unknown grading, a duplicated subject or
  examination code, a required subject outside the list, or an examination body with no
  examinations, and the file is refused.
* **The register is stored in `org.education_body`:** platform reference data shared by every tenant,
  audited on the platform chain like the built-in roles.

**Links (`org.institution_body_link`).** An institution's standing with a body is a link. What a body
does decides which links it can have:

| Role | Link | Needs |
|------|------|-------|
| examination | `exam_centre` | the examination (e.g. `WASSCE-SC`) and the centre number |
| admissions | `admissions_code` | the body's code for the institution (e.g. its JAMB code) |
| regulator | `accreditation`, `approval` | optional reference; status and dates |
| funding | `beneficiary` | — |
| curriculum, professional registration (NERDC, TRCN, ICAN, COREN…) | none | they relate to curricula, staff and graduates; their examinations are individual entries, so no centre link is needed |

International accreditors (CIS, COBIS, Cognia) are regulators, so a private school records its
accreditation with them as it does with NUC or NBTE.

**Checks:**
* **The body must cover the institution:** its type, or one of its levels. NUC accredits universities,
  not polytechnics. JAMB codes are for tertiary institutions, not schools.
* **An exam centre's examination must be one the body runs, for a level the institution offers.** A
  primary school cannot be a WASSCE centre; NCEE is for primary schools.
* **One number, one institution:** a body's number for an examination belongs to one institution on
  the whole platform. The check spans tenants but does not reveal which institution holds the number.
* **One current link at a time:** an institution has one current link per body, kind and examination.
  It is ended (`suspended` or `withdrawn`, with a date and note) before it is replaced, and ended links
  are kept as history.
* **Links follow scope:** they live in the institution's tenant and scope, so ASUBEB sees its schools'
  WAEC centres, the Ministry does not, and the state sees both.
* **Status values:** `active`, `provisional` (for example interim accreditation), `suspended`,
  `withdrawn`. Optional `valid_from` and `valid_to`; a link past its `valid_to` is not current.
* **Events:** `INS.BODY_LINKED` and `INS.BODY_LINK_ENDED`.

**Bulk.** Bodies hand over lists, such as a WAEC centre list. A CSV is loaded in two steps: check, then
record. Every problem row comes back with its reason, and duplicates within the file are caught.
* **API:** `POST /v1/bulk/institution-body-links[?commit=true]`
* **CLI:** `import-body-links FILE --board-code ASUBEB [--commit]`
* **Columns:** `institution` (INS code or the government code), `body`, `link_type`, `exam`,
  `reference`, `status`, `valid_from`, `valid_to`, `note`.

**Candidates.** NECO and NABTEB candidate numbers join the existing WAEC and JAMB numbers as person
identifiers (ADR-008), encrypted with a blind index. Their formats are only loosely checked (letters
and digits) until the bodies confirm them.

## Consequences
* A state or country with other bodies adds a catalogue file; no code changes.
* **Open:**
  * **Result exchange adapters** (CEDA §7.3) for WAEC, NECO, NABTEB, JAMB and the other bodies: verifying results and
    receiving them. These need data-sharing agreements with each body; they offer result checkers to
    the public, not open APIs. They also need the Phase 1 learner and assessment modules.
  * **TRCN registration** on staff records (§27), with the staff module, and professional
    registrations (ICAN, COREN, PCN…) on staff and graduates' records.
  * **Official subject codes** for each body, to replace the platform's short codes in entry
    lists, and **more catalogues** (other regions, more professional bodies) as states ask.
  * **NERDC curricula** as Curriculum 360 (§24).
  * ~~**Exam series** (for example WASSCE May/June 2027) and candidate entries~~: built in ADR-036,
    with the results file and the exchange port; live adapters still need the agreements above.
