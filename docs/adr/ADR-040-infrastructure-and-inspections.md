# ADR-040: Infrastructure register, telemetry and inspections

**Status:** Accepted 2026-12-05. Built:
* `syntegra.infrastructure` (schema `infra`): site surveys, broadband links, solar systems,
  hourly telemetry with derived status, and outages.
* `syntegra.inspection` (tables in `gov`): frameworks, inspections, hashed evidence, findings and
  improvement actions.
* The signed telemetry endpoint and migration 0028.
* The Infrastructure and Inspections screens.
* The monitoring dashboard's infrastructure and inspection figures. These replace the "Not
  recorded yet" list of ADR-031.

**Open:**
* **Contract service credits.** Uptime is measured. Turning it into credits against the
  operator's service level (CEDA §28.3) needs the contract terms.
* **Offline capture on a tablet.** Evidence is captured online. Capture in a school with no
  signal, synchronised later with its original time and hash, is not built.
* **Photographs as evidence.** Evidence is text, with an optional location. Attaching photographs
  would reuse the scanned-attachment path of ADR-034 and needs a retention rule.
* **Moderation of judgements.** One inspector leads and publishes. A second reader before
  publication (four eyes) is not built.

## Context
The State's programme puts broadband, Wi-Fi and solar power into schools (CEDA §28). It had no
record of what each school has, what was installed or whether it works. The monitoring dashboard
(ADR-031) listed infrastructure and inspection reports as "not recorded yet". School inspection
(§29.2) ran on paper. Findings were not followed up in one place, and the State could not see
which schools had been inspected or how they were graded.

## Decision

### The register
* A **site survey** records what a school has on the day: classrooms (and how many are usable),
  working learner and staff devices, and where its electricity and internet come from. A survey is
  evidential: it is never changed, a new survey is a new row, and the latest one is the register.
  The school head (`infrastructure:record`) and the State may survey.
* The State's installations are assets with dates: the **broadband link** (backhaul, bandwidth,
  Wi-Fi access points) and the **solar system** (panels, battery, inverter). Only the State
  (`infrastructure:install`) installs them. One of each is in service at a site. Installing a new
  one retires the old one on the new one's date, and a date before the old one's is refused.

### Telemetry
* The operator's pipeline keeps the raw samples (§28.2). The platform receives **hourly
  summaries** only, one per site per hour:
  * minutes the link was up, and latency;
  * minutes on grid, on solar and on battery;
  * the battery's lowest charge;
  * energy generated and used.
* The pipeline posts them to `POST /v1/infrastructure/telemetry`.
  * The body is signed with HMAC-SHA256 under a shared secret (`SYNTEGRA_TELEMETRY_SECRET`), in
    `X-Syntegra-Signature`.
  * Without a configured secret the endpoint does not exist.
  * A wrong or missing signature is refused.
  * Each row is checked on its own: it must be on the hour, already finished, at most 400 days
    old, and within its bounds. Rejected rows come back by index with the reason. Accepted rows
    are kept.
  * Sending an hour again replaces it, so the pipeline can correct late samples.
* **Status** is worked out from the latest hour, never stored:
  * Broadband is *Connected* (up at least 57 of 60 minutes), *Degraded* or *Offline*.
  * Broadband is also *Offline* when no hour has arrived for two hours.
  * Power is the source that ran longest in the hour: *Grid*, *Solar*, *Battery* or *No power*.
    A tie counts as grid, then solar.
  * **Uptime** is minutes up over the minutes reported in the last 30 days.

### Outages
* An **incident** is a network or power outage at a site.
* Anyone who may record infrastructure there can report one, and say what fixed it.
* Telemetry opens one by itself when a whole hour is down at a site that has the installation. It
  closes its own incident after an hour with at least 57 minutes of service. It never closes one a
  person reported.

### Inspections
* A **framework** belongs to the State (`inspection:configure`): the areas judged and the grade
  scale, best first. Publishing fixes it. A change is a new version, and publishing it retires the
  old one. An inspection keeps the version it was planned under.
* An **inspector** (`inspection:conduct`) plans an inspection of an institution in their scope
  and leads it.
  * The kind is *full* (every area must be judged), *focused*, or *follow-up* (of a published
    inspection of the same school).
  * An inspection lasts 1 to 31 days.
  * A school has one open inspection at a time.
  * Only the lead inspector can start, record, submit, publish or cancel.
* **Evidence** is what the inspector saw or was shown.
  * It records the area, a note, an optional location and the time captured.
  * Its SHA-256 is taken over a canonical form when it is captured.
  * Rows are evidential, and every read rechecks the hash ("Unchanged since captured" or
    "Changed since captured").
* A **finding** judges one area with a grade of the framework.
  * The severity of any weakness is *none*, *minor*, *major* or *critical*.
  * A weakness needs a required action and a due date.
  * Recording an area again replaces its finding until the report is submitted.
* **Publishing** sends the report to the school and turns each finding with a weakness into an
  **improvement action**. The school's leaders (`inspection:respond`) are notified.
* Schools and other viewers see **published reports only, without the evidence**. The evidence
  stays with inspectors.
* The school names who leads each action, says what it did and marks it done. An inspector
  verifies it, or sends it back with a reason. An open action past its date is *overdue*.

### The dashboard
The monitoring overview counts, beneath the caller's scope:
* sites surveyed, usable classrooms and working learner devices;
* sites with broadband, and how many are connected, degraded or offline;
* 30-day uptime over all reported hours;
* sites on solar or battery in the last hour, and open outages;
* institutions inspected in the last 12 months;
* the latest overall grade of each inspected institution;
* open and overdue improvement actions.

Where nothing is recorded, the dashboard says so. It never shows an invented figure.

### Rights
| Right | Roles |
|---|---|
| `infrastructure:view`, `inspection:view` | State, federal, inspector, head, institution administrator |
| `infrastructure:record` | State, head, institution administrator |
| `infrastructure:install`, `inspection:configure` | State |
| `inspection:conduct` | Inspector (confidential) |
| `inspection_finding:record` | Inspector |
| `inspection:respond` | Head, institution administrator |

## Consequences
* Telemetry volume is one row per site per hour (about 8,800 a year per site), small enough for
  the operational database. Raw samples never enter it.
* A forged or replayed body cannot change status without the shared secret. Replaying a genuine
  body only rewrites the same hours with the same figures.
* The evidence hash detects a change made directly in the database. It does not stop one: the
  audit log and database access controls still matter.

**Extended by ADR-056:** video evidence on inspections, and building repair reports with video routed to the works department.
