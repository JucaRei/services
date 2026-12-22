#!/usr/bin/env python3
"""E2E check for the FLAC -> Opus import flow.

Logs in to DroppedNeedle (bearer, credentials read over ssh from the LXC —
never printed), searches Soulseek for a short FLAC album, picks the best
small FLAC candidate, then polls the download task until it settles and
prints the outcome (landing/import decision).

Usage:
    python3 e2e-opus.py [--base http://10.10.10.230:8688] [--timeout 1200]
"""
import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request

CREDS_PATH = (
    "/home/juca/workspace/lab/services/music/droppedneedle/admin-credentials.txt"
)
ALBUMS = [
    ("Amaranthe", "Maximalism"),
    ("Sabaton", "Heroes"),
    ("Beast In Black", "From Hell With Love"),
    ("Beast In Black", "Berserker"),
    ("Within Temptation", "The Unforgiving"),
]
TERMINAL = {"completed", "failed", "cancelled", "partial", "error"}


def http(method, url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def read_credentials():
    out = subprocess.check_output(
        ["ssh", "juca@10.10.10.230", f"cat {CREDS_PATH}"], text=True
    )
    creds = {}
    for line in out.splitlines():
        for sep in ("=", ":"):
            if sep in line:
                key, value = line.split(sep, 1)
                creds[key.strip().lower()] = value.strip()
                break
    return creds["username"], creds["password"]


def pick_candidate(candidates):
    """Best Soulseek candidate by the house preference: FLAC (or another
    lossless container) first, then the best lossy source — MP3 at
    320 kbps, then M4A, then MP3 at 256 kbps. Everything the hook can
    convert lands as Opus. Within a group, peers with a free upload slot
    and a short queue win: a peer without a slot may report the remaining
    files as failed after the first one (observed with Vorchuchelo2).
    """
    def group_of(c):
        exts = {
            (f.get("extension") or f.get("filename", "").rsplit(".", 1)[-1]).lower()
            for f in c.get("files", [])
            if f.get("filename")
        }
        audio = exts & {"flac", "mp3", "m4a", "wav", "ape", "wv", "opus", "ogg"}
        if not audio or len(audio) != 1:
            return None
        ext = next(iter(audio))
        if ext in ("flac", "wav", "ape", "wv"):
            return 0
        bitrates = [f["bitrate"] for f in c.get("files", []) if f.get("bitrate")]
        lowest = min(bitrates) if bitrates else None
        if ext == "mp3":
            if lowest is not None and lowest >= 320:
                return 1
            if lowest is not None and lowest >= 256:
                return 3
            return None
        if ext == "m4a":
            return 2
        if ext == "opus":
            return 2
        return None

    best = None
    for c in candidates:
        if c.get("source") != "soulseek" or c.get("refusal"):
            continue
        group = group_of(c)
        if group is None:
            continue
        queue = c.get("queue_length")
        score = (
            group,
            0 if c.get("has_free_slot") else 1,
            queue if isinstance(queue, int) else 10**6,
            -(c.get("upload_speed") or 0),
            c.get("file_count") or 0,
            c.get("size_bytes") or 0,
        )
        if best is None or score < best[0]:
            best = (score, c)
    return best[1] if best else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://10.10.10.230:8688")
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()
    base = args.base.rstrip("/")

    username, password = read_credentials()
    status, body = http(
        "POST",
        f"{base}/api/v3/auth/login",
        {"username": username, "password": password, "transport": "bearer"},
    )
    if status != 200 or "token" not in body:
        print(f"LOGIN FAILED status={status} body={body}", file=sys.stderr)
        return 1
    token = body["token"]
    print("login ok")

    task_id = None
    for artist, album in ALBUMS:
        status, body = http(
            "POST",
            f"{base}/api/v3/downloads/search/album",
            {"artist_name": artist, "album_title": album},
            token,
        )
        print(f"search {artist} - {album}: status={status} {body.get('status')}")
        job_id = body.get("job_id")
        if not job_id:
            continue
        deadline = time.time() + 180
        job = {}
        while time.time() < deadline:
            _, job = http("GET", f"{base}/api/v3/downloads/search/{job_id}", token=token)
            if job.get("status") in ("completed", "matched", "failed", "cancelled"):
                break
            time.sleep(5)
        cand = pick_candidate(job.get("candidates", []))
        print(
            f"  job={job.get('status')} candidates={job.get('candidate_count')} "
            f"picked={cand['candidate_index'] if cand else None} "
            f"format={cand.get('format') if cand else None} "
            f"files={cand.get('file_count') if cand else None} "
            f"size={cand.get('size_bytes') if cand else None} "
            f"user={cand.get('username') if cand else None} "
            f"free_slot={cand.get('has_free_slot') if cand else None} "
            f"queue={cand.get('queue_length') if cand else None} "
            f"speed={cand.get('upload_speed') if cand else None}"
        )
        if not cand:
            continue
        status, body = http(
            "POST",
            f"{base}/api/v3/downloads/search/{job_id}/pick",
            {"candidate_index": cand["candidate_index"]},
            token,
        )
        if status != 200:
            print(f"  pick refused status={status}: {body}")
            continue
        task_id = body["task_id"]
        break

    if not task_id:
        print("NO TASK STARTED", file=sys.stderr)
        return 1
    print(f"task={task_id} — polling (download + hook conversion + landing)")

    deadline = time.time() + args.timeout
    last = None
    while time.time() < deadline:
        _, body = http("GET", f"{base}/api/v3/downloads/tasks?page_size=20", token=token)
        task = next((t for t in body.get("items", []) if t.get("id") == task_id), None)
        if task:
            state = (
                task.get("status"),
                task.get("progress_percent"),
                task.get("files_completed"),
                task.get("files_total"),
            )
            if state != last:
                print(f"  {state}")
                last = state
            if str(task.get("status")).lower() in TERMINAL:
                print(json.dumps(task, indent=2)[:4000])
                return 0 if str(task.get("status")).lower() == "completed" else 2
            # A deferred/files_missing decision is NOT terminal: the worker
            # retries the landing (patient wait_for_files) and may fail over
            # to another source, so keep polling on status alone.
        time.sleep(15)
    print("TIMEOUT waiting for task", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
