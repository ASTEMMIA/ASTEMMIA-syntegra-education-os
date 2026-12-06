# ADR-045: Entrance examinations from Primary 6 to JSS 1, with a CBT kiosk

**Status:** Accepted 2026-12-06. Built:
* Schema `ent` (migration 0033): examinations, the item bank, sections, places per school,
  candidates, attempts, responses and results. Admission applications gain the channel
  `entrance`.
* Permissions `entrance:manage`, `entrance:register`, `entrance:mark` and `entrance:approve`
  (confidential), granted to the State officer, head, institution administrator, registrar and
  teacher as below.
* The API under `/v1/entrance`, the kiosk under `/v1/cbt`, and the parent's `/v1/my/entrance`.
* Screens: Entrance exams (list, set up, papers and sections, places, candidates and slips, OMR
  import, blind marking, results, item analysis, proposal and approval), the item bank, the
  parent's Entrance exams, and the CBT kiosk at `/app/cbt`.

**Open:**
* **NECO's own NCEE.** NECO sets and marks the National Common Entrance Examination. The kind
  `ncee` lets the State record it, register candidates and allocate Federal and State places from
  the results; there is no interface to NECO, so NECO's scores arrive by OMR import or by hand.
* **The State's numbers.** The default shares (State placement 60% merit, 40% catchment; NCEE
  45/35/20), the weights and the 45-60 minute section times stand until the State confirms its
  own. They are constants, not configuration.
* **Interviews.** A school can interview its shortlist before offering a place: approval creates
  the admission application at `assessment`, and the school's admissions screen takes it on
  (ADR-029). Interview scores are not recorded here.
* **Offline CBT centres.** The kiosk needs the server. A centre with a poor link sits on OMR.

## Context
Pupils move from Primary 6 to Junior Secondary 1 through an entrance examination: NECO's
National Common Entrance Examination for Federal Government Colleges, the State's placement
examination for its public junior secondary schools, and private schools' own tests. They share
a shape: Paper I (Mathematics, English, Basic Science and Technology, Social Studies and
National Values) and Paper II (quantitative and verbal reasoning), multiple-choice with four or
five options on the Primary 4-6 syllabus, marked by OMR or on computer; private schools often
add a composition of 100-150 words and Mathematics workings, and an interview. Candidates are
in Primary 6 (an advanced Primary 5 pupil may sit a school's test), usually 10-11, with a birth
certificate or sworn declaration of age, continuous assessment records and a registration slip.
Places go on a merit cut-off, and for public schools by state of origin and catchment. The
candidates are 9-11 years old, so the computer-based test must be simple to use.

## Decision

### Who does what
| Permission | Granted to | Where |
|---|---|---|
| `entrance:manage` | State officer, head, institution administrator | The State's root, or the school |
| `entrance:register` | Registrar, head, institution administrator | The pupil's primary school |
| `entrance:mark` | Teacher, State officer, head, institution administrator | The examination's scope |
| `entrance:approve` | State officer, head | The examination's scope |

The State sets State placement and NCEE examinations at its root; a school with junior
secondary classes sets its own test. A school's own test is registered only by that school's
registrars and places on merit alone.

### Lifecycle
`draft` → `open` → `sitting` → `marking` → `published` → `placed`.
1. **Set up.** Creating an examination adds the six core sections with the default times
   (Paper I 60 minutes, Paper II 45) and weights (English and Mathematics 3, the reasoning
   papers 2, the others 1). A school may add theory sections. The organiser picks 5-100 items
   from the bank for each section and sets JSS 1 places per school (only schools with JSS).
2. **Open.** Needs every section filled and at least one school with places. Opening locks the
   items used; a locked item is corrected by retiring it and writing a new one.
3. **Registration** runs between the opening and closing dates. Eligibility: Primary 6 (or
   advanced Primary 5 where allowed), the minimum age (default 10) on the age date, and the
   documents seen. The registrar can link the pupil to the school's record so the family
   follows the result in the portal. Up to three school choices. Each candidate gets a number
   (`PLC2700001`: kind, year, sequence) and a six-digit PIN, shown once on the slip and stored
   only as a salted PBKDF2 hash. A lost slip means a new PIN.
4. **Sitting.** The kiosk is open only while the examination is being sat.
5. **End.** Every open attempt is handed in; registered candidates who never signed in are
   marked absent; kiosk tokens are cleared.
6. **Marking.** Theory answers are marked blind: no names or numbers.
7. **Publish** needs every theory answer marked. Each section is scored as a percentage; the
   total is the weighted mean. Candidates at or above the cut-off qualify and are ranked;
   families are told.
8. **Selection.** The organiser proposes the allocation. Each school's places are split by the
   examination's shares: merit first, then state of origin (round-robin across states), then
   catchment (the family lives in the school's local government area); places left over go back
   to merit. A candidate gets the first choice with room. The proposal can be run again.
9. **Approval** by a second person (whoever proposed cannot approve, and the screen does not
   offer it). Each place becomes an admission application at the receiving school, channel
   `entrance`: offered with an expiry, or at `assessment` when the school interviews.

### The CBT kiosk
* **Sign-in** with the examination number and PIN, no account. Five wrong PINs lock the
  candidate until a new slip is issued. A token for the sitting (stored hashed, six hours)
  carries the rest of the session.
* **Timing on the server.** Starting a section sets its deadline; answers after the deadline
  (with 30 seconds' grace) are refused and the section is handed in. The screen counts down and
  hands in at zero.
* **Fairness.** Item order and option order are shuffled per candidate from a seed kept on the
  attempt; answers are stored in the bank's order, so marking and OMR use one key.
* **For children aged 9-11.** 18-24 px text, one question at a time, large answer buttons, a
  question navigator showing answered and flagged questions, "Come back to this question", a
  word count for compositions, and a check before handing in that says how many are unanswered.
* **Results.** Families can check a published result at the kiosk with the same slip.

### OMR and analysis
OMR sheets are imported as CSV (number, section, letters in the bank's order, `-` for blank);
bad rows are reported and skipped. Item analysis gives each item's facility (p), its
discrimination (D, the top 27% against the bottom 27%) and how often each option was chosen,
and flags items too hard (p < 0.2), too easy (p > 0.9), not discriminating (D < 0.2), or with a
distractor nobody chose.

## Consequences
* The entrance examination ends in the same admissions queue as every other route into a school
  (ADR-029), so the receiving school enrols the child the usual way.
* The kiosk acts for the tenant with no signed-in user; everything it can reach goes through the
  candidate's token, and the PIN and token never leave the server unhashed.
* Children's answers and scores are confidential; results are read by organisers, the
  registering school's registrars and the family.
