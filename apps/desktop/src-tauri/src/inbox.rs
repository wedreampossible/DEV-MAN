// A user-opened, single-delivery draft inbox on the current Linux desktop.
use crate::projects::caller_allowed;
use serde::Deserialize;
use std::{
    fs, io::{ErrorKind, Read, Write},
    os::unix::{fs::{FileTypeExt, MetadataExt}, net::UnixListener},
    path::PathBuf, sync::Mutex, time::Duration,
};

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Action { Open, Poll, Close }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct InboxRequest { action: Action, lease: String }

struct Inbox { listener: UnixListener, path: PathBuf, lease: String }

impl Drop for Inbox {
    fn drop(&mut self) { let _ = fs::remove_file(&self.path); }
}

#[derive(Default)]
pub struct DraftInbox(Mutex<Option<Inbox>>);

fn open(lease: String) -> Result<Inbox, String> {
    let uid = fs::metadata("/proc/self").map_err(|_| "Cannot identify this desktop user.")?.uid();
    let dir = PathBuf::from(format!("/run/user/{uid}"));
    let meta = dir.symlink_metadata().map_err(|_| "Private desktop runtime directory unavailable.")?;
    if !meta.is_dir() || meta.uid() != uid || meta.mode() & 0o077 != 0 {
        return Err("The desktop runtime directory must be private.".into());
    }
    let path = dir.join(format!("devman-draft-{}.sock", std::process::id()));
    if let Ok(previous) = path.symlink_metadata() {
        if previous.uid() != uid || !previous.file_type().is_socket() { return Err("Draft inbox address unavailable.".into()); }
        fs::remove_file(&path).map_err(|_| "Cannot clear the previous draft inbox.")?;
    }
    let listener = UnixListener::bind(&path).map_err(|_| "Cannot open draft inbox.")?;
    listener.set_nonblocking(true).map_err(|_| "Cannot configure draft inbox.")?;
    Ok(Inbox { listener, path, lease })
}

impl DraftInbox {
    fn handle(&self, req: InboxRequest) -> Result<Option<String>, String> {
        if req.lease.len() != 32 || !req.lease.bytes().all(|b| b.is_ascii_hexdigit()) { return Err("Invalid draft session.".into()); }
        let mut state = self.0.lock().map_err(|_| "Draft inbox unavailable.")?;
        if matches!(req.action, Action::Open) {
            state.take();
            *state = Some(open(req.lease)?);
            return Ok(None);
        }
        let Some(inbox) = state.as_ref().filter(|i| i.lease == req.lease) else { return Ok(None) };
        if matches!(req.action, Action::Close) { state.take(); return Ok(None); }
        let mut peer = match inbox.listener.accept() {
            Ok((stream, _)) => stream,
            Err(e) if e.kind() == ErrorKind::WouldBlock => return Ok(None),
            Err(_) => return Err("Cannot receive the draft.".into()),
        };
        peer.set_read_timeout(Some(Duration::from_millis(200))).map_err(|_| "Cannot read the draft.")?;
        let mut text = String::new();
        let received = (&mut peer).take(32_001).read_to_string(&mut text);
        let text = text.trim();
        if received.is_err() || text.is_empty() || text.encode_utf16().count() > 8000
            || text.chars().any(|c| c.is_control() && !matches!(c, '\n'|'\t'|'\r')) {
            let _ = peer.write_all(b"INVALID\n");
            return Ok(None);
        }
        let result = text.to_owned();
        state.take();
        let _ = peer.write_all(b"OK\n");
        Ok(Some(result))
    }
}

#[tauri::command]
pub async fn provider_brief_inbox(webview: tauri::Webview, state: tauri::State<'_, DraftInbox>, request: InboxRequest) -> Result<Option<String>, String> {
    let url = webview.url().map_err(|_| "Cannot verify the DEV-MAN window.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) { return Err("Open the draft inbox in DEV-MAN.".into()); }
    state.handle(request)
}
