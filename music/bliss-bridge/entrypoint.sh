#!/bin/sh
# server.py owns the scan loop (first scan at boot, then every RESCAN_INTERVAL
# seconds or on SIGHUP) — this entrypoint only prepares the data dir.
set -eu
mkdir -p "$(dirname "${BLISS_DB:-/data/bliss.json}")"
exec /usr/local/bin/server.py
