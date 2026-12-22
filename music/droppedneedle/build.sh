#!/bin/sh
set -eu

REF="v3.5.0"
BASE_DIR="$(pwd)"
PATCH="${BASE_DIR}/patches/opus-import.patch"
DOCKERFILE="${BASE_DIR}/Dockerfile.slim"
WORKDIR="$(mktemp -d /tmp/droppedneedle-build.XXXXXX)"
SWAPFILE="/tmp/droppedneedle-build.swap"
SLSKD_WAS_RUNNING=0
SWAP_ADDED=0

cleanup() {
  rm -rf "$WORKDIR"
  if [ "$SWAP_ADDED" -eq 1 ]; then
    swapoff "$SWAPFILE" 2>/dev/null || true
    rm -f "$SWAPFILE"
  fi
  if [ "$SLSKD_WAS_RUNNING" -eq 1 ]; then
    echo "Religando slskd..."
    podman start slskd >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

# 1. Para o slskd temporariamente para liberar ~150 MB de RAM
if podman ps --format '{{.Names}}' | grep -qx 'slskd'; then
  echo "Pausando slskd para liberar RAM durante o build..."
  podman stop slskd >/dev/null
  SLSKD_WAS_RUNNING=1
fi

# 2. Tenta criar swap temporário de 2 GB (se o kernel/LXC permitir)
if [ "$(id -u)" -eq 0 ] || command -v sudo >/dev/null 2>&1; then
  if [ "$(df -Pm /tmp | awk 'NR==2 {print $4}')" -gt 3072 ]; then
    echo "Tentando ativar swap temporário de 2 GB em ${SWAPFILE}..."
    (dd if=/dev/zero of="$SWAPFILE" bs=1M count=2048 status=none \
      && chmod 600 "$SWAPFILE" \
      && mkswap "$SWAPFILE" >/dev/null \
      && (swapon "$SWAPFILE" 2>/dev/null || sudo swapon "$SWAPFILE" 2>/dev/null)) && SWAP_ADDED=1 || {
        rm -f "$SWAPFILE"
        echo "Aviso: LXC não permitiu swapfile extra; seguindo com o swap atual."
      }
  fi
fi

# 3. Limite de CPU (80%) e Cargo com 1 job
TOTAL_CPUS="$(nproc 2>/dev/null || echo 1)"
CPU_PERIOD=100000
CPU_QUOTA="$(awk -v c="$TOTAL_CPUS" -v p="$CPU_PERIOD" 'BEGIN { printf "%d", c * 0.80 * p }')"
CARGO_JOBS=1

echo "Limites: CPU=${CPU_QUOTA}/${CPU_PERIOD} (80%) | CARGO_BUILD_JOBS=${CARGO_JOBS}"

# 4. Shallow fetch da tag v3.5.0
mkdir -p "$WORKDIR"
cd "$WORKDIR"
git init -q
git remote add origin https://github.com/DroppedNeedle/DroppedNeedle.git
git fetch --depth 1 origin "$REF"
git checkout -q FETCH_HEAD
git apply "$PATCH"

# 5. Build enxuto com baixa prioridade (sem --memory rígido)
nice -n 15 ionice -c 3 podman build \
  --isolation chroot \
  --network host \
  --cpu-period="$CPU_PERIOD" \
  --cpu-quota="$CPU_QUOTA" \
  --build-arg CARGO_PROFILE=release \
  --build-arg CARGO_BUILD_JOBS="$CARGO_JOBS" \
  -f "$DOCKERFILE" \
  -t localhost/droppedneedle:3.5.0-opus .