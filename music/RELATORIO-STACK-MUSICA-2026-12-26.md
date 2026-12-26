# Relatório — Evolução da Stack de Música "Spotify-like"

**Data:** 2026-12-26  
**Escopo:** Fases 1–6 do plano de evolução da stack self-hosted de música (`slskd`/Gluetun, Downtify, Navidrome, `bliss-bridge`, DroppedNeedle e Explo)  
**Máquinas envolvidas:**
- Gateway NanoPi R3S (`10.10.10.1`), LXC `harden` (`10.10.10.27`) e `vpn` (`10.10.10.23`)
- Proxmox `Soyoz` (`10.10.10.5`) → CT 230 `server` (`10.10.10.230`, Alpine, Podman rootless)
- Transpeed (`10.10.10.66`) → LXC `player` (`10.0.3.179`, AlmaLinux 9.9, Podman rootful)
- OCI (`155.181.176.184`, WireGuard `wg0`, peer `10.66.66.7/32`)

> Segredos (`.env`, tokens, API keys, senhas, chaves WireGuard e cookies) não foram impressos nem versionados. Backups `.bak` foram criados antes das alterações.

---

## 1. Resumo executivo

| Fase | Objetivo | Status |
|---|---|---|
| 1 | FLAC/lossless → Opus 256k VBR SoX, sem re-encodar lossy | ✅ Concluída |
| 2 | Desbloquear YouTube Music no Downtify via WAN residencial | ✅ Concluída |
| 3 | ListenBrainz no Navidrome + `bliss` + previews do DroppedNeedle | ✅ Concluída (histórico LB pendente de importação) |
| 4 | Isolamento DN×Explo e exportação `library/explo` → pastas padrão | ✅ Implementado e testado (timer desabilitado) |
| 5 | Migrar Podman rootless `vfs` → overlay+fuse-overlayfs e corrigir cron | ✅ Concluída |
| 6 | Validação E2E e sincronização de documentação/notas | ✅ Concluída (com pendências explícitas) |

**Resultado geral:** stack saudável, com `slskd` saindo exclusivamente pela OCI, `downtify` pela WAN TIM, storage do CT 230 reduzido de ~13,4 GB para ~1,1 GB (`/` caiu para 5% de uso), fluxo FLAC→Opus 256k VBR validado ponta a ponta e exportação do Explo pronta para o piloto.

---

## 2. Fase 1 — Conversão FLAC/lossless → Opus 256k VBR

### Alterações
- Script atualizado no repo e na LXC 230:
  - `music/slskd/config/scripts/flac2opus.sh`
  - CT 230: `~/workspace/lab/services/music/slskd/config/scripts/flac2opus.sh`
  - Backup na LXC: `flac2opus.sh.bak.pre-opus256`
  - MD5 novo: `4aa50a8d757bb80a0b085872123aa461`
- Bitrate padrão alterado de `128k` para **`256k`** (`OPUS_BITRATE` continua configurável).
- Processamento limitado a fontes lossless:
  - `.flac`, `.wav`, `.ape`, `.wv`
  - `.m4a` **somente** quando `ffprobe` confirma `codec_name == alac`
- `.mp3` e `.m4a` AAC permanecem intactos (sem transcodificação lossy→lossy).
- Codificação:
  ```text
  -af "aresample=48000:resampler=soxr:precision=28"
  -c:a libopus -b:a "$BITRATE" -vbr on -compression_level 10
  -application audio -map_metadata 0
  ```
- Mantidos: higienização de metadados (`sanitize_metadata`), temporário oculto, `mv` atômico, validação `ffprobe` e rollback automático em erro.

### Validação
- Container `slskd` confirmou FFmpeg 9.1 com `--enable-libopus` e `--enable-libsoxr`.
- Teste isolado em `/app/downloads/opus256-test-*` (removido ao final):
  - FLAC → `.opus` válido, 48 kHz, ~272 kbps VBR.
  - M4A ALAC → `.opus` válido, 48 kHz, ~272 kbps VBR.
  - MP3 320 e M4A AAC permaneceram byte-a-byte idênticos (SHA-256 conferido).
- Política do DroppedNeedle verificada via API:
  - `quality_min=mp3_256`
  - `quality_max=lossless`
  - `quality_cutoff=lossless`
  - `upgrade_allowed=false`
  - `max_concurrent_downloads=3`
  - Receita: `[flac hi_res, mp3 320_plus (>=320), mp3 custom 256–319]`
  - `quality_recipe_status=valid`
- Opus ≥112 kbps é mapeado para `mp3_320` pelo patch, portanto 192k e 256k são aceitos.

### Observação/pendência
- O patch `music/droppedneedle/patches/opus-import.patch` ainda lista `.mp3` e `.m4a` em `CONVERTED_SOURCE_EXTENSIONS` (esperava `.opus` do hook antigo). Como o hook agora preserva MP3/AAC, o fallback lossy do DroppedNeedle precisará aceitar o arquivo original quando não houver `.opus` (ajuste de patch + rebuild ARM64 da imagem). O fluxo FLAC/lossless está 100% validado.

---

## 3. Fase 2 — Streaming sem download no Downtify

### Alteração de rota
- CT 230: `/etc/network/interfaces`
  - Backup: `/etc/network/interfaces.bak.pre-wan`
  - `gateway 10.10.10.23` → **`gateway 10.10.10.1`**
  - Aplicação em runtime sem reiniciar interfaces:
    ```sh
    ip route replace default via 10.10.10.1 dev eth0 metric 1 onlink
    ```

### Validação de segurança
- `slskd` continua saindo **exclusivamente** pela OCI via Gluetun/tun0:
  - `podman exec slskd wget -qO- https://ifconfig.me` → `155.181.176.184`
  - `gluetun` `/tmp/gluetun/ip` → `155.181.176.184`
  - Gluetun/slskd healthy, `tun0` ativo, kill switch preservado.
- `downtify` passou a sair pela WAN residencial TIM:
  - `podman exec downtify ... ifconfig.me` → `177.139.99.155`

### Estado do Downtify 3.16.1
- Providers persistidos: `["soundcloud", "youtube-music"]`.
- **YouTube Music desbloqueado**: busca retornou 20 resultados e `GET /api/stream/file?video_id=…` com `Range` respondeu `206 audio/mp4` (1 MiB lido).
- Streaming sem download:
  - `GET /api/stream?video_id=…` → URL direta temporária (não grava em disco).
  - `GET /api/stream/file?video_id=…` → cache local em `/data/stream_cache` (LRU, 256 MB), fora da library.
  - `/api/library/saved-links` salva playlists/álbuns sem baixar.
- Cookies do YouTube:
  - `GET /api/cookies` → `configured=false`, `locked=false`.
  - Não foram necessários para o funcionamento normal atual.
  - Passo futuro, se aparecer bot-check: UI `https://downtify.home.lan` → **Settings → YouTube cookies** → enviar `cookies.txt` no formato Netscape (fica em `/data`, nunca no repo). API equivalente: `POST /api/cookies` com o conteúdo bruto.

### Rollback da rota
```sh
cp -p /etc/network/interfaces.bak.pre-wan /etc/network/interfaces
ip route replace default via 10.10.10.23 dev eth0 metric 1 onlink
```
O acesso SSH pela LAN permanece funcionando pela rota conectada `10.10.10.0/24`.

---

## 4. Fase 3 — Descoberta (ListenBrainz + `bliss` + DroppedNeedle)

### Navidrome
- Container estava inconsistente (`Up (unhealthy)` sem processo vivo). Recuperado com:
  ```sh
  systemd-run --no-block --property=KillMode=none \
    --working-directory=/opt/navidrome ... podman-compose up -d
  ```
- Estado final: `healthy`, `/ping` respondendo, plugin `bliss 0.1.3 ENABLED=true`.

### ListenBrainz no Navidrome
- `user_props` estava vazio e não havia `ND_LISTENBRAINZ_*`.
- Configurado o usuário principal `juca` via API nativa:
  - `PUT /api/listenbrainz/link` com o token já validado do `krazer` → `{"status":true}`
  - `GET /api/listenbrainz/link` → `{"status":true}`
  - DB passou a conter `user_props` com a chave `ListenBrainzSessionKey`.
- Estado do `krazer` no ListenBrainz: 20 scrobbles, `createdfor` com 0 playlists.
- **Orientação:** importar histórico antigo (Spotify/Last.fm) em <https://listenbrainz.org/settings/import/> para destravar Weekly Exploration/Jams sem esperar semanas. Os próximos scrobbles do Navidrome já alimentam o `krazer`.

### `bliss-bridge`
- `/health`: versão `0.4.1`.
- Inicialmente 82 faixas analisadas vs 83 linhas em `media_file`; divergência explicada por 1 linha `missing=1` do teste antigo `Kevin MacLeod – Hustle` (arquivo já removido do disco). 82 faixas reais = 82 analisadas, `unmatched_bliss=0`.
- Plugin habilitado, extensão `sonicSimilarity` anunciada, `getSimilarSongs2` funcionando por faixa e por álbum.
- Após o E2E da Fase 6: **83 faixas / 11 artistas / 13 álbuns**, `unmatched_bliss=0`.

### DroppedNeedle — descoberta e previews
- `listenbrainz` reads habilitado; `lastfm` desabilitado; `personalization=allow`.
- Discover populado (ex.: Radio: Takida).
- `GET /api/v3/discover/track-preview` para `Within Temptation – Sinéad` retornou `preview_url`, `duration_s=30`, `provider=itunes` (HTTP 200).

---

## 5. Fase 4 — Isolamento DroppedNeedle×Explo e exportação

### Isolamento da fila `downloads`
- Wrapper implantado em `/opt/explo/run-playlist.sh` (versionado em `music/explo/scripts/run-playlist.sh`):
  1. `flock` exclusivo em `/run/lock/explo-slskd.lock`.
  2. Pré-checagem: bloqueia se houver transferência não terminal no `slskd` ou task do DN em `downloading`/`processing` (task `queued` antiga fica congelada pelo pause e não bloqueia).
  3. Em `--download-mode normal|force`: `podman pause droppedneedle`.
  4. Executa o Explo CLI dentro do container (`WEB_UI=false`, `--replace-playlist=false`).
  5. Sempre executa `podman unpause droppedneedle` via `trap` (erro/sinal inclusive).
  6. `--download-mode skip` não pausa.
- Teste controlado: pré-checagem OK → DN pausado → playlist inválida retornou erro de validação (sem baixar nada) → DN despausado (`running=true paused=false`).

### Exportação `library/explo` → `library/<Artist>/<Album>/`
- Script implantado em `/opt/explo/export-to-library.sh` (versionado em `music/explo/scripts/export-to-library.sh`).
- Estratégia escolhida: **movimento direto atômico** no mesmo filesystem exFAT, preservando `Artist/Album/File.opus` e tags do Explo (sem passar por `/opt/droppedneedle/imports/`).
- Modos/suporte:
  - `--dry-run`
  - `--all`
  - `--track TEXTO`
  - `--artist TEXTO`
  - `--starred-only` (consulta somente `SELECT` no `navidrome.db`, `annotation.starred=1` do usuário `juca`)
  - `--min-age-days N`
  - `--no-scan`
- Idempotência/duplicatas:
  - Destino ausente → `rename` atômico (fallback cópia oculta + `os.replace`).
  - Destino idêntico (tamanho + SHA-256) → remove origem.
  - Destino diferente → conflito, mantém origem intacta, não sobrescreve, retorno 2.
  - Remove diretórios vazios dentro de `library/explo`, mantendo a raiz.
- Pós-exportação: dispara `startScan` no Navidrome (credenciais admin lidas de `/opt/explo/state/.env` sem imprimir) e `podman kill -s HUP bliss-bridge`.

### Teste real controlado
- Faixa usada: `Evanescence/Fallen (2003)/02 - Bring Me to Life.opus`.
- Movida temporariamente para `library/explo/Evanescence/Fallen (2003)/`.
- `--all --dry-run` e `--track "Bring Me" --dry-run` listaram o MOVE corretamente.
- `--all --starred-only --dry-run` antes da estrela: 0 candidatos.
- `star.view` no Navidrome → `annotation` `item_type=media_file`, `starred=1`.
- `--all --starred-only --dry-run`: 1 candidato.
- Execução real: moveu de volta para `library/Evanescence/Fallen (2003)/`, `library/explo` ficou vazia, `startScan` + HUP executados, arquivo reapareceu no caminho padrão e `bliss` voltou a 83 faixas analisadas.
- Estrela de teste removida com `unstar.view` ao final.

### Timer opcional
- `music/explo/systemd/explo-export.service` e `explo-export.timer` instalados em `/etc/systemd/system` na player, `daemon-reload` feito, **disabled/inactive**.
- Quando aprovado o piloto, habilitar com:
  ```sh
  systemctl enable --now explo-export.timer
  ```
- Default do timer: diário 04:30, `--all --starred-only --min-age-days 7`.

---

## 6. Fase 5 — Storage Podman rootless no CT 230 e cron

### Diagnóstico
- `/usr/bin/fuse-overlayfs` presente (1.13-dev), mas Podman 5.3.2/Alpine não aceita `--storage-driver=fuse-overlayfs` (`driver not supported`).
- Forma suportada: `driver = "overlay"` com `[storage.options] mount_program = "/usr/bin/fuse-overlayfs"`.
- Teste em storage temporário confirmou `Native Overlay Diff: false` e execução de container Alpine.

### Migração executada
- Backups:
  - `~/.config/containers/storage.conf.bak.pre-fuse`
  - `~/backups/crontab.pre-fuse.bak`
- Parada de `slskd`, `downtify`, `gluetun`.
- Storage antigo movido para `storage.vfs.bak`, novo storage criado com overlay+fuse-overlayfs.
- `podman info` confirmou `graphDriverName=overlay`, executável `/usr/bin/fuse-overlayfs`, `Native Overlay Diff: false`.
- `localhost/slskd-ffmpeg:latest` rebuildada via `Containerfile`:
  - `podman build --isolation chroot --network host`
  - Imagem final 415 MB, ID `a28683995f9f…`
- `gluetun` (digest pinado) e `downtify 3.16.1` re-puxados via `podman-compose up -d`.
- Configs/dados/CIFS preservados (MD5 do hook dentro do container continuou `4aa50a8d757bb80a0b085872123aa461`).

### Validação
- Containers: `gluetun`, `slskd`, `downtify` healthy, GraphDriver `overlay`.
- `/health` do slskd `Healthy`; `/api/health` do Downtify ok.
- Egressos: slskd `155.181.176.184`, downtify `177.139.99.155`.
- Storage: **13,4 GB → 1,1 GB**; `/` do CT: **14,1 GB (38%) → 1,8 GB (5%)**.
- Backup vfs antigo removido após validação (cleanup via `podman unshare rm -rf`).

### Cron corrigido
`podman healthcheck run` aceita apenas 1 container por invocação; a linha antiga com três nomes mantinha o `slskd` em `(starting)`. Agora:
```cron
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run gluetun >/dev/null 2>&1
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run slskd >/dev/null 2>&1
*/2 * * * * XDG_RUNTIME_DIR=/run/user/1000 podman healthcheck run downtify >/dev/null 2>&1
```

### Rollback
- Restaurar `~/.config/containers/storage.conf.bak.pre-fuse` e `~/backups/crontab.pre-fuse.bak`.
- Parar containers, remover storage overlay com `podman unshare rm -rf ~/.local/share/containers/storage`, recriar storage vfs e re-puxar/rebuildar imagens (configs, dados e mídia não foram alterados).

---

## 7. Fase 6 — Validação ponta a ponta

### E2E DroppedNeedle (1 faixa FLAC)
- Pedido via `POST /api/v3/requests/tracks`:
  - Artista: **Evanescence**
  - Faixa: **Bring Me to Life**
  - Recording MBID: `c24eb26a-04d6-4f09-9449-9bc334f78ede`
  - Álbum: *Fallen* (`release f1f737d3-1576-389b-b92e-d42c078ee6e5`)
  - Task: `49fd3efa36d34ccb9316791a3ccf857d`
- Ciclo da task: `queued` → `downloading` 1/1 via OCI → `processing` → `completed` (`outcome=imported imported=1`).
- Arquivo final:
  - `/mnt/hd1/Music/library/Evanescence/Fallen (2003)/02 - Bring Me to Life.opus`
  - 7.848.435 bytes
  - `codec_name=opus`, `sample_rate=48000`, 2 canais, ~264,7 kbps VBR (receita 256k SoX)
  - Tags MusicBrainz completas (recording, release group, release track, ISRC etc.)
  - `cover.jpg` e `.lrc` presentes.
- O primeiro peer falhou e deixou um `.opus` órfão em `downloads/[2003] Fallen/`; a task foi re-tentada com outro peer e importou a faixa correta. O órfão foi removido após confirmação nos logs.
- Depois do `startScan` + `SIGHUP` no `bliss-bridge`:
  - `/health` → `tracks=83`, `artists=11`, `albums=13`, `unmatched_bliss=0`
  - `getSimilarSongs2` para a nova faixa → `Maximize`, `From Hell With Love`, `No Easy Way Out`.

### Fluxo de exportação do Explo
- Validado com a mesma faixa real conforme Fase 4: `--dry-run`, `--starred-only` antes/depois de favoritar, move real, limpeza de `library/explo`, rescan Navidrome + HUP, arquivo no caminho padrão e estrela removida ao final.

### Streaming Downtify
- Revalidado após a migração: `/api/stream` 200 e `/api/stream/file` 206 `audio/mp4` (1 MiB via Range), cache local apenas, nenhum arquivo novo na library.

### Documentação sincronizada
- Repo `services/music/`:
  - `slskd/README.md`
  - `droppedneedle/README.md`
  - `downtify/README.md`
  - `explo/README.md`
  - `bliss-bridge/README.md`
  - `NOTES.md` (nova seção §16)
  - `slskd/config/scripts/flac2opus.sh`
  - `explo/scripts/run-playlist.sh`
  - `explo/scripts/export-to-library.sh`
  - `explo/systemd/explo-export.{service,timer}`
- Máquinas:
  - CT 230: hook e READMEs de `slskd`/`downtify` sincronizados.
  - Player: scripts, units e README do Explo em `/opt/explo`.
- Obsidian:
  - `Linux/LXC/Music Stack - slskd DroppedNeedle Opus.md` atualizado nos dois vaults (`/media/...` e `~/gdrive/...`).
  - `Linux/Openwrt/Rede Casa/05 - LXC Containers.md` atualizado com a rota WAN do CT 230, storage e serviços de música.

---

## 8. Estado final verificado

### CT 230 (`10.10.10.230`)
| Item | Estado |
|---|---|
| `gluetun` | Up healthy, `tun0`, IP `155.181.176.184` |
| `slskd` | Up healthy, egresso `155.181.176.184`, `:5030/:5031` |
| `downtify` | Up healthy, `:8000`, egresso `177.139.99.155` |
| Rota padrão | `default via 10.10.10.1 dev eth0 metric 1 onlink` |
| Storage Podman | `driver=overlay` + `/usr/bin/fuse-overlayfs`, `/home/juca/.local/share/containers/storage` |
| Disco `/` | 1,8 GB usados / 39,1 GB (~5%) |
| Cron | 3 linhas separadas para healthchecks |
| Hook `flac2opus.sh` | md5 `4aa50a8d757bb80a0b085872123aa461` |

### LXC `player` (`10.10.10.66` / `10.0.3.179`)
| Item | Estado |
|---|---|
| `droppedneedle` | Up, `/health` ok |
| `navidrome` | Up healthy, `/ping` ok, plugin `bliss 0.1.3` enabled |
| `bliss-bridge` | Up healthy, `0.4.1`, 83 faixas, 11 artistas, 13 álbuns, `unmatched_bliss=0` |
| `explo` | Up healthy, setup-status `wizard_complete=true` |
| Timer `explo-export.timer` | disabled / inactive |
| `library/explo` | vazia |
| `downloads` | sem arquivos residuais |
| ListenBrainz | Navidrome `juca` linkado a `krazer` (`status=true`) |

---

## 9. Pendências e próximos passos

1. **ListenBrainz — histórico:** importar histórico antigo em <https://listenbrainz.org/settings/import/> para destravar Weekly Exploration/Weekly Jams do `Explo` (conta tem 20 scrobbles e 0 playlists geradas).
2. **Piloto Explo:** rodar `weekly-exploration --download-mode=skip` e depois 1 faixa real **usando `/opt/explo/run-playlist.sh`** antes de habilitar `explo-export.timer`/agendas. Não disparar downloads reais pela UI fora do wrapper até o piloto.
3. **Compatibilidade lossy do DroppedNeedle:** ajustar `droppedneedle/patches/opus-import.patch` para, quando não existir `.opus`, localizar/importar o `.mp3`/`.m4a` AAC original preservado pelo novo hook; rebuildar a imagem ARM64 no desktop (`~/dn-build`) e redeployar na player.
4. **Opcional:** limpar a linha `missing=1` antiga (`Kevin MacLeod – Hustle`) do banco do Navidrome; inofensiva, não afeta as 83 faixas reais/analisadas.
5. **Opcional:** cookies do YouTube via UI do Downtify apenas se algum conteúdo voltar a exigir autenticação/bot-check.

---

## 10. Arquivos criados/alterados no repositório

```text
music/NOTES.md
music/mm... (ver git status abaixo)
music/slskd/config/scripts/flac2opus.sh
music/slskd/README.md
music/droppedneedle/README.md
music/downtify/README.md
music/explo/README.md
music/bliss-bridge/README.md
music/explo/scripts/export-to-library.sh
music/explo/scripts/run-playlist.sh
music/explo/systemd/explo-export.service
music/explo/systemd/explo-export.timer
```

Status Git no momento do relatório (sem commit):
- Modificados: `NOTES.md`, `bliss-bridge/README.md`, `downtify/README.md`, `droppedneedle/README.md`, `explo/README.md`, `slskd/README.md`, `slskd/config/scripts/flac2opus.sh`
- Novos (untracked): `explo/scripts/`, `explo/systemd/`
