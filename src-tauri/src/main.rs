// PANCAKE AUTO CARE — vỏ ứng dụng desktop Windows (Tauri).
// Khởi động máy chủ nội bộ (Python đóng gói kèm) rồi mở giao diện trong
// cửa sổ riêng; đóng cửa sổ thì thu xuống khay hệ thống chạy nền.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::TcpStream;
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::Duration;
use tauri::{
    menu::{Menu, MenuItem},
    tray::{MouseButton, TrayIconBuilder, TrayIconEvent},
    Manager, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};

const PORT: u16 = 5071; // doi cong de khong dung nham may chu ban cu con chay nen

struct ServerProcess(Mutex<Option<Child>>);

fn server_running() -> bool {
    TcpStream::connect_timeout(
        &format!("127.0.0.1:{PORT}").parse().unwrap(),
        Duration::from_millis(300),
    )
    .is_ok()
}

fn wait_for_server() {
    for _ in 0..60 {
        if server_running() {
            return;
        }
        std::thread::sleep(Duration::from_millis(250));
    }
}

fn start_server(app: &tauri::AppHandle) -> Option<Child> {
    if server_running() {
        return None; // đã có bản đang chạy: dùng chung, không chạy trùng
    }
    let resource_dir = app.path().resource_dir().ok()?;
    let app_dir: PathBuf = resource_dir.join("app");
    let python = app_dir.join("python").join("pythonw.exe");
    let local_app_data = std::env::var("LOCALAPPDATA").unwrap_or_else(|_| ".".into());
    let data_dir = PathBuf::from(local_app_data)
        .join("PANCAKE-AUTO-CARE")
        .join("data");
    let _ = std::fs::create_dir_all(&data_dir);

    let mut cmd = Command::new(python);
    cmd.arg(app_dir.join("server.py"))
        .current_dir(&app_dir)
        .env("PAC_DESKTOP", "1")
        .env("PAC_NO_BROWSER", "1")
        .env("HOST", "127.0.0.1")
        .env("PORT", PORT.to_string())
        .env(
            "PANCAKE_AUTO_CARE_DB",
            data_dir.join("data.db").to_string_lossy().to_string(),
        )
        .env(
            "PANCAKE_AUTO_CARE_SECRET_FILE",
            data_dir.join(".secret").to_string_lossy().to_string(),
        );
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    cmd.spawn().ok()
}

fn show_main_window(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn main() {
    tauri::Builder::default()
        .manage(ServerProcess(Mutex::new(None)))
        .setup(|app| {
            let handle = app.handle().clone();
            let child = start_server(&handle);
            *app.state::<ServerProcess>().0.lock().unwrap() = child;
            wait_for_server();

            let url = format!("http://127.0.0.1:{PORT}/");
            let window = WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::External(url.parse().unwrap()),
            )
            .title("PANCAKE AUTO CARE")
            .inner_size(1280.0, 820.0)
            .min_inner_size(900.0, 600.0)
            .build()?;

            // Đóng cửa sổ = thu xuống khay hệ thống, vẫn chạy nền gửi tin
            let window_clone = window.clone();
            window.on_window_event(move |event| {
                if let WindowEvent::CloseRequested { api, .. } = event {
                    api.prevent_close();
                    let _ = window_clone.hide();
                }
            });

            // Khay hệ thống: mở lại / thoát hẳn
            let open_item = MenuItem::with_id(app, "open", "Mở PANCAKE AUTO CARE", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Thoát hẳn", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open_item, &quit_item])?;
            let _tray = TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("PANCAKE AUTO CARE — đang chạy nền")
                .menu(&menu)
                .show_menu_on_left_click(false)
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "open" => show_main_window(app),
                    "quit" => {
                        if let Some(mut child) =
                            app.state::<ServerProcess>().0.lock().unwrap().take()
                        {
                            let _ = child.kill();
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                })
                .build(app)?;
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("Không khởi động được PANCAKE AUTO CARE");
}
