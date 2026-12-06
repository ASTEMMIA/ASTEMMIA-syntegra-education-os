# Pilot deployment (ADR-031)

The list of pilot institutions is **confidential until it is formally approved**, so it is not in
this repository. At deployment, put it in this folder as `pilot-institutions.csv` (git ignores
every CSV here except the example) and load it:

```bash
python -m syntegra.cli pilot-load deploy/pilot/pilot-institutions.csv --tenant-code NG-AB
python -m syntegra.cli pilot-demo deploy/pilot/pilot-institutions.csv --tenant-code NG-AB --learners 2500
```

* The file is the institution template with a `board` column: `ASUBEB` registers primary and
  secondary schools; `MIN-TERTIARY-EDUCATION` registers technical colleges and polytechnics;
  `ABIA-SAME` adult learning centres. `latitude` and `longitude` place the school on the
  monitoring dashboard's map.
* Every row is checked first; one problem (an LGA that does not exist, say) stops the whole
  load. Running it again finds the institutions already registered.
* `pilot-demo` adds made-up learners, guardians, teachers and classes, all marked as
  **demonstration data** on screen and on the dashboard. It refuses to run in production
  (`SYNTEGRA_ENV=prod`) and refuses to run twice.

## Daybook repeats (ADR-038)

Run the Daybook worker beside the API; every five minutes it issues the repeating tasks that have
fallen due (repeat re-authorisations, weekly requests). One copy is enough; more do no harm.

```bash
python -m syntegra.cli daybook
```

## Notifications, SMS, push and malware scanning (ADR-034)

Run the worker beside the API; it sends due broadcasts, notifications, queued texts and rescans
held attachments (several can run at once):

```bash
python -m syntegra.cli notify
```

In production (`SYNTEGRA_ENV=prod`) the API and the worker refuse to start with the development
stand-ins. Set:

* `SYNTEGRA_SAFEGUARDING_KEK_B64`: the key for safeguarding concerns and case chronologies
  (ADR-041), 32 random bytes in base64, kept apart from the field and messaging keys.
* `SYNTEGRA_SEND_KEK_B64`: the key for SEND profile backgrounds and review notes (ADR-043),
  32 random bytes in base64, kept apart from every other key.
* `SYNTEGRA_MALWARE_SCANNER=clamd`, `SYNTEGRA_CLAMD_HOST` (and `SYNTEGRA_CLAMD_PORT`, default
  3310): a clamd sidecar with freshclam updating its signatures. Required: records uploads are
  refused while it is down, and message attachments are held until it is back.
* `SYNTEGRA_SMS_PROVIDER=termii` with `SYNTEGRA_TERMII_API_KEY` and `SYNTEGRA_SMS_SENDER_ID` (the
  sender ID registered with the NCC through Termii), or `none` to switch texts and the SMS
  sign-in off.
* `SYNTEGRA_PUSH_PROVIDER=webpush` with `SYNTEGRA_VAPID_PRIVATE_KEY` (a P-256 private key,
  base64url) and `SYNTEGRA_VAPID_SUBJECT` (`mailto:` an operations address), or `none`.
