fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["create_project", "list_projects", "get_project"]),
    )).expect("build desktop permissions");
}
