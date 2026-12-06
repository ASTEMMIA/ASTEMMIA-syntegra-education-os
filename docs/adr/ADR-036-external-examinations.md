# ADR-036: External examinations — series, candidate entries and results

**Status:** Accepted 2026-12-05. Built: `syntegra.assessment.external`,
`syntegra.platform.exam_exchange`, the extended catalogues in `syntegra/structures/bodies/`
(`ng.json`, `international.json`, new `africa.json`), migration 0024 (tables in `acad`), and the
External exams and "My children" screens. Closes ADR-019's open items on exam series, candidate
entries and the result-exchange port, and ADR-032's "exam-centre registration".

**Open:**
* **Live exchanges.** Each body needs a data-sharing agreement before an adapter can fetch results
  (WAEC, NECO, NABTEB and JAMB offer result checkers to the public, not open APIs). Until then the
  school imports the body's results file. The port and a development exchange are built.
* **Subject codes.** The codes in the catalogues are our own short codes; each body's official
  codes go in when the agreements give them, so that entry lists can be uploaded unchanged.
* **Fees** for entries (a fee line per candidate per subject) with the fees module (ADR-033).
* **Certificates and result verification** (scratch cards, PINs) on the learner's record.

## Context
The pilot's secondary schools enter SSS3 for WAEC and NECO each year, primary schools enter P6
for the NECO common entrance, and JAMB candidates register on their own. Schools keep the
entries in spreadsheets and the results on paper. The user asked for the module to cover every
educational and certification body in Nigeria and beyond, including international ones, so that
a school following a Cambridge, IB, Pearson, College Board or African-board curriculum, or an
adult learner sitting a professional or language test, is handled the same way.

## Decision

### Catalogues are data
* **61 bodies** in three files: Nigeria (27: WAEC, NECO, NABTEB, NBAIS, JAMB, JUPEB, IJMB, the
  professional bodies ICAN, ANAN, CITN, CIBN, CIPM, COREN, PCN, MLSCN, CPN, NMCN, TRCN and the
  regulators); international (26: Cambridge, Pearson, OxfordAQA, IB, College Board, ACT, ETS,
  IELTS, Duolingo, GMAC, the French ministry, City & Guilds, ABRSM, Trinity, ICDL, Certiport,
  CompTIA, Cisco, ACCA, CIMA, CXC and the accreditation bodies CIS, COBIS and Cognia); and the
  rest of Africa (8: KNEC, UNEB, NECTA, ZIMSEC, ECZ, MANEB, South Africa's DBE and the IEB).
  **78 examinations** in all. A state lists which files it uses (`education_bodies`).
* Each examination says its **category** (primary to professional), **entry** (`centre`: the
  school enters its candidates under its centre number; `individual`: the candidate registers
  and brings their own number), **grading**, the **years** it is for, its **subjects** (or a
  shared subject set), the minimum and maximum number of subjects, and the required ones.
* **31 grading schemes**, from WAEC's A1–F9 to IGCSE 9–1, IB 1–7, AP 1–5, IELTS bands and score
  ranges (SAT, ACT, GMAT, Duolingo). A scheme knows its grades or range, which grades are a
  credit and which a pass, so a summary reads "6 credits and 7 passes in 8 subjects; credits in
  English Language and General Mathematics". A file with an unknown grading or subject is
  refused when loaded.

### Series and entries
* A **series** is one examination at one institution for one sitting (for example WASSCE for
  School Candidates, May/June 2027). A centre examination needs the school's current exam-centre
  link (ADR-019); an individual one needs a level the examination is for. The year is from last
  year to two years ahead; entries close on a date that is not past.
* **Entering a candidate** checks the active enrolment, the year group, and the subjects against
  the examination's rules. At a centre, candidate numbers are the centre number and a three-digit
  serial (4123456001, or ABC/001 when the centre number is not all digits), kept on re-entry. For
  individual examinations the school records the candidate's own number.
* Entries can be withdrawn while the series is open. **Closing** the entries freezes them and
  the school downloads the **entry list** (CSV) to upload to the body.

### Results
* **Results file.** The school imports the body's results (candidate number, subject code or
  name, grade or score, released or withheld). The whole file is checked first; one bad row and
  nothing is imported, with every error listed. Each import is evidential (file hash, rows,
  released, withheld, changed, who, when). A re-import updates and counts the changes.
* **Exchange port.** `ResultsExchange` is a port like payments and SMS: `none` in production
  until an agreement is signed (the screen points to the results file), and a deterministic
  `dev` exchange for development and tests.
* **Parents.** When results are first released, the learner's guardians are notified (category
  "results") and see them on "My children". Withheld results show as withheld, without grades.

### Permissions
`exam_entry:manage` (confidential), for institution administrators and heads. Viewing also
allows `results:approve`. Parents see only their own children (`may_view_learner`).

## Consequences
* Another country or body is a catalogue entry, with a grading scheme if it needs a new one.
* The learner's record now carries external results next to the school's own report cards,
  ready for transcripts and the transfer record (ADR-039).
* Each entered subject is checked against what the learner was taught (ADR-037).
