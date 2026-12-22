#!/usr/bin/env python3
"""sonic-bridge (lite): lightweight sonic fingerprinting for the library.

Deliberately small alternative to AudioMuse-AI (upstream minimum is 8 GB
RAM): per track we extract MFCC statistics, chroma, spectral descriptors
and tempo with librosa (one file in memory at a time, ~few hundred MB),
z-score the features across the library, L2-normalize, and answer
cosine-similarity queries. Results can be materialized as .m3u playlists
inside the library, which Navidrome auto-imports on scan.

Usage:
    sonic_analyze.py analyze  --root /mnt/hd1/Music/library --db fingerprints.db
    sonic_analyze.py similar  --db fingerprints.db --track "Maximize" -n 10
    sonic_analyze.py playlist --db fingerprints.db --track "Maximize" \
        --out /mnt/hd1/Music/library/Playlists/similar-maximize.m3u

No network, no database server, no ML runtime: python3 + librosa/numpy.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

AUDIO_EXTS = {".opus", ".flac", ".mp3", ".m4a", ".wav", ".ogg"}
SR = 22050


def parse_path(path: Path, root: Path) -> tuple[str, str, str]:
    """(artist, album, title) from the DN library layout, best effort."""
    rel = path.relative_to(root)
    parts = rel.parts
    title = path.stem
    # Strip leading "0101 " numbering used by the naming script.
    if len(title) > 5 and title[:4].isdigit() and title[4] == " ":
        title = title[5:]
    artist = parts[0] if len(parts) > 1 else "Unknown"
    album = parts[1] if len(parts) > 2 else "Unknown"
    return artist, album, title


def features(path: Path) -> list[float]:
    import librosa
    import numpy as np

    # 90s excerpt: enough for similarity, keeps ARM analysis fast
    y, _ = librosa.load(str(path), sr=SR, mono=True, duration=90)
    if y.size == 0:
        raise ValueError("empty audio")
    mfcc = librosa.feature.mfcc(y=y, sr=SR, n_mfcc=13)
    chroma = librosa.feature.chroma_stft(y=y, sr=SR)
    centroid = librosa.feature.spectral_centroid(y=y, sr=SR)
    rolloff = librosa.feature.spectral_rolloff(y=y, sr=SR)
    bandwidth = librosa.feature.spectral_bandwidth(y=y, sr=SR)
    rms = librosa.feature.rms(y=y)
    tempo = float(librosa.feature.tempo(y=y, sr=SR).ravel()[0])
    vec = [
        *mfcc.mean(axis=1).tolist(),
        *mfcc.std(axis=1).tolist(),
        *chroma.mean(axis=1).tolist(),
        float(centroid.mean()),
        float(rolloff.mean()),
        float(bandwidth.mean()),
        float(rms.mean()),
        float(np.mean(y**2) ** 0.5),
        tempo,
    ]
    return vec


def connect(db: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE IF NOT EXISTS tracks ("
        " path TEXT PRIMARY KEY, artist TEXT, album TEXT, title TEXT,"
        " artist_sort TEXT, vec TEXT, dim INTEGER)"
    )
    return con


def analyze(root: Path, db: Path) -> int:
    import numpy as np

    con = connect(db)
    files = [p for p in sorted(root.rglob("*")) if p.suffix.lower() in AUDIO_EXTS]
    done = 0
    for path in files:
        row = con.execute("SELECT path FROM tracks WHERE path=?", (str(path),)).fetchone()
        if row:
            continue
        try:
            vec = features(path)
        except Exception as exc:  # keep going: one bad file must not stop the scan
            print(f"skip {path.name}: {exc}", file=sys.stderr)
            continue
        artist, album, title = parse_path(path, root)
        con.execute(
            "INSERT OR REPLACE INTO tracks VALUES (?,?,?,?,?,?,?)",
            (str(path), artist, album, title, artist.lower(), json.dumps(vec), len(vec)),
        )
        con.commit()  # incremental: a killed run keeps finished tracks
        done += 1
        print(f"[{done}] {artist} - {title}", flush=True)
    con.commit()
    rows = con.execute("SELECT vec FROM tracks").fetchall()
    print(f"analyzed {len(rows)} tracks ({done} new), skipped seen")
    if not rows:
        return 1
    # Z-score + L2-normalize every stored vector in place (similarity space).
    mat = np.array([json.loads(r[0]) for r in rows], dtype=float)
    mu, sd = mat.mean(axis=0), mat.std(axis=0)
    sd[sd == 0] = 1.0
    norm = (mat - mu) / sd
    norm /= np.linalg.norm(norm, axis=1, keepdims=True) + 1e-12
    paths = [r[0] for r in con.execute("SELECT path FROM tracks ORDER BY path")]
    # rows were fetched in insertion order; rebuild aligned by path order:
    by_path = {r[0]: json.loads(r[1]) for r in con.execute("SELECT path, vec FROM tracks")}
    mat = np.array([by_path[p] for p in paths], dtype=float)
    mu, sd = mat.mean(axis=0), mat.std(axis=0)
    sd[sd == 0] = 1.0
    norm = (mat - mu) / sd
    norm /= np.linalg.norm(norm, axis=1, keepdims=True) + 1e-12
    for path, vec in zip(paths, norm):
        con.execute("UPDATE tracks SET vec=? WHERE path=?", (json.dumps(vec.tolist()), path))
    con.commit()
    print(f"normalized {len(paths)} fingerprints in {db}")
    return 0


def load_all(db: Path):
    import numpy as np

    con = connect(db)
    rows = con.execute(
        "SELECT path, artist, album, title, vec FROM tracks ORDER BY path"
    ).fetchall()
    if not rows:
        return rows, None
    mat = np.array([json.loads(r[4]) for r in rows], dtype=float)
    return rows, mat


def find_track(rows, query: str):
    q = query.lower()
    for i, r in enumerate(rows):
        if q in r[3].lower() or q in Path(r[0]).name.lower():
            return i
    return None


def similar_rows(db: Path, query: str, n: int):
    """Top-N similar tracks for a title/path substring, as dicts."""
    rows, mat = load_all(db)
    if mat is None:
        return None, "empty fingerprint db; run analyze first"
    idx = find_track(rows, query)
    if idx is None:
        return None, f"track not found: {query}"
    sims = mat @ mat[idx]
    out = []
    for j in sims.argsort()[::-1]:
        if j == idx:
            continue
        out.append(
            {
                "title": rows[j][3],
                "artist": rows[j][1],
                "album": rows[j][2],
                "path": rows[j][0],
                "similarity": round(float(sims[j]), 4),
            }
        )
        if len(out) >= n:
            break
    return out, None


def similar(db: Path, query: str, n: int):
    out, err = similar_rows(db, query, n)
    if err:
        print(err, file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def serve(db: Path, host: str, port: int) -> int:
    """Tiny stdlib HTTP API (the service face of the sonic-bridge).

    GET /health                  -> {"status":"ok","tracks":N}
    GET /similar?track=X&n=10    -> [{"title":...,"similarity":...}, ...]
    GET /tracks                  -> [{"title","artist","album"}, ...]
    """
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import parse_qs, urlparse

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep journals quiet-ish
            pass

        def _json(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path == "/health":
                rows, _ = load_all(db)
                self._json(200, {"status": "ok", "tracks": len(rows)})
            elif parsed.path == "/tracks":
                rows, _ = load_all(db)
                self._json(200, [{"title": r[3], "artist": r[1], "album": r[2]} for r in rows])
            elif parsed.path == "/similar":
                track = (qs.get("track") or [""])[0]
                try:
                    n = int((qs.get("n") or ["10"])[0])
                except ValueError:
                    n = 10
                out, err = similar_rows(db, track, max(1, min(n, 100)))
                if err:
                    self._json(404, {"error": err})
                else:
                    self._json(200, {"track": track, "similar": out})
            else:
                self._json(404, {"error": "not found"})

    server = ThreadingHTTPServer((host, port), Handler)
    print(f"sonic-bridge listening on {host}:{port} (db={db})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def playlist(db: Path, root: Path, query: str, out_path: Path, n: int) -> int:
    rows, mat = load_all(db)
    if mat is None:
        return 1
    idx = find_track(rows, query)
    if idx is None:
        print(f"track not found: {query}", file=sys.stderr)
        return 1
    sims = mat @ mat[idx]
    order = [j for j in sims.argsort()[::-1] if j != idx][:n]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["#EXTM3U"]
    for j in order:
        p = Path(rows[j][0])
        try:
            rel = p.relative_to(root)
        except ValueError:
            rel = Path(p.name)
        lines.append(f"#EXTINF:-1,{rows[j][1]} - {rows[j][3]}")
        lines.append(f"../{rel.as_posix()}")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {len(order)} tracks to {out_path}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze")
    a.add_argument("--root", required=True, type=Path)
    a.add_argument("--db", required=True, type=Path)

    s = sub.add_parser("similar")
    s.add_argument("--db", required=True, type=Path)
    s.add_argument("--track", required=True)
    s.add_argument("-n", type=int, default=10)

    sv = sub.add_parser("serve")
    sv.add_argument("--db", required=True, type=Path)
    sv.add_argument("--host", default="0.0.0.0")
    sv.add_argument("--port", type=int, default=8099)

    pl = sub.add_parser("playlist")
    pl.add_argument("--db", required=True, type=Path)
    pl.add_argument("--root", required=True, type=Path)
    pl.add_argument("--track", required=True)
    pl.add_argument("--out", required=True, type=Path)
    pl.add_argument("-n", type=int, default=15)

    args = ap.parse_args()
    if args.cmd == "analyze":
        return analyze(args.root, args.db)
    if args.cmd == "similar":
        return similar(args.db, args.track, args.n)
    if args.cmd == "serve":
        return serve(args.db, args.host, args.port)
    if args.cmd == "playlist":
        return playlist(args.db, args.root, args.track, args.out, args.n)
    return 2


if __name__ == "__main__":
    sys.exit(main())
