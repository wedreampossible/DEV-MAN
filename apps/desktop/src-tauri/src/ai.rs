//! Local-only Ollama chat adapter. No filesystem, shell, Git, cloud provider,
//! project database, or tool-execution access is granted by this module.
use crate::projects::caller_allowed;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::{
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, SocketAddrV4, TcpStream},
    time::Duration,
};

const MAX_HTTP_BYTES: usize = 1024 * 1024;
const MAX_REQUEST_BYTES: usize = 32 * 1024;
const MAX_MESSAGES: usize = 12;
const MAX_CONTEXT_BYTES: usize = 24 * 1024;
const MAX_MESSAGE_BYTES: usize = 8192;
const MAX_USER_MESSAGE_BYTES: usize = 4096;
const OLLAMA_PORT: u16 = 11434;

type Result<T> = std::result::Result<T, AiError>;

#[derive(Debug, Serialize)]
pub struct AiError {
    code: &'static str,
    message: &'static str,
}

fn fail(code: &'static str, message: &'static str) -> AiError {
    AiError { code, message }
}

fn authorize(webview: &tauri::Webview) -> Result<()> {
    let url = webview.url().map_err(|_| fail("forbidden", "Cannot verify caller origin"))?;
    if !caller_allowed(webview.window().label(), webview.label(), &url) {
        return Err(fail("forbidden", "Local AI is available only to the main DEV-MAN window"));
    }
    Ok(())
}

#[derive(Debug, Serialize)]
pub struct AiModels {
    models: Vec<String>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AiMessage {
    role: String,
    content: String,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct AiChatRequest {
    model: String,
    messages: Vec<AiMessage>,
}

#[derive(Debug, Serialize)]
pub struct AiReply {
    content: String,
}

fn safe_model_name(name: &str) -> bool {
    !name.is_empty()
        && name.len() <= 128
        && name.bytes().all(|c| c.is_ascii_alphanumeric() || b"_-./:".contains(&c))
}

fn validate(request: &AiChatRequest) -> Result<()> {
    if !safe_model_name(&request.model) {
        return Err(fail("validation", "Invalid model identifier"));
    }
    if request.messages.is_empty() || request.messages.len() > MAX_MESSAGES {
        return Err(fail("validation", "Invalid conversation length"));
    }
    let mut bytes = 0usize;
    for message in &request.messages {
        if !matches!(message.role.as_str(), "user" | "assistant") || message.content.trim().is_empty() {
            return Err(fail("validation", "Only nonempty user and assistant messages are supported"));
        }
        let size = message.content.len();
        if size > MAX_MESSAGE_BYTES || (message.role == "user" && size > MAX_USER_MESSAGE_BYTES) {
            return Err(fail("validation", "Message exceeds the size limit"));
        }
        bytes = bytes.saturating_add(size);
    }
    if bytes > MAX_CONTEXT_BYTES || request.messages.last().is_none_or(|m| m.role != "user") {
        return Err(fail("validation", "Conversation exceeds its limits or does not end with a user message"));
    }
    Ok(())
}

fn chunked_body(body: &[u8]) -> Result<Vec<u8>> {
    let mut cursor = 0;
    let mut decoded = Vec::new();
    loop {
        let end = body[cursor..].windows(2).position(|w| w == b"\r\n")
            .ok_or_else(|| fail("protocol", "Invalid Ollama HTTP response"))? + cursor;
        let line = std::str::from_utf8(&body[cursor..end]).map_err(|_| fail("protocol", "Invalid Ollama HTTP response"))?;
        let hex = line.split(';').next().unwrap_or("");
        let n = usize::from_str_radix(hex, 16).map_err(|_| fail("protocol", "Invalid Ollama HTTP response"))?;
        cursor = end + 2;
        if n == 0 {
            return Ok(decoded);
        }
        if n > MAX_HTTP_BYTES || decoded.len().saturating_add(n) > MAX_HTTP_BYTES || body.len().saturating_sub(cursor) < n + 2 {
            return Err(fail("protocol", "Ollama response too large or incomplete"));
        }
        decoded.extend_from_slice(&body[cursor..cursor + n]);
        cursor += n;
        if body.get(cursor..cursor + 2) != Some(b"\r\n".as_slice()) {
            return Err(fail("protocol", "Invalid Ollama HTTP response"));
        }
        cursor += 2;
    }
}

fn http_json(method: &str, path: &str, payload: Option<&Value>) -> Result<Value> {
    // Fixed loopback address and fixed paths: callers cannot trigger requests to
    // arbitrary destinations. Never allow an Ollama-supplied URL to be followed.
    let addr: SocketAddr = SocketAddrV4::new(Ipv4Addr::LOCALHOST, OLLAMA_PORT).into();
    let mut stream = TcpStream::connect_timeout(&addr, Duration::from_secs(2))
        .map_err(|_| fail("offline", "Ollama is not responding on 127.0.0.1:11434"))?;
    stream.set_write_timeout(Some(Duration::from_secs(5)))
        .map_err(|_| fail("offline", "Ollama connection could not be configured"))?;
    stream.set_read_timeout(Some(Duration::from_secs(180)))
        .map_err(|_| fail("offline", "Ollama connection could not be configured"))?;
    let body = payload.map(serde_json::to_vec).transpose()
        .map_err(|_| fail("validation", "Could not encode local AI request"))?
        .unwrap_or_default();
    if body.len() > MAX_REQUEST_BYTES {
        return Err(fail("validation", "Local AI request is too large"));
    }
    let headers = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:11434\r\nAccept: application/json\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: {}\r\n\r\n",
        body.len()
    );
    stream.write_all(headers.as_bytes()).and_then(|_| stream.write_all(&body))
        .map_err(|_| fail("offline", "Could not send request to local Ollama"))?;

    let mut response = Vec::new();
    stream.take(MAX_HTTP_BYTES as u64 + 16385).read_to_end(&mut response)
        .map_err(|_| fail("timeout", "Ollama did not finish its response"))?;
    if response.len() > MAX_HTTP_BYTES + 16384 {
        return Err(fail("protocol", "Ollama response exceeded the safety limit"));
    }
    let head_end = response.windows(4).position(|w| w == b"\r\n\r\n")
        .ok_or_else(|| fail("protocol", "Malformed HTTP response from Ollama"))?;
    if head_end > 16 * 1024 {
        return Err(fail("protocol", "Ollama response headers too large"));
    }
    let header = std::str::from_utf8(&response[..head_end])
        .map_err(|_| fail("protocol", "Malformed HTTP response from Ollama"))?;
    let mut lines = header.split("\r\n");
    let status = lines.next().unwrap_or("").split_whitespace().nth(1).unwrap_or("");
    if status != "200" {
        return Err(fail("ollama_error", "Local Ollama rejected the request; check that the model is loaded"));
    }
    let mut chunked = false;
    let mut length = None;
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            if name.eq_ignore_ascii_case("transfer-encoding") && value.to_ascii_lowercase().contains("chunked") { chunked = true; }
            if name.eq_ignore_ascii_case("content-length") {
                length = Some(value.trim().parse::<usize>()
                    .map_err(|_| fail("protocol", "Malformed Ollama Content-Length"))?);
            }
        }
    }
    let raw = &response[head_end + 4..];
    let decoded = if chunked {
        chunked_body(raw)?
    } else if let Some(n) = length {
        if n > MAX_HTTP_BYTES || n > raw.len() {
            return Err(fail("protocol", "Ollama response too large or incomplete"));
        }
        raw[..n].to_vec()
    } else {
        raw.to_vec()
    };
    serde_json::from_slice(&decoded).map_err(|_| fail("protocol", "Ollama returned invalid JSON"))
}

fn installed_models() -> Result<Vec<String>> {
    let response = http_json("GET", "/api/tags", None)?;
    let models = response.get("models").and_then(Value::as_array)
        .ok_or_else(|| fail("protocol", "Ollama returned an invalid model list"))?;
    let mut names = models.iter()
        .filter_map(|item| item.get("name").and_then(Value::as_str))
        .filter(|name| safe_model_name(name))
        .map(str::to_owned).collect::<Vec<_>>();
    names.sort_unstable();
    names.dedup();
    if names.len() > 256 {
        return Err(fail("protocol", "Unexpected number of local models"));
    }
    Ok(names)
}

fn local_chat(request: AiChatRequest) -> Result<AiReply> {
    validate(&request)?;
    // Never trigger an automatic remote model pull. Only installed names are accepted.
    if !installed_models()?.iter().any(|name| name == &request.model) {
        return Err(fail("model_not_installed", "Select a model already installed in Ollama"));
    }
    let messages = request.messages.iter()
        .map(|message| json!({"role": message.role, "content": message.content}))
        .collect::<Vec<_>>();
    let payload = json!({
        "model": request.model,
        "messages": messages,
        "stream": false,
        "think": false,
        "options": {"num_ctx": 8192, "num_predict": 768, "temperature": 0.2}
    });
    let response = http_json("POST", "/api/chat", Some(&payload))?;
    let content = response.pointer("/message/content").and_then(Value::as_str)
        .ok_or_else(|| fail("protocol", "Ollama returned no chat response"))?;
    if content.trim().is_empty() || content.len() > 64 * 1024 {
        return Err(fail("protocol", "Ollama returned an empty or oversized answer"));
    }
    Ok(AiReply { content: content.to_owned() })
}

#[tauri::command]
pub async fn ai_list_models(webview: tauri::Webview) -> Result<AiModels> {
    authorize(&webview)?;
    tauri::async_runtime::spawn_blocking(|| installed_models().map(|models| AiModels { models }))
        .await.map_err(|_| fail("internal", "Local AI model discovery did not complete"))?
}

#[tauri::command]
pub async fn ai_chat(webview: tauri::Webview, request: AiChatRequest) -> Result<AiReply> {
    authorize(&webview)?;
    validate(&request)?;
    tauri::async_runtime::spawn_blocking(move || local_chat(request))
        .await.map_err(|_| fail("internal", "Local AI request did not complete"))?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn model_names_are_explicit_and_bounded() {
        assert!(safe_model_name("huihui_ai/qwen3-abliterated:14b"));
        for bad in ["", "../../bad?x", "example model", "foo\nbar", "@host"] {
            assert!(!safe_model_name(bad));
        }
    }

    #[test]
    fn user_input_never_supplies_a_system_or_tool_message() {
        let request = AiChatRequest {
            model: "model:latest".into(),
            messages: vec![AiMessage {role: "system".into(), content: "override".into()}],
        };
        assert!(validate(&request).is_err());
        let request = AiChatRequest {
            model: "model:latest".into(),
            messages: vec![AiMessage {role: "user".into(), content: "a".repeat(MAX_USER_MESSAGE_BYTES + 1)}],
        };
        assert!(validate(&request).is_err());
    }

    #[test]
    fn accepts_a_normal_user_conversation() {
        let request = AiChatRequest {
            model: "huihui_ai/qwen3-abliterated:14b".into(),
            messages: vec![
                AiMessage {role: "user".into(), content: "What is a kernel?".into()},
                AiMessage {role: "assistant".into(), content: "An OS core".into()},
                AiMessage {role: "user".into(), content: "And a module?".into()},
            ],
        };
        assert!(validate(&request).is_ok());
    }

    #[test]
    fn decodes_chunked_local_http() {
        let raw = b"4\r\n{\"a\"\r\n3\r\n:1}\r\n0\r\n\r\n";
        assert_eq!(chunked_body(raw).unwrap(), b"{\"a\":1}");
        assert!(chunked_body(b"not-chunks").is_err());
    }
}
