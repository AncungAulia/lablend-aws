#!/usr/bin/env bash
# Availability monitor for failure/recovery tests (T9, T10, T11).
# Sends one request per second and prints time, HTTP status, serving instance and latency.
# Press Ctrl+C to stop and print a summary.
#
#   bash tests/watch.sh http://<alb-dns-name>                 # GET /loans
#   bash tests/watch.sh http://<alb-dns-name> /equipment      # another path
#   bash tests/watch.sh http://<alb-dns-name> /loans | tee evidence/T09-watch.log

set -u
API="${1:?Usage: $0 <base-url> [path]}"
API="${API%/}"
PATH_TO_CHECK="${2:-/loans}"
OK=0
BAD=0
declare -A SEEN=()

summary() {
  echo
  echo "Summary for $API$PATH_TO_CHECK"
  echo "  2xx responses      $OK"
  echo "  other or no reply  $BAD"
  echo "  instances seen     ${!SEEN[*]}"
  exit 0
}
trap summary INT TERM

echo "Watching $API$PATH_TO_CHECK every second (Ctrl+C to stop)"
printf '%-10s %-6s %-22s %s\n' "time" "code" "served by" "latency"
while true; do
  headers=$(mktemp)
  result=$(curl -s -o /dev/null -D "$headers" --max-time 5 -w '%{http_code} %{time_total}' "$API$PATH_TO_CHECK")
  code="${result%% *}"
  latency="${result##* }"
  served=$(grep -i '^x-served-by:' "$headers" | tr -d '\r' | cut -d' ' -f2)
  rm -f "$headers"
  [[ -n "$served" ]] && SEEN["$served"]=1
  if [[ "$code" == 2* ]]; then OK=$((OK + 1)); mark=""; else BAD=$((BAD + 1)); mark="  <-- not OK"; fi
  [[ "$code" == "000" ]] && code="none"
  printf '%-10s %-6s %-22s %ss%s\n' "$(date +%H:%M:%S)" "$code" "${served:--}" "$latency" "$mark"
  sleep 1
done
