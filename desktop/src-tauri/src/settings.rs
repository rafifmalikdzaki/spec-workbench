use std::path::PathBuf;

use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager};
use tauri_plugin_dialog::DialogExt;

#[derive(Debug, Default, Serialize, Deserialize)]
struct Settings {
    last_repo: Option<String>,
}

fn settings_path(app: &AppHandle) -> Result<PathBuf, String> {
    let directory = app
        .path()
        .app_config_dir()
        .map_err(|error| error.to_string())?;
    Ok(directory.join("settings.json"))
}

pub fn log_path(app: &AppHandle) -> PathBuf {
    app.path()
        .app_log_dir()
        .map(|directory| directory.join("sidecar.log"))
        .unwrap_or_else(|_| std::env::temp_dir().join("spec-workbench-sidecar.log"))
}

fn load_settings(app: &AppHandle) -> Settings {
    settings_path(app)
        .ok()
        .and_then(|path| std::fs::read(path).ok())
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default()
}

pub fn save_repo(app: &AppHandle, repo: &PathBuf) -> Result<(), String> {
    let path = settings_path(app)?;
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|error| error.to_string())?;
    }
    let settings = Settings {
        last_repo: Some(repo.to_string_lossy().into_owned()),
    };
    std::fs::write(
        path,
        serde_json::to_vec_pretty(&settings).map_err(|error| error.to_string())?,
    )
    .map_err(|error| error.to_string())
}

fn valid_dir(path: PathBuf) -> Option<PathBuf> {
    if path.is_dir() {
        path.canonicalize().ok()
    } else {
        None
    }
}

pub fn initial_repo(app: &AppHandle) -> Result<PathBuf, String> {
    if let Some(arg) = std::env::args_os()
        .skip(1)
        .map(PathBuf::from)
        .find(|path| !path.to_string_lossy().starts_with('-'))
    {
        if let Some(path) = valid_dir(arg) {
            let _ = save_repo(app, &path);
            return Ok(path);
        }
    }
    if let Some(saved) = load_settings(app)
        .last_repo
        .map(PathBuf::from)
        .and_then(valid_dir)
    {
        return Ok(saved);
    }
    let selected = app
        .dialog()
        .file()
        .blocking_pick_folder()
        .and_then(|file| file.into_path().ok())
        .and_then(valid_dir)
        .ok_or("Choose a repository directory to open Spec Workbench.")?;
    save_repo(app, &selected)?;
    Ok(selected)
}

pub fn choose_repo(app: &AppHandle) -> Option<PathBuf> {
    app.dialog()
        .file()
        .blocking_pick_folder()
        .and_then(|file| file.into_path().ok())
        .and_then(valid_dir)
}
