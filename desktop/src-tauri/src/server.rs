use std::ffi::OsString;
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

use url::Url;

pub struct LaunchSpec {
    pub program: PathBuf,
    pub prefix_args: Vec<OsString>,
    pub cwd: Option<PathBuf>,
}

impl LaunchSpec {
    pub fn binary(program: PathBuf) -> Self {
        Self {
            program,
            prefix_args: Vec::new(),
            cwd: None,
        }
    }

    pub fn uv(project: PathBuf) -> Self {
        Self {
            program: PathBuf::from("uv"),
            prefix_args: vec![
                OsString::from("run"),
                OsString::from("--project"),
                project.into_os_string(),
                OsString::from("spec"),
            ],
            cwd: None,
        }
    }
}

pub struct RunningServer {
    pub url: String,
    child: Child,
    process_group: Option<i32>,
}

impl RunningServer {
    pub fn check_exited(&mut self) -> Result<bool, String> {
        self.child
            .try_wait()
            .map(|status| status.is_some())
            .map_err(|error| error.to_string())
    }

    pub fn stop(&mut self) {
        if let Some(group) = self.process_group {
            unsafe {
                libc::kill(-group, libc::SIGTERM);
            }
        } else {
            let _ = self.child.kill();
        }
        let deadline = Instant::now() + Duration::from_secs(3);
        while Instant::now() < deadline {
            if self.child.try_wait().ok().flatten().is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(25));
        }
        if let Some(group) = self.process_group {
            unsafe {
                libc::kill(-group, libc::SIGKILL);
            }
        } else {
            let _ = self.child.kill();
        }
        let _ = self.child.wait();
    }
}

pub fn repo_args(repo: &Path) -> Vec<OsString> {
    vec![
        OsString::from("--root"),
        repo.as_os_str().to_os_string(),
        OsString::from("serve"),
        OsString::from("--port"),
        OsString::from("0"),
        OsString::from("--ready-json"),
        OsString::from("--bind"),
        OsString::from("127.0.0.1"),
    ]
}

pub fn parse_ready_json(line: &str) -> Result<(String, u16), String> {
    let value: serde_json::Value =
        serde_json::from_str(line).map_err(|error| format!("Invalid ready line: {error}"))?;
    if value.get("schema").and_then(|item| item.as_u64()) != Some(1) {
        return Err("Unsupported ready protocol".into());
    }
    let raw = value
        .get("url")
        .and_then(|item| item.as_str())
        .ok_or("Ready line is missing its URL")?;
    let url = Url::parse(raw).map_err(|error| error.to_string())?;
    if url.scheme() != "http" || url.host_str() != Some("127.0.0.1") {
        return Err("Sidecar must bind to the loopback origin".into());
    }
    let port = url.port().ok_or("Sidecar URL has no port")?;
    Ok((url.to_string(), port))
}

pub fn start(repo: &Path, log_path: &Path, spec: LaunchSpec) -> Result<RunningServer, String> {
    if let Some(parent) = log_path.parent() {
        fs::create_dir_all(parent).map_err(|error| error.to_string())?;
    }
    let log = OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_path)
        .map_err(|error| error.to_string())?;
    let stderr = log.try_clone().map_err(|error| error.to_string())?;
    let mut command = Command::new(&spec.program);
    command
        .args(&spec.prefix_args)
        .args(repo_args(repo))
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::from(stderr));
    if let Some(cwd) = &spec.cwd {
        command.current_dir(cwd);
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
        #[cfg(target_os = "linux")]
        unsafe {
            command.pre_exec(|| {
                libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM);
                Ok(())
            });
        }
    }
    let mut child = command.spawn().map_err(|error| {
        format!(
            "Could not start the sidecar at {}: {error}",
            spec.program.display()
        )
    })?;
    let process_group = Some(child.id() as i32);
    let stdout = child.stdout.take().ok_or("Sidecar stdout is unavailable")?;
    let (sender, receiver) = mpsc::channel();
    thread::spawn(move || {
        let reader = BufReader::new(stdout);
        for line in reader.lines().map_while(Result::ok) {
            let _ = sender.send(line);
            break;
        }
    });
    let line = match receiver.recv_timeout(Duration::from_secs(20)) {
        Ok(line) => line,
        Err(_) => {
            let mut running = RunningServer {
                url: String::new(),
                child,
                process_group,
            };
            running.stop();
            return Err(format!(
                "The sidecar did not become ready. See {}",
                log_path.display()
            ));
        }
    };
    match parse_ready_json(&line) {
        Ok((url, _port)) => {
            use std::io::Write;
            if let Ok(mut log) = OpenOptions::new().create(true).append(true).open(log_path) {
                let _ = writeln!(log, "ready pid={} url={url}", child.id());
            }
            Ok(RunningServer {
                url,
                child,
                process_group,
            })
        }
        Err(error) => {
            let mut running = RunningServer {
                url: String::new(),
                child,
                process_group,
            };
            running.stop();
            Err(error)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::{parse_ready_json, repo_args};
    use std::path::Path;

    #[test]
    fn ready_line_must_be_loopback_schema_one() {
        assert_eq!(
            parse_ready_json(r#"{"schema":1,"url":"http://127.0.0.1:43210"}"#).unwrap(),
            ("http://127.0.0.1:43210/".into(), 43210)
        );
        for line in [
            r#"{"schema":2,"url":"http://127.0.0.1:43210"}"#,
            r#"{"schema":1,"url":"http://example.com:43210"}"#,
            r#"{"schema":1,"url":"file:///tmp/workbench"}"#,
            "not json",
        ] {
            assert!(parse_ready_json(line).is_err(), "{line}");
        }
    }

    #[test]
    fn global_root_precedes_serve_and_uses_an_ephemeral_port() {
        let args = repo_args(Path::new("/tmp/study"));
        let strings: Vec<_> = args
            .iter()
            .map(|item| item.to_string_lossy().into_owned())
            .collect();
        assert_eq!(
            &strings[..3],
            &["--root", "/tmp/study", "serve"]
        );
        assert_eq!(&strings[3..5], &["--port", "0"]);
        assert!(strings.contains(&"--ready-json".to_string()));
    }
}
