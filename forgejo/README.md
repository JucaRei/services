# Forgejo — Servidor Git Self-Hosted (Podman Rootless + PostgreSQL 17)

Stack **Podman Compose (rootless)** do [Forgejo](https://forgejo.org/) (`codeberg.org/forgejo/forgejo:17-rootless`) com **PostgreSQL 17 Alpine**, rodando como usuário `juca` na LXC unprivileged `ubupodman` (Ubuntu 26.04 `arm64`) do Transpeed.

| Item | Valor |
|---|---|
| Web UI / API / HTTP Git (LAN) | `http://10.10.10.66:3000` / `https://git.home.lan` |
| Git SSH (LAN) | `ssh://git@10.10.10.66:2222/<usuario>/<repo>.git` |
| LXC | `ubupodman` — Ubuntu 26.04.1 LTS `arm64`, `10.0.3.22` (host `transpeed-8k618-t`) |
| Execução | **Podman rootless** como usuário `juca` (`x-podman.in_pod: false` + `keep-id:uid=1000,gid=1000`) |
| Configs e Banco | `/home/juca/services/forgejo/{config,data}` (eMMC ext4) |
| Repositórios, LFS, Packages, Artifacts | `/mnt/hd2/services/git` (HD externo `exFAT`, bind-mount do Transpeed) |

> [!IMPORTANT]
> `.env`, `config/` e `data/` estão no `.gitignore` — **nunca** commitar segredos, banco ou chaves SSH.

---

## 1. Arquitetura

```text
 clientes (HTTP/HTTPS via Caddy .27 ou direto :3000; Git SSH :2222)
   │
   ▼
 transpeed-8k618-t (10.10.10.66, DNAT tcp/3000 e tcp/2222 → 10.0.3.22)
   │
   ▼
 LXC ubupodman (10.0.3.22, Ubuntu 26.04 unprivileged)
   └── podman-compose (rootless, usuário juca, podman-restart.service --user)
         ├── forgejo       codeberg.org/forgejo/forgejo:17-rootless (:3000, :2222)
         │     ├── ./config           → /etc/gitea            (app.ini no eMMC)
         │     ├── ./data/forgejo     → /var/lib/gitea        (chaves SSH 0600, queues no eMMC)
         │     └── /mnt/hd2/services/git → /mnt/git           (repos, LFS, packages no HD2)
         └── forgejo-db    postgres:17-alpine
               └── ./data/postgres    → /var/lib/postgresql/data (banco no eMMC)
```

### Por que essa separação de discos?
- **`/mnt/hd2` é exFAT** (sem permissões POSIX, sem locks/symlinks confiáveis para banco ou chaves SSH `0600`): guarda apenas os **repositórios Git** (`/mnt/git/repositories`) e blobs grandes (`/mnt/git/storage` — LFS, packages, attachments, artifacts).
- **eMMC local (`services/forgejo/`)**: guarda PostgreSQL (`./data/postgres`), `app.ini` (`./config`) e chaves SSH / runtime (`./data/forgejo`).

---

## 2. Otimizações aplicadas (ARM64 Cortex-A53 / 4 GB RAM / eMMC)

- **Imagem `-rootless` + `keep-id:uid=1000,gid=1000`:** sem `s6`/root entrypoint; o UID `1000` do Forgejo mapeia direto para `juca` (`1001` na LXC → `1000` no host Transpeed, dono do `/mnt/hd2` exFAT), permitindo `chmod` nativo do Git nos repositórios sem imagem loop nem `chown` manual.
- **PostgreSQL 17:** `shared_buffers=128MB`, `effective_cache_size=384MB`, `work_mem=4MB`, `max_connections=50`, `random_page_cost=1.1`, `wal_compression=on`, `checkpoint_completion_target=0.9`, `jit=off` (evita overhead em Cortex-A53), limite de `384 MB` de RAM.
- **Forgejo:**
  - `RUN_MODE=prod`, `ENABLE_GZIP=true`, `OFFLINE_MODE=true` (zero CDNs externos).
  - Cache em memória (`ADAPTER=memory`), sessões no PostgreSQL (`PROVIDER=db`), indexador de issues no banco (`ISSUE_INDEXER_TYPE=db`) e indexador de código Bleve desativado (`REPO_INDEXER_ENABLED=false`) para poupar RAM e escrita no eMMC.
  - Logs em nível `Warn` + `log_size_max = 10 MiB` no Podman + `journald` limitado a `50 MiB`.
  - SSH embutido em Go (`START_SSH_SERVER=true`, porta `2222`), sem daemon OpenSSH extra.
  - Webhooks (`private,loopback,*.home.lan`), Migrations locais, Packages, LFS, Actions e `/metrics` habilitados para integração com outros serviços do homelab.

---

## 3. Subir do zero (como usuário `juca` na `ubupodman`)

```bash
mkdir -p ~/services/forgejo/{config,data/forgejo,data/postgres}
cd ~/services/forgejo

# Copie docker-compose.yaml e .env.example do repositório
cp .env.example .env
chmod 600 .env

# Gere os segredos usando a própria imagem do Forgejo:
podman run --rm codeberg.org/forgejo/forgejo:17-rootless forgejo generate secret SECRET_KEY
podman run --rm codeberg.org/forgejo/forgejo:17-rootless forgejo generate secret INTERNAL_TOKEN
podman run --rm codeberg.org/forgejo/forgejo:17-rootless forgejo generate secret JWT_SECRET # LFS
podman run --rm codeberg.org/forgejo/forgejo:17-rootless forgejo generate secret JWT_SECRET # OAUTH2

# Preencha o .env e suba a stack:
podman-compose up -d

# Habilite o autostart no boot (rootless user service):
systemctl --user enable --now podman-restart.service
```

### Criar usuário administrador via CLI

```bash
podman exec forgejo forgejo admin user create \
  --username juca \
  --email juca@home.lan \
  --password '<SENHA>' \
  --admin \
  --must-change-password=false
```

---

## 4. Operação e Backup

```bash
cd ~/services/forgejo
podman-compose ps
podman logs --tail 50 forgejo
podman-compose pull && podman-compose up -d
```

Backup consistente do PostgreSQL (sem parar o serviço):

```bash
podman exec forgejo-db pg_dump -U forgejo -d forgejo -Fc > /mnt/hd2/Backups/forgejo-db-$(date +%F).dump
```

Os repositórios já residem diretamente em `/mnt/hd2/services/git/repositories`.

---

## 5. Acesso Externo (Rathole + OCI Nginx + Split DNS)

O Forgejo está preparado para ser exposto em `https://git.jucalab.duckdns.org` (e alias `https://forgejo.jucalab.duckdns.org`) via túnel **Rathole** (porta interna `8100` no `rathole-server`), com **Split DNS** no Caddy (`10.10.10.27`) para evitar hairpin na LAN.

### Checklist de ativação nos hosts (arquivos fora do Git)

1. **`oracle-gateway/server.toml` (VPS OCI):**
   ```toml
   [server.services.forgejo]
   type = "tcp"
   bind_addr = "0.0.0.0:8100"
   ```
   Aplique `nginx/default.conf` atualizado, reinicie `rathole-server` e recarregue o Nginx (`nginx -s reload`).

2. **`rathole/client/client.toml` (homelab / NanoPi):**
   ```toml
   [client.services.forgejo]
   type = "tcp"
   local_addr = "10.10.10.66:3000"
   ```
   Reinicie o `rathole-client`.

3. **Technitium (`dns01`/`dns03`) — Split DNS:**
   Aponte os registros `A` de `git.jucalab.duckdns.org` e `forgejo.jucalab.duckdns.org` para `10.10.10.27` (e aplique o `caddy/Caddyfile` atualizado com `caddy validate` + `caddy reload`).

4. **`.env` do Forgejo (na `ubupodman`):**
   Se quiser que URLs de clone HTTP, cookies e links de e-mail/OAuth2 usem o domínio público:
   ```env
   FORGEJO_DOMAIN=git.jucalab.duckdns.org
   FORGEJO_ROOT_URL=https://git.jucalab.duckdns.org/
   ```
   > **Segurança:** o compose está configurado com `FORGEJO__service__DISABLE_REGISTRATION=true` e `FORGEJO__service__REQUIRE_SIGNIN_VIEW=true` — mesmo repositórios públicos exigem login para visualização/clone.

5. **Git via SSH externo (opcional):**
   O acesso acima expõe **Web UI / API / Git HTTPS / LFS / Packages**. Para também expor SSH (`:2222`) fora da LAN, será necessário descomentar `[*.services.forgejo_ssh]` no `server.toml` e `client.toml`, publicar `"2222:2222"` no `rathole-server` em `oracle-gateway/docker-compose.yaml` e liberar TCP `2222` na Security List da VCN e no `iptables` da OCI.
