#!/usr/bin/env python3
"""Exporta faixas aprovadas de library/explo para a biblioteca padrão.

Move (rename atômico no mesmo filesystem exFAT) arquivos de
/mnt/hd1/Music/library/explo/<Artist>/<Album>/<File> para
/mnt/hd1/Music/library/<Artist>/<Album>/<File>, sem sobrescrever:
- destino ausente: move;
- destino idêntico (sha256): remove a cópia duplicada de origem;
- destino diferente: conflito, mantém origem intacta e reporta.

Modos:
  --dry-run              apenas mostra o que faria
  --all                  considera todas as faixas de library/explo
  --track TEXTO          filtra por texto no nome/caminho da faixa
  --artist TEXTO         filtra por texto no primeiro componente (artista)
  --starred-only         só faixas com estrela no Navidrome (usuário juca)
  --min-age-days N       só arquivos com mtime >= N dias
  --no-scan              não dispara startScan/HUP após mover
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

LIBRARY_ROOT = Path("/mnt/hd1/Music/library")
EXPLO_DIR = LIBRARY_ROOT / "explo"
NAVIDROME_DB = Path("/opt/navidrome/data/navidrome.db")
EXPLO_ENV = Path("/opt/explo/state/.env")
STAR_USER = os.environ.get("NAVIDROME_STAR_USER", "juca")
AUDIO_EXTS = {".opus", ".ogg", ".flac", ".mp3", ".m4a", ".wav", ".ape", ".wv"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_starred_paths() -> set[str]:
    import sqlite3

    if not NAVIDROME_DB.exists():
        raise RuntimeError(f"Navidrome DB não encontrada: {NAVIDROME_DB}")
    conn = sqlite3.connect(f"file:{NAVIDROME_DB}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT id FROM user WHERE user_name = ? LIMIT 1", (STAR_USER,)
        ).fetchone()
        if not row:
            raise RuntimeError(f"usuário {STAR_USER!r} não encontrado no Navidrome")
        rows = conn.execute(
            """
            SELECT mf.path
              FROM annotation a
              JOIN media_file mf ON mf.id = a.item_id
             WHERE a.user_id = ? AND a.starred = 1 AND mf.missing = 0
            """,
            (row[0],),
        ).fetchall()
    finally:
        conn.close()
    starred = set()
    for (p,) in rows:
        if not p:
            continue
        p = str(p).replace("\\", "/")
        for prefix in ("/music/", "/mnt/hd1/Music/library/"):
            if p.startswith(prefix):
                p = p[len(prefix):]
        starred.add(p.lstrip("/"))
    return starred


def explode_starred_match(rel: str, starred: set[str]) -> bool:
    rel = rel.replace("\\", "/")
    candidates = {rel, f"explo/{rel}"}
    return any(c in starred for c in candidates)


def load_explo_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if not EXPLO_ENV.exists():
        return env
    for line in EXPLO_ENV.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def trigger_rescan_and_bliss():
    env = load_explo_env()
    base = env.get("SYSTEM_URL", "http://127.0.0.1:4533").rstrip("/")
    user = env.get("SYSTEM_USERNAME", "")
    password = env.get("SYSTEM_PASSWORD", "")
    if not user or not password:
        print("AVISO: SYSTEM_USERNAME/SYSTEM_PASSWORD ausentes; não disparei rescan", file=sys.stderr)
        return False
    salt = "explo-export"
    token = hashlib.md5((password + salt).encode()).hexdigest()
    q = urllib.parse.urlencode(
        {
            "u": user,
            "t": token,
            "s": salt,
            "v": "1.16.1",
            "c": "explo-export",
            "f": "json",
        }
    )
    try:
        with urllib.request.urlopen(f"{base}/rest/startScan.view?{q}", timeout=20) as r:
            body = r.read().decode(errors="replace")
        print(f"Navidrome startScan: {body[:160]}")
        # Espera o scan (quick) sair de 'scanning' antes de avisar o bliss.
        deadline = time.time() + 45
        while time.time() < deadline:
            status_q = urllib.parse.urlencode(
                {
                    "u": user,
                    "t": token,
                    "s": salt,
                    "v": "1.16.1",
                    "c": "explo-export",
                    "f": "json",
                }
            )
            with urllib.request.urlopen(f"{base}/rest/getScanStatus.view?{status_q}", timeout=10) as r:
                st = r.read().decode(errors="replace")
            if '"scanning":true' not in st.replace(" ", ""):
                break
            time.sleep(1)
    except Exception as e:
        print(f"AVISO: falha ao disparar rescan do Navidrome: {e}", file=sys.stderr)
    try:
        subprocess.run(
            ["podman", "kill", "-s", "HUP", "bliss-bridge"],
            check=True,
            timeout=20,
            capture_output=True,
            text=True,
        )
        print("bliss-bridge: SIGHUP enviado")
    except Exception as e:
        print(f"AVISO: falha ao enviar HUP ao bliss-bridge: {e}", file=sys.stderr)
    return True


def prune_empty_dirs(root: Path):
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        p = Path(dirpath)
        if p == root:
            continue
        try:
            p.rmdir()
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Exporta faixas de library/explo para library/<Artist>/<Album>/"
    )
    ap.add_argument("--dry-run", action="store_true", help="mostra sem alterar")
    ap.add_argument("--all", action="store_true", help="todas as faixas")
    ap.add_argument("--track", metavar="TEXTO", help="filtra por texto na faixa")
    ap.add_argument("--artist", metavar="TEXTO", help="filtra por texto no artista")
    ap.add_argument("--starred-only", action="store_true", help="somente favoritas no Navidrome")
    ap.add_argument("--min-age-days", type=float, default=0, metavar="N", help="idade mínima (dias)")
    ap.add_argument("--no-scan", action="store_true", help="não dispara rescan/HUP")
    args = ap.parse_args()

    if not (args.all or args.track or args.artist or args.starred_only):
        ap.error("informe --all, --track TEXTO, --artist TEXTO ou --starred-only")
    if not EXPLO_DIR.is_dir():
        print(f"ERRO: diretório ausente: {EXPLO_DIR}", file=sys.stderr)
        return 1

    starred: set[str] = set()
    if args.starred_only:
        try:
            starred = load_starred_paths()
        except Exception as e:
            print(f"ERRO ao consultar estrelas no Navidrome: {e}", file=sys.stderr)
            return 1
        print(f"faixas com estrela no Navidrome ({STAR_USER}): {len(starred)}")

    now = time.time()
    min_age_s = args.min_age_days * 86400 if args.min_age_days > 0 else 0
    candidates = []
    for dirpath, dirnames, filenames in os.walk(EXPLO_DIR):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            if Path(name).suffix.lower() not in AUDIO_EXTS:
                continue
            src = Path(dirpath) / name
            if not src.is_file():
                continue
            rel = src.relative_to(EXPLO_DIR).as_posix()
            parts = rel.split("/")
            if args.artist and args.artist.casefold() not in parts[0].casefold():
                continue
            if args.track and args.track.casefold() not in rel.casefold():
                continue
            if args.starred_only and not explode_starred_match(rel, starred):
                continue
            if min_age_s and now - src.stat().st_mtime < min_age_s:
                continue
            candidates.append((src, rel))

    moved = dup_removed = conflicts = errors = 0
    for src, rel in candidates:
        dst = LIBRARY_ROOT / rel
        if dst == src:
            continue
        try:
            if dst.exists():
                if dst.is_file() and src.stat().st_size == dst.stat().st_size and sha256(src) == sha256(dst):
                    print(f"DUPLICADO-IDÊNTICO: {rel}")
                    if not args.dry_run:
                        src.unlink()
                        dup_removed += 1
                    continue
                print(f"CONFLITO (não sobrescrevo): {rel}")
                conflicts += 1
                continue
            print(f"{'DRY-RUN ' if args.dry_run else ''}MOVE: library/explo/{rel} -> library/{rel}")
            if args.dry_run:
                moved += 1
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                print(f"CONFLITO (surgiu durante execução): {rel}", file=sys.stderr)
                conflicts += 1
                continue
            try:
                os.rename(src, dst)
            except OSError:
                # Fallback raro (exFAT distinto): cópia para temporário oculto + replace.
                tmp = dst.parent / f".{dst.name}.export.{os.getpid()}.tmp"
                with src.open("rb") as fi, tmp.open("wb") as fo:
                    for chunk in iter(lambda: fi.read(1024 * 1024), b""):
                        fo.write(chunk)
                    fo.flush()
                    os.fsync(fo.fileno())
                os.replace(tmp, dst)
                src.unlink()
            moved += 1
        except Exception as e:
            print(f"ERRO em {rel}: {e}", file=sys.stderr)
            errors += 1

    if not args.dry_run and candidates:
        prune_empty_dirs(EXPLO_DIR)
    if not args.dry_run and (moved > 0 or dup_removed > 0) and not args.no_scan:
        trigger_rescan_and_bliss()

    mode = "DRY-RUN" if args.dry_run else "APLICADO"
    print(
        f"RESUMO [{mode}]: candidatos={len(candidates)} movidos={moved} "
        f"duplicados_removidos={dup_removed} conflitos={conflicts} erros={errors}"
    )
    if conflicts or errors:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
