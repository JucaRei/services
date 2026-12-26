# bliss-bridge — similaridade sônica leve (bliss-rs) + plugin Navidrome

Alternativa leve ao AudioMuse-AI (~8 GB RAM lá vs ~100 MB aqui) usando
**bliss-rs** (features MFCC/espectro/chroma/tempo) para dar ao Navidrome o
que o plugin do AudioMuse dá: **Instant Mix**, **músicas/artistas
similares** (`getSimilarSongs`, `getSimilarSongs2`, `getArtistInfo`),
**similar songs por álbum** (`SimilarSongsByAlbum`), **Top Songs do
artista** (`GetArtistTopSongs`) e a extensão OpenSubsonic
**`sonicSimilarity`**.

Não depende de modelos de IA nem de Python/NumPy: um binário Rust
(`bliss-scan`) analisa os arquivos com o `ffmpeg` do sistema e grava um JSON
de features; um servidor Python stdlib faz o join com o banco do Navidrome
(`media_file.id ↔ path`) e responde similaridade por cosseno; um plugin
Navidrome em TinyGo (WASM, `.ndp`) chama esse servidor.

## Arquitetura (na LXC `player`, Transpeed)

```text
Navidrome 0.65 (container, host net)
  └─ plugin bliss.ndp (TinyGo WASM, /data/plugins)   → Instant Mix / similar / sonicSimilarity
        │  GET http://127.0.0.1:8110/api/similar_tracks?item_id=…&n=…
        ▼
bliss-bridge (container, host net, :8110)
  ├─ bliss-scan (Rust, arm64): /music → /data/bliss.json (incremental a cada 30 min)
  └─ server.py: join bliss.json × /navidrome/navidrome.db (read-only) → cosine similarity
```

| Caminho | Conteúdo |
| --- | --- |
| `analyzer/` | Crate Rust `bliss-scan` (bliss-audio 0.14, sem decoder embutido; usa `ffmpeg` CLI) |
| `server.py` | API HTTP stdlib (`/health`, `/api/similar_tracks`, `/api/artist_tracks`, `/api/similar_album_tracks`, `/api/artist_top_tracks`, `/api/similar_artists`, `/api/find_path`, `/api/explain`) |
| `Dockerfile`, `entrypoint.sh`, `docker-compose.yaml` | Imagem/container rodado na `player` (Podman rootful, host net, porta 8110) |
| `plugin/` | Plugin Navidrome (TinyGo): `manifest.json`, `main.go`, `sonicsimilarity/` (ABI OpenSubsonic) |
| `tests/test_server.py` | Testes unitários do `server.py` (python3 puro: `python3 tests/test_server.py`) |
| `scripts/build.sh` | Build assistido: testes + clippy + cross-compila o analisador + compila o `.ndp` no desktop |

## Build (no desktop, nunca na TV Box)

```sh
cd music/bliss-bridge
./scripts/build.sh
```

O script:
0. Roda os testes unitários do `server.py` (`tests/test_server.py`).
1. Cross-compila `bliss-scan` para `aarch64-unknown-linux-gnu.2.28` com
   `cargo-zigbuild` (container Debian), após um `cargo clippy` consultivo
   → `dist/bliss-scan`.
2. Compila o plugin com TinyGo 0.40.1 (container `docker.io/tinygo/tinygo:0.40.1`)
   → `dist/bliss.ndp` (zip `manifest.json` + `plugin.wasm`).
3. Envia `dist/bliss-scan`, `server.py`, `Dockerfile`, `entrypoint.sh`,
   `docker-compose.yaml` e `dist/bliss.ndp` para a `player`
   (`juca@10.0.3.179` via ProxyJump `juca@10.10.10.66`).

Na `player` (root, via `lxc-attach`/SSH):

```sh
mkdir -p /opt/bliss-bridge/data
# copiar os arquivos para /opt/bliss-bridge, então:
cd /opt/bliss-bridge && podman build --isolation chroot --network host -t localhost/bliss-bridge:latest .
cd /opt/bliss-bridge && podman-compose up -d
systemctl enable podman-restart.service   # já habilitado na player
curl -s http://127.0.0.1:8110/health      # {"status":"ok","tracks":54,...}
mkdir -p /opt/navidrome/data/plugins
cp /opt/bliss-bridge/bliss.ndp /opt/navidrome/data/plugins/
```

Navidrome (compose `/opt/navidrome/docker-compose.yaml` e o de
`music/navidrome/docker-compose.yaml` no repo) precisa de:

```yaml
environment:
  - ND_PLUGINS_ENABLED=true
  - ND_PLUGINS_AUTORELOAD=true
  - ND_AGENTS=bliss,deezer,listenbrainz
```

Depois de recriar o container do Navidrome:

```sh
podman exec navidrome /app/navidrome plugin list          # bliss aparece
podman exec navidrome /app/navidrome plugin enable bliss  # habilita
podman restart navidrome                                  # recarrega agentes (ND_AGENTS)
```

## Operação

- **Rescan**: o `server.py` gerencia o loop (a imagem roda só o server via
  `entrypoint.sh`): primeiro scan no boot, depois a cada `RESCAN_INTERVAL`
  (padrão 1800 s) ou **sob demanda** com
  `podman kill -s HUP bliss-bridge` — o SIGHUP dispara um scan imediato e o
  índice é recarregado no próximo request. Após importar/promover faixas no
  Navidrome, dispare `startScan` (Subsonic) e o SIGHUP; o script
  `../explo/scripts/export-to-library.sh` já faz isso automaticamente.
- **Scan em paralelo**: 2 workers (`BLISS_WORKERS`, padrão 2) — ~2× mais
  rápido em reanálises completas.
- **Arquivos corrompidos**: após 5 falhas consecutivas (mesmo mtime+size),
  o `bliss-scan` só re-tenta depois de 7 dias (ou se o arquivo mudar).
- **`/health`** retorna também `version`, `last_scan_at` (mtime do
  `bliss.json`) e `now` — útil para monitoramento externo.
- **Limites**: `mem_limit: 300m` e healthcheck próprio no compose.

### Ranking (env knobs, defaults no compose)

| Env | Default | Efeito |
| --- | --- | --- |
| `STD_FLOOR` | `0.1` | Piso do z-score: dims quase constantes (std baixo) não amplificam ruído |
| `MAX_PER_ARTIST` | `2` | Máx. de faixas por artista nas listas "similar" (2ª passada completa o restante) |
| `PLAY_WEIGHT` | `0.25` | Reforço no ranking p/ faixas tocadas (`annotation.play_count`, escala log; `0` desativa) |

### Metadados e filtros (v0.4.1)

- Cada faixa no payload leva `genres` (lista lida do `tags` jsonb do
  Navidrome, com fallback na coluna `genre`) e `bpm` (coluna `bpm` do
  Navidrome ou estimativa a partir da feature de tempo do bliss:
  `feature[0] * 103 + 103`).
- `similar_tracks`, `artist_tracks` e `similar_album_tracks` aceitam
  `genre=<texto>` (case-insensitive, casa qualquer gênero da faixa),
  `bpm_min=` e `bpm_max=` (filtros aplicados aos candidatos, não ao seed).
- `GET /api/explain?item_id=<id>&other_id=<id>` explica uma dupla:
  `similarity`/`cosine`, `shared_genres`, `same_artist`/`same_album`,
  `bpm_delta` e as dimensões que mais contribuem (`z_seed[i] * z_other[i]`):
  `top_contributions` e `top_opposite`.

### Playlist "Sonic Mix da Semana"

A cada `PLAYLIST_INTERVAL_MINUTES` (padrão 7 dias; primeira rodada ~2 min
após o boot) o bridge cria/atualiza a playlist `PLAYLIST_NAME` no Navidrome
via Subsonic API (token auth): seed aleatório + similares (com diversidade
de artista). **Credenciais ficam na LXC** — na player, acrescente ao
`/opt/bliss-bridge/docker-compose.yaml` (fora do repo):

```yaml
      - ND_USER=juca
      - ND_PASSWORD=<senha do Navidrome>
```

Sem `ND_USER`/`ND_PASSWORD` a playlist fica desativada (log avisa).
Opcional: `PLAYLIST_GENRE=<gênero>` restringe o seed e as faixas da playlist
a um gênero (padrão: todos). Geração manual (validação):

```sh
podman exec bliss-bridge python3 -c \
  "import server; server.generate_weekly_playlist()"
```
- **⚠️ Trocando o `.ndp`**: o watcher do Navidrome recarrega o WASM, mas o
  plugin volta como `ENABLED=false` (e `sonicSimilarity` some da lista de
  extensões, pois o anúncio é fixado no boot). Depois de atualizar
  `bliss.ndp`: `podman exec navidrome /app/navidrome plugin enable bliss`
  + `podman restart navidrome`.

## Validação

```sh
# API direta (na player)
curl -s 'http://127.0.0.1:8110/api/similar_tracks?item_id=<media_file.id>&n=5'
curl -s 'http://127.0.0.1:8110/api/similar_album_tracks?album_id=<album.id>&count=5'
curl -s 'http://127.0.0.1:8110/api/artist_top_tracks?artist_id=<artist.id>&count=5'
curl -s 'http://127.0.0.1:8110/api/similar_tracks?item_id=<id>&n=5&genre=Metal&bpm_min=90&bpm_max=160'
curl -s 'http://127.0.0.1:8110/api/explain?item_id=<seed.id>&other_id=<other.id>'

# Via Subsonic: id pode ser song_id, album_id (SimilarSongsByAlbum) ou artist_id
curl -s 'http://127.0.0.1:4533/rest/getSimilarSongs2.view?u=juca&p=...&v=1.16.1&c=test&f=json&id=<album.id>&count=5'
curl -s 'http://127.0.0.1:4533/rest/getTopSongs.view?u=juca&p=...&v=1.16.1&c=test&f=json&artist=Within%20Temptation&count=5'

# Via Subsonic no Navidrome (usuário admin, u/p)
curl -s 'http://127.0.0.1:4533/rest/getSimilarSongs2.view?u=juca&p=...&v=1.16.1&c=test&f=json&id=<songId>&count=5'
curl -s 'http://127.0.0.1:4533/rest/getOpenSubsonicExtensions.view?u=juca&p=...&v=1.16.1&c=test&f=json'
# → deve anunciar sonicSimilarity e responder getSonicSimilarTracks
```

Na UI do Navidrome: menu de uma música → **Instant Mix** deve usar o agente
`bliss` (logs do Navidrome mostram `plugin=bliss`).

## Decisões e limites

- **Por que não bliss-analyser/bliss-mixer oficiais:** o build `symphonia`
  não decodifica Opus (nossa biblioteca é `.opus`) e o build `libav` exige
  cross-compilar FFmpeg/libs; o `bliss-scan` usa `ffmpeg` CLI só para
  decodificar (PCM f32 22.05 kHz mono) e o bliss-rs só para features —
  binário estático simples (2,3 MB), sem link com libav.
- **bliss-audio 0.14**: puro Rust (sem aubio/ffmpeg em compile-time),
  features = **23 dimensões** (MFCC/espectro/chroma/tempo); distância por
  cosseno sobre features z-scored ao longo da biblioteca (mesma receita do
  antigo sonic-bridge lite).
- **Extrato v3 — média de 2 janelas**: features = média das análises de
  **2 janelas de 60 s** (45–105 s e 105–165 s) — nenhuma seção domina;
  faixas curtas caem para a janela anterior ou para o excerto completo
  desde 0 s. O JSON leva `"version": 3`; bumpar `DB_VERSION` no
  `bliss-scan` invalida as features e força reanálise.
- **Formatos**: opus, flac, mp3, m4a, ogg, wav, aif/aiff, wma, wv, ape.
- **Gênero/BPM**: `genre` na tabela `media_file` costuma vir vazio nesta
  versão do Navidrome; os gêneros reais ficam no `tags` jsonb (`genre` com
  `value`). O BPM vem da coluna `bpm` quando preenchida, senão da feature
  de tempo do bliss (normalizada em `[-1,1]` para 0–206 BPM).
- **Álbum / Top songs**: `SimilarSongsByAlbum` usa o centroide do álbum
  (média vetorial das faixas) para ranquear faixas fora do álbum;
  `GetArtistTopSongs` devolve as faixas do próprio artista ordenadas pela
  proximidade ao centroide do artista (proxy local de "mais tocadas").
- O **sonic-bridge lite** (`../sonic-bridge/`, librosa, porta 8099) foi
  **aposentado na `player`** (serviço e timer desabilitados em 2026-12-23);
  código/units ficam no repo como fallback/CLI.
- **Incremental**: `bliss-scan` pula arquivos com mesmo mtime/tamanho;
  o loop do container reanalisa a cada 30 min (`RESCAN_INTERVAL`).
- **Mapa id↔path**: lido direto do `navidrome.db` (somente SELECT, WAL
  ok com o `-shm` existente).