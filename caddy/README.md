# 🔒 Gateway Reverso & WAF: Caddy + CrowdSec Bouncer (Docker)

Stack unificada de Proxy Reverso HTTPS e Sistema de Proteção Ativa (WAF em tempo real) para o Homelab, executada dentro do LXC **`harden`** (`10.10.10.27`).

---

## 📐 Fluxo de Tráfego e Proteção em Tempo Real

```mermaid
graph LR
    User[Cliente Web / Jellyfin App] -->|Requisição HTTP/S| Caddy[Caddy Reverse Proxy]
    Caddy <-->|Consulta em memória 0ms| Bouncer[CrowdSec Bouncer Plugin]
    Bouncer <-->|Sincroniza decisões / LAPI| CrowdSec[CrowdSec Engine]
    Caddy -->|Se seguro: Reverse Proxy| Jellyfin[Jellyfin 10.10.10.139:3545]
    Caddy -.->|Se malicioso: 403 Forbidden| Drop[Bloqueio Instantâneo]
    Caddy -.->|Gera Logs JSON| LogFile[/logs/access.log]
    LogFile -.->|Leitura contínua| CrowdSec
```

---

## 📁 Estrutura de Arquivos

```text
caddy/
├── Dockerfile              # Build do Caddy com plugins caddy-crowdsec-bouncer + sablier-caddy-plugin@v1.0.2
├── docker-compose.yaml     # Orquestração Caddy + CrowdSec + Sablier + Web UI (scale-to-zero)
├── .env                    # Chaves de API (CROWDSEC_API_KEY, CROWDSEC_UI_PASSWORD)
├── Caddyfile               # Configuração do proxy, WAF e rotas Sablier (crowdsec, dockhand, tdarr)
├── acquis.yaml             # Mapeamento de logs para o CrowdSec (Caddy, host e Syslog OpenWrt)
├── scripts/                # Utilitários do harden (sync de cert OCI, fix cgroup v2)
├── certs/jucalab/          # Wildcard *.jucalab.duckdns.org sincronizado da OCI (não versionado)
├── data/                   # Certificados SSL / TLS do Caddy
├── config/                 # Estado interno do Caddy
└── crowdsec/
    ├── config/             # Parsers e cenários baixados pelo CrowdSec (inclui dropbear-logs)
    ├── data/               # Banco SQLite com reputação e decisões
    └── ui-data/            # Dados e configurações persistentes do CrowdSec Web UI
```

> [!TIP]
> **Proteção do eMMC (NanoPi R3S):** Os logs de acesso do Caddy são gerados dentro de um volume `tmpfs` (RAM Disk) de 16 MB. Além disso, o CrowdSec recebe os logs do OpenWrt via **Syslog UDP (:514)** diretamente em memória RAM. Isso significa **zero gravações na memória flash eMMC**, máxima performance e monitoramento unificado do gateway e do roteador.

> [!NOTE]
> **Healthcheck do `crowdsec-ui` desabilitado (Dez/2026):** a imagem `ghcr.io/theduffman85/crowdsec-web-ui` traz um `HEALTHCHECK` embutido que executa `node -e "fetch('http://localhost:3000/api/health')"` a cada 30 s. Em um NanoPi de 2 GB isso sobe um processo Node novo a cada 30 s (picos de ~25% de CPU e churn de memória) sem benefício operacional — a UI não é dependência de nenhum serviço e o `restart: unless-stopped` já garante recuperação. Por isso o compose define `healthcheck: disable: true`. Para reativar (não recomendado neste hardware), remova o bloco `healthcheck` do `crowdsec-ui` e recrie só ele:
> ```bash
> docker compose up -d --force-recreate crowdsec-ui
> ```

---

## 🚀 Passo a Passo de Implantação no `harden` (10.10.10.27)

### 1. Sincronizar os arquivos para o container:
A partir do seu PC:
```bash
rsync -avz --delete /media/juca/SharedData1/workspace/services/caddy/ juca@10.10.10.27:~/workspace/services/caddy/
```

### 2. Construir e Iniciar os Containers:
No SSH do `harden` (`ssh juca@10.10.10.27`):
```bash
cd ~/workspace/services/caddy

# Constrói o Caddy com o plugin do bouncer e sobe a stack:
docker compose build
docker compose up -d
```

### 3. Registrar o Bouncer no CrowdSec (Passo Único):
Como o arquivo `.env` já contém uma chave gerada, registre o bouncer no CrowdSec com essa mesma chave:
```bash
docker compose exec crowdsec cscli bouncers add caddy-bouncer -k 36d1f5e8e1554fcd0451859d66bc95d0
```

> **Verificação:** Para confirmar que o bouncer está conectado e ativo:
> ```bash
> docker compose exec crowdsec cscli bouncers list
> ```
> O `caddy-bouncer` aparecerá listado como conectado e validado!

### 4. Reiniciar o Caddy para carregar o bouncer:
```bash
docker compose restart caddy
docker compose logs -f caddy
```
Deverá exibir `crowdsec: successfully connected to LAPI`.

---

## 🌐 Split DNS e TLS Wildcard (`*.jucalab.duckdns.org`)

Na LAN/Wi-Fi, o Technitium (`dns01`/`dns03`) resolve os nomes públicos para `10.10.10.27`; o Caddy local termina TLS com o **wildcard Let's Encrypt** e faz `reverse_proxy` direto nos serviços (`10.10.10.66`, `10.10.10.139`, `10.10.10.28`, `10.10.10.140`), sem passar pela OCI/Rathole. Externamente o DNS público continua apontando para a OCI (`155.181.176.184`); o registro raiz `@` na zona interna também aponta para a OCI para não quebrar o `rathole-client`.

- **Certificado:** emitido/renovado na OCI (Certbot DNS-01 DuckDNS) e sincronizado pelo `scripts/sync-cert-from-oci.sh` (cron semanal do root no `harden`, domingo 04:20). O script compara SHA-256, instala em `certs/jucalab/` (`privkey.pem` 600), valida com `caddy validate` e faz `caddy reload` somente quando muda.
- **Montagem:** `./certs/jucalab:/etc/caddy/certs/jucalab:ro` no `docker-compose.yaml`; snippet `(jucalab_tls)` no `Caddyfile`.
- **Tuning:** `flush_interval -1` em música/Jellyfin/Beszel (streaming/SSE); Attic com `request_body { max_size 0 }` (sem limite de corpo) e sem rate-limit; redirecionamentos HTTP → HTTPS explícitos (301), pois `auto_https disable_redirects` é global.
- **CrowdSec:** `crowdsecurity/whitelists` (parser `s02-enrich`) já cobre RFC1918 (`10.0.0.0/8`), então a LAN não sofre auto-ban.
- **Chave SSH do sync:** `/root/.ssh/id_ed25519_caddy_cert_sync` no `harden` (autorizada em `~ubuntu/.ssh/authorized_keys` na OCI; backup `authorized_keys.bak.pre-splitdns`).

Validação rápida (no `harden`):

```bash
cd /home/juca/workspace/services/caddy
docker exec caddy-proxy caddy validate --config /etc/caddy/Caddyfile
/home/juca/workspace/services/caddy/scripts/sync-cert-from-oci.sh
curl -sSI --resolve music.jucalab.duckdns.org:443:10.10.10.27 https://music.jucalab.duckdns.org/
```

> [!IMPORTANT]
> O `Caddyfile` é um bind-mount de arquivo único no container. Edite-o preservando o inode (`cat novo > Caddyfile`, como nos procedimentos) e aplique com `caddy validate` + `caddy reload`; se o inode mudar, recrie o container. Ao adicionar/alterar volumes no compose é necessário recriar o `caddy-proxy`.

### Correção de cgroup v2 no `harden` (Docker + OpenRC em LXC)

Ao recriar container com `mem_limit`, o runc pode falhar com `cannot enter cgroupv2 "/sys/fs/cgroup/docker" with domain controllers -- it is in threaded mode`. Causa: OpenRC no Alpine/LXC deixa PID 1/serviços no cgroup raiz e habilita controladores threaded (`cpuset/cpu/pids`), marcando o raiz como `domain threaded` e bloqueando `memory/io`.

Correção persistente aplicada no `harden`:
- `/usr/local/sbin/cgroup2-nesting-fix.sh` (cópia em `scripts/cgroup2-nesting-fix.sh`): esvazia o cgroup raiz movendo processos para `/init` e delega todos os controladores.
- Chamada no início de `start()` de `/etc/init.d/cgroups` (backup `cgroups.bak.pre-splitdns`).

Verificação:

```bash
lxc-attach -n harden -- sh -lc 'cat /sys/fs/cgroup/cgroup.type; cat /sys/fs/cgroup/cgroup.subtree_control'
# domain / cpuset cpu io memory pids
```

---

## ⏳ Scale-to-Zero sob demanda (`Sablier v1.22.2` + `sablier-caddy-plugin v1.0.2`)

O Caddy foi compilado com o plugin `github.com/sablierapp/sablier-caddy-plugin@v1.0.2` (além do `caddy-crowdsec-bouncer`) e `order sablier before reverse_proxy` (executado **após** `order crowdsec first`, garantindo que IPs banidos nunca acordem containers).

| Serviço | Host / Sablier API | Sessão | Proteções / Detalhes |
|---|---|---|---|
| `crowdsec-ui` | `harden` (`http://sablier:10000`, interno) | `15m` | `sablier.ready-after=6s` (healthcheck Node desabilitado); libera 5 processos Node dentro da LXC de 512 MiB |
| `dockhand` | `helper` (`http://10.10.10.135:10000`) | `20m` | Matcher `@not_hawser { not path /api/hawser/* }` impede que o polling dos agentes `hawser` acorde o Dockhand sozinho |
| `tdarr` | `archvideo` (`http://10.10.10.139:10000`) | `30m` | Watchdog `tdarr-sablier-keepalive.timer` (2 min) no CT 139 renova a sessão via `/api/strategies/poke` durante transcode/scan/nó remoto |
| `diskover` + `diskover-es` | `almadocker` (`http://10.10.10.66:10000`, Podman) | `30m` | Hiberna Elasticsearch + Diskover (~590 MiB RAM livres no Transpeed); 7 HDs locais e SMB montados em `/data` (`ro`) |
| `filebrowser` | `share` CT `140` (`http://10.10.10.140:10000`) | `30m` | FileBrowser Quantum v2 (`files.home.lan`) com os 7 HDs em `rw` e cache no HD USB `/mnt/hd320G` |
| `czkawka` | `share` CT `140` (`http://10.10.10.140:10000`) | `30m` | Czkawka Web Rust (`czkawka.home.lan`) com os 7 HDs em `rw` + `/storage/_quarentena` + watchdog `czkawka-sablier-keepalive.timer` |

- **Tema de espera:** `ghost` (tema escuro embutido, auto-refresh `2s`, `show_details true`).
- **Build rápido (cross-compile ARM64 em PC x86_64):**
  ```bash
  podman build --platform linux/arm64 -t localhost/caddy:custom-crowdsec .
  podman save localhost/caddy:custom-crowdsec | gzip -1 | ssh juca@10.10.10.27 'gunzip | docker load && docker tag localhost/caddy:custom-crowdsec caddy:custom-crowdsec && docker rmi localhost/caddy:custom-crowdsec'
  ```

---

## 🔐 Autenticação Centralizada (`Pocket ID v3` + `Tinyauth v5`)

O Caddy integra-se à LXC dedicada **`auth`** (`10.10.10.22`) no NanoPi R3S (stack em `../auth/`):

- **Pocket ID (`https://id.jucalab.duckdns.org`):** servido via `jucalab_tls` (wildcard Let's Encrypt) para LAN (Split DNS) e também exposto via OCI Nginx + Rathole `:8101` para Passkeys/WebAuthn funcionarem dentro e fora de casa.
- **Tinyauth (`https://auth.home.lan`):** portal de login LAN (`reverse_proxy 10.10.10.22:3000`) e middleware reutilizável `(tinyauth_protect)` via `forward_auth 10.10.10.22:3000 { uri /api/auth/caddy ... }`.
- **Serviços protegidos:** `czkawka.home.lan` *(dentro de `route { import tinyauth_protect; sablier ...; reverse_proxy ... }` para que requisições não autenticadas nunca acordem o container)*, `wtlan.home.lan` / `watchyourlan.home.lan`, `droppedneedle.home.lan` e `emulatorjs.home.lan`.

---

## 🔍 Comandos Úteis do CrowdSec (`cscli`)

* **Listar bouncers ativos:**
  ```bash
  docker compose exec crowdsec cscli bouncers list
  ```

* **Testar um bloqueio em tempo real (banir um IP de teste):**
  ```bash
  docker compose exec crowdsec cscli decisions add --ip 192.168.1.100 --duration 10m --reason "Teste WAF"
  ```

* **Ver lista de decisões ativas:**
  ```bash
  docker compose exec crowdsec cscli decisions list
  ```

* **Desbanir um IP:**
  ```bash
  docker compose exec crowdsec cscli decisions delete --ip 192.168.1.100
  ```

* **Métricas de requisições e bloqueios:**
  ```bash
  docker compose exec crowdsec cscli metrics
  ```

* **Verificar Cabeçalhos de Segurança (WAF Hardening):**
  ```bash
  curl -k -I https://crowdsec.home.lan
  # Retorna HSTS, X-Frame-Options (SAMEORIGIN), X-Content-Type-Options (nosniff) e oculta 'Server: Caddy'
  ```

* **Dashboard Web Visual (CrowdSec Web UI):**
  - **URL Local HTTPS:** `https://crowdsec.home.lan`
  - **URL Direta:** `http://10.10.10.27:3000`
  - Permite visualizar em tempo real a tabela de decisões (IPs banidos), histórico de alertas, parsers ativos e gerenciar bloqueios diretamente pela interface visual.

* **Liberar espaço em disco após o build (Limpeza de Cache do BuildKit):**
  ```bash
  # Remove o cache de compilação do Go e imagens intermediárias (~800MB a 1.2GB liberados):
  docker builder prune -a -f
  docker image prune -f
  docker rmi caddy:builder-alpine 2>/dev/null || true
  docker system df
  ```
