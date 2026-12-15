//! Sovereign for Windows: a window around the bundled, independent Library.
//!
//! It does what the Mac app does (desktop/macos/Sources/Sovereign/main.swift):
//! start the bundled Python with the Library on 127.0.0.1, read the one-time
//! address it prints, show only that address in a private WebView2, offer the
//! system folder and save dialogs, keep sharing running quietly from the system
//! tray when the window closes, and stop the Library cleanly on Quit Sovereign.
//! The Library stops cleanly when its standard input closes; a job object ends
//! it if this process dies first.

#![windows_subsystem = "windows"]

use std::cell::RefCell;
use std::io::{BufRead, BufReader, Read};
use std::os::windows::io::AsRawHandle;
use std::os::windows::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::mpsc;
use std::sync::Mutex;

use webview2_com::Microsoft::Web::WebView2::Win32::*;
use webview2_com::*;
use windows::core::{w, Interface, BOOL, HSTRING, PCWSTR, PWSTR};
use windows::Win32::Foundation::*;
use windows::Win32::Graphics::Gdi::*;
use windows::Win32::System::Com::*;
use windows::Win32::System::JobObjects::*;
use windows::Win32::System::LibraryLoader::GetModuleHandleW;
use windows::Win32::System::Registry::*;
use windows::Win32::System::Threading::{CreateMutexW, CREATE_NO_WINDOW};
use windows::Win32::UI::HiDpi::GetDpiForWindow;
use windows::Win32::UI::Shell::Common::COMDLG_FILTERSPEC;
use windows::Win32::UI::Shell::*;
use windows::Win32::UI::WindowsAndMessaging::*;

const CLASS: PCWSTR = w!("Foxlight.Sovereign.Window");
const ISOLATED_CLASS: PCWSTR = w!("Foxlight.Sovereign.IsolatedWindow");
const WM_LIBRARY_READY: u32 = WM_APP + 1;
const WM_LIBRARY_EXITED: u32 = WM_APP + 2;
/// A dialog the page asked for, shown from the window's own message loop.
const WM_DIALOG: u32 = WM_APP + 3;
/// System tray icon notifications (left-click to reopen, right-click for menu).
const WM_TRAY: u32 = WM_APP + 4;
/// Posted by a second launch to restore the existing hidden or minimized window.
const WM_SHOW_WINDOW: u32 = WM_APP + 5;
const TRAY_ICON_ID: u32 = 1;
const MENU_OPEN: usize = 1001;
const MENU_NOTE: usize = 1002;
const MENU_QUIT: usize = 1003;
const TRAY_TOOLTIP: &str = "Sovereign \u{00b7} Model Library";
const RUN_KEY: PCWSTR = w!("Software\\Microsoft\\Windows\\CurrentVersion\\Run");
const RUN_VALUE: PCWSTR = w!("Sovereign");
const QUIT_TIMER: usize = 1;
const QUIT_WAIT_MS: u32 = 30_000;
/// Puts the plain title back a while after a save finished.
const TITLE_TIMER: usize = 2;
const TITLE_WAIT_MS: u32 = 15_000;
/// Shows guidance if the bundled Library takes longer than expected to open.
const STARTUP_TIMER: usize = 3;
const STARTUP_WAIT_MS: u32 = 30_000;
/// Polls child exit briefly if stdout closes before the process handle signals.
const REAP_TIMER: usize = 4;
const REAP_WAIT_MS: u32 = 100;
const TITLE: &str = "Sovereign";
const STARTUP_LIMIT: usize = 4096;
const OPENING: &str = "Opening your Library\u{2026}";
const OPENING_SLOW: &str = "Opening is taking longer than expected. You can close this window \
safely; your saved copies are kept.";
const STOPPED: &str = "Sovereign stopped. Your saved copies are kept. Reopen the application to \
continue. Another running copy may already own this storage.";
const NO_RUNTIME: &str = "The bundled runtime is missing. Reinstall Sovereign.";
const NO_START: &str = "Sovereign could not start its bundled runtime. Reinstall the application.";
const NO_WEBVIEW: &str = "Sovereign needs the Microsoft Edge WebView2 Runtime, which is part of \
Windows 11. It is missing on this computer.\n\nOpen Microsoft's download page now? Install the \
Evergreen Runtime, then open Sovereign again.";
const WEBVIEW_DOWNLOAD: &str = "https://developer.microsoft.com/microsoft-edge/webview2/";
/// The page asks for folders through the same bridge the Mac app provides
/// (window.webkit.messageHandlers.<name>.postMessage, answered with a promise).
const BRIDGE: &str = r#"(() => {
  if (window.top !== window || !window.chrome || !window.chrome.webview) return;
  const webview = window.chrome.webview, pending = new Map();
  let next = 0;
  webview.addEventListener('message', (event) => {
    const reply = event.data, waiting = pending.get(reply && reply.id);
    if (!waiting) return;
    pending.delete(reply.id);
    if (reply.error) waiting.reject(new Error(reply.error));
    else waiting.resolve('result' in reply ? reply.result : reply.path);
  });
  const handler = (name) => ({ postMessage: (body) => new Promise((resolve, reject) => {
    const id = ++next;
    pending.set(id, { resolve, reject });
    webview.postMessage({ id, name, body });
  }) });
  Object.defineProperty(window, 'webkit', { value: Object.freeze({ messageHandlers: Object.freeze({
    chooseAdoptFolder: handler('chooseAdoptFolder'),
    chooseBackupFolder: handler('chooseBackupFolder'),
    chooseLibraryFolder: handler('chooseLibraryFolder'),
    startAtSignIn: handler('startAtSignIn'),
  }) }) });
})();"#;

/// The one-time address from the Library's startup line, for the UI thread.
static ADDRESS: Mutex<Option<String>> = Mutex::new(None);
/// Broadcast message sent by Explorer if the taskbar restarts.
static TASKBAR_CREATED: AtomicU32 = AtomicU32::new(0);

struct App {
    window: HWND,
    child: Option<Child>,
    stdin: Option<ChildStdin>,
    controller: Option<ICoreWebView2Controller>,
    webview: Option<ICoreWebView2>,
    base: Option<String>,
    message: Option<&'static str>,
    quitting: bool,
    tray_installed: bool,
    allow_autostart: bool,
    font: HFONT,
    /// Saves the person chose a place for that WebView2 has not finished.
    saves: Vec<Save>,
    /// The person asked to quit once those saves finish.
    quit_after_saves: bool,
    title: String,
}

/// One save in progress. WebView2 writes the file at the chosen path but only
/// counts it as saved once its state is Completed; closing WebView2 before then
/// cancels it and deletes the file, even at full size (skulk-desktop runs
/// 46398314519, 46403178594 and 46406400665).
struct Save {
    operation: ICoreWebView2DownloadOperation,
    what: &'static str,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum FolderKind {
    Library,
    Backup,
    Adopt,
}

/// Dialog work queued by WebView2 callbacks. Showing a modal dialog inside a
/// callback would run a nested message loop under it, which WebView2 does not
/// support, so the callback queues the work and returns.
enum Dialog {
    /// A save could not finish; say so, since WebView2's own download UI is hidden.
    Notice(String),
    Folder {
        id: u64,
        kind: FolderKind,
        reply: ICoreWebView2,
    },
    Save {
        args: ICoreWebView2DownloadStartingEventArgs,
        deferral: ICoreWebView2Deferral,
        name: &'static str,
        kind: &'static str,
        pattern: &'static str,
        extension: &'static str,
    },
}

thread_local! {
    static DIALOGS: RefCell<std::collections::VecDeque<Dialog>> =
        const { RefCell::new(std::collections::VecDeque::new()) };
}

fn queue_dialog(window: HWND, dialog: Dialog) {
    DIALOGS.with(|queue| queue.borrow_mut().push_back(dialog));
    unsafe {
        let _ = PostMessageW(Some(window), WM_DIALOG, WPARAM(0), LPARAM(0));
    }
}

/// Show the next queued dialog and complete the request that asked for it.
fn show_dialog(window: HWND) -> windows::core::Result<()> {
    let Some(dialog) = DIALOGS.with(|queue| queue.borrow_mut().pop_front()) else {
        return Ok(());
    };
    match dialog {
        Dialog::Notice(text) => {
            unsafe {
                MessageBoxW(
                    Some(window),
                    &HSTRING::from(text),
                    w!("Sovereign"),
                    MB_OK | MB_ICONWARNING,
                );
            }
            Ok(())
        }
        Dialog::Folder { id, kind, reply } => {
            let chosen = choose_folder(window, kind).map(|folder| {
                resolve_folder_path(&folder, kind)
                    .to_string_lossy()
                    .into_owned()
            });
            let message = serde_json::json!({ "id": id, "path": chosen });
            unsafe { reply.PostWebMessageAsJson(&HSTRING::from(message.to_string())) }
        }
        Dialog::Save {
            args,
            deferral,
            name,
            kind,
            pattern,
            extension,
        } => {
            let result = match choose_save_path(window, name, kind, pattern, extension) {
                Some(path) => unsafe {
                    args.SetResultFilePath(&HSTRING::from(path.as_os_str()))
                        .and_then(|()| args.SetHandled(true))
                        .and_then(|()| args.DownloadOperation())
                        .and_then(|operation| track_save(window, operation, kind))
                },
                None => unsafe { args.SetCancel(true) },
            };
            // Always release the download, even if setting its path failed.
            let completed = unsafe { deferral.Complete() };
            result.and(completed)
        }
    }
}

thread_local! {
    static APP: RefCell<Option<App>> = const { RefCell::new(None) };
}

fn with_app<T>(f: impl FnOnce(&mut App) -> T) -> Option<T> {
    APP.with(|cell| cell.borrow_mut().as_mut().map(f))
}

fn main() {
    let arguments: Vec<String> = std::env::args().collect();
    if arguments.iter().any(|a| a == "--check-webview2") {
        // For build checks: report the runtime without opening any window.
        std::process::exit(if webview_available() { 0 } else { 3 });
    }
    if arguments.iter().any(|a| a == "--remove-start-at-sign-in") {
        // Called by the MSI only on true uninstall, never during an upgrade.
        let _ = set_start_at_sign_in(false);
        return;
    }
    if run(&arguments).is_err() {
        fatal(
            "Sovereign could not open its window. Repair the Microsoft Edge WebView2 Runtime or \
             reinstall Sovereign. Your saved copies are kept.",
        );
    }
}

fn run(arguments: &[String]) -> windows::core::Result<()> {
    unsafe { CoInitializeEx(None, COINIT_APARTMENTTHREADED).ok()? };
    // One window per signed-in person for the default Library: a second launch
    // brings the first forward, even when hidden in the tray. Isolated
    // --data-directory runs skip the global mutex so they don't collide.
    let background = has_background_flag(arguments);
    let isolated = has_data_directory_flag(arguments);
    let _single = if isolated {
        None
    } else {
        let mutex = unsafe { CreateMutexW(None, true, w!("Local\\Foxlight.Sovereign.App"))? };
        if unsafe { GetLastError() } == ERROR_ALREADY_EXISTS {
            if !background {
                if let Ok(existing) = unsafe { FindWindowW(CLASS, PCWSTR::null()) } {
                    unsafe {
                        let _ = PostMessageW(Some(existing), WM_SHOW_WINDOW, WPARAM(0), LPARAM(0));
                        if IsIconic(existing).as_bool() {
                            let _ = ShowWindow(existing, SW_RESTORE);
                        } else {
                            let _ = ShowWindow(existing, SW_SHOW);
                        }
                        let _ = SetForegroundWindow(existing);
                    }
                }
            }
            return Ok(());
        }
        Some(mutex)
    };
    if !webview_available() {
        let answer = unsafe {
            MessageBoxW(
                None,
                &HSTRING::from(NO_WEBVIEW),
                w!("Sovereign"),
                MB_YESNO | MB_ICONWARNING,
            )
        };
        if answer == IDYES {
            open_external(WEBVIEW_DOWNLOAD);
        }
        return Ok(());
    }
    let taskbar_created = unsafe { RegisterWindowMessageW(w!("TaskbarCreated")) };
    TASKBAR_CREATED.store(taskbar_created, Ordering::Relaxed);
    let window = create_window(isolated)?;
    let tray_installed = install_tray_icon(window);
    let allow_autostart = !has_data_directory_flag(arguments);
    let font = message_font();
    APP.with(|cell| {
        *cell.borrow_mut() = Some(App {
            window,
            child: None,
            stdin: None,
            controller: None,
            webview: None,
            base: None,
            message: Some(OPENING),
            quitting: false,
            tray_installed,
            allow_autostart,
            font,
            saves: Vec::new(),
            quit_after_saves: false,
            title: TITLE.to_owned(),
        })
    });
    if !(background && tray_installed) {
        unsafe {
            let _ = ShowWindow(window, SW_SHOWDEFAULT);
            let _ = UpdateWindow(window);
        }
    }
    start_library(window, arguments);
    unsafe {
        let _ = SetTimer(Some(window), STARTUP_TIMER, STARTUP_WAIT_MS, None);
    }
    if create_webview(window).is_err() {
        let quitting = with_app(|app| {
            app.tray_installed = false;
            drop(app.stdin.take());
            app.quitting
        })
        .unwrap_or(false);
        remove_tray_icon(window);
        if !quitting {
            fatal(
                "Sovereign could not open its window. Repair the Microsoft Edge WebView2 Runtime \
                 or reinstall Sovereign. Your saved copies are kept.",
            );
        }
        return Ok(());
    }
    let mut message = MSG::default();
    unsafe {
        while GetMessageW(&mut message, None, 0, 0).as_bool() {
            let _ = TranslateMessage(&message);
            DispatchMessageW(&message);
        }
    }
    Ok(())
}

fn webview_available() -> bool {
    if std::env::var_os("SOVEREIGN_TEST_WEBVIEW2_MISSING").is_some() {
        return false;
    }
    let mut version = PWSTR::null();
    let found =
        unsafe { GetAvailableCoreWebView2BrowserVersionString(PCWSTR::null(), &mut version) };
    let version = take_pwstr(version);
    found.is_ok() && !version.is_empty()
}

fn install_directory() -> Option<PathBuf> {
    std::env::current_exe()
        .ok()?
        .parent()
        .map(Path::to_path_buf)
}

/// Start the bundled Python with the Library; never the person's own Python.
fn start_library(window: HWND, arguments: &[String]) {
    let Some(root) = install_directory() else {
        return show_message(NO_RUNTIME);
    };
    let python = root.join("python").join("python.exe");
    let site = root.join("site-packages");
    if !python.is_file() || !site.is_dir() {
        return show_message(NO_RUNTIME);
    }
    let mut command = Command::new(&python);
    // Isolated (-I) ignores PYTHON* variables, user packages and the working
    // folder; -B never writes bytecode into the install folder.
    command.args([
        "-I",
        "-B",
        "-c",
        "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));\
         runpy.run_module('foxlight_preservation_library.desktop',run_name='__main__')",
    ]);
    command.arg(&site);
    command.args(["--no-browser", "--stop-on-input-close"]);
    if let Some(index) = arguments.iter().position(|a| a == "--data-directory") {
        if let Some(path) = arguments.get(index + 1) {
            if Path::new(path).is_absolute() {
                command.arg("--home").arg(path);
            }
        }
    }
    command
        .current_dir(&root)
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .creation_flags(CREATE_NO_WINDOW.0);
    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(_) => return show_message(NO_START),
    };
    end_with_this_process(&child);
    let stdin = child.stdin.take();
    let stdout = child.stdout.take();
    with_app(|app| {
        app.child = Some(child);
        app.stdin = stdin;
    });
    let handle = window.0 as isize;
    if let Some(stdout) = stdout {
        std::thread::spawn(move || read_startup(stdout, handle));
    }
}

/// A job object ends the Library if this process dies without closing it.
fn end_with_this_process(child: &Child) {
    unsafe {
        let Ok(job) = CreateJobObjectW(None, PCWSTR::null()) else {
            return;
        };
        let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
        // The Library and its ordinary children still end with Sovereign.
        // An explicitly opened Skulk Desktop owns its own runtime and must
        // survive closing this window. Only that launch asks to break away.
        limits.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK;
        let set = SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            &limits as *const _ as *const core::ffi::c_void,
            std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        );
        if set.is_err() || AssignProcessToJobObject(job, HANDLE(child.as_raw_handle())).is_err() {
            let _ = CloseHandle(job);
        }
        // Otherwise the handle stays open for the life of this process.
    }
}

/// Read one bounded startup line, then drain output until the Library exits.
fn read_startup(stdout: impl Read, window: isize) {
    let mut reader = BufReader::new(stdout);
    let mut line = Vec::new();
    let found = reader
        .by_ref()
        .take(STARTUP_LIMIT as u64)
        .read_until(b'\n', &mut line)
        .ok()
        .and_then(|_| std::str::from_utf8(&line).ok())
        .and_then(|text| text.trim_end().strip_prefix("Sovereign: "))
        .filter(|address| valid_address(address))
        .map(str::to_owned);
    let window = HWND(window as *mut core::ffi::c_void);
    if let Some(address) = found {
        *ADDRESS.lock().unwrap() = Some(address);
        unsafe {
            let _ = PostMessageW(Some(window), WM_LIBRARY_READY, WPARAM(0), LPARAM(0));
        }
    }
    let _ = std::io::copy(&mut reader, &mut std::io::sink());
    unsafe {
        let _ = PostMessageW(Some(window), WM_LIBRARY_EXITED, WPARAM(0), LPARAM(0));
    }
}

/// Exactly http://127.0.0.1:<port>/s/<64 lowercase hex>/
fn valid_address(address: &str) -> bool {
    let Some(rest) = address.strip_prefix("http://127.0.0.1:") else {
        return false;
    };
    let Some((port, path)) = rest.split_once('/') else {
        return false;
    };
    let ticket = path.strip_prefix("s/").and_then(|p| p.strip_suffix('/'));
    !port.is_empty()
        && port.len() <= 5
        && port.bytes().all(|b| b.is_ascii_digit())
        && port.parse::<u16>().is_ok_and(|p| p > 0)
        && ticket.is_some_and(|t| {
            t.len() == 64 && t.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
        })
}

/// Only the Library's own pages: same origin, under its ticket path, with no
/// path traversal or userinfo tricks.
fn permitted(base: &str, uri: &str) -> bool {
    let before_fragment = uri.split('#').next().unwrap_or(uri);
    let path_part = before_fragment.split('?').next().unwrap_or(before_fragment);
    let lower = path_part.to_ascii_lowercase();
    if lower.contains('\\')
        || lower.contains("%2e")
        || lower.contains("/../")
        || lower.ends_with("/..")
    {
        return false;
    }
    if let Some(rest) = path_part.strip_prefix("http://") {
        let authority = rest.split('/').next().unwrap_or(rest);
        if authority.contains('@') {
            return false;
        }
    }
    path_part == base || path_part == base.trim_end_matches('/') || path_part.starts_with(base)
}

fn create_window(isolated: bool) -> windows::core::Result<HWND> {
    let class_name = if isolated { ISOLATED_CLASS } else { CLASS };
    unsafe {
        let instance: HINSTANCE = GetModuleHandleW(None)?.into();
        let class = WNDCLASSW {
            style: CS_HREDRAW | CS_VREDRAW,
            lpfnWndProc: Some(window_procedure),
            hInstance: instance,
            hIcon: LoadIconW(Some(instance), PCWSTR(1 as _)).unwrap_or_default(),
            hCursor: LoadCursorW(None, IDC_ARROW)?,
            hbrBackground: GetSysColorBrush(COLOR_WINDOW),
            lpszClassName: class_name,
            ..Default::default()
        };
        if RegisterClassW(&class) == 0 {
            return Err(windows::core::Error::from_thread());
        }
        let window = CreateWindowExW(
            WINDOW_EX_STYLE::default(),
            class_name,
            w!("Sovereign"),
            WS_OVERLAPPEDWINDOW,
            CW_USEDEFAULT,
            CW_USEDEFAULT,
            1180,
            820,
            None,
            None,
            Some(instance),
            None,
        )?;
        // Size for this monitor's scale; the default above is at 100%.
        let scale = GetDpiForWindow(window).max(96) as i32;
        let _ = SetWindowPos(
            window,
            None,
            0,
            0,
            1180 * scale / 96,
            820 * scale / 96,
            SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE,
        );
        Ok(window)
    }
}

fn message_font() -> HFONT {
    unsafe {
        let mut metrics = NONCLIENTMETRICSW {
            cbSize: std::mem::size_of::<NONCLIENTMETRICSW>() as u32,
            ..Default::default()
        };
        let read = SystemParametersInfoW(
            SPI_GETNONCLIENTMETRICS,
            metrics.cbSize,
            Some(&mut metrics as *mut _ as *mut core::ffi::c_void),
            SYSTEM_PARAMETERS_INFO_UPDATE_FLAGS(0),
        );
        if read.is_ok() {
            metrics.lfMessageFont.lfHeight = metrics.lfMessageFont.lfHeight * 4 / 3;
            CreateFontIndirectW(&metrics.lfMessageFont)
        } else {
            HFONT::default()
        }
    }
}

fn create_webview(window: HWND) -> windows::core::Result<()> {
    // A private browser profile that keeps nothing between runs (InPrivate),
    // like the Mac app's non-persistent store. Its folder is never the Library.
    let profile = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir)
        .join("Foxlight")
        .join("Sovereign WebView2");
    let profile = HSTRING::from(profile.as_os_str());
    let (sender, receiver) = mpsc::channel();
    CreateCoreWebView2EnvironmentCompletedHandler::wait_for_async_operation(
        Box::new(move |handler| unsafe {
            CreateCoreWebView2EnvironmentWithOptions(PCWSTR::null(), &profile, None, &handler)
                .map_err(webview2_com::Error::WindowsError)
        }),
        Box::new(move |result, environment| {
            result?;
            let _ = sender.send(environment);
            Ok(())
        }),
    )
    .map_err(as_windows_error)?;
    let environment = receiver
        .recv()
        .map_err(|_| windows::core::Error::from(E_UNEXPECTED))?
        .ok_or_else(|| windows::core::Error::from(E_POINTER))?;
    let environment: ICoreWebView2Environment10 = environment.cast()?;
    let options = unsafe { environment.CreateCoreWebView2ControllerOptions()? };
    unsafe { options.SetIsInPrivateModeEnabled(true)? };
    let (sender, receiver) = mpsc::channel();
    CreateCoreWebView2ControllerCompletedHandler::wait_for_async_operation(
        Box::new(move |handler| unsafe {
            environment
                .CreateCoreWebView2ControllerWithOptions(window, &options, &handler)
                .map_err(webview2_com::Error::WindowsError)
        }),
        Box::new(move |result, controller| {
            result?;
            let _ = sender.send(controller);
            Ok(())
        }),
    )
    .map_err(as_windows_error)?;
    let controller = receiver
        .recv()
        .map_err(|_| windows::core::Error::from(E_UNEXPECTED))?
        .ok_or_else(|| windows::core::Error::from(E_POINTER))?;
    let webview = unsafe { controller.CoreWebView2()? };
    unsafe {
        let settings = webview.Settings()?;
        settings.SetAreDevToolsEnabled(false)?;
        settings.SetIsStatusBarEnabled(false)?;
        settings.SetIsWebMessageEnabled(true)?;
        controller.SetIsVisible(false)?;
        webview.AddScriptToExecuteOnDocumentCreated(&HSTRING::from(BRIDGE), None)?;
    }
    watch_navigation(&webview)?;
    watch_messages(&webview, window)?;
    watch_downloads(&webview, window)?;
    allow_repeated_saves(&webview)?;
    with_app(|app| {
        app.controller = Some(controller);
        app.webview = Some(webview);
    });
    resize(window);
    // The address may already have arrived while the browser was starting.
    show_library();
    Ok(())
}

fn as_windows_error(error: webview2_com::Error) -> windows::core::Error {
    match error {
        webview2_com::Error::WindowsError(error) => error,
        _ => windows::core::Error::from(E_FAIL),
    }
}

fn current_base() -> Option<String> {
    with_app(|app| app.base.clone()).flatten()
}

fn watch_navigation(webview: &ICoreWebView2) -> windows::core::Result<()> {
    let mut token = 0i64;
    let handler = NavigationStartingEventHandler::create(Box::new(|_, args| {
        let Some(args) = args else { return Ok(()) };
        let mut uri = PWSTR::null();
        unsafe { args.Uri(&mut uri)? };
        let uri = take_pwstr(uri);
        if current_base().is_some_and(|base| permitted(&base, &uri)) {
            return Ok(());
        }
        unsafe { args.SetCancel(true)? };
        let mut user = BOOL::default();
        unsafe { args.IsUserInitiated(&mut user)? };
        if user.as_bool() && uri.starts_with("https://") {
            open_external(&uri);
        }
        Ok(())
    }));
    unsafe { webview.add_NavigationStarting(&handler, &mut token)? };
    // Links meant for a new window open in the default browser instead.
    let handler = NewWindowRequestedEventHandler::create(Box::new(|_, args| {
        let Some(args) = args else { return Ok(()) };
        unsafe { args.SetHandled(true)? };
        let mut uri = PWSTR::null();
        unsafe { args.Uri(&mut uri)? };
        let uri = take_pwstr(uri);
        let mut user = BOOL::default();
        unsafe { args.IsUserInitiated(&mut user)? };
        if user.as_bool() && uri.starts_with("https://") {
            open_external(&uri);
        }
        Ok(())
    }));
    unsafe { webview.add_NewWindowRequested(&handler, &mut token)? };
    Ok(())
}

fn watch_messages(webview: &ICoreWebView2, window: HWND) -> windows::core::Result<()> {
    let mut token = 0i64;
    let handler = WebMessageReceivedEventHandler::create(Box::new(move |sender, args| {
        let (Some(sender), Some(args)) = (sender, args) else {
            return Ok(());
        };
        let mut source = PWSTR::null();
        unsafe { args.Source(&mut source)? };
        let source = take_pwstr(source);
        let mut json = PWSTR::null();
        unsafe { args.WebMessageAsJson(&mut json)? };
        let json = take_pwstr(json);
        let Ok(message) = serde_json::from_str::<serde_json::Value>(&json) else {
            return Ok(());
        };
        let Some(id) = message.get("id").and_then(serde_json::Value::as_u64) else {
            return Ok(());
        };
        let name = message
            .get("name")
            .and_then(serde_json::Value::as_str)
            .unwrap_or("");
        let body = message.get("body").and_then(serde_json::Value::as_object);
        let allowed = current_base().is_some_and(|base| permitted(&base, &source));
        if name == "startAtSignIn" {
            let allow_autostart = with_app(|app| app.allow_autostart).unwrap_or(false);
            let reply = if !allowed {
                serde_json::json!({ "id": id, "error": "Native actions are available only from Sovereign." })
            } else {
                handle_start_at_sign_in(id, body, allow_autostart)
            };
            unsafe { sender.PostWebMessageAsJson(&HSTRING::from(reply.to_string()))? };
            return Ok(());
        }
        let empty = body.is_some_and(|b| b.is_empty());
        let folder_kind = match name {
            "chooseLibraryFolder" => Some(FolderKind::Library),
            "chooseBackupFolder" => Some(FolderKind::Backup),
            "chooseAdoptFolder" => Some(FolderKind::Adopt),
            _ => None,
        };
        let Some(kind) = folder_kind else {
            let refusal = serde_json::json!({ "id": id, "error": "Folder selection is available only from Sovereign." });
            unsafe { sender.PostWebMessageAsJson(&HSTRING::from(refusal.to_string()))? };
            return Ok(());
        };
        if !empty || !allowed {
            let refusal = serde_json::json!({ "id": id, "error": "Folder selection is available only from Sovereign." });
            unsafe { sender.PostWebMessageAsJson(&HSTRING::from(refusal.to_string()))? };
        } else {
            queue_dialog(
                window,
                Dialog::Folder {
                    id,
                    kind,
                    reply: sender,
                },
            );
        }
        Ok(())
    }));
    unsafe { webview.add_WebMessageReceived(&handler, &mut token)? };
    Ok(())
}

fn resolve_folder_path(chosen: &Path, kind: FolderKind) -> PathBuf {
    let (subfolder, marker) = match kind {
        FolderKind::Adopt => return chosen.to_path_buf(),
        FolderKind::Library => ("Sovereign Library", ".sovereign-library.json"),
        FolderKind::Backup => ("Sovereign Backups", ".sovereign-backup.json"),
    };
    if chosen
        .file_name()
        .and_then(|name| name.to_str())
        .is_some_and(|name| name.eq_ignore_ascii_case(subfolder))
        || chosen.join(marker).is_file()
    {
        chosen.to_path_buf()
    } else {
        chosen.join(subfolder)
    }
}

fn choose_folder(window: HWND, kind: FolderKind) -> Option<PathBuf> {
    unsafe {
        let dialog: IFileOpenDialog =
            CoCreateInstance(&FileOpenDialog, None, CLSCTX_INPROC_SERVER).ok()?;
        let options = dialog.GetOptions().ok()?;
        dialog
            .SetOptions(options | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST)
            .ok()?;
        let title = match kind {
            FolderKind::Library => {
                w!("Choose a connected drive, network share or folder for model copies")
            }
            FolderKind::Backup => w!("Choose a connected drive or folder for backups"),
            FolderKind::Adopt => w!("Choose a local model folder to review"),
        };
        dialog.SetTitle(title).ok()?;
        dialog.Show(Some(window)).ok()?;
        let item = dialog.GetResult().ok()?;
        let path = take_pwstr(item.GetDisplayName(SIGDN_FILESYSPATH).ok()?);
        (!path.is_empty()).then(|| PathBuf::from(path))
    }
}

fn watch_downloads(webview: &ICoreWebView2, window: HWND) -> windows::core::Result<()> {
    let webview: ICoreWebView2_4 = webview.cast()?;
    let mut token = 0i64;
    let handler = DownloadStartingEventHandler::create(Box::new(move |_, args| {
        let Some(args) = args else { return Ok(()) };
        let allowed = unsafe {
            args.DownloadOperation().ok().is_some_and(|operation| {
                let mut uri = PWSTR::null();
                operation.Uri(&mut uri).is_ok()
                    && current_base().is_some_and(|base| permitted(&base, &take_pwstr(uri)))
            })
        };
        if !allowed {
            unsafe { args.SetCancel(true)? };
            return Ok(());
        }
        let mut suggested = PWSTR::null();
        unsafe { args.ResultFilePath(&mut suggested)? };
        let suggested = take_pwstr(suggested);
        // The same fixed names as the Mac app; no page text names the file.
        let (name, kind, pattern, extension) = if suggested.ends_with(".foxhandoff") {
            (
                "Sovereign-sharing.foxhandoff",
                "Sovereign sharing handoff",
                "*.foxhandoff",
                "foxhandoff",
            )
        } else {
            (
                "Sovereign-recovery.foxkit",
                "Sovereign recovery kit",
                "*.foxkit",
                "foxkit",
            )
        };
        // Hold the download until the save dialog has answered.
        let deferral = unsafe { args.GetDeferral()? };
        queue_dialog(
            window,
            Dialog::Save {
                args,
                deferral,
                name,
                kind,
                pattern,
                extension,
            },
        );
        Ok(())
    }));
    unsafe { webview.add_DownloadStarting(&handler, &mut token)? };
    Ok(())
}

fn choose_save_path(
    window: HWND,
    name: &str,
    kind: &str,
    pattern: &str,
    extension: &str,
) -> Option<PathBuf> {
    unsafe {
        let dialog: IFileSaveDialog =
            CoCreateInstance(&FileSaveDialog, None, CLSCTX_INPROC_SERVER).ok()?;
        let kind = HSTRING::from(kind);
        let pattern = HSTRING::from(pattern);
        let filter = [COMDLG_FILTERSPEC {
            pszName: PCWSTR(kind.as_ptr()),
            pszSpec: PCWSTR(pattern.as_ptr()),
        }];
        dialog.SetFileTypes(&filter).ok()?;
        dialog.SetDefaultExtension(&HSTRING::from(extension)).ok()?;
        dialog.SetFileName(&HSTRING::from(name)).ok()?;
        let options = dialog.GetOptions().ok()?;
        dialog
            .SetOptions(options | FOS_OVERWRITEPROMPT | FOS_FORCEFILESYSTEM)
            .ok()?;
        dialog.Show(Some(window)).ok()?;
        let item = dialog.GetResult().ok()?;
        let path = take_pwstr(item.GetDisplayName(SIGDN_FILESYSPATH).ok()?);
        (!path.is_empty()).then(|| PathBuf::from(path))
    }
}

/// Follow one chosen save until WebView2 finishes or stops it.
fn track_save(
    window: HWND,
    operation: ICoreWebView2DownloadOperation,
    kind: &'static str,
) -> windows::core::Result<()> {
    let what = if kind.ends_with("handoff") {
        "sharing file"
    } else {
        "recovery kit"
    };
    let mut token = 0i64;
    let handler = StateChangedEventHandler::create(Box::new(move |sender, _| {
        let Some(operation) = sender else {
            return Ok(());
        };
        let mut state = COREWEBVIEW2_DOWNLOAD_STATE::default();
        unsafe { operation.State(&mut state)? };
        if state == COREWEBVIEW2_DOWNLOAD_STATE_IN_PROGRESS {
            return Ok(());
        }
        let mut reason = COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_NONE;
        if state == COREWEBVIEW2_DOWNLOAD_STATE_INTERRUPTED {
            unsafe { operation.InterruptReason(&mut reason)? };
        }
        save_ended(
            window,
            what,
            state == COREWEBVIEW2_DOWNLOAD_STATE_COMPLETED,
            reason,
        );
        Ok(())
    }));
    unsafe { operation.add_StateChanged(&handler, &mut token)? };
    let handler = BytesReceivedChangedEventHandler::create(Box::new(move |_, _| {
        show_title(window);
        Ok(())
    }));
    unsafe { operation.add_BytesReceivedChanged(&handler, &mut token)? };
    with_app(|app| app.saves.push(Save { operation, what }));
    show_title(window);
    Ok(())
}

fn in_progress(operation: &ICoreWebView2DownloadOperation) -> bool {
    let mut state = COREWEBVIEW2_DOWNLOAD_STATE::default();
    unsafe { operation.State(&mut state) }.is_ok()
        && state == COREWEBVIEW2_DOWNLOAD_STATE_IN_PROGRESS
}

/// A save finished or stopped: update the title, explain a failure, and quit
/// if the person asked to once the saves were done.
fn save_ended(
    window: HWND,
    what: &'static str,
    saved: bool,
    reason: COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON,
) {
    let (quitting, quit_now) = with_app(|app| {
        app.saves.retain(|save| in_progress(&save.operation));
        (app.quitting, app.quit_after_saves && app.saves.is_empty())
    })
    .unwrap_or((true, false));
    if saved {
        set_title(
            window,
            &format!("{} saved \u{2014} {TITLE}", capitalised(what)),
        );
        unsafe {
            SetTimer(Some(window), TITLE_TIMER, TITLE_WAIT_MS, None);
        }
    } else {
        show_title(window);
        if !quitting && reason != COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_USER_CANCELED {
            queue_dialog(window, Dialog::Notice(save_failed(what, reason)));
        }
    }
    if quit_now {
        // Not from inside this WebView2 callback: quitting ends the browser.
        unsafe {
            let _ = PostMessageW(Some(window), WM_COMMAND, WPARAM(MENU_QUIT), LPARAM(0));
        }
    }
}

fn capitalised(text: &str) -> String {
    let mut characters = text.chars();
    characters
        .next()
        .map(|first| first.to_uppercase().chain(characters).collect())
        .unwrap_or_default()
}

/// Plain words for why a save stopped; WebView2's own download UI is hidden.
fn save_failed(what: &str, reason: COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON) -> String {
    let cause = match reason {
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_NO_SPACE => "The chosen drive is full.",
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_ACCESS_DENIED => {
            "Windows did not allow writing to that folder."
        }
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_NAME_TOO_LONG => {
            "The folder path or file name is too long."
        }
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_TOO_LARGE => {
            "The chosen drive cannot hold a file this large."
        }
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_BLOCKED_BY_POLICY
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_SECURITY_CHECK_FAILED
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_MALICIOUS => {
            "Windows security settings stopped the file."
        }
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_USER_SHUTDOWN => "Windows was shutting down.",
        COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_NETWORK_FAILED
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_NETWORK_TIMEOUT
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_NETWORK_DISCONNECTED
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_NETWORK_SERVER_DOWN
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_SERVER_FAILED
        | COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_SERVER_CONTENT_LENGTH_MISMATCH => {
            "The Library stopped sending it."
        }
        _ => "Windows reported a problem writing the file.",
    };
    format!(
        "Sovereign could not save the {what}. {cause}\n\nNo complete {what} was saved there. \
         Your Library is unchanged; save it again when ready."
    )
}

/// The window title shows saves in progress, since WebView2's download UI is hidden.
fn show_title(window: HWND) {
    let title = with_app(|app| {
        app.saves.retain(|save| in_progress(&save.operation));
        let (mut received, mut total) = (0i64, 0i64);
        for save in &app.saves {
            let (mut done, mut size) = (0i64, 0i64);
            unsafe {
                let _ = save.operation.BytesReceived(&mut done);
                let _ = save.operation.TotalBytesToReceive(&mut size);
            }
            received += done;
            total += size.max(0);
        }
        let what = match app.saves.as_slice() {
            [] => return TITLE.to_owned(),
            [save] => save.what,
            _ => "files",
        };
        let percent = if total > 0 {
            format!(" {}%", (received.clamp(0, total) * 100 / total))
        } else {
            String::new()
        };
        let then = if app.quit_after_saves {
            ", then quitting"
        } else {
            ""
        };
        format!("Saving {what}\u{2026}{percent}{then} \u{2014} {TITLE}")
    })
    .unwrap_or_else(|| TITLE.to_owned());
    set_title(window, &title);
}

fn set_title(window: HWND, title: &str) {
    let changed = with_app(|app| {
        let changed = app.title != title;
        app.title = title.to_owned();
        changed
    })
    .unwrap_or(false);
    if changed {
        unsafe {
            let _ = SetWindowTextW(window, &HSTRING::from(title));
        }
    }
}

/// WebView2 refuses a page's second download unless this permission is given,
/// and then shows nothing: a second save in one window opened no dialog until
/// the app restarted (skulk-desktop runs 46379580497, 46387457444, 46394832130).
/// Every download here still asks the person where to save it.
fn allow_repeated_saves(webview: &ICoreWebView2) -> windows::core::Result<()> {
    let mut token = 0i64;
    let handler = PermissionRequestedEventHandler::create(Box::new(|_, args| {
        let Some(args) = args else { return Ok(()) };
        let mut kind = COREWEBVIEW2_PERMISSION_KIND::default();
        unsafe { args.PermissionKind(&mut kind)? };
        if kind != COREWEBVIEW2_PERMISSION_KIND_MULTIPLE_AUTOMATIC_DOWNLOADS {
            return Ok(());
        }
        let mut uri = PWSTR::null();
        unsafe { args.Uri(&mut uri)? };
        let uri = take_pwstr(uri);
        if current_base().is_some_and(|base| library_origin(&base, &uri)) {
            unsafe { args.SetState(COREWEBVIEW2_PERMISSION_STATE_ALLOW)? };
        }
        Ok(())
    }));
    unsafe { webview.add_PermissionRequested(&handler, &mut token)? };
    Ok(())
}

/// A permission request names the page's origin, or a page under the ticket.
fn library_origin(base: &str, uri: &str) -> bool {
    let origin = base
        .strip_prefix("http://")
        .and_then(|rest| rest.split_once('/'))
        .map(|(host, _)| format!("http://{host}"));
    permitted(base, uri) || origin.is_some_and(|origin| uri.trim_end_matches('/') == origin)
}

/// Navigate once both the browser and the Library's address are ready.
fn show_library() {
    let Some(address) = ADDRESS.lock().unwrap().clone() else {
        return;
    };
    let ready = with_app(|app| {
        if app.base.is_some() || app.message == Some(STOPPED) {
            return None;
        }
        let webview = app.webview.clone()?;
        let controller = app.controller.clone()?;
        app.base = Some(address.clone());
        app.message = None;
        Some((webview, controller))
    })
    .flatten();
    if let Some((webview, controller)) = ready {
        unsafe {
            let _ = controller.SetIsVisible(true);
            let _ = webview.Navigate(&HSTRING::from(address));
            let _ = controller.MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
        }
    }
}

fn show_message(message: &'static str) {
    let window = with_app(|app| {
        app.message = Some(message);
        if let Some(controller) = &app.controller {
            unsafe {
                let _ = controller.SetIsVisible(false);
            }
        }
        app.window
    });
    if let Some(window) = window {
        unsafe {
            let _ = InvalidateRect(Some(window), None, true);
        }
    }
}

fn resize(window: HWND) {
    let controller = with_app(|app| app.controller.clone()).flatten();
    if let Some(controller) = controller {
        let mut bounds = RECT::default();
        unsafe {
            let _ = GetClientRect(window, &mut bounds);
            let _ = controller.SetBounds(bounds);
        }
    }
}

fn paint(window: HWND) {
    let (message, font) =
        with_app(|app| (app.message, app.font)).unwrap_or((None, HFONT::default()));
    unsafe {
        let mut paint = PAINTSTRUCT::default();
        let context = BeginPaint(window, &mut paint);
        let mut area = RECT::default();
        let _ = GetClientRect(window, &mut area);
        FillRect(context, &area, GetSysColorBrush(COLOR_WINDOW));
        if let Some(message) = message {
            let previous = SelectObject(context, font.into());
            SetBkMode(context, TRANSPARENT);
            SetTextColor(context, COLORREF(GetSysColor(COLOR_WINDOWTEXT)));
            let width = (area.right - area.left).min(560);
            let mut text: Vec<u16> = message.encode_utf16().collect();
            let mut bounds = RECT {
                left: (area.right - width) / 2,
                top: 0,
                right: (area.right + width) / 2,
                bottom: area.bottom,
            };
            let mut measure = bounds;
            DrawTextW(
                context,
                &mut text,
                &mut measure,
                DT_CALCRECT | DT_CENTER | DT_WORDBREAK,
            );
            bounds.top = ((area.bottom - (measure.bottom - measure.top)) / 2).max(0);
            DrawTextW(context, &mut text, &mut bounds, DT_CENTER | DT_WORDBREAK);
            SelectObject(context, previous);
        }
        let _ = EndPaint(window, &paint);
    }
}

fn has_background_flag(arguments: &[String]) -> bool {
    arguments.iter().any(|arg| arg == "--background")
}

fn has_data_directory_flag(arguments: &[String]) -> bool {
    arguments
        .iter()
        .position(|arg| arg == "--data-directory")
        .and_then(|index| arguments.get(index + 1))
        .is_some_and(|path| Path::new(path).is_absolute())
}

fn format_autostart_command(exe: &Path) -> String {
    format!("\"{}\" --background", exe.display())
}

fn autostart_matches_exe(stored: &str, exe: &Path) -> bool {
    stored
        .trim()
        .eq_ignore_ascii_case(&format_autostart_command(exe))
}

fn utf16_nul_bytes(text: &str) -> Vec<u8> {
    text.encode_utf16()
        .chain(std::iter::once(0))
        .flat_map(u16::to_le_bytes)
        .collect()
}

fn decode_utf16_nul_bytes(bytes: &[u8]) -> String {
    let units: Vec<u16> = bytes
        .as_chunks::<2>()
        .0
        .iter()
        .copied()
        .map(u16::from_le_bytes)
        .take_while(|&unit| unit != 0)
        .collect();
    String::from_utf16_lossy(&units)
}

fn read_start_at_sign_in() -> bool {
    let Ok(exe) = std::env::current_exe() else {
        return false;
    };
    unsafe {
        let mut key = HKEY::default();
        if RegOpenKeyExW(HKEY_CURRENT_USER, RUN_KEY, None, KEY_READ, &mut key) != ERROR_SUCCESS {
            return false;
        }
        let mut kind = REG_VALUE_TYPE::default();
        let mut size = 0u32;
        let query = RegQueryValueExW(key, RUN_VALUE, None, Some(&mut kind), None, Some(&mut size));
        let enabled = if query == ERROR_SUCCESS && kind == REG_SZ && size > 0 && size <= 8192 {
            let mut buffer = vec![0u8; size as usize];
            if RegQueryValueExW(
                key,
                RUN_VALUE,
                None,
                Some(&mut kind),
                Some(buffer.as_mut_ptr()),
                Some(&mut size),
            ) == ERROR_SUCCESS
            {
                let stored = decode_utf16_nul_bytes(&buffer[..size as usize]);
                autostart_matches_exe(&stored, &exe)
            } else {
                false
            }
        } else {
            false
        };
        let _ = RegCloseKey(key);
        enabled
    }
}

fn set_start_at_sign_in(enabled: bool) -> std::result::Result<bool, &'static str> {
    let exe = std::env::current_exe().map_err(|_| "Could not locate Sovereign.exe.")?;
    unsafe {
        let mut key = HKEY::default();
        let opened = RegCreateKeyExW(
            HKEY_CURRENT_USER,
            RUN_KEY,
            None,
            PCWSTR::null(),
            REG_OPTION_NON_VOLATILE,
            KEY_SET_VALUE,
            None,
            &mut key,
            None,
        );
        if opened != ERROR_SUCCESS {
            return Err("Windows did not allow updating startup apps.");
        }
        let result = if enabled {
            let bytes = utf16_nul_bytes(&format_autostart_command(&exe));
            if RegSetValueExW(key, RUN_VALUE, None, REG_SZ, Some(&bytes)) == ERROR_SUCCESS {
                Ok(true)
            } else {
                Err("Windows did not allow saving the startup entry.")
            }
        } else {
            let deleted = RegDeleteValueW(key, RUN_VALUE);
            if deleted == ERROR_SUCCESS || deleted == ERROR_FILE_NOT_FOUND {
                Ok(false)
            } else {
                Err("Windows did not allow removing the startup entry.")
            }
        };
        let _ = RegCloseKey(key);
        result
    }
}

fn handle_start_at_sign_in(
    id: u64,
    body: Option<&serde_json::Map<String, serde_json::Value>>,
    allow_autostart: bool,
) -> serde_json::Value {
    let Some(body) = body else {
        return serde_json::json!({ "id": id, "error": "Invalid start-at-sign-in request." });
    };
    if !allow_autostart {
        if body.is_empty() {
            return serde_json::json!({
                "id": id,
                "result": { "supported": false, "enabled": false, "requiresApproval": false }
            });
        }
        return serde_json::json!({
            "id": id,
            "error": "Start at sign-in is only available for your default Library."
        });
    }
    if body.is_empty() {
        return serde_json::json!({
            "id": id,
            "result": { "supported": true, "enabled": read_start_at_sign_in(), "requiresApproval": false }
        });
    }
    match (
        body.len(),
        body.get("enabled").and_then(serde_json::Value::as_bool),
    ) {
        (1, Some(enabled)) => match set_start_at_sign_in(enabled) {
            Ok(state) => serde_json::json!({
                "id": id,
                "result": { "supported": true, "enabled": state, "requiresApproval": false }
            }),
            Err(error) => serde_json::json!({ "id": id, "error": error }),
        },
        _ => serde_json::json!({ "id": id, "error": "Invalid start-at-sign-in request." }),
    }
}

/// Copy UTF-16 code units into a fixed NUL-terminated Win32 buffer.
fn copy_utf16_fixed<const N: usize>(destination: &mut [u16; N], text: &str) {
    destination.fill(0);
    if N == 0 {
        return;
    }
    for (slot, unit) in destination[..N - 1].iter_mut().zip(text.encode_utf16()) {
        *slot = unit;
    }
}

/// Hide the window to the tray on close unless quitting, no tray exists, or
/// the runtime is in an error/stopped state where closing must exit cleanly.
fn should_hide_on_close(
    tray_installed: bool,
    quitting: bool,
    message: Option<&'static str>,
) -> bool {
    tray_installed
        && !quitting
        && !matches!(
            message,
            Some(STOPPED | NO_RUNTIME | NO_START | OPENING_SLOW)
        )
}

fn is_tray_activate_event(event: u32) -> bool {
    matches!(event, WM_LBUTTONUP | WM_LBUTTONDBLCLK)
}

fn is_tray_menu_event(event: u32) -> bool {
    matches!(event, WM_RBUTTONUP | WM_CONTEXTMENU)
}

fn tray_icon_data(window: HWND) -> NOTIFYICONDATAW {
    let mut data = NOTIFYICONDATAW {
        cbSize: std::mem::size_of::<NOTIFYICONDATAW>() as u32,
        hWnd: window,
        uID: TRAY_ICON_ID,
        ..Default::default()
    };
    copy_utf16_fixed(&mut data.szTip, TRAY_TOOLTIP);
    data
}

fn install_tray_icon(window: HWND) -> bool {
    unsafe {
        let Ok(module) = GetModuleHandleW(None) else {
            return false;
        };
        let instance: HINSTANCE = module.into();
        let mut data = tray_icon_data(window);
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
        data.uCallbackMessage = WM_TRAY;
        data.hIcon = LoadIconW(Some(instance), PCWSTR(1 as _)).unwrap_or_default();
        Shell_NotifyIconW(NIM_ADD, &data).as_bool()
    }
}

fn remove_tray_icon(window: HWND) {
    let data = tray_icon_data(window);
    unsafe {
        let _ = Shell_NotifyIconW(NIM_DELETE, &data);
    }
}

fn restore_window(window: HWND) {
    unsafe {
        if IsIconic(window).as_bool() {
            let _ = ShowWindow(window, SW_RESTORE);
        } else {
            let _ = ShowWindow(window, SW_SHOW);
        }
        let _ = SetForegroundWindow(window);
    }
}

fn show_tray_menu(window: HWND) {
    unsafe {
        let Ok(menu) = CreatePopupMenu() else {
            return;
        };
        let _ = AppendMenuW(menu, MF_STRING, MENU_OPEN, w!("Open Sovereign"));
        let _ = SetMenuDefaultItem(menu, MENU_OPEN as u32, 0);
        let _ = AppendMenuW(
            menu,
            MF_STRING | MF_DISABLED | MF_GRAYED,
            MENU_NOTE,
            w!("Closing the window keeps sharing running"),
        );
        let _ = AppendMenuW(menu, MF_SEPARATOR, 0, PCWSTR::null());
        let _ = AppendMenuW(menu, MF_STRING, MENU_QUIT, w!("Quit Sovereign"));
        let mut point = POINT::default();
        if GetCursorPos(&mut point).is_ok() {
            // Win32 requires setting the owner window foreground before
            // TrackPopupMenu so clicking outside dismisses the menu reliably.
            let _ = SetForegroundWindow(window);
            let _ = TrackPopupMenu(
                menu,
                TPM_RIGHTBUTTON | TPM_BOTTOMALIGN | TPM_LEFTALIGN,
                point.x,
                point.y,
                None,
                window,
                None,
            );
            let _ = PostMessageW(Some(window), WM_NULL, WPARAM(0), LPARAM(0));
        }
        let _ = DestroyMenu(menu);
    }
}

/// Quitting during a save would cancel it and delete the file, so ask first.
fn close_requested(window: HWND) {
    let saving = with_app(|app| {
        app.saves.retain(|save| in_progress(&save.operation));
        app.saves.first().map(|save| (save.what, app.saves.len()))
    })
    .flatten();
    let Some((what, count)) = saving else {
        return request_quit(window);
    };
    restore_window(window);
    let what = if count > 1 { "files" } else { what };
    let text = format!(
        "Sovereign is still saving your {what}. Quitting now stops the save and deletes the \
         unfinished file.\n\nYes: quit as soon as the save finishes.\nNo: stop the save and \
         quit now.\nCancel: keep Sovereign open."
    );
    let answer = unsafe {
        MessageBoxW(
            Some(window),
            &HSTRING::from(text),
            w!("Sovereign"),
            MB_YESNOCANCEL | MB_ICONWARNING | MB_DEFBUTTON1,
        )
    };
    if answer == IDYES {
        let done = with_app(|app| {
            app.saves.retain(|save| in_progress(&save.operation));
            app.quit_after_saves = true;
            app.saves.is_empty()
        })
        .unwrap_or(true);
        if done {
            request_quit(window);
        } else {
            show_title(window);
        }
    } else if answer == IDNO {
        let saves = with_app(|app| {
            app.quitting = true;
            app.saves
                .drain(..)
                .map(|save| save.operation)
                .collect::<Vec<_>>()
        })
        .unwrap_or_default();
        for operation in saves {
            unsafe {
                let _ = operation.Cancel();
            }
        }
        request_quit(window);
    } else {
        // Cancel keeps Sovereign open, which also withdraws an earlier
        // "quit as soon as the save finishes".
        with_app(|app| app.quit_after_saves = false);
        show_title(window);
    }
}

/// Ask the Library to stop by closing its input, then wait for it to exit.
fn request_quit(window: HWND) {
    remove_tray_icon(window);
    let running = with_app(|app| {
        app.tray_installed = false;
        app.quitting = true;
        drop(app.stdin.take());
        app.child
            .as_mut()
            .is_some_and(|child| matches!(child.try_wait(), Ok(None)))
    })
    .unwrap_or(false);
    if running {
        unsafe {
            let _ = ShowWindow(window, SW_HIDE);
            SetTimer(Some(window), QUIT_TIMER, QUIT_WAIT_MS, None);
        }
    } else {
        unsafe {
            let _ = DestroyWindow(window);
        }
    }
}

extern "system" fn window_procedure(window: HWND, message: u32, w: WPARAM, l: LPARAM) -> LRESULT {
    let taskbar_created = TASKBAR_CREATED.load(Ordering::Relaxed);
    if taskbar_created != 0 && message == taskbar_created {
        let installed = install_tray_icon(window);
        with_app(|app| app.tray_installed = installed);
        return LRESULT(0);
    }
    match message {
        WM_SIZE => {
            resize(window);
            LRESULT(0)
        }
        WM_SETFOCUS => {
            if let Some(controller) = with_app(|app| app.controller.clone()).flatten() {
                unsafe {
                    let _ = controller.MoveFocus(COREWEBVIEW2_MOVE_FOCUS_REASON_PROGRAMMATIC);
                }
            }
            LRESULT(0)
        }
        WM_GETMINMAXINFO => {
            let scale = unsafe { GetDpiForWindow(window) }.max(96) as i32;
            let info = unsafe { &mut *(l.0 as *mut MINMAXINFO) };
            info.ptMinTrackSize = POINT {
                x: 720 * scale / 96,
                y: 520 * scale / 96,
            };
            LRESULT(0)
        }
        WM_DPICHANGED => {
            let suggested = unsafe { &*(l.0 as *const RECT) };
            unsafe {
                let _ = SetWindowPos(
                    window,
                    None,
                    suggested.left,
                    suggested.top,
                    suggested.right - suggested.left,
                    suggested.bottom - suggested.top,
                    SWP_NOZORDER | SWP_NOACTIVATE,
                );
            }
            LRESULT(0)
        }
        WM_PAINT => {
            paint(window);
            LRESULT(0)
        }
        WM_DIALOG => {
            let _ = show_dialog(window);
            LRESULT(0)
        }
        WM_SHOW_WINDOW => {
            restore_window(window);
            LRESULT(0)
        }
        WM_TRAY => {
            let event = (l.0 as u32) & 0xffff;
            if is_tray_activate_event(event) {
                restore_window(window);
            } else if is_tray_menu_event(event) {
                show_tray_menu(window);
            }
            LRESULT(0)
        }
        WM_COMMAND => {
            match w.0 & 0xffff {
                MENU_OPEN => restore_window(window),
                MENU_QUIT => close_requested(window),
                _ => {}
            }
            LRESULT(0)
        }
        WM_LIBRARY_READY => {
            unsafe {
                let _ = KillTimer(Some(window), STARTUP_TIMER);
            }
            show_library();
            LRESULT(0)
        }
        WM_LIBRARY_EXITED => {
            unsafe {
                let _ = KillTimer(Some(window), STARTUP_TIMER);
            }
            let (quitting, still_running) = with_app(|app| {
                let running = app
                    .child
                    .as_mut()
                    .is_some_and(|child| matches!(child.try_wait(), Ok(None)));
                (app.quitting, running)
            })
            .unwrap_or((true, false));
            if quitting {
                if !still_running {
                    unsafe {
                        let _ = KillTimer(Some(window), REAP_TIMER);
                        let _ = DestroyWindow(window);
                    }
                } else {
                    unsafe {
                        let _ = SetTimer(Some(window), REAP_TIMER, REAP_WAIT_MS, None);
                    }
                }
            } else {
                show_message(STOPPED);
                restore_window(window);
            }
            LRESULT(0)
        }
        WM_TIMER if w.0 == REAP_TIMER => {
            let exited = with_app(|app| {
                app.child
                    .as_mut()
                    .is_none_or(|child| !matches!(child.try_wait(), Ok(None)))
            })
            .unwrap_or(true);
            if exited {
                unsafe {
                    let _ = KillTimer(Some(window), REAP_TIMER);
                    let _ = DestroyWindow(window);
                }
            }
            LRESULT(0)
        }
        WM_TIMER if w.0 == STARTUP_TIMER => {
            unsafe {
                let _ = KillTimer(Some(window), STARTUP_TIMER);
            }
            let slow =
                with_app(|app| app.base.is_none() && !app.quitting && app.message == Some(OPENING))
                    .unwrap_or(false);
            if slow {
                show_message(OPENING_SLOW);
                restore_window(window);
            }
            LRESULT(0)
        }
        WM_TIMER if w.0 == TITLE_TIMER => {
            unsafe {
                let _ = KillTimer(Some(window), TITLE_TIMER);
            }
            show_title(window);
            LRESULT(0)
        }
        WM_TIMER if w.0 == QUIT_TIMER => {
            // The Library did not stop in time: end it. Saved copies are
            // written atomically, so an interrupted save resumes later.
            with_app(|app| {
                if let Some(child) = app.child.as_mut() {
                    let _ = child.kill();
                    let _ = child.wait();
                }
            });
            unsafe {
                let _ = DestroyWindow(window);
            }
            LRESULT(0)
        }
        WM_CLOSE => {
            let hide = with_app(|app| {
                should_hide_on_close(
                    app.tray_installed,
                    app.quitting || app.quit_after_saves,
                    app.message,
                )
            })
            .unwrap_or(false);
            if hide {
                unsafe {
                    let _ = ShowWindow(window, SW_HIDE);
                }
            } else {
                close_requested(window);
            }
            LRESULT(0)
        }
        WM_QUERYENDSESSION => LRESULT(1),
        WM_ENDSESSION => {
            if w.0 != 0 {
                // Windows (or MSI Restart Manager during an upgrade) expects
                // the process to exit cleanly once WM_ENDSESSION is handled.
                remove_tray_icon(window);
                with_app(|app| {
                    app.tray_installed = false;
                    app.quitting = true;
                    drop(app.stdin.take());
                    if let Some(child) = app.child.as_mut() {
                        let deadline =
                            std::time::Instant::now() + std::time::Duration::from_secs(4);
                        while std::time::Instant::now() < deadline {
                            if !matches!(child.try_wait(), Ok(None)) {
                                break;
                            }
                            std::thread::sleep(std::time::Duration::from_millis(50));
                        }
                        if matches!(child.try_wait(), Ok(None)) {
                            let _ = child.kill();
                            let _ = child.wait();
                        }
                    }
                });
                unsafe {
                    let _ = DestroyWindow(window);
                }
            }
            LRESULT(0)
        }
        WM_DESTROY => {
            remove_tray_icon(window);
            // Take the browser out first: closing it may call back into us.
            let controller = with_app(|app| {
                app.tray_installed = false;
                app.webview = None;
                app.controller.take()
            })
            .flatten();
            if let Some(controller) = controller {
                unsafe {
                    let _ = controller.Close();
                }
            }
            unsafe { PostQuitMessage(0) };
            LRESULT(0)
        }
        _ => unsafe { DefWindowProcW(window, message, w, l) },
    }
}

fn open_external(uri: &str) {
    unsafe {
        ShellExecuteW(
            None,
            w!("open"),
            &HSTRING::from(uri),
            PCWSTR::null(),
            PCWSTR::null(),
            SW_SHOWNORMAL,
        );
    }
}

fn fatal(message: &str) {
    unsafe {
        MessageBoxW(
            None,
            &HSTRING::from(message),
            w!("Sovereign"),
            MB_OK | MB_ICONERROR,
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const TICKET: &str = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";

    #[test]
    fn only_the_exact_loopback_ticket_address_is_accepted() {
        assert!(valid_address(&format!("http://127.0.0.1:8123/s/{TICKET}/")));
        for bad in [
            format!("http://127.0.0.1:8123/s/{TICKET}"),
            format!("http://localhost:8123/s/{TICKET}/"),
            format!("https://127.0.0.1:8123/s/{TICKET}/"),
            format!("http://127.0.0.1:0/s/{TICKET}/"),
            format!("http://127.0.0.1:70000/s/{TICKET}/"),
            format!("http://127.0.0.1:8123/s/{}/", TICKET.to_uppercase()),
            format!("http://127.0.0.1:8123/s/{TICKET}0/"),
            format!("http://127.0.0.1:8123/x/{TICKET}/"),
            format!("http://127.0.0.1:8123@evil/s/{TICKET}/"),
        ] {
            assert!(!valid_address(&bad), "{bad}");
        }
    }

    #[test]
    fn repeated_saves_are_allowed_only_for_the_library() {
        let base = format!("http://127.0.0.1:8123/s/{TICKET}/");
        assert!(library_origin(&base, "http://127.0.0.1:8123"));
        assert!(library_origin(&base, "http://127.0.0.1:8123/"));
        assert!(library_origin(&base, &format!("{base}api/desktop-kit/x")));
        assert!(!library_origin(&base, "http://127.0.0.1:8124/"));
        assert!(!library_origin(&base, "http://127.0.0.1:8123.evil/"));
        assert!(!library_origin(&base, "https://127.0.0.1:8123/"));
        assert!(!library_origin(&base, "http://127.0.0.1:8123/other"));
    }

    #[test]
    fn failed_saves_are_explained() {
        let text = save_failed(
            "recovery kit",
            COREWEBVIEW2_DOWNLOAD_INTERRUPT_REASON_FILE_NO_SPACE,
        );
        assert!(text
            .starts_with("Sovereign could not save the recovery kit. The chosen drive is full."));
        assert_eq!(capitalised("recovery kit"), "Recovery kit");
    }

    #[test]
    fn navigation_stays_under_the_ticket() {
        let base = format!("http://127.0.0.1:8123/s/{TICKET}/");
        assert!(permitted(&base, &base));
        assert!(permitted(&base, &format!("{base}#/find")));
        assert!(permitted(&base, &format!("{base}api/library")));
        assert!(permitted(&base, base.trim_end_matches('/')));
        assert!(!permitted(
            &base,
            &format!("http://127.0.0.1:8123/s/{TICKET}x/")
        ));
        assert!(!permitted(&base, "http://127.0.0.1:8123/"));
        assert!(!permitted(&base, "https://example.com/"));
        assert!(!permitted(&base, &format!("{base}../other")));
        assert!(!permitted(&base, &format!("{base}%2e%2e/other")));
        assert!(!permitted(&base, &format!("{base}..\\other")));
        assert!(!permitted(
            &base,
            &base.replacen("http://", "http://user@", 1)
        ));
    }

    #[test]
    fn resolve_folder_path_avoids_doubling_sovereign_subfolders() {
        let drive = Path::new(r"D:\Models");
        assert_eq!(
            resolve_folder_path(drive, FolderKind::Library),
            drive.join("Sovereign Library")
        );
        assert_eq!(
            resolve_folder_path(drive, FolderKind::Backup),
            drive.join("Sovereign Backups")
        );
        assert_eq!(resolve_folder_path(drive, FolderKind::Adopt), drive);
        let existing_lib = Path::new(r"D:\Models\Sovereign Library");
        assert_eq!(
            resolve_folder_path(existing_lib, FolderKind::Library),
            existing_lib
        );
        let existing_backup = Path::new(r"D:\sovereign backups");
        assert_eq!(
            resolve_folder_path(existing_backup, FolderKind::Backup),
            existing_backup
        );
    }

    #[test]
    fn tray_tooltip_is_nul_terminated_and_bounded() {
        let mut buffer = [0xffffu16; 8];
        copy_utf16_fixed(&mut buffer, "Sovereign Model Library");
        assert_eq!(buffer[7], 0);
        let decoded = String::from_utf16(&buffer[..7]).unwrap();
        assert_eq!(decoded, "Soverei");

        let mut full = [0u16; 128];
        copy_utf16_fixed(&mut full, TRAY_TOOLTIP);
        let end = full.iter().position(|&unit| unit == 0).unwrap();
        assert_eq!(String::from_utf16(&full[..end]).unwrap(), TRAY_TOOLTIP);
    }

    #[test]
    fn close_hides_to_tray_only_while_tray_is_active_and_runtime_healthy() {
        assert!(should_hide_on_close(true, false, None));
        assert!(should_hide_on_close(true, false, Some(OPENING)));
        assert!(!should_hide_on_close(false, false, None));
        assert!(!should_hide_on_close(true, true, None));
        assert!(!should_hide_on_close(true, false, Some(STOPPED)));
        assert!(!should_hide_on_close(true, false, Some(NO_RUNTIME)));
        assert!(!should_hide_on_close(true, false, Some(NO_START)));
    }

    #[test]
    fn tray_mouse_events_separate_reopen_and_context_menu() {
        assert!(is_tray_activate_event(WM_LBUTTONUP));
        assert!(is_tray_activate_event(WM_LBUTTONDBLCLK));
        assert!(!is_tray_activate_event(WM_RBUTTONUP));
        assert!(is_tray_menu_event(WM_RBUTTONUP));
        assert!(is_tray_menu_event(WM_CONTEXTMENU));
        assert!(!is_tray_menu_event(WM_LBUTTONUP));
    }

    #[test]
    fn autostart_command_quotes_exe_path_and_roundtrips_utf16() {
        let exe = Path::new(r"C:\Users\Alice Smith\AppData\Local\Programs\Sovereign\Sovereign.exe");
        let formatted = format_autostart_command(exe);
        assert_eq!(
            formatted,
            r#""C:\Users\Alice Smith\AppData\Local\Programs\Sovereign\Sovereign.exe" --background"#
        );
        let bytes = utf16_nul_bytes(&formatted);
        assert_eq!(decode_utf16_nul_bytes(&bytes), formatted);
        assert!(autostart_matches_exe(&formatted.to_lowercase(), exe));
        assert!(!autostart_matches_exe(
            r#""C:\Other\Sovereign.exe" --background"#,
            exe
        ));
        assert!(has_background_flag(&[
            "Sovereign.exe".to_owned(),
            "--background".to_owned()
        ]));
        assert!(!has_background_flag(&["Sovereign.exe".to_owned()]));
        assert!(has_data_directory_flag(&[
            "Sovereign.exe".to_owned(),
            "--data-directory".to_owned(),
            r"C:\Isolated\Library".to_owned()
        ]));
        assert!(!has_data_directory_flag(&["Sovereign.exe".to_owned()]));
        let empty = serde_json::Map::new();
        assert_eq!(
            handle_start_at_sign_in(7, Some(&empty), false),
            serde_json::json!({
                "id": 7,
                "result": { "supported": false, "enabled": false, "requiresApproval": false }
            })
        );
        let mut enable = serde_json::Map::new();
        enable.insert("enabled".to_owned(), serde_json::Value::Bool(true));
        assert!(handle_start_at_sign_in(8, Some(&enable), false)
            .get("error")
            .is_some());
    }
}
