# bliss-bridge — similaridade sônica leve (bliss-rs) + plugin Navidrome

Alternativa leve ao AudioMuse-AI (~8 GB RAM lá vs ~100 MB aqui) usando
**bliss-rs** (features MFCC/espectro/chroma/tempo) para dar ao Navidrome o
que o plugin do AudioMuse dá: **Instant Mix**, **músicas/artistas
similares** (`getSimilarSongs`, `getArtistInfo`) e a extensão OpenSubsonic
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
| `server.py` | API HTTP stdlib (`/health`, `/api/similar_tracks`, `/api/artist_tracks`, `/api/similar_artists`, `/api/find_path`) |
| `Dockerfile`, `entrypoint.sh`, `docker-compose.yaml` | Imagem/container rodado na `player` (Podman rootful, host net, porta 8110) |
| `plugin/` | Plugin Navidrome (TinyGo): `manifest.json`, `main.go`, `sonicsimilarity/` (ABI OpenSubsonic) |
| `scripts/build.sh` | Build assistido: cross-compila o analisador + compila o `.ndp` no desktop e envia para a `player` |

## Build (no desktop, nunca na TV Box)

```sh
cd music/bliss-bridge
./scripts/build.sh
```

O script:
1. Cross-compila `bliss-scan` para `aarch64-unknown-linux-gnu.2.28` com
   `cargo-zigbuild` (container Debian) → `dist/bliss-scan`.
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

## Validação

```sh
# API direta (na player)
curl -s 'http://127.0.0.1:8110/api/similar_tracks?item_id=<media_file.id>&n=5'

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
  features = 20 dimensões; distância por cosseno sobre features z-scored ao
  longo da biblioteca (mesma receita do antigo sonic-bridge lite).
- **Extrato de 120 s** por faixa: suficiente p/ similaridade, mantém a
  varredura rápida na Cortex-A53.
- **Incremental**: `bliss-scan` pula arquivos com mesmo mtime/tamanho;
  o loop do container reanalisa a cada 30 min (`RESCAN_INTERVAL`).
- **Mapa id↔path**: lido direto do `navidrome.db` (somente SELECT, WAL
  ok com o `-shm` existente).
- O antigo **sonic-bridge lite** (`../sonic-bridge/`, librosa) fica como
  fallback/CLI (`/similar` em `:8099`); o caminho principal para o
  Navidrome passa a ser este plugin.
