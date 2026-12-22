cat <<'EOF' > /home/juca/workspace/lab/services/music/droppedneedle/build.sh
#!/bin/sh
set -eu

REF="0ad5da8"
PATCH="$(pwd)/patches/opus-import.patch"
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

# 1. Baixa o código oficial e aplica o patch Opus
git clone https://github.com/DroppedNeedle/DroppedNeedle.git "$WORKDIR"
cd "$WORKDIR"
git checkout "$REF"
git apply "$PATCH"

# 2. Compila com baixa prioridade para não travar SSH/slskd
nice -n 15 ionice -c 3 podman build \
  --isolation chroot \
  --network host \
  --cpu-period="$CPU_PERIOD" \
  --cpu-quota="$CPU_QUOTA" \
  --memory="${MEM_LIMIT_MB}m" \
  --memory-swap="${MEM_SWAP_MB}m" \
  --build-arg CARGO_PROFILE=release \
  --build-arg CARGO_BUILD_JOBS="$CARGO_JOBS" \
  -t localhost/droppedneedle:3.5.0-opus .
EOF

chmod +x /home/juca/workspace/lab/services/music/droppedneedle/build.sh