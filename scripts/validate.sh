#!/usr/bin/env bash
# Combined pre-deploy validation: schema + data integrity.
# Exits non-zero if either check fails.
#
# Usage: bash scripts/validate.sh [--strict] [--db-url postgresql://...]
#
# DATABASE_URL env var is used when --db-url is not passed.
# Default DB: postgresql://finos:finos@localhost:5432/finos

set -euo pipefail

STRICT=""
DB_URL="${DATABASE_URL:-postgresql://finos:finos@localhost:5432/finos}"

for arg in "$@"; do
  case "$arg" in
    --strict) STRICT="--strict" ;;
    --db-url=*) DB_URL="${arg#--db-url=}" ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$SCRIPT_DIR")"

echo "============================================================"
echo " FinOS Pre-Deploy Validation"
echo "============================================================"

SCHEMA_FAIL=0
DATA_FAIL=0
DEDUP_FAIL=0

echo ""
echo "┌─────────────────────────────────────────────────────────┐"
echo "│  1/3  Schema Validation                                  │"
echo "└─────────────────────────────────────────────────────────┘"
python "$SCRIPT_DIR/validate_schema.py" --db-url "$DB_URL" || SCHEMA_FAIL=$?

echo ""
echo "┌─────────────────────────────────────────────────────────┐"
echo "│  2/3  Data Integrity Validation                          │"
echo "└─────────────────────────────────────────────────────────┘"
python "$SCRIPT_DIR/validate_data.py" --db-url "$DB_URL" $STRICT || DATA_FAIL=$?

echo ""
echo "┌─────────────────────────────────────────────────────────┐"
echo "│  3/3  Statement Deduplication Check                      │"
echo "└─────────────────────────────────────────────────────────┘"
python "$SCRIPT_DIR/dedup_statements.py" --db-url "$DB_URL" || DEDUP_FAIL=$?

echo ""
echo "============================================================"
if [[ $SCHEMA_FAIL -ne 0 || $DATA_FAIL -ne 0 || $DEDUP_FAIL -ne 0 ]]; then
  echo " VALIDATION FAILED — do NOT deploy"
  echo "   Schema: $([ $SCHEMA_FAIL -eq 0 ] && echo PASS || echo FAIL)"
  echo "   Data:   $([ $DATA_FAIL -eq 0 ] && echo PASS || echo FAIL)"
  echo "   Dedup:  $([ $DEDUP_FAIL -eq 0 ] && echo PASS || echo 'FAIL — run: make dedup-fix')"
  echo "============================================================"
  exit 1
else
  echo " VALIDATION PASSED — safe to deploy"
  echo "============================================================"
  exit 0
fi
