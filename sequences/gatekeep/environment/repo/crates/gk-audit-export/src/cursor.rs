//! Destination cursors: the last id a destination acknowledged, one small file per destination in
//! the state directory (`<state>/<name>.cursor`), replaced atomically (written beside, then
//! renamed). The export's database role may only read the audit schema, so its progress lives on
//! the export's own disk; losing the directory means re-shipping from each destination's `start`
//! (receivers deduplicate on `id`).
//!
//! Besides the cursors, each pass writes `<state>/status.json`: every destination's cursor, its
//! failures and last error, for monitoring to read.
use std::io::Write;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone)]
pub struct Store {
    dir: PathBuf,
}

impl Store {
    pub fn open(dir: &Path) -> Result<Store, String> {
        std::fs::create_dir_all(dir).map_err(|e| format!("{}: {}", dir.display(), e))?;
        Ok(Store { dir: dir.to_path_buf() })
    }

    pub fn dir(&self) -> &Path {
        &self.dir
    }

    fn path(&self, name: &str) -> PathBuf {
        self.dir.join(format!("{}.cursor", name))
    }

    /// The destination's cursor, if it has one.
    pub fn get(&self, name: &str) -> Result<Option<i64>, String> {
        let p = self.path(name);
        match std::fs::read_to_string(&p) {
            Ok(text) => text.trim().parse::<i64>().map(Some).map_err(|_| format!("{}: not a cursor ({:?})", p.display(), text.trim())),
            Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(e) => Err(format!("{}: {}", p.display(), e)),
        }
    }

    pub fn set(&self, name: &str, id: i64) -> Result<(), String> {
        write_atomically(&self.path(name), format!("{}\n", id).as_bytes())
    }

    pub fn write_status(&self, status: &serde_json::Value) -> Result<(), String> {
        let text = serde_json::to_string_pretty(status).unwrap_or_default();
        write_atomically(&self.dir.join("status.json"), text.as_bytes())
    }
}

pub fn write_atomically(path: &Path, bytes: &[u8]) -> Result<(), String> {
    let name = path.file_name().map(|n| n.to_string_lossy().into_owned()).unwrap_or_default();
    let partial = path.with_file_name(format!(".{}.partial", name));
    let result = (|| {
        let mut f = std::fs::File::create(&partial)?;
        f.write_all(bytes)?;
        f.sync_all()?;
        std::fs::rename(&partial, path)
    })();
    result.map_err(|e| {
        let _ = std::fs::remove_file(&partial);
        format!("{}: {}", path.display(), e)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cursors_survive_a_reopen() {
        let dir = std::env::temp_dir().join(format!("gk-audit-export-cursor-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let s = Store::open(&dir).unwrap();
        assert_eq!(s.get("t-acme").unwrap(), None);
        s.set("t-acme", 41).unwrap();
        s.set("t-acme", 42).unwrap();
        let s = Store::open(&dir).unwrap();
        assert_eq!(s.get("t-acme").unwrap(), Some(42));
        std::fs::write(dir.join("bad.cursor"), "forty").unwrap();
        assert!(s.get("bad").unwrap_err().contains("not a cursor"));
        s.write_status(&serde_json::json!({"pass": 1})).unwrap();
        assert!(std::fs::read_to_string(dir.join("status.json")).unwrap().contains("\"pass\": 1"));
        assert!(!dir.join(".t-acme.cursor.partial").exists());
        let _ = std::fs::remove_dir_all(&dir);
    }
}
