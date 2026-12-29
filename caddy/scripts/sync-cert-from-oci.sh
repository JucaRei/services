#!/bin/sh
# =============================================================================
# Sincroniza o certificado wildcard *.jucalab.duckdns.org da OCI para o harden
# =============================================================================
# A OCI (ubuntu@155.181.176.184) renova o certificado via Certbot DNS-01
# (dns-duckdns). Este script apenas copia fullchain/privkey (seguindo os
# symlinks de live/), compara SHA-256 e, somente se mudou, instala e recarrega
# o Caddy de forma graciosa (validate + reload). Nunca imprime a chave privada.
#
# Agendamento: crontab do root no harden (semanal, domingo 04:20).
# Execução manual: /home/juca/workspace/services/caddy/scripts/sync-cert-from-oci.sh
# =============================================================================
set -eu

OCI_USER="${OCI_USER:-ubuntu}"
OCI_HOST="${OCI_HOST:-155.181.176.184}"
OCI_CERT_DIR="${OCI_CERT_DIR:-/opt/services/oracle-gateway/certbot/conf/live/jucalab.duckdns.org}"
SSH_KEY="${SSH_KEY:-/root/.ssh/id_ed25519_caddy_cert_sync}"
DEST_DIR="${DEST_DIR:-/home/juca/workspace/services/caddy/certs/jucalab}"
CADDY_CONTAINER="${CADDY_CONTAINER:-caddy-proxy}"
CADDYFILE="${CADDYFILE:-/etc/caddy/Caddyfile}"

log() {
    printf '%s [cert-sync] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

umask 077
TMP_DIR="$(mktemp -d /tmp/caddy-cert-sync.XXXXXX)"
BACKUP_DIR="$(mktemp -d /tmp/caddy-cert-backup.XXXXXX)"
trap 'rm -rf "$TMP_DIR" "$BACKUP_DIR"' EXIT INT TERM

fetch_remote() {
    ssh -i "$SSH_KEY" \
        -o BatchMode=yes \
        -o StrictHostKeyChecking=yes \
        -o ConnectTimeout=15 \
        "$OCI_USER@$OCI_HOST" \
        "cat '$OCI_CERT_DIR/$1'"
}

if [ ! -r "$SSH_KEY" ]; then
    log "ERRO: chave SSH nao encontrada ou sem leitura: $SSH_KEY"
    exit 1
fi

fetch_remote fullchain.pem > "$TMP_DIR/fullchain.pem"
fetch_remote privkey.pem > "$TMP_DIR/privkey.pem"

# Sanidade minima antes de substituir qualquer arquivo em produção
if [ ! -s "$TMP_DIR/fullchain.pem" ] || ! grep -q '^-----BEGIN CERTIFICATE-----' "$TMP_DIR/fullchain.pem"; then
    log "ERRO: fullchain.pem remoto invalido ou vazio"
    exit 1
fi
if [ ! -s "$TMP_DIR/privkey.pem" ] || ! grep -q '^-----BEGIN .*PRIVATE KEY-----' "$TMP_DIR/privkey.pem"; then
    log "ERRO: privkey.pem remoto invalido ou vazio"
    exit 1
fi

NEW_FC_SHA="$(sha256sum "$TMP_DIR/fullchain.pem" | awk '{print $1}')"
NEW_KEY_SHA="$(sha256sum "$TMP_DIR/privkey.pem" | awk '{print $1}')"

if [ -f "$DEST_DIR/fullchain.pem" ] && [ -f "$DEST_DIR/privkey.pem" ]; then
    OLD_FC_SHA="$(sha256sum "$DEST_DIR/fullchain.pem" | awk '{print $1}')"
    OLD_KEY_SHA="$(sha256sum "$DEST_DIR/privkey.pem" | awk '{print $1}')"
    if [ "$NEW_FC_SHA" = "$OLD_FC_SHA" ] && [ "$NEW_KEY_SHA" = "$OLD_KEY_SHA" ]; then
        log "certificado sem alteracoes; reload desnecessario"
        exit 0
    fi
fi

install -d -m 755 "$DEST_DIR"
if [ -f "$DEST_DIR/fullchain.pem" ]; then
    cp -p "$DEST_DIR/fullchain.pem" "$BACKUP_DIR/fullchain.pem"
fi
if [ -f "$DEST_DIR/privkey.pem" ]; then
    cp -p "$DEST_DIR/privkey.pem" "$BACKUP_DIR/privkey.pem"
fi

restore_previous() {
    if [ -f "$BACKUP_DIR/fullchain.pem" ]; then
        cp -p "$BACKUP_DIR/fullchain.pem" "$DEST_DIR/fullchain.pem"
    else
        rm -f "$DEST_DIR/fullchain.pem"
    fi
    if [ -f "$BACKUP_DIR/privkey.pem" ]; then
        cp -p "$BACKUP_DIR/privkey.pem" "$DEST_DIR/privkey.pem"
    else
        rm -f "$DEST_DIR/privkey.pem"
    fi
}

# Instalação atômica no mesmo diretório (rename)
cp "$TMP_DIR/fullchain.pem" "$DEST_DIR/.fullchain.pem.new"
cp "$TMP_DIR/privkey.pem" "$DEST_DIR/.privkey.pem.new"
chmod 644 "$DEST_DIR/.fullchain.pem.new"
chmod 600 "$DEST_DIR/.privkey.pem.new"
mv -f "$DEST_DIR/.fullchain.pem.new" "$DEST_DIR/fullchain.pem"
mv -f "$DEST_DIR/.privkey.pem.new" "$DEST_DIR/privkey.pem"

if ! docker inspect "$CADDY_CONTAINER" >/dev/null 2>&1; then
    log "container $CADDY_CONTAINER inexistente; certificado instalado para o proximo start"
    exit 0
fi

RUNNING="$(docker inspect -f '{{.State.Running}}' "$CADDY_CONTAINER" 2>/dev/null || true)"
if [ "$RUNNING" != "true" ]; then
    log "container $CADDY_CONTAINER parado; certificado instalado para o proximo start"
    exit 0
fi

if ! docker exec "$CADDY_CONTAINER" caddy validate --config "$CADDYFILE" >/dev/null 2>&1; then
    log "ERRO: caddy validate falhou com o novo certificado; restaurando versao anterior"
    restore_previous
    exit 1
fi

if ! docker exec "$CADDY_CONTAINER" caddy reload --config "$CADDYFILE" >/dev/null 2>&1; then
    log "ERRO: caddy reload falhou; restaurando versao anterior"
    restore_previous
    docker exec "$CADDY_CONTAINER" caddy reload --config "$CADDYFILE" >/dev/null 2>&1 || true
    exit 1
fi

log "certificado atualizado e Caddy recarregado (fullchain sha256=$(printf %s "$NEW_FC_SHA" | cut -c1-12), privkey sha256=$(printf %s "$NEW_KEY_SHA" | cut -c1-12))"
