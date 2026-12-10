#!/usr/bin/env bash
# Run a shell command on LabLend instances through SSM Run Command (no SSH needed).
# Used for the persistence and failure tests. Run in AWS CloudShell.
#
#   bash scripts/run-on-instances.sh 'docker ps'                       # all instances
#   INSTANCE=i-0abc123 bash scripts/run-on-instances.sh 'docker kill loan-service'
#
#   Examples
#     T3  restart every container      'docker restart equipment-service loan-service web'
#     T8  crash one container          'kill -9 $(docker inspect -f {{.State.Pid}} loan-service); sleep 5; docker ps'
#         (docker kill/stop count as a manual stop, so the restart policy would not apply)
#     T11 stop equipment-service       'docker stop equipment-service'
#         bring it back                'docker start equipment-service'

set -euo pipefail
# Git Bash on Windows rewrites "/lablend/..." into a Windows path; harmless elsewhere.
export MSYS_NO_PATHCONV=1
REGION="${AWS_REGION:-us-east-1}"
STACK="${STACK:-lablend}"
COMMAND="${1:?Usage: $0 '<shell command>'}"

if [[ -n "${INSTANCE:-}" ]]; then
  TARGETS="Key=InstanceIds,Values=$INSTANCE"
else
  ASG=$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='AsgName'].OutputValue" --output text)
  TARGETS="Key=tag:aws:autoscaling:groupName,Values=$ASG"
fi

PARAMS=$(python3 -c 'import json,sys; print(json.dumps({"commands": [sys.argv[1]]}))' "$COMMAND")
CMD_ID=$(aws ssm send-command --region "$REGION" --document-name AWS-RunShellScript \
  --targets "$TARGETS" --parameters "$PARAMS" --comment "lablend: ${COMMAND:0:90}" \
  --query Command.CommandId --output text)
echo "Command $CMD_ID sent: $COMMAND"

# Wait until every invocation has finished.
for _ in $(seq 1 60); do
  sleep 2
  pending=$(aws ssm list-command-invocations --region "$REGION" --command-id "$CMD_ID" \
    --query "length(CommandInvocations[?Status=='Pending' || Status=='InProgress' || Status=='Delayed'])" --output text)
  total=$(aws ssm list-command-invocations --region "$REGION" --command-id "$CMD_ID" \
    --query "length(CommandInvocations)" --output text)
  [[ "$total" != 0 && "$pending" == 0 ]] && break
done

for iid in $(aws ssm list-command-invocations --region "$REGION" --command-id "$CMD_ID" \
    --query "CommandInvocations[].InstanceId" --output text); do
  echo
  echo "----- $iid"
  aws ssm get-command-invocation --region "$REGION" --command-id "$CMD_ID" --instance-id "$iid" \
    --query "[Status, StandardOutputContent, StandardErrorContent]" --output text
done
