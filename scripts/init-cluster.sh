#!/bin/bash
# Initialise the CockroachDB cluster exactly once and load schema + seed. No silent failures.
set -euo pipefail
CRDB=/cockroach/cockroach
HOST=roach1:26257

echo "[init] initialising cluster via $HOST"
for i in $(seq 1 60); do
  if out=$($CRDB init --insecure --host="$HOST" 2>&1); then
    echo "[init] cluster initialised"; break
  elif echo "$out" | grep -qi "already been initialized"; then
    echo "[init] cluster was already initialised (ok)"; break
  fi
  echo "[init] roach1 not ready yet (attempt $i/60): $(echo "$out" | tail -1)"
  [ "$i" -eq 60 ] && { echo "[init] FAILED: $out" >&2; exit 1; }
  sleep 2
done

echo "[init] waiting for SQL layer on all three nodes"
for node in roach1 roach2 roach3; do
  for i in $(seq 1 60); do
    $CRDB sql --insecure --host="$node:26257" -e "SELECT 1" >/dev/null 2>&1 && break
    [ "$i" -eq 60 ] && { echo "[init] FAILED: $node never accepted SQL" >&2; exit 1; }
    sleep 2
  done
  echo "[init] $node accepts SQL"
done

sql() { $CRDB sql --insecure --host="$HOST" "$@"; }
sql -e "CREATE DATABASE IF NOT EXISTS bank; CREATE DATABASE IF NOT EXISTS bank_test;"
sql --database=bank      -f /db/schema.sql
sql --database=bank      -f /db/seed.sql
sql --database=bank_test -f /db/schema.sql     # empty DB used by pytest (name must end in _test)
echo "[init] done: $(sql --database=bank --format=tsv -e 'SELECT count(*) FROM customers' | tail -1) customers in bank"
