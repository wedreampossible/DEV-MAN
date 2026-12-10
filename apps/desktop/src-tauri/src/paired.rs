use crate::{projects::caller_allowed, sessions::{project_folder, tools_dir}};
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    io::Write,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::{Mutex, OnceLock},
};

const PROMPT_BYTES: usize = 24_000;
const REPLY_BYTES: usize = 65_536;

#[derive(Clone, Copy, Debug, Deserialize, Eq, Hash, PartialEq)]
#[serde(rename_all = "snake_case")]
enum Provider { Gemini, Codex }

impl Provider {
    fn key(self) -> &'static str {
        match self { Self::Gemini => "gemini", Self::Codex => "codex" }
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action { Open, OpenShared, SharingStatus, OpenSharedContext, LoadSharedContext, FocusBrowser, PasteBrowser, Run, Reset, ReadClipboard, WriteClipboard }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Request {
    provider: Provider,
    action: Action,
    prompt: Option<String>,
    expected_workspace: Option<PathBuf>,
}

#[derive(Default, Deserialize)]
struct HelperResult {
    message: Option<String>,
    error: Option<String>,
    session_id: Option<String>,
    reply: Option<String>,
    pasted: Option<bool>,
    sharing: Option<bool>,
}

#[derive(Default, Serialize)]
pub struct Response {
    message: String,
    reply: Option<String>,
    workspace: PathBuf,
    pasted: bool,
    sharing: bool,
}

type SessionKey = (Provider, PathBuf);
#[derive(Default)]
struct Conversation { session_id: Option<String>, busy: bool }
fn conversations() -> &'static Mutex<HashMap<SessionKey, Conversation>> {
    static SESSIONS: OnceLock<Mutex<HashMap<SessionKey, Conversation>>> = OnceLock::new();
    SESSIONS.get_or_init(Mutex::default)
}

fn helper(script: &str) -> Result<Command, String> {
    let mut cmd = Command::new("/usr/bin/python3");
    cmd.arg("-I").arg(tools_dir()?.join(script));
    Ok(cmd)
}

fn execute(mut cmd: Command, input: &[u8]) -> Result<HelperResult, String> {
    let mut child = cmd.stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
        .spawn().map_err(|_| "Could not start the DEV-MAN session helper.")?;
    let wrote = child.stdin.take().ok_or("The helper has no input stream.")?.write_all(input);
    let output = child.wait_with_output().map_err(|_| "The session helper stopped unexpectedly.")?;
    let report: HelperResult = serde_json::from_slice(&output.stdout)
        .map_err(|_| "The session helper did not return a result. Check that the application is installed correctly.")?;
    if let Some(error) = report.error { return Err(error); }
    if !output.status.success() { return Err(report.message.unwrap_or_else(|| "The session helper could not complete the action.".into())); }
    wrote.map_err(|_| "The session helper could not read the complete input.")?;
    Ok(report)
}

fn input(value: Option<&str>, limit: usize) -> Result<&str, String> {
    let text = value.ok_or("Enter a message first.")?;
    if text.trim().is_empty() || text.len() > limit || text.contains('\0') {
        return Err(format!("Use a message between 1 and {limit} UTF-8 bytes."));
    }
    Ok(text)
}

fn run_cli(key: &SessionKey, prompt: &str) -> Result<(String, String), String> {
    let mut cmd = helper("paired_cli.py")?;
    cmd.arg("--workspace").arg(&key.1);
    let previous = {
        let mut sessions = conversations().lock().map_err(|_| "Session state unavailable.")?;
        let entry = sessions.entry(key.clone()).or_default();
        if entry.busy { return Err("A reply is already in progress for this project.".into()); }
        entry.busy = true;
        entry.session_id.clone()
    };
    let payload = serde_json::json!({"provider": key.0.key(), "prompt": prompt, "session_id": previous});
    let result = execute(cmd, payload.to_string().as_bytes());
    let mut sessions = conversations().lock().map_err(|_| "Session state unavailable.")?;
    let entry = sessions.entry(key.clone()).or_default();
    entry.busy = false;
    let result = result?;
    let reply = result.reply.filter(|r| !r.trim().is_empty() && r.len() <= REPLY_BYTES)
        .ok_or("The coding assistant did not return a completed reply within the size limit.")?;
    let session = result.session_id.filter(|id| !id.is_empty() && id.len() <= 128)
        .ok_or("The coding assistant did not confirm the conversation.")?;
    entry.session_id = Some(session);
    Ok((reply, result.message.unwrap_or_else(|| "Coding reply ready.".into())))
}

fn act(request: Request) -> Result<Response, String> {
    let current = project_folder()?;
    let workspace = current.canonicalize().map_err(|_| "Choose an available project folder.")?;
    if request.expected_workspace.as_deref().is_some_and(|p| p != current && p != workspace) {
        return Err("The coding folder changed. Check the selected project before continuing.".into());
    }
    let key = (request.provider, workspace.clone());
    let mut response = Response { workspace, ..Default::default() };
    match request.action {
        Action::Run => {
            if response.workspace == Path::new("/") || std::env::var_os("HOME").is_some_and(|h| Path::new(&h) == response.workspace) {
                return Err("Choose a specific project folder for the coding session.".into());
            }
            let (reply, status) = run_cli(&key, input(request.prompt.as_deref(), PROMPT_BYTES)?)?;
            response.reply = Some(reply);
            response.message = status;
        }
        Action::Reset => {
            let mut sessions = conversations().lock().map_err(|_| "Session state unavailable.")?;
            if sessions.get(&key).is_some_and(|c| c.busy) { return Err("Wait for the current reply before starting a new conversation.".into()); }
            sessions.remove(&key);
            response.message = "The next prompt starts a fresh coding conversation in this folder.".into();
        }
        Action::ReadClipboard | Action::WriteClipboard => {
            let write = matches!(request.action, Action::WriteClipboard);
            let mut cmd = helper("pair_clipboard.py")?;
            cmd.arg(if write { "write" } else { "read" });
            let content = if write { input(request.prompt.as_deref(), REPLY_BYTES)? } else { "" };
            response.reply = execute(cmd, content.as_bytes())?.reply;
            response.message = if write { "Reply copied." } else { "Clipboard read." }.into();
        }
        Action::SharingStatus | Action::OpenSharedContext | Action::LoadSharedContext => {
            let mut cmd = helper("share_bridge.py")?;
            let action = match request.action {
                Action::SharingStatus => "check",
                Action::OpenSharedContext => "open",
                _ => "context",
            };
            let provider = match key.0 { Provider::Gemini => "Gemini", Provider::Codex => "ChatGPT" };
            cmd.arg(action).arg("--project").arg(&key.1).arg("--provider").arg(provider);
            let receipt = execute(cmd, &[])?;
            response.message = receipt.message.unwrap_or_default();
            response.reply = receipt.reply;
            response.sharing = receipt.sharing.unwrap_or(false);
        }
        Action::Open | Action::OpenShared | Action::FocusBrowser | Action::PasteBrowser => {
            let (action, content) = match request.action {
                Action::Open => ("open", ""),
                Action::OpenShared => ("shared", ""),
                Action::PasteBrowser => ("paste", input(request.prompt.as_deref(), REPLY_BYTES)?),
                _ => ("focus", ""),
            };
            let mut cmd = helper("pair_windows.py")?;
            cmd.arg(action).arg(request.provider.key()).arg("--origin-pid").arg(std::process::id().to_string()).arg("--workspace").arg(&key.1);
            let result = execute(cmd, content.as_bytes())?;
            response.message = result.message.unwrap_or_default();
            response.pasted = result.pasted.unwrap_or(false);
        }
    }
    Ok(response)
}

#[tauri::command]
pub async fn paired_session(webview: tauri::Webview, request: Request) -> Result<Response, String> {
    let url = webview.url().map_err(|_| "Could not verify the DEV-MAN window.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err("Open the coding pair from the main DEV-MAN window.".into());
    }
    tauri::async_runtime::spawn_blocking(move || act(request)).await.map_err(|_| "The paired session stopped unexpectedly.")?
}
