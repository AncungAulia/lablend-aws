#!/usr/bin/env bash
# LabLend end-to-end API test (T1). Prints PASS/FAIL per step; exits 1 if any step fails.
#
#   bash tests/test_api.sh http://<alb-dns-name>        # on AWS
#   bash tests/test_api.sh http://localhost:8082         # local docker compose
#
# Only needs bash, curl, grep and sed. The data it creates is deleted at the end.

set -u
API="${1:?Usage: $0 <base-url>}"
API="${API%/}"
PASS=0
FAIL=0
BODY=""
CODE=""

# check "<name>" <expected-code> <curl args...>
check() {
  local name="$1" expected="$2"; shift 2
  local out served
  out=$(curl -s -D /tmp/lablend_headers.$$ -w $'\n%{http_code}' --max-time 15 "$@")
  CODE="${out##*$'\n'}"
  BODY="${out%$'\n'*}"
  served=$(grep -i '^x-served-by:' /tmp/lablend_headers.$$ 2>/dev/null | tr -d '\r' | cut -d' ' -f2)
  if [[ "$CODE" == "$expected" ]]; then
    PASS=$((PASS + 1)); printf '  PASS  %-58s %s  [%s]\n' "$name" "$CODE" "${served:--}"
  else
    FAIL=$((FAIL + 1)); printf '  FAIL  %-58s got %s, expected %s\n' "$name" "$CODE" "$expected"
    printf '        body %s\n' "${BODY:0:300}"
  fi
}

# assert_contains "<name>" "<text>"   (checks the last response body)
assert_contains() {
  if [[ "$BODY" == *"$2"* ]]; then
    PASS=$((PASS + 1)); printf '  PASS  %-58s\n' "$1"
  else
    FAIL=$((FAIL + 1)); printf '  FAIL  %-58s body lacks %s\n' "$1" "$2"
    printf '        body %s\n' "${BODY:0:300}"
  fi
}

# json_field <field>   (first string value of that field in the last body)
json_field() {
  printf '%s' "$BODY" | grep -o "\"$1\": *\"[^\"]*\"" | head -1 | sed 's/.*"\([^"]*\)"$/\1/'
}

JSON=(-H "Content-Type: application/json")
NONE="00000000-0000-0000-0000-000000000000"
STAMP=$(date +%s)

echo "LabLend API test against $API"
echo

echo "1. Health"
check "GET /loans/health" 200 "$API/loans/health"
check "GET /equipment/health" 200 "$API/equipment/health"

echo; echo "2. Equipment CRUD and validation"
check "POST /equipment (create)" 201 -X POST "$API/equipment" "${JSON[@]}" \
  -d "{\"name\":\"Proyektor Uji $STAMP\",\"category\":\"Proyektor\"}"
EQ_ID=$(json_field equipmentId)
assert_contains "new equipment is AVAILABLE" '"status":"AVAILABLE"'
check "POST /equipment without category -> 400" 400 -X POST "$API/equipment" "${JSON[@]}" -d '{"name":"X"}'
check "POST /equipment invalid JSON -> 400" 400 -X POST "$API/equipment" "${JSON[@]}" -d '{oops'
check "GET /equipment (list)" 200 "$API/equipment"
check "GET /equipment/{id}" 200 "$API/equipment/$EQ_ID"
check "GET /equipment/{unknown} -> 404" 404 "$API/equipment/$NONE"
check "PUT /equipment/{id} status LOST -> 400" 400 -X PUT "$API/equipment/$EQ_ID" "${JSON[@]}" -d '{"status":"LOST"}'

echo; echo "3. Loan flow (loan-service calls equipment-service)"
check "POST /loans (create)" 201 -X POST "$API/loans" "${JSON[@]}" \
  -d "{\"equipmentId\":\"$EQ_ID\",\"borrowerName\":\"Mahasiswa Uji\",\"borrowerId\":\"535054\",\"dueDate\":\"2099-12-31\"}"
LOAN_ID=$(json_field loanId)
assert_contains "loan copies equipmentName" "Proyektor Uji $STAMP"
check "equipment is now BORROWED" 200 "$API/equipment/$EQ_ID"
assert_contains "equipment status BORROWED" '"status":"BORROWED"'
check "POST /loans same equipment again -> 409" 409 -X POST "$API/loans" "${JSON[@]}" \
  -d "{\"equipmentId\":\"$EQ_ID\",\"borrowerName\":\"Ani\",\"borrowerId\":\"2\",\"dueDate\":\"2099-12-31\"}"
check "DELETE borrowed equipment -> 409" 409 -X DELETE "$API/equipment/$EQ_ID"
check "POST /loans unknown equipment -> 404" 404 -X POST "$API/loans" "${JSON[@]}" \
  -d "{\"equipmentId\":\"$NONE\",\"borrowerName\":\"Ani\",\"borrowerId\":\"2\",\"dueDate\":\"2099-12-31\"}"
check "POST /loans bad dueDate -> 400" 400 -X POST "$API/loans" "${JSON[@]}" \
  -d "{\"equipmentId\":\"$EQ_ID\",\"borrowerName\":\"Ani\",\"borrowerId\":\"2\",\"dueDate\":\"31-12-2099\"}"
check "POST /loans missing fields -> 400" 400 -X POST "$API/loans" "${JSON[@]}" -d '{"borrowerName":"Ani"}'
check "GET /loans (list)" 200 "$API/loans"
check "GET /loans/{id}" 200 "$API/loans/$LOAN_ID"
check "GET /loans/{unknown} -> 404" 404 "$API/loans/$NONE"
check "PUT /loans/{id} status RETURNED" 200 -X PUT "$API/loans/$LOAN_ID" "${JSON[@]}" \
  -d '{"status":"RETURNED","notes":"Dikembalikan dalam kondisi baik"}'
assert_contains "loan status RETURNED" '"status":"RETURNED"'
check "equipment is AVAILABLE again" 200 "$API/equipment/$EQ_ID"
assert_contains "equipment status AVAILABLE" '"status":"AVAILABLE"'
check "PUT returned loan back to BORROWED -> 409" 409 -X PUT "$API/loans/$LOAN_ID" "${JSON[@]}" -d '{"status":"BORROWED"}'

echo; echo "4. Input safety"
EVIL="Laptop'); DROP TABLE equipment; --"
check "POST /equipment with SQL injection text" 201 -X POST "$API/equipment" "${JSON[@]}" \
  -d "{\"name\":\"$EVIL\",\"category\":\"Laptop\"}"
EVIL_ID=$(json_field equipmentId)
check "equipment table still readable" 200 "$API/equipment/$EVIL_ID"
assert_contains "text stored literally" "DROP TABLE equipment"
BIG=$(printf 'x%.0s' $(seq 1 20000))
check "POST /equipment 20 KB body -> 413" 413 -X POST "$API/equipment" "${JSON[@]}" \
  -d "{\"name\":\"$BIG\",\"category\":\"Laptop\"}"

echo; echo "5. Clean up test data"
check "DELETE /loans/{id}" 200 -X DELETE "$API/loans/$LOAN_ID"
check "GET deleted loan -> 404" 404 "$API/loans/$LOAN_ID"
check "DELETE /equipment/{id}" 200 -X DELETE "$API/equipment/$EQ_ID"
check "DELETE /equipment/{sql-injection item}" 200 -X DELETE "$API/equipment/$EVIL_ID"

rm -f /tmp/lablend_headers.$$
echo
echo "Result: $PASS passed, $FAIL failed"
[[ $FAIL -eq 0 ]]
