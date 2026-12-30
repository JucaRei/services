# ==============================================================================
# Caddy Custom Build com Plugins CrowdSec Bouncer + Sablier (Scale-to-Zero)
# Suporta build nativo (ARM64 no harden) e cross-compile rapido em x86_64:
#   podman/docker build --platform linux/arm64 -t caddy:custom-crowdsec .
# ==============================================================================
FROM --platform=$BUILDPLATFORM caddy:2.11.9-builder-alpine AS builder

ARG TARGETOS=linux
ARG TARGETARCH=arm64

RUN GOOS=${TARGETOS} GOARCH=${TARGETARCH} CGO_ENABLED=0 \
    xcaddy build \
    --with github.com/hslatman/caddy-crowdsec-bouncer \
    --with github.com/sablierapp/sablier-caddy-plugin@v1.0.2

FROM caddy:2.11.9-alpine

COPY --from=builder /usr/bin/caddy /usr/bin/caddy

