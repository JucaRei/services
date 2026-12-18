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

## Observação de memória

`dockhand` consome ~5% de CPU de forma contínua por causa do polling dos agentes `hawser` (cada um com healthcheck de 30 s). Em um NanoPi de 2 GB é aceitável para a funcionalidade de administração remota; se a UI não for usada com frequência, avaliar desligar o container `dockhand` (e os agentes) para liberar ~30 MB de RSS + CPU.
