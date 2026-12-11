use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize};
use std::{env, path::{Path, PathBuf}, process::Command, sync::{Mutex, OnceLock}};

#[derive(Deserialize)]
struct Provider { id: String, name: String, chat: String, client: Option<String>, setup: Option<String> }

fn providers() -> &'static [Provider] {
    static CATALOG: OnceLock<Vec<Provider>> = OnceLock::new();
    CATALOG.get_or_init(|| serde_json::from_str(include_str!("../../src/providerCatalog.json")).expect("invalid built-in provider catalog"))
}

#[derive(Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action { Chat, Client, Setup, Inspect, Install, Workspace, ChooseWorkspace }

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SessionRequest { provider: String, action: Option<Action> }

#[derive(Default, Deserialize, Serialize)]
pub struct Opened {
    message: String,
    connector_argument: Option<PathBuf>,
    coding_connector: Option<PathBuf>,
    workspace: Option<PathBuf>,
    installed: Option<bool>,
    supported: Option<bool>,
    cli_installed: Option<bool>,
    cli_path: Option<PathBuf>,
}

fn local_executable(home: &Path, name: &str) -> Option<PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    [home.join(".local/bin"), home.join(".grok/bin"), PathBuf::from("/usr/local/bin"), PathBuf::from("/usr/bin")]
        .into_iter().map(|dir| dir.join(name))
        .find(|path| path.metadata().is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0))
}

pub(super) fn tools_dir() -> Result<PathBuf, String> {
    let exe = env::current_exe().map_err(|_| "Cannot locate DEV-MAN.")?;
    let base = exe.parent().ok_or("Cannot locate application directory.")?;
    [base.join("tools/ai-workspace"), base.join("../../tools/ai-workspace")]
        .into_iter().find_map(|path| path.canonicalize().ok().filter(|dir| dir.join("server.mjs").is_file()))
        .ok_or_else(|| "The DEV-MAN provider tools are missing.".into())
}

pub(super) fn project_folder() -> Result<PathBuf, String> {
    let selected = PROJECT_FOLDER.lock().map_err(|_| "Workspace selection unavailable.")?.clone();
    let workspace = match selected.or_else(|| env::var_os("DEVMAN_WORKSPACE").map(PathBuf::from)) {
        Some(path) => path,
        None => env::current_dir().map_err(|_| "Cannot find the workspace folder.")?,
    };
    if !workspace.is_absolute() || !workspace.is_dir() { return Err("Choose an existing workspace folder.".into()); }
    Ok(workspace)
}
static PROJECT_FOLDER: Mutex<Option<PathBuf>> = Mutex::new(None);

fn choose_folder() -> Result<Opened, String> {
    let current = project_folder().or_else(|_| env::current_dir().map_err(|_| "Cannot find the workspace folder."))?;
    let output = if Path::new("/usr/bin/kdialog").is_file() {
        Command::new("/usr/bin/kdialog").args(["--title","Choose your coding project folder","--getexistingdirectory"]).arg(&current).output()
    } else {
        Command::new("/usr/bin/zenity").args(["--file-selection","--directory","--title=Choose your coding project folder"]).current_dir(&current).output()
    }.map_err(|_| "Install a desktop folder chooser (KDialog or Zenity), or pass --workspace to the launcher.")?;
    if output.status.code() == Some(1) { return Ok(Opened { workspace:Some(current), ..Default::default() }); }
    if !output.status.success() { return Err("Could not open the project folder chooser.".into()); }
    let selected = String::from_utf8(output.stdout).map_err(|_| "Choose a UTF-8 folder name.")?;
    let selected = PathBuf::from(selected.trim_end_matches(['\n','\r']));
    let selected = selected.canonicalize().map_err(|_| "Selected folder is unavailable.")?;
    if !selected.is_dir() { return Err("Select a project directory.".into()); }
    *PROJECT_FOLDER.lock().map_err(|_| "Workspace selection unavailable.")? = Some(selected.clone());
    Ok(Opened { message:"Future coding sessions will use this folder.".into(), workspace:Some(selected), ..Default::default() })
}

fn lumo_package(install: bool) -> Result<Opened, String> {
    let output = Command::new("/usr/bin/python3").arg("-I").arg(tools_dir()?.join("lumo_package.py"))
        .arg(if install { "install" } else { "status" }).output().map_err(|_| "Cannot check the Lumo package.")?;
    let report = serde_json::from_slice::<Opened>(&output.stdout).map_err(|_| "Lumo package check failed. Try again from Development Tools.")?;
    if output.status.success() { Ok(report) } else { Err(report.message) }
}

fn open_url(url: &str) -> Result<(), String> {
    let status = Command::new("/usr/bin/gio").args(["open", url]).status().map_err(|_| "Could not start the system browser.")?;
    if status.success() { Ok(()) } else { Err("Set a default web browser and try again.".into()) }
}

fn launch(request: SessionRequest) -> Result<Opened, String> {
    let api = request.provider == "openai_api";
    let entry = providers().iter().find(|item| item.id == if api { "codex" } else { &request.provider })
        .ok_or("Unknown AI provider.")?;
    let action = request.action.unwrap_or(if api || request.provider == "codex" { Action::Client } else { Action::Chat });
    match action {
        Action::Inspect | Action::Install if entry.id == "lumo" && !api => return lumo_package(matches!(action, Action::Install)),
        Action::Inspect | Action::Install => return Err("This package action is only available for Lumo Desktop.".into()),
        Action::Workspace => {
            let tools = tools_dir()?;
            return Ok(Opened { workspace: Some(project_folder()?), connector_argument: Some(tools.join("server.mjs")), coding_connector: Some(tools.join("coding-server.mjs")), ..Default::default() });
        }
        Action::ChooseWorkspace => return choose_folder(),
        _ => {}
    }
    if !matches!(action, Action::Client) {
        if api { return Err("The API session opens in a terminal.".into()); }
        let url = match action { Action::Chat => &entry.chat, _ => entry.setup.as_ref().ok_or("No separate client setup for this provider.")? };
        open_url(url)?;
        return Ok(Opened { message: format!("Opened {} in your browser.", entry.name), ..Default::default() });
    }
    let home = PathBuf::from(env::var_os("HOME").ok_or("Home directory unavailable.")?);
    if entry.id == "lumo" {
        let tools = tools_dir()?;
        let packaged = Path::new("/usr/bin/lumo-desktop");
        if packaged.is_file() && Path::new("/usr/share/applications/lumo.desktop").is_file() {
            let mut child = Command::new(packaged).spawn().map_err(|_| "Could not open Lumo Desktop.")?;
            std::thread::spawn(move || { let _ = child.wait(); });
        } else {
            let desktop = [home.join(".local/share/applications/lumo.desktop"), PathBuf::from("/usr/share/applications/lumo.desktop")]
                .into_iter().find(|p| p.is_file()).ok_or("Install Lumo Desktop, or choose Open chat for the web version.")?;
            let status = Command::new("/usr/bin/gio").arg("launch").arg(desktop).status().map_err(|_| "Could not open Lumo Desktop.")?;
            if !status.success() { return Err("Lumo Desktop could not open.".into()); }
        }
        return Ok(Opened { message: "Opened Lumo Desktop.".into(), connector_argument: Some(tools.join("server.mjs")), coding_connector: Some(tools.join("coding-server.mjs")), workspace: Some(project_folder()?), ..Default::default() });
    }
    let name = match request.provider.as_str() {
        "lumo_code" => "lumo", "codex" => "codex", "openai_api" => "node", "gemini" => "agy", "grok" => "grok",
        "claude" => "claude", "github" => "copilot", "mistral" => "vibe", "kimi" => "kimi",
        "qwen" => "qwen", "meta" => "muse", _ => return Err("Use Code in chat for this provider.".into())
    };
    let label = if api { "OpenAI API chat" } else { entry.client.as_deref().unwrap_or(&entry.name) };
    let binary = local_executable(&home, name).ok_or_else(|| format!("Install {label} using Client setup, then reopen it."))?;
    let workspace = project_folder()?;
    let mut terminal = if Path::new("/usr/bin/konsole").is_file() {
        let mut cmd = Command::new("/usr/bin/konsole"); cmd.arg("--workdir").arg(&workspace); cmd
    } else { Command::new("/usr/bin/x-terminal-emulator") };
    terminal.current_dir(&workspace).arg("-e").arg(binary);
    if api { terminal.arg(tools_dir()?.join("api-chat.mjs")); }
    if name == "codex" { terminal.arg("-C").arg(&workspace); }
    if name == "agy" && env::var("DEVMAN_GEMINI_MODE").as_deref() == Ok("accept-edits") {
        terminal.args(["--mode", "accept-edits"]);
    }
    let mut child = terminal.spawn().map_err(|_| "Install Konsole or configure x-terminal-emulator to open a project session.")?;
    std::thread::spawn(move || { let _ = child.wait(); });
    Ok(Opened { message: format!("Opened {label} in {}.", workspace.display()), workspace: Some(workspace), ..Default::default() })
}

#[tauri::command]
pub async fn open_provider_session(webview: tauri::Webview, request: SessionRequest) -> Result<Opened, String> {
    let url = webview.url().map_err(|_| "Could not verify the DEV-MAN window.")?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err("Open a provider session from the main DEV-MAN window.".into());
    }
    tauri::async_runtime::spawn_blocking(move || launch(request)).await.map_err(|_| "Session launcher stopped.")?
}
