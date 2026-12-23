#!/bin/sh
set -eu

DB="${BLISS_DB:-/data/bliss.json}"
ROOT="${LIBRARY_ROOT:-/music}"
RESCAN_INTERVAL="${RESCAN_INTERVAL:-1800}"

mkdir -p "$(dirname "$DB")"

# Background analysis loop: first run right away, then incremental rescans.
(
  while true; do
    /usr/local/bin/bliss-scan --root "$ROOT" --db "$DB" || true
    sleep "$RESCAN_INTERVAL"
  done
) &

exec /usr/local/bin/server.py
