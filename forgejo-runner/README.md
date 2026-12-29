# Forgejo Runner (`server.pve.lan` — Podman Socket)

Executor de **Forgejo Actions** em modo **Podman** (containers efêmeros via `/run/podman/podman.sock`), hospedado em `server.pve.lan` (`10.10.10.230`, `x86_64`, LXC unprivileged).

| Item | Valor |
|---|---|
| Host | `server.pve.lan` (`10.10.10.230`) |
| Escopo no Forgejo | Usuário `juca` (`https://git.jucalab.duckdns.org`) |
| Imagem | `data.forgejo.org/forgejo/runner:13` |
| Labels | `homelab-x64`, `ubuntu-latest`, `alpine` |
| Capacidade | `2` jobs simultâneos |
| Diretório no host | `/opt/services/forgejo-runner/` (`./data/.runner` ignorado no Git) |

> [!IMPORTANT]
> `./data/` contém `.runner` (token de autenticação do runner) — **nunca** commitar.

## Registrar / Subir do zero

```bash
# 1. Ative o socket do Podman no host (OpenRC)
rc-update add podman default && rc-service podman start

# 2. Gere o token no Forgejo (na ubupodman):
#    podman exec forgejo forgejo actions generate-runner-token --scope juca

# 3. Prepare a pasta e registre o runner:
mkdir -p /opt/services/forgejo-runner/data
cd /opt/services/forgejo-runner
cp config.yaml.example data/config.yaml

podman run --rm -v /opt/services/forgejo-runner/data:/data data.forgejo.org/forgejo/runner:13 \
  forgejo-runner register --no-interactive \
  --instance https://git.jucalab.duckdns.org \
  --token '<TOKEN>' \
  --name server-pve-podman \
  --labels homelab-x64:docker://node:22-bookworm-slim,ubuntu-latest:docker://catthehacker/ubuntu:act-latest,alpine:docker://alpine:3.21

# 4. Suba o daemon:
podman-compose up -d
```

## Operação

```bash
cd /opt/services/forgejo-runner
podman ps --filter name=forgejo-runner
podman logs --tail 50 forgejo-runner
```
