#!/usr/bin/env bash
# Remove everything LabLend created. Run in AWS CloudShell:
#
#   bash scripts/cleanup.sh          # asks for confirmation
#   bash scripts/cleanup.sh --yes    # no prompt
#
# Then press "End Lab" in AWS Academy.

set -euo pipefail
# Git Bash on Windows rewrites "/lablend/..." into a Windows path; harmless elsewhere.
export MSYS_NO_PATHCONV=1
REGION="${AWS_REGION:-us-east-1}"
STACK="${STACK:-lablend}"
PARAM_NAME="/lablend/db-password"

if [[ "${1:-}" != "--yes" ]]; then
  read -r -p "Delete stack '$STACK' (ALB, EC2, RDS and its data) and parameter $PARAM_NAME? Type yes: " answer
  [[ "$answer" == "yes" ]] || { echo "Cancelled."; exit 1; }
fi

echo "==> Deleting stack $STACK (RDS takes several minutes)"
aws cloudformation delete-stack --region "$REGION" --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --region "$REGION" --stack-name "$STACK"
echo "Stack deleted."

echo "==> Deleting SSM parameter $PARAM_NAME"
aws ssm delete-parameter --region "$REGION" --name "$PARAM_NAME" 2>/dev/null && echo "Deleted." || echo "Not found, skipped."

echo "==> Resources still tagged Project=lablend"
left=$(aws resourcegroupstaggingapi get-resources --region "$REGION" \
  --tag-filters Key=Project,Values=lablend --query "ResourceTagMappingList[].ResourceARN" --output text || true)
if [[ -z "$left" ]]; then
  echo "None. Cleanup complete. Now press End Lab in AWS Academy."
else
  echo "$left" | tr '\t' '\n'
  echo "Some entries can linger in the tagging index for a few minutes after deletion; check them in the console."
fi
