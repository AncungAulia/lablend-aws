#!/usr/bin/env bash
# Deploy LabLend with CloudFormation. Run in AWS CloudShell (us-east-1) inside the cloned repo:
#
#   git clone https://github.com/AncungAulia/lablend-aws.git && cd lablend-aws
#   bash scripts/deploy.sh
#   ALERT_EMAIL=you@example.com bash scripts/deploy.sh      # optional alarm e-mail
#
# Takes about 15 minutes (most of it is RDS). Safe to run again: it updates the stack.

set -euo pipefail
# Git Bash on Windows rewrites "/lablend/..." into a Windows path; harmless elsewhere.
export MSYS_NO_PATHCONV=1
REGION="${AWS_REGION:-us-east-1}"
STACK="${STACK:-lablend}"
PARAM_NAME="/lablend/db-password"
REPO_URL="${REPO_URL:-https://github.com/AncungAulia/lablend-aws.git}"
BRANCH="${BRANCH:-master}"
ALERT_EMAIL="${ALERT_EMAIL:-}"
ENCRYPT_STORAGE="${ENCRYPT_STORAGE:-true}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEMPLATE="$ROOT/infra/lablend.yaml"
if command -v cygpath >/dev/null 2>&1; then TEMPLATE=$(cygpath -m "$TEMPLATE"); fi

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
  --template-file "$TEMPLATE" \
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

step "Waiting until every instance passes the health checks of all three target groups"
TG_ARNS=$(aws elbv2 describe-target-groups --region "$REGION" \
  --names lablend-loan-tg lablend-equipment-tg lablend-web-tg --query "TargetGroups[].TargetGroupArn" --output text)
for i in $(seq 1 60); do
  states=""
  for arn in $TG_ARNS; do
    states+=" $(aws elbv2 describe-target-health --region "$REGION" --target-group-arn "$arn" \
      --query "TargetHealthDescriptions[].TargetHealth.State" --output text)"
  done
  healthy=$(tr " \t" "\n\n" <<<"$states" | grep -cx healthy || true)
  total=$(wc -w <<<"$states")
  if [[ "$total" -ge 6 && "$healthy" -eq "$total" ]]; then
    echo "All $total targets healthy after about $((i * 15)) seconds."
    echo
    echo "LabLend is up:  $APP_URL"
    echo "Next:           bash tests/test_api.sh $APP_URL"
    exit 0
  fi
  echo "  [$((i * 15))s] $healthy of $total targets healthy, waiting..."
  sleep 15
done
echo "Not healthy after 15 minutes. Check: EC2 > Target groups, and /var/log/lablend-bootstrap.log via Session Manager."
exit 1
