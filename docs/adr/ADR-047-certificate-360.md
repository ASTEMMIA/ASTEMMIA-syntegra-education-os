# ADR-047: Certificate 360, eligibility, award lists, signed certificates and public verification

**Status:** Accepted 2026-12-06. Built:
* `syntegra.certificates`: qualifications and award rules, award lists (eligibility, exceptions,
  four-eyes approval), issue with an Open Badge 3.0 credential and a printable PDF, reissue and
  revocation by request, and verification that is logged and limited.
* Tables in `acad` (migration 0034): `qualification`, `award_round`, `award_candidate`,
  `certificate`, `certificate_event`, `certificate_request`, `certificate_verification`.
* `/v1/certificates/...` for staff and families; `/v1/verify` (no account) for anyone.
* Screens: **Certificates** (the authority and the school), an award list, a certificate, the
  authority's requests, **Certificates** for parents and students, and the public
  **Check a certificate** page at `/app/verify`, which the QR code opens.
* Learner 360 (ADR-046) has a **Certificates** section for every viewer.

**Open:**
* The production signing key lives in Secrets Manager (`SYNTEGRA_CREDENTIAL_SIGNING_KEY`, a
  base64url 32-byte Ed25519 seed). Without it, only dev and test can issue; rotating it needs a
  key history so older credentials keep verifying (not built: one key for now).
* External examination certificates (WAEC, NECO, NABTEB) stay with the boards; their results
  are in External examinations (ADR-036).
* Printing on security paper and the State's seal image are for the State to supply.

## Context
CEDA §9.3 asks for certificates that the State issues at the end of Primary 6, JSS 3 and SSS 3,
from rules the State sets, with exceptions resolved and recorded, an approval step, a number
that is never reused, verification by anyone, and reissue and revocation with four eyes.
Schools also asked for small awards (micro-credentials) that they nominate.

## Decision

### Who does what
| Step | Who | Permission |
|---|---|---|
| Qualifications and their rules | The State's certificate authority (CERT) | `certificate:issue` at the State's root |
| Open an award list, check eligibility, decide exceptions, nominate, submit | The school's head, administrator or registrar | `certificate:prepare` at the school |
| Approve (issue) or return the list | The certificate authority, never whoever submitted it | `certificate:issue` |
| Ask for a reissue or a revocation | The school (prepare) or the authority | either |
| Decide a request | The certificate authority, never whoever asked | `certificate:revoke` |
| Read a certificate, download PDF and credential | Staff above; the learner's parents; the learner | |
| Check a certificate | Anyone | none |

### Eligibility is advice
For each learner enrolled in the qualification's year at the school in the session, the list
checks the learner's published report cards for every term of the session: all terms reported;
the average of term averages; subjects passed in the last term at the pass mark; the subjects
that must be passed; attendance (present over opened) across the cards; and no suspension or
internal exclusion still to be served. The defaults are an average of 40%, five subjects at 40%,
English and Mathematics, 75% attendance. The rules are copied onto the list when it is checked,
so a later change of rules does not change a list already checked.

The school can award a learner who does not meet the rules, or withhold one who does: that is
an **exception** and needs a reason of at least ten characters. Checking again keeps a decision
that has a reason. The authority sees the count and every reason before approving.

A **micro-credential** has no rules: the school nominates a learner who was enrolled there, with
what they did, and the list goes through the same approval.

### The certificate
* **Number:** `<authority code>-<year>-<five-digit sequence><Luhn check digit>`, for example
  `NG-AB-2026-000014`. The sequence is the authority's and never reused; the check digit catches
  a mistyped digit.
* **Code:** ten characters, without 0/O and 1/I, derived from the certificate's id with the
  authority's key, so the PDF can be printed again with the same code. Only its hash is stored.
* **Credential:** an Open Badge 3.0 `OpenBadgeCredential` (a W3C Verifiable Credential 2.0)
  with a Data Integrity proof, cryptosuite `eddsa-jcs-2022`, signed with the authority's Ed25519
  key, named by a `did:key`. `/v1/verify/issuer` publishes the key for offline checking.
* **PDF:** one A4 landscape page with the holder, award, school, session, date, number, the
  verification address and a QR code of it, the signer and the content hash. A revoked or
  superseded certificate prints that across it; demonstration data says so.
* **Content hash:** SHA-256 of the canonical content, kept with the certificate.

### Verification
By number and code (the QR code carries both), or by the credential file. The answer is only
the outcome (valid, revoked, superseded, not found, invalid), the holder's **initials**, the
award, the date and the issuer. A wrong code reads exactly like a wrong number. Every check is
logged with an HMAC of the client address, never the address itself; more than 20 checks in ten
minutes from one client are refused (429), and the refusal is logged too. A credential is
genuine only if its signature is the authority's and it is exactly the credential issued under
that number.

### Reissue and revocation
One request at a time per valid certificate, with a reason and evidence. Revocation marks the
certificate revoked. Reissue issues a new certificate with a new number from the learner's
record as it is now and marks the old one superseded, pointing to the new. Each change is an
event; the family is told.

## Consequences
* A certificate can be checked without trusting the platform's database: the credential and the
  published key are enough.
* Eligibility depends on report cards being published for every term; schools that publish late
  see it on the list and can check again.
* Exceptions are visible rather than hidden: the authority approves knowing how many there are.
* Learner 360 reads certificates through `certificates_for`; nothing is copied.

**Extended by ADR-058:** past students apply to reissue a lost certificate on a public page; every certificate's QR code carries the authority's signature.
