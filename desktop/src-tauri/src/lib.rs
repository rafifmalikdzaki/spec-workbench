use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

use tauri::menu::{MenuBuilder, MenuItemBuilder, SubmenuBuilder};
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;

mod navigation;
mod server;
mod settings;

use navigation::{classify, Destination};
use server::{LaunchSpec, RunningServer};

#[derive(Default)]
struct DesktopState {
    server: Mutex<Option<RunningServer>>,
    origin: Arc<Mutex<Option<String>>>,
    repo: Mutex<Option<PathBuf>>,
}

fn show_error(app: &AppHandle, message: &str) {
    app.dialog()
        .message(message)
        .title("Spec Workbench")
        .kind(MessageDialogKind::Error)
        .buttons(MessageDialogButtons::Ok)
        .blocking_show();
}

fn launch_spec(app: &AppHandle, _repo: &Path) -> Result<LaunchSpec, String> {
    if let Ok(binary) = std::env::var("SPEC_SIDECAR_BIN") {
        return Ok(LaunchSpec::binary(PathBuf::from(binary)));
    }
    if std::env::var("SPEC_WORKBENCH_DEV").as_deref() == Ok("1") {
        let project = std::env::var("SPEC_WORKBENCH_ROOT")
            .map(PathBuf::from)
            .unwrap_or_else(|_| {
                PathBuf::from(env!("CARGO_MANIFEST_DIR"))
                    .join("../..")
                    .canonicalize()
                    .unwrap_or_default()
            });
        return Ok(LaunchSpec::uv(project));
    }
    let resource = app
        .path()
        .resource_dir()
        .map_err(|error| error.to_string())?
        .join("sidecar")
        .join("spec-workbench-server")
        .join("spec-workbench-server");
    if !resource.is_file() {
        return Err(format!(
            "Bundled Workbench sidecar is missing at {}",
            resource.display()
        ));
    }
    Ok(LaunchSpec::binary(resource))
}

fn start_server(app: &AppHandle, repo: &Path) -> Result<RunningServer, String> {
    let log = settings::log_path(app);
    let spec = launch_spec(app, repo)?;
    server::start(repo, &log, spec)
}

fn switch_repository(app: &AppHandle, repo: PathBuf) -> Result<(), String> {
    let previous = {
        let state = app.state::<DesktopState>();
        let value = state.server.lock().unwrap().take();
        value
    };
    if let Some(mut previous) = previous {
        previous.stop();
    }
    let running = start_server(app, &repo)?;
    let url = running.url.clone();
    {
        let state = app.state::<DesktopState>();
        *state.origin.lock().unwrap() = Some(url.clone());
        *state.repo.lock().unwrap() = Some(repo.clone());
        *state.server.lock().unwrap() = Some(running);
    }
    settings::save_repo(app, &repo)?;
    if let Some(window) = app.get_webview_window("main") {
        window
            .navigate(url.parse().map_err(|error: url::ParseError| error.to_string())?)
            .map_err(|error| error.to_string())?;
        let _ = window.show();
        let _ = window.set_focus();
    }
    Ok(())
}

fn build_menu(app: &AppHandle, window: &tauri::WebviewWindow) -> tauri::Result<()> {
    let open = MenuItemBuilder::with_id("open_repository", "Open Repository…").build(app)?;
    let reload = MenuItemBuilder::with_id("reload", "Reload").build(app)?;
    let browser = MenuItemBuilder::with_id("open_browser", "Open in Browser").build(app)?;
    let quit = MenuItemBuilder::with_id("quit", "Quit").build(app)?;
    let file = SubmenuBuilder::new(app, "File")
        .item(&open)
        .item(&reload)
        .item(&browser)
        .separator()
        .item(&quit)
        .build()?;
    let edit = SubmenuBuilder::new(app, "Edit")
        .undo()
        .redo()
        .separator()
        .cut()
        .copy()
        .paste()
        .select_all()
        .build()?;
    let menu = MenuBuilder::new(app).item(&file).item(&edit).build()?;
    window.set_menu(menu).map(|_| ())
}

fn watch_server(app: AppHandle) {
    thread::spawn(move || loop {
        thread::sleep(Duration::from_millis(750));
        let exited = {
            let state = app.state::<DesktopState>();
            let mut guard = state.server.lock().unwrap();
            guard
                .as_mut()
                .map(|running| running.check_exited().unwrap_or(false))
                .unwrap_or(false)
        };
        if !exited {
            continue;
        }
        let log = settings::log_path(&app);
        let retry = app
            .dialog()
            .message(format!(
                "The local Workbench engine stopped. Details: {}",
                log.display()
            ))
            .title("Spec Workbench")
            .kind(MessageDialogKind::Error)
            .buttons(MessageDialogButtons::OkCancelCustom(
                "Retry".into(),
                "Quit".into(),
            ))
            .blocking_show();
        if retry {
            let repo = app.state::<DesktopState>().repo.lock().unwrap().clone();
            if let Some(repo) = repo {
                app.state::<DesktopState>().server.lock().unwrap().take();
                if let Err(error) = switch_repository(&app, repo) {
                    show_error(&app, &error);
                }
            }
        } else {
            app.exit(1);
        }
        break;
    });
}

pub fn run() {
    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .plugin(tauri_plugin_opener::init())
        .manage(DesktopState::default())
        .setup(|app| {
            let handle = app.handle().clone();
            let repo = match settings::initial_repo(&handle) {
                Ok(repo) => repo,
                Err(error) => {
                    show_error(&handle, &error);
                    handle.exit(1);
                    return Ok(());
                }
            };
            let running = match start_server(&handle, &repo) {
                Ok(running) => running,
                Err(error) => {
                    show_error(&handle, &error);
                    handle.exit(1);
                    return Ok(());
                }
            };
            let url = running.url.clone();
            {
                let state = handle.state::<DesktopState>();
                *state.origin.lock().unwrap() = Some(url.clone());
                *state.repo.lock().unwrap() = Some(repo);
                *state.server.lock().unwrap() = Some(running);
            }
            let origin = handle.state::<DesktopState>().origin.clone();
            let navigation_app = handle.clone();
            let window = WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::External(url.parse().map_err(|error: url::ParseError| error.to_string())?),
            )
            .title("Spec Workbench")
            .inner_size(1440.0, 960.0)
            .min_inner_size(960.0, 640.0)
            .visible(false)
            .on_navigation(move |target| {
                let current = origin.lock().unwrap().clone();
                match classify(current.as_deref(), target) {
                    Destination::Allow => true,
                    Destination::OpenExternal => {
                        let _ = navigation_app
                            .opener()
                            .open_url(target.as_str(), None::<&str>);
                        false
                    }
                    Destination::Block => {
                        eprintln!("Blocked navigation to {target}");
                        false
                    }
                }
            })
            .build()?;
            let menu_app = handle.clone();
            build_menu(&handle, &window)?;
            let menu_window = window.clone();
            window.on_menu_event(move |_window, event| match event.id().as_ref() {
                "open_repository" => {
                    if let Some(repo) = settings::choose_repo(&menu_app) {
                        if let Err(error) = switch_repository(&menu_app, repo) {
                            show_error(&menu_app, &error);
                        }
                    }
                }
                "reload" => {
                    if let Some(webview) = menu_app.get_webview_window("main") {
                        let _ = webview.reload();
                    }
                }
                "open_browser" => {
                    let url = menu_app
                        .state::<DesktopState>()
                        .origin
                        .lock()
                        .unwrap()
                        .clone();
                    if let Some(url) = url {
                        let _ = menu_app.opener().open_url(url, None::<&str>);
                    }
                }
                "quit" => menu_app.exit(0),
                _ => {}
            });
            let _ = menu_window;
            window.show()?;
            let _ = window.set_focus();
            watch_server(handle.clone());
            Ok(())
        });

    builder
        .build(tauri::generate_context!())
        .expect("error while building Spec Workbench")
        .run(|app, event| {
            if matches!(event, RunEvent::ExitRequested { .. } | RunEvent::Exit) {
                let running = {
                    let state = app.state::<DesktopState>();
                    let value = state.server.lock().unwrap().take();
                    value
                };
                if let Some(mut running) = running {
                    running.stop();
                }
            }
        });
}
