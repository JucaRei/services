#!/bin/sh
set -eu

REF="0ad5da8"
BASE_DIR="$(pwd)"
PATCH="${BASE_DIR}/patches/opus-import.patch"
DOCKERFILE="${BASE_DIR}/Dockerfile.slim"
WORKDIR="$(mktemp -d /tmp/droppedneedle-build.XXXXXX)"
trap 'rm -rf "$WORKDIR"' EXIT

# --- Limites de recursos (80% CPU / 85% RAM) ---
TOTAL_CPUS="$(nproc 2>/dev/null || echo 1)"
TOTAL_MEM_KB="$(awk '/MemTotal/ {print $2}' /proc/meminfo)"

CPU_PERIOD=100000
CPU_QUOTA="$(awk -v c="$TOTAL_CPUS" -v p="$CPU_PERIOD" 'BEGIN { printf "%d", c * 0.80 * p }')"
MEM_LIMIT_MB="$(awk -v m="$TOTAL_MEM_KB" 'BEGIN { printf "%d", (m * 0.85) / 1024 }')"
MEM_SWAP_MB="$(awk -v m="$TOTAL_MEM_KB" 'BEGIN { printf "%d", (m * 1.50) / 1024 }')"
CARGO_JOBS="$(awk -v c="$TOTAL_CPUS" 'BEGIN { j = int(c * 0.80); if (j < 1) j = 1; print j }')"

echo "Limites: CPU=${CPU_QUOTA}/${CPU_PERIOD} (80%) | RAM=${MEM_LIMIT_MB}m (swap=${MEM_SWAP_MB}m) | CARGO_BUILD_JOBS=${CARGO_JOBS}"

# 1. Shallow fetch apenas do commit 0ad5da8 (mais rápido e leve)
mkdir -p "$WORKDIR"
cd "$WORKDIR"
git init -q
git remote add origin https://github.com/DroppedNeedle/DroppedNeedle.git
git fetch --depth 1 origin "$REF"
git checkout -q FETCH_HEAD
git apply "$PATCH"

# 2. Build usando o Dockerfile.slim com baixa prioridade
nice -n 15 ionice -c 3 podman build \
  --isolation chroot \
  --network host \
  --cpu-period="$CPU_PERIOD" \
  --cpu-quota="$CPU_QUOTA" \
  --memory="${MEM_LIMIT_MB}m" \
  --memory-swap="${MEM_SWAP_MB}m" \
  --build-arg CARGO_PROFILE=release \
  --build-arg CARGO_BUILD_JOBS="$CARGO_JOBS" \
  -f "$DOCKERFILE" \
  -t localhost/droppedneedle:3.5.0-opus .