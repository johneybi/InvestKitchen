use std::{
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::mpsc,
    time::{Duration, Instant},
};

use reqwest::{header, redirect::Policy, Client, Method, Url};
use serde::Serialize;
use serde_json::{json, Value};
use tauri::async_runtime::Mutex;

const SESSION: &str = "/api/v1/local-session";

#[derive(Serialize)]
pub struct Reply {
    status: u16,
    body: String,
}

struct ChildService {
    child: Child,
    port: u16,
}

impl Drop for ChildService {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        let deadline = Instant::now() + Duration::from_secs(3);
        while Instant::now() < deadline {
            if matches!(self.child.try_wait(), Ok(Some(_))) {
                return;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[derive(Default)]
struct Connection {
    service: Option<ChildService>,
    cookie: Option<String>,
    csrf: Option<String>,
}

pub struct NativeService {
    root: PathBuf,
    profile: PathBuf,
    client: Client,
    connection: Mutex<Connection>,
}

impl NativeService {
    pub fn new(root: PathBuf, profile: PathBuf) -> Result<Self, &'static str> {
        Ok(Self {
            root,
            profile,
            client: Client::builder()
                .no_proxy()
                .redirect(Policy::none())
                .timeout(Duration::from_secs(20))
                .build()
                .map_err(|_| "service_error")?,
            connection: Mutex::new(Connection::default()),
        })
    }

    fn command(&self, operation: &str) -> Result<Command, &'static str> {
        let python = self.root.join(".venv/Scripts/python.exe");
        if !python.is_file()
            || !self
                .root
                .join("protocol/v1/deployment/local_desktop.py")
                .is_file()
        {
            return Err("environment_missing");
        }
        let mut command = Command::new(python);
        command
            .current_dir(&self.root)
            .args([
                "-E",
                "-s",
                "-B",
                "-m",
                "protocol.v1.deployment.local_desktop",
                operation,
            ])
            .arg("--profile")
            .arg(&self.profile)
            .arg("--web-dist")
            .arg(self.root.join("apps/web/dist"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x08000000);
        }
        Ok(command)
    }

    pub async fn initialize(&self, password: String) -> Result<(), &'static str> {
        let _locked = self.connection.lock().await;
        if self.profile.exists()
            || !(16..=512).contains(&password.chars().count())
            || password.trim().is_empty()
        {
            return Err("invalid_profile");
        }
        let parent = self.profile.parent().ok_or("invalid_profile")?;
        std::fs::create_dir_all(parent).map_err(|_| "storage_error")?;
        let mut command = self.command("init")?;
        tauri::async_runtime::spawn_blocking(move || {
            let mut child = command.spawn().map_err(|_| "service_error")?;
            let input = serde_json::to_vec(&password).map_err(|_| "invalid_profile")?;
            let written = child.stdin.take().ok_or("service_error")?.write_all(&input);
            let deadline = Instant::now() + Duration::from_secs(30);
            let status = loop {
                if let Some(status) = child.try_wait().map_err(|_| "service_error")? {
                    break status;
                }
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err("service_error");
                }
                std::thread::sleep(Duration::from_millis(50));
            };
            if written.is_err() || !status.success() {
                return Err("service_error");
            }
            Ok(())
        })
        .await
        .map_err(|_| "service_error")?
    }

    pub async fn start(&self) -> Result<&'static str, &'static str> {
        let mut connection = self.connection.lock().await;
        if let Some(service) = connection.service.as_mut() {
            if matches!(service.child.try_wait(), Ok(None)) {
                return Ok("ready");
            }
        }
        *connection = Connection::default();
        if !self.profile.exists() {
            return Ok("needs_setup");
        }
        let mut command = self.command("serve")?;
        let service = tauri::async_runtime::spawn_blocking(move || {
            let child = command.spawn().map_err(|_| "service_error")?;
            let mut service = ChildService { child, port: 0 };
            let stdout = service.child.stdout.take().ok_or("service_error")?;
            let (send, receive) = mpsc::sync_channel(1);
            std::thread::spawn(move || {
                let mut line = String::new();
                let _ = BufReader::new(stdout).take(256).read_line(&mut line);
                let _ = send.send(line);
            });
            let line = receive
                .recv_timeout(Duration::from_secs(15))
                .map_err(|_| "service_error")?;
            let value: Value = serde_json::from_str(&line).map_err(|_| "service_error")?;
            service.port = value["port"]
                .as_u64()
                .and_then(|n| u16::try_from(n).ok())
                .filter(|n| *n >= 1024)
                .ok_or("service_error")?;
            Ok::<_, &'static str>(service)
        })
        .await
        .map_err(|_| "service_error")??;
        let origin = format!("http://127.0.0.1:{}", service.port);
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            let result = self
                .client
                .get(format!("{origin}/healthz"))
                .timeout(Duration::from_millis(500))
                .send()
                .await;
            if let Ok(response) = result {
                let health = response.json::<Value>().await.unwrap_or(Value::Null);
                if health["profile"] == "local-web" && health["port"] == json!(service.port) {
                    connection.service = Some(service);
                    return Ok("ready");
                }
            }
            tokio::time::sleep(Duration::from_millis(100)).await;
        }
        Err("service_error")
    }

    pub async fn request(
        &self,
        method: String,
        path: String,
        body: Option<Value>,
    ) -> Result<Reply, &'static str> {
        let mut connection = self.connection.lock().await;
        let service = connection.service.as_mut().ok_or("service_unavailable")?;
        if !matches!(service.child.try_wait(), Ok(None)) {
            return Err("service_unavailable");
        }
        let port = service.port;
        let origin = format!("http://127.0.0.1:{port}");
        let url = allowed_url(&origin, &method, &path).ok_or("invalid_request")?;
        let mut request = self
            .client
            .request(
                if method == "GET" {
                    Method::GET
                } else {
                    Method::POST
                },
                url,
            )
            .header(header::ACCEPT, "application/json");
        if let Some(cookie) = &connection.cookie {
            request = request.header(header::COOKIE, cookie);
        }
        if method == "POST" {
            request = request.header(header::ORIGIN, &origin);
            if let Some(csrf) = &connection.csrf {
                request = request.header("X-CSRF-Token", csrf);
            }
            if let Some(data) = body {
                let body = serde_json::to_vec(&data).map_err(|_| "invalid_request")?;
                if body.len() > 16_000_000 {
                    return Err("invalid_request");
                }
                request = request
                    .header(header::CONTENT_TYPE, "application/json")
                    .body(body);
            }
        }
        let response = request.send().await.map_err(|_| "service_unavailable")?;
        let status = response.status().as_u16();
        let session_request = path == SESSION
            || path == format!("{SESSION}/refresh")
            || path == format!("{SESSION}/logout");
        let cookie = if session_request {
            response
                .headers()
                .get(header::SET_COOKIE)
                .and_then(|h| h.to_str().ok())
                .and_then(|h| h.split(';').next())
                .map(str::to_owned)
        } else {
            None
        };
        let mut response = response;
        let mut bytes = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(|_| "service_error")? {
            if bytes.len() + chunk.len() > 12_000_000 {
                return Err("response_too_large");
            }
            bytes.extend_from_slice(&chunk);
        }
        let mut response_body = String::from_utf8(bytes).map_err(|_| "service_error")?;
        if status == 401 || (path == format!("{SESSION}/logout") && status < 300) {
            connection.cookie = None;
            connection.csrf = None;
        } else if session_request && matches!(status, 200 | 201) {
            let mut data: Value =
                serde_json::from_str(&response_body).map_err(|_| "service_error")?;
            let csrf = data
                .as_object_mut()
                .and_then(|m| m.remove("csrf"))
                .and_then(|v| v.as_str().map(str::to_owned))
                .filter(|s| token(s))
                .ok_or("service_error")?;
            if let Some(cookie) = cookie {
                let prefix = format!("investkitchen_local_session_{port}=");
                if !cookie.strip_prefix(&prefix).is_some_and(token) {
                    return Err("service_error");
                }
                connection.cookie = Some(cookie);
            }
            connection.csrf = Some(csrf);
            response_body = serde_json::to_string(&data).map_err(|_| "service_error")?;
        }
        Ok(Reply {
            status,
            body: response_body,
        })
    }
}

fn token(value: &str) -> bool {
    (32..=64).contains(&value.len())
        && value
            .bytes()
            .all(|c| c.is_ascii_alphanumeric() || c == b'_' || c == b'-')
}

fn allowed_url(origin: &str, method: &str, path: &str) -> Option<Url> {
    if path.len() > 4096
        || path.contains('\\')
        || path.contains('#')
        || !path.starts_with('/')
        || path.starts_with("//")
    {
        return None;
    }
    let url = Url::parse(&format!("{origin}{path}")).ok()?;
    if url.origin().ascii_serialization() != origin {
        return None;
    }
    let route = url.path();
    if method == "GET" && (route == "/healthz" || route.starts_with("/api/v1/")) {
        return Some(url);
    }
    if method != "POST" || url.query().is_some() {
        return None;
    }
    let direct = [
        SESSION,
        "/api/v1/local-session/refresh",
        "/api/v1/local-session/logout",
        "/api/v1/market-import/previews",
        "/api/v1/manual-portfolio/previews",
        "/api/v1/knowledge-source/previews",
        "/api/v1/web-thesis/previews",
        "/api/v1/watchlist/previews",
    ];
    let review = route
        .strip_prefix("/api/v1/reviews/")
        .and_then(|p| p.strip_suffix("/decisions"));
    if direct.contains(&route) || review.is_some_and(|id| id.len() == 43 && token(id)) {
        Some(url)
    } else {
        None
    }
}

pub fn checkout() -> Option<PathBuf> {
    fn contains_runtime(path: &Path) -> bool {
        path.join("protocol/v1/deployment/local_desktop.py")
            .is_file()
    }
    // Explicit invocation from the checkout also supports a separate Cargo target directory.
    let current = std::env::current_dir().ok()?;
    if contains_runtime(&current) {
        return Some(current);
    }
    std::env::current_exe()
        .ok()?
        .ancestors()
        .find(|p| contains_runtime(p))
        .map(Path::to_path_buf)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paths_are_loopback_and_writes_are_explicit() {
        let origin = "http://127.0.0.1:12345";
        assert!(allowed_url(origin, "GET", "/healthz").is_some());
        assert!(allowed_url(origin, "POST", SESSION).is_some());
        for path in [
            "//example.invalid/a",
            "/api/v1/../admin",
            "/api/v1/unknown",
            "/api/v1/local-session?x=1",
        ] {
            assert!(allowed_url(origin, "POST", path).is_none());
        }
    }
}
