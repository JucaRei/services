//! bliss-scan: analyse a music folder with bliss-rs, feeding it PCM decoded
//! by the ffmpeg CLI (so Ogg/Opus and every other format work without
//! linking libav). Writes/updates a JSON file:
//!
//!   {"version":1,"root":"/music","tracks":{"<rel/path.opus>":{"mtime":..,"size":..,"features":[...]}}}
//!
//! Incremental: files whose mtime+size match are skipped; entries whose file
//! vanished are pruned. One track at a time (low RAM, fine on a Cortex-A53).

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};

use bliss_audio::Song;
use serde::{Deserialize, Serialize};

const AUDIO_EXTS: &[&str] = &["opus", "flac", "mp3", "m4a", "ogg", "wav"];
const MAX_EXCERPT_SECONDS: u32 = 120;
const SAMPLE_RATE: u32 = 22050;

#[derive(Serialize, Deserialize, Clone)]
struct Entry {
    mtime: u64,
    size: u64,
    features: Vec<f32>,
}

#[derive(Serialize, Deserialize, Default)]
struct Db {
    version: u32,
    root: String,
    tracks: BTreeMap<String, Entry>,
}

fn mtime_secs(meta: &fs::Metadata) -> u64 {
    meta.modified()
        .ok()
        .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

fn walk(root: &Path, dir: &Path, out: &mut Vec<PathBuf>) {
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
            walk(root, &path, out);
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

/// Decode the first MAX_EXCERPT_SECONDS of `path` to mono f32 @ 22050 Hz.
fn decode(path: &Path) -> Result<Vec<f32>, String> {
    let output = Command::new("ffmpeg")
        .args(["-nostdin", "-v", "error", "-i"])
        .arg(path)
        .args([
            "-t",
            &MAX_EXCERPT_SECONDS.to_string(),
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
        .stdout(Stdio::piped())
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
    let mut samples = Vec::with_capacity(bytes.len() / 4);
    for chunk in bytes.chunks_exact(4) {
        samples.push(f32::from_le_bytes([chunk[0], chunk[1], chunk[2], chunk[3]]));
    }
    if samples.is_empty() {
        return Err("no samples decoded".into());
    }
    Ok(samples)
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
    db.version = 1;
    db.root = root.to_string_lossy().into_owned();

    let mut files = Vec::new();
    walk(&root, &root, &mut files);
    files.sort();

    let started = SystemTime::now();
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
                analyzed += 1;
                dirty = true;
                println!(
                    "[{}/{}] ok {key}",
                    index + 1,
                    files.len()
                );
                // Persist progress every few tracks: a kill never loses much.
                if analyzed % 4 == 0 {
                    save(&db_path, &db);
                }
            }
            Err(error) => {
                failed += 1;
                eprintln!("[{}/{}] FAIL {key}: {error}", index + 1, files.len());
            }
        }
    }

    let before = db.tracks.len();
    db.tracks.retain(|key, _| seen.contains(key));
    let pruned = before - db.tracks.len();
    if dirty || pruned > 0 {
        save(&db_path, &db);
    }
    let elapsed = started.elapsed().map(|d| d.as_secs()).unwrap_or(0);
    println!(
        "done: {} files, {} analysed, {} unchanged, {} failed, {} pruned, {} tracked, {}s",
        files.len(),
        analyzed,
        skipped,
        failed,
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
