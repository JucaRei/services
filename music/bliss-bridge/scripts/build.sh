#!/bin/sh
# Build bliss-bridge artifacts on the desktop (x86_64) — never on the TV Box.
# Outputs: dist/bliss-scan (aarch64 ELF) and dist/bliss.ndp (Navidrome plugin).
set -eu

BASE=$(cd "$(dirname "$0")/.." && pwd)
DIST="${DIST:-$BASE/dist}"
CARGO_HOME_DIR="${CARGO_HOME_DIR:-/tmp/opencode/bliss-cargo}"
RUSTUP_HOME_DIR="${RUSTUP_HOME_DIR:-/tmp/opencode/bliss-rustup}"
GO_MOD_CACHE="${GO_MOD_CACHE:-/tmp/opencode/go-mod-cache}"
mkdir -p "$DIST" "$CARGO_HOME_DIR" "$RUSTUP_HOME_DIR" "$GO_MOD_CACHE"

echo "==> [0/3] unit tests (server.py)"
python3 "$BASE/tests/test_server.py"

echo "==> [1/3] cross-compiling bliss-scan (aarch64-unknown-linux-gnu.2.28)"
podman run --rm --network host \
  -v "$BASE/analyzer":/src -w /src \
  -v "$CARGO_HOME_DIR":/usr/local/cargo \
  -v "$RUSTUP_HOME_DIR":/usr/local/rustup \
  -v "$DIST":/out \
  -e CARGO_HOME=/usr/local/cargo -e RUSTUP_HOME=/usr/local/rustup \
  -e PATH=/usr/local/cargo/bin:$PATH \
  docker.io/library/debian:bookworm-slim sh -c '
    set -eu
    apt-get update -qq
    apt-get install -y -qq build-essential pkg-config python3 python3-pip ca-certificates >/dev/null 2>&1
    pip3 install --break-system-packages -q cargo-zigbuild ziglang 2>&1 | tail -1 || true
    [ -x /usr/local/cargo/bin/cargo ] || curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal >/dev/null 2>&1
    rustup target add aarch64-unknown-linux-gnu >/dev/null 2>&1 || true
    rustup component add clippy >/dev/null 2>&1 || true
    cargo clippy --release 2>&1 | grep -E "^(warning|error)" | head -8 || true
    cargo zigbuild --target aarch64-unknown-linux-gnu.2.28 --release 2>&1 | tail -3
    cp target/aarch64-unknown-linux-gnu/release/bliss-scan /out/bliss-scan
    rm -rf target
  '
ls -lh "$DIST/bliss-scan"

echo "==> [2/3] building Navidrome plugin with TinyGo"
WORK=$(mktemp -d /tmp/opencode/bliss-plugin.XXXXXX)
trap 'rm -rf "$WORK"' EXIT
cp -a "$BASE/plugin/." "$WORK/"
chmod -R a+rwX "$WORK"
podman run --rm --network host \
  -v "$WORK":/src -w /src \
  -e GOFLAGS=-mod=mod \
  -v "$GO_MOD_CACHE":/root/go \
  docker.io/tinygo/tinygo:0.40.1 sh -c '
    set -eu
    tinygo build -o bliss.wasm -target=wasip1 -scheduler=none -buildmode=c-shared . 2>&1 | tail -10
    ls -lh bliss.wasm
  '
python3 - "$WORK" "$DIST/bliss.ndp" <<'PY'
import sys, zipfile, os
work, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    z.write(os.path.join(work, "manifest.json"), "manifest.json")
    z.write(os.path.join(work, "bliss.wasm"), "plugin.wasm")
PY
ls -lh "$DIST/bliss.ndp"
echo "OK: $DIST/bliss-scan, $DIST/bliss.ndp"