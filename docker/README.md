# Docker daemon — rotação de logs e menos I/O no eMMC (NanoPi R3S / LXCs)

Este diretório guarda o template de `/etc/docker/daemon.json` usado nos LXCs Docker do NanoPi R3S (`dns01`, `dns02`, `unbound`, `harden`, `helper`, `monitor`, `rdesk`). O objetivo é limitar o tamanho dos logs `json-file` e evitar escrita contínua/desnecessária no eMMC (que já opera com desgaste e é a partição `/opt`).

## Sintoma / causa

- Containers criados antes de qualquer `log-opts` acumulavam logs `json-file` sem limite: o `unbound` chegou a **~1,8 GB** e o `dockhand` a **~41 MB**.
- Sem limite, cada consulta/evento grava no cartão eMMC continuamente, consumindo espaço em `/opt` e vida útil da flash.
- `docker compose restart`/HUP do `dockerd` **não** reaplica `log-opts` em containers já existentes; é preciso recriar (`up -d --force-recreate`) ou declarar `logging:` no compose.

## Correção aplicada (Dez/2026)

Template em `docker/daemon.json`:

```json
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  }
}
```

Aplicado em `dns01`, `dns02`, `unbound`, `harden`, `helper` e `rdesk` (no `rdesk`, também removido o `storage-driver: vfs`, migrando para `overlayfs`). O `monitor` mantém o perfil mais econômico `max-size: 3m` / `max-file: 2` em seu `daemon.json`.

Além do `daemon.json`, os composes dos serviços com maior volume de log declaram `logging:` explicitamente (`unbound`, `caddy`, `monitor`, `dockhand`, agentes `hawser`, RustDesk), para que um `--force-recreate` preserve a rotação.

### Passo a passo completo (todos os LXCs Docker)

Executar no **host NanoPi** (`root@10.10.10.1`), um LXC por vez.

#### 1) Copiar o `daemon.json` para o rootfs de cada LXC

```sh
cd /media/juca/Data/workspace/MyRepos/services

for n in dns01 dns02 unbound harden helper rdesk; do
  mkdir -p /opt/lxc/$n/rootfs/etc/docker
  cp docker/daemon.json /opt/lxc/$n/rootfs/etc/docker/daemon.json
done

# monitor usa um perfil mais econômico (3 MB × 2 arquivos)
cat > /opt/lxc/monitor/rootfs/etc/docker/daemon.json <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "3m",
    "max-file": "2"
  }
}
EOF
```

> [!IMPORTANT]
> No `rdesk`, não incluir `"storage-driver": "vfs"`. O driver correto é o padrão `overlayfs`; `iptables`/`ip6tables` continuam `false` no `daemon.json` dele.

#### 2) Recarregar o `dockerd` de cada LXC

```sh
for n in dns01 dns02 unbound harden helper monitor rdesk; do
  lxc-attach -n "$n" -- sh -c 'kill -HUP $(cat /var/run/docker.pid)' 2>/dev/null || true
done
```

Isso só afeta containers **novos**. Containers existentes precisam ser recriados.

#### 3) Recriar os containers existentes

```sh
# dns01 / dns02 (Technitium + hawser)
lxc-attach -n dns01 -- sh -c 'cd /home/juca/workspace/services/technitium/dns01 && docker compose up -d --force-recreate'
lxc-attach -n dns02 -- sh -c 'cd /home/juca/workspace/services/technitium/dns02 && docker compose up -d --force-recreate'

# unbound (Unbound + Redis + hawser)
lxc-attach -n unbound -- sh -c 'cd /home/juca/workspace/services/unbound && docker compose up -d --force-recreate'

# harden (Caddy + CrowdSec + hawser)
lxc-attach -n harden -- sh -c 'cd /home/juca/workspace/services/caddy && docker compose up -d --force-recreate'
lxc-attach -n harden -- sh -c 'cd /home/juca/workspace/hawser && docker compose up -d --force-recreate'

# helper (Dockhand)
lxc-attach -n helper -- sh -c 'cd /home/juca/workspace/dockhand && docker compose up -d --force-recreate'

# monitor (Beszel + WatchYourLAN + hawser)
lxc-attach -n monitor -- sh -c 'cd /home/juca/workspace/services/monitor && docker compose up -d --force-recreate'
lxc-attach -n monitor -- sh -c 'cd /home/juca/workspace/hawser && docker compose up -d --force-recreate'

# rdesk (RustDesk + hawser)
lxc-attach -n rdesk -- sh -c 'cd /home/juca/workspace/rustdesk && docker compose up -d --force-recreate'
lxc-attach -n rdesk -- sh -c 'cd /home/juca/workspace/hawser && docker compose up -d --force-recreate'
```

Se o compose já tiver `logging:` explícito, o `--force-recreate` aplica esse valor; caso contrário, herda o `daemon.json`.

#### 4) Validar

```sh
for n in dns01 dns02 unbound harden helper monitor rdesk; do
  echo "=== $n ==="
  lxc-attach -n "$n" -- sh -c 'for c in $(docker ps -q); do docker inspect -f "{{.Name}} log={{.HostConfig.LogConfig}}" $c; done'
done
```

Esperado:
- `dns01`, `dns02`, `unbound`, `harden`, `helper`, `rdesk`: `json-file map[max-file:3 max-size:10m]` (ou `2`/`3m` no `monitor`).
- Nenhum container com `log={json-file map[]}`.

#### 5) Conferir espaço e escrita

```sh
df -h /opt
du -sh /opt/lxc/*/rootfs/var/lib/docker 2>/dev/null
for n in dns01 dns02 unbound harden helper monitor rdesk; do
  echo "=== $n ==="
  lxc-attach -n "$n" -- docker system df 2>/dev/null
done
```

Se um container antigo ainda estiver sem rotação, ele não foi recriado — repetir o `docker compose up -d --force-recreate <serviço>` correspondente.

### Reduzir mais escrita (além do log)

- **Redis/Unbound:** RDB desativado (`save ""`), cache volátil em RAM — ver `unbound/README.md`.
- **RustDesk (`rdesk`):** armazenamento Docker migrado de `vfs` (1,5 GB) para `overlayfs` (~507 MB); dados ficam em bind mount fora de `/var/lib/docker`.
- **Docker:** preferir `json-file` com `max-size`/`max-file` em vez de logs sem limite; não usar `debug` em produção.
- **systemd journals** dos LXCs: limitados a 50 MB em `dns01`, `dns02`, `unbound` e `netutils`.

### Se migrar para Podman

Não há Podman neste ambiente; todos os LXCs usam Docker. Se for adotado, o equivalente para limitar logs/I/O é:

- definir `log_size_max = 10485760` (10 MiB) em `[engine]` do `/etc/containers/containers.conf` (ou `--log-size=10m` por container);
- usar `journald` com limite de journal (ou `k8s-file` com `--log-size`) e evitar `--log-driver=none` quando logs forem necessários;
- manter dados e volumes em bind mounts fora da raiz gravável e preferir `overlay` em vez de `vfs`.

> [!NOTE]
> O template inclui rotação de log e `live-restore`. `storage-driver`, `iptables` e `ip6tables` variam por LXC (`rdesk` usa `overlayfs` e `iptables: false`; `monitor` usa log menor) e não devem ser copiados cegamente.

### Limites de I/O e processos dos LXCs (cgroup2, Dez/2026)

Além da rotação de logs, o NanoPi habilita os controladores `pids` e `io` no cgroup2 via `/etc/rc.local` (`echo "+cpuset +cpu +memory +pids +io" > /sys/fs/cgroup/cgroup.subtree_control`) e aplica os limites de cada LXC pelo hook `/usr/bin/lxc-cgroup2-limits` (`lxc.hook.start-host`):

- **`io.max = 179:0 wbps=16777216`** em todos os 9 LXCs: limita a escrita no disco inteiro da eMMC (`mmcblk2`, 179:0) a 16 MiB/s por container. Leitura livre. Testado em `netutils`: 32 MiB com `fsync` levaram ~2,4 s. O valor por partição (`179:10`) é rejeitado pelo kernel (`No such device`).
- **`pids.max`**: `dns01`/`dns02`/`harden 512`, `unbound`/`helper`/`monitor 384`, `rdesk 320`, `netutils 256`, `vpn 128`.
- `io.weight` não está disponível com o scheduler `mq-deadline`; existe `io.bfq.weight` caso o disco seja trocado para `bfq`.

Isso complementa — não substitui — o `daemon.json`: o limite de I/O vale para todo o rootfs do LXC (Docker, logs, Redis, bancos etc.), enquanto `log-opts` limita o tamanho dos arquivos de log. Detalhes e validação em `unbound/openwrt/README.md`.

### `live-restore` (Dez/2026)

O template agora inclui `"live-restore": true`. Com isso, reiniciar o `dockerd` (reload/upgrade/manutenção) **não derruba os containers**: o daemon sai, os processos continuam rodando e o novo daemon reconecta neles. Isso não substitui restart policy e não protege contra queda/restart do LXC ou do host — nesses casos os containers param e sobem conforme `restart:`/init.

Aplicação em um LXC:

```sh
# editar /opt/lxc/<nome>/rootfs/etc/docker/daemon.json incluindo "live-restore": true
# aplicar sem downtime (opção recarregável via SIGHUP):
lxc-attach -n <nome> -- sh -c 'kill -HUP $(cat /var/run/docker.pid)'
lxc-attach -n <nome> -- docker info -f '{{.LiveRestoreEnabled}}'   # true
```

Validação real (feita no `rdesk` e no `unbound`): anotar o PID de cada container, reiniciar o daemon (`/etc/init.d/docker restart` ou `systemctl restart docker`), esperar e conferir que os PIDs continuam os mesmos e `docker ps` mostra `Up`; o log do daemon deve conter `Restoring containers: start.` / `there are running containers...`.

> [!NOTE]
> Containers que montam `/var/run/docker.sock` (agentes `hawser`) podem ficar com o bind apontando para o socket antigo após um **restart** do `dockerd` e continuar com `connection refused`; no `rdesk` o `hawser` ficou `unhealthy` até `docker restart hawser` (o socket é recriado pelo daemon). No `unbound` o `hawser` reconectou sozinho. Não é necessário reiniciar `hawser` em um simples `kill -HUP`.

> [!NOTE]
> `live-restore` não é compatível com Docker Swarm. Os LXCs deste ambiente usam Docker standalone. `monitor` mantém `3m × 2` de log; `rdesk` mantém `iptables`/`ip6tables: false`; o restante usa `10m × 3`.
