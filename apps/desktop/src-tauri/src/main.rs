use tauri::{
    WebviewUrl,
    WebviewWindowBuilder,
    webview::NewWindowResponse,
};

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::App("index.html".into()),
            )
            .title("DEV-MAN v0.1.0")
            .inner_size(1350.0, 900.0)
            .min_inner_size(800.0, 600.0)
            .on_navigation(|url| {
                url.scheme() == "tauri"
                    && url.host_str() == Some("localhost")
            })
            .on_new_window(|_, _| NewWindowResponse::Deny)
            .build()?;

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("DEV-MAN desktop failed");
}
