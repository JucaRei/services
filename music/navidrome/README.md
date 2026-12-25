# `Navidrome` — streaming da library (LXC `player` no Transpeed)

Servidor de música (Subsonic/OpenSubsonic) que lê a **mesma library** que os
serviços da LXC 230 alimentam (DroppedNeedle, Downtify e, se habilitado, o
Explo em `library/explo`). No host Transpeed a árvore é `/mnt/hd1/Music/`
(vista pela LXC 230 via CIFS como `/mnt/transpeed1/Music/`).

> **Estado (2026-12-25): instalado e validado.** LXC **`player`**
> (unprivileged, AlmaLinux 9.9) no Transpeed `10.10.10.66`, Navidrome via
> Podman **rootful dentro da LXC** (padrão do `almadocker`), HTTP 200 em
> `http://10.10.10.66:4533/ping` e `https://navidrome.home.lan/ping` (Caddy
> do gateway, TLS interno, DNAT no host). O admin `juca` foi criado pelo
> usuário (senha fora do repo) e a library recebeu imports reais (álbuns
> DroppedNeedle e conversões de `share-temp`); o plugin `bliss` está ativo.
> A contagem de faixas muda a cada import — conferir na UI/API em vez de
> confiar em um número fixo neste README. Credenciais só na LXC/host.

## Topologia

```text
Transpeed (10.10.10.66, Armbian ARM64)
├─ lxcbr0 (NAT) ── DNAT :4533/:8688/:7288 -> 10.0.3.179 (unit lxc-player-nat)
├─ /mnt/hd1/Music/library (exFAT) ── bind ro para a LXC player
└─ LXC player (unprivileged, Alma 9.9)
   ├─ navidrome (podman rootful na LXC, host net da LXC) :4533
   │  ├─ /opt/navidrome/data -> /data
   │  └─ /mnt/hd1/Music/library -> /music (ro)
   ├─ droppedneedle (podman rootful, host net) :8688
   │  └─ /mnt/hd1/Music -> /data (rw; inclui library, downloads, share-temp)
   └─ explo (podman rootful, host net) :7288
      ├─ /opt/explo/state -> /opt/explo/state (local)
      ├─ /mnt/hd1/Music/library/explo -> /data
      └─ /mnt/hd1/Music/downloads -> /slskd

LXC 230 (10.10.10.230) vê a mesma mídia via CIFS em
/mnt/transpeed1/Music/{library,downloads,share-temp} (DroppedNeedle remote
via API, Downtify e Explo).
```

| Caminho no host Transpeed | Caminho na LXC `player` | Uso |
| --- | --- | --- |
| `/mnt/hd1/Music/library` | `/mnt/hd1/Music/library` (bind `ro` na config LXC) → `/music` | Áudio importado/convertido (`.opus` etc.), incluindo `library/explo` se o Explo for habilitado. |
| `~/.local/share/lxc/player/rootfs/opt/navidrome/data` | `/opt/navidrome/data` → `/data` | Banco do Navidrome (local, nunca na library). |

## LXC `player` — criação e otimizações (unprivileged)

Criada como usuário `juca` (idmap `0→100000:65536`), config clonada do
`almadocker` + limites. Pontos que importam (detalhe no `../NOTES.md` §7):

- **Distro AlmaLinux 9** (não Ubuntu): Ubuntu 26.04/24.04 e Debian 12 novos
  **não sobem** unprivileged neste kernel (`systemd` morre no `/init.scope`,
  antes do journal). Alma 9.9 (systemd 252) sobe — é o padrão da casa
  (`almadocker`).
- **Start precisa de delegação**: de sessão SSH comum, `lxc-start` falha;
  usar `systemd-run --user --scope -p Delegate=yes --collect lxc-start -n player`
  (ou o autostart do boot, abaixo).
- Limites: `memory.max=1.5GiB`, `memory.high=1.125GiB`, `memory.swap.max=1GiB`,
  `cpu.weight=500`, `pids.max=2048`; **sem** `io.weight` (controller ausente
  neste kernel — derruba o start).
- Rede: macvlan **não suportado** pelo driver → veth/lxcbr0 com IP fixo por
  lease (`dhcp-host` em `/etc/lxc/dnsmasq.conf`, hwaddr fixo na config).
  **Não reiniciar `lxc-net` sem necessidade**: derruba a ponte e as LXC
  (foi o que aconteceu na criação; `almadocker`/`emulatorjs` voltaram via
  autostart, mas os containers internos do `almadocker` precisaram de
  religada manual).
- Rootfs/imagens **não** vão para `/mnt/hd1` (exFAT): ficam no eMMC do host
  (`~/.local/share/lxc/player/rootfs`).

## Autostart no boot (sem precisar logar)

Host Transpeed (Armbian/systemd):

- `loginctl enable-linger juca` → **já habilitado**;
- `~/.config/systemd/user/lxc-autostart.service` (enabled, `WantedBy=default.target`)
  + drop-in **`Delegate=yes`** em
  `lxc-autostart.service.d/delegate.conf` (sem ele o systemd de dentro das
  LXC falha no `/init.scope` e nada sobe sozinho);
- cada LXC com `lxc.start.auto=1` na config (`almadocker`, `emulatorjs`, `player`);
- dentro da `player`: `podman-restart.service` enabled (religa o Navidrome
  e o DroppedNeedle);
- no host: unit **`lxc-player-nat.service`** (cópia versionada em
  `host/lxc-player-nat.service`) reaplica o DNAT do `:4533` a cada boot.

## Deploy do Navidrome na `player`

```sh
# dentro da LXC player, como root (padrão almadocker: podman rootful na LXC)
dnf install -y podman fuse-overlayfs slirp4netns epel-release podman-compose
mkdir -p /opt/navidrome/data
# docker-compose.yaml e .env em /opt/navidrome (ver repo), library já bindada ro
cd /opt/navidrome && podman-compose up -d
systemctl enable podman-restart.service
curl -s http://127.0.0.1:4533/ping
```

Compose realmente usado na `player` é o
[`docker-compose.player.yaml`](docker-compose.player.yaml) (rootful, host-net
**da LXC**, cópia em `/opt/navidrome/docker-compose.yaml`): imagem oficial
`deluan/navidrome:latest` (tag móvel — para produção reprodutível, considerar
fixar por digest em manutenção futura), `ND_PORT=4533`,
`ND_MUSICFOLDER=/music` (bind ro da library), `ND_DATAFOLDER=/data`,
`ND_SCANSCHEDULE=1h`, `ND_ENABLETRANSCODINGCONFIG=true`, além das variáveis
dos plugins `bliss` (`ND_PLUGINS_ENABLED`, `ND_PLUGINS_AUTORELOAD`,
`ND_AGENTS=bliss,deezer,listenbrainz`).

> O `docker-compose.yaml` genérico deste diretório é uma variante
> rootless/`keep-id` alternativa; na `player` o Podman é rootful dentro da
> LXC unprivileged — mesma imagem/env/volumes, sem `userns_mode`.

## Notas

- Bind da library é **somente-leitura** e o host usa exFAT (`/mnt/hd1`): o
  Navidrome só lê/etiqueta no banco dele; a escrita na library é feita pelos
  serviços da LXC 230 via CIFS/SMB (DroppedNeedle, Downtify e Explo, este
  último em `library/explo`).
- **Explo (implantado na player em 2026-12-25):** o Explo chama `startScan`
  antes de criar a playlist e isso exige um usuário admin no Navidrome. Foi
  criado o usuário de serviço exclusivo `explo` (`isAdmin=true`, senha só em
  `/opt/explo/state/.env` na player, nunca a senha do admin `juca`);
  `--refresh-only` validou o `startScan`.
- `ND_ENABLETRANSCODINGCONFIG=true`: transcode Opus→MP3/AAC é pela UI;
  a imagem oficial já traz `ffmpeg`.
- Healthcheck do compose usa `wget` — confirmar que a imagem
  `deluan/navidrome` o expõe; senão trocar por `curl -f` equivalente.

## Arquivos

| Arquivo | Função |
| --- | --- |
| `docker-compose.player.yaml` | **Atual**: serviço Podman rootful na LXC `player` (host net, `/mnt/hd1/Music/library:/music:ro`, plugins bliss). |
| `docker-compose.yaml` | Variante rootless/`keep-id` (alternativa), porta 4533. |
| `.env.example` | Modelo de `TZ` e `MUSIC_LIBRARY_PATH` (path do Transpeed). |
| `host/lxc-player-nat.service` | Unit do host Transpeed que publica o DNAT `:4533`, `:8688` e `:7288` (Explo) para a LXC `player`. |
| `data/` | Banco do Navidrome (runtime; conteúdo ignorado pelo git). |

## Plugins: similaridade sônica (`bliss`) e OpenSubsonic `sonicSimilarity`

O Navidrome da `player` roda com plugins habilitados e o plugin local
**`bliss.ndp`** (`music/bliss-bridge/`), que dá **Instant Mix**, similar
songs/artists (`getSimilarSongs2`, `getArtistInfo2`), **similar songs por
álbum** (`SimilarSongsByAlbum`), **Top Songs** (`getTopSongs` /
`ArtistTopSongsProvider`) e a extensão OpenSubsonic **`sonicSimilarity`**
(`getSonicSimilarTracks`) com análise local leve (bliss-rs), sem depender
do AudioMuse-AI. O antigo `sonic-bridge` lite (`:8099`, librosa) foi
aposentado na `player` (units desabilitadas em 2026-12-23; código mantido
como fallback em `music/sonic-bridge/`).

- Container `bliss-bridge` (Podman rootful na `player`, host net, `:8110`):
  analisa `/mnt/hd1/Music/library` com `bliss-scan` e responde similaridade
  casando com `navidrome.db`. Compose em `music/bliss-bridge/docker-compose.yaml`.
- Plugin em `/opt/navidrome/data/plugins/bliss.ndp`; composer do Navidrome
  precisa de:
  `ND_PLUGINS_ENABLED=true`, `ND_PLUGINS_AUTORELOAD=true`,
  `ND_AGENTS=bliss,deezer,listenbrainz` (ordem importa; `bliss` primeiro).
  O `docker-compose.yaml` deste diretório (rootless) e o
  `docker-compose.player.yaml` (rootful, real na `player`) já têm essas vars.
- Habilitar: `podman exec navidrome /app/navidrome plugin enable bliss`
  (e `podman restart navidrome`).
- Detalhes, build (desktop/Podman) e validação: `music/bliss-bridge/README.md`.
- Se o bridge estiver de fora, o Navidrome cai para os próximos agentes
  (deezer/listenbrainz) sem quebrar.

