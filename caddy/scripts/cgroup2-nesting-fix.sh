#!/bin/sh
# =============================================================================
# Corrige delegacao cgroup v2 em Alpine/LXC com OpenRC (harden)
# =============================================================================
# Sintoma: ao recriar container com mem_limit, Docker/runc falha com
#   "cannot enter cgroupv2 /sys/fs/cgroup/docker with domain controllers --
#    it is in threaded mode"
# Causa: o OpenRC deixa PID 1/servicos no cgroup raiz; ao habilitar os
# controladores "threaded" (cpuset/cpu/pids) com processos no raiz, o kernel
# marca o raiz como "domain threaded" e passa a rejeitar memory/io.
# Correcao (mesmo principio do hack/dind do Docker): esvaziar o cgroup raiz
# movendo os processos para /init e so entao delegar todos os controladores.
# =============================================================================
set -eu

CG="/sys/fs/cgroup"
[ -f "$CG/cgroup.controllers" ] || exit 0

TYPE="$(cat "$CG/cgroup.type" 2>/dev/null || echo domain)"

# Se ha um /docker threaded populado (estado pos-boot ja quebrado), nao mexer
# para nao perturbar containers em execucao; o caso de boot ainda nao tem /docker.
if [ "$TYPE" = "domain threaded" ] && [ -d "$CG/docker" ]; then
    exit 0
fi

if [ "$TYPE" = "domain threaded" ]; then
    # Remove os controladores threaded do raiz para permitir reverter a domain
    echo "-cpuset -cpu -pids" > "$CG/cgroup.subtree_control" 2>/dev/null || true
fi

# /init precisa existir como cgroup domain (criar com o raiz ja em domain)
[ -d "$CG/init" ] || mkdir -p "$CG/init" 2>/dev/null || true

# Captura a lista antes de mover: o proprio shell pode ser movido junto
PIDS="$(cat "$CG/cgroup.procs" 2>/dev/null || true)"
for pid in $PIDS; do
    echo "$pid" > "$CG/init/cgroup.procs" 2>/dev/null || true
done

# Agora que o raiz esta vazio, habilita todos os controladores disponiveis
for ctrl in $(cat "$CG/cgroup.controllers" 2>/dev/null || true); do
    echo "+$ctrl" > "$CG/cgroup.subtree_control" 2>/dev/null || true
done
