#!/usr/bin/env bash
# ==============================================================================
# tdarr-sablier-keepalive.sh
# Protecao anti-hibernacao para o Tdarr (Proxmox CT 139 - archvideo).
#
# Evita que o Sablier pare o container `tdarr` no meio de um transcode, scan,
# healthcheck ou sessao de no remoto (:8266) quando a aba da Web UI e fechada.
#
# Regras:
#   1. Se o container `tdarr` estiver parado, sai imediatamente (NUNCA acorda).
#   2. Se detectar atividade real (ffmpeg/HandBrake/ffprobe, cache ativo em
#      /mnt/hd320G/.tdarr-cache, no remoto conectado na :8266 ou CPU > 10%),
#      renova a sessao do Sablier via /api/strategies/poke por +30m.
#   3. Sem atividade, nao faz nada -> Sablier hiberna o container apos 30m.
# ==============================================================================
set -euo pipefail

CONTAINER="${TDARR_CONTAINER:-tdarr}"
SABLIER_URL="${SABLIER_URL:-http://127.0.0.1:10000}"
SABLIER_GROUP="${SABLIER_GROUP:-tdarr}"
SESSION_DURATION="${SESSION_DURATION:-30m}"
CACHE_DIR="${TDARR_CACHE_DIR:-/mnt/hd320G/.tdarr-cache}"
CPU_THRESHOLD="${TDARR_CPU_THRESHOLD:-10}"

# 1. Nunca acordar container que ja esta hibernando
running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null || echo false)"
if [ "$running" != "true" ]; then
  exit 0
fi

reasons=()

# 2. Sinal 1: processos ativos de encode / probe / mux dentro do container
active_procs="$(docker top "$CONTAINER" -eo comm 2>/dev/null | grep -E '^(ffmpeg|HandBrakeCLI|mkvpropedit|ccextractor|ffprobe|mediainfo|exiftool)$' || true)"
if [ -n "$active_procs" ]; then
  reasons+=("processos:$(printf '%s' "$active_procs" | sort -u | tr '\n' ',' | sed 's/,$//')")
fi

# 3. Sinal 2: arquivos temporarios ou modificacao recente (<10 min) no cache /temp
if [ -d "$CACHE_DIR" ]; then
  cache_activity="$(find "$CACHE_DIR" -mindepth 1 -maxdepth 4 \
    ! -path "$CACHE_DIR/unmappedNodeCache" \
    \( -type f -o -mmin -10 \) 2>/dev/null | head -n 1 || true)"
  if [ -n "$cache_activity" ]; then
    reasons+=("cache-ativo")
  fi
fi

# 4. Sinal 3: no remoto (ex.: notebook) conectado na API do Tdarr (:8266)
if command -v ss >/dev/null 2>&1; then
  remote_nodes="$(ss -tnH state established '( sport = :8266 )' 2>/dev/null \
    | awk '{print $5}' \
    | grep -Ev '^(127\.|\[::1\]|::ffff:127\.)' || true)"
  if [ -n "$remote_nodes" ]; then
    reasons+=("no-remoto-8266")
  fi
fi

# 5. Sinal 4: uso de CPU acima do patamar ocioso (scan/probing intenso)
cpu_raw="$(docker stats --no-stream --format '{{.CPUPerc}}' "$CONTAINER" 2>/dev/null | tr -d '%' || echo 0)"
if awk -v cpu="${cpu_raw:-0}" -v thr="$CPU_THRESHOLD" 'BEGIN { exit !(cpu + 0 > thr + 0) }'; then
  reasons+=("cpu:${cpu_raw}%")
fi

if [ "${#reasons[@]}" -gt 0 ]; then
  reason_str="$(IFS=';'; echo "${reasons[*]}")"
  if curl -fsS --max-time 5 \
    "${SABLIER_URL}/api/strategies/poke?group=${SABLIER_GROUP}&session_duration=${SESSION_DURATION}" >/dev/null; then
    echo "[tdarr-keepalive] Sessao Sablier renovada (+${SESSION_DURATION}) — motivos: ${reason_str}"
  else
    echo "[tdarr-keepalive] AVISO: falha ao renovar sessao no Sablier (${SABLIER_URL}) — motivos: ${reason_str}" >&2
    exit 1
  fi
fi
