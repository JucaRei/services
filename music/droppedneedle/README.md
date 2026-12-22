# `DroppedNeedle` — gestão da biblioteca e pedidos (LXC Alpine `10.10.10.230`)

Segundo componente do fluxo de música self-hosted, integrado ao `slskd` na
mesma LXC `10.10.10.230` (Proxmox `soyoz`). Roda com `podman-compose`
rootless, `network_mode: host` e `userns_mode: keep-id`, expondo a UI/API em
`:8688` e acessando o `slskd` em `http://127.0.0.1:5030`.

## Topologia e armazenamento

```text
Soulseek <-> wg0 (OCI) <-> LXC 10.10.10.230
                                  ├─ slskd        :5030 / :5031 / :50300
                                  │   └─ hook FLAC -> Opus 128k VBR
                                  └─ droppedneedle :8688
                                       ├─ /mnt/transpeed1/Music/library
                                       ├─ /mnt/transpeed1/Music/downloads
                                       └─ /mnt/transpeed1/Music/share-temp
```

| Caminho no host | Caminho no container | Uso |
| --- | --- | --- |
| `droppedneedle/config` (local) | `/app/config` | `data_enc.key` (segredo; fica no rootfs da LXC) |
| `droppedneedle/cache` (local) | `/app/cache` | `library.db`, cache de metadados, capas e backups SQLite |
| `droppedneedle/plugins` (local) | `/app/plugins` | plugins instalados |
| `droppedneedle/imports` (local) | `/app/imports` | uploads pendentes de importação |
| `/mnt/transpeed1/Music` (CIFS) | `/data` | bind único com biblioteca, downloads e compartilhamento |

Regras importantes:

- Bancos SQLite e cache nunca podem ficar no CIFS; ficam nos diretórios
  locais `config/`, `cache/`, `plugins/` e `imports/` com `:Z`.
- O CIFS entra em um único bind (`/data`) sem `:Z`.
- `SLSKD_DOWNLOADS_PATH=/data/downloads` aponta para a mesma pasta que o
  `slskd` usa como `/app/downloads`.
- `slskd_incomplete_mount=/data/downloads/incomplete` acompanha o
  `directories.incomplete` do `slskd`.
- A biblioteca do DroppedNeedle é a raiz `Library` em `/data/library`.
- `x-podman: {in_pod: false}` evita o pod padrão do `podman-compose`, que
  conflita com `userns_mode: keep-id` no `podman-compose` 1.2 do LXC.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.yaml` | Serviço Podman rootless com rede host, `keep-id`, healthcheck e volumes locais/CIFS. |
| `.env.example` | Modelo de `TZ` e `MUSIC_BASE_PATH`. O `.env` real não é versionado. |
| `patches/opus-import.patch` | Patch sobre o upstream (`0ad5da8`, v3.5.0) que aceita `.opus` na importação do `slskd` e adapta a receita de qualidade. |
| `cache/`, `config/`, `plugins/`, `imports/` | Diretórios de runtime persistidos (conteúdo ignorado pelo git). |

## Deploy / operação no LXC

No LXC `10.10.10.230`:

```sh
cd ~/workspace/lab/services/droppedneedle

# 1. Criar .env local (TZ e MUSIC_BASE_PATH)
cp -n .env.example .env

# 2. Subir/recriar o container
podman-compose up -d

# 3. Verificar saúde e logs
podman ps
curl -s http://127.0.0.1:8688/health
podman logs -f droppedneedle
```

A imagem usada é a build local `localhost/droppedneedle:3.5.0-opus`, baseada
no upstream v3.5.0 (`0ad5da8`) com `patches/opus-import.patch`. Ela foi
validada com o `slskd` `0.26.2.0`. A autenticação inicial e a configuração do
cliente de download/biblioteca são feitas pela UI em
`http://10.10.10.230:8688` ou pela API v3.

Para reproduzir a imagem em um host com Podman (a LXC de 1 vCPU/1 GiB não
deve compilar Rust):

```sh
git clone https://github.com/DroppedNeedle/DroppedNeedle.git
cd DroppedNeedle && git checkout 0ad5da8
git apply /caminho/para/services/droppedneedle/patches/opus-import.patch

# Build completa (frontend + Rust + ffmpeg enxuto) e transporte para a LXC
podman build --isolation chroot --network host \
  --build-arg CARGO_PROFILE=release \
  -t localhost/droppedneedle:3.5.0-opus .
podman save -o /tmp/droppedneedle-3.5.0-opus.tar \
  localhost/droppedneedle:3.5.0-opus
scp /tmp/droppedneedle-3.5.0-opus.tar juca@10.10.10.230:/tmp/

# Na LXC 230
podman load -i /tmp/droppedneedle-3.5.0-opus.tar
cd ~/workspace/lab/services/droppedneedle
podman-compose up -d
```

Ao atualizar o banco/cache existente, faça backup de `cache/` e `config/`
antes de recriar o container. O patch foi validado com `cargo test
--release -p droppedneedle-acquire --lib` (138 testes) e
`cargo test --release -p droppedneedle-catalog --lib
tiers_follow_the_acquisition_bands`; um Opus 128k VBR real mediu
`bitrate_kbps=125` no `HeaderInfo`, acima do limiar de 112 kbps.

O primeiro admin foi criado no deploy; credenciais iniciais ficam apenas no
servidor em `admin-credentials.txt` (permissão `600`, não versionar). A chave
de API do `slskd` usada pelo DroppedNeedle está em
`slskd/config/slskd.yml` (`web.authentication.api_keys.droppedneedle`).

## Integração com o slskd

Configuração validada com `POST /api/v3/settings/download-client/test`:

- Cliente: `slskd` habilitado em `http://127.0.0.1:5030`
- Autenticação: `X-API-Key` com `role: readwrite` e `cidr: 127.0.0.1/32,::1/128`
- `downloads_subpath`: vazio
- `slskd_incomplete_mount`: `/data/downloads/incomplete`
- Raiz de biblioteca: `/data/library`, política `automatic`
- Script de nomes de importação: padrão com `.{ext}`, preservando `.opus`

### Fluxo FLAC → Opus na importação

O `slskd` baixa o `.flac` em `/data/downloads` (`/app/downloads` no
container do `slskd`). O hook `slskd/config/scripts/flac2opus.sh` converte o
arquivo **no mesmo diretório** para `.opus` 128k VBR, valida com `ffprobe`,
remove o `.flac` somente após o `mv` atômico do `.opus` validado e limpa
diretórios vazios. O `.opus` permanece em `/data/downloads`; não há conversão
posterior para `.m4a`.

O patch `patches/opus-import.patch` adapta o DroppedNeedle para esse fluxo:

- `slskd/locate.rs`: um nome remoto `.flac` resolve para o `.opus` local
  correspondente; arquivos ocultos (temporários `.flac2opus.*` e
  `.opus.tmp.*`) são ignorados; a checagem de tamanho anunciado do FLAC não
  se aplica ao Opus convertido.
- `sources.rs`: `locate_files` reporta `size: None` para convertidos (assim
  `SizesMatch` não compara bytes do FLAC remoto com os do Opus local) e a
  limpeza `discard_records` remove o `.opus` convertido sem exigir o tamanho
  remoto.
- `landing/specs.rs`: as pastas do nome remoto `.flac` continuam servindo de
  evidência para o arquivo local `.opus`.
- `landing/quality.rs` e `catalog/src/local/services.rs`: Opus VBR é mapeado
  para as faixas MP3 equivalentes (`>=112` kbps → `mp3_320`, `>=80` →
  `mp3_256`, `>=48` → `mp3_192`, abaixo disso `low`). Com a política atual
  (`quality_min=mp3_320`, receita com `{flac, hi_res}` e
  `{mp3, 320_plus, min 320}`), um Opus 128k VBR mede ~125 kbps e entra na
  faixa `mp3_320`, sendo aceito tanto por `QualityAllowed`/`UpgradeFloor`
  quanto por `RecipeListed`. Não foi criado um `RecipeFormat::Opus`.
- O formato `.opus` é preservado na importação e no tagueamento; o
  DroppedNeedle não converte para `.m4a`.

O fluxo foi testado ponta a ponta na LXC 230: solicitação no DroppedNeedle →
download FLAC no `slskd` → hook gera `.opus` em `downloads` → importação e
tagueamento em `/data/library`. A biblioteca compartilhada em `share-temp`
tem os 112 FLACs convertidos in-place para `.opus` 128k VBR, mantendo os
`.m4a`, `.mp3` e `playlist.m3u` existentes.

## Portas e rede

- `8688/tcp`: UI e API v3 do DroppedNeedle (host network; expor/mapear na
  OCI somente se necessário).
- `127.0.0.1:5030`: API do `slskd`, mesma LXC.
- `50300/tcp`: escuta Soulseek do `slskd` (DNAT na OCI para `10.10.10.230`).

## Memória e posicionamento

Medição no LXC (1 vCPU, ~1 GiB RAM + 1 GiB swap): `slskd` ~150 MB RSS e
DroppedNeedle ~140 MB RSS, ambos saudáveis. Recomendação: manter os dois no
Proxmox/LXC `10.10.10.230`; o Transpeed (`10.10.10.66`) é ARM com pouca RAM
e não deve rodar esses serviços. Se a demanda crescer, criar uma LXC/VM
separada no Proxmox com mais CPU/RAM em vez de migrar para o Transpeed.
# `DroppedNeedle` — gestão da biblioteca e pedidos (LXC Alpine `10.10.10.230`)

Segundo componente do fluxo de música self-hosted, integrado ao `slskd` na
mesma LXC `10.10.10.230` (Proxmox `soyoz`). Roda com `podman-compose`
rootless, `network_mode: host` e `userns_mode: keep-id`, expondo a UI/API em
`:8688` e acessando o `slskd` em `[http://127.0.0.1:5030](http://127.0.0.1:5030)`.

## Topologia e armazenamento

```text
Soulseek <-> wg0 (OCI) <-> LXC 10.10.10.230
                                  ├─ slskd        :5030 / :5031 / :50300
                                  │   └─ hook FLAC -> Opus 128k VBR
                                  └─ droppedneedle :8688
                                       ├─ /mnt/transpeed1/Music/library
                                       ├─ /mnt/transpeed1/Music/downloads
                                       └─ /mnt/transpeed1/Music/share-temp
```

| Caminho no host | Caminho no container | Uso |
| --- | --- | --- |
| `droppedneedle/config` (local) | `/app/config` | `data_enc.key` (segredo; fica no rootfs da LXC) |
| `droppedneedle/cache` (local) | `/app/cache` | `library.db`, cache de metadados, capas e backups SQLite |
| `droppedneedle/plugins` (local) | `/app/plugins` | plugins instalados |
| `droppedneedle/imports` (local) | `/app/imports` | uploads pendentes de importação |
| `/mnt/transpeed1/Music` (CIFS) | `/data` | bind único com biblioteca, downloads e compartilhamento |

Regras importantes:

- Bancos SQLite e cache nunca podem ficar no CIFS; ficam nos diretórios
  locais `config/`, `cache/`, `plugins/` e `imports/` com `:Z`.
- O CIFS entra em um único bind (`/data`) sem `:Z`.
- `SLSKD_DOWNLOADS_PATH=/data/downloads` aponta para a mesma pasta que o
  `slskd` usa como `/app/downloads`.
- `slskd_incomplete_mount=/data/downloads/incomplete` acompanha o
  `directories.incomplete` do `slskd`.
- A biblioteca do DroppedNeedle é a raiz `Library` em `/data/library`.
- `x-podman: {in_pod: false}` evita o pod padrão do `podman-compose`, que
  conflita com `userns_mode: keep-id` no `podman-compose` 1.2 do LXC.
- Com `userns_mode: keep-id`, mantenha o dono das pastas locais (`config/`,
  `cache/`, `plugins/`, `imports/`) como `juca:juca` (UID/GID `1000:1000` real
  do host); não use `podman unshare chown -R 1000:1000`.
- A interface `eth0` da LXC precisa estar com `mtu 1380` (por conta do túnel
  WireGuard `wg0` na OCI) para evitar timeout de handshake TLS ao acessar o
  GitHub.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.yaml` | Serviço Podman rootless com rede host, `keep-id`, healthcheck e volumes locais/CIFS. |
| `build.sh` | Clona o upstream (`0ad5da8`), aplica o patch Opus e compila a imagem limitando CPU (80%) e RAM (85%). |
| `.env.example` | Modelo de `TZ` e `MUSIC_BASE_PATH`. O `.env` real não é versionado. |
| `patches/opus-import.patch` | Patch sobre o upstream (`0ad5da8`, v3.5.0) que aceita `.opus` na importação do `slskd` e adapta a receita de qualidade. |
| `cache/`, `config/`, `plugins/`, `imports/` | Diretórios de runtime persistidos (conteúdo ignorado pelo git). |

## Deploy / operação no LXC

No LXC `10.10.10.230`:

```sh
cd /home/juca/workspace/lab/services/music/droppedneedle

# 1. Criar .env local (TZ e MUSIC_BASE_PATH)
cp -n .env.example .env

# 2. Build direto no server (clona, aplica patch e limita CPU/RAM)
chmod +x build.sh
./build.sh

# 3. Subir/recriar o container
podman-compose up -d

# 4. Verificar saúde e logs
podman ps
curl -s http://127.0.0.1:8688/health
podman logs -f droppedneedle
```

A imagem usada é a build local `localhost/droppedneedle:3.5.0-opus`, baseada
no upstream v3.5.0 (`0ad5da8`) com `patches/opus-import.patch`. Ela foi
validada com o `slskd` `0.26.2.0`. A autenticação inicial e a configuração do
cliente de download/biblioteca são feitas pela UI em
`[http://10.10.10.230:8688](http://10.10.10.230:8688)` ou pela API v3.

O script `build.sh` automatiza o build direto no servidor usando
`nice -n 15 ionice -c 3`, `--cpus` (80%), `--memory` (85%), `--memory-swap`
(150%) e `CARGO_BUILD_JOBS` proporcional às vCPUs (mínimo `1`). Caso o Podman
rootless no Alpine reclame de falta de delegação cgroup v2 para `--cpus`,
`--memory` ou `--memory-swap`, remova essas três flags mantendo `nice`,
`ionice` e `CARGO_BUILD_JOBS=1`.

### OpenRC (autostart e healthcheck)

Como o Alpine Linux usa **OpenRC** (sem `systemd --user`), os healthchecks do
Podman rootless permanecem como `(starting)` até serem executados manualmente
ou via `cron`.

- **Healthcheck automático via `crontab` do usuário `juca`:**
  ```cron
  */2 * * * * podman healthcheck run slskd droppedneedle >/dev/null 2>&1
  ```
  *(Garanta que o `crond` esteja ativo: `sudo rc-update add crond default && sudo rc-service crond start`.)*

- **Autostart no boot via `/etc/local.d/music-stack.start`:**
  ```sh
  rc-update add local default
  cat <<'EOF' > /etc/local.d/music-stack.start
  #!/bin/sh
  sleep 5
  su - juca -c '
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
    cd /home/juca/workspace/lab/services/music/slskd && podman-compose up -d
    cd /home/juca/workspace/lab/services/music/droppedneedle && podman-compose up -d
  '
  EOF
  chmod +x /etc/local.d/music-stack.start
  ```

Ao atualizar o banco/cache existente, faça backup de `cache/` e `config/`
antes de recriar o container. O patch foi validado com `cargo test
--release -p droppedneedle-acquire --lib` (138 testes) e
`cargo test --release -p droppedneedle-catalog --lib
tiers_follow_the_acquisition_bands`; um Opus 128k VBR real mediu
`bitrate_kbps=125` no `HeaderInfo`, acima do limiar de 112 kbps.

O primeiro admin foi criado no deploy; credenciais iniciais ficam apenas no
servidor em `admin-credentials.txt` (permissão `600`, não versionar). A chave
de API do `slskd` usada pelo DroppedNeedle está em
`slskd/config/slskd.yml` (`web.authentication.api_keys.droppedneedle`).

## Integração com o slskd

Configuração validada com `POST /api/v3/settings/download-client/test`:

- Cliente: `slskd` habilitado em `[http://127.0.0.1:5030](http://127.0.0.1:5030)`
- Autenticação: `X-API-Key` com `role: readwrite` e `cidr: 127.0.0.1/32,::1/128`
- `downloads_subpath`: vazio
- `slskd_incomplete_mount`: `/data/downloads/incomplete`
- Raiz de biblioteca: `/data/library`, política `automatic`
- Script de nomes de importação: padrão com `.{ext}`, preservando `.opus`

### Fluxo FLAC → Opus na importação

O `slskd` baixa o `.flac` em `/data/downloads` (`/app/downloads` no
container do `slskd`). O hook `slskd/config/scripts/flac2opus.sh` converte o
arquivo **no mesmo diretório** para `.opus` 128k VBR, valida com `ffprobe`,
remove o `.flac` somente após o `mv` atômico do `.opus` validado e limpa
diretórios vazios. O `.opus` permanece em `/data/downloads`; não há conversão
posterior para `.m4a`.

O patch `patches/opus-import.patch` adapta o DroppedNeedle para esse fluxo:

- `slskd/locate.rs`: um nome remoto `.flac` resolve para o `.opus` local
  correspondente; arquivos ocultos (temporários `.flac2opus.*` e
  `.opus.tmp.*`) são ignorados; a checagem de tamanho anunciado do FLAC não
  se aplica ao Opus convertido.
- `sources.rs`: `locate_files` reporta `size: None` para convertidos (assim
  `SizesMatch` não compara bytes do FLAC remoto com os do Opus local) e a
  limpeza `discard_records` remove o `.opus` convertido sem exigir o tamanho
  remoto.
- `landing/specs.rs`: as pastas do nome remoto `.flac` continuam servindo de
  evidência para o arquivo local `.opus`.
- `landing/quality.rs` e `catalog/src/local/services.rs`: Opus VBR é mapeado
  para as faixas MP3 equivalentes (`>=112` kbps → `mp3_320`, `>=80` →
  `mp3_256`, `>=48` → `mp3_192`, abaixo disso `low`). Com a política atual
  (`quality_min=mp3_320`, receita com `{flac, hi_res}` e
  `{mp3, 320_plus, min 320}`), um Opus 128k VBR mede ~125 kbps e entra na
  faixa `mp3_320`, sendo aceito tanto por `QualityAllowed`/`UpgradeFloor`
  quanto por `RecipeListed`. Não foi criado um `RecipeFormat::Opus`.
- O formato `.opus` é preservado na importação e no tagueamento; o
  DroppedNeedle não converte para `.m4a`.

O fluxo foi testado ponta a ponta na LXC 230: solicitação no DroppedNeedle →
download FLAC no `slskd` → hook gera `.opus` em `downloads` → importação e
tagueamento em `/data/library`. A biblioteca compartilhada em `share-temp`
tem os 112 FLACs convertidos in-place para `.opus` 128k VBR, mantendo os
`.m4a`, `.mp3` e `playlist.m3u` existentes.

## Portas e rede

- `8688/tcp`: UI e API v3 do DroppedNeedle (host network; expor/mapear na
  OCI somente se necessário).
- `127.0.0.1:5030`: API do `slskd`, mesma LXC.
- `50300/tcp`: escuta Soulseek do `slskd` (DNAT na OCI para `10.10.10.230`).

## Memória e posicionamento

Medição no LXC (1 vCPU, ~1 GiB RAM + 1 GiB swap): `slskd` ~150 MB RSS e
DroppedNeedle ~140 MB RSS, ambos saudáveis. Recomendação: manter os dois no
Proxmox/LXC `10.10.10.230`; o Transpeed (`10.10.10.66`) é ARM com pouca RAM
e não deve rodar esses serviços. Se a demanda crescer, criar uma LXC/VM
separada no Proxmox com mais CPU/RAM em vez de migrar para o Transpeed.