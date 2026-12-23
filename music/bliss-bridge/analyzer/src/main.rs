//! bliss-scan: analyse a music folder with bliss-rs, feeding it PCM decoded
//! by the ffmpeg CLI (so Ogg/Opus and every other format work without
//! linking libav). Writes/updates a JSON file:
//!
//!   {"version":2,"root":"/music","tracks":{"<rel/path.opus>":{"mtime":..,"size":..,"features":[...]}}}
//!
//! Features are taken from a 120 s excerpt starting at 45 s (so intros do not
//! dominate); tracks shorter than that fall back to decoding from 0 s.
//! Incremental: files whose mtime+size match are skipped; entries whose file
//! vanished are pruned; a DB_VERSION bump invalidates all features. One track
//! at a time (low RAM, fine on a Cortex-A53).

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};

use bliss_audio::Song;
use serde::{Deserialize, Serialize};

const AUDIO_EXTS: &[&str] = &["opus", "flac", "mp3", "m4a", "ogg", "wav"];
const DB_VERSION: u32 = 2;
const EXCERPT_START_SECONDS: u32 = 45;
const MAX_EXCERPT_SECONDS: u32 = 120;
// If the shifted window yields less audio than this, decode from 0 s instead.
const MIN_SHIFTED_SECONDS: u32 = 10;
const SAMPLE_RATE: u32 = 22050;
const MAX_FAILURES: u32 = 5;
const RETRY_SECS: u64 = 7 * 24 * 3600;

#[derive(Serialize, Deserialize, Clone)]
struct Entry {
    mtime: u64,
    size: u64,
    features: Vec<f32>,
}

/// Files that failed to decode/analyse. A corrupt file would otherwise be
/// re-tried (and re-fail) on every rescan cycle; after MAX_FAILURES tries it
/// is only retried again after RETRY_SECS (or if the file changed).
#[derive(Serialize, Deserialize, Clone, Default)]
struct Failure {
    mtime: u64,
    size: u64,
    fails: u32,
    last: u64,
}

#[derive(Serialize, Deserialize, Default)]
struct Db {
    version: u32,
    root: String,
    tracks: BTreeMap<String, Entry>,
    #[serde(default)]
    failures: BTreeMap<String, Failure>,
}

fn mtime_secs(meta: &fs::Metadata) -> u64 {
    meta.modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn walk(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let name = entry.file_name();
        let name = name.to_string_lossy();
        if name.starts_with('.') {
            continue;
        }
        let Ok(file_type) = entry.file_type() else {
            continue;
        };
        if file_type.is_dir() {
            walk(&path, out);
        } else if file_type.is_file() {
            let ext = path
                .extension()
                .map(|e| e.to_string_lossy().to_ascii_lowercase())
                .unwrap_or_default();
            if AUDIO_EXTS.contains(&ext.as_str()) {
                out.push(path);
            }
        }
    }
}

/// Decode up to MAX_EXCERPT_SECONDS starting at `start` seconds of `path`
/// to mono f32 @ 22050 Hz.
fn ffmpeg_decode(path: &Path, start: u32, duration: u32) -> Result<Vec<f32>, String> {
    let mut cmd = Command::new("ffmpeg");
    cmd.args(["-nostdin", "-v", "error", "-i"]).arg(path);
    if start > 0 {
        cmd.args(["-ss", &start.to_string()]);
    }
    cmd.args([
        "-t",
        &duration.to_string(),
        "-ar",
        &SAMPLE_RATE.to_string(),
        "-ac",
        "1",
        "-f",
        "f32le",
        "-",
    ])
    .stdin(Stdio::null())
    .stderr(Stdio::piped())
    .stdout(Stdio::piped());
    let output = cmd
        .output()
        .map_err(|error| format!("ffmpeg: {error}"))?;
    if !output.status.success() {
        let err = String::from_utf8_lossy(&output.stderr);
        return Err(format!(
            "ffmpeg failed: {}",
            err.lines().last().unwrap_or("unknown")
        ));
    }
    let bytes = output.stdout;
    let (chunks, _rest) = bytes.as_chunks::<4>();
    let mut samples = Vec::with_capacity(chunks.len());
    samples.extend(chunks.iter().map(|c| f32::from_le_bytes(*c)));
    if samples.is_empty() {
        return Err("no samples decoded".into());
    }
    Ok(samples)
}

fn decode(path: &Path) -> Result<Vec<f32>, String> {
    let min_shifted = (SAMPLE_RATE * MIN_SHIFTED_SECONDS) as usize;
    if let Ok(samples) = ffmpeg_decode(path, EXCERPT_START_SECONDS, MAX_EXCERPT_SECONDS) {
        if samples.len() >= min_shifted {
            return Ok(samples);
        }
    }
    // Short track (or unseekable stream): decode from the beginning.
    ffmpeg_decode(path, 0, MAX_EXCERPT_SECONDS)
}

fn main() {
    let mut args = std::env::args().skip(1);
    let mut root: Option<PathBuf> = None;
    let mut db_path: Option<PathBuf> = None;
    let mut limit: Option<usize> = None;
    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--root" | "-m" => root = args.next().map(PathBuf::from),
            "--db" | "-d" => db_path = args.next().map(PathBuf::from),
            "--limit" | "-n" => limit = args.next().and_then(|v| v.parse().ok()),
            "--help" | "-h" => {
                eprintln!("usage: bliss-scan --root <music dir> --db <json> [--limit N]");
                std::process::exit(0);
            }
            other => {
                eprintln!("unknown argument: {other}");
                std::process::exit(2);
            }
        }
    }
    let root = root.unwrap_or_else(|| PathBuf::from("/music"));
    let db_path = db_path.unwrap_or_else(|| PathBuf::from("/data/bliss.json"));
    let root = root.canonicalize().unwrap_or(root);

    let mut db: Db = fs::read(&db_path)
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default();
    if db.version != DB_VERSION {
        // Extraction changed (e.g. shifted excerpt): drop old features so
        // every file is re-analysed on this scan.
        db.tracks.clear();
        db.failures.clear();
    }
    db.version = DB_VERSION;
    db.root = root.to_string_lossy().into_owned();

    let mut files = Vec::new();
    walk(&root, &mut files);
    files.sort();

    let started = SystemTime::now();
    let now = started
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let mut analyzed = 0usize;
    let mut skipped = 0usize;
    let mut failed = 0usize;
    let mut seen = std::collections::BTreeSet::new();
    let mut dirty = false;

    for (index, file) in files.iter().enumerate() {
        let Ok(relative) = file.strip_prefix(&root) else {
            continue;
        };
        let key = relative.to_string_lossy().replace('\\', "/");
        seen.insert(key.clone());
        let Ok(meta) = fs::metadata(file) else {
            continue;
        };
        let mtime = mtime_secs(&meta);
        let size = meta.len();
        if let Some(existing) = db.tracks.get(&key) {
            if existing.mtime == mtime && existing.size == size && !existing.features.is_empty() {
                skipped += 1;
                continue;
            }
        }
        if let Some(failure) = db.failures.get(&key) {
            if failure.mtime == mtime
                && failure.size == size
                && failure.fails >= MAX_FAILURES
                && now.saturating_sub(failure.last) < RETRY_SECS
            {
                skipped += 1;
                continue;
            }
        }
        if limit.is_some_and(|limit| analyzed >= limit) {
            continue;
        }
        match decode(file).and_then(|samples| {
            Song::analyze(&samples)
                .map(|analysis| analysis.as_vec())
                .map_err(|error| format!("bliss: {error}"))
        }) {
            Ok(features) => {
                db.tracks.insert(
                    key.clone(),
                    Entry {
                        mtime,
                        size,
                        features,
                    },
                );
                db.failures.remove(&key);
                analyzed += 1;
                dirty = true;
                println!(
                    "[{}/{}] ok {key}",
                    index + 1,
                    files.len()
                );
                // Persist progress every few tracks: a kill never loses much.
                if analyzed.is_multiple_of(4) {
                    save(&db_path, &db);
                }
            }
            Err(error) => {
                failed += 1;
                let failure = db
                    .failures
                    .entry(key.clone())
                    .or_insert_with(|| Failure {
                        mtime,
                        size,
                        fails: 0,
                        last: 0,
                    });
                if failure.mtime != mtime || failure.size != size {
                    failure.mtime = mtime;
                    failure.size = size;
                    failure.fails = 0;
                }
                failure.fails += 1;
                failure.last = now;
                dirty = true;
                eprintln!(
                    "[{}/{}] FAIL {key} (try {}): {error}",
                    index + 1,
                    files.len(),
                    failure.fails
                );
            }
        }
    }

    let before = db.tracks.len();
    db.tracks.retain(|key, _| seen.contains(key));
    let pruned = before - db.tracks.len();
    db.failures.retain(|key, _| seen.contains(key));
    if dirty || pruned > 0 {
        save(&db_path, &db);
    }
    let elapsed = started.elapsed().map(|d| d.as_secs()).unwrap_or(0);
    println!(
        "done: {} files, {} analysed, {} unchanged, {} failed ({} cached), {} pruned, {} tracked, {}s",
        files.len(),
        analyzed,
        skipped,
        failed,
        db.failures.len(),
        pruned,
        db.tracks.len(),
        elapsed
    );
}

fn save(path: &Path, db: &Db) {
    if let Some(parent) = path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let temp = path.with_extension("json.tmp");
    if let Ok(mut file) = fs::File::create(&temp) {
        use std::io::Write as _;
        if serde_json::to_writer(&mut file, db).is_ok() && file.flush().is_ok() {
            let _ = fs::rename(&temp, path);
        }
    }
}
