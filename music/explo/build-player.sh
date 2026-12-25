#!/bin/sh
set -eu

# Build da imagem ARM64 do Explo v1.2.0 com o patch Opus, para a LXC `player`
# (Transpeed, aarch64). Roda no desktop: o frontend (node) e o binário Go
# (cross-compile arm64) são gerados em containers x86 no desktop e a imagem
# final só troca o binário sobre a runtime oficial arm64 pinada por digest.
# Nada é compilado na TV Box/LXC player.
#
# Uso: ./build-player.sh [--save]
#   --save  gera também $BUILD_DIR/explo-1.2.0-opus-arm64.tar para scp/podman load.
# Requer git, podman e rede no desktop.

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
BUILD_DIR="${BUILD_DIR:-$HOME/explo-player-build}"
UPSTREAM_REPO="${UPSTREAM_REPO:-https://github.com/LumePart/Explo.git}"
UPSTREAM_TAG="${UPSTREAM_TAG:-v1.2.0}"
UPSTREAM_COMMIT="${UPSTREAM_COMMIT:-51449865c526c88f05b246b4d2447efc204854d2}"
PATCH="$ROOT/patches/opus-migration.patch"
VERSION="${VERSION:-${UPSTREAM_TAG}-opus}"
# Manifest arm64 da release v1.2.0 (imagem multiarch oficial; pinada por digest).
BASE_IMAGE="${BASE_IMAGE:-ghcr.io/lumepart/explo:v1.2.0@sha256:59d16de0f5d34b463ea4e4a440c9524967fbfdfc6af18b84855c1d998a2bd79d}"
IMAGE="${IMAGE:-localhost/explo:${VERSION}-arm64}"

mkdir -p "$BUILD_DIR"
rm -rf "$BUILD_DIR/src"
git clone --quiet --no-checkout "$UPSTREAM_REPO" "$BUILD_DIR/src"
git -C "$BUILD_DIR/src" checkout --quiet "$UPSTREAM_COMMIT"
git -C "$BUILD_DIR/src" apply --check "$PATCH"
git -C "$BUILD_DIR/src" apply "$PATCH"

# Frontend (x86 no desktop; saída estática embutida no binário Go).
podman run --rm --network host \
  -v "$BUILD_DIR/src:/src" -w /src/src/web/frontend \
  docker.io/library/node:20-alpine \
  sh -c "npm ci --no-audit --no-fund && VITE_VERSION='$VERSION' npm run build"

# Binário Go cross-compilado para linux/arm64 (CGO desligado).
podman run --rm --network host \
  -v "$BUILD_DIR/src:/src" -w /src \
  -e CGO_ENABLED=0 -e GOOS=linux -e GOARCH=arm64 \
  docker.io/library/golang:1.25-alpine \
  sh -c "go build -ldflags '-X explo/src/config.Version=$VERSION' -o /src/explo-arm64 ./src/main/"

install -m 755 "$BUILD_DIR/src/explo-arm64" "$BUILD_DIR/explo-arm64"

cat > "$BUILD_DIR/Dockerfile.player" <<EOF
FROM $BASE_IMAGE
COPY explo-arm64 /opt/explo/explo
EOF

podman build --platform linux/arm64 \
  -t "$IMAGE" \
  -f "$BUILD_DIR/Dockerfile.player" \
  "$BUILD_DIR"

if [ "${1:-}" = "--save" ]; then
  podman save -o "$BUILD_DIR/explo-${VERSION}-arm64.tar" "$IMAGE"
  echo "Imagem salva em $BUILD_DIR/explo-${VERSION}-arm64.tar"
fi
