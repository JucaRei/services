# Dockhand (UI de gerenciamento Docker) — LXC `helper` (10.10.10.135)

Stack mínima com o container `dockhand` (`fnsys/dockhand`), que gerencia os daemons Docker dos demais LXCs através dos agentes `hawser` (um por LXC, em `~/workspace/hawser/docker-compose.yaml`).

> [!IMPORTANT]
> **Caminho real em produção no LXC `helper`:** o stack ativo roda em `~/workspace/dockhand/docker-compose.yaml` (não em `~/workspace/services/dockhand/`), com a mesma imagem `fnsys/dockhand:v1.0.58` e porta `7272:3000` usada pelo Caddy e pelos agentes `hawser` (`ws://10.10.10.135:7272`). O `docker-compose.yaml` deste diretório foi alinhado a esses valores (antes estava em `v1.0.28`/porta `1111`). Ao aplicar no `helper`, sincronize o arquivo para `~/workspace/dockhand/docker-compose.yaml`.

## Serviço

| Container | Porta | Função |
|---|---|---|
| `dockhand` | `7272:3000` | UI de gerenciamento Docker (fica atrás do Caddy em `https://dockhand.home.lan`) |

## Rotação de logs (Dez/2026)

O LXC `helper` não tinha `/etc/docker/daemon.json` com `log-opts`, e o container `dockhand` não definia `logging` no compose. Resultado: o log `json-file` cresceu até ~41 MB (uma pasta `var/lib/docker/containers/...` de mesmo tamanho).

A correção está no próprio `docker-compose.yaml`:

```yaml
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "2"
```

Isso é aplicado quando o container é recriado (`docker compose up -d --force-recreate dockhand`); o volume `dockhand_data` preserva os dados. O log antigo pode ser truncado a qualquer momento (ou some ao recriar).

### Como aplicar / validar

```bash
cd ~/workspace/dockhand          # caminho real em produção no LXC helper
docker compose up -d --force-recreate dockhand
docker inspect -f '{{.HostConfig.LogConfig}}' dockhand
# Esperado: json-file map[max-file:2 max-size:10m]
docker logs --tail 5 dockhand
```

## Observação de memória & Scale-to-Zero (`Sablier`)

`dockhand` consome ~2–5% de CPU de forma contínua por causa do polling dos agentes `hawser`. Desde Dez/2026 o compose inclui o serviço **`sablier`** (`ghcr.io/sablierapp/sablier:1.22.2`, porta LAN `10000`) que hiberna o container `dockhand` (`sablier.enable=true`, `sablier.group=dockhand`) após **20 minutos** sem uso na Web UI (`https://dockhand.home.lan`).

No Caddy (`harden`), a rota do Dockhand usa o matcher `@not_hawser { not path /api/hawser/* }` antes do `sablier`, garantindo que o polling contínuo dos agentes `hawser` em `/api/hawser/connect` **não acorde** o Dockhand sozinho; ao abrir a Web UI no navegador, o Sablier acorda o container com a tela escura (`ghost`) e os agentes `hawser` reconectam automaticamente.
