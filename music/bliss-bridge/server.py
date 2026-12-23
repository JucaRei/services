#!/usr/bin/env python3
"""bliss-bridge: lightweight sonic similarity API for Navidrome.

Serves the JSON produced by `bliss-scan` (bliss-rs features per file) joined
with Navidrome's SQLite library (media_file.id <-> path), so the companion
Navidrome WASM plugin (`bliss.ndp`) can answer Instant Mix, similar songs /
artists and the OpenSubsonic `sonicSimilarity` extension.

Endpoints (GET, JSON):
  /health
  /api/similar_tracks?item_id=<media_file id>&n=10
  /api/artist_tracks?artist_id=<artist id>&count=10
  /api/similar_artists?artist_id=<artist id>&n=10
  /api/find_path?start_item_id=&end_item_id=&count=25

Pure Python stdlib (no numpy): feature vectors are z-scored across the
library and L2-normalised, similarity is cosine mapped to [0,1].
"""

import json
import math
import os
import sqlite3
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BLISS_DB = Path(os.environ.get("BLISS_DB", "/data/bliss.json"))
NAVIDROME_DB = Path(os.environ.get("NAVIDROME_DB", "/navidrome/navidrome.db"))
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8110"))
# Refuse to serve stale data once the Navidrome library changed this much.
CACHE_TTL_SECONDS = int(os.environ.get("CACHE_TTL_SECONDS", "30"))

_lock = threading.Lock()
_cache = {"signature": None, "loaded_at": 0.0, "index": None}


def _norm_path(raw: str) -> str:
    return raw.replace("\\", "/").lstrip("./")


class Index:
    """Tracks/artists joined with their normalised feature vectors."""

    def __init__(self):
        self.tracks = {}          # navidrome id -> dict(path, title, artist, album, artist_id, vec)
        self.by_path = {}         # relative path -> navidrome id
        self.artists = {}         # artist_id -> dict(name, vec)
        self.missing = 0          # bliss rows without a Navidrome track


def _read_navidrome():
    con = sqlite3.connect(f"file:{NAVIDROME_DB}?mode=ro", uri=True, timeout=10)
    try:
        rows = con.execute(
            "SELECT id, path, title, artist, album, artist_id FROM media_file"
            " WHERE COALESCE(missing, 0) = 0"
        ).fetchall()
        artists = dict(con.execute("SELECT id, name FROM artist").fetchall())
    finally:
        con.close()
    return rows, artists


def _signature():
    parts = []
    for path in (BLISS_DB, NAVIDROME_DB):
        try:
            st = path.stat()
            parts.append((str(path), st.st_mtime_ns, st.st_size))
        except OSError:
            parts.append((str(path), 0, 0))
    return tuple(parts)


def _zscore_and_normalise(vectors):
    if not vectors:
        return []
    dim = len(vectors[0])
    count = len(vectors)
    mean = [sum(v[i] for v in vectors) / count for i in range(dim)]
    std = []
    for i in range(dim):
        var = sum((v[i] - mean[i]) ** 2 for v in vectors) / count
        std.append(math.sqrt(var) or 1.0)
    out = []
    for v in vectors:
        z = [(v[i] - mean[i]) / std[i] for i in range(dim)]
        norm = math.sqrt(sum(x * x for x in z)) or 1.0
        out.append([x / norm for x in z])
    return out


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _mean_vec(vecs):
    if not vecs:
        return None
    dim = len(vecs[0])
    n = len(vecs)
    out = [sum(v[i] for v in vecs) / n for i in range(dim)]
    norm = math.sqrt(sum(x * x for x in out)) or 1.0
    return [x / norm for x in out]


def build_index():
    index = Index()
    try:
        raw = json.loads(BLISS_DB.read_text())
    except Exception as error:
        print(f"bliss db unreadable ({BLISS_DB}): {error}", file=sys.stderr, flush=True)
        raw = {"tracks": {}}
    bliss_tracks = raw.get("tracks", {})
    try:
        rows, artist_names = _read_navidrome()
    except Exception as error:
        print(f"navidrome db unreadable ({NAVIDROME_DB}): {error}", file=sys.stderr, flush=True)
        return index
    matched = []
    for track_id, path, title, artist, album, artist_id in rows:
        key = _norm_path(path)
        entry = bliss_tracks.get(key)
        if not entry or not entry.get("features"):
            continue
        matched.append((track_id, key, title or "", artist or "", album or "", artist_id, entry["features"]))
    index.missing = len(bliss_tracks) - len(matched)
    normalised = _zscore_and_normalise([m[6] for m in matched])
    by_artist = {}
    for m, vec in zip(matched, normalised):
        track_id, key, title, artist, album, artist_id = m[:6]
        index.tracks[track_id] = {
            "id": track_id, "path": key, "title": title, "artist": artist,
            "album": album, "artist_id": artist_id, "vec": vec,
        }
        index.by_path[key] = track_id
        if artist_id:
            bucket = by_artist.setdefault(artist_id, {"vecs": [], "name": artist})
            bucket["vecs"].append(vec)
            if not bucket["name"]:
                bucket["name"] = artist
    for artist_id, bucket in by_artist.items():
        index.artists[artist_id] = {
            "id": artist_id,
            "name": artist_names.get(artist_id) or bucket["name"],
            "vec": _mean_vec(bucket["vecs"]),
        }
    return index


def get_index():
    import time

    sig = _signature()
    now = time.time()
    with _lock:
        fresh = _cache["index"] is not None and (
            _cache["signature"] == sig or now - _cache["loaded_at"] < CACHE_TTL_SECONDS
        )
        if fresh:
            return _cache["index"]
        index = build_index()
        _cache.update(signature=sig, loaded_at=now, index=index)
        return index


def _track_payload(track, similarity):
    similarity = max(0.0, min(1.0, similarity))
    return {
        "item_id": track["id"],
        "title": track["title"],
        "author": track["artist"],
        "album": track["album"],
        "distance": round(1.0 - similarity, 4),
        "similarity": round(similarity, 4),
    }


def _dedupe_key(track):
    return (track["title"].strip().lower(), track["artist"].strip().lower())


def similar_tracks(index, item_id, count, exclude_artist_id=None):
    seed = index.tracks.get(item_id)
    if seed is None:
        return None, "unknown or unanalyzed item_id"
    seed_key = _dedupe_key(seed)
    scored = []
    for other in index.tracks.values():
        if other["id"] == item_id:
            continue
        if exclude_artist_id and other["artist_id"] == exclude_artist_id:
            continue
        cos = _dot(seed["vec"], other["vec"])
        scored.append(((cos + 1.0) / 2.0, other))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    out, seen = [], {seed_key}
    for sim, other in scored:
        key = _dedupe_key(other)
        if key in seen:
            continue
        seen.add(key)
        out.append(_track_payload(other, sim))
        if len(out) >= count:
            break
    return out, None


def artist_tracks(index, artist_id, count):
    seed = index.artists.get(artist_id)
    if seed is None:
        return None, "unknown or unanalyzed artist_id"
    scored = []
    for other in index.tracks.values():
        if other["artist_id"] == artist_id:
            continue
        cos = _dot(seed["vec"], other["vec"])
        scored.append(((cos + 1.0) / 2.0, other))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    out, seen = [], set()
    for sim, other in scored:
        key = _dedupe_key(other)
        if key in seen:
            continue
        seen.add(key)
        out.append(_track_payload(other, sim))
        if len(out) >= count:
            break
    return out, None


def similar_artists(index, artist_id, count):
    seed = index.artists.get(artist_id)
    if seed is None:
        return None, "unknown or unanalyzed artist_id"
    scored = []
    for other in index.artists.values():
        if other["id"] == artist_id:
            continue
        cos = _dot(seed["vec"], other["vec"])
        scored.append(((cos + 1.0) / 2.0, other))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    out = [
        {"artist_id": other["id"], "artist": other["name"], "similarity": round(sim, 4)}
        for sim, other in scored[:count]
    ]
    return out, None


def find_path(index, start_id, end_id, count):
    start = index.tracks.get(start_id)
    end = index.tracks.get(end_id)
    if start is None or end is None:
        return None, "unknown or unanalyzed start/end item_id"
    if start_id == end_id:
        return [{"item_id": end_id, "title": end["title"], "author": end["artist"],
                 "album": end["album"], "distance": 0.0, "similarity": 1.0}], None
    path, visited = [start], {start_id}
    current = start
    steps = 0
    while current["id"] != end_id and len(path) < max(2, count) and steps < 200:
        steps += 1
        if len(path) >= 2 and path[-1]["id"] == end_id:
            break
        neighbours = []
        for other in index.tracks.values():
            if other["id"] in visited:
                continue
            cos = _dot(current["vec"], other["vec"])
            neighbours.append(((cos + 1.0) / 2.0, other))
        if not neighbours:
            break
        neighbours.sort(key=lambda pair: pair[0], reverse=True)
        # Among the closest neighbours, steer toward the destination.
        pool = neighbours[:15]
        if any(item[1]["id"] == end_id for item in pool):
            chosen = end
        else:
            chosen = max(pool, key=lambda pair: _dot(pair[1]["vec"], end["vec"]))[1]
        path.append(chosen)
        visited.add(chosen["id"])
        current = chosen
    if path[-1]["id"] != end_id:
        path.append(end)
    out = []
    for i, track in enumerate(path):
        sim = 1.0 if i == 0 else (0.0 if track["id"] == end_id else
                                  (_dot(path[i - 1]["vec"], track["vec"]) + 1.0) / 2.0)
        out.append(_track_payload(track, sim))
    return out, None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        qs = parse_qs(parsed.query)
        index = get_index()

        def q(name, default=None):
            return (qs.get(name) or [default])[0]

        def qint(name, default):
            try:
                return int(q(name, default))
            except (TypeError, ValueError):
                return default

        if parsed.path == "/health":
            self._json(200, {
                "status": "ok",
                "tracks": len(index.tracks),
                "artists": len(index.artists),
                "unmatched_bliss": index.missing,
            })
            return
        if parsed.path == "/api/similar_tracks":
            item_id = q("item_id", "")
            count = max(1, min(qint("n", 10), 100))
            out, err = similar_tracks(index, item_id, count)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/artist_tracks":
            artist_id = q("artist_id", "")
            count = max(1, min(qint("count", 10), 100))
            out, err = artist_tracks(index, artist_id, count)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/similar_artists":
            artist_id = q("artist_id", "")
            count = max(1, min(qint("n", 10), 100))
            out, err = similar_artists(index, artist_id, count)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/find_path":
            out, err = find_path(
                index, q("start_item_id", ""), q("end_item_id", ""),
                max(2, min(qint("count", 25), 100)),
            )
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        self._json(404, {"error": "not found"})


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"bliss-bridge listening on {HOST}:{PORT} (bliss={BLISS_DB}, navidrome={NAVIDROME_DB})",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
