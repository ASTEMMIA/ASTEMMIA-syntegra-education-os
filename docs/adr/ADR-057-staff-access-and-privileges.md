# ADR-057: Staff access and privileges

**Status:** Accepted 2026-12-14. Extends ADR-004 (roles × scope grants), ADR-016 (single sign-on)
and ADR-024 (HR). Built:
* `syntegra.iam.access`: the staff roles catalogue, who may grant what, accounts made from HR
  records, roles given and withdrawn at a place, a second administrator for administrator roles,
  suspending and restoring accounts.
* Two new built-in roles: **NTS** (non-teaching staff) and **EDA** (education administrator over
  an LGEA, zone or board). Added to existing databases by `syntegra sync-roles`, which the test
  server now runs on every update.
* `iam.close_access`, called when HR ends someone's employment.
* Web API (`/v1/access/…`): `roles`, `grantable`, `staff`, `staff/{id}/account`,
  `users/{id}`, `users/{id}/roles`, `grants/{id}/revoke`, `users/{id}/suspend`,
  `users/{id}/reactivate`, `requests`, `requests/{id}/decide`, `requests/{id}/cancel`.
* The **Staff access** screen: staff (teaching, non-teaching) with their accounts and roles,
  approvals, and the roles and privileges catalogue.
* Migration 0046 (expand-only): table `iam.access_request`.

## Context
The owner asked to "create access and privileges for all the teaching and non teaching staff
including education administrator". The platform had roles, a permission matrix and grants, but
accounts and grants could only be made from the command line or by the demonstration loaders:
there was no screen or API for an administrator to give a member of staff access, and nothing
withdrew access when someone left. Non-teaching staff other than registrars, finance and records
officers had no role, and there was no role for an education administrator between a school and
the State.

## Decision
**Roles.** Staff roles are grouped as the people who give them think of them:

| Group | Roles |
|---|---|
| Teaching staff | Teacher (TCH), pastoral lead (PAST), designated safeguarding lead (DSL), SEND coordinator (SENCO) |
| Non-teaching staff | **Non-teaching staff (NTS)**: the day book (signing in and out, notices) and reporting a safeguarding concern; registrar (REG), finance officer (FINO), records officer (REC), works officer (WRK), capture operator (CAPT) |
| School leadership | Head (HEAD), institution administrator (IADM) |
| Education administration | **Education administrator (EDA)**: oversight of their schools (monitoring, staff, appraisal and CPD, curriculum and compliance, inspections, buildings), notices to their schools, and their schools' staff access; HR officer, inspector, curriculum and certificate authorities, State SEND officer, State Archives, DPO, Army education officer, State officer |

Parent, student, platform and provider roles are not staff roles and are never given here.

**Who may grant what.** Someone may give a role at a place only if they hold an administrator
role at that place or above it, and the role is in that administrator role's list:
* institution administrator: the school's teaching and non-teaching roles (TCH, PAST, DSL,
  SENCO, NTS, REG, FINO, REC);
* head: the same, and institution administrator;
* education administrator: the school roles, works officer, and education administrator;
* State officer: every staff role.

And never a role whose clearance is above their own effective clearance. So an education
administrator (clearance 3) cannot make a head or an institution administrator (5 and 4): the
State or its board does. Nobody grants, withdraws or suspends their own access.

**Accounts** are made from the person's **HR record**, in the caller's scope, for serving staff
only, one per person in an organisation, with a work email as the login, a second factor required
(ADR-016), and an emailed invitation. Roles are given only to accounts of serving staff, never to
parent or student accounts. An account can be made with its first role; the place defaults to the
person's current post.

**Administrator roles need a second administrator:** HEAD, IADM, EDA, STA, HRO, DPO, FINO and ARCH
manage people, money or personal data. Asking for one creates a request; everyone holding
`user:manage` at that place or above is told; another administrator who could grant it approves
or refuses (with a reason), never the person who asked or the person it is for. The person who
asked may withdraw it.

**Withdrawing and suspending.** A role is withdrawn, with a reason kept in the audit chain, by
someone who could have granted it there. An account is suspended or restored only by someone who
could manage every role it holds; a suspended account stops on its next request (the session
check reads the account's status each time) and cannot sign in.

**Leaving.** When HR ends someone's employment, their account is suspended, every role is
withdrawn and any request for them is cancelled, in the same transaction.

Roles may be given for a period (an end date within five years). The staff list shows each
person's last sign-in, for access reviews.

## Security, with tests (`tests/integration/test_staff_access.py`)
* Escalation: roles outside the granter's list, above their clearance, at a place outside their
  scope or another organisation, or that are not staff roles, are refused; a head of one school
  cannot see, grant, withdraw or suspend at another.
* Self: nobody changes their own access; nobody approves their own request or a request for
  themselves.
* Four eyes: administrator roles are pending until a second administrator approves; refusals
  need a reason; decided requests cannot be decided again.
* Accounts: only serving staff, one per person, unique logins, valid emails; parent and student
  accounts cannot hold staff roles; suspension stops an open session and sign-in at once.
* Leaving: employment ended → account suspended, roles withdrawn, requests cancelled.
* HTTP: everything needs `user:manage`; account creation is idempotent.

## Open
* Where each State places its education administrators (LGEA, zone, board) is set by granting
  EDA there.
* Bulk accounts for a whole school from the HR list; periodic access-review reminders;
  provisioning from the State's directory (SCIM) when it exists.
* Whether education administrators should give heads their role in some States (today the State
  does, because of the clearance rule).
