# ADR-060: Signed-in identity on every page, and one sign-in signing key for every worker

**Status:** Accepted 2026-12-15. Extends ADR-007 (development sign-in), ADR-016 (sign-in with
MFA) and the token rules of CEDA §10.1. Built:
* The header's top-right corner shows, on two compact rows, the place and role (the "working at"
  choice) with notifications, then the person's **name and user name** with Sign out. Opening the
  name shows the organisation, the place they are working at (a school's name, government code
  and full address; an office's name) and the **sign-in before this one** (time, address,
  method) with "Not you? Sign out and tell your administrator." (A full-width bar was tried
  first and replaced at the owner's request: it took too much space.)
* `GET /v1/me` returns `login`, `place_name`, `place_code`, `place_address`,
  `previous_sign_in_at`, `previous_sign_in_method` and `previous_sign_in_ip`
  (`iam.sign_in_record`, `institutions.institution_at`, `governance.ancestors_nearest_first`).
* `SYNTEGRA_TOKEN_SIGNING_KEY_FILE`: the token signing key read from a file. The test server's
  `setup.sh` makes one P-256 key once (`/opt/syntegra/token-key.pem`, mode 400, readable only by
  the app's user) and compose gives it to every service, read-only.
* No migration.

## Context
The owner reported that the NG-AB development environment "keeps logging itself out", and asked
that the signed-in officer's user name and the school's name and address be shown "as measure to
prevent using someone else's identity to sign into the platform", as part of enhancing security.

The sign-outs: the test server runs two web workers in development mode with no signing key
configured, so each worker made its own ephemeral key. A token signed by one worker was refused
by the other (reproduced: 4 of 20 requests refused); when the retry after a refresh also reached
the other worker, the app ended the session.

The header showed only the role and display name, not the account's user name or the school.

## Decision
**One key per deployment.** Every process that verifies tokens uses the same signing key: from
`SYNTEGRA_TOKEN_SIGNING_KEY_PEM`, or from `SYNTEGRA_TOKEN_SIGNING_KEY_FILE` (a PEM spans lines,
which env files cannot carry). Production already required a key; the test server now has one,
made on the server and never leaving it. An ephemeral key remains only for a single development
process.

**Identity in view.** The name and user name are on every page, for every role, on phones too. The place follows
the "working at" choice, so a person with several places always sees which one they act for. The
previous sign-in is the person's own session before the current one; an earlier session never
reports a later one.

## Consequences
* Working under someone else's account is visible to anyone at the screen, and a person sees a
  sign-in that was not theirs the next time they sign in.
* The bar does not stop misuse by itself. On the test server the development sign-in takes only
  a login name behind the site password; real users must sign in with their work account and an
  authenticator app (ADR-016) before live use.
* Existing sessions end once when the test server moves to the shared key.
* Open: alerts on a sign-in from a new device or address; a list of one's own recent sessions
  with a "sign out everywhere" action.
