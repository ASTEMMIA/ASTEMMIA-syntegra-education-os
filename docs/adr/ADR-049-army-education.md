# ADR-049: Army education, the Nigerian Army as a service tenant

**Status:** Accepted 2026-12-06. Built:
* `syntegra.defence`: Army school types, the military school profile, registering a school under
  its body or formation, the overview by body and formation, and opening a school's classes
  from a plan.
* Table `org.military_school` (migration 0035). It is additive only.
* Structure file `ng-army` and the curriculum `ng-army-command-schools`. Loaded with
  `syntegra seed-army`.
* `/v1/defence/reference`, `/overview`, `/schools`, `/schools/{id}`, `/schools/{id}/classes`.
* Screens: **Army education** (the estate) and the school page (profile and classes). Both show
  the Army emblem from `web/public/brand/ng-army.webp` once the Army supplies it.
* A new **Creche** year (ECCDE, before Nursery 1). Kindergarten is now named **Kindergarten 1**.

**Open:**
* **Coat of arms.** The official Nigerian Army crest is for the Army to supply. It is not drawn
  or downloaded here. Until then, the page shows no emblem.
* **Facts to confirm with the Corps before go-live:**
  * where the NAEC headquarters is (sources disagree between Yaba, Lagos and Abuja);
  * the Depot school's formation (2 Division is assumed for Osogbo);
  * the addresses of the institutions other than the Depot school, which are by locality only.
* **Primary 5 ends primary education** in Army and Command Schools (migration 0039). There is no
  Primary 6: pupils go on from Primary 5 to JSS 1. National schools keep Primary 6.
  * The year primary ends in comes from the curriculum a school follows: Primary 5 when it has
    Primary 5 entries and none for Primary 6, otherwise Primary 6. The Command Schools curriculum
    has no Primary 6.
  * Promotion: Primary 5 is promoted into JSS 1 of the same school where the school has a junior
    secondary section. In a nursery and primary school, the learners are recorded as completed
    and go on to JSS 1 at a secondary school.
  * The primary school leaving certificate closes Primary 5 (`CS-PSLC`). A certificate may close
    Primary 5 or Primary 6 only where primary ends in that year.
  * Entrance examinations: where primary ends at Primary 5, only Primary 5 pupils sit, and the
    Primary 4 and 5 continuous assessment records are seen.
* **Army C, built in ADR-051:** the wards of serving personnel (Army number, rank, unit and
  service status), fee concessions for them, transfers driven by a parent's posting, the NAEC
  course catalogue and personnel course records, and NACOE programmes. What remains to confirm
  with the Army is listed there.

## Context
In the Nigerian Army, three bodies deliver education:
* The **Nigerian Army Education Corps** (NAEC) runs the Army's own colleges, the university and
  the education centres for soldiers.
* The **Directorate of Command Schools Services** runs Command Children Schools, Nursery and
  Primary Schools and Command Secondary Schools in every division, the garrison and TRADOC.
* The **Ministry of Defence's Education Services Department** in Abuja oversees the tri-service
  academies: NDA, AFCSC and NDC.

None of these is a state: a school in Osogbo and a school in Kaduna both belong to the same
service.

## Decision
1. **A service tenant.**
   * The Army is a jurisdiction tenant with `territorial: false`. Its address rules carry no
     state.
   * Each school's own state and LGA live on its military profile and are composed into its
     address, e.g. "Oke Baale Street, Osogbo, Osun State 230211, Nigeria".
   * The tenant's bodies are NAEC, DCSS and MOD-ESD. DCSS has ten formations as units.
2. **School types belong to a body.**
   * Fourteen types, each with the levels it may offer: CCS, NAPS, ACS, NAOWA, CSS, CSSS, CSTS,
     CDSS, NMS, AEC, NACOE, NATI, NAU and ACAD.
   * Only the type's body may register it.
   * A formation is chosen by name from that body's units. If no formation is given, the school
     sits directly under the body.
   * `institutions.register_under` places the school without overwriting its real LGA.
3. **Command Schools curriculum.**
   * It follows the NERDC 2025 national offerings from Creche to SSS 3.
   * Two Army subjects are added from Primary 1: drill, discipline and leadership; and green and
     environmental sustainability.
   * It is adopted for 2026/2027 when the estate loads.
4. **Class plans.**
   * `nursery_and_primary` opens Creche A (15 places), Nursery 1 A and Nursery 2 A (25 each),
     Kindergarten 1 A (30), then Primary 1 to 5 with arms A, B and C (40 each): 19 classes.
   * Opening is idempotent: classes already open are reported, not duplicated.
5. **Naming.** A single-letter arm joins a numbered year (Primary 4A). Otherwise the arm follows
   a space (Creche A, JSS 1 Gold).
6. **Access.**
   * The overview and profiles need `monitoring:view`.
   * Registering a school needs `institution:edit` at the body.
   * Opening classes needs `class:manage`.

## Consequences
* Other services, such as the Navy and the Air Force, fit the same pattern: a non-territorial
  structure file and their own school types.
* Monitoring, attendance, examinations, fees, Learner 360 and certificates work for Army schools
  unchanged, because they are ordinary institutions with a profile beside them.
