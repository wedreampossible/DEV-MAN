fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&[
            "create_project", "list_projects", "get_project",
            "get_system_info", "scan_tools", "preview_install_plan",
            "builder_list_templates", "builder_list_inventory",
            "builder_list_plans", "builder_get_plan",
            "builder_create_item", "builder_update_item",
            "builder_create_plan", "builder_set_task",
            "builder_set_decision",
            "get_system_discovery",
        ]),
    )).expect("build desktop permissions");
}
