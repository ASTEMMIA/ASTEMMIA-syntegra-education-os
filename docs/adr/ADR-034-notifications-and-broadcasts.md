# ADR-034: Notifications, SMS, push, broadcasts, group conversations and malware scanning

**Status:** Accepted 2026-12-04. Built: package `syntegra.notifications` (domain, models,
dispatch, worker), `syntegra.messaging.broadcasts`, the SMS, Web Push and malware scanner ports in
`syntegra.platform` (`sms`, `push`, `scanning`), migration 0022 (tables in `msg` and `ops`), the
`syntegra notify` worker, and the Notifications and Broadcasts screens. Closes the items ADR-030
left open (SMS provider, malware scanning).

**Open:**
* the SMS provider contract: Termii is built (DND route, so codes reach numbers on the
  do-not-disturb list); the sender ID must be registered with the NCC through the provider;
* the VAPID key pair for Web Push in each environment, and the contact address in its subject;
* where clamd runs in production (a sidecar in the same task, reached on port 3310) and how often
  its signatures update (freshclam hourly);
* the categories' default channels and the 21:00 to 07:00 quiet hours, for the State to confirm;
* WhatsApp as a channel (needs a Meta business account and approved templates);
* SMS reminders of overdue invoices (with ADR-033); absence alerts by text are built in ADR-035.

## Context
CEDA §26.1 asks for notifications by in-app, push, email and SMS, with each person choosing their
channels, quiet hours, and broadcasts from the Ministry, boards and schools. §8.3 makes SMS the
sign-in fallback for parents without email. ADR-030 shipped secure messaging but polled for
unread counts, sent no notifications, did not scan attachments and had no SMS. Most parents in
the pilot read text messages on basic phones; many teachers use a phone browser.

## Decision

### One notification, several deliveries
* **`msg.notification`** is what happened, for one person: a category, a title, a short body, a
  link into the app, and the thing it is about (`source_type`, `source_id`, e.g. a conversation).
  It is created in the same transaction as the change, so nothing is announced that did not
  happen. **`msg.notification_delivery`** is one row per channel: in-app (sent at once), push,
  email, SMS, each `pending` until due, then `sent`, `failed` or `skipped` with the reason.
* **Categories:** message, announcement, emergency, fees, attendance, results, system, each with
  default channels (messages: app and push; fees: app and email; attendance: app, push and SMS;
  emergencies: all four). A person may change the channels of any category but emergencies;
  in-app is always on. Channels the person cannot be reached on (no phone on file, no browser
  subscribed) are not created.
* **Quiet hours** (default 21:00 to 07:00, Lagos time, changeable or off) hold push and SMS until
  they end; in-app and email never wake anyone. Emergencies go through. A person may take their
  emails as one **daily digest** at 18:00.
* **Reading first wins.** A delivery still pending when the person has read the notification in
  the app (or opened the conversation it is about) is skipped, so nobody gets a text about a
  message they have already seen. Emergencies are sent regardless.
* **Folding.** While someone has an unread notification about a conversation, further messages
  update it ("3 new messages") rather than notifying again. Muted conversations notify nobody.
* **Who is told.** Messages: the other members of the conversation. Fees: the learner's guardians
  with parental responsibility (not those under a court order) when an invoice is issued with a
  balance, and when a payment is confirmed. Only active accounts.

### Channels
* **Push (Web Push).** Browsers subscribe with the service's VAPID public key; the endpoint and
  keys are stored per account (a browser shared between accounts follows whoever subscribed it
  last). Each message is encrypted for the browser (RFC 8291, aes128gcm) and signed (RFC 8292,
  ES256), so the push service sees neither text nor sender. A subscription the push service says
  is gone (404, 410) is revoked; network errors and throttling are retried with backoff up to five
  times. The app's service worker shows the notification and opens its link.
* **SMS.** `ops.outbound_sms` is queued in the same transaction, like email, and sent by the
  worker through the `SmsSender` port; the text is wiped once sent (it may hold a code). Numbers
  are E.164 from Person 360 (`mdm.person_contact`). Termii is the provider (`plain`, DND route);
  429/401/403 pause sending, other 4xx fail the text, 5xx retry with backoff. At most 306
  characters (two segments).
* **Email** goes through the existing outbound email queue and dispatcher.
* **Turned off.** `SYNTEGRA_SMS_PROVIDER=none` and `SYNTEGRA_PUSH_PROVIDER=none` are allowed in
  production; deliveries for those channels are skipped with the reason and the SMS sign-in is not
  offered (404). The development stand-ins are refused outside dev and test.

### Parents sign in by text
A parent whose phone number belongs to exactly one active parent account can ask for a 6-digit
code by text and sign in with it, exactly as with the emailed code (ADR-030): same answer whether
or not the number is known, one use, 10 minutes, the same hourly limit shared with email codes,
and a code sent by email does not work as a text code or the other way round. A number shared by
two accounts signs neither in.

### Broadcasts (`message:broadcast`)
A broadcast goes to staff, parents, or both, at and beneath the writer's office or one
institution. **Four eyes:** someone other than the writer, also holding `message:broadcast`,
approves it (or returns it with a reason); the writer may cancel it before it is sent. It goes on
approval, or at a set time up to 90 days ahead (the worker sends due broadcasts each minute).
Sending opens a one-way announcement conversation holding the text, so it stays on record, and
notifies everyone; an **emergency** broadcast goes by every channel, SMS included, through quiet
hours. The text is encrypted with the institutional key like messages.

### Year-group and department conversations
Two more derived conversation kinds at a school: a **year group** (the year's class teachers as
owners, every parent of a learner in the year as members, the head as admin) and a **department**
(the teachers currently assigned to a subject whose department or subject group matches, and the
head). Membership is kept in step on opening, like class conversations; only staff open them.

### Malware scanning
Every attachment and every document uploaded to the records repository is scanned before it is
stored. The `Scanner` port has a clamd implementation (INSTREAM over TCP); production requires it.
* Malware is refused with the signature named; nothing is stored.
* If the scanner cannot be reached, a message attachment is kept as `pending` and cannot be
  opened until the worker's rescan finds it clean; records uploads are refused with "try again"
  (a record must not enter the repository unscanned).
* Attachments sent before scanning began (`not_scanned`) are scanned by the same worker.
* A file found infected can never be opened.

### The worker
`syntegra notify` (or `--once`) runs every few seconds: sends due broadcasts, dispatches due
deliveries, sends queued texts, rescans held attachments. Each step takes rows with
`SKIP LOCKED` on MySQL, so several workers can run.

## Consequences
* The sender of a message can see, per member, whether they have read it and how they were told
  (app, push, email, text; waiting or failed).
* The bell in the bar shows unread notifications; the Messages count still shows unread
  messages. Polling remains for the open conversation (ADR-030); push reaches closed tabs.
* Personal data sent to third parties is minimal: the push service sees an encrypted blob; Termii
  sees the phone number and the text (a title and at most a line of body, never a message's text
  in full); the CEDA DPIA is updated for both processors.
* Records uploads fail while clamd is down; this is deliberate.
* Tests: unit tests for the rules, encryption, VAPID, Termii and clamd (against a local fake);
  integration tests on SQLite and MySQL for every flow above and over HTTP; a browser
  walk-through (`web/e2e/notifications.e2e.mjs`).
