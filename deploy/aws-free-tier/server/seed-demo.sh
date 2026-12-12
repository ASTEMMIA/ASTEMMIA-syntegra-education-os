#!/bin/bash
# Loads demonstration data into the test server once (setup.sh runs it on first start).
# Everything it adds is made up and marked as demonstration data on screen.
set -euo pipefail
STATE=${SYNTEGRA_STATE:-/opt/syntegra}
. "$STATE/site.env"
HERE=$(cd "$(dirname "$0")" && pwd)
cli=(docker compose -p syntegra -f "$HERE/compose.yml" --env-file "$STATE/compose.env"
  exec -T api python -m syntegra.cli)
schools=/pilot/pilot-institutions.example.csv

echo "== demonstration data"
"${cli[@]}" bootstrap --admin admin@example.org
"${cli[@]}" seed-structure ng-abia --admin admin@abia.example
"${cli[@]}" seed-curriculum --tenant NG-AB
"${cli[@]}" pilot-demo "$schools" --tenant-code NG-AB --learners "${DEMO_LEARNERS:-400}"
"${cli[@]}" pilot-activity "$schools" --tenant-code NG-AB --days 10
"${cli[@]}" seed-army --admin army.admin@example.org --operations
"${cli[@]}" compliance
echo "== demonstration data loaded"
