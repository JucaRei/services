# sonic-bridge (lite) — lightweight sonic similarity for this library

> [!note] **Aposentado na `player` (2026-12-23)**
> O plugin Navidrome `bliss` + `bliss-bridge` (`../bliss-bridge/`) assumiu
> similaridade sônica, Instant Mix e `sonicSimilarity` no Navidrome. Para
> liberar CPU/RAM na LXC `player`, `sonic-bridge.service` e
> `sonic-analyze.timer` foram **desabilitados** (`systemctl disable --now
> sonic-bridge.service sonic-analyze.timer`). O código, units e
> `fingerprints.db` (`/home/juca/sonic-bridge/`) ficam preservados como
> fallback/CLI; para voltar: copiar as units de `systemd/` e
> `systemctl enable --now sonic-bridge.service sonic-analyze.timer` (e a
> DNAT da porta 8099 em `../navidrome/host/`).

A deliberately small alternative to AudioMuse-AI (upstream minimum is
8 GB RAM): one Python process, librosa features one file at a time,
SQLite fingerprints, cosine similarity. Runs comfortably inside the
`player` LXC (1.5 GiB cap) and answers "what sounds like X" without any
external API — the local-first core of the custom *sonic-bridge* in the
stack diagram (`music/NOTES.md` §13).

## Features per track

13 MFCC mean + 13 MFCC std, 12-bin chroma mean, spectral centroid /
rolloff / bandwidth means, RMS, energy, tempo. Z-scored across the
library and L2-normalized, so similarity is cosine over all of it.

## Run (inside the `player` LXC)

```sh
dnf install -y python3-pip ffmpeg   # root, once
pip3 install --user librosa soundfile
python3 sonic_analyze.py analyze \
  --root /mnt/hd1/Music/library --db /opt/navidrome/fingerprints.db

python3 sonic_analyze.py similar --db ... --track "The Scientist" -n 10

# Materialize as a Navidrome playlist (auto-imported on scan/watch):
python3 sonic_analyze.py playlist --db ... \
  --root /mnt/hd1/Music/library --track "The Scientist" \
  --out "/mnt/hd1/Music/library/Playlists/similar-the-scientist.m3u"
```

The `.m3u` is written **read-only-safe**: the library bind inside the
`player` LXC is `ro`, so write playlists via the CIFS share from the
LXC 230 / host instead (same underlying `/mnt/hd1/Music/library`), or
mount a small `Playlists` dir rw. Navidrome picks playlists up on its
hourly scan (or trigger a scan in the UI).

## Service mode (deployed on the `player` LXC)

Native systemd service (no Docker): `systemd/sonic-bridge.service` runs
the analyzer incrementally then serves `GET /health`, `/tracks` and
`/similar?track=&n=` on port 8099; `sonic-analyze.timer` re-runs the
incremental analysis every 6h. Port published on the Transpeed host by
the `lxc-player-nat.service` DNAT (see `../navidrome/host/`).

## Relationship to DroppedNeedle's built-in sound analysis

DN already ships MusicNN embeddings + similar-tracks in its own API and
Subsonic compat (`getSimilarSongs` / OpenSubsonic `sonicSimilarity`).
That is the primary sonic-similarity path for DN/Subsonic clients and
is enabled in our deployment. This lite bridge complements it on the
Navidrome side (generated `.m3u` playlists), where DN's embeddings are
not visible. Analysis excerpts are 90s, chroma is STFT (not CQT):
the full-track CQT version took ~19 CPU-minutes for a few tracks on
the Transpeed ARM and was replaced.

## Roadmap (only if wanted)

- Clustering playlists ("genre-defying" groups by sonic distance).

## Why not AudioMuse-AI here

Upstream hardware requirements: 8 GB RAM minimum (Flask + workers +
PostgreSQL + TensorFlow/Essentia models). The `player` LXC is capped at
1.5 GiB on a 3.8 GiB host that already runs Elasticsearch/Attic. This
lite analyzer covers "similar songs" for the current library size at a
fraction of the footprint; revisit AudioMuse if/when a bigger host
exists.
