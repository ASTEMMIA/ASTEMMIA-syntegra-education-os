#!/bin/bash
# Let your current address open the test server, when it has changed (mobile data, home
# broadband). Looks your address up, puts it in allowed_cidrs in terraform.tfvars, and applies
# only the HTTPS firewall rules: the server itself is not touched.
#
#   ./allow-my-ip.sh            add your address and keep the others
#   ./allow-my-ip.sh --only     your address only: drop the old ones (e.g. yesterday's)
#
# Needs: curl, python3, terraform, and the AWS credentials you deploy with.
set -euo pipefail
cd "$(dirname "$0")"
ONLY=false
[ "${1:-}" = "--only" ] && ONLY=true
[ -f terraform.tfvars ] || { echo "terraform.tfvars not found: copy example.tfvars first (README)" >&2; exit 1; }

IP=$(curl -fsS --max-time 10 https://checkip.amazonaws.com | tr -d '[:space:]')
if ! [[ $IP =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
  echo "could not read your address (got: '$IP')" >&2
  exit 1
fi
echo "your address: $IP"

cp terraform.tfvars terraform.tfvars.bak
status=0
python3 - "$IP" "$ONLY" <<'EOF' || status=$?
import re, sys
ip, only = sys.argv[1] + "/32", sys.argv[2] == "true"
text = open("terraform.tfvars").read()
match = re.search(r"^allowed_cidrs\s*=\s*\[(.*?)\]", text, re.S | re.M)
if match is None:
    sys.exit("allowed_cidrs is not in terraform.tfvars: add it (README, step 2)")
current = re.findall(r'"([^"]+)"', match.group(1))
wanted = [ip] if only else current + ([ip] if ip not in current else [])
if wanted == current:
    print("already allowed:", ", ".join(current))
    sys.exit(3)
line = "allowed_cidrs = [" + ", ".join(f'"{c}"' for c in wanted) + "]"
open("terraform.tfvars", "w").write(text[: match.start()] + line + text[match.end() :])
print("allowed now:", ", ".join(wanted))
EOF
if [ "$status" = 3 ]; then
  rm -f terraform.tfvars.bak
  echo "nothing to change"
  exit 0
fi
[ "$status" = 0 ] || exit "$status"

terraform apply -target='aws_vpc_security_group_ingress_rule.https'
echo "done: open $(terraform output -raw site_url 2>/dev/null || echo 'the site')"
echo "(previous settings kept in terraform.tfvars.bak)"
