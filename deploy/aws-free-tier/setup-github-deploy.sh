#!/bin/bash
# One-time set-up so that every green CI run on the test server's branch updates the server
# (README, "Deploy from CI"). Run once with the AWS CLI signed in to the project (CloudShell works):
#
#   bash setup-github-deploy.sh
#
# It creates (or reuses) GitHub's OIDC identity provider in the account and a role that only this
# repository's CI, on this branch, can assume. The role may only: list buckets and upload the
# source bundle to the test server's bucket, find the test server, and run syntegra-update on it
# through Session Manager. No access key is created or stored anywhere. Safe to run again.
set -euo pipefail

# GitHub puts the exact owner/repo name (case-sensitive) in the token's sub claim.
REPO=${REPO:-ASTEMMIA/ASTEMMIA-syntegra-education-os}
BRANCH=${BRANCH:-feat/private-providers-portal}
# GitHub may also send the owner's and repository's permanent ID numbers in the sub claim
# (repo:OWNER@OWNER_ID/NAME@REPO_ID:...). The role trusts both forms, for this repository only.
OWNER_ID=${OWNER_ID:-359313415}
REPO_ID=${REPO_ID:-1466964693}
REGION=${REGION:-eu-north-1}
NAME=${NAME:-syntegra-test}
ROLE=${ROLE:-$NAME-github-deploy}

account=$(aws sts get-caller-identity --query Account --output text)
provider="arn:aws:iam::$account:oidc-provider/token.actions.githubusercontent.com"

if ! aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$provider" >/dev/null 2>&1; then
  echo "== creating GitHub's OIDC identity provider"
  aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
    --client-id-list sts.amazonaws.com >/dev/null
fi

trust=$(cat <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
 "Principal":{"Federated":"$provider"},"Action":"sts:AssumeRoleWithWebIdentity",
 "Condition":{"StringEquals":{"token.actions.githubusercontent.com:aud":"sts.amazonaws.com",
  "token.actions.githubusercontent.com:sub":["repo:$REPO:ref:refs/heads/$BRANCH",
   "repo:${REPO%%/*}@$OWNER_ID/${REPO#*/}@$REPO_ID:ref:refs/heads/$BRANCH"]}}}]}
EOF
)
policy=$(cat <<EOF
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":"s3:ListAllMyBuckets","Resource":"*"},
 {"Effect":"Allow","Action":"s3:PutObject","Resource":"arn:aws:s3:::$NAME-source-*/source/syntegra.tar.gz"},
 {"Effect":"Allow","Action":"ec2:DescribeInstances","Resource":"*"},
 {"Effect":"Allow","Action":"ssm:SendCommand",
  "Resource":"arn:aws:ec2:$REGION:$account:instance/*",
  "Condition":{"StringEquals":{"ssm:resourceTag/Name":"$NAME-server"}}},
 {"Effect":"Allow","Action":"ssm:SendCommand",
  "Resource":"arn:aws:ssm:$REGION::document/AWS-RunShellScript"},
 {"Effect":"Allow","Action":"ssm:GetCommandInvocation","Resource":"*"}]}
EOF
)

if aws iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  echo "== updating the role $ROLE"
  aws iam update-assume-role-policy --role-name "$ROLE" --policy-document "$trust"
else
  echo "== creating the role $ROLE"
  aws iam create-role --role-name "$ROLE" --assume-role-policy-document "$trust" \
    --description "GitHub CI ($REPO, $BRANCH) updates the Syntegra test server" >/dev/null
fi
aws iam put-role-policy --role-name "$ROLE" --policy-name update-test-server --policy-document "$policy"

arn="arn:aws:iam::$account:role/$ROLE"
cat <<EOF

== done. One last step, in GitHub (it is not a secret: it names the role, it grants nothing):
   https://github.com/$REPO/settings/variables/actions
   New repository variable:  AWS_DEPLOY_ROLE_ARN  =  $arn

From then on, every push to $BRANCH whose CI is green updates the server (job "deploy-test-server").
EOF
