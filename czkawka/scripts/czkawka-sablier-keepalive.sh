#!/usr/bin/env bash
# ==============================================================================
# czkawka-sablier-keepalive.sh
# Protecao anti-hibernacao para o Czkawka Web (Proxmox CT 140 - share).
#
# Evita que o Sablier pare o container `czkawka` durante um scan demorado de
# duplicados/videos parecidos ou enquanto uma sessao WebSocket (:5800) estiver
# ativa no navegador.
#
# Regras:
#   1. Se o container `czkawka` estiver parado, sai imediatamente (NUNCA acorda).
#   2. Se detectar sessao ativa na porta :5800 OU CPU > 10% (scan/hash em curso),
#      renova a sessao do Sablier via /api/strategies/poke por +30m.
#   3. Sem aba aberta e sem scan ativo, nao faz nada -> Sablier hiberna apos 30m.
# ==============================================================================
set -euo pipefail

CONTAINER="${CZKAWKA_CONTAINER:-czkawka}"
SABLIER_URL="${SABLIER_URL:-http://127.0.0.1:10000}"
SABLIER_GROUP="${SABLIER_GROUP:-czkawka}"
SESSION_DURATION="${SESSION_DURATION:-30m}"
CPU_THRESHOLD="${CZKAWKA_CPU_THRESHOLD:-10}"

# 1. Nunca acordar container que ja esta hibernando
running="$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null || echo false)"
if [ "$running" != "true" ]; then
  exit 0
fi

reasons=()

# 2. Sinal 1: conexao WebSocket/HTTP ativa na porta 5800 (aba aberta no navegador)
if command -v ss >/dev/null 2>&1; then
  active_clients="$(ss -tnH state established '( sport = :5800 )' 2>/dev/null \
    | awk '{print $5}' \
    | grep -Ev '^(127\.|\[::1\]|::ffff:127\.)' || true)"
  if [ -n "$active_clients" ]; then
    reasons+=("sessao-web-5800")
  fi
fi

# 3. Sinal 2: uso de CPU acima do ocioso (hashing / comparacao de arquivos/videos)
cpu_raw="$(docker stats --no-stream --format '{{.CPUPerc}}' "$CONTAINER" 2>/dev/null | tr -d '%' || echo 0)"
if awk -v cpu="${cpu_raw:-0}" -v thr="$CPU_THRESHOLD" 'BEGIN { exit !(cpu + 0 > thr + 0) }'; then
  reasons+=("cpu:${cpu_raw}%")
fi

if [ "${#reasons[@]}" -gt 0 ]; then
  reason_str="$(IFS=';'; echo "${reasons[*]}")"
  if curl -fsS --max-time 5 \
    "${SABLIER_URL}/api/strategies/poke?group=${SABLIER_GROUP}&session_duration=${SESSION_DURATION}" >/dev/null; then
    echo "[czkawka-keepalive] Sessao Sablier renovada (+${SESSION_DURATION}) — motivos: ${reason_str}"
  else
    echo "[czkawka-keepalive] AVISO: falha ao renovar sessao no Sablier (${SABLIER_URL}) — motivos: ${reason_str}" >&2
    exit 1
  fi
fi
