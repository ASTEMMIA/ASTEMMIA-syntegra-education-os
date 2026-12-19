#!/bin/bash
# Builds and starts the stack on the test server, then loads the demonstration data once.
# Run by `syntegra-update` (user-data.sh.tftpl) as root. Safe to run again.
set -euo pipefail
STATE=${SYNTEGRA_STATE:-/opt/syntegra}
. "$STATE/site.env"
HERE=$(cd "$(dirname "$0")" && pwd)

# Database passwords are made here, once, and never leave the server.
if [ ! -f "$STATE/stack.env" ]; then
  (
    umask 077
    {
      echo "MYSQL_ROOT_PASSWORD=$(openssl rand -hex 24)"
      echo "MYSQL_PASSWORD=$(openssl rand -hex 24)"
    } > "$STATE/stack.env"
  )
fi
# One key signs every sign-in token, made here once. Each web worker made its own random key
# before, so a token from one worker was refused by the next and people were signed out at random.
if [ ! -s "$STATE/token-key.pem" ]; then
  (umask 077; openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$STATE/token-key.pem")
fi
chown 10001:0 "$STATE/token-key.pem"  # the app's user in the container reads it; nobody else
chmod 400 "$STATE/token-key.pem"
(
  umask 077
  cat "$STATE/stack.env"
  echo "TOKEN_KEY_FILE=$STATE/token-key.pem"
  echo "PUBLIC_BASE_URL=https://$SITE_HOSTNAME"
  echo "CADDYFILE=$STATE/Caddyfile"
  echo "WEB_WORKERS=${WEB_WORKERS:-2}"
  # The proxy addresses the API trusts for X-Forwarded-For (Docker's private range by default).
  [ -n "${FORWARDED_ALLOW_IPS:-}" ] && echo "FORWARDED_ALLOW_IPS=$FORWARDED_ALLOW_IPS"
  # Real email (optional): an SMTP account such as Gmail, written on the server by the operator.
  if [ -f "$STATE/email.env" ]; then
    grep -E '^(EMAIL_SENDER|EMAIL_FROM|SMTP_HOST|SMTP_PORT|SMTP_USERNAME|SMTP_PASSWORD)=' \
      "$STATE/email.env" || true
  fi
) > "$STATE/compose.env"

# The Caddyfile, filled in with plain string replacement (the hash contains "$" and "/").
caddyfile=$(<"$HERE/Caddyfile.template")
caddyfile=${caddyfile//@HOST@/$SITE_HOSTNAME}
caddyfile=${caddyfile//@USER@/$SITE_USER}
caddyfile=${caddyfile//@HASH@/$SITE_PASSWORD_HASH}
caddyfile=${caddyfile//@TOKEN@/$SITE_GATE_TOKEN}
printf '%s\n' "$caddyfile" > "$STATE/Caddyfile"
chmod 644 "$STATE/Caddyfile"

compose=(docker compose -p syntegra -f "$HERE/compose.yml" --env-file "$STATE/compose.env")
if [ "${SYNTEGRA_SKIP_BUILD:-0}" = 1 ]; then
  echo "== using the syntegra-app:local image already built"
else
  echo "== building the app image (about 10 minutes on t3.small)"
  "${compose[@]}" build api
fi
echo "== starting the stack"
"${compose[@]}" up -d --remove-orphans

echo "== waiting for the app"
for _ in $(seq 1 120); do
  id=$("${compose[@]}" ps -q api)
  status=$(docker inspect -f '{{.State.Health.Status}}' "$id" 2>/dev/null || echo starting)
  [ "$status" = healthy ] && break
  sleep 5
done
if [ "$status" != healthy ]; then
  echo "the app did not become healthy; see: docker compose -p syntegra logs api" >&2
  exit 1
fi

# Built-in roles and permissions added since the database was made (e.g. PPA, WRK).
"${compose[@]}" exec -T api python -m syntegra.cli sync-roles

if [ ! -f "$STATE/demo-loaded" ]; then
  SYNTEGRA_STATE="$STATE" bash "$HERE/seed-demo.sh"
  touch "$STATE/demo-loaded"
fi
# Demonstration private providers and schools (ADR-054), once, also on servers seeded before
# they existed.
if [ ! -f "$STATE/demo-providers-loaded" ]; then
  # A server that already has them answers "already loaded"; that must not stop the update.
  "${compose[@]}" exec -T api python -m syntegra.cli demo-providers \
    --tenant-code NG-AB --learners 30 --days 10 || echo "demonstration providers not loaded (see above)"
  touch "$STATE/demo-providers-loaded"
fi
# Demonstration sign-ins (works officer, inspector, a school head and bursar) in Abia and the Army.
"${compose[@]}" exec -T api python -m syntegra.cli demo-logins --tenant-code NG-AB \
  --domain abia.example || echo "Abia demonstration sign-ins not added (see above)"
"${compose[@]}" exec -T api python -m syntegra.cli demo-logins --tenant-code NG-ARMY \
  --domain army.example || echo "Army demonstration sign-ins not added (see above)"
# Institutions added to the example pilot file since the demonstration data was loaded (the
# EXAMPLE State University), filled with demonstration learners; then the demonstration teachers
# (a primary teacher, a secondary teacher, a university lecturer) with their assignments.
"${compose[@]}" exec -T api python -m syntegra.cli pilot-demo /pilot/pilot-institutions.example.csv \
  --tenant-code NG-AB --learners 60 --only-new || echo "new pilot institutions not filled (see above)"
"${compose[@]}" exec -T api python -m syntegra.cli demo-teaching --tenant-code NG-AB \
  --domain abia.example || echo "demonstration teachers not added (see above)"
# Demonstration finances (ADR-061): the term billed and paid, spending recorded and approved,
# months reconciled. Abia's demonstration secondary school (with the State's levies), the Army's
# Depot school and the Army head's school. Nothing is written twice.
"${compose[@]}" exec -T api python -m syntegra.cli demo-finance --tenant-code NG-AB \
  --bursar bursar@abia.example --head head@abia.example --government-levies \
  || echo "Abia demonstration finances not loaded (see above)"
"${compose[@]}" exec -T api python -m syntegra.cli demo-finance --tenant-code NG-ARMY \
  --institution "Depot Nigerian Army Nursery and Primary School" \
  --bursar bursar.depot@army.example --head head.depot@army.example \
  || echo "Depot school demonstration finances not loaded (see above)"
"${compose[@]}" exec -T api python -m syntegra.cli demo-finance --tenant-code NG-ARMY \
  --bursar bursar@army.example --head head@army.example \
  || echo "Army demonstration finances not loaded (see above)"
# Certificate reissue (ADR-058) offered by Abia and the Army on the test server: ₦5,000.
for t in NG-AB NG-ARMY; do
  "${compose[@]}" exec -T api python -m syntegra.cli reissue-settings --tenant-code "$t" \
    --fee-naira 5000 || echo "$t reissue settings not set (see above)"
done
# Demonstration registers kept up to today in every tenant (NG-AB, NG-ARMY, private schools):
# now, and every school morning at 06:40 Lagos time. Only missing days are added.
"${compose[@]}" exec -T api python -m syntegra.cli demo-attendance --days 30 \
  || echo "demonstration attendance not topped up (see above)"
cat > /etc/systemd/system/syntegra-demo-attendance.service <<EOF
[Unit]
Description=Top up the demonstration registers (test server only)
[Service]
Type=oneshot
ExecStart=/usr/bin/docker compose -p syntegra -f $HERE/compose.yml --env-file $STATE/compose.env exec -T api python -m syntegra.cli demo-attendance --days 30
EOF
cat > /etc/systemd/system/syntegra-demo-attendance.timer <<'EOF'
[Unit]
Description=Daily demonstration registers
[Timer]
OnCalendar=Mon..Fri *-*-* 05:40:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now syntegra-demo-attendance.timer > /dev/null
docker image prune -f > /dev/null
echo "== ready: https://$SITE_HOSTNAME/app/"
