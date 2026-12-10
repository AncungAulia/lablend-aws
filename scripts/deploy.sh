#!/usr/bin/env bash
# Deploy LabLend with CloudFormation. Run in AWS CloudShell (us-east-1) inside the cloned repo:
#
#   git clone https://github.com/AncungAulia/lablend-aws.git && cd lablend-aws
#   bash scripts/deploy.sh
#   ALERT_EMAIL=you@example.com bash scripts/deploy.sh      # optional alarm e-mail
#
# Takes about 15 minutes (most of it is RDS). Safe to run again: it updates the stack.

set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
STACK="${STACK:-lablend}"
PARAM_NAME="/lablend/db-password"
REPO_URL="${REPO_URL:-https://github.com/AncungAulia/lablend-aws.git}"
BRANCH="${BRANCH:-master}"
ALERT_EMAIL="${ALERT_EMAIL:-}"
ENCRYPT_STORAGE="${ENCRYPT_STORAGE:-true}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

step() { printf '\n==> %s\n' "$1"; }

step "Checking AWS credentials"
aws sts get-caller-identity --query Arn --output text

step "Database password in SSM Parameter Store ($PARAM_NAME)"
if aws ssm get-parameter --region "$REGION" --name "$PARAM_NAME" >/dev/null 2>&1; then
  echo "Already exists, keeping it."
else
  # 32 hex characters: strong, and free of characters RDS rejects (/ @ " and space).
  aws ssm put-parameter --region "$REGION" --name "$PARAM_NAME" --type SecureString \
    --value "$(openssl rand -hex 16)" --description "LabLend RDS master password" >/dev/null
  echo "Created a random password (SecureString). It is never printed."
fi

step "Picking the current default PostgreSQL 16 version"
DB_VERSION=$(aws rds describe-db-engine-versions --region "$REGION" --engine postgres \
  --engine-version 16 --default-only --query "DBEngineVersions[0].EngineVersion" --output text 2>/dev/null || true)
if [[ -z "$DB_VERSION" || "$DB_VERSION" == "None" ]]; then DB_VERSION="16.15"; fi
echo "PostgreSQL $DB_VERSION"

step "Deploying stack $STACK (about 15 minutes)"
aws cloudformation deploy --region "$REGION" \
  --stack-name "$STACK" \
  --template-file "$ROOT/infra/lablend.yaml" \
  --parameter-overrides \
    "RepoUrl=$REPO_URL" "RepoBranch=$BRANCH" "AlertEmail=$ALERT_EMAIL" \
    "DbEngineVersion=$DB_VERSION" "EncryptStorage=$ENCRYPT_STORAGE" \
  --tags Project=lablend \
  --no-fail-on-empty-changeset

step "Stack outputs"
aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[].[OutputKey,OutputValue]" --output table
APP_URL=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='AppUrl'].OutputValue" --output text)

step "Waiting for the instances to build the containers and pass health checks"
for i in $(seq 1 60); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$APP_URL/loans/health" || true)
  if [[ "$code" == 200 ]]; then
    echo "Healthy after about $((i * 15)) seconds."
    echo
    echo "LabLend is up:  $APP_URL"
    echo "Next:           bash tests/test_api.sh $APP_URL"
    exit 0
  fi
  echo "  [$((i * 15))s] /loans/health -> ${code:-no reply}, waiting..."
  sleep 15
done
echo "Not healthy after 15 minutes. Check: EC2 > Target groups, and /var/log/lablend-bootstrap.log via Session Manager."
exit 1
