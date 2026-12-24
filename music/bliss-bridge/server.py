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
  /api/similar_album_tracks?album_id=<album id>&count=10
  /api/artist_top_tracks?artist_id=<artist id>&count=10
  /api/similar_artists?artist_id=<artist id>&n=10
  /api/find_path?start_item_id=&end_item_id=&count=25
  /api/explain?item_id=<id>&other_id=<id>

Similar endpoints also accept optional filters `genre` (case-insensitive,
matches any genre tag) and `bpm_min` / `bpm_max` (estimated tempo in BPM).

Pure Python stdlib (no numpy): feature vectors are z-scored across the
library and L2-normalised, similarity is cosine mapped to [0,1].
"""

import hashlib
import json
import math
import os
import random
import secrets
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BLISS_DB = Path(os.environ.get("BLISS_DB", "/data/bliss.json"))
NAVIDROME_DB = Path(os.environ.get("NAVIDROME_DB", "/navidrome/navidrome.db"))
LIBRARY_ROOT = os.environ.get("LIBRARY_ROOT", "/music")
BLISS_SCAN = os.environ.get("BLISS_SCAN", "/usr/local/bin/bliss-scan")
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8110"))
BRIDGE_VERSION = os.environ.get("BRIDGE_VERSION", "0.4.1")
# Refuse to serve stale data once the Navidrome library changed this much.
CACHE_TTL_SECONDS = int(os.environ.get("CACHE_TTL_SECONDS", "30"))
# Background rescans run every RESCAN_INTERVAL seconds; SIGHUP triggers one now.
RESCAN_INTERVAL = int(os.environ.get("RESCAN_INTERVAL", "1800"))
# Z-score: dimensions whose std is below this carry (almost) no information in
# this library; clamping avoids amplifying their noise.
STD_FLOOR = float(os.environ.get("STD_FLOOR", "0.1"))
# Diversity: at most this many tracks per artist in "similar" lists (a second
# pass tops up if that leaves the list short).
MAX_PER_ARTIST = int(os.environ.get("MAX_PER_ARTIST", "2"))
# Ranking boost for tracks the household actually plays (0 disables).
PLAY_WEIGHT = float(os.environ.get("PLAY_WEIGHT", "0.25"))
# Weekly "Sonic Mix" playlist via the Navidrome Subsonic API. Disabled unless
# ND_USER/ND_PASSWORD are set (kept out of the repo: secrets live on the LXC).
ND_BASE_URL = os.environ.get("ND_BASE_URL", "http://127.0.0.1:4533")
ND_USER = os.environ.get("ND_USER", "")
ND_PASSWORD = os.environ.get("ND_PASSWORD", "")
PLAYLIST_NAME = os.environ.get("PLAYLIST_NAME", "Sonic Mix da Semana")
PLAYLIST_INTERVAL_MINUTES = int(os.environ.get("PLAYLIST_INTERVAL_MINUTES", "10080"))
PLAYLIST_SIZE = int(os.environ.get("PLAYLIST_SIZE", "25"))
# Optional genre restriction for the weekly playlist (empty = all genres).
PLAYLIST_GENRE = os.environ.get("PLAYLIST_GENRE", "").strip()

# bliss-audio 0.14 feature order (23 dims); used by /api/explain.
FEATURE_NAMES = (
    "tempo", "zcr",
    "spectral_centroid_mean", "spectral_centroid_std",
    "spectral_rolloff_mean", "spectral_rolloff_std",
    "spectral_flatness_mean", "spectral_flatness_std",
    "loudness_mean", "loudness_std",
    "chroma_ic1", "chroma_ic2", "chroma_ic3", "chroma_ic4",
    "chroma_ic5", "chroma_ic6",
    "chroma_major", "chroma_minor", "chroma_diminished", "chroma_augmented",
    "chroma_dyads_norm", "chroma_triads_norm", "chroma_triad_ratio",
)


def _feature_name(i):
    return FEATURE_NAMES[i] if i < len(FEATURE_NAMES) else f"dim_{i}"


def _parse_genres(tags_raw, genre_column):
    """Genres come from the `genre` column (usually empty) and from the
    `tags` jsonb (`{"genre": [{"id": ..., "value": "Rock"}, ...]}`)."""
    out, seen = [], set()

    def add(value):
        if isinstance(value, str):
            value = value.strip()
            if value and value.lower() not in seen:
                seen.add(value.lower())
                out.append(value)

    if genre_column:
        add(genre_column)
    if tags_raw:
        try:
            tags = json.loads(tags_raw) if isinstance(tags_raw, str) else tags_raw
        except (ValueError, TypeError):
            tags = {}
        if isinstance(tags, dict):
            entries = tags.get("genre") or []
            if isinstance(entries, dict):
                entries = [entries]
            for entry in entries:
                add(entry.get("value") if isinstance(entry, dict) else entry)
    return out


def _estimate_bpm(bpm_column, features):
    """Prefer Navidrome's bpm column; otherwise decode bliss feature 0
    (tempo normalised to [-1, 1] over 0..206 BPM)."""
    try:
        if bpm_column is not None and float(bpm_column) > 0:
            return round(float(bpm_column), 1)
    except (TypeError, ValueError):
        pass
    if features:
        value = float(features[0])
        if value > -0.99:  # -1 means "no beats found"
            return round((value + 1.0) * 103.0)
    return None

_lock = threading.Lock()
_cache = {"signature": None, "loaded_at": 0.0, "index": None}
_scan_wakeup = threading.Event()


def _norm_path(raw: str) -> str:
    return raw.replace("\\", "/").lstrip("./")


class Index:
    """Tracks/artists joined with their normalised feature vectors."""

    def __init__(self):
        self.tracks = {}          # navidrome id -> dict(path, title, artist, album, artist_id, album_id, duration, play_count, vec)
        self.by_path = {}         # relative path -> navidrome id
        self.artists = {}         # artist_id -> dict(name, vec)
        self.albums = {}          # album_id -> dict(name, artist, vec)
        self.missing = 0          # bliss rows without a Navidrome track
        self.max_play = 0         # highest play_count (for play-weight ranking)


def _read_navidrome():
    con = sqlite3.connect(f"file:{NAVIDROME_DB}?mode=ro", uri=True, timeout=10)
    try:
        rows = con.execute(
            "SELECT id, path, title, artist, album, artist_id, album_id, duration,"
            " tags, bpm, genre FROM media_file WHERE COALESCE(missing, 0) = 0"
        ).fetchall()
        artists = dict(con.execute("SELECT id, name FROM artist").fetchall())
        plays = dict(con.execute(
            "SELECT item_id, SUM(play_count) FROM annotation"
            " WHERE item_type = 'media_file' GROUP BY item_id"
        ).fetchall())
    finally:
        con.close()
    return rows, artists, plays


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
        std.append(max(math.sqrt(var), STD_FLOOR))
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
        rows, artist_names, play_counts = _read_navidrome()
    except Exception as error:
        print(f"navidrome db unreadable ({NAVIDROME_DB}): {error}", file=sys.stderr, flush=True)
        return index
    matched = []
    for row in rows:
        (track_id, path, title, artist, album, artist_id, album_id, duration,
         tags_raw, bpm_column, genre_column) = row
        key = _norm_path(path)
        entry = bliss_tracks.get(key)
        if not entry or not entry.get("features"):
            continue
        features = entry["features"]
        matched.append((track_id, key, title or "", artist or "", album or "",
                        artist_id, album_id, duration,
                        int(play_counts.get(track_id) or 0), features,
                        _parse_genres(tags_raw, genre_column),
                        _estimate_bpm(bpm_column, features)))
    index.missing = len(bliss_tracks) - len(matched)
    normalised = _zscore_and_normalise([m[9] for m in matched])
    by_artist = {}
    by_album = {}
    for m, vec in zip(matched, normalised):
        (track_id, key, title, artist, album, artist_id, album_id,
         duration, plays, _features, genres, bpm) = m[:12]
        index.tracks[track_id] = {
            "id": track_id, "path": key, "title": title, "artist": artist,
            "album": album, "artist_id": artist_id, "album_id": album_id,
            "duration": duration, "play_count": plays, "vec": vec,
            "genres": genres, "bpm": bpm,
        }
        index.by_path[key] = track_id
        if artist_id:
            bucket = by_artist.setdefault(artist_id, {"vecs": [], "name": artist})
            bucket["vecs"].append(vec)
            if not bucket["name"]:
                bucket["name"] = artist
        if album_id:
            bucket = by_album.setdefault(album_id, {"vecs": [], "name": album})
            bucket["vecs"].append(vec)
            if not bucket["name"]:
                bucket["name"] = album
        if plays > getattr(index, "max_play", 0):
            index.max_play = plays
    for artist_id, bucket in by_artist.items():
        index.artists[artist_id] = {
            "id": artist_id,
            "name": artist_names.get(artist_id) or bucket["name"],
            "vec": _mean_vec(bucket["vecs"]),
        }
    for album_id, bucket in by_album.items():
        index.albums[album_id] = {
            "id": album_id,
            "name": bucket["name"],
            "vec": _mean_vec(bucket["vecs"]),
        }
    return index


def get_index():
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


def _play_rank(index, track, similarity):
    """Ranking score = sonic similarity, gently boosted by local play count."""
    plays = track.get("play_count") or 0
    if PLAY_WEIGHT <= 0 or plays <= 0 or index.max_play <= 0:
        return similarity
    return similarity * (1.0 + PLAY_WEIGHT * (math.log1p(plays) / math.log1p(index.max_play)))


def _diverse(scored, count, cap=None, blocked=None):
    """scored: [(rank_score, similarity, track)] sorted best-first.

    Takes up to `cap` tracks per artist; if that leaves the list shorter than
    `count`, a second pass tops it up ignoring the cap. `blocked` holds
    dedupe keys that must never be picked (e.g. the seed track)."""
    if cap is None:
        cap = MAX_PER_ARTIST
    out, per_artist, seen = [], {}, set(blocked or ())

    def take(track):
        key = _dedupe_key(track)
        if key in seen:
            return False
        seen.add(key)
        aid = track.get("artist_id") or ""
        per_artist[aid] = per_artist.get(aid, 0) + 1
        out.append(track)
        return True

    for _score, _sim, track in scored:
        if len(out) >= count:
            break
        if per_artist.get(track.get("artist_id") or "", 0) >= cap:
            continue
        take(track)
    for _score, _sim, track in scored:
        if len(out) >= count:
            break
        take(track)
    return out


def _track_payload(track, similarity):
    similarity = max(0.0, min(1.0, similarity))
    return {
        "item_id": track["id"],
        "title": track["title"],
        "author": track["artist"],
        "album": track["album"],
        "duration": track.get("duration"),
        "genres": track.get("genres", []),
        "bpm": track.get("bpm"),
        "distance": round(1.0 - similarity, 4),
        "similarity": round(similarity, 4),
    }


def _track_matches(track, genre=None, bpm_min=None, bpm_max=None):
    if genre:
        needle = genre.strip().lower()
        if not any(needle == g.lower() for g in track.get("genres", [])):
            return False
    if bpm_min is not None or bpm_max is not None:
        bpm = track.get("bpm")
        if bpm is None:
            return False
        if bpm_min is not None and bpm < bpm_min:
            return False
        if bpm_max is not None and bpm > bpm_max:
            return False
    return True


def _parse_filters(genre_raw, bpm_min_raw, bpm_max_raw):
    genre = (genre_raw or "").strip() or None
    out = {"genre": genre, "bpm_min": None, "bpm_max": None}
    for key, raw in (("bpm_min", bpm_min_raw), ("bpm_max", bpm_max_raw)):
        if raw is None or raw == "":
            continue
        try:
            out[key] = float(raw)
        except (TypeError, ValueError):
            return None, f"invalid {key}"
    return out, None


def _dedupe_key(track):
    return (track["title"].strip().lower(), track["artist"].strip().lower())


def _pick(scored, count, blocked=None):
    """Common tail for the similar-track lists: diversity + payload mapping."""
    picked = _diverse(scored, count, blocked=blocked)
    sims = {t["id"]: s for _r, s, t in scored}
    return [_track_payload(t, sims[t["id"]]) for t in picked]


def similar_tracks(index, item_id, count, genre=None, bpm_min=None, bpm_max=None):
    seed = index.tracks.get(item_id)
    if seed is None:
        return None, "unknown or unanalyzed item_id"
    scored = []
    for other in index.tracks.values():
        if other["id"] == item_id:
            continue
        if not _track_matches(other, genre, bpm_min, bpm_max):
            continue
        sim = (_dot(seed["vec"], other["vec"]) + 1.0) / 2.0
        scored.append((_play_rank(index, other, sim), sim, other))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return _pick(scored, count, blocked={_dedupe_key(seed)}), None


def artist_tracks(index, artist_id, count, genre=None, bpm_min=None, bpm_max=None):
    seed = index.artists.get(artist_id)
    if seed is None:
        return None, "unknown or unanalyzed artist_id"
    scored = []
    for other in index.tracks.values():
        if other.get("artist_id") == artist_id:
            continue
        if not _track_matches(other, genre, bpm_min, bpm_max):
            continue
        sim = (_dot(seed["vec"], other["vec"]) + 1.0) / 2.0
        scored.append((_play_rank(index, other, sim), sim, other))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return _pick(scored, count), None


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


def album_tracks(index, album_id, count, genre=None, bpm_min=None, bpm_max=None):
    """Tracks outside the album that sound like the album as a whole."""
    album = index.albums.get(album_id)
    if album is None:
        return None, "unknown or unanalyzed album_id"
    album_keys = {
        _dedupe_key(t) for t in index.tracks.values() if t.get("album_id") == album_id
    }
    scored = []
    for other in index.tracks.values():
        if other.get("album_id") == album_id:
            continue
        if not _track_matches(other, genre, bpm_min, bpm_max):
            continue
        sim = (_dot(album["vec"], other["vec"]) + 1.0) / 2.0
        scored.append((_play_rank(index, other, sim), sim, other))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    picked = [t for t in _diverse(scored, count, blocked=album_keys)]
    sims = {t["id"]: s for _r, s, t in scored}
    return [_track_payload(t, sims[t["id"]]) for t in picked], None


def artist_top_tracks(index, artist_id, count):
    """The artist's own tracks, most representative first (central to the
    artist's average sonic profile) — a local stand-in for 'top songs'."""
    seed = index.artists.get(artist_id)
    if seed is None:
        return None, "unknown or unanalyzed artist_id"
    scored = []
    for track in index.tracks.values():
        if track.get("artist_id") != artist_id:
            continue
        cos = _dot(seed["vec"], track["vec"])
        scored.append(((cos + 1.0) / 2.0, track))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [_track_payload(track, sim) for sim, track in scored[:count]], None


def find_path(index, start_id, end_id, count):
    start = index.tracks.get(start_id)
    end = index.tracks.get(end_id)
    if start is None or end is None:
        return None, "unknown or unanalyzed start/end item_id"
    if start_id == end_id:
        return [{"item_id": end_id, "title": end["title"], "author": end["artist"],
                 "album": end["album"], "distance": 0.0, "similarity": 1.0}], None
    # Greedy walk: each step picks the closest unvisited neighbour, steering
    # toward the destination among the nearest few. The path never exceeds
    # `count` items and always ends on the destination.
    path, visited = [start], {start_id}
    current = start
    while current["id"] != end_id and len(path) < count:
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
            path.append(end)
            break
        chosen = max(pool, key=lambda pair: _dot(pair[1]["vec"], end["vec"]))[1]
        path.append(chosen)
        visited.add(chosen["id"])
        current = chosen
    if path[-1]["id"] != end_id:
        path[-1] = end
    out = []
    for i, track in enumerate(path):
        sim = 1.0 if i == 0 else (0.0 if track["id"] == end_id else
                                  (_dot(path[i - 1]["vec"], track["vec"]) + 1.0) / 2.0)
        out.append(_track_payload(track, sim))
    return out, None


def explain_pair(index, item_id, other_id):
    """Why do these two tracks sound similar? Returns the cosine and the
    z-space feature contributions (z_seed[i] * z_other[i]) that add up to it."""
    seed = index.tracks.get(item_id)
    other = index.tracks.get(other_id)
    if seed is None or other is None:
        return None, "unknown or unanalyzed item_id/other_id"
    cos = _dot(seed["vec"], other["vec"])
    similarity = (cos + 1.0) / 2.0
    dims = min(len(seed["vec"]), len(other["vec"]))
    contribs = [
        (_feature_name(i), seed["vec"][i] * other["vec"][i])
        for i in range(dims)
    ]
    contribs.sort(key=lambda pair: pair[1], reverse=True)
    seed_genres = seed.get("genres", [])
    other_lower = {g.lower() for g in other.get("genres", [])}
    shared = [g for g in seed_genres if g.lower() in other_lower]
    seed_bpm, other_bpm = seed.get("bpm"), other.get("bpm")
    bpm_delta = (round(abs(seed_bpm - other_bpm), 1)
                 if seed_bpm is not None and other_bpm is not None else None)
    return {
        "seed": {
            "item_id": seed["id"], "title": seed["title"],
            "author": seed["artist"], "genres": seed_genres, "bpm": seed_bpm,
        },
        "other": {
            "item_id": other["id"], "title": other["title"],
            "author": other["artist"], "genres": other.get("genres", []),
            "bpm": other_bpm,
        },
        "similarity": round(similarity, 4),
        "cosine": round(cos, 4),
        "same_artist": bool(seed.get("artist_id")) and
        seed.get("artist_id") == other.get("artist_id"),
        "same_album": bool(seed.get("album_id")) and
        seed.get("album_id") == other.get("album_id"),
        "shared_genres": shared,
        "bpm_delta": bpm_delta,
        "top_contributions": [
            {"feature": name, "contribution": round(value, 4)}
            for name, value in contribs[:5] if value > 0
        ],
        "top_opposite": [
            {"feature": name, "contribution": round(value, 4)}
            for name, value in reversed(contribs[-5:]) if value < 0
        ],
    }, None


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
            try:
                last_scan_at = int(BLISS_DB.stat().st_mtime)
            except OSError:
                last_scan_at = None
            self._json(200, {
                "status": "ok",
                "version": BRIDGE_VERSION,
                "tracks": len(index.tracks),
                "artists": len(index.artists),
                "albums": len(index.albums),
                "unmatched_bliss": index.missing,
                "last_scan_at": last_scan_at,
                "now": int(time.time()),
            })
            return
        if parsed.path in ("/api/similar_tracks", "/api/artist_tracks",
                           "/api/similar_album_tracks"):
            filters, ferr = _parse_filters(
                q("genre"), q("bpm_min"), q("bpm_max"))
            if ferr:
                self._json(400, {"error": ferr})
                return
        if parsed.path == "/api/similar_tracks":
            item_id = q("item_id", "")
            count = max(1, min(qint("n", 10), 100))
            out, err = similar_tracks(index, item_id, count, **filters)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/artist_tracks":
            artist_id = q("artist_id", "")
            count = max(1, min(qint("count", 10), 100))
            out, err = artist_tracks(index, artist_id, count, **filters)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/similar_album_tracks":
            album_id = q("album_id", "")
            count = max(1, min(qint("count", 10), 100))
            out, err = album_tracks(index, album_id, count, **filters)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/artist_top_tracks":
            artist_id = q("artist_id", "")
            count = max(1, min(qint("count", 10), 100))
            out, err = artist_top_tracks(index, artist_id, count)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/similar_artists":
            artist_id = q("artist_id", "")
            count = max(1, min(qint("n", 10), 100))
            out, err = similar_artists(index, artist_id, count)
            self._json(404 if err else 200, {"error": err} if err else out)
            return
        if parsed.path == "/api/explain":
            out, err = explain_pair(index, q("item_id", ""), q("other_id", ""))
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


def _subsonic_params(extra=None):
    salt = secrets.token_hex(8)
    token = hashlib.md5((ND_PASSWORD + salt).encode()).hexdigest()
    params = {
        "u": ND_USER, "t": token, "s": salt,
        "v": "1.16.1", "c": "bliss-bridge", "f": "json",
    }
    if extra:
        params.update(extra)
    return params


def generate_weekly_playlist():
    """Create/update the PLAYLIST_NAME playlist with a fresh sonic mix.

    Seed: a random track; body: its closest matches (artist-diverse). Uses the
    Subsonic API with token auth; requires ND_USER/ND_PASSWORD (secrets stay
    on the LXC, never in the repo)."""
    if not (ND_USER and ND_PASSWORD):
        print("playlist: disabled (no ND credentials)", file=sys.stderr, flush=True)
        return False
    index = get_index()
    if not index.tracks:
        print("playlist: empty index", file=sys.stderr, flush=True)
        return False
    candidates = [t for t in index.tracks.values()
                  if _track_matches(t, PLAYLIST_GENRE or None)]
    if not candidates:
        print(f"playlist: no tracks match PLAYLIST_GENRE={PLAYLIST_GENRE!r}",
              file=sys.stderr, flush=True)
        return False
    seed = random.choice(candidates)
    similar, err = similar_tracks(
        index, seed["id"], PLAYLIST_SIZE - 1, genre=PLAYLIST_GENRE or None)
    if err or not similar:
        print(f"playlist: no similar tracks for seed ({err})", file=sys.stderr, flush=True)
        return False
    song_ids = [seed["id"]] + [t["item_id"] for t in similar]

    playlist_id = None
    try:
        qs = urllib.parse.urlencode(_subsonic_params())
        with urllib.request.urlopen(
                f"{ND_BASE_URL}/rest/getPlaylists.view?{qs}", timeout=15) as resp:
            data = json.loads(resp.read())
        playlists = (data.get("subsonic-response", {}).get("playlists") or {}).get("playlist", [])
        if isinstance(playlists, dict):
            playlists = [playlists]
        playlist_id = next(
            (p["id"] for p in playlists if p.get("name") == PLAYLIST_NAME), None)
    except Exception as error:
        print(f"playlist: could not list playlists: {error}", file=sys.stderr, flush=True)

    extra = {"name": PLAYLIST_NAME, "songId": song_ids}
    if playlist_id:
        extra["playlistId"] = playlist_id
    try:
        qs = urllib.parse.urlencode(_subsonic_params(extra), doseq=True)
        with urllib.request.urlopen(
                f"{ND_BASE_URL}/rest/createPlaylist.view?{qs}", timeout=15) as resp:
            data = json.loads(resp.read())
        status = data.get("subsonic-response", {}).get("status")
        if status != "ok":
            raise RuntimeError(f"subsonic status={status} ({data})")
        action = "updated" if playlist_id else "created"
        print(f"playlist: '{PLAYLIST_NAME}' {action} with {len(song_ids)} songs "
              f"(seed: {seed['title']} - {seed['artist']})", flush=True)
        return True
    except Exception as error:
        print(f"playlist: create failed: {error}", file=sys.stderr, flush=True)
        return False


def _playlist_loop():
    if not (ND_USER and ND_PASSWORD):
        return
    time.sleep(120)  # give the boot scan time to produce an index
    while True:
        ok = False
        try:
            ok = generate_weekly_playlist()
        except Exception as error:
            print(f"playlist failed: {error}", file=sys.stderr, flush=True)
        # Empty index / transient failure: retry sooner instead of waiting
        # a whole week for the next shot.
        time.sleep(300 if not ok else PLAYLIST_INTERVAL_MINUTES * 60)


def run_scan_once():
    """Run bliss-scan synchronously (called from the scan thread)."""
    started = time.time()
    try:
        proc = subprocess.run(
            [BLISS_SCAN, "--root", LIBRARY_ROOT, "--db", str(BLISS_DB)],
            capture_output=True, text=True, timeout=3600,
        )
        lines = (proc.stdout or "").strip().splitlines()
        summary = lines[-1] if lines else f"exit={proc.returncode}"
        print(f"scan finished in {int(time.time() - started)}s: {summary}", flush=True)
        if proc.returncode != 0:
            errors = (proc.stderr or "").strip().splitlines()
            print(f"scan stderr: {errors[-1] if errors else 'none'}",
                  file=sys.stderr, flush=True)
    except Exception as error:
        print(f"scan failed: {error}", file=sys.stderr, flush=True)
    # New features on disk: drop the cached index so the next request reloads.
    with _lock:
        _cache["signature"] = None


def _scan_loop():
    while True:
        _scan_wakeup.wait(timeout=RESCAN_INTERVAL)
        _scan_wakeup.clear()
        run_scan_once()


def main():
    def handle_sighup(_signum, _frame):
        _scan_wakeup.set()

    signal.signal(signal.SIGHUP, handle_sighup)
    # First scan right away, then every RESCAN_INTERVAL or on SIGHUP
    # (`podman kill -s HUP bliss-bridge`).
    _scan_wakeup.set()
    threading.Thread(target=_scan_loop, daemon=True).start()
    threading.Thread(target=_playlist_loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"bliss-bridge v{BRIDGE_VERSION} listening on {HOST}:{PORT} "
          f"(bliss={BLISS_DB}, navidrome={NAVIDROME_DB})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
