# `DroppedNeedle` — gestão da biblioteca e pedidos (LXC Alma `player`)

Componente de importação/gestão da biblioteca do fluxo de música self-hosted.
Desde 2026-12-23 roda na **LXC AlmaLinux 9.9 `player`**, no host Transpeed
(`10.10.10.66`), com Podman **rootful** dentro da LXC, `network_mode: host` e
UI/API em `:8688` (publicada pelo host via unit `lxc-player-nat.service` e
pelo Caddy em `https://droppedneedle.home.lan`). O `slskd` continua na LXC
`10.10.10.230`, acessado em `http://10.10.10.230:5030`.

> O compose `docker-compose.yaml` e o `build.sh` deste diretório são o
> **legado da LXC 230** (Podman rootless); o runtime atual na `player` usa
> `docker-compose.player.yaml`, imagem ARM64
> `localhost/droppedneedle:3.5.0-opus-arm64` e os dados em `/opt/droppedneedle`
> na LXC `player`. Detalhes de migração/build no [`../NOTES.md`](../NOTES.md)
> §7. Não subir o compose legado da 230 sem confirmar que é rollback.

## Topologia e armazenamento

```text
Host Transpeed (10.10.10.66, ARM64)
└─ /mnt/hd1/Music/{downloads,library,share-temp}
   └─ LXC player (Alma 9.9, rootful Podman, host net)
      └─ droppedneedle :8688
         ├─ /data/library     (= /mnt/hd1/Music/library)  ← slskd/LXC 230 / CIFS
         ├─ /data/downloads   (= /mnt/hd1/Music/downloads)
         └─ /data/share-temp  (= /mnt/hd1/Music/share-temp)

LXC 230 (10.10.10.230): Gluetun + slskd :5030/:5031
  └─ downloads CIFS (/mnt/transpeed1/Music/downloads) → hook flac2opus.sh → .opus
       └─ DroppedNeedle (player) importa/tagueia para library (sem .m4a)
```

Na LXC 230 o mesmo CIFS aparece como `/mnt/transpeed1/Music`; no host
Transpeed a árvore é `/mnt/hd1/Music`. O compose da `player` monta
`/mnt/hd1/Music:/data` (bind do host Transpeed para dentro da LXC).

| Caminho | Uso |
| --- | --- |
| `/opt/droppedneedle/config` na LXC `player` | `data_enc.key` (segredo), configurações; runtime local, nunca no CIFS. |
| `/opt/droppedneedle/cache` | `library.db`, cache de metadados, capas e backups SQLite. |
| `/opt/droppedneedle/plugins` | plugins instalados. |
| `/opt/droppedneedle/imports` | uploads pendentes de importação. |
| `/mnt/hd1/Music` (bind `/data` rw) | biblioteca, downloads e compartilhamento no ex-FAT do Transpeed. |
| `/mnt/transpeed1/Music` (LXC 230, CIFS) | mesma mídia vista pelo `slskd`/`Downtify`/`Explo`; binds sem `:Z`. |

Regras importantes:

- Bancos SQLite e cache nunca podem ficar no ex-FAT/CIFS; ficam no rootfs da
  LXC `player` (`/opt/droppedneedle/{config,cache,plugins,imports}`).
- Em binds CIFS/exFAT **não** usar `:Z` (não há relabel suportado).
  Diretórios locais de outros serviços (ex.: `music/downtify/data`) usam `:Z`.
- `SLSKD_DOWNLOADS_PATH=/data/downloads` aponta para a mesma pasta que o
  `slskd` usa como `/app/downloads`.
- `slskd_incomplete_mount=/data/downloads/incomplete` acompanha o
  `directories.incomplete` do `slskd`.
- A biblioteca do DroppedNeedle é a raiz `Library` em `/data/library`.
- O host Transpeed usa `/mnt/hd1` em exFAT; planeje backup/verificação antes
  de operações destrutivas (ver [`../NOTES.md`](../NOTES.md) §7 sobre o
  incidente de disco).

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.player.yaml` | **Atual**: compose rootful na LXC `player` (host net, bind `/mnt/hd1/Music:/data`, imagem ARM64 `localhost/droppedneedle:3.5.0-opus-arm64`). Cópia de runtime em `/opt/droppedneedle` na `player`. |
| `docker-compose.yaml` | Legado LXC 230 rootless (`keep-id`, bind CIFS `${MUSIC_BASE_PATH}:/data`); não é o runtime atual. |
| `Dockerfile.slim` | Build multi-stage enxuto (sem `cargo-about`/notices, `PLUGIN_PYTHON=0`, `strip` nos binários). |
| `build.sh` | Build direto na LXC 230 (fallback histórico; desaconselhado — a LXC tem 1 vCPU). |
| `patches/opus-import.patch` | Patch sobre o upstream (`v3.5.0`, commit `0ad5da8`) que aceita `.opus` na importação do `slskd` e adapta a receita de qualidade. |
| `.env.example` | Modelo legado de `TZ` e `MUSIC_BASE_PATH` (CIFS na LXC 230). |
| `e2e-opus.py` | Script de teste E2E via API v3 (credenciais lidas do servidor, sem imprimir). |
| `cache/`, `config/`, `plugins/`, `imports/` | Diretórios locais de runtime no repo (conteúdo ignorado pelo git; o runtime real está na `player`). |

## Deploy / operação

O runtime atual está na LXC `player` (Transpeed). O compose versionado é
`docker-compose.player.yaml` e a imagem ARM64 foi montada a partir dos
binários cross-compilados no desktop (`cargo zigbuild`), conforme
[`../NOTES.md`](../NOTES.md) §7. O build nativo na TV Box foi abandonado
(swap-thrash derrubou o host); não compilar Rust na LXC.

Fluxo resumido (dentro da LXC `player`, como root):

```sh
cd /opt/droppedneedle
podman ps --format '{{.Names}} {{.Status}}'
curl -s http://127.0.0.1:8688/health

# Atualizar compose (ex.: copiar music/droppedneedle/docker-compose.player.yaml)
# mantendo os dados locais em ./config, ./cache, ./plugins, ./imports
podman-compose up -d
podman logs --tail 50 droppedneedle
```

Do host Transpeed / LAN:

```sh
curl -s http://10.10.10.66:8688/health
curl -sk https://droppedneedle.home.lan/health   # Caddy do gateway, TLS interno
```

A imagem usada é a build local `localhost/droppedneedle:3.5.0-opus-arm64`,
baseada no upstream `v3.5.0` (`0ad5da8`; a tag `v3.5.0` atual é `e54e8b8` e o
patch aplica limpo nela) com `patches/opus-import.patch`. Ela foi validada
com o `slskd` `0.26.2.0`. A autenticação e a configuração do cliente de
download/biblioteca são feitas pela UI ou pela API v3; credenciais iniciais
ficam somente no rootfs da LXC (`admin-credentials.txt`, modo `600`).

Na `player` o Podman é rootful dentro da LXC unprivileged; o
`podman-restart.service` (habilitado na LXC) religa os containers no boot.
No host Transpeed, `lxc-player-nat.service` publica `:8688` (e `:4533` do
Navidrome) via DNAT. O antigo autostart OpenRC/cron da LXC 230 era para o
runtime legado rootless; não se aplica à `player`.

### Build no desktop (histórico/referência)

O procedimento antigo de build no host/desktop e transporte via
`podman save`/`scp`/`podman load` para a LXC 230 está em
[`../NOTES.md`](../NOTES.md) §5 e §7. O runtime atual da `player` foi
montado com binários cross-compilados para `aarch64-unknown-linux-gnu.2.28`
no desktop + frontend pré-compilado no x86. O `build.sh` da LXC só deve ser
usado como último recurso (para o `slskd` durante o build e religa no
`trap EXIT`; build interrompido deixa o `slskd` parado — religue com
`podman start slskd`).

### OpenRC/cron legado (LXC 230)

Somente relevante se fizer rollback do runtime para a LXC 230:

```cron
*/2 * * * * podman healthcheck run slskd droppedneedle >/dev/null 2>&1
```

e `/etc/local.d/music-stack.start` subindo `music/slskd` + `music/droppedneedle`
com `XDG_RUNTIME_DIR=/run/user/1000`.

## Integração com o slskd

Configuração validada com `POST /api/v3/settings/download-client/test`:

- Cliente: `slskd` habilitado em `http://10.10.10.230:5030` (DN na `player`)
- Autenticação: `X-API-Key` com `role: readwrite` e `cidr:
  127.0.0.1/32,::1/128,10.10.10.66/32,10.89.0.0/24`
- `downloads_subpath`: vazio
- `slskd_incomplete_mount`: `/data/downloads/incomplete`
- Raiz de biblioteca: `/data/library`, política `automatic`
- Script de nomes de importação: padrão com `.{ext}`, preservando `.opus`

A chave fica em `slskd/config/slskd.yml` no bloco
`web.authentication.api_keys.droppedneedle` (somente na LXC 230, nunca
versionada). O Explo, se habilitado, usa uma chave separada
(`api_keys.explo`); ver [`../explo/README.md`](../explo/README.md).

### Fluxo FLAC → Opus na importação

O `slskd` baixa o arquivo em `/app/downloads` (na LXC 230,
`/mnt/transpeed1/Music/downloads`). O hook
`slskd/config/scripts/flac2opus.sh` converte **somente fontes lossless**
(`.flac`, `.wav`, `.ape`, `.wv` e `.m4a` só com `ffprobe` confirmando
`alac`) **no mesmo diretório** para `.opus` **256k VBR** (resample SoX 48 kHz
`aresample=48000:resampler=soxr:precision=28`, `application audio`,
`compression_level 10`), valida com `ffprobe`, remove o original somente
após o `mv` atômico do `.opus` validado e limpa diretórios vazios. `.mp3` e
`.m4a` AAC ficam intactos (sem transcodificação lossy→lossy). O `.opus`
permanece em `downloads`; não há conversão posterior para `.m4a`.

O patch `patches/opus-import.patch` adapta o DroppedNeedle para esse fluxo:

- `slskd/locate.rs`: um nome remoto convertível resolve para o `.opus` local
  correspondente; arquivos ocultos (temporários `.flac2opus.*` e
  `.opus.tmp.*`) são ignorados; a checagem de tamanho anunciado do FLAC não
  se aplica ao Opus convertido.
- `sources.rs`: `locate_files` reporta `size: None` para convertidos (assim
  `SizesMatch` não compara bytes remotos com os do Opus local) e a limpeza
  `discard_records` remove o `.opus` convertido sem exigir o tamanho remoto.
- `sources.rs`/`slskd/locate.rs`: enquanto o hook ainda converte (temporários
  ocultos nas pastas da task) e faltam arquivos, `locate_files` reporta
  **nada** — a landing defere (paciente, até `MAX_LANDING_WAITS=20` passes)
  em vez de importar o prefixo já convertido. Validado no E2E real: 15/15
  faixas importadas.
- `landing/specs.rs`: as pastas do nome remoto `.flac` continuam servindo de
  evidência para o arquivo local `.opus`.
- `landing/quality.rs` e `catalog/src/local/services.rs`: Opus VBR é mapeado
  para as faixas MP3 equivalentes (`>=112` kbps → `mp3_320`, `>=80` →
  `mp3_256`, `>=48` → `mp3_192`, abaixo disso `low`); WAV/APE/WV leem pelas
  entradas FLAC; M4A com bit depth (ALAC) também lê como FLAC/lossless e
  M4A/AAC sem bit depth lê pela faixa MP3. Política conferida via API em
  2026-12-26: `quality_min=mp3_256`, `quality_max=lossless`,
  `quality_cutoff=lossless`, `upgrade_allowed=false`, receita
  `[flac hi_res, mp3 320_plus (>=320), mp3 custom 256–319]`. FLAC/lossless é
  a primeira escolha; sem FLAC, aceita MP3 320 / M4A / MP3 256 — e o hook
  agora deixa esse lossy **intacto** (não gera mais `.opus` de MP3/AAC).
- **⚠️ Pendência de compatibilidade:** o patch atual ainda lista
  `.mp3`/`.m4a` em `CONVERTED_SOURCE_EXTENSIONS` (esperava `.opus` do hook
  antigo). O fluxo FLAC/lossless está validado E2E em 2026-12-26 (arquivo
  importado como `.opus` 48 kHz ~265 kbps VBR, SoX, tags MusicBrainz OK),
  mas o fallback lossy do DN precisará aceitar o arquivo original quando o
  `.opus` não existir (ajuste futuro no patch + rebuild da imagem).
- O formato `.opus` é preservado na importação e no tagueamento; o
  DroppedNeedle não converte para `.m4a`.

O fluxo foi testado ponta a ponta em 2026-12-22 e revalidado em 2026-12-26
(`Evanescence – Bring Me to Life`, task `49fd3efa…`, `imported=1` em
`library/Evanescence/Fallen (2003)/02 - Bring Me to Life.opus`): pedido de
uma faixa → download no `slskd` via OCI → hook gera `.opus` em `downloads` →
importação e tagueamento em `/data/library` → rescan Navidrome + `bliss`
analisa → `getSimilarSongs2` responde. A biblioteca compartilhada em
`share-temp` tem os 112 FLACs convertidos in-place historicamente para
`.opus` 128k VBR (mantidos assim; o hook atual gera 256k VBR para novas
conversões lossless), mantendo os `.m4a` (41), `.mp3` (2) e `playlist.m3u`.

Testes do patch: `cargo test --release --offline -p droppedneedle-acquire
--lib` (140 testes), `cargo test --release --offline -p droppedneedle-catalog
--lib tiers_follow_the_acquisition_bands` e `cargo fmt --all -- --check`.

**Atenção (Explo):** o Explo também observa `downloads` do `slskd` para
mover `.opus` até `library/explo`. Não deixe os dois consumindo a mesma fila
ao mesmo tempo; o isolamento atual usa o wrapper
`explo/scripts/run-playlist.sh` (pausa o container `droppedneedle` durante a
janela exclusiva do Explo e sempre despausa no fim) — ver
[`../explo/README.md`](../explo/README.md).

## Portas e rede

- `8688/tcp`: UI e API v3 do DroppedNeedle na LXC `player`
  (`10.10.10.66`, DNAT do host Transpeed + Caddy na porta 443).
- `10.10.10.230:5030`: API do `slskd` na LXC 230 (porta publicada pelo
  Gluetun).
- `50300/tcp`: escuta Soulseek do `slskd`; na OCI o `DNAT` de
  `50300/50301` aponta para `10.66.66.7` (entrada em `tun0` do Gluetun).
- Rota do Soulseek: **Gluetun ativo** na LXC 230 com peer dedicado
  `10.66.66.7/32` na `wg0` da OCI (túnel aninhado; ver
  [`../slskd/README.md`](../slskd/README.md)).

## Posicionamento

Após a migração, o **slskd/Gluetun** (e Downtify/Explo) ficam na LXC 230
(Proxmox `soyoz`); o **DroppedNeedle** e o **Navidrome** ficam na LXC
`player` no Transpeed (`10.10.10.66`, ARM, 3,8 GiB RAM). O DroppedNeedle
consome `downloads` compartilhado via CIFS/SMB do Transpeed; a biblioteca é
lida pelo Navidrome em `/mnt/hd1/Music/library` (ro). Se a carga crescer,
avaliar uma LXC/VM separada no Proxmox com mais CPU/RAM em vez de voltar o
DroppedNeedle para a 230.
