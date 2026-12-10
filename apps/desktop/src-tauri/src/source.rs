//! Owner-initiated, read-only DEV-MAN source excerpts for local AI.
//! Only an exact allowlist under HOME/DEV-MAN is readable. No writes, shell,
//! Git commands, arbitrary paths, .git, credentials, or model-driven tools.
use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize};
use std::{env, fs, path::{Path, PathBuf}};

const MAX_FILE_BYTES: u64 = 128 * 1024;
const MAX_EXCERPT_BYTES: usize = 1_200;
const MAX_LINES: usize = 25;
const FILES: &[&str] = &[
    "README.md",
    "apps/desktop/src/App.svelte",
    "apps/desktop/src/AICollaboration.svelte",
    "apps/desktop/src/aiWorkspaceContext.ts",
    "apps/desktop/src/ProjectBuilder.svelte",
    "apps/desktop/src/Projects.svelte",
    "apps/desktop/src-tauri/src/main.rs",
    "apps/desktop/src-tauri/src/ai.rs",
    "apps/desktop/src-tauri/src/projects.rs",
    "crates/devman-core/src/lib.rs",
];

#[derive(Debug, Serialize)]
pub struct SourceError {
    code: &'static str,
    message: &'static str,
}
type Result<T> = std::result::Result<T, SourceError>;
fn fail(code: &'static str, message: &'static str) -> SourceError { SourceError {code, message} }

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExcerptRequest {
    path: String,
    start_line: u32,
}
#[derive(Debug, Serialize)]
pub struct SourceExcerpt {
    path: String,
    start_line: u32,
    end_line: u32,
    total_lines: usize,
    excerpt: String,
    truncated: bool,
}

fn allowed(path: &str) -> bool { FILES.contains(&path) }

fn safe_file_path(root: &Path, relative: &str) -> Result<PathBuf> {
    // Exact allowlist enforces a narrow source-only scope; no caller supplied
    // directory, path traversal, or hidden file is ever accepted.
    if !allowed(relative) { return Err(fail("not_allowed", "Select a listed DEV-MAN source file")); }
    let base_meta = fs::symlink_metadata(root).map_err(|_| fail("unavailable", "Source checkout is unavailable"))?;
    if !base_meta.is_dir() || base_meta.file_type().is_symlink() {
        return Err(fail("unsafe_path", "DEV-MAN source root is not a normal directory"));
    }
    let mut path = root.to_path_buf();
    let parts: Vec<_> = relative.split('/').collect();
    for (index, part) in parts.iter().enumerate() {
        // Also independently reject any malformed path if FILES changes later.
        if part.is_empty() || *part == "." || *part == ".." || part.starts_with('.') || part.contains('\\') {
            return Err(fail("unsafe_path", "Unsafe source path"));
        }
        path.push(part);
        let meta = fs::symlink_metadata(&path)
            .map_err(|_| fail("unavailable", "Selected source file is unavailable"))?;
        if meta.file_type().is_symlink() {
            return Err(fail("unsafe_path", "Symlinked source paths are not permitted"));
        }
        if index + 1 == parts.len() {
            if !meta.is_file() || meta.len() > MAX_FILE_BYTES {
                return Err(fail("unavailable", "Source must be a regular, bounded text file"));
            }
        } else if !meta.is_dir() {
            return Err(fail("unsafe_path", "Invalid source parent directory"));
        }
    }
    Ok(path)
}

fn make_excerpt(contents: &str, requested: u32) -> Result<(String, u32, usize, bool)> {
    if requested == 0 || requested > 10_000 { return Err(fail("validation", "Invalid source line number")); }
    if contents.as_bytes().contains(&0) { return Err(fail("unavailable", "Binary content is not supported")); }
    let lines: Vec<&str> = contents.lines().collect();
    let start = (requested - 1) as usize;
    if start >= lines.len() { return Err(fail("validation", "Start line is beyond the end of the source")); }
    let mut snippet = String::new();
    let mut count = 0;
    let mut cut_line = false;
    for (index, line) in lines.iter().enumerate().skip(start).take(MAX_LINES) {
        let prefix = format!("{} | ", index + 1);
        if snippet.len() + prefix.len() >= MAX_EXCERPT_BYTES { break; }
        snippet.push_str(&prefix);
        let available = MAX_EXCERPT_BYTES - snippet.len() - 1; // newline
        if line.len() <= available {
            snippet.push_str(line);
        } else {
            let mut len = available;
            while !line.is_char_boundary(len) { len -= 1; }
            snippet.push_str(&line[..len]);
            cut_line = true;
        }
        snippet.push('\n');
        count += 1;
        if cut_line { break; }
    }
    if count == 0 { return Err(fail("validation", "No excerpt could be prepared")); }
    let end = requested + count as u32 - 1;
    let truncated = cut_line || end as usize != lines.len();
    Ok((snippet, end, lines.len(), truncated))
}

fn read_source(request: ExcerptRequest) -> Result<SourceExcerpt> {
    if !allowed(&request.path) { return Err(fail("not_allowed", "Select a listed DEV-MAN source file")); }
    let home = env::var_os("HOME").ok_or_else(|| fail("unavailable", "HOME is unavailable"))?;
    let root = PathBuf::from(home).join("DEV-MAN");
    let path = safe_file_path(&root, &request.path)?;
    let content = fs::read_to_string(path).map_err(|_| fail("unavailable", "Could not read UTF-8 source"))?;
    if content.len() as u64 > MAX_FILE_BYTES { return Err(fail("unavailable", "Source exceeds the byte limit")); }
    let (excerpt, end_line, total_lines, truncated) = make_excerpt(&content, request.start_line)?;
    Ok(SourceExcerpt { path: request.path, start_line: request.start_line, end_line, total_lines, excerpt, truncated })
}

#[tauri::command]
pub async fn ai_source_excerpt(webview: tauri::Webview, request: ExcerptRequest) -> Result<SourceExcerpt> {
    let url = webview.url().map_err(|_| fail("forbidden", "Cannot verify caller origin"))?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err(fail("forbidden", "Only the main DEV-MAN window can preview source"));
    }
    // A source excerpt is never sent to Ollama in this command. The frontend
    // must display it and obtain the user's separate send action.
    tauri::async_runtime::spawn_blocking(move || read_source(request))
        .await.map_err(|_| fail("internal", "Source preview did not complete"))?
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn allowlist_rejects_paths_and_secrets() {
        for bad in ["", "../README.md", "/etc/passwd", ".env", "Cargo.lock", "apps/desktop/.env", "apps/desktop/src/../../.git/config"] {
            assert!(!allowed(bad));
        }
        assert!(allowed("apps/desktop/src/App.svelte"));
    }
    #[test]
    fn excerpt_is_bounded_and_labeled() {
        let data = "one\ntwo\nthree\n";
        let (result, end, total, truncated) = make_excerpt(data, 2).unwrap();
        assert_eq!(result, "2 | two\n3 | three\n");
        assert_eq!((end, total, truncated), (3, 3, false));
        assert!(make_excerpt(data, 4).is_err());
        assert!(make_excerpt(data, 0).is_err());
    }
    #[test]
    fn oversized_unicode_line_respects_limit() {
        let data = "λ".repeat(MAX_EXCERPT_BYTES);
        let (text, _, _, truncated) = make_excerpt(&data, 1).unwrap();
        assert!(text.len() <= MAX_EXCERPT_BYTES && truncated);
        assert!(std::str::from_utf8(text.as_bytes()).is_ok());
    }
}
