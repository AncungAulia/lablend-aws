#!/usr/bin/env bash
# LabLend security checks (T5 network, T6 configuration). Run from AWS CloudShell
# (outside the VPC, like any internet client) after scripts/deploy.sh:
#
#   bash tests/security_check.sh            # stack name defaults to "lablend"
#   bash tests/security_check.sh lablend | tee evidence/T05-T06-security.log
#
# Needs: aws cli, curl, git. Every check prints PASS or FAIL.

set -u
# Git Bash on Windows rewrites "/lablend/..." into a Windows path; harmless elsewhere.
export MSYS_NO_PATHCONV=1
STACK="${1:-lablend}"
REGION="${AWS_REGION:-us-east-1}"
PARAM_NAME="/lablend/db-password"
PASS=0
FAIL=0

ok()   { PASS=$((PASS + 1)); printf '  PASS  %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf '  FAIL  %s\n' "$1"; }
info() { printf '        %s\n' "$1"; }

output() {
  aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

# reachable <host> <port>  -> exit 0 if a TCP connection opens within 5 s
reachable() { timeout 5 bash -c "</dev/tcp/$1/$2" 2>/dev/null; }

APP_URL=$(output AppUrl)
DB_ENDPOINT=$(output DbEndpoint)
ASG=$(output AsgName)
LT_ID=$(output LaunchTemplateId)
if [[ -z "$APP_URL" || "$APP_URL" == "None" ]]; then
  echo "Stack $STACK not found or not complete in $REGION"; exit 1
fi

echo "LabLend security check, stack $STACK ($REGION)"
echo

echo "1. Public entry point is only the load balancer"
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$APP_URL/loans/health")
[[ "$code" == 200 ]] && ok "ALB answers $APP_URL/loans/health with 200" || bad "ALB health returned $code"

IPS=$(aws ec2 describe-instances --region "$REGION" \
  --filters "Name=tag:aws:autoscaling:groupName,Values=$ASG" "Name=instance-state-name,Values=running" \
  --query "Reservations[].Instances[].PublicIpAddress" --output text)
for ip in $IPS; do
  for port in 22 8080 8081 8082; do
    if reachable "$ip" "$port"; then bad "EC2 $ip port $port is reachable from the internet"
    else ok "EC2 $ip port $port blocked from the internet"; fi
  done
done

if reachable "$DB_ENDPOINT" 5432; then bad "RDS $DB_ENDPOINT:5432 is reachable from the internet"
else ok "RDS $DB_ENDPOINT:5432 not reachable from the internet"; fi

echo; echo "2. Security group rules"
SGS=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters "Name=tag:aws:cloudformation:stack-name,Values=$STACK" \
  --query "SecurityGroups[].GroupId" --output text)
for sg in $SGS; do
  name=$(aws ec2 describe-security-groups --region "$REGION" --group-ids "$sg" --query "SecurityGroups[0].GroupName" --output text)
  info "$name ($sg) inbound"
  aws ec2 describe-security-groups --region "$REGION" --group-ids "$sg" \
    --query "SecurityGroups[0].IpPermissions[].[IpProtocol, FromPort, ToPort, join(',', IpRanges[].CidrIp), join(',', UserIdGroupPairs[].GroupId)]" \
    --output text | while read -r line; do info "  $line"; done
  open=$(aws ec2 describe-security-groups --region "$REGION" --group-ids "$sg" \
    --query "SecurityGroups[0].IpPermissions[?contains(IpRanges[].CidrIp, '0.0.0.0/0')].FromPort" --output text)
  if [[ -z "$open" ]]; then ok "$name has no rule open to 0.0.0.0/0"
  elif [[ "$open" == "80" ]]; then ok "$name opens only port 80 to 0.0.0.0/0 (load balancer)"
  else bad "$name opens port(s) $open to 0.0.0.0/0"; fi
done

echo; echo "3. Database configuration"
DB_ID="${DB_ENDPOINT%%.*}"
read -r public encrypted <<<"$(aws rds describe-db-instances --region "$REGION" --db-instance-identifier "$DB_ID" \
  --query "DBInstances[0].[PubliclyAccessible, StorageEncrypted]" --output text)"
[[ "$public" == "False" ]] && ok "RDS PubliclyAccessible = false" || bad "RDS PubliclyAccessible = $public"
[[ "$encrypted" == "True" ]] && ok "RDS StorageEncrypted = true" || bad "RDS StorageEncrypted = $encrypted"

ptype=$(aws ssm describe-parameters --region "$REGION" \
  --parameter-filters "Key=Name,Values=$PARAM_NAME" --query "Parameters[0].Type" --output text)
[[ "$ptype" == "SecureString" ]] && ok "DB password stored as SSM SecureString ($PARAM_NAME)" || bad "SSM parameter type is $ptype"

echo; echo "4. Instance configuration"
tokens=$(aws ec2 describe-launch-template-versions --region "$REGION" --launch-template-id "$LT_ID" \
  --versions '$Latest' --query "LaunchTemplateVersions[0].LaunchTemplateData.MetadataOptions.HttpTokens" --output text)
[[ "$tokens" == "required" ]] && ok "IMDSv2 required (HttpTokens = required)" || bad "HttpTokens = $tokens"
keys=$(aws ec2 describe-launch-template-versions --region "$REGION" --launch-template-id "$LT_ID" \
  --versions '$Latest' --query "LaunchTemplateVersions[0].LaunchTemplateData.KeyName" --output text)
[[ "$keys" == "None" || -z "$keys" ]] && ok "No SSH key pair on instances (admin access via SSM Session Manager)" || bad "Key pair $keys attached"
profile=$(aws ec2 describe-launch-template-versions --region "$REGION" --launch-template-id "$LT_ID" \
  --versions '$Latest' --query "LaunchTemplateVersions[0].LaunchTemplateData.IamInstanceProfile.Name" --output text)
[[ "$profile" == "LabInstanceProfile" ]] && ok "Instances use IAM role via LabInstanceProfile (no access keys)" || bad "Instance profile is $profile"

echo; echo "5. Secrets in the repository"
REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
pattern='AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|aws_secret_access_key|aws_session_token|BEGIN (RSA |OPENSSH |EC )?PRIVATE KEY'
if ! cd "$REPO_DIR" || ! git rev-parse --git-dir >/dev/null 2>&1; then
  bad "Could not open the git repository at $REPO_DIR"
else
  # git grep exits 1 when nothing matches; any other status is an error.
  hits=$(git grep -nIE "$pattern" -- . ':!tests/security_check.sh'); status=$?
  if [[ $status -eq 1 ]]; then ok "No AWS keys, session tokens or private keys in tracked files ($(git ls-files | wc -l) files)"
  elif [[ $status -eq 0 ]]; then bad "Possible secrets found"; printf '%s\n' "$hits" | sed 's/^/        /'
  else bad "git grep failed (status $status)"; fi
  hits=$(git log -p --all -- . ':!tests/security_check.sh' | grep -cE "$pattern")
  [[ "$hits" == 0 ]] && ok "No AWS keys or private keys anywhere in git history ($(git rev-list --all --count) commits)" \
    || bad "$hits suspicious line(s) in git history"
fi

echo
echo "Result: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
