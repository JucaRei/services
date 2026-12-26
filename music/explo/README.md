# `Explo` — descoberta de playlists no ListenBrainz + download via `slskd` (LXC `player`)

O Explo complementa a stack de música com playlists personalizadas do
ListenBrainz (Weekly Exploration, Weekly Jams, Daily Jams e playlists
customizadas). Roda na **LXC `player`** (Transpeed, ARM64) como container
Podman rootful dentro da LXC, com `network_mode: host` (`:7288`). A UI é
publicada por DNAT no host (`:7288`) e TLS interno do Caddy em
`https://explo.home.lan`.

> **Estado (2026-12-25):** **implantado e saudável na LXC `player`**.
> - Container `explo` (`Up`, healthcheck `healthy`) com a imagem ARM64
>   `localhost/explo:1.2.0-opus-arm64` (upstream `v1.2.0` + patch Opus).
> - Compose em `/opt/explo/docker-compose.yaml` (cópia de
>   [`docker-compose.player.yaml`](docker-compose.player.yaml)).
> - UI autenticada em `http://10.10.10.66:7288` e
>   `https://explo.home.lan`; login e `/api/ui/auth/status` (401 sem sessão)
>   validados.
> - Navidrome: usuário de serviço admin dedicado `explo` criado; senha só em
>   `/opt/explo/state/.env`. `--refresh-only` executa `startScan` com sucesso
>   (`library refresh triggered`).
> - `slskd`: chave de API própria `explo` adicionada ao `slskd.yml` real da
>   LXC 230 (CIDR com `10.10.10.66/32`, `10.0.3.179/32`, `10.10.10.230/32`,
>   `10.89.0.0/24`), `slskd` reiniciado (`/health` 200) e API validada a partir
>   da `player` (HTTP 200).
> - Caddy: bloco `explo.home.lan` → `10.10.10.66:7288` aplicado no `harden` e
>   recarregado; DNAT `:7288` aplicado no host Transpeed (unit
>   `lxc-player-nat.service`).
> - ListenBrainz configurado em 2026-12-25 (`LISTENBRAINZ_USER=krazer` e token
>   validado na API, `validate-token` 200; `wizard_complete=true`), mas a
>   conta ainda tem pouco histórico no ListenBrainz: `listen-count=20`,
>   `createdfor` veio `playlist_count=0` e recomendações/top recordings
>   responderam `204`. O piloto `weekly-exploration` só terá playlist depois
>   que o LB gerar uma (ou usar playlist importada/`LISTENBRAINZ_DISCOVERY=api`).
>   O **Navidrome** já foi ligado ao ListenBrainz para o usuário `juca`
>   (`PUT /api/listenbrainz/link` com o token do `krazer` → `status=true`), então
>   os próximos scrobbles do Navidrome alimentam o `krazer` automaticamente;
>   para destravar Weekly Exploration/Jams sem esperar semanas, importe o
>   histórico antigo em `https://listenbrainz.org/settings/import/` (Spotify/Last.fm).
> - **Isolamento e exportação (2026-12-26):** `run-playlist.sh` (janela
>   exclusiva pausa o DroppedNeedle) implantado e validado; `export-to-library.sh`
>   implantado/testado (`--dry-run`, `--starred-only`, move real e rollback de
>   uma faixa real em `library/explo` → `library/<Artist>/<Album>/`); timer
>   systemd criado **desabilitado** até aprovação do piloto. Ainda **não** há
>   download real de playlist do Explo nem agendamento habilitado.
> - **Pendências:** histórico/playlist gerada no ListenBrainz (bloqueia
>   `weekly-exploration` no modo `playlist`), rodar `weekly-exploration
>   --download-mode=skip` e depois uma única faixa via `run-playlist.sh` antes
>   de habilitar agenda. O conflito DN×Explo na fila `downloads` está
>   endereçado pelo wrapper de janela exclusiva (ver seção abaixo), mas
>   downloads disparados pela UI fora do wrapper ainda devem ser evitados até
>   o piloto.

O `slskd` continua com o hook global que converte **apenas lossless**
(`.flac/.wav/.ape/.wv` e `.m4a` ALAC) para **Opus 256k VBR** (SoX 48 kHz) e
remove o original; `.mp3`/`.m4a` AAC ficam intactos. O Explo foi adaptado para localizar
e mover esse `.opus` em vez de tentar mover o nome/extensão original anunciado
pelo Soulseek.

## Topologia

```text
ListenBrainz (recomendações)
        │
        ▼
Explo :7288 (LXC player, Podman rootful, host net da LXC)
  ├─ /data   = /mnt/hd1/Music/library/explo (exFAT no host Transpeed, sem :Z)
  ├─ /slskd  = /mnt/hd1/Music/downloads (exFAT no host Transpeed, sem :Z)
  ├─ /opt/explo/state (rootfs da LXC: .env runtime, cache, logs, capas)
  ├─ API slskd: http://10.10.10.230:5030 (Gluetun, LXC 230)
  └─ Subsonic/Navidrome: http://127.0.0.1:4533 (mesma LXC player)
                             │
slskd (Gluetun) → downloads/<pasta> (CIFS na 230 = /mnt/hd1/Music/downloads)
                                 │ hook flac2opus.sh → .opus
                                 ▼
Explo monitora a fila, aguarda o hook e move o .opus ─────┐
                                                          ▼
Navidrome (player) escaneia /mnt/hd1/Music/library (inclui explo/)

Publicação: host Transpeed DNAT :7288 → 10.0.3.179:7288
            + Caddy do harden: https://explo.home.lan → 10.10.10.66:7288
```

## Adaptação Opus (`patches/opus-migration.patch`)

Base: Explo **`v1.2.0`** (commit `51449865c526c88f05b246b4d2447efc204854d2`).
O patch versionado altera/inclui:

- `src/downloader/opus_local.go` (novo): `resolveDownloadedFile` resolve o
  nome remoto reportado pelo slskd para o arquivo local após o hook:
  - extensões convertíveis (`.flac`, `.mp3`, `.m4a`, `.wav`, `.ape`, `.wv`,
    case-insensitive) viram `<stem>.opus`;
  - se o original ainda existe **ou** há temporário oculto do hook
    (`.<name>.flac2opus.*.tmp` / `.<stem>.opus.tmp.*.opus`), retorna
    `LocalFilePending` — não marca a faixa como presente nem limpa a fila;
  - se só o `.opus` final existe, retorna `LocalFileReady` com o nome `.opus`;
  - `.opus`/`.ogg` nativos passam como estão; ausência de ambos = `LocalFileMissing`.
    O patch aceita `.opus` nativo, mas o filtro padrão de extensões não o
    inclui (com `MIN_BITRATE=256`, Opus típico de 128–192 kbps seria
    descartado); o padrão baixa FLAC/MP3/M4A/WAV/APE/WV e o hook gera Opus.
- `src/downloader/monitor.go`: no fluxo `slskd`, o monitor aguarda a conversão
  (sem `Cleanup` prematuro), respeita `SLSKD_CONVERT_TIMEOUT` (fallback para
  `SLSKD_STALL_DURATION`), só marca `track.Present=true` após `MoveDownload`
  bem-sucedido; em falha/timeout/arquivo ausente marca a faixa como skipped e
  faz cleanup, evitando playlist com faixa quebrada.
- `src/downloader/slskd.go` + `src/config/config.go`: `MoveDownload` resolve o
  arquivo local antes de copiar/mover e atualiza `track.File` para `.opus`
  (inclusive com `PATH_TEMPLATE`); novo `SLSKD_CONVERT_TIMEOUT` (minutos,
  padrão `15`).
- `src/downloader/opus_local_test.go` (novo): testes unitários da resolução
  (pending/ready/missing, temporários ocultos, extensões, Unicode), da
  preferência por `.opus` no `MoveDownload`/path template e do monitor
  (espera conversão, timeout, falha de move sem marcar `Present`).
- `sample.env` e `src/web/sample.env`: documentam `SLSKD_CONVERT_TIMEOUT`.

Validação local (desktop, Go 1.25 em container):

```sh
podman run --rm --network host -v /caminho/explo-src:/src -w /src \
  docker.io/library/golang:1.25-alpine go test ./src/downloader/...
# ok explo/src/downloader
```

> O `Dockerfile` upstream usa tags móveis (`node:20-alpine`,
> `golang:1.25-alpine`, `python:3.12-alpine`) e o `docker/start.sh` executa
> `pip install --upgrade yt-dlp` no boot e agenda atualização por cron. A
> imagem ARM64 montada localmente usa a runtime oficial `v1.2.0` **pinada por
> digest** e troca só o binário `/opt/explo/explo`; o `yt-dlp` ainda pode
> mudar no boot. O stack está configurado só com `slskd` (sem YouTube). Se
> YouTube for habilitado no futuro, validar o `yt-dlp` antes e considerar
> fixar dependências/desabilitar o update automático.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.player.yaml` | **Em uso na LXC `player`** (cópia em `/opt/explo/docker-compose.yaml`): Podman rootful na LXC, `in_pod: false`, host net, `:7288`, `./state:/opt/explo/state:Z`, `/mnt/hd1/Music/library/explo:/data` e `/mnt/hd1/Music/downloads:/slskd` (exFAT sem `:Z`), healthcheck Python, UI autenticada. |
| `docker-compose.yaml` | Variante x86 para a LXC 230 (rootless, CIFS); mantida como referência, **não é a implantada**. |
| `.env.example` | Modelo do `.env` do Compose (`TZ`, `EXPLO_UI_USERNAME`/`EXPLO_UI_PASSWORD`); segredos reais só na LXC (`/opt/explo/.env`, `600`). |
| `explo.env.example` | Modelo do `.env` de runtime em `state/.env` (ListenBrainz, Subsonic/Navidrome, slskd, extensões/timeout). Sem tokens/senhas reais. |
| `build-player.sh` | Build híbrido no desktop para ARM64: frontend (node) + binário Go `GOARCH=arm64` em containers x86, imagem final `localhost/explo:1.2.0-opus-arm64` sobre a runtime oficial arm64 pinada por digest; `--save` gera tar. |
| `build.sh` | Build x86 antigo (`localhost/explo:1.2.0-opus`) para a LXC 230; referência. |
| `patches/opus-migration.patch` | Patch contra o Explo `v1.2.0` (resolução `.opus`, espera/timeout, cleanup seguro, testes). |
| `scripts/run-playlist.sh` | Wrapper de **janela exclusiva**: lock, pré-checagem (fila slskd vazia + DN sem task `downloading`/`processing`), pausa o container `droppedneedle`, roda o Explo CLI (`--playlist`/`--download-mode`) e sempre despausa no fim. |
| `scripts/export-to-library.sh` | Exporta faixas de `library/explo` para `library/<Artist>/<Album>/` por rename atômico; modos `--dry-run`, `--all`, `--track`, `--artist`, `--starred-only`, `--min-age-days`, `--no-scan`; trata duplicados (idêntico remove origem; diferente = conflito sem sobrescrever), limpa dirs vazios e dispara `startScan` do Navidrome + `SIGHUP` no `bliss-bridge`. |
| `systemd/explo-export.service` + `.timer` | Timer diário opcional (`--all --starred-only --min-age-days 7`); instalado na player **desabilitado/inativo** até aprovação do piloto. |
| `state/` | Runtime local (`.env`, `data/`, cache, logs). Conteúdo ignorado pelo git; só `.gitkeep` versionado. |

## Como foi construída a imagem ARM64 (`build-player.sh`)

O desktop não tem `binfmt`/qemu ARM64 utilizável e a regra é **não compilar
Go/frontend na TV Box**. Fluxo usado (tudo no desktop):

1. Clone do upstream no commit fixado + `git apply` do patch Opus.
2. `podman run node:20-alpine` (x86) → `npm ci && VITE_VERSION=v1.2.0-opus
   npm run build` (saída estática embutida no binário).
3. `podman run golang:1.25-alpine` com `CGO_ENABLED=0 GOOS=linux GOARCH=arm64`
   → `explo-arm64` estático.
4. Imagem final `FROM ghcr.io/lumepart/explo:v1.2.0@sha256:59d16de0...`
   (manifest arm64) + `COPY explo-arm64 /opt/explo/explo`. Nada é compilado
   na LXC; a TV Box só faz `podman load`, `podman-compose up -d` e executa.

Uso:

```sh
cd music/explo
./build-player.sh --save
# gera localhost/explo:1.2.0-opus-arm64 e ~/explo-player-build/explo-1.2.0-opus-arm64.tar
scp ~/explo-player-build/explo-1.2.0-opus-arm64.tar juca@10.10.10.66:/tmp/
```

Dentro da LXC `player` (como root, ex.: `sudo lxc-attach -n player` no host):

```sh
podman load -i /tmp/explo-arm64.tar
rm -f /tmp/explo-arm64.tar
# o compose e os .env ficam em /opt/explo (600), nunca no repo
cd /opt/explo && podman-compose -f docker-compose.yaml up -d
```

## Deploy atual na LXC `player` (como ficou)

- **Container:** `explo`, `restart: unless-stopped`, `network_mode: host`,
  `PUID=0`/`PGID=0`, `WEB_UI=true`, `WEB_ADDR=:7288`,
  `WEB_DATA_PATH=/opt/explo/state/data/`, `WEB_ENV_PATH=/opt/explo/state/.env`,
  `EXECUTE_ON_START=false`. `podman-restart.service` já habilitado na LXC
  religa o container no boot.
- **Estado local (rootfs da LXC):** `/opt/explo/state` (modo `700`), com
  `state/.env` (`600`) contendo `SYSTEM_*`, `SLSKD_API_KEY`, parâmetros do
  monitor e `PATH_TEMPLATE={{Artist}}/{{Album}}/{{File}}`; `state/data/`
  guarda `logs/explo.log` e `cache/covers`.
- **UI:** `/opt/explo/.env` (`600`) com `EXPLO_UI_USERNAME=explo` e senha forte
  gerada; o compose recusa subir sem `EXPLO_UI_USERNAME`/`EXPLO_UI_PASSWORD`.
- **Navidrome:** `SYSTEM_URL=http://127.0.0.1:4533` (host net da LXC),
  `SYSTEM_USERNAME=explo` (conta de serviço **admin** dedicada, criada via API
  nativa do Navidrome; senha só em `state/.env`), sem reutilizar o admin
  pessoal.
- **slskd:** `SLSKD_URL=http://10.10.10.230:5030` (alcançado pela LXC player;
  CIDR da chave `explo` no `slskd.yml` real inclui `10.10.10.66/32` e
  `10.0.3.179/32`), `SLSKD_DIR=/slskd/`, `SLSKD_MIGRATE_DOWNLOADS=true`,
  `EXTENSIONS=flac,mp3,m4a,wav,ape,wv`, `SLSKD_CONVERT_TIMEOUT=15`,
  `SLSKD_KEEP_PERMISSIONS=false` (exFAT). Backup do YAML antes da mudança:
  `slskd.yml.bak.pre-explo` e `.bak.pre-explo-cidr` na LXC 230.
- **Publicação:** DNAT `:7288` no host Transpeed na unit
  [`../navidrome/host/lxc-player-nat.service`](../navidrome/host/lxc-player-nat.service)
  (backup `.bak.pre-explo`); bloco `explo.home.lan` no `caddy/Caddyfile`
  aplicado em `~/workspace/services/caddy/Caddyfile` no `harden` (backup
  `Caddyfile.bak.pre-explo`) e recarregado via `caddy reload`.
- **Validação feita:** `setup-status` 200 (`{"wizard_complete":true}` após
  configurar o ListenBrainz), `auth/status` 401 sem sessão, login POST 200 +
  `auth/status` autenticado, healthcheck `healthy`, `--refresh-only` OK
  (`library refresh triggered`), API do `slskd` a partir da player 200,
  `https://explo.home.lan` 200. Token ListenBrainz validado na API
  (`valid=true`, `user_name=krazer`).

## Isolamento DN×Explo e exportação para as pastas padrão (2026-12-26)

### Isolamento da fila `downloads`

O DroppedNeedle (worker de landing) e o Explo (monitor do slskd) leem a mesma
pasta `/mnt/hd1/Music/downloads`; o Explo só move arquivos das suas próprias
tracks (casando usuário+nome remoto) e o DN só localiza arquivos das tasks
dele, mas ambos podem agir na mesma janela. Isolamento adotado (compatível
com o slskd 0.26.2 atual, que não tem subpasta por cliente): **janela
exclusiva via wrapper** `/opt/explo/run-playlist.sh` (script versionado em
`scripts/run-playlist.sh`):

1. `flock` exclusivo em `/run/lock/explo-slskd.lock`.
2. Pré-checagem: aborta se houver transferência não terminal no slskd
   (`/api/v0/transfers/downloads`) ou task do DN em `downloading`/`processing`
   (tasks `queued` antigas ficam congeladas com o pause e não bloqueiam).
3. Para `--download-mode normal|force`: `podman pause droppedneedle` antes de
   invocar o Explo; `trap` sempre executa `podman unpause droppedneedle`
   (inclusive em erro/sinal). `--download-mode skip` não pausa.
4. Executa `podman exec -e WEB_UI=false explo /opt/explo/explo --config
   /opt/explo/state/.env --playlist <nome> --download-mode <modo>
   --replace-playlist=false`.

Teste controlado: com playlist inválida o wrapper fez pré-checagem OK, pausou
o DN, o Explo saiu com erro de validação (sem baixar nada) e o DN foi
despausado (`running=true paused=false`). **Não** dispare downloads reais do
Explo pela UI/agendador fora desse wrapper até aprovar o piloto; não há
schedule configurado no container (apenas o cron de yt-dlp).

### Exportação `library/explo` → `library/<Artist>/<Album>/`

Opção escolhida: **movimento direto atômico** (mesmo filesystem exFAT),
preservando `Artist/Album/File.opus` e as tags gravadas pelo Explo, em vez de
passar por `/opt/droppedneedle/imports/` (evita o DN mexer/re-taguear e não
depende de fila). Script `/opt/explo/export-to-library.sh`:

```sh
# simular tudo / só favoritas / filtros
/opt/explo/export-to-library.sh --all --dry-run
/opt/explo/export-to-library.sh --all --starred-only --dry-run
/opt/explo/export-to-library.sh --artist "Takida" --dry-run
/opt/explo/export-to-library.sh --track "Bring Me" --dry-run

# exportar de verdade (só o que estiver com estrela no usuário juca do Navidrome)
/opt/explo/export-to-library.sh --all --starred-only
```

- **Duplicatas:** destino inexistente → `rename` atômico (fallback cópia
  oculta + `os.replace`); destino idêntico (tamanho+sha256) → remove origem;
  destino diferente → `CONFLITO`, mantém origem, não sobrescreve e retorna
  código 2.
- Remove diretórios vazios dentro de `library/explo` (mantém a raiz `explo`).
- Após mover algo, dispara `startScan` no Navidrome (credenciais admin de
  serviço lidas de `/opt/explo/state/.env`, sem imprimir) e
  `podman kill -s HUP bliss-bridge` para análise imediata.
- `--starred-only` lê somente `SELECT` no `/opt/navidrome/data/navidrome.db`
  (`annotation.starred=1` do usuário `juca`, `item_type=media_file`); default
  do timer é `--all --starred-only --min-age-days 7`, ou seja, **só promove
  favoritas aprovadas**.
- Teste real controlado (2026-12-26): faixa `Evanescence – Bring Me to Life`
  foi movida temporariamente para `library/explo/Evanescence/Fallen (2003)/`,
  `--all --dry-run` e `--track` listaram o MOVE; sem estrela
  `--starred-only` retornou 0; após `star.view` (Navidrome) o filtro passou a
  listar 1; a exportação real moveu de volta para
  `library/Evanescence/Fallen (2003)/`, limpou `library/explo` (vazio),
  disparou rescan + HUP, o arquivo reapareceu no caminho padrão e o `bliss`
  voltou a 83 faixas analisadas; a estrela de teste foi removida depois.
- **Timer:** `/etc/systemd/system/explo-export.{service,timer}` instalado e
  `daemon-reload` feito, porém **disabled/inactive** (não habilitar sem
  aprovação do piloto). Habilitar depois: `systemctl enable --now
  explo-export.timer` (roda diariamente 04:30, `Persistent=true`).

## Pendências antes de habilitar downloads

1. **Histórico no ListenBrainz (bloqueia o piloto `weekly-exploration`):**
   usuário `krazer` e token estão configurados em `/opt/explo/state/.env`
   (token só na LXC `player`), mas a API ainda devolve `createdfor` com
   `playlist_count=0` e `204` para recomendações/top recordings. Ouça/scrobble
   faixas para o perfil (ou importe uma playlist pela UI / teste
   `LISTENBRAINZ_DISCOVERY=api` depois de haver recomendações) antes de rodar
   o piloto; até lá, `weekly-exploration` deve falhar por falta de playlist
   gerada pelo LB.
2. **Conflito com o DroppedNeedle:** mitigado pelo wrapper
   `/opt/explo/run-playlist.sh` (pausa o DN durante a janela exclusiva; ver
   seção acima). Ainda falta validar com download real de uma única faixa
   pelo Explo usando o wrapper; não disparar downloads pela UI fora dele.
3. **Piloto sem download:** pela UI, rodar `weekly-exploration` com
   `download-mode=skip`; confirmar que o Explo consulta o Navidrome, cria a
   playlist e só usa faixas já existentes. Alternativa sem segredos na tela:

   ```sh
   # na LXC player (root)
   podman run --rm --network host \
     -v /opt/explo/state:/opt/explo/state:Z \
     --entrypoint /opt/explo/explo localhost/explo:1.2.0-opus-arm64 \
     --config /opt/explo/state/.env --playlist weekly-exploration --download-mode=skip
   ```

4. **Teste de aquisição com uma única faixa:** só depois de resolver o
   conflito; observar `waiting for Opus conversion` nos logs, conferir via
   `ffprobe` que o arquivo em `library/explo` é Opus e que não sobrou
   FLAC/temporário oculto em `downloads`; depois validar rescan e playlist no
   Navidrome. Só então habilitar agendamento (`*_SCHEDULE`) na UI.

## Operação / diagnóstico

```sh
# na LXC player (root)
podman ps --filter name=explo            # explo Up (healthy)
podman inspect explo --format '{{.State.Health.Status}}'
podman logs --tail 50 explo              # não imprimir segredos
tail -50 /opt/explo/state/data/logs/explo.log
curl -s http://127.0.0.1:7288/api/ui/setup-status
podman healthcheck run explo

# no desktop
curl -sk -o /dev/null -w '%{http_code}\n' https://explo.home.lan/
curl -s -o /dev/null -w '%{http_code}\n' http://10.10.10.66:7288/api/ui/setup-status
```

- Se o hook não rodar/falhar, o Explo aguarda até `SLSKD_CONVERT_TIMEOUT`
  (padrão 15 min), marca a faixa como skipped e faz cleanup no slskd; o
  arquivo original restaurado pode ficar em `downloads` para inspeção manual.
- Logs de acesso do Caddy ficam no próprio Caddy; o Explo tem login próprio
  (CrowdSec não é autenticação). **Não expor `:7288` à Internet.**
- **Permissões:** estado sempre no rootfs local (`/opt/explo/state:Z`);
  binds exFAT do Transpeed (`/mnt/hd1/Music/...`) **nunca** com `:Z`.
  `SLSKD_KEEP_PERMISSIONS=false` evita `chmod` na cópia para exFAT.
- **Rollback:** `podman-compose -f docker-compose.yaml down` na LXC player;
  manter `/opt/explo/state` e `library/explo` (não apagar dados sem pedido do
  usuário). No host, remover o DNAT `:7288` (restaurar
  `lxc-player-nat.service.bak.pre-explo`) e remover o bloco `explo.home.lan`
  do Caddy (backup `Caddyfile.bak.pre-explo`). No slskd, restaurar
  `slskd.yml.bak.pre-explo` se necessário. Não há migração de banco do
  Navidrome envolvida; a conta de serviço `explo` pode ser removida pela UI
  do Navidrome.
- **Segurança:** nunca colar `.env`, `state/.env`, `slskd.yml`, API keys,
  tokens, cookies ou senhas em issues, logs, docs, prompts ou commits.
