# Attic — Cache Binário Self-Hosted (Nix)

Stack **Podman Compose** do servidor [Attic](https://github.com/zhaofengli/attic)
(`ghcr.io/zhaofengli/attic`) com **PostgreSQL 17** e armazenamento local, usada
como *binary cache* do NixOS / Home Manager do homelab.

| Item | Valor |
|---|---|
| Endpoint (LAN) | `http://10.10.10.66:4561` |
| LXC | `almadocker` — AlmaLinux 9.9, `10.0.3.114` (host `transpeed-8k618-t`) |
| Cache | `homelab` |
| Chave pública da cache | `homelab:j4Isq2m7uXSwLr0hZon1uFg7yml10VDXsyEsji735H0=` |
| Imagem | `ghcr.io/zhaofengli/attic:latest` (multi-arch, roda em `aarch64`) |
| Clientes | repositório `nixfiles` (`modules/home-manager/default.nix`, `modules/nixos/default.nix`) |

> [!IMPORTANT]
> Esta pasta contém **segredos** (`.env`, `server.toml`, chaves RSA, `data/`).
> `.env`, `server.toml` e `data/` estão no `.gitignore` — nunca commitar.

---

## 1. Arquitetura

```text
 clientes (nitro, rocinante, anubis, ...)
   │  push: attic push (token)   pull: substituter (token ou cache pública)
   ▼
 transpeed-8k618-t  (10.10.10.66, DNAT tcp/4561 → 10.0.3.114:4561)
   │
   ▼
 LXC almadocker (10.0.3.114)
   └── podman-compose (rootful), projeto "attic"
         ├── attic       ghcr.io/zhaofengli/attic:latest   :4561→8080
         │     ├── /etc/attic/server.toml (bind, ro)
         │     └── /mnt/hd1/data/attic → /var/lib/attic  (chunks + NARs)
         └── attic-db    postgres:17-alpine
               └── ./data/postgres → /var/lib/postgresql/data (metadados + keypair)
```

O **storage** fica no HD externo (`/mnt/hd1`, exFAT, bind-mount do Transpeed).
O **banco** fica no disco do LXC (`./data/postgres`), porque exFAT não serve
para o PostgreSQL.

---

## 2. Estrutura da pasta

```text
attic/
├── docker-compose.yaml      # attic + attic-db
├── server.toml              # configuração do servidor (segredo, gitignored)
├── server.toml.example      # template
├── .env                     # senha do banco + chave RSA (segredo, gitignored)
├── .env.example             # template
├── data/postgres/           # dados do PostgreSQL (gitignored)
└── README.md
```

O storage dos NARs **não** fica aqui: é `/mnt/hd1/data/attic` no host.

---

## 3. Pré-requisitos

- LXC `almadocker` com AlmaLinux 9 (ou outra distro com Podman ≥ 4).
- `podman` + `podman-compose` instalados **no LXC** (o plugin `podman compose`
  também funciona; os exemplos usam `podman-compose`).
- HD montado em `/mnt/hd1` e bind-montado no LXC (`lxc.mount.entry`).
- Porta `4561` liberada no LXC (firewalld desativado no `almadocker`).
- Acesso root no LXC — a stack roda **rootful** (`sudo podman-compose`), porque
  o `podman-restart.service` do sistema é quem a sobe no boot.

```bash
# AlmaLinux
sudo dnf install -y podman podman-compose
podman --version && podman-compose --version
```

---

## 4. Refazer do zero (passo a passo)

### 4.1 Criar a pasta e os arquivos

```bash
mkdir -p /home/juca/services/attic
cd /home/juca/services/attic

# copie do repositório (ou clone o repo services)
cp docker-compose.yaml .
cp server.toml.example server.toml
cp .env.example .env
chmod 600 .env
```

### 4.2 Gerar a chave RS256 dos tokens (JWT)

O Attic assina os tokens com RS256. A chave precisa ser **PKCS#1**
(`-traditional`), senão o servidor não sobe:

```bash
openssl genrsa -traditional 4096 | base64 -w0
```

Cole o resultado em `ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64` no `.env`.

> [!WARNING]
> Trocar essa chave **invalida todos os tokens** existentes. Guarde uma cópia
> (`attic-rs256.pem`, modo `600`) antes de mexer.

### 4.3 Preencher o `.env`

```dotenv
ATTIC_PORT=4561
POSTGRES_DB=attic
POSTGRES_USER=attic
POSTGRES_PASSWORD=<senha-forte>
ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64=<base64-da-chave-RSA>
```

- `POSTGRES_PASSWORD` e a senha em `server.toml` **precisam ser iguais**.
- `ATTIC_PORT` é a porta publicada no LXC (o container sempre escuta `8080`).

### 4.4 Ajustar o `server.toml`

```toml
listen = "[::]:8080"

[database]
url = "postgres://attic:<senha-do-.env>@attic-db:5432/attic"

[storage]
type = "local"
path = "/var/lib/attic"

[chunking]
nar-size-threshold = 65536
min-size = 16384
avg-size = 65536
max-size = 262144

[compression]
type = "zstd"
level = 10          # 22 é lento demais em ARM; 10 é o valor usado hoje

[garbage-collection]
interval = "12 hours"
default-retention-period = "30 days"
```

> [!NOTE]
> `attic-db` é o nome do serviço na rede do compose — não troque sem ajustar o
> compose. O `level` do zstd foi baixado de 22 para 10 no `almadocker`
> (aarch64): comprime bem e não trava o push.

### 4.5 Criar o storage no HD

```bash
sudo mkdir -p /mnt/hd1/data/attic
sudo chmod 777 /mnt/hd1/data/attic   # exFAT não guarda dono/permissão
```

### 4.6 Subir a stack

```bash
cd /home/juca/services/attic
sudo podman-compose up -d
```

O compose espera o Postgres ficar `healthy` antes de subir o `attic`
(`depends_on: condition: service_healthy`). Na primeira execução o Attic roda
as migrações do banco automaticamente.

### 4.7 Verificar

```bash
sudo podman-compose ps          # os dois devem estar "Up (healthy)"
sudo podman logs --tail 20 attic
```

Saída esperada no log:

```text
Attic Server 0.1.0 (release)
Running migrations...
Starting API server...
Listening on [::]:8080...
```

Teste HTTP de dentro do LXC:

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:4561/
# 200 — a raiz serve a UI/API; nix-cache-info continua 401 enquanto a cache for privada
```

### 4.8 Criar o primeiro token (admin)

```bash
sudo podman exec attic atticadm \
  -f /etc/attic/server.toml \
  make-token \
  --sub "admin" \
  --validity "10y" \
  --pull "*" \
  --push "*" \
  --create-cache "*" \
  --configure-cache "*"
```

Guarde o token **fora do git** (gerenciador de senhas). Ele dá acesso total.

### 4.9 Logar o cliente e criar a cache

No micro que vai administrar (ex.: `nitro`). O primeiro argumento é só um
**alias local** para o servidor — o que já está configurado nas máquinas é
`attic`, por isso os comandos abaixo usam `attic:homelab`:

```bash
attic login attic http://10.10.10.66:4561 <TOKEN-ADMIN>
attic cache create homelab
attic cache info attic:homelab
```

`attic cache info` mostra a **Public Key** (`homelab:...`) — é ela que vai em
`trusted-public-keys` nos clientes. **Anote**: a chave é gerada junto com a
cache e fica no banco (coluna `cache.keypair`). Se o banco for perdido, a chave
muda e todos os clientes precisam ser atualizados.

### 4.10 Configurar a cache

```bash
# chaves de upstream (o Attic pula o que já está assinado por elas)
attic cache configure attic:homelab \
  --upstream-cache-key-name cache.nixos.org-1 \
  --upstream-cache-key-name nix-community.cachix.org-1

# pull sem token (opcional — desnecessário se o netrc-file está configurado)
attic cache configure --public attic:homelab
```

> [!IMPORTANT]
> O filtro de upstream é **por assinatura**: só conta o que estiver em
> `--upstream-cache-key-name`. Estar em `substituters` no cliente não basta.
>
> O token que executa `cache configure` precisa de `--configure-cache` **e**
> `--configure-cache-retention`; só o primeiro resulta em
> `AccessError: User does not have permission to complete this action`.

### 4.11 Expor na rede (Transpeed)

O LXC está na rede interna `10.0.3.0/24`. Quem publica a porta na LAN é o
Transpeed, via `lxc-portforward.service`:

```bash
# /usr/local/bin/lxc-portforward.sh  (no Transpeed)
fwd 4561 4561 10.0.3.114
```

O serviço é idempotente (`iptables -C || -A`) e roda no boot. Confira:

```bash
sudo systemctl status lxc-portforward.service
sudo iptables -t nat -S PREROUTING | grep 4561
# -A PREROUTING -i end0 -p tcp --dport 4561 -j DNAT --to-destination 10.0.3.114:4561
```

### 4.12 Subir no boot

O compose usa `restart: unless-stopped`. Com `podman-restart.service`
habilitado, o Podman reinicia os containers no boot:

```bash
sudo systemctl enable --now podman-restart.service
sudo systemctl is-enabled podman-restart.service
```

> [!NOTE]
> Não existe unit `podman-compose@attic.service` — o label
> `PODMAN_SYSTEMD_UNIT` no container é resquício de uma tentativa antiga. Quem
> garante o boot é o `podman-restart.service` + política de restart.

---

## 5. Clientes Nix (pull e push)

### 5.1 Pull (substituter)

No `nixfiles` já está declarado em `modules/home-manager/default.nix` e
`modules/nixos/default.nix`:

```nix
nix.settings = {
  substituters = [
    "https://cache.nixos.org/"
    "http://10.10.10.66:4561/homelab"
  ];
  trusted-public-keys = [
    "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="
    "homelab:j4Isq2m7uXSwLr0hZon1uFg7yml10VDXsyEsji735H0="
  ];
};
```

> [!NOTE]
> **Autenticação do pull.** A cache é privada; quem baixa é o daemon (root),
> que lê o `netrc-file` do `nix.conf` (arquivo `600` do usuário, legível pelo
> root). Testado em 02/12/2026 no `nitro` (HM standalone) e no `rocinante`
> (NixOS), inclusive em builds disparados **como root**: o módulo NixOS aponta
> o `netrc-file` de `/etc/nix/nix.conf` para o netrc do usuário, e no
> standalone o `scripts/attic-hook.sh install` faz o mesmo. Não é preciso
> tornar a cache pública nem duplicar o token.

### 5.2 Push

Cada máquina recebe um token com `pull` + `push` em `homelab`:

```bash
sudo podman exec attic atticadm \
  -f /etc/attic/server.toml \
  make-token \
  --sub "<host>" \
  --validity "1y" \
  --pull "homelab" \
  --push "homelab"
```

No cliente, o script do `nixfiles` valida o token no servidor antes de gravar:

```bash
scripts/attic-onboard.sh install < token.txt
scripts/attic-onboard.sh check
```

Ele cria `~/.config/attic/config.toml` e `~/.config/nix/netrc` com modo `600`.
O hook do daemon só enfileira builds onde o `config.toml` existe — host sem
token não acumula fila nem GC roots.

> [!TIP]
> O token é **por máquina** e não tem revogação individual (JWT stateless).
> Renovar = gerar outro com o mesmo `--sub` e rodar o `install` de novo.
> Revogar todos = rotacionar a chave RS256 (seção 9), que **não** altera a chave
> pública dos NARs.

O fluxo automático de push (fila + worker + hook do daemon) está documentado no
`nixfiles`: `docs/ATTIC.md`.

---

## 6. Operação

```bash
cd /home/juca/services/attic

sudo podman-compose ps
sudo podman-compose logs -f attic
sudo podman-compose restart attic
sudo podman-compose down          # para tudo (mantém dados)
sudo podman-compose up -d
```

Estado do cache:

```bash
attic cache info attic:homelab     # no cliente autenticado
```

Tamanho e saúde no servidor:

```bash
du -sh /mnt/hd1/data/attic
sudo podman exec attic-db psql -U attic -d attic -c \
  "select (select count(*) from object) objects,
          (select count(*) from nar) nars,
          pg_size_pretty(pg_database_size(current_database())) dbsize;"
```

Coleta de lixo (GC): o `server.toml` roda a cada 12 h com retenção de 30 dias.
Ela remove NARs/chunks sem referência — não apague `data/` na mão.

---

## 7. Backup e restauração

O que precisa ser preservado:

| O quê | Onde | Por quê |
|---|---|---|
| Banco | `./data/postgres` **ou** `pg_dump` | metadados **e a chave da cache** (`cache.keypair`) |
| Storage | `/mnt/hd1/data/attic` | chunks + NARs |
| Segredos | `.env`, `server.toml`, chave RSA | autenticação |

### Backup

```bash
cd /home/juca/services/attic

# banco consistente (não precisa parar)
sudo podman exec attic-db pg_dump -U attic -d attic -Fc > /mnt/hd1/backup/attic-db-$(date +%F).dump

# storage (NARs são imutáveis; rsync é seguro)
sudo rsync -aH --info=progress2 /mnt/hd1/data/attic/ /mnt/hd1/backup/attic-storage/

# segredos
sudo tar czf /mnt/hd1/backup/attic-secrets-$(date +%F).tgz \
  .env server.toml attic-rs256*.pem attic-rs256*.b64
```

### Restauração

```bash
cd /home/juca/services/attic
sudo podman-compose down

# 1) segredos
sudo tar xzf /mnt/hd1/backup/attic-secrets-<data>.tgz -C .

# 2) storage
sudo rsync -aH /mnt/hd1/backup/attic-storage/ /mnt/hd1/data/attic/

# 3) banco (recria do zero — data/postgres é bind mount, não volume)
sudo rm -rf data/postgres
sudo podman-compose up -d attic-db
sleep 10
sudo podman exec -i attic-db pg_restore -U attic -d attic --clean --if-exists < /mnt/hd1/backup/attic-db-<data>.dump

# 4) sobe o servidor
sudo podman-compose up -d
```

> [!TIP]
> Se restaurar **somente** o storage e recriar o banco, a cache nasce com outra
> chave pública e os clientes passam a ver `bad signature`. Nesse caso,
> atualize `trusted-public-keys` no `nixfiles`.

---

## 8. Atualizar a imagem

```bash
cd /home/juca/services/attic
sudo podman-compose pull
sudo podman-compose up -d
sudo podman logs -f attic      # confira as migrações
```

O Attic roda migrações automaticamente ao subir. Para produção, prefira fixar
uma versão (`ghcr.io/zhaofengli/attic:0.1.0`) em vez de `latest`.

---

## 9. Rotação da chave RS256 (tokens)

Só é necessário se a chave vazar.

```bash
cd /home/juca/services/attic

# 1) nova chave PKCS#1
openssl genrsa -traditional 4096 | base64 -w0 > attic-rs256-new.b64
openssl genrsa -traditional 4096 > attic-rs256-new.pem   # se quiser o PEM também
chmod 600 attic-rs256-new.*

# 2) troque ATTIC_SERVER_TOKEN_RS256_SECRET_BASE64 no .env
# 3) recrie o container
sudo podman-compose up -d --force-recreate attic

# 4) gere tokens novos para todas as máquinas e atualize netrc/config.toml
```

Tokens antigos passam a retornar `401`. A **chave pública da cache**
(`homelab:...`) **não muda** — ela fica no banco, não na chave RS256.

---

## 10. Troubleshooting

| Sintoma | Causa provável | Ação |
|---|---|---|
| `401 Unauthorized` no `curl` anônimo | cache privada | use token (`netrc`) ou `attic cache configure --public` |
| `attic` unhealthy / não sobe | Postgres não ficou healthy ou senha divergente | `podman logs attic-db`; confira `POSTGRES_PASSWORD` × `server.toml` |
| `failed to decode RSA key` | chave gerada sem `-traditional` (PKCS#8) | gere de novo com `openssl genrsa -traditional` |
| `bad signature` no cliente | banco recriado → chave pública nova | `attic cache info` e atualize `trusted-public-keys` |
| push lento / CPU alta | zstd `level = 22` em ARM | use `level = 10` |
| `no space left on device` | HD `/mnt/hd1` cheio | `du -sh /mnt/hd1/data/attic`, ajuste retenção/GC |
| porta 4561 não responde na LAN | DNAT ausente | `sudo systemctl restart lxc-portforward.service` |
| containers não sobem no boot | `podman-restart.service` desabilitado | `sudo systemctl enable --now podman-restart.service` |
| permissão negada no storage | exFAT montado com outro `uid` | `chmod 777` na pasta (exFAT não guarda dono) |

Logs úteis:

```bash
sudo podman logs --tail 100 attic
sudo podman logs --tail 100 attic-db
sudo journalctl -u lxc-portforward -n 50     # no Transpeed
```

---

## 11. Segurança

- `.env`, `server.toml`, `attic-rs256*.pem` e `data/` **nunca** vão para o git.
- Tokens são por máquina (`--sub "<host>"`), com validade de 1 ano e escopo
  mínimo (`--pull homelab --push homelab`).
- No cliente, `~/.config/nix/netrc` e `~/.config/attic/config.toml` com modo
  `600`. Para o daemon, `/etc/nix/netrc` (`600`, root).
- A cache guarda apenas derivations e NARs públicos do Nix — não coloque
  segredos em `/nix/store`.
