#!/usr/bin/env bash
# Roll new application code onto the running stack without downtime. Run in AWS CloudShell
# after pushing to GitHub:
#
#   bash scripts/rolling-update.sh
#
# Each instance builds the images from Git at boot, so new code means new instances.
# The sandbox denies autoscaling:StartInstanceRefresh, so this replaces the instances one at
# a time itself: the Auto Scaling group drains the old instance from the load balancer,
# launches a replacement, and the next instance is replaced only once every target is healthy.

set -euo pipefail
# Git Bash on Windows rewrites "/..." arguments into Windows paths; harmless elsewhere.
export MSYS_NO_PATHCONV=1
REGION="${AWS_REGION:-us-east-1}"
ASG="${ASG:-lablend-asg}"
TG_NAMES=(lablend-loan-tg lablend-equipment-tg lablend-web-tg)

TG_ARNS=$(aws elbv2 describe-target-groups --region "$REGION" --names "${TG_NAMES[@]}" \
  --query "TargetGroups[].TargetGroupArn" --output text)
WANT=$(aws autoscaling describe-auto-scaling-groups --region "$REGION" --auto-scaling-group-names "$ASG" \
  --query "AutoScalingGroups[0].DesiredCapacity" --output text)

# healthy_ids: instance ids that are healthy in every target group
healthy_ids() {
  local all=""
  for arn in $TG_ARNS; do
    all+=" $(aws elbv2 describe-target-health --region "$REGION" --target-group-arn "$arn" \
      --query "TargetHealthDescriptions[?TargetHealth.State=='healthy'].Target.Id" --output text)"
  done
  tr ' \t' '\n\n' <<<"$all" | grep '^i-' | sort | uniq -c | awk -v n="${#TG_NAMES[@]}" '$1 == n {print $2}'
}

OLD=$(aws autoscaling describe-auto-scaling-groups --region "$REGION" --auto-scaling-group-names "$ASG" \
  --query "AutoScalingGroups[0].Instances[].InstanceId" --output text)
echo "Replacing $(wc -w <<<"$OLD") instance(s) one at a time: $OLD"

for old in $OLD; do
  echo
  echo "$(date -u +%H:%M:%S) UTC replacing $old"
  aws autoscaling terminate-instance-in-auto-scaling-group --region "$REGION" \
    --instance-id "$old" --no-should-decrement-desired-capacity --query "Activity.Description" --output text
  for _ in $(seq 1 60); do
    sleep 15
    ids=$(healthy_ids)
    count=$(grep -c . <<<"$ids" || true)
    if [[ "$count" -ge "$WANT" ]] && ! grep -q "$old" <<<"$ids"; then
      echo "$(date -u +%H:%M:%S) UTC healthy again: $(tr '\n' ' ' <<<"$ids")"
      continue 2
    fi
    echo "  waiting, healthy in all target groups: $count of $WANT"
  done
  echo "Replacement for $old did not become healthy in 15 minutes; stopping here."; exit 1
done
echo
echo "Done. Every instance now runs the code from the latest boot."
