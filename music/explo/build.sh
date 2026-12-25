#!/bin/sh
set -eu

# Build da imagem do Explo v1.2.0 com o patch Opus, no desktop.
# Uso: ./build.sh [--save]
#   --save  gera também $BUILD_DIR/explo-1.2.0-opus.tar para scp/podman load.
# Requer git, podman e rede no host de build (não compilar na LXC 230).

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
BUILD_DIR="${BUILD_DIR:-$HOME/explo-build}"
UPSTREAM_REPO="${UPSTREAM_REPO:-https://github.com/LumePart/Explo.git}"
UPSTREAM_TAG="${UPSTREAM_TAG:-v1.2.0}"
UPSTREAM_COMMIT="${UPSTREAM_COMMIT:-51449865c526c88f05b246b4d2447efc204854d2}"
PATCH="$ROOT/patches/opus-migration.patch"
IMAGE="${IMAGE:-localhost/explo:1.2.0-opus}"

mkdir -p "$BUILD_DIR"
rm -rf "$BUILD_DIR/src"
git clone --quiet --no-checkout "$UPSTREAM_REPO" "$BUILD_DIR/src"
git -C "$BUILD_DIR/src" checkout --quiet "$UPSTREAM_COMMIT"
git -C "$BUILD_DIR/src" apply --check "$PATCH"
git -C "$BUILD_DIR/src" apply "$PATCH"

podman build --network host \
  --build-arg VERSION="${UPSTREAM_TAG}-opus" \
  -t "$IMAGE" \
  -f "$BUILD_DIR/src/Dockerfile" \
  "$BUILD_DIR/src"

if [ "${1:-}" = "--save" ]; then
  podman save -o "$BUILD_DIR/explo-1.2.0-opus.tar" "$IMAGE"
  echo "Imagem salva em $BUILD_DIR/explo-1.2.0-opus.tar"
fi
