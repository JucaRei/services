#!/usr/bin/env python3
"""Unit tests for bliss-bridge server.py (plain python3, no dependencies).

Run: python3 tests/test_server.py
"""

import json
import math
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


def _make_mock(base: Path, plays=None):
    """Create a tiny navidrome.db + bliss.json with known geometry."""
    db_path = base / "navidrome.db"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    con.execute(
        "CREATE TABLE media_file (id TEXT PRIMARY KEY, path TEXT, title TEXT,"
        " artist TEXT, album TEXT, artist_id TEXT, album_id TEXT,"
        " duration REAL, tags TEXT, bpm REAL, genre TEXT,"
        " missing INTEGER DEFAULT 0)"
    )
    con.execute(
        "CREATE TABLE annotation (user_id TEXT, item_id TEXT, item_type TEXT,"
        " play_count INTEGER)"
    )
    con.execute("CREATE TABLE artist (id TEXT PRIMARY KEY, name TEXT)")
    tags = lambda genres: json.dumps(
        {"genre": [{"id": str(i), "value": g} for i, g in enumerate(genres)]})
    rows = [
        ("id1", "A/Alb/01 One.opus", "One", "A", "Alb", "ar1", "al1", 200.0,
         tags(["Rock", "Indie"]), 120.0, None),
        ("id2", "A/Alb/02 Two.opus", "Two", "A", "Alb", "ar1", "al1", 210.0,
         tags(["Rock"]), 128.0, None),
        ("id3", "B/Alb/01 Three.opus", "Three", "B", "Other", "ar2", "al2", 190.0,
         tags(["Electronic"]), 180.0, None),
        ("id4", "C/Alb/01 Four.opus", "Four", "C", "Alb", "ar3", "al3", 230.0,
         tags(["Rock", "Pop"]), 90.0, None),
        # Duplicate of id1 (same title+artist, different file): must be deduped.
        ("id5", "D/Alb/01 One.opus", "One", "A", "Other", "ar1", "al4", 205.0,
         tags(["Rock"]), None, None),
    ]
    con.executemany(
        "INSERT INTO media_file (id,path,title,artist,album,artist_id,album_id,"
        "duration,tags,bpm,genre) VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany(
        "INSERT INTO annotation VALUES (?,?,?,?)",
        [("user", tid, "media_file", count) for tid, count in (plays or {}).items()])
    con.executemany("INSERT INTO artist VALUES (?,?)",
                    [("ar1", "A"), ("ar2", "B"), ("ar3", "C")])
    con.commit()
    con.close()

    # id1/id2/id5 cluster near (1,0,...); id3/id4 far away on the first axis.
    def cluster(seed):
        return [1.0 + seed * 0.01] + [0.0] * 19

    def far(seed):
        return [-1.0 + seed * 0.01] + [0.5] * 19

    features = {
        "A/Alb/01 One.opus": cluster(1),
        "A/Alb/02 Two.opus": cluster(2),
        "D/Alb/01 One.opus": cluster(3),
        "B/Alb/01 Three.opus": [1.04] + [0.0] * 19,
        "C/Alb/01 Four.opus": far(1),
    }
    bliss = {
        "version": 1,
        "root": "/music",
        "tracks": {k: {"mtime": 1, "size": 1, "features": v}
                   for k, v in features.items()},
    }
    (base / "bliss.json").write_text(json.dumps(bliss))
    server.BLISS_DB = base / "bliss.json"
    server.NAVIDROME_DB = db_path


def test_zscore_and_normalise():
    vectors = [[1.0] * 20, [3.0] * 20]
    out = server._zscore_and_normalise(vectors)
    for vec in out:
        norm = math.sqrt(sum(x * x for x in vec))
        assert abs(norm - 1.0) < 1e-6, norm


def test_similar_tracks():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        assert len(index.tracks) == 5
        assert len(index.albums) == 4
        out, err = server.similar_tracks(index, "id1", 10)
        assert err is None
        ids = [t["item_id"] for t in out]
        assert "id1" not in ids
        assert "id5" not in ids, "duplicate title+artist must be deduped"
        assert ids[0] == "id2", "nearest cluster member should rank first"


def test_similar_tracks_unknown():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.similar_tracks(index, "nope", 5)
        assert out is None and err


def test_artist_tracks_excludes_own_artist():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.artist_tracks(index, "ar1", 10)
        assert err is None
        assert all(t["author"] != "A" for t in out)


def test_similar_artists_excludes_self():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.similar_artists(index, "ar1", 10)
        assert err is None
        assert all(a["artist_id"] != "ar1" for a in out)
        assert {a["artist_id"] for a in out} == {"ar2", "ar3"}


def test_album_tracks_excludes_album_and_dupes():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.album_tracks(index, "al1", 10)
        assert err is None
        ids = [t["item_id"] for t in out]
        assert "id1" not in ids and "id2" not in ids
        assert "id5" not in ids, "duplicate title+artist must be deduped"
        assert ids[0] == "id3"
        out, err = server.album_tracks(index, "nope", 5)
        assert out is None and err


def test_std_floor_clamps_near_constant_dims():
    vectors = [[0.0, 0.0], [1.0, 0.04]]  # dim 1 has std 0.02
    server.STD_FLOOR = 0.1
    out = server._zscore_and_normalise(vectors)
    assert abs(out[0][1]) < 0.3, out
    server.STD_FLOOR = 0.0  # old behaviour: noise gets amplified
    out = server._zscore_and_normalise(vectors)
    assert abs(out[0][1]) > 0.6, out
    server.STD_FLOOR = 0.1


def test_diverse_caps_per_artist_then_tops_up():
    server.MAX_PER_ARTIST = 2
    tracks = [{"id": f"a{i}", "title": f"T{i}", "artist": "A", "artist_id": "arA"}
              for i in range(4)]
    tracks.append({"id": "b", "title": "B", "artist": "B", "artist_id": "arB"})
    scored = [(1.0 - i * 0.1, 1.0 - i * 0.1, t) for i, t in enumerate(tracks)]
    picked = server._diverse(scored, 4)
    ids = [t["id"] for t in picked]
    assert ids == ["a0", "a1", "b", "a2"], ids
    server.MAX_PER_ARTIST = 2


def test_play_count_boost_reorders():
    server.PLAY_WEIGHT = 2.0
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp), plays={"id3": 50})
        index = server.build_index()
        assert index.max_play == 50
        out, err = server.similar_tracks(index, "id1", 3)
        assert err is None
        assert out[0]["item_id"] == "id3", out
        assert out[0]["duration"] == 190.0
    server.PLAY_WEIGHT = 0.25


def test_genres_bpm_and_filters():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        t = index.tracks["id1"]
        assert t["genres"] == ["Rock", "Indie"], t["genres"]
        assert t["bpm"] == 120.0
        assert index.tracks["id3"]["bpm"] == 180.0
        # No bpm column: estimate from bliss tempo feature (cluster ~ 1.01)
        assert index.tracks["id5"]["bpm"] is not None
        out, err = server.similar_tracks(index, "id1", 10, genre="rock")
        assert err is None
        assert [t["item_id"] for t in out] == ["id2", "id4"], out
        assert all("Rock" in t["genres"] for t in out)
        out, err = server.similar_tracks(index, "id1", 10, genre="ROCK")
        assert err is None and len(out) == 2
        out, err = server.artist_tracks(index, "ar1", 10, bpm_min=80, bpm_max=130)
        assert err is None
        assert [t["item_id"] for t in out] == ["id4"], out
        out, err = server.artist_tracks(index, "ar1", 10, genre="Electronic")
        assert err is None and [t["item_id"] for t in out] == ["id3"]
        out, err = server.album_tracks(index, "al1", 10, genre="Rock",
                                       bpm_min=100, bpm_max=150)
        assert err is None and out == []
        filters, ferr = server._parse_filters("rock", "100", "nope")
        assert filters is None and ferr == "invalid bpm_max"
        filters, ferr = server._parse_filters(None, "", None)
        assert ferr is None and filters == {"genre": None, "bpm_min": None, "bpm_max": None}


def test_explain_pair():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.explain_pair(index, "id1", "id2")
        assert err is None
        assert out["same_artist"] is True and out["same_album"] is True
        assert out["shared_genres"] == ["Rock"]
        assert out["similarity"] > 0.5
        assert out["top_contributions"], out
        assert out["seed"]["bpm"] == 120.0 and out["other"]["bpm"] == 128.0
        assert out["bpm_delta"] == 8.0
        out, err = server.explain_pair(index, "id1", "id4")
        assert err is None
        assert out["same_artist"] is False
        assert out["shared_genres"] == ["Rock"]
        out, err = server.explain_pair(index, "id1", "nope")
        assert out is None and err


def test_artist_top_tracks():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.artist_top_tracks(index, "ar1", 2)
        assert err is None and len(out) == 2
        assert all(t["author"] == "A" for t in out)
        out, err = server.artist_top_tracks(index, "ar2", 10)
        assert err is None and [t["item_id"] for t in out] == ["id3"]
        out, err = server.artist_top_tracks(index, "nope", 5)
        assert out is None and err


def test_find_path_within_count_and_reaches_end():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.find_path(index, "id1", "id4", 3)
        assert err is None
        assert len(out) <= 3, len(out)
        assert out[-1]["item_id"] == "id4"
        assert out[0]["item_id"] == "id1"


def test_find_path_same_track():
    with tempfile.TemporaryDirectory() as tmp:
        _make_mock(Path(tmp))
        index = server.build_index()
        out, err = server.find_path(index, "id1", "id1", 5)
        assert err is None and len(out) == 1


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    failures = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as error:
            failures += 1
            print(f"FAIL {name}: {error}")
    print(f"{len(tests) - failures}/{len(tests)} passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
