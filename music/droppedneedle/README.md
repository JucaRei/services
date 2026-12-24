# `DroppedNeedle` — gestão da biblioteca e pedidos (LXC Alma `player` `10.10.10.66`)

Segundo componente do fluxo de música self-hosted. Após a migração de
2026-12-23 roda na LXC Alma `player` (`10.10.10.66`, Transpeed), com Podman
rootful (`network_mode: host`, `userns_mode: keep-id`), expondo a UI/API em
`:8688` e acessando o `slskd` da LXC `10.10.10.230` em
`http://10.10.10.230:5030`. O procedimento original de build/runtime na LXC
230 (Alpine) permanece descrito abaixo como histórico.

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
| `Dockerfile.slim` | Build multi-stage enxuto (sem `cargo-about`/`notices`, `PLUGIN_PYTHON=0`, `strip` nos binários). |
| `build.sh` | Faz shallow fetch do upstream (`0ad5da8`), aplica o patch Opus e compila usando `Dockerfile.slim` limitando CPU (80%) e RAM (85%). |
| `.env.example` | Modelo de `TZ` e `MUSIC_BASE_PATH`. O `.env` real não é versionado. |
| `patches/opus-import.patch` | Patch sobre o upstream (`0ad5da8`, v3.5.0) que aceita `.opus` na importação do `slskd` e adapta a receita de qualidade. |
| `cache/`, `config/`, `plugins/`, `imports/` | Diretórios de runtime persistidos (conteúdo ignorado pelo git). |

## Deploy / operação no LXC

> **Build recomendado no host, não na LXC.** A LXC tem 1 vCPU e as tentativas
> de build direto nela (`build.sh` + `Dockerfile.slim`) travaram no stage de
> frontend (`pnpm run build`) deixando imagens dangling — ver
> [`../NOTES.md`](../NOTES.md) §3.5/§5. Compile no host/desktop e transporte a
> imagem; use `build.sh` na LXC só como último recurso.
> Estado completo, migração de runtime e prompts de handoff:
> [`../NOTES.md`](../NOTES.md).

```sh
# HOST (onde há CPU/RAM; clone fora de /tmp, que é tmpfs volátil)
mkdir -p ~/dn-build && cd ~/dn-build && rm -rf src && git init -q src && cd src
git remote add origin https://github.com/DroppedNeedle/DroppedNeedle.git
git fetch --depth 1 origin v3.5.0 && git checkout -q FETCH_HEAD
git apply ~/workspace/lab/services/music/droppedneedle/patches/opus-import.patch
cp ~/workspace/lab/services/music/droppedneedle/Dockerfile.slim ./Dockerfile.slim
podman build --isolation chroot --network host \
  --build-arg CARGO_PROFILE=release --build-arg CARGO_BUILD_JOBS=4 \
  --build-arg PLUGIN_PYTHON=0 \
  -f Dockerfile.slim -t localhost/droppedneedle:3.5.0-opus .
podman save -o ~/dn-build/droppedneedle-3.5.0-opus.tar localhost/droppedneedle:3.5.0-opus
scp ~/dn-build/droppedneedle-3.5.0-opus.tar juca@10.10.10.230:/tmp/
```

No LXC `10.10.10.230`:

```sh
podman load -i /tmp/droppedneedle-3.5.0-opus.tar
cd /home/juca/workspace/lab/services/music/droppedneedle

# 1. Criar .env local (TZ e MUSIC_BASE_PATH) — só na primeira vez;
#    numa migração de ~/workspace/lab/services/droppedneedle/ (pasta antiga,
#    pré-music/), copiar .env, admin-credentials.txt, config/ e cache/ ANTES
#    de subir, com backup tarball e conferência por md5 — ver NOTES.md §6.
#    Subir com cache/config vazios cria um banco novo e perde o existente.
cp -n .env.example .env

# 2. Subir/recriar o container
podman-compose up -d

# 3. Verificar saúde e logs
podman ps
curl -s [http://127.0.0.1:8688/health](http://127.0.0.1:8688/health)
podman logs -f droppedneedle
```

A imagem usada é a build local `localhost/droppedneedle:3.5.0-opus`, baseada
no upstream v3.5.0 (`0ad5da8`; a tag atual `v3.5.0` é `e54e8b8` e o patch
aplica limpo nela) com `patches/opus-import.patch`. Ela foi
validada com o `slskd` `0.26.2.0`. A autenticação inicial e a configuração do
cliente de download/biblioteca são feitas pela UI em
`http://10.10.10.230:8688`, `https://droppedneedle.home.lan` (Caddy do gateway, TLS interno) ou pela API v3.

O script `build.sh` automatiza o build direto no servidor usando
`nice -n 15 ionice -c 3`, `--cpu-period` / `--cpu-quota` (80% da CPU),
`--memory` (85% da RAM), `--memory-swap` (150%) e `CARGO_BUILD_JOBS`
proporcional às vCPUs (mínimo `1`). **Ele para o `slskd` durante o build** e
só o religa no `trap EXIT` — build interrompido deixa o `slskd` parado
(religue com `podman start slskd`). Caso o Podman rootless no Alpine reclame
de falta de delegação cgroup v2 para `--cpu-period`, `--cpu-quota`, `--memory`
ou `--memory-swap`, remova essas quatro flags mantendo `nice`, `ionice` e
`CARGO_BUILD_JOBS=1`.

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
--release -p droppedneedle-acquire --lib` (140 testes) e
`cargo test --release -p droppedneedle-catalog --lib
tiers_follow_the_acquisition_bands`; um Opus 128k VBR real mediu
`bitrate_kbps=125` no `HeaderInfo`, acima do limiar de 112 kbps.

O primeiro admin foi criado no deploy; credenciais iniciais ficam apenas no
servidor em `admin-credentials.txt` (permissão `600`, não versionar). A chave
de API do `slskd` usada pelo DroppedNeedle está em
`slskd/config/slskd.yml` (`web.authentication.api_keys.droppedneedle`).

## Integração com o slskd

Configuração validada com `POST /api/v3/settings/download-client/test`:

- Cliente: `slskd` habilitado em `http://10.10.10.230:5030` (DN na player)
- Autenticação: `X-API-Key` com `role: readwrite` e `cidr:
  127.0.0.1/32,::1/128,10.10.10.66/32,10.89.0.0/24`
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
- `sources.rs`/`slskd/locate.rs`: enquanto o hook ainda converte (temporários
  ocultos `.flac2opus.*.tmp`/`.opus.tmp.*.opus` nas pastas da task) e faltam
  arquivos, `locate_files` reporta **nada** — a landing defere (paciente, até
  `MAX_LANDING_WAITS=20` passes) em vez de importar o prefixo já convertido.
  Sem isso, um álbum FLAC grande importava parcial (`tracks_missing`) num
  host lento. Validado no E2E real: 15/15 faixas importadas.
- `landing/specs.rs`: as pastas do nome remoto `.flac` continuam servindo de
  evidência para o arquivo local `.opus`.
- `landing/quality.rs` e `catalog/src/local/services.rs`: Opus VBR é mapeado
  para as faixas MP3 equivalentes (`>=112` kbps → `mp3_320`, `>=80` →
  `mp3_256`, `>=48` → `mp3_192`, abaixo disso `low`); WAV/APE/WV leem pelas
  entradas FLAC; M4A com bit depth (ALAC) também lê como FLAC/lossless e
  M4A/AAC sem bit depth lê pela faixa MP3. Com a receita atual
  `[flac hi_res, mp3 320_plus (>=320), mp3 custom 256–319]` (o
  `quality_min` derivou para `mp3_256`), FLAC é sempre a primeira escolha;
  sem FLAC, aceita MP3 320 / M4A / MP3 256 — e o hook converte tudo para
  Opus 128k VBR (~125 kbps), que cai na faixa `mp3_320`, satisfazendo
  `QualityAllowed`, `UpgradeFloor` e `RecipeListed`. Não foi criado um
  `RecipeFormat::Opus`.
- O hook também converte MP3/M4A/WAV/APE/WV→Opus e apaga o original (só o
  `.opus` fica); o locator e `remote_folders` do patch mapeiam todas essas
  extensões remotas para o `.opus` local. Validado em E2E real: álbum MP3 320
  (`Within Temptation – The Unforgiving`) importou 15/15 como `.opus` com
  tags do DN.
- O formato `.opus` é preservado na importação e no tagueamento; o
  DroppedNeedle não converte para `.m4a`.

O fluxo foi testado ponta a ponta na LXC 230: solicitação no DroppedNeedle →
download FLAC (ou MP3/M4A na falta de FLAC) no `slskd` → hook gera `.opus`
em `downloads` → importação e tagueamento em `/data/library`. A biblioteca
compartilhada em `share-temp` tem os 112 FLACs convertidos in-place para
`.opus` 128k VBR, mantendo os `.m4a` (41), `.mp3` (2) e `playlist.m3u`.

### Jellyfin e Navidrome

- O **Jellyfin** desta casa é **só para vídeos** (NanoPi/gateway, shares de
  filmes/séries/animes) — não escaneia a library de música.
- O **Navidrome** (streaming de música) vai para uma **LXC AlmaLinux no
  Transpeed** (`10.10.10.66`); ver [`../navidrome/README.md`](../navidrome/README.md).

## Portas e rede

- `8688/tcp`: UI e API v3 do DroppedNeedle na LXC `player`
  (`10.10.10.66`; publicada via DNAT do host + Caddy na porta 443).
- `10.10.10.230:5030`: API do `slskd` na LXC 230 (porta publicada pelo
  Gluetun).
- `50300/tcp`: escuta Soulseek do `slskd`; na OCI o `DNAT` das portas
  `50300/50301` aponta para `10.66.66.7` (entrada em `tun0` do Gluetun).
- Rota do Soulseek: **Gluetun ativo** na LXC 230 com peer dedicado
  `10.66.66.7/32` na `wg0` da OCI (túnel aninhado; ver
  [`../slskd/README.md`](../slskd/README.md)).

## Memória e posicionamento

Medição no LXC (1 vCPU, ~5,6 GiB RAM + 5,6 GiB swap na LXC 230 atual):
`slskd` ~150 MB RSS e DroppedNeedle ~140 MB RSS, ambos saudáveis.
Recomendação: manter os dois no Proxmox/LXC `10.10.10.230`; o Transpeed
(`10.10.10.66`, ARM, 3,8 GiB) recebe o Navidrome em LXC Alma separada. Se a
demanda crescer, criar uma LXC/VM separada no Proxmox com mais CPU/RAM em
vez de migrar para o Transpeed.
