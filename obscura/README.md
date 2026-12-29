# Obscura — Navegador Headless para Agentes de IA

Stack **Podman** do [Obscura](https://github.com/h4ckf0r0day/obscura) (`docker.io/h4ckf0r0day/obscura:0.3.0`, escrito em Rust, imagem `distroless/cc:nonroot` ~57 MB) hospedada **somente na rede local** em `server.pve.lan` (`10.10.10.230`).

| Endpoint | Protocolo | Uso |
|---|---|---|
| `http://10.10.10.230:9223/mcp` | MCP (Streamable HTTP) | **Padrão** para agentes de IA (OpenCode, Codex, Antigravity, etc.) |
| `ws://10.10.10.230:9222` | CDP (WebSocket, exige `OBSCURA_CDP_TOKEN`) | Playwright, Puppeteer, scripts de automação |

> [!NOTE]
> Este serviço é **apenas LAN** — não deve ser exposto no Rathole, Nginx da OCI ou Caddy público.

## Subir no `server.pve.lan`

```bash
mkdir -p /opt/services/obscura
cd /opt/services/obscura
cp docker-compose.yaml .env.example .
cp .env.example .env
chmod 600 .env
sed -i "s/GERE_COM_OPENSSL_RAND_HEX_32/$(openssl rand -hex 32)/" .env
podman-compose up -d
```

### Por que Podman rootful dentro da LXC `server.pve.lan`?
A LXC `server.pve.lan` já é **unprivileged** no Proxmox (`0..65535` → `100000..165535`). Como o usuário rootless `juca` tem subuid `10000:55536`, ele não consegue alocar o UID `65532` da imagem `distroless/cc:nonroot`. Rodar em Podman rootful dentro da LXC resolve isso nativamente mantendo isolamento unprivileged no host.

## Operação

```bash
cd /opt/services/obscura
podman ps --filter name=obscura
podman logs --tail 50 obscura-mcp
podman logs --tail 50 obscura-cdp
podman-compose pull && podman-compose up -d
```
