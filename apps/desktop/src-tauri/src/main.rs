#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod native;
use native::{NativeService, Reply};
use serde_json::Value;
use tauri::{Manager, State};

#[tauri::command]
async fn initialize_local_profile(
    service: State<'_, NativeService>,
    password: String,
) -> Result<(), &'static str> {
    service.initialize(password).await
}

#[tauri::command]
async fn start_local_service(
    service: State<'_, NativeService>,
) -> Result<&'static str, &'static str> {
    service.start().await
}

#[tauri::command]
async fn local_request(
    service: State<'_, NativeService>,
    method: String,
    path: String,
    body: Option<Value>,
) -> Result<Reply, &'static str> {
    service.request(method, path, body).await
}

#[tauri::command]
fn fixture_exit(app: tauri::AppHandle) -> Result<(), &'static str> {
    if cfg!(debug_assertions) && std::env::args().any(|arg| arg == "--headless-fixture") {
        app.exit(0);
        Ok(())
    } else {
        Err("unsupported")
    }
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            let root = native::checkout()
                .ok_or_else(|| std::io::Error::other("Product checkout unavailable"))?;
            let mut profile = app.path().app_local_data_dir()?.join("web-profile");
            // Debug-only isolated test profile and hidden WebView2 window.
            let mut headless = false;
            if cfg!(debug_assertions) {
                let args: Vec<_> = std::env::args_os().collect();
                if let Some(path) = args.windows(2).find(|pair| pair[0] == "--test-profile") {
                    profile = path[1].clone().into();
                }
                headless = args.iter().any(|arg| arg == "--headless-fixture");
            }
            let service = NativeService::new(root, profile).map_err(std::io::Error::other)?;
            app.manage(service);
            if !headless {
                app.get_webview_window("main")
                    .ok_or_else(|| std::io::Error::other("Window unavailable"))?
                    .show()?;
            }
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            initialize_local_profile,
            start_local_service,
            local_request,
            fixture_exit
        ])
        .run(tauri::generate_context!())
        .expect("InvestKitchen startup failed");
}
