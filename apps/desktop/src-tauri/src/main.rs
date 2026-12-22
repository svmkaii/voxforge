#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use serde_json::{json, Value};
use std::{
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{mpsc, Mutex},
    time::{Duration, Instant},
};
use tauri::Manager;

#[cfg(not(debug_assertions))]
const SERVICE_BINARY: &[u8] = include_bytes!("../resources/voxforge-service.exe");

struct Service {
    child: Mutex<Child>,
    client: reqwest::blocking::Client,
    url: String,
    token: String,
}

impl Service {
    fn start(app: &tauri::App) -> Result<Self, Box<dyn std::error::Error>> {
        let mut command = if cfg!(debug_assertions) {
            let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
            let python = if cfg!(windows) {
                root.join(".venv/Scripts/python.exe")
            } else {
                root.join(".venv/bin/python")
            };
            if !python.is_file() {
                return Err("Environnement Python absent. Exécutez scripts/install.ps1.".into());
            }
            let mut command = Command::new(python);
            command.current_dir(root).args(["-m", "voxforge.api"]);
            command
        } else {
            let filename = if cfg!(windows) {
                "voxforge-service.exe"
            } else {
                "voxforge-service"
            };
            let path = app.path().app_local_data_dir()?.join("runtime")
                .join(env!("VOXFORGE_SERVICE_DIGEST")).join(filename);
            std::fs::create_dir_all(path.parent().ok_or("Dossier runtime absent")?)?;
            // The desktop EXE carries its own service. Versioned extraction keeps
            // a running older copy intact during upgrades and requires no Python.
            #[cfg(not(debug_assertions))]
            if std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0) != SERVICE_BINARY.len() as u64 {
                let temporary = path.with_extension(format!("{}.tmp", std::process::id()));
                std::fs::write(&temporary, SERVICE_BINARY)?;
                std::fs::rename(temporary, &path)?;
            }
            let mut command = Command::new(path);
            let base = std::env::current_exe()?.parent().ok_or("Dossier application absent")?.to_owned();
            command.current_dir(&base);
            if std::env::var_os("VOXFORGE_ENGINE_DIR").is_none() {
                let candidates = [
                    base.join("engine"),
                    base.join(".local/wokada-v1/MMVCServerSIO"),
                    app.path().resource_dir()?.join("resources/engine"),
                ];
                if let Some(engine) = candidates.iter().find(|dir| dir.join("MMVCServerSIO.exe").is_file()) {
                    command.env("VOXFORGE_ENGINE_DIR", engine);
                }
            }
            command
        };
        let mut random = [0_u8; 32];
        getrandom::fill(&mut random).map_err(|err| format!("Session locale : {err}"))?;
        let token: String = random.iter().map(|byte| format!("{byte:02x}")).collect();
        command.args([
            "--port",
            "0",
            "--token-stdin",
            "--parent-pid",
            &std::process::id().to_string(),
        ]);
        let log_dir = app.path().app_log_dir()?;
        std::fs::create_dir_all(&log_dir)?;
        let error_log = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(log_dir.join("service.log"))?;
        command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::from(error_log));
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000); // CREATE_NO_WINDOW
        }
        let mut child = command.spawn()?;
        if let Some(mut input) = child.stdin.take() {
            writeln!(input, "{token}")?;
        }
        let output = child.stdout.take().ok_or("Sortie du service absente")?;
        let (sender, receiver) = mpsc::channel();
        std::thread::spawn(move || {
            let mut reader = BufReader::new(output);
            let mut line = String::new();
            let result = reader.read_line(&mut line).map(|_| line);
            let _ = sender.send(result);
            // Drain future stdout without logging session contents.
            let mut rest = std::io::sink();
            let _ = std::io::copy(&mut reader, &mut rest);
        });
        let initialized =
            (|| -> Result<(String, reqwest::blocking::Client), Box<dyn std::error::Error>> {
                let line = receiver.recv_timeout(Duration::from_secs(30))??;
                let data: Value = serde_json::from_str(&line)?;
                let port = data["port"]
                    .as_u64()
                    .filter(|value| *value > 0 && *value <= 65535)
                    .ok_or("Port du service invalide")?;
                let url = format!("http://127.0.0.1:{port}");
                let client = reqwest::blocking::Client::builder()
                    .no_proxy()
                    .redirect(reqwest::redirect::Policy::none())
                    .timeout(Duration::from_secs(300))
                    .build()?;
                let started = Instant::now();
                loop {
                    if let Ok(response) = client
                        .get(format!("{url}/api/health"))
                        .timeout(Duration::from_millis(500))
                        .header("X-Voxforge-Token", &token)
                        .send()
                    {
                        if response.status().is_success() {
                            break;
                        }
                    }
                    if started.elapsed() > Duration::from_secs(20) {
                        return Err("Le service n'est pas prêt".into());
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
                Ok((url, client))
            })();
        match initialized {
            Ok((url, client)) => Ok(Self {
                child: Mutex::new(child),
                client,
                url,
                token,
            }),
            Err(error) => {
                let _ = child.kill();
                let _ = child.wait();
                Err(error)
            }
        }
    }

    fn request(&self, method: &str, path: &str, body: Value) -> Result<Value, String> {
        if !valid_api_path(path) {
            return Err("Route de service invalide".into());
        }
        let method = match method {
            "GET" => reqwest::Method::GET,
            "POST" => reqwest::Method::POST,
            "PUT" => reqwest::Method::PUT,
            "PATCH" => reqwest::Method::PATCH,
            "DELETE" => reqwest::Method::DELETE,
            _ => return Err("Méthode interdite".into()),
        };
        let mut request = self
            .client
            .request(method, format!("{}{}", self.url, path))
            .header("X-Voxforge-Token", &self.token);
        if !body.is_null() {
            request = request.json(&body);
        }
        let response = request.send().map_err(|error| error.to_string())?;
        let code = response.status();
        let value: Value = response.json().map_err(|error| error.to_string())?;
        if !code.is_success() {
            return Err(value["detail"]
                .as_str()
                .map(str::to_owned)
                .unwrap_or_else(|| value.to_string()));
        }
        Ok(value)
    }
}

impl Drop for Service {
    fn drop(&mut self) {
        let _ = self.request("POST", "/api/shutdown", Value::Null);
        if let Ok(child) = self.child.get_mut() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn valid_api_path(path: &str) -> bool {
    path.starts_with("/api/")
        && !path.contains("..")
        && !path.contains(['?', '#', '\\'])
        && path
            .chars()
            .all(|character| character.is_ascii_alphanumeric() || "/_-%.".contains(character))
}

#[tauri::command]
async fn service_request(
    app: tauri::AppHandle,
    path: String,
    method: String,
    body: Value,
) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        app.state::<Service>().request(&method, &path, body)
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
async fn export_model(
    app: tauri::AppHandle,
    model_id: String,
    destination: PathBuf,
) -> Result<(), String> {
    if model_id.len() != 32 || !model_id.chars().all(|value| value.is_ascii_hexdigit()) {
        return Err("Identifiant de modèle invalide".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let service = app.state::<Service>();
        let mut response = service
            .client
            .get(format!("{}/api/models/{}/export", service.url, model_id))
            .header("X-Voxforge-Token", &service.token)
            .send()
            .map_err(|error| error.to_string())?
            .error_for_status()
            .map_err(|error| error.to_string())?;
        let mut file = std::fs::File::create(destination).map_err(|error| error.to_string())?;
        std::io::copy(&mut response, &mut file).map_err(|error| error.to_string())?;
        Ok(())
    })
    .await
    .map_err(|error| error.to_string())?
}

#[tauri::command]
fn save_text(destination: PathBuf, text: String) -> Result<(), String> {
    if text.len() > 1_000_000 {
        return Err("Document trop volumineux".into());
    }
    std::fs::write(destination, text).map_err(|error| error.to_string())
}

#[tauri::command]
fn native_gpu_info() -> Value {
    gpu_info()
}

#[cfg(not(windows))]
fn gpu_info() -> Value {
    json!({"adapters": [], "reason": "DXGI disponible uniquement sous Windows"})
}

#[cfg(windows)]
fn gpu_info() -> Value {
    use windows::Win32::Graphics::{
        Direct3D::D3D_FEATURE_LEVEL_11_0,
        Direct3D12::{D3D12CreateDevice, ID3D12Device},
        Dxgi::{CreateDXGIFactory1, IDXGIFactory1},
    };
    let mut adapters = Vec::new();
    unsafe {
        let factory: IDXGIFactory1 = match CreateDXGIFactory1() {
            Ok(value) => value,
            Err(error) => return json!({"adapters": [], "error": error.to_string()}),
        };
        for index in 0..32 {
            let adapter = match factory.EnumAdapters1(index) {
                Ok(value) => value,
                Err(_) => break,
            };
            let desc = match adapter.GetDesc1() {
                Ok(value) => value,
                Err(_) => continue,
            };
            let length = desc
                .Description
                .iter()
                .position(|value| *value == 0)
                .unwrap_or(desc.Description.len());
            let mut device: Option<ID3D12Device> = None;
            let dx12 = D3D12CreateDevice(&adapter, D3D_FEATURE_LEVEL_11_0, &mut device).is_ok();
            adapters.push(json!({"dxgi_index": index, "name": String::from_utf16_lossy(&desc.Description[..length]),
                "dedicated_vram_bytes": desc.DedicatedVideoMemory, "vendor_id": desc.VendorId,
                "device_id": desc.DeviceId, "directx12_device_created": dx12,
                "note": "Index DXGI ; ne pas supposer une correspondance avec l'index du moteur."}));
        }
    }
    json!({"adapters": adapters})
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .setup(|app| {
            app.manage(Service::start(app)?);
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            service_request,
            export_model,
            save_text,
            native_gpu_info
        ])
        .build(tauri::generate_context!())
        .expect("Démarrage VOXFORGE impossible : vérifiez les dépendances.")
        .run(|app, event| {
            if matches!(event, tauri::RunEvent::Exit) {
                let service = app.state::<Service>();
                let _ = service.request("POST", "/api/shutdown", Value::Null);
                if let Ok(mut child) = service.child.lock() {
                    let _ = child.kill();
                    let _ = child.wait();
                };
            }
        });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn proxy_rejects_escape_routes() {
        assert!(valid_api_path("/api/profiles/Discord%20jeu"));
        for path in [
            "https://example.com",
            "/api/../secret",
            "/api/status?token=x",
            "/api/status#x",
            "/api\\status",
        ] {
            assert!(!valid_api_path(path));
        }
    }
}
