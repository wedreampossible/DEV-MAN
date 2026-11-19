mod builder;
mod devtools;
mod projects;
mod system;

use tauri::{
    WebviewUrl,
    WebviewWindowBuilder,
    webview::NewWindowResponse,
};

fn main() {
    tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![
            projects::create_project,
            projects::list_projects,
            projects::get_project,
            devtools::get_system_info,
            devtools::scan_tools,
            devtools::preview_install_plan,
            builder::builder_list_templates,
            builder::builder_list_inventory,
            builder::builder_list_plans,
            builder::builder_get_plan,
            builder::builder_create_item,
            builder::builder_update_item,
            builder::builder_create_plan,
            builder::builder_set_task,
            builder::builder_set_decision,
            system::get_system_discovery
        ])
        .setup(|app| {
            use tauri::Manager;
            app.manage(projects::ProjectState::open());
            app.manage(builder::BuilderState::open());
            WebviewWindowBuilder::new(
                app,
                projects::MAIN_LABEL,
                WebviewUrl::App("index.html".into()),
            )
            .title("DEV-MAN v0.1.0")
            .inner_size(1350.0, 900.0)
            .min_inner_size(800.0, 600.0)
            .on_navigation(projects::is_main_document)
            .on_new_window(|_, _| NewWindowResponse::Deny)
            .build()?;

            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("DEV-MAN desktop failed");
}
