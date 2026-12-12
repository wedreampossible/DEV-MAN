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
            "builder_get_parts", "builder_set_part", "builder_finish_build", "builder_list_restock", "builder_receive_part",
            "get_system_discovery",
            "ai_list_models", "ai_chat", "ai_source_excerpt", "npu_latest_profile",
            "open_provider_session", "paired_session", "drive_backup", "sync_hub", "provider_brief_inbox", "rf_lab",
        ]),
    )).expect("build desktop permissions");
}
