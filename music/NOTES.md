# Notas do fluxo de música — `slskd` → Opus → `DroppedNeedle`

> Documento de handoff. Relata **o que foi feito, o estado atual verificado,
> como reproduzir/continuar** e traz **prompts prontos para copiar** para outra
> sessão, outro agente e outro harness (desktop, web, CLI).
> Última verificação: **2026-12-26** (Fases 1–6: hook Opus 256k VBR
> lossless-only; CT 230 com gateway direto WAN TIM e Downtify/YouTube
> desbloqueado; ListenBrainz ligado no Navidrome `juca`; isolamento
> DN×Explo + exportação `library/explo`; migração Podman `vfs` →
> overlay+fuse-overlayfs; E2E FLAC→Opus→bliss e exportação testados).
> Host + LXC `10.10.10.230` + player `10.10.10.66` + OCI. Estado: `slskd`,
> `gluetun` e `downtify` healthy na 230 (storage overlay/fuse, `/` ~5%);
> DN/Navidrome/bliss/Explo healthy na player; `slskd` sai só pela OCI
> (`155.181.176.184`), `downtify` pela WAN TIM (`177.139.99.155`).
> ListenBrainz `krazer` linkado no Navidrome (20 scrobbles, `createdfor`
> ainda 0 playlists; importar histórico em `/settings/import/`). Exportação
> do Explo pronta e testada; timer instalado **desabilitado**; downloads
> reais do Explo seguem sem agenda/piloto. Ver §16.
> Para o passo a passo operacional de cada serviço, ver
> [`slskd/README.md`](slskd/README.md),
> [`droppedneedle/README.md`](droppedneedle/README.md),
> [`downtify/README.md`](downtify/README.md),
> [`navidrome/README.md`](navidrome/README.md) e
> [`explo/README.md`](explo/README.md).

---

## 1. Objetivo (o pedido original)

1. Adaptar o fluxo do `DroppedNeedle` para aceitar **`.opus`** na importação
   automática a partir do `slskd`, mantendo **Opus 128k VBR** — **sem**
   conversão posterior para `.m4a`.
2. Converter **in-place** os 112 arquivos FLAC de
   `/mnt/transpeed1/Music/share-temp` para `.opus` 128k VBR (apagar cada
   `.flac` só após validar o `.opus`). Os `.m4a`/`.mp3` existentes ficam como
   estão („depois vou baixar uma versão melhor").
3. Deixar tudo documentado e reproduzível neste repositório.

## 2. Arquitetura resultante

```text
Soulseek ──► Gluetun (tun0 10.66.66.7, kill switch) ──► slskd (LXC 10.10.10.230, :5030/:5031)
                ▲ túnel WireGuard aninhado, peer .7 na wg0 da OCI
                │  baixa em /app/downloads (= /mnt/transpeed1/Music/downloads)
                │  hook DownloadDirectoryComplete: flac2opus.sh
                ▼  converte NO MESMO diretório só lossless (.flac/.wav/.ape/.wv/.m4a-ALAC)
                   → .opus 256k VBR SoX 48k (valida, mv atômico); MP3/AAC intactos
            ┌───┴─────────────────────────────────────────────┐
            ▼                                                 ▼
  DroppedNeedle (LXC player 10.10.10.66)          Explo (LXC player 10.10.10.66, :7288)
  [patch Opus] importa/tagueia                     [patch Opus] espera .opus e move
  para /mnt/hd1/Music/library                      para /mnt/hd1/Music/library/explo
  (= /data/library na player;                      (binds /data e /slskd em /mnt/hd1/Music;
   CIFS /mnt/transpeed1/Music na 230)               mesmo exFAT do host Transpeed)
            │                                                 │
            └──────────────► Navidrome (player 10.10.10.66:4533, library ro) ◄──┘
                             Jellyfin: só vídeos (outra stack) — não escaneia música
  /app/share-temp compartilhado pelo slskd (uploads) — 112 .opus convertidos

Downtify (LXC 10.10.10.230, :8000) ──► /downloads = /mnt/transpeed1/Music/library
   SoundCloud + YouTube Music validados (CT 230 gateway 10.10.10.1/WAN TIM;
   cookies opcionais); streaming sem download via /api/stream/file (cache local)
```

> **Atenção:** DroppedNeedle e Explo leem a mesma pasta `downloads` do
> `slskd`. O isolamento atual é o wrapper `explo/scripts/run-playlist.sh`
> (pausa o container `droppedneedle` durante a janela exclusiva do Explo e
> sempre despausa); ver [`explo/README.md`](explo/README.md) e §16.4.

- `slskd` imagem Alpine própria `localhost/slskd-ffmpeg:latest` (binário
  `linux-musl` oficial + `ffmpeg`/`ffprobe`/`jq`), **Gluetun ativo**:
  `network_mode: service:gluetun` (peer `10.66.66.7/32` na `wg0` da OCI;
  web/API `5030/5031` publicadas no host, Soulseek `50300/50301` via DNAT
  direto da OCI para `10.66.66.7`),
  `SLSKD_CONFIG=/app/config/slskd.yml`, **sem** interpolação `${VAR}` no YAML:
  credenciais só no `.env`; chave de API do DroppedNeedle só no YAML real
  (não versionado). Schema atual: `integrations` + `transfers.upload`.
- `DroppedNeedle` migrado para a LXC `player`: **imagem local ARM64**
  `localhost/droppedneedle:3.5.0-opus` (upstream `v3.5.0` + patch, ver §4),
  `network_mode: host`, `userns_mode: keep-id`, `x-podman: {in_pod: false}`
  no procedimento original; cliente slskd em `http://10.10.10.230:5030`.
- `Downtify 3.16.1` na LXC 230 (Podman rootless de `juca`, `network_mode:
  host`, sem `keep-id`), `:8000` publicada via Caddy em
  `https://downtify.home.lan`; `./data:/data:Z` local, library e `/slskd`
  em CIFS sem `:Z`. Detalhes em [`downtify/README.md`](downtify/README.md).
- Mídia no host Transpeed em `/mnt/hd1/Music` e na LXC 230 via CIFS em
  `/mnt/transpeed1/Music` (binds CIFS **sem** `:Z`; locais dos serviços com
  `:Z`). SQLite/cache do DN **só** no rootfs da LXC `player`
  (`/opt/droppedneedle/{config,cache,plugins,imports}`) — nunca no ex-FAT/CIFS.
- No DN atual (`player`) um bind único: `/mnt/hd1/Music:/data`;
  `SLSKD_DOWNLOADS_PATH=/data/downloads`. O compose legado da 230 usava
  `${MUSIC_BASE_PATH}:/data` via CIFS.
- **Explo** (LXC `player`, **implantado** em 2026-12-25): Podman rootful
  dentro da LXC, `network_mode: host` (`:7288`), compose em
  `/opt/explo/docker-compose.yaml` (cópia de
  `music/explo/docker-compose.player.yaml`); `./state:/opt/explo/state:Z`
  local, `/mnt/hd1/Music/library/explo:/data` e
  `/mnt/hd1/Music/downloads:/slskd` (exFAT sem `:Z`). Imagem ARM64
  `localhost/explo:1.2.0-opus-arm64` montada no desktop com
  `build-player.sh` (runtime oficial arm64 pinada por digest + binário Go
  cross-compilado). Publicada por DNAT `:7288` no host Transpeed e
  `https://explo.home.lan` no Caddy. A variante x86 (`docker-compose.yaml` /
  `build.sh`, LXC 230) é só referência. Ver §15.
- Política DN verificada via API em 2026-12-26:
  `quality_min=mp3_256`, `quality_max=lossless`,
  `quality_cutoff=lossless`, `upgrade_allowed=false`,
  `max_concurrent_downloads=3`, receita
  `[{flac,hi_res},{mp3,320_plus,min 320},{mp3,custom,256–319}]`
  (`quality_recipe_status=valid`). Opus >=112 kbps é mapeado para
  `mp3_320` pelo patch e é aceito (192k e 256k). Ver §16.1.

## 3. O que foi feito (linha do tempo)

### 3.1 Baseline (antes do patch)

- `slskd 0.26.2.0` saudável na LXC 230 (login `juca800`, `/health` 200),
  compartilhando **apenas** `/app/share-temp`; API key DN com
  `role: readwrite`, `cidr: 127.0.0.1/32,::1/128`, URL `http://127.0.0.1:5030`.
- `DroppedNeedle` upstream `docker.io/droppedneedle/droppedneedle:latest`
  (v3.4.0) saudável em `:8688`; biblioteca `/data/library` com política
  `automatic`; admin criado (credenciais só na LXC, ver §8).
- O DN upstream **já** reconhece `.opus`, lê/grava tags VorbisComments/Opus e
  tem `OutFormat::Opus` — mas a importação via `slskd` quebrava em 4 pontos:
  localização por nome/tamanho, `SizesMatch`, evidência por pastas remotas e
  receita/tier de qualidade (só FLAC/MP3).

### 3.2 Patch Opus no DroppedNeedle (`droppedneedle/patches/opus-import.patch`, 1132 linhas, 6 arquivos)

Aplicado sobre o upstream `v3.5.0` (commit `0ad5da8` na época; a tag `v3.5.0`
atual é `e54e8b8` — o patch aplica limpo nas duas, conferido com
`git apply --check`):

| Arquivo | Mudança |
| --- | --- |
| `server/acquire/src/slskd/locate.rs` | Nome remoto `.flac` resolve para o `.opus` local; temporários ocultos do hook ignorados em todas as fases (direta, peer, normalizada, fuzzy, remoção, parcial); tamanho anunciado do FLAC remoto dispensado p/ convertidos (inclusive `locate_file_exact`); teste novo `locate_converts_flac_names_to_opus_and_ignores_advertised_size` + teste do helper (case-insensitive, não-ASCII sem panic por fronteira de caractere). Testes antigos renomeados `.flac`→`.mp3` p/ não virarem teste de conversão acidental. |
| `server/acquire/src/sources.rs` | `locate_files` reporta `size: None` p/ convertidos (logo `SizesMatch` não compara FLAC remoto × Opus local); `discard_records` remove o `.opus` com `expected_size=None`. O caminho `get_file_path_exact` de verificação de progresso já aceita o convertido via locator. **Enquanto o hook ainda converte** (temporários ocultos, `opus_conversion_in_progress` em `locate.rs`) e faltam arquivos, `locate_files` reporta **nada** — a landing defere (paciente) em vez de importar o prefixo já convertido (corrida hook×landing, §7). |
| `server/acquire/src/landing/specs.rs` | `remote_folders()`: arquivo local `.opus` casa com nome remoto `.flac` (atenção: `fold()` remove o ponto — comparar `opus`/`flac` sem ponto). Teste embutido em `landing_evidence_words`. |
| `server/acquire/src/landing/quality.rs` | **Sem** criar `RecipeFormat::Opus`: Opus é julgado pelas entradas MP3 equivalentes. `>=112 kbps → mp3_320`, `>=80 → mp3_256`, `>=48 → mp3_192`, senão `low` (`opus_tier`/`opus_equivalent_mp3_kbps`); `names_format`/`recipe_fit` tratam `opus` como MP3. `QualityAllowed`/`UpgradeFloor` usam o mesmo `tier_for`. |
| `server/catalog/src/local/services.rs` | Mesmo mapeamento codec-aware no `tier_for` do catálogo (upgrade/held-tier). |

Validação empírica do limiar: um `.opus` 128k VBR real de `share-temp`
(`01 - RANK 1 - Airwave (Radio Vocal Edit).opus`, `ffprobe` formato
`125614 bps`) lido pelo código do DN retornou
`HeaderInfo{ bitrate_kbps: Some(125), duration: 179.8s, 48kHz, 2ch }` —
**125 ≥ 112**, logo cai na faixa `mp3_320` e satisfaz
`quality_min=mp3_320` + a entrada MP3 da receita. (Tanto `lofty`
`audio_bitrate()` quanto o stream Opus calculam pela duração/tamanho; o
valor real medido foi o que importou.)

Testes rodados (container Debian com `cmake`+build-essential, Rust 1.100.0,
`--release --offline`, como **usuário não-root** — rodar como root no
container mascara 2 testes de permissão `chmod 000`):

```sh
cargo test --release --offline -p droppedneedle-acquire --lib
#   → 138 passed (inclui locate_converts_..., quality, landing_evidence_words)
cargo test --release --offline -p droppedneedle-catalog --lib tiers_follow_the_acquisition_bands
#   → ok
cargo fmt --all -- --check   # limpo após cargo fmt
```

### 3.3 Hook `slskd/config/scripts/flac2opus.sh` (reescrito)

- Evento `DownloadDirectoryComplete`; lê `localDirectoryName` de
  `SLSKD_SCRIPT_DATA` via `jq`; valida prefixo `/app/downloads` **e**
  `realpath` (`pwd -P`) contra `..`/symlinks; sai limpo fora disso.
- Por `.flac` (ignora ocultos): se já houver `.opus` final válido, remove só
  o `.flac` residual. Senão: renomeia o FLAC p/ oculto
  `.{name}.flac2opus.$$.tmp` (o DN ignora ocultos — sem corrida
  hook×landing), converte p/ oculto `.{stem}.opus.tmp.$$.opus`
  (`ffmpeg -c:a libopus -b:a 128k -vbr on -compression_level 10
  -map_metadata 0`, bitrate via `OPUS_BITRATE`), valida com `ffprobe`
  (`codec_name=opus`, duração > 0, não-vazio), `mv` atômico p/ `.opus` no
  **mesmo diretório**, e só então apaga o FLAC oculto. Falha/sinal → restaura
  o FLAC original, descarta o temporário. Limpa dirs vazios (sem tocar
  `/app/downloads`).
- **Não** escreve em `library`: `.opus` fica em `downloads` p/ o DN importar.
- Testado na LXC com FLAC sintético: `tom.flac → tom.opus` válido e FLAC
  removido; `bad.flac` (texto) restaurado intacto; path com `..` ignorado;
  `sh -n` OK. O YAML chama via `/bin/sh`, mas o arquivo deve ficar `chmod +x`.

### 3.4 Conversão dos 112 FLACs de `share-temp` — CONCLUÍDA

Script temporário dentro do container `slskd` (mesma receita do hook,
`find -maxdepth 1`, validação `ffprobe` por arquivo antes de apagar):

```text
DONE … total=112 ok=112 skipped=0 failed=0
VALIDATION_BAD=0   (revalidação posterior: codec opus + duração + bit_rate > 0 nos 112)
```

Estado verificado em 2026-12-22: `share-temp` = **112 `.opus`**, **0 `.flac`**,
41 `.m4a`, 2 `.mp3`, `playlist.m3u` (156 arquivos, ~593 MB).
⚠️ O inventário inicial contava **42 `.m4a`**; hoje são 41. Nenhuma remoção de
`.m4a` foi feita por este fluxo — divergência de 1 arquivo registrada, não
investigada (provavelmente contagem/arquivo prévio). Não afirmar "42
preservados" sem reconferir.

### 3.5 Reorganização do repo e build slim (sessão seguinte)

- Tudo que era `slskd/` e `droppedneedle/` na raiz do repo `services` foi
  movido para **`music/slskd/`**, **`music/droppedneedle/`** (+ novo
  `music/navidrome/` p/ o Transpeed). Commits `bf5bc95` (feat Opus) …
  `6a78a96`, push p/ `origin/main` (`JucaRei/services`) — conferir com
  `git log --oneline -8` em vez de confiar nesta nota.
- Criados `music/droppedneedle/Dockerfile.slim` (multi-stage enxuto: sem
  `cargo-chef`/`cargo-about`/notices, `PLUGIN_PYTHON=0`, ffmpeg sem docs,
  `strip`, `NODE_OPTIONS=--max-old-space-size=4096` (era 1536 —
  **insuficiente**: o `vite build` estoura o heap de 1536 MB com
  `heap out of memory` até no host; exige >1,5 GB, confirmado em
  2026-12-22, `BUILD_EXIT=134`),
  `RUSTFLAGS="-C codegen-units=1"`, `CARGO_INCREMENTAL=0`) e `build.sh`
  (shallow fetch da tag `v3.5.0` + `git apply` do patch + build limitando
  CPU/RAM, parando o `slskd` durante o build, swap temporário opcional).
- **Problema:** as tentativas de build **na LXC** (1 vCPU Celeron N4000,
  ~5,6 GiB RAM na época — originalmente 1 GiB!) travaram/morreram no stage de
  frontend (`pnpm run build`). Evidência: 4 imagens dangling de ~572 MB
  (topo = camada `ENV NODE_OPTIONS`) em `podman images` da LXC, nenhuma
  `localhost/droppedneedle:3.5.0-opus` concluída por aquele caminho.
- **Incidente:** o clone/build do host vivia em `/tmp/opencode` (tmpfs) e foi
  **apagado num reboot/limpeza** — perderam-se o clone, o cache Rust e o
  log/imagem do build full (`Dockerfile` upstream) iniciado no host.
  Lição: build durável fora de `/tmp` (ver §5).
- Na retomada (2026-12-22): `slskd` foi encontrado **parado** (o `build.sh`
  para o `slskd` e builds interrompidos não o religaram) → religado e com
  `/health` 200; hook revalidado com FLAC sintético; dados de runtime do DN
  migrados da pasta antiga p/ `music/droppedneedle/` (com backup, §6);
  cron de healthcheck corrigido p/ incluir o DN; autostart OpenRC instalado;
  build slim reiniciado **no host** (8 cores / 15 GiB) p/ `podman save/load`
  na LXC (ver §5 e o desfecho no `git log`/README do DN).

## 4. Arquivos importantes (mapa rápido)

| Caminho | O que é |
| --- | --- |
| `music/slskd/config/scripts/flac2opus.sh` | Hook lossless→Opus **256k VBR** SoX 48 kHz (o coração do fluxo); MP3/AAC intactos. |
| `music/slskd/config/slskd.yml.example` | Modelo versionado; o real vive **só na LXC** (segredos). |
| `music/slskd/Containerfile` | Imagem do `slskd` (musl oficial + ffmpeg/jq). |
| `music/droppedneedle/patches/opus-import.patch` | Patch DN (1132 linhas, 6 arquivos — ver §3.2). |
| `music/droppedneedle/Dockerfile.slim` | Build enxuto (preferido hoje). O `Dockerfile` upstream completo também funciona, é só mais lento. |
| `music/droppedneedle/build.sh` | Build **na LXC** (fallback; lento/frágil — ver §5). |
| `music/droppedneedle/docker-compose.player.yaml` | **Atual**: DN rootful na LXC `player` (host net, `/mnt/hd1/Music:/data`, imagem `localhost/droppedneedle:3.5.0-opus-arm64`). O `docker-compose.yaml` da pasta é legado rootless da LXC 230. |
| `music/navidrome/docker-compose.player.yaml` + `README.md` | **Atual**: Navidrome rootful na **LXC Alma do Transpeed** (`10.10.10.66`, `:4533`), lê `/mnt/hd1/Music/library` ro. O `docker-compose.yaml` é variante rootless alternativa. |
| `music/explo/` + `README.md` | Explo `v1.2.0` adaptado ao fluxo Opus: compose da **LXC `player`**, exemplos de env, patch, build ARM64. Inclui `scripts/run-playlist.sh` (janela exclusiva pausa DN), `scripts/export-to-library.sh` (exporta aprovadas/favoritas) e `systemd/explo-export.{service,timer}` (instalado desabilitado). Ver §16.4. |
| `music/downtify/` + `README.md` | Downtify 3.16.1 na LXC 230 (`:8000`, `https://downtify.home.lan`), grava direto em `library`; streaming `/api/stream/file` e cookies via UI. |
| `music/bliss-bridge/` | Analyzer/server/plugin Navidrome; após import/export disparar rescan + `podman kill -s HUP bliss-bridge`. |
| `music/NOTES.md` | Este documento. |

## 5. Como construir a imagem do DroppedNeedle (caminho recomendado)

A LXC tem **1 vCPU** — compilar Rust/frontend lá é inviável na prática
(tentativas empataram no frontend). **Compile no host (ou CI) e transporte:**

```sh
# HOST (desktop com podman; NÃO usar /tmp — tmpfs some no reboot)
mkdir -p ~/dn-build && cd ~/dn-build
rm -rf src && git init -q src && cd src
git remote add origin https://github.com/DroppedNeedle/DroppedNeedle.git
git fetch --depth 1 origin v3.5.0 && git checkout -q FETCH_HEAD
git apply --check ~/workspace/lab/services/music/droppedneedle/patches/opus-import.patch
git apply    ~/workspace/lab/services/music/droppedneedle/patches/opus-import.patch
cp ~/workspace/lab/services/music/droppedneedle/Dockerfile.slim ./Dockerfile.slim

podman build --isolation chroot --network host \
  --build-arg CARGO_PROFILE=release --build-arg CARGO_BUILD_JOBS=4 \
  --build-arg PLUGIN_PYTHON=0 \
  -f Dockerfile.slim -t localhost/droppedneedle:3.5.0-opus .

podman save -o ~/dn-build/droppedneedle-3.5.0-opus.tar localhost/droppedneedle:3.5.0-opus
scp ~/dn-build/droppedneedle-3.5.0-opus.tar juca@10.10.10.230:/tmp/

# LXC 10.10.10.230
podman load -i /tmp/droppedneedle-3.5.0-opus.tar
cd ~/workspace/lab/services/music/droppedneedle && podman-compose up -d
curl -s http://127.0.0.1:8688/health
```

Notas: o build precisa de rede (`--network host`) p/ pnpm/crates/apt/rustup.
Testes do patch antes de buildar (recomendado, container com cmake):

```sh
podman run --rm --network host -v "$PWD:/work" -w /work/server \
  -e CARGO_HOME=/work/.cargo -e RUSTUP_HOME=/work/.rustup \
  debian:bookworm-slim sh -c 'apt-get update -qq && apt-get install -y -qq cmake build-essential pkg-config ca-certificates \
    && cargo test --release -p droppedneedle-acquire --lib \
    && cargo test --release -p droppedneedle-catalog --lib tiers_follow_the_acquisition_bands'
# Rode como usuário NÃO-root (ex.: --userns=keep-id --user 1000:1000):
# como root, 2 testes de permissão (chmod 000) falham falsamente.
```

Fallback (só se não houver host): `music/droppedneedle/build.sh` na LXC —
ele para o `slskd`, limita CPU a 80%, `CARGO_BUILD_JOBS=1`, frontend com
`NODE_OPTIONS=4096` (o heap de 1536 MB quebra o `vite build` até no host —
não volte para 1536). Historicamente **não concluiu**; se travar no frontend,
volte ao caminho do host em vez de insistir. Se o Podman da LXC reclamar de
cgroup v2 (`--cpu-period`/`--memory`), remova essas flags do `build.sh`
mantendo `nice`/`ionice`/`CARGO_BUILD_JOBS=1`.

## 6. Deploy / migração de runtime na LXC (feito em 2026-12-22)

A pasta antiga `~/workspace/lab/services/droppedneedle/` (runtime real:
`library.db` 3,4 MB, `metadata-cache.db` 10 MB, `config/data_enc.key`,
`admin-credentials.txt`) é **pré-`music/`**. Subir o compose novo sem migrar
cria um banco **vazio** (perde biblioteca, settings e admin). Migração segura
(DN parado):

```sh
# na LXC, DN parado (podman ps sem droppedneedle)
TS=$(date +%Y%m%d%H%M%S); mkdir -p ~/backups
tar czf ~/backups/droppedneedle-pre-music-$TS.tar.gz -C ~/workspace/lab/services \
  droppedneedle/cache droppedneedle/config droppedneedle/plugins \
  droppedneedle/imports droppedneedle/.env droppedneedle/admin-credentials.txt \
  droppedneedle/docker-compose.yaml
SRC=~/workspace/lab/services/droppedneedle DST=~/workspace/lab/services/music/droppedneedle
cp -a $SRC/.env $SRC/admin-credentials.txt $DST/
cp -a $SRC/config/. $DST/config/; cp -a $SRC/cache/. $DST/cache/
cp -a $SRC/plugins/. $DST/plugins/; cp -a $SRC/imports/. $DST/imports/
md5sum $SRC/config/data_enc.key $DST/config/data_enc.key \
       $SRC/cache/library.db     $DST/cache/library.db   # têm de bater
```

Backup gerado na migração: `~/backups/droppedneedle-pre-music-20261222015437.tar.gz`
(10,2 MB, **fora** do repo). As pastas antigas `droppedneedle/` e `slskd/` na
raiz de `~/workspace/lab/services` na LXC são **resíduo** — não apagar sem
conferir (podem ser a única cópia de algo); `git status` lá as mostra como
untracked de propósito.

Operação (OpenRC, sem systemd): healthchecks rootless ficam `(starting)` até
rodar. Já instalado:

```cron
# crontab do juca:  */2 * * * * podman healthcheck run slskd droppedneedle >/dev/null 2>&1
```

```sh
# /etc/local.d/music-stack.start (sudo), rc-update add local default
#!/bin/sh
sleep 5
su - juca -c '
  export XDG_RUNTIME_DIR="/run/user/$(id -u)"
  cd /home/juca/workspace/lab/services/music/slskd && podman-compose up -d
  cd /home/juca/workspace/lab/services/music/droppedneedle && podman-compose up -d'
```

E `eth0` da LXC com **`mtu 1380`** (WireGuard da OCI quebra handshake TLS com
MTU 1500) — já está; conferir com `ip link show eth0` se clone/build falhar
por timeout de TLS.

## 7. Estado verificado em 2026-12-22 (não presumir — reconferir)

- [x] `share-temp`: 112 `.opus` / 0 `.flac` / 41 `.m4a` / 2 `.mp3` /
      `playlist.m3u`; 112 validados com `ffprobe`.
- [x] Hook implantado na LXC (`music/slskd/config/scripts/flac2opus.sh`,
      md5 novo, `chmod +x` feito). Testado com FLAC sintético (converte, restaura
      em falha, ignora traversal) e depois generalizado: MP3 320, M4A e WAV
      sintéticos → `.opus` válido, original apagado.
- [x] `slskd` religado (`/health` 200 em `:5030`, Soulseek `juca800`).
- [x] Runtime DN migrado p/ `music/droppedneedle/` com backup + md5 conferido.
- [x] Cron healthcheck (slskd+droppedneedle) e autostart OpenRC instalados.
- [x] Repo `services`: árvore limpa, `origin/main` com os commits do fluxo
      (conferir `git log`).
- [x] **Build da imagem slim no host + `podman save/load` + deploy do DN novo**
      — concluído em 2026-12-22: `BUILD_EXIT=0` (imagem 241 MB, ID
      `5144971565f1`), `podman load` na LXC, DN de `music/droppedneedle/`
      saudável (`/health` 200, migrações até a v237 aplicadas, login bearer
      OK, biblioteca `/data/library` automatic e política
      `quality_min=mp3_320` conferidas via API). O `Dockerfile.slim` precisou
      de `NODE_OPTIONS=4096` (1536 estoura o heap do `vite build`, até no host).
- [x] **E2E DN→slskd→hook→landing — parcial, fluxo provado** (2026-12-22,
      script `music/droppedneedle/e2e-opus.py`):
  - Run 1: o peer `Vorchuchelo2` entregou 1/13 e reportou o resto como
    falho (`Download reported as failed by remote client`); landing
    `deferred/files_missing`. Task cancelada e resíduos removidos.
  - Run 2 (peer com slot livre): download **13/13 FLAC completo** → hook
    converteu → locator do patch procurou os `.opus`
    (`basename="01. Cry Out for a Hero.opus"` nos logs) → landing importou
    **3 faixas** p/ `library/Beast in Black/From Hell With Love (2019)/`
    como `.opus` válidos (~123 kbps, sem tags — busca foi sem MBID).
  - **Corrida hook×landing (pendente, ver abaixo):** a landing deferiu 2×
    (`files_missing`, conversão ainda em curso no Celeron 1-core) mas na
    3ª passada importou só os 3 `.opus` prontos → `partial/tracks_missing`
    → DN blocklistou a fonte e fez failover p/ outro peer (20 arquivos,
    cancelado por mim; resíduos em `downloads/` removidos à mão).
    As 3 faixas importadas foram **mantidas** na library.
- [x] **Corrida hook×landing CORRIGIDA e E2E completo 15/15** (2026-12-22):
      `sources.rs`+`slskd/locate.rs`: `opus_conversion_in_progress()` detecta
      os temporários ocultos do hook (`.flac2opus.*.tmp`/`.opus.tmp.*.opus`)
      nas pastas da task e, enquanto faltam arquivos, `locate_files` reporta
      vazio (landing defere paciente em vez de importar o prefixo);
      `MAX_LANDING_WAITS` 10->20 (~10 min). Testes: **140 passed** no
      `droppedneedle-acquire` (incl.
      `conversion_temps_only_count_in_the_files_own_folders`).
      Patch regenerado (1132 linhas, 6 arquivos), imagem rebuildada no host
      e redeployada na LXC. E2E (`Amaranthe - Maximalism`, peer `larue`):
      logs mostram `located=9/15` e `13/15` com
      `slskd FLAC to Opus conversion still in progress; landing waits`,
      defers de 30s em 30s e, ao concluir a conversão,
      **`outcome="imported" imported=15`** — os 15 `.opus` estão em
      `library/Amaranthe/Maximalism (2016)/` com tags completas gravadas
      pelo DN (MusicBrainz IDs, ISRC, barcode — conferir com
      `ffprobe -show_entries stream_tags`, sensível a caixa) e `downloads/`
      limpo pela cleanup. As 3 faixas parciais de Beast In Black (run
      anterior) seguem na library; completar aquele álbum é opcional.
- [x] **Beast In Black – From Hell With Love completo 13/13** (2026-12-22):
      após failovers ruins (`deveng` 0 arquivos; `zorprimal` lento 1/26,
      cancelado), pick manual do peer `xtdeck` (slot livre) baixou 13/13 →
      hook → import **10 + 3 held**. Os 3 held eram `target_occupied`
      (duplicatas das 3 faixas já na library) e foram descartados via
      `POST /api/v3/held/1/discard` (resposta `discarded: 3`); library
      ficou com os 13 `.opus`. `downloads/` limpo.
- [x] **Preferência de qualidade: FLAC primeiro; sem FLAC, o melhor lossy**
      (2026-12-22):
  - Hook `flac2opus.sh`: converte `.flac`, `.mp3`, `.m4a`, `.wav`, `.ape`,
    `.wv` → Opus `128k` VBR (`-application audio`, `compression_level 10`,
    esforço máximo) no mesmo diretório, validates `ffprobe`, apaga o
    original (só o `.opus` fica). `.opus`/`.ogg` pousam como estão.
  - Patch DN: `CONVERTED_SOURCE_EXTENSIONS` no locator e em `remote_folders`;
    `recipe_fit`/`names_format`: WAV/APE/WV leem por FLAC, M4A com bit depth
    (ALAC) por FLAC, M4A/AAC por MP3 (bitrate). Testes **140 passed**.
  - Receita atualizada via API:
    `[flac hi_res, mp3 320_plus (>=320), mp3 custom 256–319]` — o
    `quality_min` derivou para `mp3_256`, `quality_recipe_status=valid`.
  - **E2E fallback MP3→Opus**: `Within Temptation – The Unforgiving` (peer
    `ricky6067`, MP3 320, slot livre): 16 arquivos baixados/convertidos,
    **`outcome="imported" imported=15`** em
    `library/Within Temptation/The Unforgiving (2011)/` (`.opus` ~127 kbps),
    `downloads/` limpo. Log de espera durante a conversão confirmado.
  - Imagem funcional `b4d864099ffa` deployada e validada nos dois E2Es.
    Build 5 `95972d0ba4d8` (só troca o texto do log para “download to Opus”)
    **carregada e redeployada** após o `ssh-add ~/.ssh/nitro` do usuário:
    container recriado, `/health`=200, login bearer OK e receita preservada
    (`quality_min=mp3_256`, status `valid`). Library conferida: 43 `.opus`
    (Amaranthe 15 + Beast 13 + Within Temptation 15).
- [x] **Gluetun preparado e comentado** no `music/slskd/docker-compose.yaml`
      (+ `GLUETUN_*`/`WIREGUARD_*` vazios no `.env.example`), rota atual
      mantida pela `wg0` do gateway. Compose validado com `podman-compose
      config`; arquivo deployado na LXC sem recriar containers.
      **→ Superado em 2026-12-23: Gluetun ativo (ver §14).**
- [x] **Jellyfin = só vídeos** (NanoPi/gateway; confirmado nas notas do
      Obsidian). Não escaneia a library de música; atualizado README/NOTES.
- [x] **Navidrome**: README criado em `music/navidrome/README.md` com o
      passo a passo p/ **LXC AlmaLinux no Transpeed** (`10.10.10.66`,
      host Armbian, 4 cores/3,8 GiB, ainda sem lxc/podman); `.env.example`
      corrigido p/ `/mnt/hd1/Music/library` (path real no Transpeed).
- [x] `.m4a` 42→41 em `share-temp` esclarecido (2026-12-22): a
      `playlist.m3u` referencia 40 `.m4a` e **todos estão no disco** (sem
      referência quebrada); o disco tem 41 = os 40 da playlist +
      `03. Pretty Maids - Little Drops Of Heaven.m4a` (fora da playlist).
      Nenhuma remoção pelo fluxo; o `42` do inventário inicial foi erro de
      contagem. `share-temp` segue com 112 `.opus` intocados.
- [x] **fsck do hd1 executado** (2026-12-23): janela com player/
      almadocker/emulatorjs parados + slskd parado na 230 e hd1
      desmontado no host; `fsck.exfat -n` (exfatprogs instalado no host)
      reportou **clean: 10907 diretórios, 296800 arquivos, sem erros** —
      o “not properly unmounted” era só a flag do power-cycle. Remontado
      e tudo religado (LXC via scope delegado, containers via
      `podman start`, slskd na 230); DN/Navidrome/sonic/HTTPS em 200.
      Upgrade de confiabilidade feito junto: `x-systemd.device-timeout=120s`
      p/ hd1/hd2 no fstab (o disco USB pode levar ~5 min no spin-up).
- [x] **Navidrome validado localmente** (2026-12-22): imagem
      `deluan/navidrome` subiu no host de teste com amostras reais da
      library (28 `.opus`): `/ping` 200 e scan importou **15 + 13 faixas**.
      Container de teste removido.
- [x] **LXC `player` criada no Transpeed (unprivileged)** — desvio
      documentado: o pedido era Ubuntu 26.04, mas **Ubuntu 26.04, Ubuntu
      24.04 e Debian 12 não sobem** como unprivileged neste kernel
      (`systemd` morre antes do journal: `Failed to create /init.scope
      control group: Permission denied`; reproduzido nas três distros e
      até com a config clonada do `almadocker`). **AlmaLinux 9.9 subiu**
      (mesmo padrão do `almadocker`, que roda há 15 dias) e foi adotada.
      Detalhes:
  - Criada como usuário `juca` (unprivileged, idmap `0→100000`), config
    clonada do `almadocker` (`~/.local/share/lxc/player/config`) +
    limites: `memory.max=1.5GiB`, `memory.high=1.125GiB`,
    `memory.swap.max=1GiB`, `cpu.weight=500`, `pids.max=2048`,
    `net.ipv4.ip_forward=1`, autostart delay 10.
  - Rede: macvlan **não suportado** pelo driver → veth/lxcbr0 NAT
    (lease fixo `10.0.3.179` via hwaddr+`dhcp-host`); publicação via DNAT no host (`:4533`).
  - Bind somente-leitura `/mnt/hd1/Music/library` (host exFAT) →
    43 `.opus` visíveis dentro.
  - **Start só via scope delegado**: `systemd-run --user --scope
    -p Delegate=yes --collect lxc-start -n player` (partir de sessão SSH
    comum falha no `/init.scope`). Autostart do host usa o serviço de
    usuário (lingering ok), como as outras LXC unprivileged.
  - `io.weight` removido: controller `io` não existe neste kernel
    (start abortava). Rootfs/imagens ficam no eMMC do host
    (`~/.local/share/lxc/player/rootfs`); **não** usar `/mnt/hd1`
    (exFAT) p/ rootfs/imagens de container.
  - Usuário `juca` criado dentro (senha definida pelo usuário, **não**
    registrada em doc algum) + chave SSH `nitro.pub` instalada.
- [x] **Sound analysis builtin do DN ligada** (2026-12-22): o pedido era
      Ubuntu/AudioMuse, mas o DN já traz MusicNN embutido (200 medidas/
      faixa, `GET /library/tracks/{id}/similar` + similaridade no
      Subsonic/`sonicSimilarity`). Estava **off**; ligada via
      `PUT /api/v3/settings/library/sound-analysis`
      (`sound_analysis_enabled=true`). Estado medido: `running`, CPU
      ~115% do container, mas **0/54 analisadas após ~17 min** (primeira
      faixa ainda não concluiu; estimativa interna ~7400s ≈ 2h) — o
      MusicNN/tract neste Celeron 1-core é lento demais p/ uso prático
      imediato. Fica ligado em background (não trava o serviço);
      `/similar` responde 404 enquanto a faixa não é analisada. Quem
      cobre similaridade hoje é o sonic-bridge lite (abaixo).
- [x] **sonic-bridge (lite) como serviço nativo na `player`** (2026-12-22):
      `music/sonic-bridge/` (script + units systemd versionadas em
      `music/sonic-bridge/systemd/`). Análise librosa (excerto 90s,
      chroma STFT, commit incremental) das **54 faixas** em ~15 min na
      `player` (primeira versão inteira/CQT foi morta por lenta demais
      no ARM). Serviço `sonic-bridge.service` (User=juca, porta 8099,
      `ExecStartPre` de análise incremental) + timer de 6h
      (`sonic-analyze.timer`), ambos enabled. API:
      `/health` (54), `/similar?track=Scientist` → mesmo álbum +
      *Fire and Ice* cross-artist. Playlist `.m3u` gerada em
      `library/Playlists/similar-the-scientist.m3u` e **auto-importada
      pelo Navidrome** (10 faixas). Porta 8099 publicada via DNAT
      (unit do host atualizada). Papel agora: ponte p/ o lado Navidrome
      (playlists); similaridade em tempo real p/ clientes fica com o
      builtin do DN. Sem Docker (nativo, como pedido), ~340MB RSS no pico.
- [x] **DN migrado da LXC 230 p/ a `player`** (2026-12-23): imagem ARM64
      montada na player a partir de binários **cross-compilados no desktop**
      (`cargo zigbuild --target aarch64-unknown-linux-gnu.2.28`, 16m25s;
      frontend pré-compilado no x86) + `ffmpeg` do Debian. O build nativo
      na TV Box foi **abandonado** (swap-thrash derrubou o host 2×; crate
      `droppedneedle-library` sozinho pede ~1,4-2,6 GB de RSS).
      Migração: backup tarball na 230
      (`~/backups/droppedneedle-230-pre-player-20261223175139.tar.gz`),
      DN parado na 230, `cache/config` copiados p/ `/opt/droppedneedle`
      na player, compose rootful (`docker-compose.player.yaml` no repo,
      bind `/mnt/hd1/Music:/data`). Validações: login OK, library 54
      faixas, sound builtin com **54/54 analisadas** (terminou na 230
      durante a janela) e `/similar` respondendo; URL do cliente slskd
      atualizada p/ `http://10.10.10.230:5030` e CIDR da chave no
      `slskd.yml` passou a incluir `10.10.10.66/32` (teste de conexão:
      `valid:true`, slskd 0.26.2.0). Publicação: DNAT `:8688` no host
      Transpeed (unit `lxc-player-nat.service` atualizada) e Caddy do
      gateway apontando `droppedneedle.home.lan` → `10.10.10.66:8688`.
      **slskd continua na LXC 230** (rota wg0 da OCI preservada).
      Rollback: parar o DN na player e religar o da 230 (dados intactos lá).
- [x] ⚠️ **Disco `/mnt/hd1` (exFAT USB) falhando** (2026-12-23): após
      reinserção do HD pelo usuário, erros de leitura em setores iniciais
      (`Input/output error` até no `ls` local); mounts caíram e as LXC
      não subiram no boot (timeout de device de 5s no fstab < spin-up USB
      de ~5 min). Corrigido no host: `x-systemd.device-timeout=120s` no
      fstab (hd1/hd2) e `ExecStartPre` do `lxc-autostart` do usuário agora
      espera `lxcbr0` **e** `/mnt/hd1/Music/library` (até 300s). O disco
      voltou a montar/listar; o `fsck.exfat` dessa época foi executado depois e veio limpo (ver
      bullet “fsck do hd1 executado” acima). Monitores root das LXC de usuário no boot podem precisar
      de stop como root (`-P ~/.local/share/lxc`) + start via scope
      delegado como `juca` (padrão já usado nesta sessão).
- [x] **bliss-bridge + plugin nativo Navidrome `bliss`** (2026-12-23):
      alternativa leve ao AudioMuse-AI usando **bliss-rs** (23 features:
      MFCC/espectro/chroma/tempo) — sem TensorFlow/Postgres/Python pesado.
      Novo diretório `music/bliss-bridge/`:
  - `analyzer/` (Rust `bliss-scan`, bliss-audio 0.14 sem decoder embutido):
    decodifica com `ffmpeg` CLI (PCM f32 22.05 kHz mono, 120 s), grava
    `bliss.json` incremental (mtime+size), varredura de 54 faixas em
    **258 s (~4,8 s/faixa)** na Cortex-A53. Cross-compilado no desktop
    (`cargo zigbuild aarch64-unknown-linux-gnu.2.28`, 1,2 MB).
  - `server.py` (stdlib): join `bliss.json` × `navidrome.db`
    (`media_file.id ↔ path`), z-score + L2 + cosseno; endpoints
    `/health`, `/api/similar_tracks` (item_id, n), `/api/artist_tracks`,
    `/api/similar_artists`, `/api/find_path`; porta **8110**.
  - `plugin/` (TinyGo 0.40.1 → `bliss.ndp`, WASM): implementa
    `metadata.SimilarSongsByTrackProvider`/`ByArtist`/`SimilarArtists` +
    ABI OpenSubsonic `sonicSimilarity` (`nd_get_sonic_similar_tracks`,
    `nd_find_sonic_path`); chama `http://127.0.0.1:8110`.
  - Podman rootful na `player` (host net, `./data` e `/navidrome` rw,
    `/music` ro): container `bliss-bridge` em `/opt/bliss-bridge`
    (`docker-compose.yaml` no repo; loop de rescan a cada 30 min).
  - Navidrome (`/opt/navidrome/docker-compose.yaml` + variante no repo
    `music/navidrome/docker-compose.player.yaml`): `ND_PLUGINS_ENABLED=true`,
    `ND_PLUGINS_AUTORELOAD=true`, `ND_AGENTS=bliss,deezer,listenbrainz`;
    `bliss.ndp` em `/data/plugins`, habilitado via
    `/app/navidrome plugin enable bliss` (CLI).
  - **Validação real**: `plugin list` mostra `bliss ... ENABLED=true`;
    log `Loaded plugin capabilities="[MetadataAgent SonicSimilarity]"`;
    `/health` `{"status":"ok","tracks":54,"artists":4,"unmatched_bliss":0}`;
    `getOpenSubsonicExtensions` anuncia `sonicSimilarity`;
    `getSimilarSongs2` e `getSonicSimilarTracks` retornam similares do
    bliss (ex.: Sinéad → Stairway to the Skies / Green Eyes / Endlessly);
    `getArtistInfo2` dispara `/api/similar_artists?n=150` no bridge.
  - **Gotcha**: bliss-audio 0.14 tem **23** features (não 20) — guarda
    inicial de 20 descartava tudo (corrigido no analyzer e no server).
  - Build reproduzível: `music/bliss-bridge/scripts/build.sh` (desktop,
    Podman) gera `dist/bliss-scan` e `dist/bliss.ndp`.
  - O sonic-bridge lite antigo (`music/sonic-bridge/`, porta 8099) fica
    como fallback/CLI; o caminho do Navidrome agora é o plugin `bliss`.
- [x] **bliss-bridge v0.2.0 (Fase 1+2 de melhorias)** (2026-12-23):
      revisão/qualidade sobre o plugin bliss:
  - `server.py` agora gerencia o próprio loop de scan (entrypoint só executa
    o server): primeiro scan no boot, rescan a cada `RESCAN_INTERVAL` (30 min)
    ou **sob demanda via SIGHUP** (`podman kill -s HUP bliss-bridge`); após o
    scan o cache do índice é invalidado.
  - `/health` ganhou `version`, `last_scan_at` (mtime do bliss.json) e `now`.
  - `bliss-scan`: cache de falhas — após 5 falhas consecutivas o arquivo só é
    re-tentado após 7 dias (ou se mudar); resumo mostra `failed (N cached)`.
  - `find_path` corrigido (nunca excede `count` itens; destino sempre é o
    último) e código morto removido (`exclude_artist_id`, const do plugin);
    plugin `bliss.ndp` v0.1.1 (sem mudança de comportamento).
  - Compose do bridge: `mem_limit: 300m` + healthcheck (python urllib).
  - Testes unitários `music/bliss-bridge/tests/test_server.py` (python3 puro,
    7 casos: z-score, similar/dedupe/unknown, artist/similar artists,
    find_path count+destino) integrados ao `scripts/build.sh` junto com
    `cargo clippy` consultivo; 7/7 passando.
  - Rebuild/redeploy feitos na `player` (imagem e .ndp novos) e revalidados:
    `/health` `{"version":"0.2.0","tracks":54,...,"last_scan_at":...}`;
    scan incremental 0 s (54 unchanged, cache de falhas `0 cached`);
    **SIGHUP validado** (`podman kill -s HUP bliss-bridge` → scan imediato);
    `find_path` ≤ count itens; clippy 0 warnings (as_chunks/is_multiple_of).
  - **Gotcha novo**: trocar o `bliss.ndp` no `plugins/` recarrega o WASM mas
    o plugin volta `ENABLED=false` e `sonicSimilarity` some das extensões
    (anúncio fixado no boot) → `plugin enable bliss` + `podman restart
    navidrome`. Revalidado: extensão anunciada, `getSimilarSongs2` voltou a
    usar o bliss (Stairway/Green Eyes/Endlessly).
- [x] **bliss-bridge v0.3.0 / plugin 0.1.2 — Fase 3 (2026-12-23)**:
  - **Analyzer v2 (extrato deslocado)**: features extraídas de 120 s a
    partir de **45 s** da faixa (intros longas não dominam); faixas < ~55 s
    caem para decode desde 0 s; `DB_VERSION=2` no `bliss-scan` invalida
    JSON v1 e força reanálise (validado nativo x86: v1→v2 reanalisou,
    trilha sintética de 30 s fez fallback 23 features; 2ª rodada incremental
    0 analisadas). Reanálise na `player`: 54/54 em **313 s**, 0 falhas.
  - **Plugin 0.1.2**: novos providers `SimilarSongsByAlbum` (centroide do
    álbum → `/api/similar_album_tracks`) e `ArtistTopSongsProvider`
    (`getTopSongs` → `/api/artist_top_tracks`, faixas do artista ordenadas
    pela proximidade ao centroide do artista). Server v0.3.0 com
    `albums` no índice (coluna `album_id`) e `/health` com `"albums": 4`.
  - Testes `tests/test_server.py` **9/9** (novos: album/dedupe, artist top).
  - **Validação real** (2026-12-23):
    - `/api/similar_album_tracks?album_id=0VTaILFfqGktJB9djgt6YU` → Amaranthe
      (Leave Everything Behind live, Burn With Me live, Limitless, Endlessly),
      nenhuma faixa do álbum de origem;
    - `/api/artist_top_tracks?artist_id=1DoOWuNmvoPPzDcV79LWgj` → Lost, Sinéad,
      In the Middle of the Night, Iron (Within Temptation);
    - Subsonic `getTopSongs.view?artist=Within Temptation` → **ok** e log do
      bridge mostra `GET /api/artist_top_tracks` (plugin E2E);
    - `getSimilarSongs2` ok (Stairway to the Skies, Lost, Shot in the Dark);
      `getOpenSubsonicExtensions` continua anunciando `sonicSimilarity`.
  - **sonic-bridge lite aposentado** na `player`:
    `systemctl disable --now sonic-bridge.service sonic-analyze.timer`
    (ambos inactive+disabled, porta 8099 fechada, 0 processos); arquivos em
    `/home/juca/sonic-bridge/` preservados; units/código no repo em
    `music/sonic-bridge/` (+ banner de aposentado no README) como fallback/CLI.
    Navidrome e bliss-bridge seguiram 200.
  - Deploy: imagem `localhost/bliss-bridge:latest` (a3fc74788fb0), `.ndp`
    0.1.2 + `plugin enable bliss` + restart do Navidrome (gotcha do watcher).
  - **Follow-up (2026-12-23)**: `SimilarSongsByAlbum` confirmado **E2E via
    Subsonic** — `getSimilarSongs2.view?id=<album_id>&count=5` (o provider
    externo resolve qualquer entidade; `playSimilar` da UI usa o mesmo
    endpoint) → bridge log `GET /api/similar_album_tracks?album_id=...&count=5`
    200, retornando Amaranthe fora do álbum. `getSimilarSongs2` com
    `id=<artist_id>` → `/api/artist_tracks` idem. UI 0.65 não tem botão
    "Instant Mix" no menu de álbum (só faixa/artista); clientes Subsonic
    podem usar album_id.
  - **M4A pendency esclarecida**: E2E M4A nativo já estava validado 11/11
    (Coldplay, 2026-12-22; `sanitize_metadata` no hook); library atual
    confirmada: 54 `.opus` = Amaranthe 15 + Beast in Black 13 + Coldplay 11
    + Within Temptation 15. Não há peer M4A novo necessário.
- [x] **bliss-bridge v0.4.0 / plugin 0.1.3 — re-análise + Fase de ideias (2026-12-23)**:
  - **Re-análise** (evidência): diversidade fraca (6/10 do mesmo artista no
    Instant Mix), 4/23 dims quase constantes (std 0,025–0,04), coluna
    `genre` vazia (gênero vive no `tags` jsonb), 1 duplicata ("Faster" ×2).
  - **Média de 2 janelas (analyzer v3, `DB_VERSION=3`)**: features = média
    das análises de 2 janelas de 60 s (45–105 s e 105–165 s); janelas curtas
    caem para a anterior ou para excerto completo desde 0 s. Scan em
    **2 workers** (`BLISS_WORKERS`, mpsc+Mutex) — 55 faixas em **240 s**.
    Validado nativo x86 (30 s/100 s/200 s) e na `player` (reanálise 51/55,
    4 unchanged, 0 falhas).
  - **Ranking**: `STD_FLOOR=0.1` (dims quase constantes não amplificam
    ruído), `MAX_PER_ARTIST=2` (diversidade: 1ª passada limita por artista,
    2ª passada completa; validado: 4 WT + 2/2/2), `PLAY_WEIGHT=0.25`
    (reforço log por `annotation.play_count`; play counts entram no índice).
  - **`duration`** no payload (`SongRef.Duration` no plugin) — validado
    (302.29 s etc.).
  - **requiredHosts restrito a `127.0.0.1`** (era `*`): conferido no código
    do Navidrome (IP explícito passa no `checkPrivateDial`) e validado E2E.
  - **Playlist "Sonic Mix da Semana"** (herança do sonic-bridge, sem
    librosa): thread no server.py gera/atualiza playlist via Subsonic API
    (token auth) a cada 7 dias (1ª rodada ~2 min pós-boot; índice vazio →
    retry em 5 min). Credenciais (`ND_USER`/`ND_PASSWORD`) só no compose da
    player (fora do repo — guard no sed procura `- ND_PASSWORD=`, não o
    comentário). Validado: playlist criada com 25 faixas (seed: Endlessly –
    Amaranthe); `getPlaylists` mostra `Sonic Mix da Semana (25)`.
  - Testes **12/12** (+ std floor, diversidade, play boost); build limpo
    (0 warnings). Deploy: imagem 87e1c722596b, plugin `bliss 0.1.3 true`,
    `sonicSimilarity` anunciado, `getSimilarSongs2` com nova ordem diversa.
- [x] **bliss-bridge v0.4.1 — `/api/explain`, gênero/BPM e filtros (2026-12-23)**:
  - **Metadados**: gêneros lidos do `tags` jsonb (`media_file.tags.genre`,
    com fallback na coluna `genre` que vem vazia no Navidrome 0.65) e BPM
    da coluna `bpm` ou estimado da feature 0 do bliss (`(v+1)*103` BPM;
    -1 = sem batida). Payload ganhou `genres` e `bpm` (plugin ignora campos
    extras; sem bump de `.ndp`).
  - **Filtros**: `similar_tracks`, `artist_tracks` e `similar_album_tracks`
    aceitam `genre` (case-insensitive) + `bpm_min`/`bpm_max` (aplicados aos
    candidatos; filtro inválido → HTTP 400).
  - **`/api/explain?item_id=&other_id=`**: cosine/similarity, `shared_genres`,
    `same_artist`/`same_album`, `bpm_delta` e as dimensões que mais
    contribuem (`z_seed[i]*z_other[i]`) com nomes do bliss (`top_contributions`
    e `top_opposite`).
  - **Playlist**: `PLAYLIST_GENRE=<gênero>` opcional restringe seed e faixas;
    default continua todos os gêneros.
  - **Validado ao vivo na `player`** (imagem `ed972fab4ba3`, `/health`
    v0.4.1, 55 faixas, scan incremental 0 s): payload com
    `genres:["Symphonic","Gothic Metal"], bpm:108`; filtro `genre=Symphonic`
    → 11/11 coerentes; `bpm_min/max` → 29 faixas no intervalo (102–164 BPM
    no geral); `/api/explain` seed→"Shot in the Dark" devolveu 0.7921,
    gêneros compartilhados, delta 11 BPM e top contrib tempo 0.3346;
    `bpm_min=abc` → 400; playlist "Sonic Mix da Semana" (25) intacta;
    plugin `bliss 0.1.3 true`. Testes **14/14** (+gêneros/BPM/filtros/explain).
    Compose local da player mantém `ND_USER`/`ND_PASSWORD` (fora do repo).
- [x] **Navidrome no ar na `player`** (2026-12-22): Podman rootful dentro
      da LXC (padrão `almadocker`), compose em `/opt/navidrome` na LXC;
      scan importou **43 faixas**; `/ping` 200 dentro e da LAN via DNAT
      `10.10.10.66:4533` (unit de host `lxc-player-nat.service`, cópia em
      `music/navidrome/host/`, enabled+active). **Admin criado pelo
      usuário** (`juca`; senha fora de qualquer doc) e login validado
      via Subsonic `ping.view` -> `status:"ok"` (Navidrome 0.65.0).
- [x] **Autostart das LXC unprivileged do Transpeed sem login**: linger do
      `juca` já estava ativo e `lxc-autostart.service` (usuário) enabled,
      mas **sem `Delegate=yes`** o systemd de dentro falhava no
      `/init.scope` — era por isso que precisava logar e subir na mão.
      Criado drop-in `~/.config/systemd/user/lxc-autostart.service.d/delegate.conf`
      (`Delegate=yes`, `TimeoutStopSec=120`) + `daemon-reload`;
      `podman-restart.service` enabled dentro da `player`.
- [x] ⚠️ **Incidente `lxc-net`**: o restart da ponte durante a criação
      derrubou `almadocker`/`emulatorjs` (monitores viraram root;
      containers internos do `almadocker` caíram). Recuperado: stop como
      root (`-P ~/.local/share/lxc`) + start como `juca` via scope
      delegado — as três LXC voltaram `RUNNING`/unprivileged e os
      containers internos do `almadocker` (samba, attic(-db),
      diskover(-es)) religaram. **Não reiniciar `lxc-net` sem planejar
      a religada das LXC do usuário.**
- [x] **M4A nativo ponta a ponta 11/11** (2026-12-22) — com achado no caminho:
  - Peer `kringelorde` (Metallica M4A 257k) **não aceita enqueue**
    (timeout 5s do slskd, 2 tentativas; tasks canceladas, sem resíduos).
  - Peer seguinte: Coldplay – *A Rush of Blood to the Head* (M4A, `Zwolle.NL`,
    slot livre): download **11/11** → hook converteu → landing rejeitou
    com `corrupt`: `invalid comment key '❤'` (chave herdada do M4A via
    `-map_metadata 0`; o DN recusa ao regravar o comentário Vorbis).
  - **Correção no hook**: `sanitize_metadata()` remove chaves fora de
    `0x20–0x7D` exceto `=` antes de validar; **bug do remux**: o temp de
    limpeza terminava sem extensão (`.6620`) e o ffmpeg não inferia o
    muxer — corrigido p/ sufixo `.opus` + `-f opus`. Validado com MP3
    sintético contendo `❤=1` (chave removida, `title`/`artist` intactos).
  - Arquivos já convertidos do Coldplay sanitizados à mão (mesma chave) e
    task reimportada (`POST /downloads/tasks/{id}/reimport`, resposta pode
    demorar >30s): **`outcome="imported" imported=11`**, 11 `.opus` em
    `library/Coldplay/A Rush of Blood to the Head (2002)/`, `downloads/`
    limpo. Library total: **54 `.opus`** (43 + 11). Navidrome pega o álbum
    no scan agendado (1h) ou manual pela UI.

## 8. Acesso e segredos (regras, nunca valores aqui)

| Item | Onde está | Regra |
| --- | --- | --- |
| Credenciais Soulseek + login web do `slskd` | `music/slskd/.env` (LXC) `SLSKD_SLSK_*`, `SLSKD_*` | Nunca no YAML (`slskd` não interpola `${VAR}` no YAML). |
| API key DN↔slskd | `music/slskd/config/slskd.yml` → `web.authentication.api_keys.droppedneedle` (só LXC 230) | Bater com a cadastrada no DN; CIDR inclui `10.10.10.66/32` (DN) e `10.89.0.0/24` (origem via Gluetun). |
| API key Explo↔slskd | `~/workspace/lab/services/music/slskd/config/slskd.yml` na LXC 230 → `web.authentication.api_keys.explo` | Chave **separada** da do DN (criada em 2026-12-25); CIDR `127.0.0.1/32,::1/128,10.10.10.230/32,10.10.10.66/32,10.0.3.179/32,10.89.0.0/24`; o valor bate com `SLSKD_API_KEY` em `/opt/explo/state/.env` na player. Backups `.bak.pre-explo`/`.bak.pre-explo-cidr` na LXC 230. |
| Chave WireGuard do Gluetun | `music/slskd/.env` (só LXC 230, `600`, backup `.env.pre-gluetun.bak`) | Peer `10.66.66.7/32` na `wg0` da OCI; chave privada nunca no repo/prompts. O slskd não recebe essas variáveis no ambiente. |
| Admin Downtify | `music/downtify/admin-credentials.txt` (só LXC 230, `600`) | Senha inicial `admin`/`downtify` já trocada; nunca colar valor. Cookies YouTube/chaves ficam em `music/downtify/data/` (SQLite local, ignorado pelo git). |
| UI do Explo | `/opt/explo/.env` na LXC `player` (`600`) | `EXPLO_UI_USERNAME=explo`/`EXPLO_UI_PASSWORD` forte gerada; o compose recusa subir sem elas. Nunca no repo/logs. |
| Runtime/segredos do Explo | `/opt/explo/state/.env` na LXC `player` (`600`) | `SYSTEM_*` (conta admin de serviço `explo` do Navidrome, senha só aqui), `SLSKD_API_KEY` e `LISTENBRAINZ_USER`/`LISTENBRAINZ_USER_TOKEN` (`krazer`, token validado). `state/` é local (rootfs da LXC, bind `:Z`) e ignorado pelo git; `state/data/` guarda logs/cache. |
| Admin DN | `/opt/droppedneedle/admin-credentials.txt` na LXC `player` (só rootfs local, `600`) | Login API: `POST /api/v3/auth/login {username,password,transport:"bearer"}` → Bearer. **Não colar valores em prompt/commit/log.** |
| Chave de criptografia DN | `/opt/droppedneedle/config/data_enc.key` na LXC `player` (só rootfs local) | Sem ela o banco existente não abre as credenciais salvas. Backup obrigatoriamente junto. |
| Dados locais do DN | `/opt/droppedneedle/{config,cache,plugins,imports}` na LXC `player` | SQLite/cache/segredos só no rootfs da LXC, nunca no ex-FAT/CIFS; o compose atual (`docker-compose.player.yaml`) não usa `.env` (env inline + `/mnt/hd1/Music:/data`). |

SSH: `juca@10.10.10.230` (LXC 230, Alpine, Podman rootless, sudo disponível
p/ `juca`) e `juca@10.10.10.66` (Transpeed/player). Host de API:
DN `http://10.10.10.66:8688`, Navidrome `http://10.10.10.66:4533`,
slskd `http://10.10.10.230:5030`, Downtify `http://10.10.10.230:8000`,
Explo `http://10.10.10.66:7288` (`https://explo.home.lan`).

## 9. Troubleshooting rápido

- **DN/slskd caídos após build:** o `build.sh` para o `slskd` p/ liberar RAM
  e só religa no `trap EXIT` — build morto = `slskd` parado. Religar:
  `podman start slskd` (ou `podman-compose up -d` na pasta dele).
- **Imagem DN não aparece na LXC:** dangling `<none>` de ~572 MB = builds
  interrompidos no frontend. Não insistir na LXC: buildar no host (§5).
- **TLS/timeout em clone/fetch na LXC:** conferir MTU 1380 da `eth0`.
- **`podman build` travando / `pasta`:** o `/dev/net/tun` do CT 230 foi
  concedido (2026-12-23), então `pasta`/`slirp4netns` funcionam; para build
  use sempre `--isolation chroot --network host`. O `slskd` usa Gluetun
  (rede bridge `slskd_default`); o `downtify` segue em `network_mode: host`.
- **Gluetun/slskd `unhealthy` ou API key recusada:** ver
  [`slskd/README.md`](slskd/README.md) (TUN no CT, peer `.7` na OCI, DNAT
  `50300/50301` → `10.66.66.7`, CIDR `10.89.0.0/24`).
- **Downtify:** login admin só em `admin-credentials.txt`; YouTube bloqueado
  pelo IP da OCI sem cookies; ver [`downtify/README.md`](downtify/README.md).
- **Hook não roda:** `podman exec slskd ls -l /app/config/scripts/`;
  conferir `integrations` (plural) no YAML e `SLSKD_CONFIG`.
- **Conversion não casa no locator:** nome remoto tem de terminar em
  `.flac` (case-insensitive); temporários têm de estar **ocultos** (ponto).
- **`cargo test` com 2 falhas de permissão:** rodou como root no container —
  repetir como não-root (§5).

---

## 10. Prompts para continuar em outro agente / harness

Copie **um** prompt por vez. Todos pressupõem acesso ao mesmo PC/LXC
(ssh `juca@10.10.10.230`, podman no host). Em harness **web** (sem shell),
cole o prompt pedindo que o agente liste os comandos e execute só com sua
aprovação, ou rode você mesmo os blocos `§5/§6` — o prompt já está escrito
para isso. **Nunca** cole segredos (senhas, `data_enc.key`, API keys) no prompt.

### 10.1 Prompt inicial (primeiro contato — cole isto num agente novo)

```text
Você vai continuar um trabalho já feito no meu homelab. Leia PRIMEIRO, nesta
ordem: services/music/NOTES.md (estado, decisões, troubleshooting), depois
services/music/droppedneedle/README.md e services/music/slskd/README.md.
Repositório: /media/juca/Data/workspace/MyRepos/services (branch main).
Servidor: LXC 10.10.10.230, ssh juca@10.10.10.230, podman rootless, Alpine/OpenRC.
Objetivo do fluxo: slskd baixa FLAC -> hook flac2opus.sh converte in-place
para Opus 128k VBR em downloads -> DroppedNeedle (imagem local
localhost/droppedneedle:3.5.0-opus = upstream v3.5.0 +
music/droppedneedle/patches/opus-import.patch) importa o .opus para library,
sem converter para .m4a. 112 FLACs de share-temp já foram convertidos.
Regras: mídia em /mnt/transpeed1/Music sem :Z; SQLite/cache do DN só nas
pastas locais; segredos só na LXC (nunca me peça para colar senhas/chaves);
builds --isolation chroot --network host; não compilar Rust na LXC (1 vCPU),
compilar no host e podman save/load. Quando terminar qualquer etapa, rode
verificação real (curl /health, ffprobe, md5, podman ps) e me diga o
resultado com evidência. Ao concluir qualquer etapa, atualize
services/music/NOTES.md (§7) E a nota do Obsidian
Linux/LXC/Music Stack - slskd DroppedNeedle Opus.md (nos dois caminhos:
/media/juca/Data/Notas/Obsidian/ e ~/gdrive/workspace/Obsidian/), incluindo
sempre um prompt atualizado de continuação. Comece verificando o estado atual (não presuma o
do NOTES.md): podman ps/images na LXC, curl :5030/health e :8688/health,
git log/status do repo, e contagem de .opus/.flac em share-temp.
```

### 10.2 Prompt "verifique e termine o deploy"

```text
Continuando o fluxo Opus do services/music/NOTES.md §5/§6/§7: verifique se a
imagem localhost/droppedneedle:3.5.0-opus existe na LXC 10.10.10.230
(podman images). Se não existir, compile no HOST seguindo o §5 (clone em
~/dn-build, NUNCA em /tmp; git apply do patch; Dockerfile.slim;
CARGO_BUILD_JOBS=4), faça podman save, scp, podman load na LXC, suba com
podman-compose up -d em music/droppedneedle e valide: curl :8688/health,
podman ps healthy, login bearer via API com as credenciais de
admin-credentials.txt (sem imprimir a senha) e GET das settings de
biblioteca/download-client. Se já existir, só valide o deploy e reporte.
Não recrie banco novo: o runtime real está em music/droppedneedle/{cache,config}
(migrado com backup em ~/backups/ na LXC) — confira antes de subir.
```

### 10.3 Prompt de teste E2E (o pendente do §7)

```text
Faça o teste E2E real do fluxo Opus (NOTES.md §7/§8.3), de preferência com o
script pronto music/droppedneedle/e2e-opus.py (python3 stdlib; lê as
credenciais via ssh sem imprimi-las, busca um álbum FLAC curto no Soulseek,
faz pick e acompanha a task). Manualmente o equivalente é:
autentique no DroppedNeedle (:8688, credenciais em
music/droppedneedle/admin-credentials.txt, transport bearer — não imprima a
senha). Escolha UM álbum curto com fonte FLAC no Soulseek: POST
/api/v3/downloads/search/album {artist_name, album_title} (ou
POST /api/v3/requests/albums com release-group MBID), acompanhe o job,
faça pick do melhor candidato FLAC (POST .../search/{job_id}/pick), e
acompanhe a task em /api/v3/downloads/tasks até terminal. Evidências
obrigatórias: .flac baixado em /mnt/transpeed1/Music/downloads, hook gerou
.opus válido no mesmo diretório (ffprobe codec=opus), nenhum .flac/oculto
residual, arquivo importado/tagueado em /mnt/transpeed1/Music/library e
task concluída sem SizeMismatch/FormatNotListed. Se o download falhar por
fila de peer, tente outro candidato/álbum curto (máx. 2 tentativas) e
reporte exatamente onde travou. Atualize o §7 do NOTES.md com o resultado.
```

### 10.4 Prompt "só diagnóstico" (qualquer harness, inclusive web)

```text
Diagnóstico rápido, sem alterar nada: leia services/music/NOTES.md §7 e me
diga o estado atual com evidência de: (1) podman ps e health :5030/:8688 na
LXC 10.10.10.230; (2) imagens droppedneedle/slskd na LXC; (3) git log -5 e
status do repo services; (4) contagem .opus/.flac/.m4a/.mp3 em
/mnt/transpeed1/Music/share-temp e se library/downloads têm resíduos;
(5) crontab do juca e /etc/local.d/music-stack.start existem?
Liste divergências entre o real e o NOTES.md. Não reinicie, não apague,
não suba containers.
```

### 10.5 Prompt para atualizar o patch numa versão nova do upstream

```text
Quero atualizar o patch Opus (services/music/droppedneedle/patches/
opus-import.patch) para a nova versão do DroppedNeedle. Procedimento:
clone o upstream em ~/dn-build (fora de /tmp) na tag/commit novo, tente
git apply --check; se conflitar, adapte SOMENTE os 5 arquivos do patch
(acquire/src/slskd/locate.rs, acquire/src/sources.rs,
acquire/src/landing/specs.rs, acquire/src/landing/quality.rs,
catalog/src/local/services.rs) preservando as decisões do NOTES.md §3.2
(.flac remoto -> .opus local; size None p/ convertidos; Opus julgado como
MP3 equivalente >=112kbps=mp3_320; sem RecipeFormat::Opus). Rode
cargo fmt e os testes de acquire/catalog num container Debian com cmake
como usuário não-root, gere o novo patch com git diff, substitua o arquivo
no repo e atualize a versão nos READMEs. Não faça deploy sem minha
aprovação.
```

### 10.6 Prompt de continuação histórico (pós-fallback MP3; ver §7 p/ estado atual)

```text
Continue o fluxo Opus do services/music/NOTES.md (§7 fechado em 2026-12-22:
corrida hook×landing corrigida; E2E FLAC 15/15 e fallback MP3 15/15; hook
converte FLAC e, sem FLAC, MP3/M4A/WAV/APE/WV→Opus 128k VBR esforço 10,
apagando o original; receita [flac, mp3 320, mp3 256-319]; Beast 13/13;
Gluetun comentado; Jellyfin só vídeos; Navidrome p/ LXC Alma do Transpeed).
Ao começar, garanta SSH na LXC: se `ssh juca@10.10.10.230 true` falhar por
chave, peça ao usuário rodar `ssh-add ~/.ssh/nitro` num terminal (a chave é
criptografada; nunca peça a senha).
Pendências, nesta ordem:
(1) Se a imagem localhost/droppedneedle:3.5.0-opus na LXC não for
    `95972d0ba4d8` (ou seja, build 5 ainda não carregado), carregue o tar
    ~/dn-build/droppedneedle-3.5.0-opus.tar do host via scp + podman load,
    recrie o container (`podman rm -f droppedneedle` + podman-compose up -d
    em music/droppedneedle) e valide /health; é só correção do texto do log.
(2) Opcional: testar candidato M4A real pelo DN (a receita aceita M4A e o
    hook converte), confirmando 15/15 importados.
(3) Acompanhar o usuário na instalação do Navidrome na LXC Alma do
    Transpeed (10.10.10.66) seguindo music/navidrome/README.md.
(4) Futuro (diagrama §12): Nginx Proxy Manager, sonic-bridge, AudioMuse-AI,
    Downtify — só se o usuário pedir.
Ao concluir cada item, atualize music/NOTES.md §7 e a nota do Obsidian
"Linux/LXC/Music Stack - slskd DroppedNeedle Opus.md" nos dois vaults
(/media/juca/Data/Notas/Obsidian/ e ~/gdrive/workspace/Obsidian/), com
evidência e novo prompt; commit/push no repo. Regras: segredos só na LXC;
mídia /mnt/transpeed1/Music sem :Z; builds no HOST em ~/dn-build (nunca
/tmp, nunca compilar Rust na LXC); rm o tar antigo antes de podman save.

```

### 10.7 Prompt curto (mobile/web, sem shell)

```text
Estou sem terminal. Com base em services/music/NOTES.md (seção 10), gere
para mim, em ordem, os comandos exatos (um bloco por máquina: host e
LXC 10.10.10.230) para: (1) verificar saúde de slskd e DroppedNeedle,
(2) buildar a imagem droppedneedle:3.5.0-opus no host e levá-la à LXC,
(3) subir o compose e validar com curl. Inclua o comando de rollback
(backup em ~/backups) e avise antes de qualquer passo destrutivo.
```

### 10.8 Prompt de continuação (2026-12-23 — Downtify + Gluetun ativos)

```text
Continue o stack de música do homelab (repo services, music/NOTES.md §14
e nota Obsidian "Linux/LXC/Music Stack - slskd DroppedNeedle Opus.md").
Estado verificado: slskd 0.26.2.0 healthy na LXC 230 DENTRO do Gluetun
(peer 10.66.66.7/32 na wg0 da OCI; tun0; DNS 1.1.1.1; kill switch);
web/API 5030/5031 publicadas na LXC; Soulseek 50300/50301 via DNAT OCI ->
10.66.66.7; CIDR da API key droppedneedle inclui 10.10.10.66/32 e
10.89.0.0/24; DN na LXC player (10.10.10.66) acessa http://10.10.10.230:5030.
Downtify 3.16.1 healthy na LXC 230 (:8000, https://downtify.home.lan via
Caddy com TLS interno); SoundCloud validado E2E e removido; YouTube/YT Music
bloqueado pelo IP da OCI sem cookies (provider order atual
["soundcloud","youtube-music"]); senha admin só em admin-credentials.txt na
LXC; .metadata/ interno do Downtify na library é oculto/esperado.
Nao ha pendencias obrigatorias. Opcionais (so se o usuario pedir):
(1) subir cookies.txt do YouTube pela UI do Downtify (fica em /data, nunca
    no repo) e testar download YouTube Music;
(2) configurar slskd como fonte no Downtify (criar API key readwrite local
    no slskd.yml com CIDR incluindo 10.89.0.0/24) e/ou integracao Navidrome;
(3) validar/aposentar o DNAT legado do host VPN 10.10.10.23 (50300/50301 ->
    10.10.10.230) se o Gluetun ficar definitivo;
(4) pinar/atualizar o digest do Gluetun e revisar o teste de inbound
    Soulseek em uso real.
Regras: segredos so nas maquinas (nunca em prompt/doc/repo); midia em
/mnt/transpeed1/Music sem :Z; builds Rust/TinyGo so no desktop; nao
reiniciar lxc-net no Transpeed sem planejar a religada das LXCs.
Rollback do Gluetun: music/slskd/README.md secao "Rollback do Gluetun"
(backups /root/rules.v4.bak.pre-gluetun e /root/wg0.conf.bak.pre-gluetun-*
na OCI; ~/.env.pre-gluetun.bak e ~/.slskd.yml.bak.pre-gluetun na LXC 230).
Ao concluir, atualize music/NOTES.md e esta nota do Obsidian nos DOIS vaults
(/media/juca/Data/Notas/Obsidian/ e ~/gdrive/workspace/Obsidian/) com
evidencia + novo prompt, e faca commit/push.
```

---

## 11. Registro de decisões (resumo)

- Opus **256k VBR in-place** (desde 2026-12-26; `libopus` + SoX 48 kHz,
  `compression_level 10`) **apenas para lossless** (`.flac/.wav/.ape/.wv` e
  `.m4a` ALAC); `.mp3`/`.m4a` AAC ficam intactos. `.opus` fica em
  `downloads`; **sem** `.m4a` posterior, **sem** `RecipeFormat::Opus`.
- Temporários **ocultos** + rename pré-conversão p/ eliminar corrida
  hook×landing; `size: None` p/ convertidos em todo o caminho de import.
- Build DN **no host** + `save/load` (LXC de 1 vCPU não concluiu o slim).
- Runtime do DN **migrado** `droppedneedle/` → `music/droppedneedle/` com
  backup tarball na LXC + md5; pastas antigas preservadas até confirmação.
- Builds/clones fora de `/tmp` (tmpfs volátil) — lição do incidente §3.5.
- Um bind CIFS único (`/data`), sem `:Z`; locais com `:Z`; MTU 1380 na LXC.
- DN e Navidrome na LXC `player` (`10.10.10.66`, Podman rootful na LXC);
  slskd/Gluetun/Downtify/Explo na LXC 230 (Podman rootless), mídia
  compartilhada via CIFS/exFAT.
- Explo mantém músicas em Opus: patch espera o hook, move `.opus` para
  `library/explo` e só marca `Present` após `MoveDownload` OK.
- **Conflito em aberto:** DroppedNeedle e Explo não devem consumir a mesma
  fila `downloads` simultaneamente; isolar antes de produção (§15).


## 12. HTTPS no Caddy do gateway (2026-12-22)

Publicados no Caddy existente da casa (LXC harden `10.10.10.27`, TLS
interno, wildcard DNS `*.home.lan` já existia no Technitium):

- `https://droppedneedle.home.lan` → `10.10.10.66:8688`
- `https://navidrome.home.lan` → `10.10.10.66:4533`
- `https://downtify.home.lan` → `10.10.10.230:8000` (adicionado em
  2026-12-23, ver §14)
- `https://explo.home.lan` → `10.10.10.66:7288` (bloco no
  `caddy/Caddyfile` do repo; aplicado no harden em 2026-12-25 com backup
  `Caddyfile.bak.pre-explo`, `caddy validate` OK e `caddy reload`; DNAT
  `:7288` no host via `lxc-player-nat.service` — ver §15)

Validados com `curl -k` (200 nos dois; certs `internal` obtidos no log).
Blocos versionados em `caddy/Caddyfile` (raiz do repo) e deployados em
`~/workspace/services/caddy/Caddyfile` no gateway (backup
`Caddyfile.bak.premusic` ao lado). ⚠️ Bind-mount de arquivo único: copiar
por cima (`cp`/scp) troca o inode e o `reload` diz “unchanged” — depois
de copiar, **reiniciar o container** `caddy-proxy` (ou escrever por
truncamento `cat >` no inode certo; o restart é o caminho seguro).

## 13. Estado-alvo (diagrama do usuário) vs. atual

Diagrama de referência guardado pelo usuário (2026-12-22): amigos/família →
Nginx Proxy Manager (HTTPS) → DroppedNeedle e sonic-bridge (custom) →
slskd/Gluetun → Soulseek; DN verifica/taggeia p/ a music library (share),
Downtify importa YouTube/Spotify p/ a mesma library; Navidrome e Jellyfin
escaneiam; Navidrome alimenta o AudioMuse-AI (`sonic analysis`), que o
sonic-bridge consulta ("who sounds alike?").

| Peça do diagrama | Atual | Delta |
| --- | --- | --- |
| Nginx Proxy Manager (HTTPS) | **Caddy existente** no gateway publica `droppedneedle.home.lan`, `navidrome.home.lan`, `downtify.home.lan` e `explo.home.lan` (todos aplicados; Explo → `10.10.10.66:7288`, HTTPS interno, §§12/14/15) | NPM do diagrama é futuro/opcional; Caddy cumpre o papel hoje. |
| sonic-bridge (custom) | Aposentado (o bliss-bridge + plugin Navidrome `bliss` cobrem similaridade/playlists; `music/sonic-bridge` permanece como histórico) | Futuro/legado. |
| AudioMuse-AI | Não existe (descartado por exigir ~8 GB RAM; substituído por bliss-bridge) | Futuro só se mudar hardware. |
| Downtify | **Em produção** na LXC 230 (`:8000`, `https://downtify.home.lan`, imagem `3.16.1`): SoundCloud validado E2E; YouTube/YT Music bloqueado por bot-check do IP da OCI sem cookies; library direto em `/mnt/transpeed1/Music/library` (§14) | Cookies YouTube via UI são opcionais; integração slskd/Navidrome não configurada. |
| Gluetun | **Ativo** na LXC 230: `gluetun` com `NET_ADMIN`+`/dev/net/tun`, `tun0` peer `10.66.66.7/32` na `wg0` da OCI; kill switch; slskd em `network_mode: service:gluetun`; web/API `5030/5031` na LXC e Soulseek `50300/50301` via DNAT OCI→`10.66.66.7`; DNS `1.1.1.1` pelo túnel (§14 e `music/slskd/README.md`) | Rollback: restaurar backups OCI (`rules.v4`/`wg0.conf`) e voltar slskd para host network. DNAT antigo do host VPN (`10.10.10.23`) preservado como legado. |
| Jellyfin escaneando música | **Não** — Jellyfin é só vídeos (NanoPi R3S/gateway, CIFS/NFS de filmes/séries/animes, ver Obsidian `Linux/Openwrt/Machines/NanoPi R3S/Docker Composes/Jellyfin.md`) | Decisão do usuário (2026-12-22): Jellyfin só vídeos; música via Navidrome. |
| Navidrome | **Em produção** na LXC `player` (`10.10.10.66:4533`, DNAT do host, admin `juca`; ver Obsidian e `music/navidrome/README.md`), com plugin `bliss` 0.1.3 e bliss-bridge v0.4.1 | Plugin/playlist semanal validados; ver nota Obsidian para detalhes. |
| Explo (complementar) | **Implantado e saudável na LXC `player`** (`http://10.10.10.66:7288`, `https://explo.home.lan`, imagem `localhost/explo:1.2.0-opus-arm64`, compose em `/opt/explo`, library `library/explo`); UI/health/refresh-only validados; conta admin de serviço `explo` no Navidrome, API key própria no slskd e ListenBrainz `krazer` (token válido, `wizard_complete=true`) configurados | Conta LB sem histórico/recomendações ainda (`createdfor` sem playlists, recomendações/top 204); isolar conflito DN×Explo na fila `downloads`; depois `--download-mode=skip` e uma faixa de teste antes de habilitar downloads/agenda (§15). |

---

## 14. Downtify + Gluetun ativo na LXC 230 (2026-12-23/24)

Pedido do usuário: “acredito que o downtify e o glueton comentado” — ou
seja, implantar o **Downtify** e **habilitar o Gluetun** que estava
comentado no compose do `slskd`. Ambos concluídos e validados; tudo o que é
segredo ficou somente nas máquinas.

### 14.1 `/dev/net/tun` no CT 230 (Proxmox `soyoz`)

- Backup `/root/ct230.conf.bak.pre-tun`.
- Adicionado em `/etc/pve/lxc/230.conf`:
  `lxc.cgroup2.devices.allow: c 10:200 rwm` e
  `lxc.mount.entry: /dev/net/tun dev/net/tun none bind,create=file 0 0`.
- `pct reboot 230`; `/dev/net/tun` passou a existir no CT
  (`crw-rw-rw- 1 nobody nobody 10,200`); `slirp4netns` instalado via
  `apk add` e `pasta`/`slirp4netns` validados (antes era o que impedia rede
  bridge/port publishing do Podman rootless).

### 14.2 Gluetun ativo (kill switch do slskd)

- Repo (`music/slskd/docker-compose.yaml`): serviço `gluetun` habilitado,
  imagem `docker.io/qmcgaw/gluetun:latest@sha256:6de0e8b9...` (índice
  multiarch; digest local da imagem puxada em 2026-12-23),
  `cap_add: [NET_ADMIN]`, `devices: /dev/net/tun`, portas `5030:5030` e
  `5031:5031`, `FIREWALL_INPUT_PORTS=5030,5031`,
  `FIREWALL_VPN_INPUT_PORTS=50300,50301`, healthcheck `wget` no
  `127.0.0.1:9999`. `slskd` com `depends_on: [gluetun]`,
  `network_mode: service:gluetun` e **sem `env_file`** (só recebe
  credenciais SLSKD, `TZ` e `MUSIC_BASE_PATH`; a chave WireGuard não entra no
  ambiente do slskd). `x-podman: {in_pod: false}` preservado.
- `.env` do slskd na LXC (600, backup `~/.env.pre-gluetun.bak`):
  `GLUETUN_VPN_SERVICE_PROVIDER=custom`, `GLUETUN_VPN_TYPE=wireguard`,
  `WIREGUARD_PRIVATE_KEY` (gerada na LXC; **nunca** no repo), chave pública
  do servidor OCI (mesma de `oracle-gateway/gerar_peers_OCI.sh`),
  `WIREGUARD_ADDRESSES=10.66.66.7/32`, endpoint OCI `155.181.176.184:51820`,
  `WIREGUARD_DNS=1.1.1.1`. `.env.example` atualizado com placeholders;
  `config/slskd.yml.example` atualizado com o CIDR novo.
- OCI (`ubuntu@155.181.176.184`): peer `10.66.66.7/32` adicionado à `wg0`
  (backup `/root/wg0.conf.bak.pre-gluetun-*`; aplicado com `wg syncconf`, sem
  derrubar peers). `netfilter-persistent`/iptables: `PREROUTING` (nat)
  `tcp 50300:50301` → DNAT `10.66.66.7` (antes `10.66.66.2`) e `FORWARD`
  `ACCEPT -d 10.66.66.7/32 -p tcp --dport 50300:50301`; backup
  `/root/rules.v4.bak.pre-gluetun`; `netfilter-persistent save` conferido em
  `/etc/iptables/rules.v4`. O DNAT antigo do host VPN `10.10.10.23` →
  `10.10.10.230` ficou legado/ignorado (preservado para rollback).
- Config real do `slskd` na LXC: backup `~/.slskd.yml.bak.pre-gluetun`;
  `web.authentication.api_keys.droppedneedle.cidr` passou a
  `127.0.0.1/32,::1/128,10.10.10.66/32,10.89.0.0/24`. Motivo: com o slskd
  no netns do Gluetun, chamadas à porta publicada chegam com origem na rede
  podman do Gluetun (visto `10.89.0.3` antes; após recriar o gluetun ele
  passou a `10.89.0.5` — por isso o CIDR é `/24`, não `/32`). Antes o DN
  apanhava `401/Unauthorized` no log.
- Topologia: túnel WireGuard **aninhado** — `Gluetun (tun0 10.66.66.7)` →
  rota padrão da LXC (`10.10.10.23`) → endpoint público da OCI → `wg0` da
  OCI (peer `.7`) → Internet. MTU discovery do Gluetun ajusta `tun0` para
  1320 (sem `NET_RAW`, aviso benigno); sem necessidade de MSS clamp manual.
- Validação real: `gluetun` e `slskd` `healthy`; `podman exec gluetun cat
  /tmp/gluetun/ip` → `155.181.176.184` (IP público da OCI); `ip route` dentro
  do netns mostra default via `tun0`; `wget https://api.ipify.org` dentro do
  slskd → IP da OCI; DNS do slskd resolvido por `127.0.0.1` (DNS interno do
  Gluetun); `/health` do slskd `Healthy` em `127.0.0.1:5030` e
  `10.10.10.230:5030`; logs do slskd “Connected to the Soulseek server”/
  “Logged in ... as juca800” (aparece um `TimeoutException` não fatal em
  `RefreshUserStatistics` pós-login; conexão e saúde permanecem OK);
  conexão TCP externa para `155.181.176.184:50300` completou handshake
  (DNAT → `.7` → `tun0` → slskd) antes e depois de recriar com a imagem
  pinada. Após a recriação, `podman exec slskd env` confirmou 0 variáveis
  `WIREGUARD_*` no slskd e o `gluetun` passou a usar eth0 `10.89.0.5`
  (coberto pelo CIDR `/24`).
- Autostart/cron na LXC 230: `/etc/local.d/music-stack.start` garante
  `/run/user/1000`, sobe `gluetun`+`slskd` e `downtify`; crontab do `juca`:
  `*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run gluetun
  slskd downtify >/dev/null 2>&1`.
- Rollback documentado em `music/slskd/README.md` (restaurar
  `rules.v4.bak.pre-gluetun`/`wg0.conf.bak.pre-gluetun-*` na OCI e voltar
  `slskd` a `network_mode: host`; DNAT legado do host VPN continua ativo).

### 14.3 Downtify 3.16.1 implantado

- Novo serviço no repo em `music/downtify/`:
  `docker-compose.yaml`, `.env.example`, `README.md`, `data/.gitkeep`;
  `.gitignore` ignora `music/downtify/.env`, `admin-credentials.txt` e
  `data/*` (menos `.gitkeep`).
- Na LXC 230: imagem `ghcr.io/henriquesebastiao/downtify:3.16.1`,
  `network_mode: host`, `:8000`, sem `keep-id` (root do container rootless
  mapeia para `juca` no host), `./data:/data:Z` local e binds CIFS sem `:Z`
  (`.../library:/downloads` e `.../downloads:/slskd`). Segredos/estado
  (SQLite, settings, cookies, yt-dlp) ficam em `./data` no rootfs da LXC.
- Healthcheck definido no compose via Python `urllib` em `/api/health`
  (a imagem 3.16.1 não traz HEALTHCHECK próprio); validado com `podman
  healthcheck run downtify`.
- Senha admin inicial `admin`/`downtify` trocada; a credencial nova está só
  em `~/workspace/lab/services/music/downtify/admin-credentials.txt` (600) na
  LXC. **Nunca** colar em repo/docs/prompts.
- Caddy do gateway (`10.10.10.27`): bloco `downtify.home.lan` adicionado em
  `caddy/Caddyfile` (`reverse_proxy 10.10.10.230:8000`, `tls internal`,
  `crowdsec_protect`), copiado para o harden, `caddy validate`/`reload` OK.
  Validado HTTPS com SNI/Host corretos: `/api/health` 200 e
  `POST /api/auth/login` 200 (`signed_in: true`).
- Provider SoundCloud validado E2E: faixa real baixada em
  `library/Kevin MacLeod/...` (ffprobe 120,6 s, ~321 kbps, tags OK), depois
  removida via API com fila e diretórios vazios limpos. Provider order
  persistida: `["soundcloud","youtube-music"]`.
- YouTube/YouTube Music seguem bloqueados pelo IP da OCI com “Sign in to
  confirm you're not a bot” (testados clientes/cookies ausentes). Para usar,
  subir `cookies.txt` pela UI (**Settings → YouTube cookies**), que fica em
  `./data`, nunca no repo.
- A library ganhou `.metadata/` (metadados/imagens de artista internos do
  Downtify); é diretório oculto e não é música — apenas observar se o
  Navidrome o ignora como esperado.
- Integrações opcionais não configuradas: slskd como fonte no Downtify (exige
  API key readwrite local com CIDR `10.89.0.0/24`) e integração Navidrome.
- **Pendências obrigatórias:** nenhuma. Opcionais: cookies YouTube/teste
  YouTube Music, integrações Downtify (slskd/Navidrome), revisão do DNAT
  legado e acompanhamento do inbound real do Soulseek.

---

## 15. Explo + adaptação Opus e revisão da stack (2026-12-25)

Revisão geral da stack a pedido do usuário; decisão para o Explo: **manter
músicas em Opus** e adaptar o Explo a esperar/localizar o `.opus` gerado pelo
hook `flac2opus.sh`, sem mover o FLAC/MP3 original. Depois do pedido
“continue e aplique no player”, o Explo foi **implantado na LXC `player`**
(ver §15.4); a pendência de credenciais ficou restrita ao ListenBrainz e ao
isolamento DN×Explo.

### 15.1 Código e patch (`music/explo/patches/opus-migration.patch`)

- Base: Explo **`v1.2.0`**, commit
  `51449865c526c88f05b246b4d2447efc204854d2`; patch gerado com prefixos
  `a/`/`b/` e revalidado com `git apply --check` + `git apply` em clone limpo
  seguido de `go test ./src/downloader/...` e `go vet ./src/downloader/...`
  (Go 1.25 em container, desktop).
- `src/downloader/opus_local.go` (novo): `resolveDownloadedFile` resolve o
  nome remoto anunciado para o arquivo local pós-hook:
  `.flac/.mp3/.m4a/.wav/.ape/.wv` (case-insensitive) → `<stem>.opus`;
  `LocalFilePending` enquanto o original existe ou há temporários ocultos
  (`.<name>.flac2opus.*.tmp`, `.<stem>.opus.tmp.*.opus`); `LocalFileReady`
  quando só o `.opus` final existe; `LocalFileMissing` se ausente. `.opus` e
  `.ogg` nativos exigem o próprio arquivo.
- `src/downloader/monitor.go`: no fluxo `slskd`, não marca `Present` nem faz
  `Cleanup` durante a conversão; espera até `CompletedAt` +
  `SLSKD_CONVERT_TIMEOUT` (minutos, default `15`; fallback `StallDuration`);
  só marca `Present`, incrementa sucesso e limpa após `MoveDownload` OK. Em
  timeout/falha de move/arquivo ausente, marca a faixa como skipped, limpa o
  registro e não a inclui na playlist. Caminho legado (Lidarr/outros) intacto.
- `src/downloader/slskd.go`: `MoveDownload` resolve o arquivo via helper,
  rejeita pending/missing, usa `.opus` como fonte e atualiza `track.File`;
  `RenameTrack` usa a extensão da fonte resolvida.
- `src/config/config.go`: `MonitorConfig.ConvertTimeout` + `SlskdMon`
  `ConvertTimeout` lendo `SLSKD_CONVERT_TIMEOUT` (default 15).
- `src/downloader/opus_local_test.go` (novo): cobre pending/ready/missing,
  temporários ocultos, extensões/Unicode, `MoveDownload` preferindo `.opus`,
  path template, timeout e monitor (espera conversão, timeout, falha de move).
- `sample.env` e `src/web/sample.env`: documentam `SLSKD_CONVERT_TIMEOUT`.
- `EXTENSIONS` padrão continua `flac,mp3,m4a,wav,ape,wv`: `.opus` nativo é
  aceito pelo patch, mas fica fora do filtro padrão porque
  `MIN_BITRATE=256` descartaria Opus típico de 128–192 kbps.
- Obs.: o `Dockerfile` upstream usa tags móveis (`node:20-alpine`,
  `golang:1.25-alpine`, `python:3.12-alpine`) e o `docker/start.sh` faz
  `pip install --upgrade yt-dlp` no boot + cron; o stack usa só `slskd` (sem
  YouTube), mas revisar/pinar se YouTube for habilitado.

### 15.2 Arquivos de deploy no repo

- `music/explo/docker-compose.player.yaml` (**em uso**): Podman rootful na
  LXC `player`, `in_pod: false`, `network_mode: host` (`:7288`),
  `PUID=0`/`PGID=0`, `./state:/opt/explo/state:Z`, library
  `/mnt/hd1/Music/library/explo:/data` e `/mnt/hd1/Music/downloads:/slskd`
  (exFAT **sem** `:Z`), UI autenticada por
  `EXPLO_UI_USERNAME`/`EXPLO_UI_PASSWORD`, `EXECUTE_ON_START=false`.
- `music/explo/docker-compose.yaml` (referência): mesma ideia para Podman
  rootless na LXC 230 com CIFS, não implantada.
- Healthcheck Python em `GET /api/ui/setup-status` (público, devolve JSON;
  rotas de configuração seguem atrás de sessão).
- `music/explo/.env.example` (Compose) e `explo.env.example` (runtime em
  `state/.env`): modelos sem segredos. O usuário do Navidrome deve ser um
  **usuário de serviço admin dedicado** (ex.: `explo`), pois o Explo chama
  `startScan` e o Navidrome exige admin nesse endpoint; alternativa é usuário
  comum + `ADMIN_SYSTEM_USERNAME`/`ADMIN_SYSTEM_PASSWORD`.
- `music/explo/build-player.sh` (novo): build ARM64 híbrido no desktop —
  frontend `node:20-alpine` e binário Go `GOARCH=arm64` em containers x86,
  imagem final `localhost/explo:1.2.0-opus-arm64` sobre
  `ghcr.io/lumepart/explo:v1.2.0@sha256:59d16de0...` (manifest arm64) +
  `COPY explo-arm64 /opt/explo/explo`; `--save` gera tar para `scp` +
  `podman load` na player. Nada é compilado na TV Box. O `build.sh` antigo
  gera a imagem x86 `localhost/explo:1.2.0-opus` para a LXC 230 (referência).
- `music/explo/README.md`: runbook da player (build ARM64, deploy, estado
  atual, piloto `--download-mode=skip`, pendências, diagnóstico/rollback).
- `music/slskd/config/slskd.yml.example`: API keys separadas `droppedneedle`
  e `explo` (placeholders), `role: readwrite`. O real na LXC 230 **ganhou a
  chave `explo`** (2026-12-25) com
  `cidr: 127.0.0.1/32,::1/128,10.10.10.230/32,10.10.10.66/32,10.0.3.179/32,10.89.0.0/24`
  e backups `.bak.pre-explo`/`.bak.pre-explo-cidr`.
- `caddy/Caddyfile`: bloco `explo.home.lan` → `10.10.10.66:7288` (TLS
  interno + CrowdSec), aplicado no harden e recarregado.
- `music/navidrome/host/lxc-player-nat.service`: DNAT do host Transpeed
  ganhou `:7288` → `10.0.3.179:7288` (+ `FORWARD`), aplicado e ativo; backup
  `/etc/systemd/system/lxc-player-nat.service.bak.pre-explo` no host.
- `.gitignore`: ignora `music/explo/.env`, `music/explo/state/.env` e
  `music/explo/state/*`, mantendo `.gitkeep`.

### 15.3 Estado e pendências de implantação

- [x] Construir a imagem ARM64 no desktop (`./build-player.sh --save`),
      transferir e `podman load` na LXC `player` (**implantado na player**,
      não na LXC 230 — decisão do usuário “aplique no player”).
- [x] Criar credenciais reais **somente na LXC player**: `/opt/explo/.env`
      (UI), `/opt/explo/state/.env` (senha da conta admin de serviço
      `explo` do Navidrome e `SLSKD_API_KEY`) e chave `explo` no
      `slskd.yml` real da LXC 230; `slskd` reiniciado e API validada.
- [x] Preencher `LISTENBRAINZ_USER=krazer`/`LISTENBRAINZ_USER_TOKEN` em
      `/opt/explo/state/.env` (token só na player; nunca no repo/notas),
      `WIZARD_COMPLETE=true`; API `validate-token` 200 `valid=true`
      `user_name=krazer`. **Conta ainda sem histórico:** `createdfor` →
      `count=25, playlist_count=0, playlists=[]`; recomendações e top
      recordings → HTTP 204. O piloto `weekly-exploration` depende de o LB
      gerar playlist (scrobbles/histórico) ou de playlist importada/`api`
      após haver recomendações.
- [ ] Resolver o conflito DroppedNeedle × Explo na fila `downloads` antes de
      habilitar downloads (o Explo move o `.opus` para `library/explo`; o DN
      também pode tentar importar o mesmo arquivo). Não ligar
      `SLSKD_MIGRATE_DOWNLOADS=true` em produção antes de teste isolado.
- [x] Subir o container, validar healthcheck/UI/login; `--refresh-only`
      validou o `startScan` com a conta admin de serviço.
- [ ] Rodar `weekly-exploration --download-mode=skip`, depois teste com uma
      única faixa; só então habilitar agendamento (`*_SCHEDULE`) na UI.
- [x] Publicar: DNAT `:7288` no host Transpeed (`lxc-player-nat.service`) e
      Caddy `https://explo.home.lan` → `10.10.10.66:7288` aplicados e
      validados (HTTP 200).
- [ ] Conferir `Navidrome` escaneando `library/explo` com faixas reais (a
      pasta está vazia; o bind ro da library já inclui a subpasta).

### 15.4 Implantação do Explo na LXC `player` (2026-12-25)

Pedido do usuário: “continue e aplique no player”. Tudo abaixo foi validado
em 2026-12-25; segredos só nas máquinas, nada impresso em logs/respostas.

- **Imagem ARM64:** `localhost/explo:1.2.0-opus-arm64` (247 MB, `arch=arm64`),
  montada no desktop por `music/explo/build-player.sh` sobre a runtime
  oficial `ghcr.io/lumepart/explo:v1.2.0@sha256:59d16de0...`; binário
  `/opt/explo/explo` com sha256
  `b7cd37afbe1db42b4bf1023e44f1ab48726e549283637dde03c2b4268a5e3703`
  (frontend buildado com `VITE_VERSION=v1.2.0-opus`, Go 1.25
  `GOARCH=arm64`, CGO off). Transferida via `scp` do tar (237 MB) e
  carregada com `podman load` na player; tar removido de `/tmp`.
- **Runtime na player:** `/opt/explo/{docker-compose.yaml,.env,state/.env}`
  (`700`/`600`), `/opt/explo/state/data/` (logs/cache), `library/explo`
  criada em `/mnt/hd1/Music` (exFAT 0777, ainda vazia). Container `explo`
  `Up (healthy)` com `network_mode: host`, `:7288`, `restart:
  unless-stopped` e `podman-restart.service` enabled.
- **Navidrome:** conta de serviço `explo` (`isAdmin=true`, id
  `00BHZcRJPhr2lvhhCT4N03`) criada via API nativa do Navidrome; login
  `/auth/login` 200 e Subsonic `getUser.view` `status=ok` + `adminRole=true`
  validados; senha só em `/opt/explo/state/.env`. `--refresh-only` no
  container retornou `library refresh triggered` (rc=0), confirmando o
  `startScan` com a conta de serviço.
- **slskd:** chave `explo` (64 hex) adicionada ao `slskd.yml` real com
  backup; CIDR atualizado para incluir `10.10.10.66/32` e `10.0.3.179/32`
  (origem real da player) e `slskd` reiniciado (`/health` 200, log “Logged
  in to the Soulseek server as juca800”); chamada
  `GET /api/v0/application` a partir da player retornou 200.
- **Publicação:** unit do host `lxc-player-nat.service` atualizada com
  DNAT/FORWARD `:7288` → `10.0.3.179:7288` (backup `.bak.pre-explo`,
  `daemon-reload` + restart, `active`); `http://10.10.10.66:7288` responde
  200. Caddy do harden recebeu `explo.home.lan` → `10.10.10.66:7288`
  (backup `Caddyfile.bak.pre-explo`, validate OK, reload via `caddy reload`);
  `https://explo.home.lan` 200 (DNS `explo.home.lan` → `10.10.10.27`).
- **Validação da UI:** `GET /api/ui/setup-status` 200
  `{"wizard_complete":false}`; `GET /api/ui/auth/status` 401 sem sessão;
  `POST /api/ui/login` com o usuário `explo` 200 + `auth/status`
  `{"auth_disabled":false,"authenticated":true}`; `/api/ui/config` expõe só
  as chaves preenchidas (sem imprimir valores).
- **ListenBrainz (2026-12-25, após credenciais do usuário):**
  `LISTENBRAINZ_USER=krazer` + token gravados em `/opt/explo/state/.env`
  (modo `600`, valor nunca impresso), `WIZARD_COMPLETE=true` no mesmo
  arquivo; `setup-status` passou a `{"wizard_complete":true}` e
  `/api/ui/config` autenticado mostra `LISTENBRAINZ_USER=krazer` e token
  presente. `GET https://api.listenbrainz.org/1/validate-token` → 200
  `{"valid":true,"user_name":"krazer"}`. Porém
  `user/krazer/playlists/createdfor` → `playlist_count=0, playlists=[]` e
  `cf/recommendation/user/krazer/recording` / `stats/.../recordings` → 204
  (conta sem histórico ainda). Nenhum download executado.
- **Pendente:** histórico/playlist gerada no ListenBrainz para `krazer`
  (bloqueia o piloto `weekly-exploration` no modo `playlist`), conflito
  DN×Explo na fila `downloads` (bloqueia download real) e teste com faixa
  única.

### 15.5 Riscos e pontos de atenção

- **Competição na fila `downloads`** é o maior risco operacional; isolar
  fluxos (ex.: desabilitar importação automática do DN para a fila do Explo
  ou usar outra instância/pasta) e validar com uma faixa antes de produção.
- **exFAT ~96% cheio** em `/media/juca/Data` (desktop) e risco de corrupção:
  evitar gravações desnecessárias e planejar backup/fsck; mídia em
  `/mnt/hd1/Music` (Transpeed) também exige cuidado.
- **Segurança:** segredos só na LXC (`600`), nunca em repo/docs/prompts/logs;
  UI do Explo sem login é insegura (o compose exige as variáveis); CrowdSec
  não é autenticação; não expor `:7288` à Internet.
- **Tags móveis** em imagens (`gluetun` já pinada por digest; Navidrome e
  base do Explo não); considerar pinar em manutenção futura.
- **Patch e upstream:** se atualizar o Explo além da `v1.2.0`, regenerar o
  patch a partir de `music/explo/patches/opus-migration.patch` e rodar os
  testes Go novamente.

---

## 16. Evolução "Spotify-like" — execução das Fases 1–6 (2026-12-26)

Sessão executada em ordem com validações reais; segredos nunca foram
impressos em logs/respostas (apenas checagens de presença/status). Backups
`.bak.pre-*` criados nas máquinas antes das mudanças.

### 16.1 Fase 1 — Hook FLAC → Opus 256k VBR (lossless-only)

- `music/slskd/config/scripts/flac2opus.sh` atualizado no repo e na LXC 230
  (backup `flac2opus.sh.bak.pre-opus256`; md5 novo
  `4aa50a8d757bb80a0b085872123aa461`).
  - `BITRATE="${OPUS_BITRATE:-256k}"` (concordado com o usuário; 256k VBR).
  - `is_lossless_source`: converte `.flac`, `.wav`, `.ape`, `.wv` e `.m4a`
    **somente** se `ffprobe` retornar `codec_name=alac`; `.mp3` e `.m4a` AAC
    ficam intactos (nada de transcodificação lossy→lossy).
  - FFmpeg com reamostragem SoX de alta precisão:
    `-af "aresample=48000:resampler=soxr:precision=28"`, `libopus`,
    `-b:a "$BITRATE" -vbr on -compression_level 10 -application audio
    -map_metadata 0`; mantém `sanitize_metadata`, temporário oculto, `mv`
    atômico, validação `ffprobe` e rollback em erro.
- Container `slskd` tem FFmpeg 9.1 com `--enable-libopus` e
  `--enable-libsoxr` (confirmado em `ffmpeg -buildconf`).
- Teste real em `/app/downloads/opus256-test-*` (limpo ao fim):
  - FLAC e M4A ALAC → `.opus` codec=opus, 48000 Hz, ~272 kbps VBR;
  - MP3 320 e M4A AAC permaneceram byte-a-byte intactos (SHA-256 igual);
  - nenhum resíduo em `downloads` após o teste.
- Política DN via API (`/api/v3/settings/download-clients/policy`):
  `quality_min=mp3_256`, `quality_max=lossless`, `quality_cutoff=lossless`,
  `upgrade_allowed=false`, `quality_recipe=[flac hi_res, mp3 320_plus >=320,
  mp3 custom 256–319]`, `quality_recipe_status=valid`. É a preferência máxima
  por FLAC/lossless; Opus >=112 kbps mapeia para `mp3_320` (patch) e é aceito
  (192k e 256k).
- ⚠️ **Caveat registrado:** o patch `opus-import.patch` ainda lista
  `.mp3`/`.m4a` em `CONVERTED_SOURCE_EXTENSIONS` (espera `.opus` do hook
  antigo). Com o hook agora preservando lossy, o fallback MP3/AAC do DN
  precisará aceitar o arquivo original quando não houver `.opus` (ajuste de
  patch + rebuild ARM64 em sessão futura); FLAC/lossless está 100% validado.

### 16.2 Fase 2 — Downtify/YouTube Music pela WAN residencial (CT 230)

- Alterado `/etc/network/interfaces` do CT 230: `gateway 10.10.10.23` →
  `gateway 10.10.10.1` (backup `/etc/network/interfaces.bak.pre-wan`),
  aplicado em runtime com `ip route replace default via 10.10.10.1 dev eth0
  metric 1 onlink` (sem reiniciar interface/VPN; SSH LAN permaneceu).
- Validação de segurança:
  - `podman exec slskd wget -qO- https://ifconfig.me` → `155.181.176.184`
    (OCI, dentro do túnel Gluetun/kill switch);
  - `podman exec downtify python ... ifconfig.me` → `177.139.99.155`
    (WAN residencial TIM);
  - `gluetun`/`slskd`/`downtify` healthy; Gluetun continua com `tun0`
    (peer `10.66.66.7/32`) e `/tmp/gluetun/ip = 155.181.176.184`.
- Downtify 3.16.1 inspecionado sem expor segredos:
  - providers `["soundcloud","youtube-music"]`, `format=mp3/320`, accepts
    library_only=false;
  - **stream-only/ouvir sem gravar:** `/api/stream` (URL direta temporária) e
    `/api/stream/file?video_id=` (cache em `/data/stream_cache`, LRU 256 MB,
    fora da library); **Saved Links** (`/api/library/saved-links`) sem baixar;
  - teste real YouTube Music: busca retornou 20 resultados; `stream/file`
    respondeu `206 audio/mp4` (Range 1 MiB), cache local ~3,3 MB e **zero**
    arquivos novos na library — YouTube/YT Music agora funciona pela WAN TIM
    sem cookies;
  - cookies: `configured=false`, `locked=false`. Passo exato para quando
    precisar: UI `https://downtify.home.lan` → **Settings → YouTube cookies**
    → enviar `cookies.txt` Netscape e salvar (fica em `/data`, ignorado pelo
    git; API equivalente `POST /api/cookies`; nunca colocar no repo).
- `README` do downtify atualizado com estado, stream/saved links e cookies.

### 16.3 Fase 3 — Descoberta (ListenBrainz + bliss + DroppedNeedle)

- **Navidrome:** durante a sessão o container estava `unhealthy` sem processo
  vivo (estado Podman inconsistente após recriação anterior via
  `lxc-attach`); recuperado com `systemd-run --no-block
  --property=KillMode=none --working-directory=/opt/navidrome` + recreate do
  compose. Voltou `healthy`; plugin `bliss 0.1.3 ENABLED=true`.
- **ListenBrainz no Navidrome:** `user_props` estava vazio e não havia
  `ND_LISTENBRAINZ_*`. Configurado o usuário principal `juca` via API nativa
  `PUT /api/listenbrainz/link` com o token já validado do `krazer` (lido de
  `/opt/explo/state/.env` no servidor, nunca impresso) → `{"status":true}`;
  `GET` confirma `status=true`; DB ganhou `user_props` key
  `ListenBrainzSessionKey`; `GET /api/listenbrainz/link` → `{"status":true}`.
- Estado atual do ListenBrainz (`krazer`): `listen-count=20`,
  `playlists/createdfor` `playlist_count=0` (recomendações/top ainda 204).
  **Orientação:** importar histórico antigo (Spotify/Last.fm) em
  `https://listenbrainz.org/settings/import/` para destravar Weekly
  Exploration/Weekly Jams sem esperar semanas; os scrobbles do Navidrome
  agora alimentam o `krazer` automaticamente.
- **bliss-bridge:** `/health` `0.4.1`; na checagem inicial 82 faixas
  analisadas vs 83 linhas em `media_file` — a diferença era 1 linha
  `missing=1` do teste antigo `Kevin MacLeod – Hustle` (arquivo já removido
  do disco em teste do Downtify); 82 faixas reais = 82 analisadas
  (`unmatched_bliss=0`). Plugin respondeu `getOpenSubsonicExtensions`
  (inclui `sonicSimilarity`), `getSimilarSongs2` por faixa e por álbum.
  Após o E2E da Fase 6 e nova faixa, `bliss` foi para **83 faixas/11
  artistas/13 álbuns**, `unmatched_bliss=0`; Instant Mix via Subsonic
  retornou `Maximize`, `From Hell With Love`, `No Easy Way Out`.
- **DroppedNeedle descoberta/preview:** `listenbrainz reads_enabled=true`,
  `lastfm enabled=false`, `personalization=allow`, `discover` populado
  (ex.: Radio: Takida); `GET /api/v3/discover/track-preview` para
  Within Temptation – Sinéad retornou `preview_url`, `duration_s=30`,
  `provider=itunes` (200). Previews de 30 s ativos antes de pedir FLAC.
- **After new imports/exports:** disparar `startScan` Navidrome e
  `podman kill -s HUP bliss-bridge` (implementado no export script da Fase 4).

### 16.4 Fase 4 — Isolamento DN×Explo + exportação do Explo

- Criados no repo:
  - `music/explo/scripts/run-playlist.sh` (implantado em
    `/opt/explo/run-playlist.sh`): `flock` exclusivo, pré-checagem de
    transferências ativas no slskd e tasks DN `downloading`/`processing`
    (task `queued` antiga fica congelada e não bloqueia), `podman pause
    droppedneedle` para `download-mode normal|force`, executa o Explo CLI
    dentro do container (`WEB_UI=false`, `--replace-playlist=false`) e
    `podman unpause droppedneedle` sempre via `trap`. `skip` não pausa.
    Teste controlado: pré-checagem OK → pausou DN → playlist inválida saiu
    com erro de validação (sem download) → DN despausado
    (`running=true paused=false`).
  - `music/explo/scripts/export-to-library.sh` (implantado em
    `/opt/explo/export-to-library.sh`): exporta `library/explo/<rel>` →
    `library/<rel>` via rename atômico no mesmo exFAT (fallback cópia
    temporária + replace), sem sobrescrever: idêntico (sha256) remove
    origem; diferente = conflito e origem preservada (código 2); limpa dirs
    vazios mantendo `library/explo`; dispara `startScan` no Navidrome (admin
    de serviço lido de `/opt/explo/state/.env`, sem imprimir) e `SIGHUP` no
    `bliss-bridge`. Modos `--dry-run`, `--all`, `--track`, `--artist`,
    `--starred-only`, `--min-age-days`, `--no-scan`. `--starred-only` lê
    somente `SELECT` no `navidrome.db` (`annotation.starred=1` do usuário
    `juca`).
  - `music/explo/systemd/explo-export.{service,timer}` instalados em
    `/etc/systemd/system` na player, `daemon-reload` feito, **disabled e
    inactive** (não habilitar sem aprovação do piloto; timer diário 04:30
    roda `--all --starred-only --min-age-days 7`). Habilitar depois:
    `systemctl enable --now explo-export.timer`.
- Opção escolhida para exportação: movimento direto atômico (preserva tags
  do Explo e não depende do DN/imports), validado com a faixa real
  `Evanescence/Fallen (2003)/02 - Bring Me to Life.opus`:
  1. movida temporariamente para `library/explo/Evanescence/Fallen (2003)/`;
     rescan Navidrome mostrou path `explo/Evanescence/...`;
  2. `--all --dry-run` e `--track "Bring Me" --dry-run` listaram o MOVE;
     `--all --starred-only --dry-run` retornou 0 (sem estrela);
  3. `star.view` no Navidrome → `--starred-only --dry-run` passou a listar 1
     (`annotation item_type=media_file starred=1`);
  4. execução real `--all --starred-only` moveu de volta para
     `library/Evanescence/Fallen (2003)/`, removeu dirs vazios
     (`library/explo` vazio), disparou `startScan` + SIGHUP;
     arquivo reapareceu no caminho padrão, DB atualizado, `bliss` 83
     faixas; estrela de teste removida via `unstar.view` ao final.
- `README` do explo atualizado com seção de isolamento/exportação. Ainda
  não houve download real de playlist do Explo nem ativação de agenda.

### 16.5 Fase 5 — Storage Podman rootless (`vfs` → overlay + fuse-overlayfs)

- Diagnóstico: `/usr/bin/fuse-overlayfs` presente, mas o Podman 5.3.2/Alpine
  **não aceita** `--storage-driver=fuse-overlayfs` (`driver not supported`);
  o modo suportado é `driver = "overlay"` com
  `[storage.options] mount_program = "/usr/bin/fuse-overlayfs"` no
  `~/.config/containers/storage.conf` (testado em HOME/storage temporário:
  `Native Overlay Diff: false` e container alpine OK).
- Migração executada com aprovação do usuário:
  - backup `~/.config/containers/storage.conf.bak.pre-fuse` e
    `~/backups/crontab.pre-fuse.bak`;
  - parada `slskd`/`downtify`/`gluetun`; storage antigo movido para
    `storage.vfs.bak`; novo `~/.config/containers/storage.conf` com overlay +
    `/usr/bin/fuse-overlayfs`; `podman info` confirmou driver overlay,
    `Native Overlay Diff: false`, executável fuse-overlayfs;
  - imagem `localhost/slskd-ffmpeg:latest` **rebuildada** (`podman build
    --isolation chroot --network host`, 415 MB, id
    `a28683995f9f...`); `podman-compose up -d` em `music/slskd` (puxou
    gluetun digest) e `music/downtify` (puxou 3.16.1); configs/dados/CIFS
    preservados (md5 do hook dentro do container permaneceu
    `4aa50a8d...`);
  - containers agora usam GraphDriver `overlay`; `gluetun`/`slskd`/
    `downtify` healthy; `/health` 200; `slskd` egresso `155.181.176.184`,
    `downtify` `177.139.99.155`;
  - backup vfs antigo removido (`storage.vfs.bak`; cleanup com `podman
    unshare rm -rf` após permissões de subuid): storage novo **1,1 GB** vs
    13,4 GB antigo; `df -h /` do CT caiu de ~14,1 GB (38%) para **1,8 GB
    (5%)**.
- **Cron corrigido:** `podman healthcheck run` aceita só 1 container por
  chamada; a linha antiga com 3 nomes não atualizava o `slskd` (ficava
  `(starting)`). Agora são 3 linhas separadas (`gluetun`, `slskd`,
  `downtify`) a cada 2 min; todos healthy.
- Rollback documentado: restaurar `storage.conf.bak.pre-fuse` +
  `crontab.pre-fuse.bak`, parar containers, remover storage overlay com
  `podman unshare rm -rf ~/.local/share/containers/storage` e recriar vfs
  (`driver = "vfs"`) re-puxando/rebuildando imagens (o backup vfs foi
  removido após validação para liberar disco; configs e dados nunca foram
  apagados).

### 16.6 Fase 6 — E2E ponta a ponta e documentação

- **Streaming Downtify:** validado na Fase 2 (YouTube Music `206
  audio/mp4`, cache local de 3,3 MB, nada novo em library); após a
  migração, `downtify` recriado e `/api/health` ok.
- **E2E DroppedNeedle (1 faixa FLAC):** `POST /api/v3/requests/tracks` com
  `Evanescence – Bring Me to Life` (recording MBID
  `c24eb26a-04d6-4f09-9449-9bc334f78ede`, Fallen, release
  `f1f737d3-1576-389b-b92e-d42c078ee6e5`):
  - task `49fd3efa36d34ccb9316791a3ccf857d`: `queued` → download 1/1 via
    slskd/Gluetun → `processing` → `completed` (`outcome=imported
    imported=1`);
  - o primeiro peer falhou e gerou um `.opus` órfão em
    `downloads/[2003] Fallen/` (fora da task re-tentada); a task foi
    blocklistada para aquele source e o peer seguinte entregou a faixa; o
    órfão foi removido manualmente após confirmar logs;
  - arquivo final: `/mnt/hd1/Music/library/Evanescence/Fallen (2003)/02 -
    Bring Me to Life.opus`, 7.848.435 bytes, `codec_name=opus`,
    `sample_rate=48000`, 2 ch, `~264.725 kbps` VBR (256k SoX), tags
    MusicBrainz completas (recording MBID `c24eb26a…`, album MBID
    `2187d248…`, ISRC etc.) + `cover.jpg`/`.lrc`;
  - `startScan` Navidrome → media_file do path presente; `SIGHUP` no
    `bliss-bridge` → `/health` 83 tracks/11 artistas/13 álbuns,
    `unmatched_bliss=0`; `getSimilarSongs2` para a nova faixa → `Maximize`,
    `From Hell With Love`, `No Easy Way Out` (bridge e Subsonic OK).
- **Exportação Explo:** testada com a mesma faixa (ver §16.4): `--dry-run`,
  `--starred-only` antes/depois de `star.view`, move real de
  `library/explo/...` → `library/Evanescence/Fallen (2003)/`, limpeza de
  dirs vazios, rescan Navidrome + HUP `bliss`, remoção da estrela de teste.
- **Docs:** `slskd/README.md`, `droppedneedle/README.md`,
  `downtify/README.md`, `explo/README.md`, `NOTES.md` e nota Obsidian
  `Linux/LXC/Music Stack - slskd DroppedNeedle Opus.md` (ambos os vaults)
  atualizados; `Linux/Openwrt/Rede Casa/05 - LXC Containers.md` ganhou nota
  da mudança de rota do CT 230 (gateway direto WAN TIM) e backup.
- **Pendências explícitas:** (1) importar histórico no ListenBrainz para
  destravar playlists do `Explo`; (2) piloto `weekly-exploration
  --download-mode=skip` e depois 1 faixa real via `run-playlist.sh` antes de
  habilitar timer/agenda; (3) ajustar `opus-import.patch` para importar
  MP3/M4A AAC nativos (hook agora preserva lossy) + rebuild ARM64 do DN;
  (4) linha `missing=1` do Kevin MacLeod permanece no DB do Navidrome
  (inofensiva; não afeta as 83 faixas reais/analisadas).
