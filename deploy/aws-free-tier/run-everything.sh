#!/bin/bash
# Everything the owner runs, in one go (AWS CloudShell works). Safe to run again at any time:
#   1. gets the newest code of the branch;
#   2. the one-time set-up so that green CI runs update the server by themselves
#      (setup-github-deploy.sh: GitHub's OIDC provider and a narrow role; no keys are created);
#   3. sets the GitHub variable AWS_DEPLOY_ROLE_ARN if the GitHub CLI is signed in here,
#      otherwise says exactly what to paste where;
#   4. updates the test server now (update-server.sh) and waits until it has finished.
#
#   bash run-everything.sh
#
# Nothing here asks for a password or a key: the AWS CLI must already be signed in to the project.
set -euo pipefail

BRANCH=${BRANCH:-feat/private-providers-portal}
# The exact case GitHub uses: its OIDC claim is case-sensitive, and the role trusts it as written.
REPO=${REPO:-ASTEMMIA/ASTEMMIA-syntegra-education-os}
REPO_URL=${REPO_URL:-https://github.com/$REPO.git}
NAME=${NAME:-syntegra-test}
ROLE=${ROLE:-$NAME-github-deploy}

say() { printf '\n==== %s\n' "$*"; }
die() { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is not installed"
command -v aws >/dev/null || die "the AWS CLI is not installed"
aws sts get-caller-identity --query Account --output text >/dev/null 2>&1 ||
  die "the AWS CLI is not signed in (run: aws configure, or use AWS CloudShell)"

# --- 1. The newest code -----------------------------------------------------------------------
REPO_DIR=${REPO_DIR:-}
if [ -z "$REPO_DIR" ]; then
  here=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." 2>/dev/null && pwd || true)
  if [ -n "$here" ] && [ -d "$here/.git" ]; then
    REPO_DIR=$here
  else
    REPO_DIR="$HOME/ASTEMMIA-syntegra-education-os"
  fi
fi
if [ ! -d "$REPO_DIR/.git" ]; then
  say "1/4 cloning the repository into $REPO_DIR"
  git clone -b "$BRANCH" "$REPO_URL" "$REPO_DIR"
fi
say "1/4 getting the newest $BRANCH"
cd "$REPO_DIR"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  die "$REPO_DIR has local changes; commit or remove them first (git status shows them)"
fi
git fetch origin "$BRANCH"
git checkout -q "$BRANCH"
git merge --ff-only -q "origin/$BRANCH"
echo "commit: $(git log --oneline -1)"

# --- 2. Deploys from CI (one-time, repeatable) ------------------------------------------------
say "2/4 setting up deploys from CI"
REPO="$REPO" BRANCH="$BRANCH" NAME="$NAME" ROLE="$ROLE" \
  bash deploy/aws-free-tier/setup-github-deploy.sh | grep -v "^$" | sed -n '1,/== done/p'
account=$(aws sts get-caller-identity --query Account --output text)
arn="arn:aws:iam::$account:role/$ROLE"

# --- 3. The GitHub variable -------------------------------------------------------------------
say "3/4 the GitHub variable AWS_DEPLOY_ROLE_ARN"
variable_done=no
if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
  if gh variable set AWS_DEPLOY_ROLE_ARN --repo "$REPO" --body "$arn" >/dev/null 2>&1; then
    echo "set AWS_DEPLOY_ROLE_ARN = $arn"
    variable_done=yes
  fi
fi
if [ "$variable_done" = no ]; then
  cat <<EOF
Not set from here (the GitHub CLI is not signed in, which is normal in CloudShell).
Do this once in the browser; it is not a secret, it only names the role:
  open   https://github.com/$REPO/settings/variables/actions
  click  "New repository variable"
  Name:  AWS_DEPLOY_ROLE_ARN
  Value: $arn
EOF
fi

# --- 4. Update the server now -----------------------------------------------------------------
say "4/4 updating the test server now"
REPO_DIR="$REPO_DIR" BRANCH="$BRANCH" NAME="$NAME" bash deploy/aws-free-tier/update-server.sh

say "all done"
if [ "$variable_done" = no ]; then
  echo "Remember step 3 (the GitHub variable); after that, green CI runs update the server by themselves."
else
  echo "From now on, every green CI run on $BRANCH updates the server by itself."
fi
