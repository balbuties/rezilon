//! Everything the setup does to the PC. It only ever touches Rezilon's own folder, its shortcuts and its line in "Installed apps".
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{fs, io::{BufRead, BufReader, Read, Write}, os::windows::process::CommandExt, path::{Path, PathBuf}, process::{Child, Command, Stdio}, sync::{atomic::{AtomicBool, Ordering}, mpsc::Sender, Arc, Mutex}, time::Duration};
use windows::{core::{Interface, HSTRING, PCWSTR}, Win32::{Graphics::Dxgi::*, Storage::FileSystem::GetDiskFreeSpaceExW, System::Com::*, UI::Shell::{IShellLinkW, ShellExecuteW, ShellLink}, UI::WindowsAndMessaging::SW_SHOWNORMAL}};

pub const REPO: &str = "https://github.com/balbuties/rezilon";
const NO_WINDOW: u32 = 0x0800_0000;
const UNINSTALL: &str = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Rezilon";
static UV: &[u8] = include_bytes!("../uv.zip");      // uv 0.14.0 by Astral, exactly as they publish it

pub type Try<T> = Result<T, String>;
fn say<E: std::fmt::Display>(what: &str) -> impl Fn(E) -> String + '_ { move |e| format!("{what}: {e}") }

#[derive(Clone)]
pub struct Choice { pub brain: String, pub body: bool, pub desktop: bool, pub startup: bool }

pub enum News { Step(usize, f32, String), Note(String), Done, Failed(String) }

#[derive(Default)]
pub struct Stop { pub flag: AtomicBool, child: Mutex<Option<Child>> }
impl Stop {
    pub fn now(&self) { self.flag.store(true, Ordering::SeqCst); if let Some(c) = self.child.lock().unwrap().as_mut() { let _ = c.kill(); } }
    fn check(&self) -> Try<()> { if self.flag.load(Ordering::SeqCst) { Err("Stopped.".into()) } else { Ok(()) } }
}

pub fn home() -> PathBuf {
    #[cfg(feature = "local-test")]
    if let Some(p) = std::env::var_os("REZILON_HOME") { return p.into(); }
    PathBuf::from(std::env::var_os("LOCALAPPDATA").expect("Windows always sets this")).join("Rezilon")
}

// --- looking at the PC ---
/// Memory of the biggest graphics card, in MB.
pub fn card_mb() -> u64 {
    unsafe {
        let Ok(f) = CreateDXGIFactory1::<IDXGIFactory1>() else { return 0 };
        (0..).map_while(|i| f.EnumAdapters1(i).ok()).filter_map(|a| a.GetDesc1().ok()).filter(|d| d.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 == 0).map(|d| d.DedicatedVideoMemory as u64 >> 20).max().unwrap_or(0)
    }
}

pub fn free_gb() -> f64 {
    let mut at = home();
    while !at.exists() && at.pop() {}
    let mut free = 0u64;
    unsafe { let _ = GetDiskFreeSpaceExW(&HSTRING::from(at.as_path()), Some(&mut free), None, None); }
    free as f64 / 1e9
}

pub fn ollama() -> Option<PathBuf> {
    let usual = PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join(r"Programs\Ollama\ollama.exe");
    if usual.exists() { return Some(usual); }
    std::env::split_paths(&std::env::var_os("PATH")?).map(|p| p.join("ollama.exe")).find(|p| p.is_file())
}

/// Microsoft's Visual C++ runtime. Her voice and hearing can't start without it.
pub fn runtime() -> bool {
    let dir = PathBuf::from(std::env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into())).join("System32");
    ["msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"].iter().all(|f| dir.join(f).is_file())
}

/// The brain in your settings, if you already have her.
pub fn brain_now() -> Option<String> {
    let text = fs::read_to_string(home().join(r"data\settings.toml")).ok()?;
    let mut inside = false;
    for l in text.trim_start_matches('\u{feff}').lines().map(str::trim) {
        if l.starts_with('[') { inside = l.starts_with("[brain]"); }
        else if let (true, Some((k, v))) = (inside, l.split_once('=')) { if k.trim() == "model" { return v.split(['"', '\'']).nth(1).map(str::to_owned); } }
    }
    None
}

pub fn webview() -> bool {
    use winreg::{enums::*, RegKey};
    let id = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
    [(HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\"), (HKEY_CURRENT_USER, r"Software\")].iter().any(|(root, at)| RegKey::predef(*root).open_subkey(format!("{at}{id}")).and_then(|k| k.get_value::<String, _>("pv")).is_ok_and(|v| !v.is_empty() && v != "0.0.0.0"))
}

pub fn open(link: &str) { unsafe { ShellExecuteW(None, &HSTRING::from("open"), &HSTRING::from(link), PCWSTR::null(), PCWSTR::null(), SW_SHOWNORMAL); } }

// --- installing ---
pub fn install(c: Choice, stop: Arc<Stop>, tell: Sender<News>, wake: impl Fn()) {
    let send = |n: News| { let _ = tell.send(n); wake(); };
    match all(&c, &stop, &send) { Ok(()) => send(News::Done), Err(e) => send(News::Failed(e)) }
}

fn all(c: &Choice, stop: &Stop, send: &dyn Fn(News)) -> Try<()> {
    let h = home();
    if !runtime() { return Err("Microsoft's Visual C++ runtime isn't installed yet. Install it, then press Try again.".into()); }
    fs::create_dir_all(&h).map_err(say("Couldn't make her folder"))?;
    close_her()?;
    send(News::Step(0, 0.0, "Getting the program".into()));
    program(&h, stop, send)?;
    stop.check()?;

    send(News::Step(1, -1.0, "Getting Python and its packages".into()));
    let uv = h.join(r"tools\uv.exe");
    fs::create_dir_all(h.join("tools")).map_err(say("Couldn't make the tools folder"))?;
    let mut z = zip::ZipArchive::new(std::io::Cursor::new(UV)).map_err(say("The setup file is damaged"))?;
    let mut bytes = Vec::new();
    z.by_name("uv.exe").map_err(say("The setup file is damaged"))?.read_to_end(&mut bytes).map_err(say("The setup file is damaged"))?;
    if fs::read(&uv).map_or(true, |old| old != bytes) { fs::write(&uv, bytes).map_err(say("Couldn't write uv.exe"))?; }
    let mut cmd = Command::new(&uv);
    cmd.args(["sync", "--frozen", "--no-dev", "--no-progress"]).current_dir(h.join("app"))
        .env("UV_PYTHON_INSTALL_DIR", h.join("python")).env("UV_PROJECT_ENVIRONMENT", h.join("venv")).env("UV_CACHE_DIR", h.join("cache")).env("UV_MANAGED_PYTHON", "1").env("UV_NO_CONFIG", "1");
    let mut last = Vec::new();
    run(cmd, stop, true, |line| { last.push(line.to_owned()); if last.len() > 6 { last.remove(0); } }).map_err(|e| if last.is_empty() { e.clone() } else { format!("{e}\n{}", last.join("\n")) })?;
    let _ = fs::remove_dir_all(h.join("cache"));        // everything it needed is installed now
    let py = h.join(r"venv\Scripts\python.exe");
    let mut cmd = her(&py, &h);
    cmd.arg("make_exe.py");
    run(cmd, stop, false, |_| {})?;

    if ollama().is_none() { return Err("Ollama isn't installed yet. Install it from ollama.com/download, then press Try again.".into()); }
    ollama_up(stop)?;
    let mut cmd = her(&py, &h);
    cmd.args(["-B", "fetch.py", "--brain", &c.brain]);
    if c.body { cmd.arg("--body"); }
    let mut problem = None;
    let ended = run(cmd, stop, false, |line| {
        let Ok(v) = serde_json::from_str::<Value>(line) else { return };
        if let Some(e) = v["error"].as_str() { problem = Some(e.to_owned()); }
        if let Some(n) = v["note"].as_str() { send(News::Note(n.to_owned())); }
        if let (Some(s), Some(d), Some(t)) = (v["step"].as_str(), v["done"].as_f64(), v["total"].as_f64()) {
            let (n, what) = match s { "ears" => (2, "Her hearing"), "voice" => (3, "Her voice"), "wake" => (4, "\"Hey Reze\""), "body" => (5, "Her 3D body"), _ => (6, "Her brain") };
            let size = if t > 1e6 { format!("{what}: {:.0} of {:.0} MB", d / 1e6, t / 1e6) } else { what.to_owned() };
            send(News::Step(n, (d / t.max(1.0)) as f32, size));
        }
    });
    if let Some(p) = problem { return Err(p); }
    ended?;

    send(News::Step(7, -1.0, "Checking that everything works, without a sound".into()));
    let mut cmd = her(&py, &h);
    cmd.args(["-B", "check.py"]);
    let mut bad = Vec::new();
    let _ = run(cmd, stop, false, |line| if let Ok(v) = serde_json::from_str::<Value>(line) {
        if v["ok"] == false { bad.push((v["check"].as_str().unwrap_or("").to_owned(), v["detail"].as_str().unwrap_or("").to_owned())); }
    });
    stop.check()?;
    for (what, detail) in bad {
        if matches!(what.as_str(), "microphone" | "speakers") { send(News::Note(format!("No {what} found. Plug one in before you talk to her."))); } else { return Err(format!("The {what} check failed. {detail}")); }
    }
    finish(&h, c)
}

/// Her program, from the newest release. The old one is only replaced once the new one is complete.
fn program(h: &Path, stop: &Stop, send: &dyn Fn(News)) -> Try<()> {
    let base = format!("{REPO}/releases/latest/download");
    #[cfg(feature = "local-test")]
    let base = std::env::var("REZILON_SOURCE").unwrap_or(base);
    let web = ureq::Agent::new_with_config(ureq::Agent::config_builder().timeout_connect(Some(Duration::from_secs(20))).timeout_global(Some(Duration::from_secs(900))).build());
    let about = web.get(format!("{base}/version.json")).call().map_err(say("Couldn't reach Rezilon's page. Is this PC online?"))?.body_mut().read_to_string().map_err(say("Couldn't read the version"))?;
    let about: Value = serde_json::from_str(&about).map_err(say("Couldn't read the version"))?;
    let (Some(size), Some(sha)) = (about["size"].as_u64(), about["sha256"].as_str()) else { return Err("The version information is incomplete.".into()) };
    let mut from = web.get(format!("{base}/app.zip")).call().map_err(say("Couldn't download the program"))?.into_body().into_reader();
    let (mut all, mut block) = (Vec::with_capacity(size as usize), vec![0u8; 1 << 17]);
    loop {
        stop.check()?;
        let n = from.read(&mut block).map_err(say("The download stopped"))?;
        if n == 0 { break; }
        all.extend_from_slice(&block[..n]);
        if all.len() as u64 > size { return Err("The program file is bigger than it should be.".into()); }
        send(News::Step(0, all.len() as f32 / size as f32, "Getting the program".into()));
    }
    if Sha256::digest(&all).iter().map(|b| format!("{b:02x}")).collect::<String>() != sha { return Err("The program file arrived damaged. Try again.".into()); }
    let (new, old, app) = (h.join("app.new"), h.join("app.old"), h.join("app"));
    let _ = fs::remove_dir_all(&new);
    zip::ZipArchive::new(std::io::Cursor::new(all)).and_then(|mut z| z.extract(&new)).map_err(say("Couldn't unpack the program"))?;
    let _ = fs::remove_dir_all(&old);
    if app.exists() { fs::rename(&app, &old).map_err(say("Couldn't replace the old version. Close Rezilon and try again"))?; }
    fs::rename(&new, &app).map_err(|e| { let _ = fs::rename(&old, &app); format!("Couldn't put the new version in place: {e}") })?;
    let _ = fs::remove_dir_all(&old);
    Ok(())
}

fn her(py: &Path, h: &Path) -> Command {
    let mut c = Command::new(py);
    c.current_dir(h.join("app")).env("REZILON_HOME", h).env("PYTHONUTF8", "1").env_remove("PYTHONPATH").env_remove("PYTHONHOME");
    c
}

fn run(mut cmd: Command, stop: &Stop, errors: bool, mut line: impl FnMut(&str)) -> Try<()> {
    stop.check()?;
    let name = Path::new(cmd.get_program()).file_name().unwrap_or_default().to_string_lossy().into_owned();
    cmd.creation_flags(NO_WINDOW).stdin(Stdio::null()).stdout(if errors { Stdio::null() } else { Stdio::piped() }).stderr(if errors { Stdio::piped() } else { Stdio::null() });
    let mut child = cmd.spawn().map_err(|e| format!("Couldn't start {name}: {e}"))?;
    let out: Box<dyn Read + Send> = if errors { Box::new(child.stderr.take().unwrap()) } else { Box::new(child.stdout.take().unwrap()) };
    *stop.child.lock().unwrap() = Some(child);
    if stop.check().is_err() { stop.now(); }
    let mut from = BufReader::new(out);
    let mut raw = Vec::new();
    while from.read_until(b'\n', &mut raw).is_ok_and(|n| n > 0) { line(String::from_utf8_lossy(&raw).trim_end()); raw.clear(); }
    let mut child = stop.child.lock().unwrap().take().unwrap();
    let ended = child.wait().map_err(|e| e.to_string())?;
    stop.check()?;
    if ended.success() { Ok(()) } else { Err(format!("{name} stopped with a problem ({}).", ended.code().unwrap_or(-1))) }
}

fn ollama_up(stop: &Stop) -> Try<()> {
    let answers = || std::net::TcpStream::connect_timeout(&([127, 0, 0, 1], 11434).into(), Duration::from_millis(500)).is_ok();
    if answers() { return Ok(()); }
    Command::new(ollama().ok_or("Ollama isn't installed.")?).arg("serve").creation_flags(NO_WINDOW).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).spawn().map_err(say("Couldn't start Ollama"))?;
    for _ in 0..60 { stop.check()?; if answers() { return Ok(()); } std::thread::sleep(Duration::from_millis(500)); }
    Err("Ollama didn't start. Open it once from the Start menu, then press Try again.".into())
}

// --- shortcuts, and the line in "Installed apps" ---
fn known(var: &str, rest: &str) -> PathBuf {
    #[cfg(feature = "local-test")]
    if std::env::var_os("REZILON_HOME").is_some() { return home().join("shortcuts").join(rest.rsplit('\\').next().unwrap_or("x")); }
    PathBuf::from(std::env::var_os(var).unwrap_or_default()).join(rest)
}
fn start_menu() -> PathBuf { known("APPDATA", r"Microsoft\Windows\Start Menu\Programs\Rezilon") }
fn startup() -> PathBuf { known("APPDATA", r"Microsoft\Windows\Start Menu\Programs\Startup").join("Rezilon.lnk") }
pub fn starts_with_windows() -> bool { startup().exists() && ours(&startup()) }

/// Whether a shortcut leads into Rezilon's own folder. One that leads anywhere else belongs to something else, and is never touched.
fn ours(at: &Path) -> bool {
    let target = unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        (|| -> windows::core::Result<String> {
            let l: IShellLinkW = CoCreateInstance(&ShellLink, None, CLSCTX_INPROC_SERVER)?;
            l.cast::<IPersistFile>()?.Load(&HSTRING::from(at), STGM_READ)?;
            let mut to = [0u16; 1024];
            l.GetPath(&mut to, std::ptr::null_mut(), 0)?;
            Ok(String::from_utf16_lossy(&to[..to.iter().position(|c| *c == 0).unwrap_or(0)]))
        })().unwrap_or_default()
    };
    Path::new(&target.to_lowercase()).starts_with(home().to_string_lossy().to_lowercase())
}
fn drop_ours(at: &Path) { if at.exists() && ours(at) { let _ = fs::remove_file(at); } }
fn desktop() -> PathBuf {
    use windows::Win32::UI::Shell::{FOLDERID_Desktop, SHGetKnownFolderPath, KF_FLAG_DEFAULT};
    let usual = known("USERPROFILE", "Desktop");
    if cfg!(feature = "local-test") { return usual.join("Rezilon.lnk"); }
    unsafe { SHGetKnownFolderPath(&FOLDERID_Desktop, KF_FLAG_DEFAULT, None).ok().and_then(|p| { let s = p.to_string().ok(); CoTaskMemFree(Some(p.0 as *const _)); s }) }.map_or(usual, PathBuf::from).join("Rezilon.lnk")
}

fn shortcut(at: &Path, target: &Path, args: &str, folder: &Path, icon: &Path) -> Try<()> {
    if at.exists() && !ours(at) { return Ok(()); }
    if let Some(d) = at.parent() { fs::create_dir_all(d).map_err(say("Couldn't make a shortcut"))?; }
    unsafe {
        let _ = CoInitializeEx(None, COINIT_APARTMENTTHREADED);
        (|| -> windows::core::Result<()> {
            let l: IShellLinkW = CoCreateInstance(&ShellLink, None, CLSCTX_INPROC_SERVER)?;
            l.SetPath(&HSTRING::from(target))?; l.SetArguments(&HSTRING::from(args))?; l.SetWorkingDirectory(&HSTRING::from(folder))?; l.SetIconLocation(&HSTRING::from(icon), 0)?;
            l.cast::<IPersistFile>()?.Save(&HSTRING::from(at), true)
        })().map_err(say("Couldn't make a shortcut"))
    }
}

fn finish(h: &Path, c: &Choice) -> Try<()> {
    let (exe, app, icon) = (h.join(r"venv\Scripts\Rezilon.exe"), h.join("app"), h.join(r"app\ui\rezilon.ico"));
    fs::create_dir_all(h.join("data")).map_err(say("Couldn't make her data folder"))?;
    let (menu, all) = (start_menu(), [(desktop(), "cafe_app.py", c.desktop), (startup(), "cafe_app.py --quiet", c.startup)]);
    shortcut(&menu.join("Rezilon.lnk"), &exe, "cafe_app.py", &app, &icon)?;
    shortcut(&menu.join("Rezilon data.lnk"), &h.join("data"), "", h, &icon)?;
    for (at, args, wanted) in all { if wanted { shortcut(&at, &exe, args, &app, &icon)?; } else { drop_ours(&at); } }
    let (me, copy) = (std::env::current_exe().map_err(|e| e.to_string())?, h.join("Uninstall.exe"));
    if me != copy { fs::copy(&me, &copy).map_err(say("Couldn't save the uninstaller"))?; }
    if cfg!(feature = "local-test") { return Ok(()); }
    let (k, _) = winreg::RegKey::predef(winreg::enums::HKEY_CURRENT_USER).create_subkey(UNINSTALL).map_err(say("Couldn't add Rezilon to Installed apps"))?;
    for (name, value) in [("DisplayName", "Rezilon".to_owned()), ("DisplayIcon", icon.display().to_string()), ("Publisher", "balbuties".into()), ("URLInfoAbout", REPO.into()), ("DisplayVersion", env!("CARGO_PKG_VERSION").into()),
        ("InstallLocation", h.display().to_string()), ("UninstallString", format!("\"{}\" --uninstall", copy.display()))] { k.set_value(name, &value).map_err(|e| e.to_string())?; }
    k.set_value("NoModify", &1u32).and_then(|_| k.set_value("NoRepair", &1u32)).map_err(|e| e.to_string())
}

pub fn start_her() -> Try<()> {
    let h = home();
    Command::new(h.join(r"venv\Scripts\Rezilon.exe")).arg("cafe_app.py").current_dir(h.join("app")).spawn().map(|_| ()).map_err(say("Couldn't start her"))
}

/// Closes a Rezilon that runs from this very folder. Any other program, even one with the same name, is left alone.
fn close_her() -> Try<()> {
    use windows::Win32::{Foundation::CloseHandle, System::{Diagnostics::ToolHelp::*, Threading::*}};
    let mine = home().join("venv").to_string_lossy().to_lowercase() + "\\";
    unsafe {
        let snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0).map_err(|e| e.to_string())?;
        let mut e = PROCESSENTRY32W { dwSize: size_of::<PROCESSENTRY32W>() as u32, ..Default::default() };
        let mut more = Process32FirstW(snap, &mut e).is_ok();
        while more {
            if let Ok(p) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | PROCESS_SYNCHRONIZE, false, e.th32ProcessID) {
                let (mut name, mut n) = ([0u16; 1024], 1024u32);
                if QueryFullProcessImageNameW(p, PROCESS_NAME_WIN32, windows::core::PWSTR(name.as_mut_ptr()), &mut n).is_ok() && String::from_utf16_lossy(&name[..n as usize]).to_lowercase().starts_with(&mine) {
                    let _ = TerminateProcess(p, 0);
                    WaitForSingleObject(p, 5000);
                }
                let _ = CloseHandle(p);
            }
            more = Process32NextW(snap, &mut e).is_ok();
        }
        let _ = CloseHandle(snap);
    }
    Ok(())
}

// --- removing ---
/// Takes away what the setup made, by name. What she remembers stays unless you say otherwise. Ollama is yours, so it stays too.
pub fn remove(data_too: bool) -> Try<()> {
    let h = home();
    close_her()?;
    for d in ["app", "app.new", "app.old", "venv", "python", "models", "body", "tools", "cache"] {
        let d = h.join(d);
        if d.exists() { fs::remove_dir_all(&d).map_err(|e| format!("Couldn't remove {}: {e}", d.display()))?; }
    }
    if data_too { let _ = fs::remove_dir_all(h.join("data")); }
    for f in ["Rezilon.lnk", "Rezilon data.lnk"] { drop_ours(&start_menu().join(f)); }
    let _ = fs::remove_dir(start_menu());
    drop_ours(&startup());
    drop_ours(&desktop());
    if !cfg!(feature = "local-test") { let _ = winreg::RegKey::predef(winreg::enums::HKEY_CURRENT_USER).delete_subkey_all(UNINSTALL); }
    // A running program can't delete itself, but it can be moved to the temporary folder, which Windows cleans up.
    let me = h.join("Uninstall.exe");
    if fs::remove_file(&me).is_err() { let _ = fs::rename(&me, std::env::temp_dir().join(format!("rezilon-uninstall-{}.old", std::process::id()))); }
    let _ = fs::remove_dir(&h);      // only if it is empty
    Ok(())
}

#[allow(dead_code)]
pub fn log(text: &str) { if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(home().join("setup.log")) { let _ = writeln!(f, "{text}"); } }
