# ADR-058: Certificate reissue portal for past students, with a signed QR code

**Status:** Accepted 2026-12-14. Extends ADR-047 (Certificate 360), ADR-033 and ADR-055
(payments), ADR-034 (scanning uploads). Built:
* `syntegra.certificates.reissue`: applying, confirming the email address, the checks, review
  by the certificate authority, payment, issue, the emailed PDF, telling the authorities, expiry.
* `syntegra.platform.identity`: the NIN (NIMC) and BVN (NIBSS) verification port; development
  answers are never proof; outside development it is *not configured* until a licensed
  verification partner is chosen, and the portal then sends every application to review.
* Signed QR codes (`certificates.api.qr_data`, `qr_signature_ok`): every certificate's QR code
  now carries the authority's Ed25519 signature; reissued certificates print what they replace.
* Email attachments (`platform.email.Attachment`): one file per email, sent by SMTP or SES
  (raw MIME), wiped from the database once sent, like the body.
* Web API: public `GET /v1/public/certificate-reissue/authorities`,
  `POST /v1/public/certificate-reissue` (multipart), `…/confirm`, `…/code`, `…/status`,
  `…/choose`, `…/pay`; the authority's `GET /v1/certificate-reissues`, `GET …/{id}`,
  `GET …/{id}/documents/{kind}`, `POST …/{id}/decide`; `POST /v1/verify` takes the QR code's
  `signature`.
* Screens: the public **Reissue a lost certificate** page (`/app/certificates/reissue`, no
  sign-in; linked from the verification page), the authority's **Past students' reissue
  applications**, and the verification page's reissue and signature answers.
* Migration 0047 (expand-only): table `acad.reissue_application`; nullable attachment columns on
  `ops.outbound_email`.

## Context
The owner asked for "a portal for students who want to request reissuance of their certificates
after it has been lost or misplaced", with "strict security checks criteria to prevent fraud",
the electronic copy emailed automatically "via confirmed email address", "a fee payment …
via an electronic payment system", "all statutory authority … notified of the reissuance …
together with the payment confirmation details", for "both government schools and institutions
and all Nigeria army schools and institutions", with "NIN … mandatory and BVN for anyone over
16 years old", and then a "secure QR code" on the reissued certificate.

ADR-047 already reissued certificates, but only when a school asked and the State's certificate
authority approved; a past student had no way in, and nothing was paid or emailed.

## Decision
**Who.** Any organisation whose certificate authority has set a reissue fee
(`certificate.reissue_fee`, in kobo, at its root) offers it: the States for their government
schools and institutions, and the Nigerian Army for its schools and institutions. Certificates
from private schools are not reissued here (their proprietors are responsible).

**Applying** (public, no account): a CAPTCHA, a rate limit per address and email, and the form —
name and date of birth as on the certificate, **NIN (always)**, **BVN from the 16th birthday**
(the stricter reading of "over 16"), email, phone, lost or misplaced, how and when, the number
if known, the **sworn affidavit of loss** and the **police report** (PDF, JPEG or PNG, at most
5 MB, recognised by their first bytes, scanned for malware) and a declaration. The NIN and BVN
are stored encrypted with blind indexes (never in clear, never in the audit chain); only the
last four digits of the NIN are shown. The applicant gets a **reference and a secret key**
(only a hash is kept) and a code by email.

**Confirming the email address** (six digits, fifteen minutes, five tries; a wrong try is counted
even though the request fails) comes before any check, so nobody learns anything about a person
from an address they do not hold. A new code at most once a minute.

**Checks**, each recorded for the authority:
| Check | Fails (rejected) | Needs a person (review) |
|---|---|---|
| NIN at NIMC | unknown, or registered to another name or date of birth | service down; development answer |
| BVN at NIBSS (16+) | unknown, or another name or date of birth; NIN and BVN not the same person | service down; development answer |
| The school's record | the NIN is on a record whose name or date of birth differ; no single learner matches | NIN not on the record yet, name and date of birth match one learner |
| The certificate | no valid certificate from a government school; the number given is not the person's | — |
| One at a time | another application open for the certificate | — |
| Repeat reissue | — | reissued in the last 12 months |
| Documents | — | still being scanned |
| Velocity | 3 applications per NIN in 30 days, 5 per connection per day (refused at once) | — |

A failure **rejects** the application and the applicant is told only "We could not match these
details to a certificate." A review item sends it to the State's certificate authority (holders
of `certificate:revoke`), who sees every check, the masked NIN, the documents (downloaded only
once clean and intact) and approves (on to payment) or refuses with a reason (emailed). A person
with several certificates chooses which one was lost.

**Payment** is online only: a pending payment quoting the application's reference, paid on the
gateway's hosted page into the **authority's own payment account** (ADR-055); only the gateway's
signed confirmation counts. A paid application that has to go back to review is not charged
again.

**Issue** (as soon as the payment is confirmed: the status page and the worker both do it): a
new certificate with a new number from the record as it is now, recording what it replaces;
the old one superseded (verification now answers "replaced by a newer certificate"); a
`CertificateRequest` kept as evidence (checks, documents, receipt). The PDF is **emailed to the
confirmed address** as an attachment, with the number, the printed code and the signed
verification link.

**Telling the statutory authorities**: in the app, the certificate authority, the State's (or
the Army's) officers at the root and the school's head; by email, the bodies the State lists in
`certificate.statutory_notices` (e.g. the Ministry's examinations department, SUBEB, NAEC); an
outbox event `CRT.REISSUED`. Each notice carries the holder, award, school, session, the new and
old numbers, the application, the masked NIN and the **payment confirmation**: receipt number,
gateway reference, channel, amount and time.

**Secure QR code.** The QR code holds the verification address with the number, the printed code
and `s=`, the authority's **Ed25519 signature** over the number, the content fingerprint, the
issue date and the number it replaces. Verification with a signature that does not match answers
*invalid* ("Not genuine"), so a QR code copied onto a forgery, edited, or pointing at a look-alike
site is caught; the signature can also be checked offline with the authority's public key
(`/v1/verify/issuer`). The printed certificate says "Reissued: replaces certificate …".

**Expiry.** Not confirmed (or not chosen) within 24 hours, or not paid within 14 days: expired.

## Security, with tests (`tests/integration/test_reissue.py`)
Every rule in the table; the code limits; the key (a wrong key reads as not found); a document
with malware refused; documents held until scanned, refused when changed in storage; the school
cannot see or decide applications; the authority's decisions need a reason; the fee cannot be
paid twice; the live gateway uses the authority's account or refuses; the attachment wiped
after sending; the QR signature accepted, and refused when altered, from another certificate,
or malformed; the lost certificate verifies as superseded. A browser walk-through
(`web/e2e/reissue.e2e.mjs`) goes from the verification page to the emailed, verified reissue.

## Open
* The NIMC and NIBSS verification partner (licensed) and its keys; until then every application
  goes to the authority's review.
* Each State's and the Army's fee and list of statutory bodies; the Army's certificate authority
  and payment account.
* Refunds for refused applications are not needed (payment comes after review), except if the
  certificate changes between payment and issue: then the authority decides.
* Printing and posting a paper copy; certificates from before the platform (paper archives,
  ADR-027) — today only certificates issued on the platform can be reissued.
