"""The release-baseline role and permission matrix (CEDA §21), transcribed as data.

Permissions are data (role_permission). This module is the seed; tenants clone built-ins.
"""

from __future__ import annotations

from collections.abc import Mapping

from syntegra.iam.domain import Cell, Clearance, PermissionDef

ROLES: dict[str, str] = {
    "TCH": "Teacher",
    "PAST": "Pastoral lead",
    "DSL": "Designated Safeguarding Lead",
    "SENCO": "SEND coordinator",
    "REG": "Registrar",
    "FINO": "Bursar / finance officer",
    "IADM": "Institution administrator",
    "HEAD": "Head / principal",
    "CURA": "Curriculum authority",
    "CERT": "Certificate authority",
    "INSP": "Inspector",
    "STA": "State officer",
    "FED": "Federal officer",
    "DPO": "Data Protection Officer",
    "PAR": "Parent",
    "STU": "Student",
    "REC": "Records officer",
    # Phase 0 extension (ADR-004): the programme administrator at the global level (§2 level 1).
    "PADM": "Platform administrator",
    # HRMS (ADR-024): runs staff records and postings for an employer (e.g. ASUBEB HR).
    "HRO": "HR officer",
    # Records (ADR-027): the State Archives oversee the permanent repository with the State
    # Government; capture operators scan in-house or for a contractor, into assigned batches.
    "ARCH": "State Archives officer",
    "CAPT": "Capture operator (in-house or contractor)",
    # SEND (ADR-044): decides statutory assessments and issues statutory plans for the State.
    "SSEN": "State SEND officer",
    # Army education (ADR-051): verifies wards of serving personnel, runs the Corps' courses.
    "AEO": "Army Education Corps officer",
    # Private education providers (ADR-054): a provider's administrator, confined to the
    # providers portal; sees and manages only its own applications and schools.
    "PPA": "Private education provider administrator",
    # Building repairs (ADR-056): the works (physical planning) department over the schools;
    # receives repair reports with their video evidence and sees them through.
    "WRK": "Works and maintenance officer",
    # Staff access (ADR-057): every member of staff signs in with what their work needs.
    "NTS": "Non-teaching staff",
    "EDA": "Education administrator (LGEA, zone or board)",
}

MATRIX_COLUMNS = (
    "TCH",
    "PAST",
    "DSL",
    "SENCO",
    "REG",
    "FINO",
    "IADM",
    "HEAD",
    "CURA",
    "CERT",
    "INSP",
    "STA",
    "FED",
    "DPO",
    "PAR",
    "STU",
    "REC",
)

T = Clearance
PERMISSIONS: dict[str, PermissionDef] = {
    p.code: p
    for p in [
        PermissionDef("learner:view", "Learner 360 — view", T.CONFIDENTIAL),
        PermissionDef("learner_national_id:reveal", "Learner national ID — reveal", T.RESTRICTED),
        PermissionDef("attendance:mark", "Attendance — mark", T.CONFIDENTIAL),
        PermissionDef("markbook:edit", "Markbook / gradebook — edit", T.CONFIDENTIAL),
        PermissionDef("lms_assignment:create", "LMS assignment — create", T.INTERNAL),
        PermissionDef("lms_submission:submit", "LMS submission — submit", T.INTERNAL),
        PermissionDef("safeguarding_concern:record", "Safeguarding — record concern", T.INTERNAL),
        PermissionDef("safeguarding_case:view", "Safeguarding — view case", T.SPECIAL),
        PermissionDef("send_profile:view", "SEND — full profile", T.RESTRICTED),
        PermissionDef("send_adjustments:view", "SEND — adjustments", T.CONFIDENTIAL),
        PermissionDef("payment:record", "Billing — record payment", T.CONFIDENTIAL),
        PermissionDef("fee_rules:publish", "Fee rules — publish", T.INTERNAL),
        PermissionDef("invoice:view_pay", "Invoices — view and pay", T.CONFIDENTIAL),
        PermissionDef("curriculum:author", "Curriculum — author", T.INTERNAL),
        PermissionDef("curriculum:publish", "Curriculum — publish", T.INTERNAL),
        PermissionDef("certificate:issue", "Certificate — issue", T.CONFIDENTIAL),
        PermissionDef("certificate:revoke", "Certificate — revoke (four-eyes)", T.CONFIDENTIAL),
        PermissionDef("institution:edit", "Institution master — edit", T.INTERNAL),
        PermissionDef("inspection_finding:record", "Inspection — record finding", T.INTERNAL),
        PermissionDef("document:index", "Documents — index and validate", T.CONFIDENTIAL),
        PermissionDef("disposal:approve", "Records — approve disposal", T.CONFIDENTIAL),
        PermissionDef("message:broadcast", "Messaging — broadcast", T.INTERNAL),
        PermissionDef("user:manage", "Users — manage", T.CONFIDENTIAL),
        PermissionDef("audit:view", "Audit — view", T.CONFIDENTIAL),
        PermissionDef("policy:publish", "Policy — publish", T.INTERNAL),
        # Phase 0 platform permissions (ADR-004)
        PermissionDef("tenant:manage", "Tenants — create and configure", T.INTERNAL),
        PermissionDef("scope_node:manage", "Scope hierarchy — manage", T.INTERNAL),
        # Person 360 (mdm, ADR-008). Revealing a national ID uses learner_national_id:reveal.
        PermissionDef("person:view", "Person 360 — view", T.CONFIDENTIAL),
        PermissionDef("person:create", "Person 360 — register", T.CONFIDENTIAL),
        PermissionDef("person:edit", "Person 360 — edit", T.CONFIDENTIAL),
        PermissionDef("person:merge", "Person 360 — resolve duplicates and merge", T.CONFIDENTIAL),
        # Staff 360 (hr, ADR-024)
        PermissionDef("staff:view", "Staff 360 — view (nominal roll)", T.CONFIDENTIAL),
        PermissionDef("staff:edit", "Staff 360 — appoint, edit, exit", T.CONFIDENTIAL),
        PermissionDef(
            "staff:post", "Staff postings — request and decide (four-eyes)", T.CONFIDENTIAL
        ),
        # Appraisal (hr, ADR-025)
        PermissionDef("appraisal:view", "Appraisal — view", T.CONFIDENTIAL),
        PermissionDef(
            "appraisal:conduct", "Appraisal — appraise and observe lessons", T.CONFIDENTIAL
        ),
        PermissionDef("appraisal:countersign", "Appraisal — countersign or return", T.CONFIDENTIAL),
        # Continuous professional development (hr, ADR-026)
        PermissionDef("cpd:view", "CPD — view records and compliance", T.INTERNAL),
        PermissionDef(
            "cpd:manage", "CPD — programmes, nominations, verification, plans", T.INTERNAL
        ),
        # Document and records management (rec, ADR-027). Reading is by classification tier.
        PermissionDef("document:view_internal", "Documents — read Internal", T.INTERNAL),
        PermissionDef(
            "document:view_confidential", "Documents — read Confidential", T.CONFIDENTIAL
        ),
        PermissionDef("document:view_restricted", "Documents — read Restricted", T.RESTRICTED),
        PermissionDef("document:view_special", "Documents — read Special", T.SPECIAL),
        PermissionDef("document:capture", "Documents — scan and upload", T.CONFIDENTIAL),
        PermissionDef("file:manage", "Paper files — open, track, close", T.INTERNAL),
        PermissionDef(
            "archives:receive",
            "State Archives — receive paper originals and decide their disposal",
            T.CONFIDENTIAL,
        ),
        PermissionDef(
            "document:share", "Documents — share with an outside party by link", T.CONFIDENTIAL
        ),
        PermissionDef(
            "records:admin", "Records — file plan, batches, holds, disposition", T.CONFIDENTIAL
        ),
        PermissionDef(
            "records:oversight", "Records — State oversight of the repository", T.SPECIAL
        ),
        # Learner registration and classes (learners, academic; ADR-029)
        PermissionDef(
            "learner:register",
            "Learners — applications, enrolment, class placement, transfers",
            T.CONFIDENTIAL,
        ),
        PermissionDef("admission:decide", "Admissions — offer, waitlist or reject", T.CONFIDENTIAL),
        PermissionDef(
            "class:manage", "Classes — rooms, arms, class teachers, subjects", T.INTERNAL
        ),
        PermissionDef("calendar:manage", "Academic calendar — sessions and terms", T.INTERNAL),
        # Attendance and examinations (ADR-032)
        PermissionDef(
            "attendance:amend", "Attendance — correct a register after the day", T.CONFIDENTIAL
        ),
        PermissionDef("staff_attendance:record", "Staff attendance — record", T.CONFIDENTIAL),
        PermissionDef(
            "results:approve", "Results — approve, return, publish report cards", T.CONFIDENTIAL
        ),
        PermissionDef("exam:schedule", "Examination timetable — set", T.INTERNAL),
        # External examinations (ADR-036)
        PermissionDef(
            "exam_entry:manage",
            "External examinations — series, candidate entries and results",
            T.CONFIDENTIAL,
        ),
        # Curriculum delivery (ADR-037)
        PermissionDef("scheme:manage", "Scheme of work — topics by term and week", T.INTERNAL),
        PermissionDef(
            "lesson_plan:write", "Lesson plans — write and submit for own subjects", T.INTERNAL
        ),
        PermissionDef("lesson_plan:approve", "Lesson plans — approve or return", T.INTERNAL),
        PermissionDef(
            "curriculum:oversee",
            "Curriculum oversight — coverage, findings, term sign-off, untaught exam subjects",
            T.CONFIDENTIAL,
        ),
        # Curriculum compliance (ADR-052): coverage gaps per class rolled up to the State
        PermissionDef(
            "compliance:view",
            "Curriculum compliance — classes, schools and the roll-up to the State",
            T.INTERNAL,
        ),
        PermissionDef(
            "compliance:run", "Curriculum compliance — measure now and keep a snapshot", T.INTERNAL
        ),
        # The Daybook (ADR-038)
        PermissionDef("daybook:use", "Daybook — create, allocate and complete tasks", T.INTERNAL),
        PermissionDef("daybook:announce", "Daybook — staff announcements", T.INTERNAL),
        PermissionDef(
            "daybook:supervise", "Daybook — see and manage every task at the school", T.CONFIDENTIAL
        ),
        PermissionDef("assessment:configure", "Assessment — set the parts and grading", T.INTERNAL),
        PermissionDef("transcript:issue", "Transcripts — issue", T.CONFIDENTIAL),
        # Government Monitoring Dashboard (ADR-031): counts only, no personal details
        PermissionDef("monitoring:view", "Monitoring dashboard — view", T.INTERNAL),
        # Infrastructure register and telemetry (infra, CEDA §28, ADR-040)
        PermissionDef(
            "infrastructure:view", "Infrastructure — sites, status, incidents", T.INTERNAL
        ),
        PermissionDef(
            "infrastructure:record", "Infrastructure — site surveys and outages", T.INTERNAL
        ),
        PermissionDef(
            "infrastructure:install",
            "Infrastructure — broadband and solar installations",
            T.INTERNAL,
        ),
        PermissionDef(
            "infrastructure:repair",
            "Infrastructure — act on building repair reports (works department)",
            T.INTERNAL,
        ),
        # School expenses and bank reconciliation (ADR-061)
        PermissionDef("expense:record", "Expenses — record the school's spending", T.CONFIDENTIAL),
        PermissionDef(
            "expense:approve",
            "Expenses — approve or reject spending another officer recorded",
            T.CONFIDENTIAL,
        ),
        PermissionDef(
            "finance:reconcile",
            "Finance — reconcile the books with the bank statement each month",
            T.CONFIDENTIAL,
        ),
        # School set-up and integrations (ADR-068): the school's own fields and words, and
        # read-only API keys for its other systems.
        PermissionDef(
            "school_setup:manage",
            "School set-up — custom fields on records and the school's own terminology",
            T.INTERNAL,
        ),
        PermissionDef(
            "integration:manage",
            "Integrations — issue and revoke the school's read-only API keys",
            T.CONFIDENTIAL,
        ),
        # Four eyes on money (ADR-062): changing where the money goes, and writing fees off.
        PermissionDef(
            "finance:approve",
            "Finance — approve a payment-account change or a write-off another officer asked for",
            T.CONFIDENTIAL,
        ),
        # Safeguarding (sg, CEDA §8.5, ADR-041): triage, record and decide on cases
        PermissionDef(
            "safeguarding_case:manage",
            "Safeguarding — triage concerns and run cases (DSL)",
            T.SPECIAL,
        ),
        # Behaviour, wellbeing and interventions (well, CEDA §8.6, ADR-042)
        PermissionDef(
            "behaviour:record",
            "Behaviour — record events, warnings and detentions",
            T.CONFIDENTIAL,
        ),
        PermissionDef(
            "behaviour:exclude", "Behaviour — internal exclusion and suspension", T.CONFIDENTIAL
        ),
        PermissionDef(
            "wellbeing:record", "Wellbeing — record a check on a learner", T.CONFIDENTIAL
        ),
        PermissionDef(
            "wellbeing:follow_up", "Wellbeing — see and follow up flagged checks", T.RESTRICTED
        ),
        PermissionDef(
            "intervention:manage", "Interventions — plan, review and close", T.RESTRICTED
        ),
        # SEND and inclusion (send, CEDA §23.2, ADR-043)
        PermissionDef(
            "send:manage", "SEND — profiles, plans, reviews and adjustments (SENCO)", T.SPECIAL
        ),
        PermissionDef("send_plan:approve", "SEND — approve support plans", T.SPECIAL),
        PermissionDef(
            "send_statutory:decide",
            "SEND — statutory assessments and plans (State)",
            T.SPECIAL,
        ),
        # Entrance examinations, Primary to JSS 1 (ent, CEDA §24.4, ADR-045)
        PermissionDef(
            "entrance:manage",
            "Entrance — set examinations, items, places and results",
            T.CONFIDENTIAL,
        ),
        PermissionDef("entrance:register", "Entrance — register candidates", T.CONFIDENTIAL),
        # Certificates (ADR-047): schools prepare award lists and ask for corrections.
        PermissionDef(
            "certificate:prepare",
            "Certificate — prepare award lists and request corrections",
            T.CONFIDENTIAL,
        ),
        PermissionDef("entrance:mark", "Entrance — mark theory answers", T.CONFIDENTIAL),
        PermissionDef(
            "entrance:approve", "Entrance — approve the allocation of places", T.CONFIDENTIAL
        ),
        # Inspections (gov, CEDA §29.2, ADR-040)
        PermissionDef("inspection:configure", "Inspection — publish frameworks", T.INTERNAL),
        PermissionDef("inspection:conduct", "Inspection — plan, run and publish", T.CONFIDENTIAL),
        PermissionDef("inspection:view", "Inspection — read published reports", T.INTERNAL),
        PermissionDef(
            "inspection:respond", "Inspection — act on a school's improvement actions", T.INTERNAL
        ),
        # Messaging (msg, ADR-030)
        PermissionDef("message:moderate", "Messaging — handle reported messages", T.CONFIDENTIAL),
        PermissionDef(
            "message:oversee", "Messaging — review a conversation, with a reason", T.CONFIDENTIAL
        ),
        PermissionDef(
            "message:oversee_protected",
            "Messaging — review a protected (pastoral, HR) conversation",
            T.RESTRICTED,
        ),
        PermissionDef(
            "teaching:assign", "Teaching — assign subject teachers and lecturers", T.INTERNAL
        ),
        # Army education for the Army's own people (ADR-051)
        PermissionDef(
            "army_ward:view", "Army wards — sponsors, service details, concessions", T.CONFIDENTIAL
        ),
        PermissionDef(
            "army_ward:record", "Army wards — record personnel and their wards", T.CONFIDENTIAL
        ),
        PermissionDef(
            "army_ward:verify", "Army wards — verify (Education Corps officer)", T.CONFIDENTIAL
        ),
        PermissionDef(
            "army_concession:set", "Army fee concessions — set rules and propose", T.CONFIDENTIAL
        ),
        PermissionDef(
            "army_concession:approve", "Army fee concessions — approve (four-eyes)", T.CONFIDENTIAL
        ),
        PermissionDef(
            "army_posting:manage",
            "Army postings — record orders and start ward transfers",
            T.CONFIDENTIAL,
        ),
        PermissionDef("naec_course:view", "NAEC courses — catalogue and records", T.INTERNAL),
        PermissionDef(
            "naec_course:manage",
            "NAEC courses — catalogue, sittings, enrolment and results",
            T.CONFIDENTIAL,
        ),
        PermissionDef(
            "nacoe:manage", "NACOE — programmes, intakes and student records", T.CONFIDENTIAL
        ),
        # Private education providers (ADR-054)
        PermissionDef(
            "provider:manage",
            "Providers portal — the provider's own applications, documents and schools",
            T.INTERNAL,
        ),
    ]
}

# Rows exactly as §21, columns in MATRIX_COLUMNS order. "--" = none.
_MATRIX = """
learner:view                 C  C  Y  Y  Y  P  Y  Y  -- P  P  A  A  -- C  C  P
learner_national_id:reveal   -- -- -- -- Y  -- Y  P  -- Y  -- -- -- -- -- -- --
attendance:mark              C  Y  -- -- Y  -- Y  Y  -- -- -- -- -- -- -- -- --
markbook:edit                C  -- -- -- -- -- P  P  -- -- -- -- -- -- -- -- --
lms_assignment:create        C  -- -- -- -- -- -- P  P  -- -- -- -- -- -- -- --
lms_submission:submit        -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- C  --
safeguarding_concern:record  Y  Y  Y  Y  Y  Y  Y  Y  -- -- Y  -- -- -- P  P  --
safeguarding_case:view       -- -- Y  -- -- -- -- P  -- -- -- P  -- -- -- -- --
send_profile:view            -- -- P  Y  -- -- -- P  -- -- -- A  -- -- P  -- --
send_adjustments:view        C  Y  Y  Y  -- -- -- Y  -- -- -- -- -- -- C  -- --
payment:record               -- -- -- -- -- Y  P  -- -- -- -- -- -- -- -- -- --
fee_rules:publish            -- -- -- -- -- Y  -- P  -- -- -- P  -- -- -- -- --
invoice:view_pay             -- -- -- -- -- Y  P  P  -- -- -- A  A  -- C  P  --
curriculum:author            -- -- -- -- -- -- -- -- Y  -- -- -- -- -- -- -- --
curriculum:publish           -- -- -- -- -- -- -- -- P  -- -- Y  Y  -- -- -- --
certificate:issue            -- -- -- -- -- -- -- -- -- Y  -- -- -- -- -- -- --
certificate:revoke           -- -- -- -- -- -- -- -- -- P  -- -- -- -- -- -- --
institution:edit             -- -- -- -- -- -- P  P  -- -- -- Y  Y  -- -- -- --
inspection_finding:record    -- -- -- -- -- -- -- -- -- -- Y  -- -- -- -- -- --
document:index               -- -- -- -- P  -- P  -- -- -- -- -- -- -- -- -- Y
disposal:approve             -- -- -- -- -- -- -- P  -- -- -- P  -- P  -- -- P
message:broadcast            -- P  -- -- -- -- Y  Y  -- -- -- Y  Y  -- -- -- --
user:manage                  -- -- -- -- -- -- Y  P  -- -- -- P  P  -- -- -- --
audit:view                   -- -- -- -- -- -- P  P  -- -- -- -- -- Y  -- -- --
policy:publish               -- -- -- -- -- -- P  -- -- -- -- Y  Y  -- -- -- --
"""

# Phase 0 extension rows (not in §21; ADR-004).
_EXTENSIONS: dict[str, dict[str, Cell]] = {
    "PADM": {
        "tenant:manage": Cell.YES,
        "scope_node:manage": Cell.YES,
        "user:manage": Cell.YES,
        "audit:view": Cell.YES,
        "policy:publish": Cell.YES,
    },
    "FED": {
        "tenant:manage": Cell.YES,
        "scope_node:manage": Cell.YES,
        "monitoring:view": Cell.YES,
    },
    "STA": {
        "scheme:manage": Cell.YES,
        "curriculum:oversee": Cell.YES,
        "assessment:configure": Cell.YES,
        "monitoring:view": Cell.YES,
        "message:oversee": Cell.YES,
        "calendar:manage": Cell.YES,
        "tenant:manage": Cell.YES,
        "scope_node:manage": Cell.YES,
        "staff:view": Cell.YES,
        "staff:post": Cell.YES,
        "appraisal:view": Cell.YES,
        "appraisal:countersign": Cell.YES,
        "cpd:view": Cell.YES,
        "cpd:manage": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:view_restricted": Cell.YES,
        "document:view_special": Cell.YES,
        "records:oversight": Cell.YES,
    },
    "ARCH": {
        "archives:receive": Cell.YES,
        "document:share": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:view_restricted": Cell.YES,
        "document:view_special": Cell.YES,
        "records:oversight": Cell.YES,
        "records:admin": Cell.YES,
        "disposal:approve": Cell.YES,
        "audit:view": Cell.YES,
    },
    "CAPT": {"document:capture": Cell.YES},
    "CURA": {"assessment:configure": Cell.YES, "scheme:manage": Cell.YES},
    "REC": {
        "document:share": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:view_restricted": Cell.PARTIAL,
        "document:capture": Cell.YES,
        "file:manage": Cell.YES,
        "records:admin": Cell.YES,
    },
    "HRO": {
        "staff_attendance:record": Cell.YES,
        "appraisal:view": Cell.YES,
        "appraisal:countersign": Cell.YES,
        "staff:view": Cell.YES,
        "staff:edit": Cell.YES,
        "staff:post": Cell.YES,
        "person:view": Cell.YES,
        "person:create": Cell.YES,
        "person:edit": Cell.YES,
        "cpd:view": Cell.YES,
        "cpd:manage": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:view_restricted": Cell.YES,  # HR casework
    },
    "IADM": {
        "document:share": Cell.YES,
        "scheme:manage": Cell.YES,
        "lesson_plan:approve": Cell.YES,
        "curriculum:oversee": Cell.YES,
        "attendance:amend": Cell.YES,
        "staff_attendance:record": Cell.YES,
        "results:approve": Cell.YES,
        "exam:schedule": Cell.YES,
        "exam_entry:manage": Cell.YES,
        "transcript:issue": Cell.YES,
        "monitoring:view": Cell.YES,
        "message:moderate": Cell.YES,
        "learner:register": Cell.YES,
        "admission:decide": Cell.PARTIAL,
        "class:manage": Cell.YES,
        "calendar:manage": Cell.YES,  # a tertiary institution sets its own semesters
        "teaching:assign": Cell.YES,
        "scope_node:manage": Cell.YES,
        "person:view": Cell.YES,
        "person:create": Cell.YES,
        "person:edit": Cell.YES,
        "person:merge": Cell.YES,
        "staff:view": Cell.YES,
        "staff:edit": Cell.YES,
        "appraisal:view": Cell.YES,
        "appraisal:conduct": Cell.YES,
        "cpd:view": Cell.YES,
        "cpd:manage": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:capture": Cell.YES,
        "file:manage": Cell.YES,
        "records:admin": Cell.YES,
    },
    "HEAD": {
        "document:share": Cell.YES,
        "lesson_plan:write": Cell.YES,
        "lesson_plan:approve": Cell.YES,
        "curriculum:oversee": Cell.YES,
        "attendance:amend": Cell.YES,
        "staff_attendance:record": Cell.YES,
        "results:approve": Cell.YES,
        "exam:schedule": Cell.YES,
        "exam_entry:manage": Cell.YES,
        "transcript:issue": Cell.YES,
        "monitoring:view": Cell.YES,
        "message:moderate": Cell.YES,
        "message:oversee": Cell.YES,
        "learner:register": Cell.YES,
        "admission:decide": Cell.YES,
        "class:manage": Cell.YES,
        "teaching:assign": Cell.YES,
        "scope_node:manage": Cell.YES,
        "person:view": Cell.YES,
        "staff:view": Cell.YES,
        "appraisal:view": Cell.YES,
        "appraisal:conduct": Cell.YES,
        "cpd:view": Cell.YES,
        "cpd:manage": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:view_restricted": Cell.PARTIAL,
        "file:manage": Cell.YES,
        "records:admin": Cell.YES,
    },
    # Inspectors observe lessons (§29) and may appraise where the state assigns them.
    "INSP": {
        "curriculum:oversee": Cell.YES,
        "monitoring:view": Cell.YES,
        "appraisal:view": Cell.YES,
        "appraisal:conduct": Cell.YES,
        "cpd:view": Cell.YES,
        "document:view_internal": Cell.YES,
    },
    # Registrar is the Person 360 data steward (§4 "Registry officer", §16.1).
    "REG": {
        "transcript:issue": Cell.YES,
        "learner:register": Cell.YES,
        "person:view": Cell.YES,
        "person:create": Cell.YES,
        "person:edit": Cell.YES,
        "person:merge": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:capture": Cell.YES,
    },
    "TCH": {
        "person:view": Cell.OWN,
        "document:view_internal": Cell.YES,
        "lesson_plan:write": Cell.YES,
    },
    "DPO": {  # subject access requests (§8.4)
        "message:oversee": Cell.YES,
        "message:oversee_protected": Cell.YES,
        "person:view": Cell.YES,
        "document:view_internal": Cell.YES,
        "document:view_confidential": Cell.YES,
        "document:view_restricted": Cell.YES,
    },
    "DSL": {
        "document:view_restricted": Cell.YES,
        "document:view_special": Cell.YES,
        "message:moderate": Cell.YES,
        "message:oversee": Cell.YES,
        "message:oversee_protected": Cell.YES,
    },
    "SENCO": {"document:view_restricted": Cell.PARTIAL},
}


# Every member of a school's staff keeps a Daybook (ADR-038).
DAYBOOK_STAFF = ("TCH", "PAST", "DSL", "SENCO", "REG", "FINO", "IADM", "HEAD", "REC", "HRO")


def _parse() -> dict[str, dict[str, Cell]]:
    roles: dict[str, dict[str, Cell]] = {r: {} for r in ROLES}
    for line in _MATRIX.strip().splitlines():
        perm, *cells = line.split()
        if perm not in PERMISSIONS or len(cells) != len(MATRIX_COLUMNS):
            raise RuntimeError(f"malformed baseline matrix row: {perm}")
        for role, cell in zip(MATRIX_COLUMNS, cells, strict=True):
            if cell != "--":
                roles[role][perm] = Cell(cell)
    for role, perms in _EXTENSIONS.items():
        roles[role].update(perms)
    for role in DAYBOOK_STAFF:
        roles[role]["daybook:use"] = Cell.YES
    for role in ("HEAD", "IADM"):
        roles[role]["daybook:announce"] = Cell.YES
        roles[role]["daybook:supervise"] = Cell.YES
    # Safeguarding (ADR-041): the designated safeguarding leads run the school's cases.
    roles["DSL"]["safeguarding_case:manage"] = Cell.YES
    # Behaviour, wellbeing and interventions (ADR-042): people decide; the head excludes.
    for role in ("TCH", "PAST", "DSL", "SENCO", "IADM", "HEAD"):
        roles[role]["behaviour:record"] = Cell.YES
        roles[role]["wellbeing:record"] = Cell.YES
    roles["HEAD"]["behaviour:exclude"] = Cell.YES
    for role in ("PAST", "DSL", "SENCO", "HEAD"):
        roles[role]["wellbeing:follow_up"] = Cell.YES
    for role in ("PAST", "DSL", "SENCO", "IADM", "HEAD"):
        roles[role]["intervention:manage"] = Cell.YES
    # SEND (ADR-043): the SENCO runs the school's SEND register; the head approves plans.
    roles["SENCO"]["send:manage"] = Cell.YES
    roles["HEAD"]["send_plan:approve"] = Cell.YES
    # ADR-044: the State SEND officer decides statutory assessments and issues the plans.
    roles["SSEN"]["send_statutory:decide"] = Cell.YES
    # Entrance examinations (ADR-045): the State or the school organises, registrars register,
    # teachers mark theory, and the head or the State approves the places.
    for role in ("STA", "HEAD", "IADM"):
        roles[role]["entrance:manage"] = Cell.YES
    for role in ("REG", "HEAD", "IADM"):
        roles[role]["entrance:register"] = Cell.YES
    for role in ("TCH", "STA", "HEAD", "IADM"):
        roles[role]["entrance:mark"] = Cell.YES
    for role in ("STA", "HEAD"):
        roles[role]["entrance:approve"] = Cell.YES
    # Certificates (ADR-047): the head, institution administrator and registrar prepare a
    # school's award lists; the certificate authority issues, and decides revocations.
    for role in ("HEAD", "IADM", "REG"):
        roles[role]["certificate:prepare"] = Cell.YES
    # Curriculum compliance (ADR-052): those who oversee the curriculum read it; heads, school
    # administrators, the curriculum authority and State officers take snapshots.
    for role in ("HEAD", "IADM", "CURA", "STA", "INSP", "FED"):
        roles[role]["compliance:view"] = Cell.YES
    for role in ("HEAD", "IADM", "CURA", "STA"):
        roles[role]["compliance:run"] = Cell.YES
    # Infrastructure and inspections (ADR-040).
    for role in ("STA", "FED", "INSP", "HEAD", "IADM"):
        roles[role]["infrastructure:view"] = Cell.YES
        roles[role]["inspection:view"] = Cell.YES
    for role in ("STA", "HEAD", "IADM"):
        roles[role]["infrastructure:record"] = Cell.YES
    roles["STA"]["infrastructure:install"] = Cell.YES
    roles["STA"]["inspection:configure"] = Cell.YES
    roles["INSP"]["inspection:conduct"] = Cell.YES
    for role in ("HEAD", "IADM"):
        roles[role]["inspection:respond"] = Cell.YES
    # Army education (ADR-051): the school's registrar and head and the Army authorities see
    # wards; an Education Corps officer verifies them; the Directorate sets and approves
    # concessions (four-eyes); postings are recorded by the Army authorities.
    for role in ("REG", "HEAD", "STA", "AEO"):
        roles[role]["army_ward:view"] = Cell.YES
    for role in ("REG", "HEAD", "STA", "AEO"):
        roles[role]["army_ward:record"] = Cell.YES
    roles["AEO"]["army_ward:verify"] = Cell.YES
    roles["STA"]["army_concession:set"] = Cell.YES
    roles["STA"]["army_concession:approve"] = Cell.YES
    for role in ("STA", "AEO", "HRO"):
        roles[role]["army_posting:manage"] = Cell.YES
    for role in ("STA", "AEO", "HRO", "INSP"):
        roles[role]["naec_course:view"] = Cell.YES
    for role in ("STA", "AEO"):
        roles[role]["naec_course:manage"] = Cell.YES
    for role in ("STA", "AEO", "HEAD", "IADM", "REG"):
        roles[role]["nacoe:manage"] = Cell.YES
    roles["AEO"]["monitoring:view"] = Cell.YES
    # Private education providers (ADR-054): one permission, nothing else.
    roles["PPA"]["provider:manage"] = Cell.YES
    # Building repairs (ADR-056): schools report with video; the works department acts.
    for role in ("WRK", "STA"):
        roles[role]["infrastructure:view"] = Cell.YES
        roles[role]["infrastructure:repair"] = Cell.YES
    # Staff access (ADR-057). Non-teaching staff: their day book (signing in and out, notices)
    # and reporting a safeguarding concern, which every adult in a school may do.
    roles["NTS"]["daybook:use"] = Cell.YES
    roles["NTS"]["safeguarding_concern:record"] = Cell.YES
    # Education administrators over a group of schools: oversight, staff development, the
    # schools' buildings and inspections, notices to their schools, and their staff's access.
    for perm in (
        "monitoring:view",
        "staff:view",
        "appraisal:view",
        "cpd:view",
        "cpd:manage",
        "compliance:view",
        "curriculum:oversee",
        "inspection:view",
        "infrastructure:view",
        "infrastructure:record",
        "document:view_internal",
        "message:broadcast",
        "daybook:use",
        "user:manage",
    ):
        roles["EDA"][perm] = Cell.YES
    # School expenses and bank reconciliation (ADR-061): the bursar records spending and
    # reconciles each month; the head approves spending (never their own); the institution
    # administrator may do either. Those who see the school's fees see the summary.
    for role in ("FINO", "IADM"):
        roles[role]["expense:record"] = Cell.YES
        roles[role]["finance:reconcile"] = Cell.YES
    for role in ("HEAD", "IADM"):
        roles[role]["expense:approve"] = Cell.YES
    # Four eyes on money (ADR-062): the head (or the institution administrator) approves a
    # change to the school's payment account or a write-off; the State's officer does so for a
    # regulator's own account. Never the officer who asked.
    for role in ("HEAD", "IADM", "STA"):
        roles[role]["finance:approve"] = Cell.YES
    # School set-up and integrations (ADR-068): the head and the institution administrator.
    for role in ("HEAD", "IADM"):
        roles[role]["school_setup:manage"] = Cell.YES
        roles[role]["integration:manage"] = Cell.YES
    return roles


BASELINE: Mapping[str, Mapping[str, Cell]] = _parse()
