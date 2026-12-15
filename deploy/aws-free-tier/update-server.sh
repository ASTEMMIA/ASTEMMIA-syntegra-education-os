#!/bin/bash
# Updates the test server to the newest commit of the branch, in one go, without Terraform:
#   1. finds (or clones) the repository and pulls the branch;
#   2. packs it (bundle.sh) and uploads it to the server's source bucket;
#   3. tells the server to run syntegra-update, and waits until it has finished.
#
#   bash update-server.sh
#
# Needs git and the AWS CLI signed in to the project (it works in AWS CloudShell). Settings can be
# changed with environment variables, e.g. BRANCH=main bash update-server.sh
set -euo pipefail

BRANCH=${BRANCH:-feat/private-providers-portal}
REGION=${REGION:-eu-north-1}
NAME=${NAME:-syntegra-test}
REPO_URL=${REPO_URL:-https://github.com/astemmia/astemmia-syntegra-education-os.git}
REPO_DIR=${REPO_DIR:-}
WAIT_MINUTES=${WAIT_MINUTES:-40}

say() { printf '\n== %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed"
command -v aws >/dev/null || die "the AWS CLI is not installed"
aws sts get-caller-identity --query Account --output text >/dev/null 2>&1 ||
  die "the AWS CLI is not signed in (run: aws configure, or use AWS CloudShell)"

# --- 1. The repository at the newest commit ---------------------------------------------------
if [ -z "$REPO_DIR" ]; then
  found=$(find "$HOME" -type f -name bundle.sh -path "*deploy/aws-free-tier/*" 2>/dev/null | head -1 || true)
  if [ -n "$found" ]; then
    REPO_DIR=$(cd "$(dirname "$found")/../.." && pwd)
  else
    REPO_DIR="$HOME/ASTEMMIA-syntegra-education-os"
  fi
fi
if [ ! -d "$REPO_DIR/.git" ]; then
  say "cloning the repository into $REPO_DIR"
  git clone -b "$BRANCH" "$REPO_URL" "$REPO_DIR"
fi
say "getting the newest $BRANCH in $REPO_DIR"
cd "$REPO_DIR"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  die "$REPO_DIR has local changes; commit or remove them first (git status shows them)"
fi
git fetch origin "$BRANCH"
git checkout "$BRANCH"
git merge --ff-only "origin/$BRANCH"
echo "commit: $(git log --oneline -1)"

# --- 2. Pack and upload -----------------------------------------------------------------------
say "packing the code"
bash deploy/aws-free-tier/bundle.sh
BUNDLE="$REPO_DIR/deploy/aws-free-tier/.build/syntegra.tar.gz"

buckets=$(aws s3api list-buckets --query "Buckets[?starts_with(Name, '$NAME-source-')].Name" --output text)
count=$(wc -w <<<"$buckets")
[ "$count" -eq 1 ] || die "expected one bucket named $NAME-source-..., found $count: $buckets"
say "uploading to s3://$buckets/source/syntegra.tar.gz"
aws s3 cp "$BUNDLE" "s3://$buckets/source/syntegra.tar.gz" --region "$REGION" --only-show-errors

# --- 3. The server installs it ----------------------------------------------------------------
INSTANCE=$(aws ec2 describe-instances --region "$REGION" \
  --filters "Name=tag:Name,Values=$NAME-server" "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].InstanceId" --output text)
[ "$(wc -w <<<"$INSTANCE")" -eq 1 ] || die "expected one running server named $NAME-server, found: '$INSTANCE'"
say "telling server $INSTANCE to update (it rebuilds the app: about 10 to 20 minutes)"
CMD=$(aws ssm send-command --region "$REGION" --instance-ids "$INSTANCE" \
  --document-name AWS-RunShellScript --parameters commands=/usr/local/sbin/syntegra-update \
  --timeout-seconds 600 --query Command.CommandId --output text)
echo "command: $CMD"

deadline=$(( $(date +%s) + WAIT_MINUTES * 60 ))
status=Pending
while :; do
  sleep 30
  status=$(aws ssm get-command-invocation --region "$REGION" --instance-id "$INSTANCE" \
    --command-id "$CMD" --query Status --output text 2>/dev/null || echo Pending)
  case "$status" in
    Pending|InProgress|Delayed) printf '.';;
    *) break;;
  esac
  [ "$(date +%s)" -lt "$deadline" ] || { status=StillRunning; break; }
done
echo
aws ssm get-command-invocation --region "$REGION" --instance-id "$INSTANCE" --command-id "$CMD" \
  --query StandardOutputContent --output text 2>/dev/null | tail -15 || true

case "$status" in
  Success)
    say "done: open https://app.engageducation.com/app/ and sign in again"
    ;;
  StillRunning)
    say "the server is still working after $WAIT_MINUTES minutes; check again later with:"
    echo "aws ssm get-command-invocation --region $REGION --instance-id $INSTANCE --command-id $CMD --query Status"
    ;;
  *)
    aws ssm get-command-invocation --region "$REGION" --instance-id "$INSTANCE" --command-id "$CMD" \
      --query StandardErrorContent --output text 2>/dev/null | tail -20 || true
    die "the update ended with status $status (the full log is /var/log/syntegra-setup.log on the server)"
    ;;
esac
