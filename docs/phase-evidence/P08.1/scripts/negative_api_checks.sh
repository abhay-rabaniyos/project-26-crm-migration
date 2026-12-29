#!/usr/bin/env bash
# P08.1 negative API parity checks against the local synthetic dev server.
set -u
BASE="http://127.0.0.1:8000/api/v1"
PROJECT="20000000-0000-4000-8000-000000000001"
SIM="ccdc35b6-11f2-4157-a25b-209dfade4dc7"
EXPORT="2e0a5dc8-b774-4443-aea2-efa0dc2002ac"
PKG="226f1a4c0ad87117862c0f8ebce58759778040b28537ad21815c7d6610081dbf"

check() {
  local label="$1" expected="$2" subject="$3" method="$4" url="$5" data="${6:-}"
  local out status body
  if [ -n "$data" ]; then
    out=$(curl -s -m 10 -w "\n%{http_code}" -X "$method" -H "X-Synthetic-User-Subject: $subject" -H "Content-Type: application/json" -d "$data" "$url")
  else
    out=$(curl -s -m 10 -w "\n%{http_code}" -X "$method" -H "X-Synthetic-User-Subject: $subject" "$url")
  fi
  status=$(printf '%s' "$out" | tail -n1)
  body=$(printf '%s' "$out" | sed '$d' | head -c 220)
  if [ "$status" = "$expected" ]; then verdict=PASS; else verdict=FAIL; fi
  echo "$verdict | $label | subject=$subject | expected=$expected got=$status | $body"
}

check "analyst export list denied" 403 dev.analyst.alpha GET "$BASE/projects/$PROJECT/simulations/$SIM/exports"
check "analyst export get denied" 403 dev.analyst.alpha GET "$BASE/projects/$PROJECT/simulations/$SIM/exports/$EXPORT"
check "analyst export create denied" 403 dev.analyst.alpha POST "$BASE/projects/$PROJECT/simulations/$SIM/exports" "{\"expected_package_sha256\":\"$PKG\"}"
check "analyst exclusion approval denied" 403 dev.analyst.alpha POST "$BASE/projects/$PROJECT/simulations/$SIM/exclusion-approvals" "{\"decision\":\"APPROVED\",\"reason\":\"x\",\"expected_package_sha256\":\"$PKG\",\"expected_exclusion_set_sha256\":\"$(printf '0%.0s' {1..64})\"}"
check "reviewer wrong package signoff rejected" 409 dev.reviewer.alpha POST "$BASE/projects/$PROJECT/simulations/$SIM/signoffs" "{\"decision\":\"APPROVED\",\"reason\":\"wrong digest\",\"expected_package_sha256\":\"$(printf '0%.0s' {1..64})\"}"
check "reviewer duplicate signoff rejected" 409 dev.reviewer.alpha POST "$BASE/projects/$PROJECT/simulations/$SIM/signoffs" "{\"decision\":\"APPROVED\",\"reason\":\"duplicate\",\"expected_package_sha256\":\"$PKG\"}"
check "absent execute route 404" 404 dev.reviewer.alpha POST "$BASE/projects/$PROJECT/simulations/$SIM/execute" "{}"
check "beta cross-tenant simulation denied" 404 dev.analyst.beta GET "$BASE/projects/$PROJECT/simulations/$SIM"
check "beta cross-tenant export denied" 404 dev.analyst.beta GET "$BASE/projects/$PROJECT/simulations/$SIM/exports/$EXPORT"
# Note: operator/admin identities are not seeded in the local dev database; they return 401 IDENTITY_NOT_FOUND.
check "unseeded operator identity rejected" 401 dev.operator.alpha POST "$BASE/projects/$PROJECT/simulations/$SIM/signoffs" "{\"decision\":\"APPROVED\",\"reason\":\"x\",\"expected_package_sha256\":\"$PKG\"}"
check "unseeded admin identity rejected" 401 dev.admin.unassigned.alpha GET "$BASE/projects/$PROJECT/simulations/$SIM/exports"
check "multi-tenant identity fails closed" 403 dev.multi.tenant GET "$BASE/projects/$PROJECT/simulations/$SIM/exports"
check "disabled membership denied" 403 dev.disabled.alpha GET "$BASE/projects/$PROJECT/simulations/$SIM"
check "reviewer export get allowed" 200 dev.reviewer.alpha GET "$BASE/projects/$PROJECT/simulations/$SIM/exports/$EXPORT"
