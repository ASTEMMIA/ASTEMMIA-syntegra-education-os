#!/bin/bash
# Seed a database, start the API serving the built app, walk through it in Chromium, stop.
#   web/e2e/run.sh            (from the repository root; needs uv, node and Playwright)
set -euo pipefail
cd "$(dirname "$0")/../.."
WORK=$(mktemp -d)
PORT=${PORT:-8077}
SYNTEGRA_E2E_SEED_TO=$WORK/e2e.db SYNTEGRA_DOCUMENT_DIR=$WORK/blobs uv run pytest -q tests/integration/test_e2e_seed.py >/dev/null
(cd web && npx vite build >/dev/null)
SYNTEGRA_ENV=dev SYNTEGRA_DATABASE_URL=sqlite+aiosqlite:///$WORK/e2e.db SYNTEGRA_DOCUMENT_DIR=$WORK/blobs \
  SYNTEGRA_WEB_DIR=web/dist uv run uvicorn syntegra.web.app:create_app --factory --port "$PORT" > "$WORK/server.log" 2>&1 &
SERVER=$!
trap 'kill $SERVER 2>/dev/null || true' EXIT
for _ in $(seq 60); do curl -sf "http://127.0.0.1:$PORT/app/" >/dev/null && break; sleep 0.5; done
BASE=http://127.0.0.1:$PORT SCANS=web/e2e/fixtures SHOTS=${SHOTS:-$WORK/shots}/records node web/e2e/records.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT FIXTURES=web/e2e/fixtures SHOTS=${SHOTS:-$WORK/shots}/school node web/e2e/school.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT DB=$WORK/e2e.db FIXTURES=web/e2e/fixtures SHOTS=${SHOTS:-$WORK/shots}/messaging node web/e2e/messaging.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/monitoring node web/e2e/monitoring.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/exams node web/e2e/exams.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/fees node web/e2e/fees.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/notifications node web/e2e/notifications.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/attendance node web/e2e/attendance.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/external-exams node web/e2e/external-exams.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/curriculum node web/e2e/curriculum.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/daybook node web/e2e/daybook.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT DB=$WORK/e2e.db SHOTS=${SHOTS:-$WORK/shots}/portal node web/e2e/portal.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/infrastructure node web/e2e/infrastructure.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/safeguarding node web/e2e/safeguarding.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/behaviour node web/e2e/behaviour.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/send node web/e2e/send.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/send-open node web/e2e/send-open.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/entrance node web/e2e/entrance.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/learner360 node web/e2e/learner360.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/certificates node web/e2e/certificates.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/learning node web/e2e/learning.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/module-links node web/e2e/module-links.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/school-setup node web/e2e/school-setup.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/army node web/e2e/army.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/army-depot node web/e2e/army-depot.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/army-people node web/e2e/army-people.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/compliance node web/e2e/compliance.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT DB=$WORK/e2e.db SHOTS=${SHOTS:-$WORK/shots}/providers node web/e2e/providers.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/repairs node web/e2e/repairs.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/access node web/e2e/access.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT DB=$WORK/e2e.db SHOTS=${SHOTS:-$WORK/shots}/reissue node web/e2e/reissue.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/catalogue node web/e2e/catalogue.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT FIXTURES=web/e2e/fixtures SHOTS=${SHOTS:-$WORK/shots}/admissions node web/e2e/admissions.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT DB=$WORK/e2e.db FIXTURES=web/e2e/fixtures SHOTS=${SHOTS:-$WORK/shots}/apply node web/e2e/apply.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT FIXTURES=web/e2e/fixtures SHOTS=${SHOTS:-$WORK/shots}/photos node web/e2e/photos.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
BASE=http://127.0.0.1:$PORT SHOTS=${SHOTS:-$WORK/shots}/attendance-office node web/e2e/attendance-office.e2e.mjs || { tail -40 "$WORK/server.log"; exit 1; }
